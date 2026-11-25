"""Separate OS processes race through the real booking workflow (not just the index).

1. Six drivers, each with their own shipment, hold the same slot at once: exactly one HELD, the rest get
   a clean refusal with fresh options, and no process crashes.
2. Four processes confirm the same hold with different keys: exactly one appointment is created.
"""
import multiprocessing as mp
import shutil
import sqlite3
from pathlib import Path

from setuhaul.clock import FixedClock
from setuhaul.db.migrate import migrate
from check_invariants import baseline, check

ROOT = Path(__file__).resolve().parents[2]
RIVALS = [('SHP1006', 'DRV006'), ('SHP1007', 'DRV007'), ('SHP1012', 'DRV012'),
          ('SHP1003', 'DRV003'), ('SHP1004', 'DRV004'), ('SHP1009', 'DRV009')]
# SHP1013 is not a rival: its snapshot request is still pending (deadline 16:45), so it may not hold another slot.


def _hold(path, option_id, driver, start, results):
    from setuhaul import booking
    from setuhaul.db.connection import connect
    db = connect(path)
    start.wait()
    try:
        r = booking.hold(db, option_id, {'kind': 'DRIVER', 'id': driver}, f'race-hold-{driver}', clock=FixedClock())
        results.put((r.status, bool(r.fresh_options and r.fresh_options.options)))
    except Exception as exc:  # any crash fails the test
        results.put(('CRASH', repr(exc)))
    finally:
        db.close()


def _confirm(path, hold_id, n, start, results):
    from setuhaul import booking
    from setuhaul.db.connection import connect
    db = connect(path)
    start.wait()
    try:
        r = booking.confirm(db, hold_id, {'kind': 'DRIVER', 'id': 'DRV006'}, f'race-confirm-{n}', clock=FixedClock())
        results.put((r.status, None))
    except Exception as exc:
        results.put(('CRASH', repr(exc)))
    finally:
        db.close()


def _race(target, args_list):
    ctx = mp.get_context('spawn')
    start, results = ctx.Event(), ctx.Queue()
    procs = [ctx.Process(target=target, args=(*args, start, results)) for args in args_list]
    for p in procs:
        p.start()
    start.set()
    for p in procs:
        p.join(60)
        assert p.exitcode == 0
    return [results.get(timeout=5) for _ in procs]


def _setup(tmp_path):
    path = tmp_path / 'race.db'
    shutil.copyfile(ROOT / 'data/source/setuhaul_freight_operations.db', path)
    m = sqlite3.connect(path)
    migrate(m)
    m.close()
    return str(path)


def test_many_drivers_one_slot_one_winner(tmp_path):
    from setuhaul import booking
    from setuhaul.db.connection import connect
    from datetime import datetime
    path = _setup(tmp_path)
    db = connect(path)
    baseline(db)
    picks = []
    for shipment, driver in RIVALS:
        offer = booking.offer_options(db, {'kind': 'DRIVER', 'id': driver}, shipment,
                                      datetime.fromisoformat('2026-08-04T16:30:00+05:30'), clock=FixedClock())
        option = next(o for o in offer.options if o.slot_id == 'SLOT-JAI-010')
        picks.append((path, option.option_id, driver))
    outcomes = _race(_hold, picks)
    statuses = sorted(s for s, _ in outcomes)
    assert 'CRASH' not in statuses, outcomes
    assert statuses.count('HELD') == 1
    assert all(s in ('STALE_OPTION', 'TAKEN') for s in statuses if s != 'HELD')
    assert all(fresh for s, fresh in outcomes if s != 'HELD')
    assert db.execute("SELECT count(*) FROM slot_holds WHERE slot_id='SLOT-JAI-010' AND state='HELD'").fetchone()[0] == 1
    assert db.execute("SELECT count(*) FROM booking_events WHERE to_state='HELD'").fetchone()[0] == 1
    check(db)
    db.close()


def test_parallel_confirms_create_one_appointment(tmp_path):
    from setuhaul import booking
    from setuhaul.db.connection import connect
    from datetime import datetime
    path = _setup(tmp_path)
    db = connect(path)
    baseline(db)
    offer = booking.offer_options(db, {'kind': 'DRIVER', 'id': 'DRV006'}, 'SHP1006',
                                  datetime.fromisoformat('2026-08-04T16:30:00+05:30'), clock=FixedClock())
    h = booking.hold(db, offer.options[0].option_id, {'kind': 'DRIVER', 'id': 'DRV006'}, 'setup-hold', clock=FixedClock())
    outcomes = _race(_confirm, [(path, h.hold_id, n) for n in range(4)])
    statuses = sorted(s for s, _ in outcomes)
    assert statuses == ['CONFIRMED'] + ['ILLEGAL_TRANSITION'] * 3, outcomes
    assert db.execute("""SELECT count(*) FROM appointments WHERE shipment_id='SHP1006'
        AND appointment_status='CONFIRMED' AND is_current=1""").fetchone()[0] == 1
    assert db.execute("SELECT count(*) FROM appointments WHERE shipment_id='SHP1006'").fetchone()[0] == 2
    check(db)
    db.close()
