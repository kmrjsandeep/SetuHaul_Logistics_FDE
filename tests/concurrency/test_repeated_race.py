"""Repeated separate-process races through the booking service."""
import multiprocessing as mp
import random
import shutil
import time
from datetime import datetime

from setuhaul import booking
from setuhaul.clock import FixedClock
from setuhaul.db.connection import connect
from test_booking_race_multiprocess import _setup
from check_invariants import baseline, check


def _worker(number, queue, gate, results):
    rng = random.Random(8362 + number)
    while True:
        task = queue.get()
        if task is None:
            return
        path, option = task
        db = connect(path)
        gate.wait(timeout=30)
        time.sleep(rng.random() * 0.003)
        driver = {'kind': 'DRIVER', 'id': f'RACE-D{number}'}
        try:
            held = booking.hold(db, option, driver, f'race-hold-{number}', clock=FixedClock())
            if held.status == 'HELD':
                result = booking.confirm(db, held.hold_id, driver, f'confirm-{number}', clock=FixedClock())
                results.put((held.status, result.status, False))
            else:
                results.put((held.status, None, bool(held.fresh_options and held.fresh_options.options)))
        finally:
            db.close()


def _copy_row(db, table, key, source, replacements):
    columns = [r[1] for r in db.execute(f'PRAGMA table_info({table})')]
    row = dict(zip(columns, db.execute(f'SELECT * FROM {table} WHERE {key}=?', (source,)).fetchone()))
    row.update(replacements)
    db.execute(f"INSERT INTO {table} ({','.join(columns)}) VALUES ({','.join('?' for _ in columns)})", tuple(row[c] for c in columns))


def test_two_hundred_ten_driver_races(tmp_path):
    template = _setup(tmp_path)
    db = connect(template)
    options = []
    for n in range(10):
        driver, shipment = f'RACE-D{n}', f'RACE-S{n}'
        _copy_row(db, 'drivers', 'driver_id', 'DRV006', {'driver_id': driver, 'phone': f'RACE-P{n}', 'licence_number': f'RACE-L{n}'})
        _copy_row(db, 'shipments', 'shipment_id', 'SHP1006', {'shipment_id': shipment, 'driver_id': driver, 'order_reference': f'RACE-O{n}'})
        offer = booking.offer_options(db, {'kind': 'DRIVER', 'id': driver}, shipment,
                                      datetime.fromisoformat('2026-08-04T16:30:00+05:30'), clock=FixedClock())
        options.append(next(o.option_id for o in offer.options if o.slot_id == 'SLOT-JAI-010'))
    db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
    db.close()
    ctx = mp.get_context('spawn')
    queues = [ctx.Queue() for _ in options]
    gate, results = ctx.Barrier(11), ctx.Queue()
    workers = [ctx.Process(target=_worker, args=(n, queues[n], gate, results)) for n in range(10)]
    for worker in workers:
        worker.start()
    started = time.monotonic()
    try:
        for round_no in range(200):
            path = str(tmp_path / f'round-{round_no}.db')
            shutil.copyfile(template, path)
            db = connect(path)
            baseline(db)
            for queue, option in zip(queues, options):
                queue.put((path, option))
            gate.wait(timeout=30)
            outcomes = [results.get(timeout=30) for _ in workers]
            assert sum(h == 'HELD' and c == 'CONFIRMED' for h, c, _ in outcomes) == 1, outcomes
            assert all(h in ('STALE_OPTION', 'TAKEN') and fresh for h, _, fresh in outcomes if h != 'HELD'), outcomes
            check(db)
            db.close()
    finally:
        for queue in queues:
            queue.put(None)
        for worker in workers:
            worker.join(30)
            assert worker.exitcode == 0
    print(f'200 rounds, 2000 attempts: {time.monotonic()-started:.2f}s; 200 invariant checks passed')
