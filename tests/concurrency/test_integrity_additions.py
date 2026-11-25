"""Additional process checks for retries and an intentionally unsafe booking path."""
import multiprocessing as mp
import sqlite3
from datetime import datetime
from pathlib import Path

from setuhaul import booking
from setuhaul.clock import FixedClock
from setuhaul.db.connection import connect
from test_booking_race_multiprocess import _race, _setup
from check_invariants import baseline, check


def _retry(path, hold_id, start, results):
    db = connect(path)
    start.wait()
    try:
        result = booking.confirm(db, hold_id, {'kind': 'DRIVER', 'id': 'DRV006'},
                                 'same-confirm-key', clock=FixedClock())
        results.put((result.status, result.appointment_id))
    finally:
        db.close()


def test_same_key_parallel_confirm_replays_one_result(tmp_path):
    path = _setup(tmp_path)
    db = connect(path)
    baseline(db)
    driver = {'kind': 'DRIVER', 'id': 'DRV006'}
    offer = booking.offer_options(db, driver, 'SHP1006',
                                  datetime.fromisoformat('2026-08-04T16:30:00+05:30'), clock=FixedClock())
    held = booking.hold(db, offer.options[0].option_id, driver, 'retry-hold-key', clock=FixedClock())
    outcomes = _race(_retry, [(path, held.hold_id)] * 2)
    assert outcomes[0] == outcomes[1]
    assert outcomes[0][0] == 'CONFIRMED'
    assert db.execute("SELECT count(*) FROM appointments WHERE appointment_id=?", (outcomes[0][1],)).fetchone()[0] == 1
    assert db.execute("SELECT count(*) FROM booking_events WHERE appointment_id=? AND to_state='CONFIRMED'", (outcomes[0][1],)).fetchone()[0] == 1
    check(db, '2026-08-04T16:35:00+05:30')
    db.close()


def _unsafe(path, start, read_done, results, driver):
    db = sqlite3.connect(path, timeout=10, isolation_level=None)
    start.wait()
    available = db.execute("SELECT count(*) FROM unsafe_bookings WHERE slot='A'").fetchone()[0] == 0
    read_done.wait(timeout=10)
    if available:
        db.execute("INSERT INTO unsafe_bookings VALUES ('A', ?)", (driver,))
    results.put(available)
    db.close()


def test_unprotected_read_then_write_double_books(tmp_path):
    path = str(tmp_path / 'unsafe.db')
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE unsafe_bookings (slot TEXT, driver TEXT)')
    ctx = mp.get_context('spawn')
    start, read_done, results = ctx.Event(), ctx.Barrier(2), ctx.Queue()
    processes = [ctx.Process(target=_unsafe, args=(path, start, read_done, results, str(i))) for i in range(2)]
    for process in processes:
        process.start()
    start.set()
    for process in processes:
        process.join(30)
        assert process.exitcode == 0
    assert [results.get(timeout=5) for _ in processes] == [True, True]
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT count(*) FROM unsafe_bookings WHERE slot='A'").fetchone()[0] == 2


def test_snapshot_invariant_baseline(tmp_path):
    path = _setup(tmp_path)
    db = connect(path)
    query = (Path(__file__).parent / 'invariants.sql').read_text()
    counts = dict(db.execute(query).fetchall())
    assert counts == {'slots_with_multiple_active': 0, 'overlapping_dock_pairs': 2,
                      'shipments_with_multiple_current': 0, 'active_bookings_without_event': 14}
    db.close()


def _confirm_expired(path, hold_id, number, start, results):
    db = connect(path)
    start.wait()
    try:
        now = datetime.fromisoformat('2026-08-04T16:35:00+05:30')
        result = booking.confirm(db, hold_id, {'kind': 'DRIVER', 'id': 'DRV006'},
                                 f'expiry-confirm-{number}', clock=FixedClock(now))
        results.put((result.status, bool(result.fresh_options and result.fresh_options.options)))
    finally:
        db.close()


def test_parallel_confirmation_at_expiry_never_books(tmp_path):
    path = _setup(tmp_path)
    db = connect(path)
    baseline(db)
    driver = {'kind': 'DRIVER', 'id': 'DRV006'}
    offer = booking.offer_options(db, driver, 'SHP1006',
                                  datetime.fromisoformat('2026-08-04T16:30:00+05:30'), clock=FixedClock())
    held = booking.hold(db, offer.options[0].option_id, driver, 'expiry-setup', clock=FixedClock())
    outcomes = _race(_confirm_expired, [(path, held.hold_id, n) for n in range(2)])
    assert outcomes == [('EXPIRED', True)] * 2
    assert db.execute('SELECT state, appointment_id FROM slot_holds WHERE hold_id=?', (held.hold_id,)).fetchone() == ('EXPIRED', None)
    assert db.execute("SELECT count(*) FROM booking_events WHERE hold_id=? AND to_state='EXPIRED'", (held.hold_id,)).fetchone()[0] == 1
    check(db, '2026-08-04T16:35:00+05:30')
    db.close()


def _record_breakdown(path, dock_id, start, recorded):
    db = connect(path)
    start.wait()
    try:
        db.execute("INSERT INTO dock_status_events VALUES (?, ?, 'BREAKDOWN', ?, NULL, ?, ?)",
                   ('DEVT-RACE', dock_id, '2026-08-04T16:31:00+05:30', 'test',
                    '2026-08-04T16:31:00+05:30'))
        recorded.set()
    finally:
        db.close()


def _confirm_after_breakdown(path, hold_id, start, recorded, results):
    db = connect(path)
    start.wait()
    try:
        if not recorded.wait(10):
            raise RuntimeError('breakdown was not recorded')
        now = datetime.fromisoformat('2026-08-04T16:31:00+05:30')
        result = booking.confirm(db, hold_id, {'kind': 'DRIVER', 'id': 'DRV006'},
                                 'breakdown-confirm', clock=FixedClock(now))
        results.put((result.status, result.reasons, bool(result.fresh_options)))
    finally:
        db.close()


def test_breakdown_between_hold_and_confirmation(tmp_path):
    path = _setup(tmp_path)
    db = connect(path)
    baseline(db)
    driver = {'kind': 'DRIVER', 'id': 'DRV006'}
    offer = booking.offer_options(db, driver, 'SHP1006',
                                  datetime.fromisoformat('2026-08-04T16:30:00+05:30'), clock=FixedClock())
    held = booking.hold(db, offer.options[0].option_id, driver, 'breakdown-setup', clock=FixedClock())
    dock = db.execute('SELECT dock_id FROM appointment_slots WHERE slot_id=?', (held.slot_id,)).fetchone()[0]
    ctx = mp.get_context('spawn')
    start, recorded, results = ctx.Event(), ctx.Event(), ctx.Queue()
    processes = [ctx.Process(target=_record_breakdown, args=(path, dock, start, recorded)),
                 ctx.Process(target=_confirm_after_breakdown, args=(path, held.hold_id, start, recorded, results))]
    for process in processes:
        process.start()
    start.set()
    for process in processes:
        process.join(30)
        assert process.exitcode == 0
    status, reasons, fresh = results.get(timeout=5)
    assert status == 'STALE_OPTION' and 'DOCK_EVENT_BREAKDOWN' in reasons and fresh
    assert db.execute('SELECT state, appointment_id FROM slot_holds WHERE hold_id=?', (held.hold_id,)).fetchone() == ('RELEASED', None)
    check(db, '2026-08-04T16:35:00+05:30')
    db.close()
