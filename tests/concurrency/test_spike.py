"""A compressed 30-minute message spike against one shared database."""
import multiprocessing as mp
import time
from datetime import datetime, timedelta

from check_invariants import baseline, check
from setuhaul.clock import FixedClock
from setuhaul.conversation.agent import DriverAgent
from setuhaul.llm import RulesBackend
from setuhaul.db.connection import connect
from test_booking_race_multiprocess import _setup
from test_repeated_race import _copy_row


def _messages(path, queue, results, start):
    db = connect(path)
    start.wait()
    while True:
        item = queue.get()
        if item is None:
            break
        n, now = item
        before = time.perf_counter()
        reply = DriverAgent(db, clock=FixedClock(now), backend=RulesBackend()).handle(
            f'SPIKE-D{n}', f'SPIKE-T{n}', f'SPIKE-M{n}', 'I am late by one hour.')
        results.put((n, reply.kind, time.perf_counter() - before))
    db.close()


def test_thirty_five_messages_across_two_facilities(tmp_path):
    path = _setup(tmp_path)
    db = connect(path)
    baseline(db)
    for n in range(35):
        driver, shipment = f'SPIKE-D{n}', f'SPIKE-S{n}'
        _copy_row(db, 'drivers', 'driver_id', 'DRV006',
                  {'driver_id': driver, 'phone': f'SPIKE-P{n}', 'licence_number': f'SPIKE-L{n}'})
        _copy_row(db, 'shipments', 'shipment_id', 'SHP1006' if n < 18 else 'SHP1021',
                  {'shipment_id': shipment, 'driver_id': driver, 'order_reference': f'SPIKE-O{n}'})
    ctx = mp.get_context('spawn')
    queue, results, start = ctx.Queue(), ctx.Queue(), ctx.Event()
    workers = [ctx.Process(target=_messages, args=(path, queue, results, start)) for _ in range(5)]
    for worker in workers:
        worker.start()
    first = datetime.fromisoformat('2026-08-04T16:30:00+05:30')
    for n in range(35):
        queue.put((n, first + timedelta(seconds=n * 1800 / 34)))
    for worker in workers:
        queue.put(None)
    started = time.perf_counter()
    start.set()
    outcomes = [results.get(timeout=60) for _ in range(35)]
    elapsed = time.perf_counter() - started
    for worker in workers:
        worker.join(30)
        assert worker.exitcode == 0
    assert {n for n, _, _ in outcomes} == set(range(35))
    assert all(kind == 'ASK' for _, kind, _ in outcomes), outcomes
    assert db.execute("SELECT count(*) FROM conversation_turns WHERE message_key LIKE 'SPIKE-M%' AND status='DONE'").fetchone()[0] == 35
    check(db, (first + timedelta(minutes=30)).isoformat())
    db.close()
    latencies = sorted(latency for _, _, latency in outcomes)
    print(f'Spike: 35 messages, 5 processes, {elapsed:.3f}s, {35 / elapsed:.2f} messages/s, p95 {latencies[33] * 1000:.2f}ms')
