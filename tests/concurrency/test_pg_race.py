"""The no-double-booking proof on real Postgres: 10 separate processes race for one slot, 200 rounds.

Runs only when SETUHAUL_TEST_PG is set (see tests/pg_support.py). Each round gets a fresh database cloned
from a template, every process opens its own connection, a barrier releases them together, and after
every round the invariant query must find no slot or dock double-booked and no shipment with two current
bookings."""
import multiprocessing as mp
import random
import sys
import time
from datetime import datetime
from pathlib import Path

import psycopg
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pg_support  # noqa: E402

pytestmark = pytest.mark.skipif(not pg_support.enabled(), reason="set SETUHAUL_TEST_PG to run on Postgres")

ROUNDS = 200
RACERS = 10
TARGET_SLOT = "SLOT-JAI-010"

INVARIANTS = """
WITH active AS (
    SELECT a.appointment_id, a.shipment_id, a.is_current, s.slot_id, s.dock_id,
           s.slot_start_ts::timestamptz AS start_time,
           greatest(s.slot_end_ts::timestamptz,
                    s.slot_start_ts::timestamptz + make_interval(mins => sh.expected_unload_min)) AS finish_time
    FROM appointments a
    JOIN appointment_slots s ON s.slot_id = a.slot_id
    JOIN shipments sh ON sh.shipment_id = a.shipment_id
    WHERE a.appointment_status IN ('PENDING_CONFIRMATION', 'CONFIRMED', 'IN_PROGRESS')
)
SELECT 'slots_with_multiple_active', count(*) FROM (
    SELECT slot_id FROM active GROUP BY slot_id HAVING count(*) > 1) x
UNION ALL
SELECT 'overlapping_dock_pairs', count(*) FROM active a JOIN active b
    ON a.appointment_id < b.appointment_id AND a.dock_id = b.dock_id
   AND a.start_time < b.finish_time AND b.start_time < a.finish_time
UNION ALL
SELECT 'shipments_with_multiple_current', count(*) FROM (
    SELECT shipment_id FROM active WHERE is_current = 1 GROUP BY shipment_id HAVING count(*) > 1) y
UNION ALL
SELECT 'active_bookings_without_event', count(*) FROM active a
    WHERE NOT EXISTS (SELECT 1 FROM booking_events e WHERE e.appointment_id = a.appointment_id)
"""


def invariants(url: str) -> dict:
    with psycopg.connect(url) as conn:
        return {name: count for name, count in conn.execute(INVARIANTS).fetchall()}


def _copy_row(db, table, key, source, replacements):
    columns = [r[0] for r in db.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_name=? ORDER BY ordinal_position", (table,)).fetchall()]
    row = dict(zip(columns, db.execute(f"SELECT * FROM {table} WHERE {key}=?", (source,)).fetchone()))
    row.update(replacements)
    db.execute(f"INSERT INTO {table} ({','.join(columns)}) VALUES ({','.join('?' for _ in columns)})",
               tuple(row[c] for c in columns))


def _worker(number, tasks, gate, results):
    from setuhaul import booking
    from setuhaul.clock import FixedClock
    from setuhaul.db.connection import connect
    rng = random.Random(8362 + number)
    while True:
        task = tasks.get()
        if task is None:
            return
        url, option = task
        db = connect(url)
        try:
            gate.wait(timeout=60)
            time.sleep(rng.random() * 0.003)
            driver = {"kind": "DRIVER", "id": f"RACE-D{number}"}
            held = booking.hold(db, option, driver, f"race-hold-{number}", clock=FixedClock())
            if held.status == "HELD":
                done = booking.confirm(db, held.hold_id, driver, f"race-confirm-{number}", clock=FixedClock())
                results.put((held.status, done.status, False))
            else:
                results.put((held.status, None, bool(held.fresh_options and held.fresh_options.options)))
        finally:
            db.close()


def test_two_hundred_rounds_of_ten_processes_on_postgres():
    from setuhaul import booking
    from setuhaul.clock import FixedClock
    from setuhaul.db.connection import connect

    template = pg_support.fresh_database("racetpl")
    db = connect(template)
    options = []
    for n in range(RACERS):
        driver, shipment = f"RACE-D{n}", f"RACE-S{n}"
        _copy_row(db, "drivers", "driver_id", "DRV006",
                  {"driver_id": driver, "phone": f"RACE-P{n}", "licence_number": f"RACE-L{n}"})
        _copy_row(db, "shipments", "shipment_id", "SHP1006",
                  {"shipment_id": shipment, "driver_id": driver, "order_reference": f"RACE-O{n}"})
        offer = booking.offer_options(db, {"kind": "DRIVER", "id": driver}, shipment,
                                      datetime.fromisoformat("2026-08-04T16:30:00+05:30"), clock=FixedClock())
        options.append(next(o.option_id for o in offer.options if o.slot_id == TARGET_SLOT))
    db.close()
    base = invariants(template)

    ctx = mp.get_context("spawn")
    queues = [ctx.Queue() for _ in range(RACERS)]
    gate, results = ctx.Barrier(RACERS), ctx.Queue()
    workers = [ctx.Process(target=_worker, args=(n, queues[n], gate, results)) for n in range(RACERS)]
    for w in workers:
        w.start()
    started = time.monotonic()
    winners = losers_with_options = 0
    try:
        for _ in range(ROUNDS):
            name = f"race_{random.getrandbits(48):012x}"
            with psycopg.connect(pg_support.ADMIN, autocommit=True) as admin:
                admin.execute(f'CREATE DATABASE "{name}" TEMPLATE "{template.rpartition("/")[2]}"')
            url = f'{pg_support.ADMIN.rpartition("/")[0]}/{name}'
            try:
                for queue, option in zip(queues, options):
                    queue.put((url, option))
                outcomes = [results.get(timeout=60) for _ in workers]
                won = [o for o in outcomes if o[0] == "HELD" and o[1] == "CONFIRMED"]
                assert len(won) == 1, outcomes
                assert all(h in ("STALE_OPTION", "TAKEN") and fresh for h, _, fresh in outcomes if h != "HELD"), outcomes
                winners += 1
                losers_with_options += sum(1 for h, _, fresh in outcomes if h != "HELD" and fresh)
                after = invariants(url)
                assert after["slots_with_multiple_active"] == 0, after
                assert after["shipments_with_multiple_current"] == 0, after
                assert after["overlapping_dock_pairs"] <= base["overlapping_dock_pairs"], (base, after)
                assert after["active_bookings_without_event"] <= base["active_bookings_without_event"], (base, after)
            finally:
                pg_support.drop_database(url)
    finally:
        for queue in queues:
            queue.put(None)
        for w in workers:
            w.join(30)
        pg_support.drop_database(template)
    elapsed = time.monotonic() - started
    assert winners == ROUNDS
    print(f"\nPostgres race: {ROUNDS} rounds x {RACERS} processes = {ROUNDS * RACERS} attempts in {elapsed:.1f}s; "
          f"exactly one winner every round; {losers_with_options} losing attempts got fresh options; "
          f"{ROUNDS} invariant checks passed")
