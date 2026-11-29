import multiprocessing as mp
from datetime import datetime

from check_invariants import baseline, check
from setuhaul import booking
from setuhaul.clock import FixedClock
from setuhaul.db.connection import connect
from test_booking_race_multiprocess import _race, _setup
from test_repeated_race import _copy_row

ARRIVAL = datetime.fromisoformat('2026-08-04T16:30:00+05:30')


def _pick(path, option, driver, start, results):
    db = connect(path)
    start.wait()
    try:
        h = booking.hold(db, option, {'kind': 'DRIVER', 'id': driver}, f'cross-hold-{driver}', clock=FixedClock())
        if h.status == 'HELD':
            c = booking.confirm(db, h.hold_id, {'kind': 'DRIVER', 'id': driver}, f'cross-confirm-{driver}', clock=FixedClock())
            results.put((h.status, c.status))
        else:
            results.put((h.status, None))
    finally:
        db.close()


def _options(db, shipment, driver):
    return booking.offer_options(db, {'kind': 'DRIVER', 'id': driver}, shipment, ARRIVAL, clock=FixedClock()).options


def _cross(path, first, second, driver, start, gate, results):
    db = connect(path)
    actor = {'kind': 'DRIVER', 'id': driver}
    start.wait()
    try:
        held = booking.hold(db, first, actor, f'first-pick-{driver}', clock=FixedClock())
        gate.wait(timeout=10)
        crossed = booking.hold(db, second, actor, f'second-pick-{driver}', clock=FixedClock())
        confirmed = booking.confirm(db, held.hold_id, actor, f'confirm-pick-{driver}', clock=FixedClock())
        results.put((held.status, crossed.status, confirmed.status))
    finally:
        db.close()


def test_crossed_picks_on_two_slots(tmp_path):
    path = _setup(tmp_path)
    db = connect(path)
    baseline(db)
    # NORMAL first, then HIGH: priority never reorders a higher load's offer, so both see both slots.
    second = _options(db, 'SHP1007', 'DRV007')
    first = _options(db, 'SHP1006', 'DRV006')
    def option(options, slot):
        return next(o.option_id for o in options if o.slot_id == slot)
    ctx = mp.get_context('spawn')
    start, gate, results = ctx.Event(), ctx.Barrier(2), ctx.Queue()
    processes = [ctx.Process(target=_cross, args=(path, option(first, 'SLOT-JAI-010'), option(first, 'SLOT-JAI-011'), 'DRV006', start, gate, results)),
                 ctx.Process(target=_cross, args=(path, option(second, 'SLOT-JAI-011'), option(second, 'SLOT-JAI-010'), 'DRV007', start, gate, results))]
    for process in processes:
        process.start()
    start.set()
    for process in processes:
        process.join(30)
        assert process.exitcode == 0
    outcomes = [results.get(timeout=5) for _ in processes]
    assert outcomes == [('HELD', 'HOLD_EXISTS', 'CONFIRMED')] * 2
    check(db)
    db.close()


def test_adjacent_heavy_loads_do_not_overlap(tmp_path):
    path = _setup(tmp_path)
    db = connect(path)
    baseline(db)
    # A synthetic hour-spaced grid exposes the overlap between two 90-minute loads.
    db.execute("UPDATE appointment_slots SET slot_end_ts='2026-08-04T18:00:00+05:30' WHERE slot_id='SLOT-JAI-077'")
    db.execute("UPDATE appointment_slots SET slot_start_ts='2026-08-04T18:00:00+05:30', slot_end_ts='2026-08-04T19:00:00+05:30' WHERE slot_id='SLOT-JAI-078'")
    db.execute("UPDATE appointment_slots SET slot_start_ts='2026-08-04T19:00:00+05:30' WHERE slot_id='SLOT-JAI-079'")
    for n in range(2):
        _copy_row(db, 'drivers', 'driver_id', 'DRV006', {'driver_id': f'HEAVY-D{n}', 'phone': f'HEAVY-P{n}', 'licence_number': f'HEAVY-L{n}'})
        _copy_row(db, 'shipments', 'shipment_id', 'SHP1006', {'shipment_id': f'HEAVY-S{n}', 'driver_id': f'HEAVY-D{n}', 'order_reference': f'HEAVY-O{n}', 'required_dock_type': 'HEAVY', 'expected_unload_min': 90})
    opts = [_options(db, f'HEAVY-S{n}', f'HEAVY-D{n}') for n in range(2)]
    a = next(o.option_id for o in opts[0] if o.slot_id == 'SLOT-JAI-077')
    b = next(o.option_id for o in opts[1] if o.slot_id == 'SLOT-JAI-078')
    outcomes = _race(_pick, [(path, a, 'HEAVY-D0'), (path, b, 'HEAVY-D1')])
    assert sum(h == 'HELD' and c in ('CONFIRMED', 'PENDING_CONFIRMATION') for h, c in outcomes) == 1, outcomes
    assert sum(h in ('STALE_OPTION', 'TAKEN') for h, _ in outcomes) == 1, outcomes
    check(db)
    db.close()
