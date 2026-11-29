"""Booking layer against a migrated copy of the snapshot: every transition, illegal moves, expiry,
idempotent repeats, stale options, the unique-index last line of defence and the PENDING path."""
import json
import shutil
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from setuhaul import booking as b
from setuhaul import capacity
from setuhaul.booking import service
from setuhaul.clock import FixedClock
from setuhaul.db.connection import connect
from setuhaul.db.migrate import migrate

ROOT = Path(__file__).resolve().parents[2]
D = lambda t: datetime.fromisoformat('2026-08-04T' + t + ':00+05:30')
DRV = lambda i: {'kind': 'DRIVER', 'id': i}
COORD = {'kind': 'COORDINATOR', 'id': 'COORD1'}
WH = {'kind': 'WAREHOUSE', 'id': 'WH-JAI'}


import sys as _sys
_sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pg_support


@pytest.fixture
def path(tmp_path):
    if pg_support.enabled():  # same tests, real Postgres
        url = pg_support.fresh_database('booking')
        yield url
        pg_support.drop_database(url)
        return
    p = tmp_path / 'booking.db'
    shutil.copyfile(ROOT / 'data/source/setuhaul_freight_operations.db', p)
    m = sqlite3.connect(p)
    migrate(m)
    m.close()
    yield p


@pytest.fixture
def db(path):
    conn = connect(path)
    yield conn
    conn.close()


@pytest.fixture
def clock():
    return FixedClock()


def q(db, sql, args=()):
    return db.execute(sql, args).fetchall()


def appt(db, aid):
    cur = db.execute('SELECT * FROM appointments WHERE appointment_id=?', (aid,))
    return dict(zip([c[0] for c in cur.description], cur.fetchone()))


def events(db, **where):
    sql = 'SELECT from_state, to_state, actor, reason, before_json, after_json FROM booking_events'
    if where:
        sql += ' WHERE ' + ' AND '.join(f'{k}=?' for k in where)
    return q(db, sql + ' ORDER BY rowid', tuple(where.values()))


def offer(db, clock, shipment='SHP1006', driver='DRV006', arrival='16:30', **kw):
    return b.offer_options(db, DRV(driver), shipment, D(arrival), clock=clock, **kw)


def held(db, clock, shipment='SHP1006', driver='DRV006', key='hold-key-1', n=0):
    options = offer(db, clock, shipment, driver)
    result = b.hold(db, options.options[n].option_id, DRV(driver), key, clock=clock)
    assert result.status == 'HELD', result
    return result


# ------------------------------------------------------------- offer, hold, confirm

def test_offer_reserves_nothing_and_is_versioned(db, clock):
    first = offer(db, clock)
    # The first transaction only gives the two snapshot requests their deadline (founder decision 19).
    assert q(db, 'SELECT appointment_id, actor FROM booking_events ORDER BY appointment_id') == \
        [('APT1013A', 'SYSTEM:clock'), ('APT1014A', 'SYSTEM:clock')]
    second = offer(db, clock)
    assert first.options and second.option_version == first.option_version + 1
    assert q(db, 'SELECT count(*) FROM slot_holds')[0][0] == 0
    assert q(db, 'SELECT count(*) FROM booking_events')[0][0] == 2
    assert 'none is reserved' in first.message


def test_hold_then_confirm_replaces_old_appointment_atomically(db, clock):
    h = held(db, clock)
    assert h.expires_at == D('16:35') and h.slot_id == 'SLOT-JAI-010' and '16:35' in h.message
    assert events(db, hold_id=h.hold_id)[0][:3] == ('OFFERED', 'HELD', 'DRIVER:DRV006')
    clock.advance(timedelta(minutes=1))
    c = b.confirm(db, h.hold_id, DRV('DRV006'), 'confirm-key-1', clock=clock)
    assert c.status == 'CONFIRMED' and c.replaced_appointment_id == 'APT1006'
    assert 'Booked: dock D1 at 17:00' in c.message and 'earlier slot at 10:00' in c.message
    new, old = appt(db, c.appointment_id), appt(db, 'APT1006')
    assert (new['appointment_status'], new['is_current'], new['replaced_appointment_id']) == ('CONFIRMED', 1, 'APT1006')
    assert new['booking_source'] == 'DRIVER_CHAT' and new['confirmed_at'] == '2026-08-04T16:31:00+05:30'
    # History preserved: the old row still exists, no longer current, with the reason.
    assert (old['appointment_status'], old['is_current']) == ('CANCELLED', 0)
    assert old['cancellation_reason'] == f'Replaced by {c.appointment_id}' and old['warehouse_confirmation_ref'] == 'WH-JAI-9006'
    assert q(db, 'SELECT state, appointment_id FROM slot_holds WHERE hold_id=?', (h.hold_id,)) == [('CONVERTED', c.appointment_id)]
    trail = [(e[0], e[1]) for e in events(db, shipment_id='SHP1006')]
    assert trail == [('OFFERED', 'HELD'), ('HELD', 'CONVERTED'), ('HELD', 'CONFIRMED'), ('CONFIRMED', 'CANCELLED')]
    last = events(db, appointment_id='APT1006')[-1]
    assert json.loads(last[4])['appointment_status'] == 'CONFIRMED' and json.loads(last[5])['appointment_status'] == 'CANCELLED'


def test_first_booking_without_current_appointment(db, clock):
    db.execute("UPDATE appointments SET appointment_status='CANCELLED', is_current=0 WHERE appointment_id='APT1007'")
    h = held(db, clock, 'SHP1007', 'DRV007')
    c = b.confirm(db, h.hold_id, DRV('DRV007'), 'confirm-key-1', clock=clock)
    assert c.status == 'CONFIRMED' and c.replaced_appointment_id is None and appt(db, c.appointment_id)['is_current'] == 1


def test_coordinator_may_act_for_driver(db, clock):
    options = offer(db, clock)
    h = b.hold(db, options.options[0].option_id, COORD, 'coord-hold-1', clock=clock)
    c = b.confirm(db, h.hold_id, COORD, 'coord-conf-1', clock=clock)
    assert c.status == 'CONFIRMED' and appt(db, c.appointment_id)['booking_source'] == 'MANUAL_OVERRIDE'


# ------------------------------------------------------------- ownership

def test_driver_can_only_touch_own_shipments(db, clock):
    options = offer(db, clock)
    assert offer(db, clock, 'SHP1006', 'DRV007').reasons == ['NOT_ALLOWED']
    stranger = b.hold(db, options.options[0].option_id, DRV('DRV007'), 'stranger-1', clock=clock)
    assert stranger.status == 'NOT_ALLOWED' and stranger.shipment_id is None
    assert q(db, 'SELECT count(*) FROM slot_holds')[0][0] == 0
    h = b.hold(db, options.options[0].option_id, DRV('DRV006'), 'hold-key-1', clock=clock)
    for result in (b.confirm(db, h.hold_id, DRV('DRV007'), 'stranger-2', clock=clock),
                   b.release(db, h.hold_id, DRV('DRV007'), 'stranger-3', clock=clock),
                   b.cancel(db, 'APT1006', DRV('DRV007'), 'stranger-4', 'not mine', clock=clock)):
        assert result.status == 'NOT_ALLOWED'
    assert appt(db, 'APT1006')['appointment_status'] == 'CONFIRMED'
    # DRV007 drives two shipments; the second one is theirs.
    assert offer(db, clock, 'SHP1016', 'DRV007').options
    assert b.approve(db, 'APT1006', DRV('DRV006'), 'self-approve', clock=clock).status == 'NOT_ALLOWED'
    assert b.mark_no_show(db, 'APT1006', DRV('DRV006'), 'self-noshow', clock=clock).status == 'NOT_ALLOWED'


# ------------------------------------------------------------- idempotency

def test_idempotent_repeats_return_first_result(db, clock):
    options = offer(db, clock)
    first = b.hold(db, options.options[0].option_id, DRV('DRV006'), 'hold-key-1', clock=clock)
    clock.advance(timedelta(minutes=1))
    assert b.hold(db, options.options[0].option_id, DRV('DRV006'), 'hold-key-1', clock=clock) == first
    assert q(db, 'SELECT count(*) FROM slot_holds')[0][0] == 1
    c1 = b.confirm(db, first.hold_id, DRV('DRV006'), 'confirm-key-1', clock=clock)
    c2 = b.confirm(db, first.hold_id, DRV('DRV006'), 'confirm-key-1', clock=clock)
    assert c1 == c2 and c1.status == 'CONFIRMED'
    assert q(db, "SELECT count(*) FROM appointments WHERE shipment_id='SHP1006'")[0][0] == 2
    assert len(events(db, shipment_id='SHP1006')) == 4
    # A different key for the same converted hold is a new request: an illegal transition, not a second booking.
    assert b.confirm(db, first.hold_id, DRV('DRV006'), 'confirm-key-2', clock=clock).status == 'ILLEGAL_TRANSITION'


def test_same_key_different_payload_rejected(db, clock):
    options = offer(db, clock)
    b.hold(db, options.options[0].option_id, DRV('DRV006'), 'hold-key-1', clock=clock)
    clash = b.hold(db, options.options[1].option_id, DRV('DRV006'), 'hold-key-1', clock=clock)
    assert clash.status == 'IDEMPOTENCY_CONFLICT' and not clash.ok
    assert q(db, "SELECT slot_id FROM slot_holds WHERE state='HELD'") == [(options.options[0].slot_id,)]


def test_first_failure_is_also_replayed(db, clock):
    options = offer(db, clock)
    offer(db, clock)  # supersedes the first set
    first = b.hold(db, options.options[0].option_id, DRV('DRV006'), 'hold-key-1', clock=clock)
    assert first.status == 'STALE_OPTION'
    assert b.hold(db, options.options[0].option_id, DRV('DRV006'), 'hold-key-1', clock=clock) == first


def test_invalid_inputs_rejected():
    db = sqlite3.connect(':memory:', isolation_level=None)
    with pytest.raises(ValidationError):
        b.hold(db, 'OPT-1', DRV('DRV006'), 'short', clock=FixedClock())
    with pytest.raises(ValidationError):
        b.hold(db, "x'; DROP TABLE appointments;--", DRV('DRV006'), 'long-enough-key', clock=FixedClock())
    with pytest.raises(ValidationError):
        b.hold(db, 'OPT-1', {'kind': 'ADMIN', 'id': 'x'}, 'long-enough-key', clock=FixedClock())


# ------------------------------------------------------------- stale options and expiry

def test_option_taken_by_another_driver_gets_fresh_options(db, clock):
    a, c = offer(db, clock), offer(db, clock, 'SHP1007', 'DRV007')
    slot = a.options[0].slot_id
    same = next(o for o in c.options if o.slot_id == slot)  # HIGH is weighing it: still offered to NORMAL, marked, last
    assert same.priority_contested and c.options[-1] == same
    assert b.hold(db, a.options[0].option_id, DRV('DRV006'), 'hold-key-1', clock=clock).status == 'HELD'
    loser = b.hold(db, same.option_id, DRV('DRV007'), 'hold-key-2', clock=clock)
    assert loser.status == 'STALE_OPTION' and 'LIVE_HOLD' in loser.reasons
    assert loser.fresh_options.options and slot not in {o.slot_id for o in loser.fresh_options.options}
    assert 'fresh options' in loser.message


def test_superseded_option_set_is_stale(db, clock):
    old = offer(db, clock)
    offer(db, clock)
    result = b.hold(db, old.options[0].option_id, DRV('DRV006'), 'hold-key-1', clock=clock)
    assert result.status == 'STALE_OPTION' and result.reasons == ['OPTION_SET_SUPERSEDED']
    assert result.fresh_options.option_version == old.option_version + 2


def test_recheck_at_confirm_releases_hold_and_keeps_old_booking(db, clock):
    h = held(db, clock)
    db.execute("INSERT INTO dock_status_events VALUES ('DEVT-T','DOCK-JAI-D1','BREAKDOWN','2026-08-04T16:31:00+05:30',NULL,'test','2026-08-04T16:31:00+05:30')")
    result = b.confirm(db, h.hold_id, DRV('DRV006'), 'confirm-key-1', clock=clock)
    assert result.status == 'STALE_OPTION' and 'DOCK_EVENT_BREAKDOWN' in result.reasons
    assert all(o.dock_id != 'DOCK-JAI-D1' for o in result.fresh_options.options)
    assert q(db, 'SELECT state FROM slot_holds WHERE hold_id=?', (h.hold_id,)) == [('RELEASED',)]
    assert appt(db, 'APT1006')['appointment_status'] == 'CONFIRMED'


def test_hold_expires_after_five_minutes(db, clock):
    h = held(db, clock)
    clock.advance(timedelta(minutes=4, seconds=59))
    assert b.expire_holds(db, clock) == []
    clock.advance(timedelta(seconds=1))
    notices = b.expire_holds(db, clock)
    assert [(n.hold_id, n.status, n.driver_id) for n in notices] == [(h.hold_id, 'EXPIRED', 'DRV006')]
    assert b.expire_holds(db, clock) == []
    late = b.confirm(db, h.hold_id, DRV('DRV006'), 'confirm-key-1', clock=clock)
    assert late.status == 'EXPIRED' and late.fresh_options.options
    assert events(db, hold_id=h.hold_id)[-1][:3] == ('HELD', 'EXPIRED', 'SYSTEM:clock')


def test_expired_hold_is_swept_by_next_transaction(db, clock):
    h = held(db, clock)
    clock.advance(timedelta(minutes=6))
    other = offer(db, clock, 'SHP1007', 'DRV007')  # the offer transaction expires the stale hold first
    freed = next(o for o in other.options if o.slot_id == h.slot_id)
    assert q(db, 'SELECT state FROM slot_holds WHERE hold_id=?', (h.hold_id,)) == [('EXPIRED',)]
    assert b.hold(db, freed.option_id, DRV('DRV007'), 'hold-key-2', clock=clock).status == 'HELD'


# ------------------------------------------------------------- last line of defence

def _stale_recheck(monkeypatch, db, clock, shipment, **ignore):
    """Freeze the feasibility answer so the unique index, not the recheck, has to refuse the write."""
    frozen = {}
    real = capacity.feasible_slots

    def fake(shipment_id, *args, **kwargs):
        if shipment_id == shipment and 'result' in frozen:
            return frozen['result']
        return real(shipment_id, *args, **kwargs)
    frozen['result'] = real(shipment, D('16:30'), db=db, clock=clock, **ignore)
    monkeypatch.setattr(service.capacity, 'feasible_slots', fake)


def test_unique_index_refusal_on_hold_is_taken_not_crash(db, clock, monkeypatch):
    options = offer(db, clock, 'SHP1007', 'DRV007')
    _stale_recheck(monkeypatch, db, clock, 'SHP1007')
    db.execute("INSERT INTO slot_holds VALUES ('H-RIVAL', ?, 'SHP1006', 'DRV006', 'HELD', '2026-08-04T16:30:00+05:30', '2026-08-04T16:35:00+05:30', '1', NULL)",
               (options.options[0].slot_id,))
    result = b.hold(db, options.options[0].option_id, DRV('DRV007'), 'hold-key-1', clock=clock)
    assert result.status == 'TAKEN' and any('UNIQUE' in r for r in result.reasons)
    assert q(db, "SELECT hold_id FROM slot_holds WHERE state='HELD'") == [('H-RIVAL',)]
    assert events(db, shipment_id='SHP1007') == []
    assert b.hold(db, options.options[0].option_id, DRV('DRV007'), 'hold-key-1', clock=clock) == result


def test_unique_index_refusal_on_confirm_releases_hold(db, clock, monkeypatch):
    h = held(db, clock, 'SHP1007', 'DRV007')
    _stale_recheck(monkeypatch, db, clock, 'SHP1007', ignore_hold_ids={h.hold_id}, ignore_appointment_ids={'APT1007'})
    db.execute("""INSERT INTO appointments VALUES ('APT-RIVAL','SHP1006',?,'CONFIRMED','PLANNER',0,
        '2026-08-04T16:30:00+05:30',NULL,NULL,NULL,NULL,NULL,'2026-08-04T16:30:00+05:30')""", (h.slot_id,))
    result = b.confirm(db, h.hold_id, DRV('DRV007'), 'confirm-key-1', clock=clock)
    assert result.status == 'TAKEN' and result.fresh_options is not None
    assert appt(db, 'APT1007')['appointment_status'] == 'CONFIRMED' and appt(db, 'APT1007')['is_current'] == 1
    assert q(db, 'SELECT state FROM slot_holds WHERE hold_id=?', (h.hold_id,)) == [('RELEASED',)]


@pytest.mark.skipif(pg_support.enabled(), reason='SQLite busy-timeout behaviour; Postgres waits on the advisory lock instead')
def test_busy_database_raises_retryable_error(path, db, clock):
    options = offer(db, clock)
    blocker = connect(path)
    blocker.execute('BEGIN IMMEDIATE')
    db.execute('PRAGMA busy_timeout=50')
    try:
        with pytest.raises(b.BookingBusy):
            b.hold(db, options.options[0].option_id, DRV('DRV006'), 'hold-key-1', clock=clock)
    finally:
        blocker.execute('ROLLBACK')
        blocker.close()
    assert b.hold(db, options.options[0].option_id, DRV('DRV006'), 'hold-key-1', clock=clock).status == 'HELD'


# ------------------------------------------------------------- PENDING_CONFIRMATION special cases

def _pending(db, clock, shipment='SHP1009', driver='DRV009', **kw):
    options = offer(db, clock, shipment, driver, **kw)
    h = b.hold(db, options.options[0].option_id, DRV(driver), 'hold-key-p', clock=clock)
    clock.advance(timedelta(minutes=1))
    return b.confirm(db, h.hold_id, DRV(driver), 'confirm-key-p', clock=clock)


def test_critical_load_goes_pending_and_keeps_old_promise(db, clock):
    p = _pending(db, clock)
    assert p.status == 'PENDING_CONFIRMATION' and p.reasons == ['CRITICAL_LOAD']
    assert p.expires_at == D('16:46') and 'answer by 16:46' in p.message and 'stays until then' in p.message
    new, old = appt(db, p.appointment_id), appt(db, 'APT1009')
    assert (new['appointment_status'], new['is_current'], new['replaced_appointment_id']) == ('PENDING_CONFIRMATION', 0, 'APT1009')
    assert (old['appointment_status'], old['is_current']) == ('CONFIRMED', 1)
    assert q(db, 'SELECT status, expires_at FROM pending_confirmations WHERE appointment_id=?', (p.appointment_id,)) == \
        [('PENDING', '2026-08-04T16:46:00+05:30')]
    # The pending request occupies capacity.
    assert p.slot_id not in {o.slot_id for o in offer(db, clock, 'SHP1007', 'DRV007').options}
    # A second pick while one request waits is refused.
    again = offer(db, clock, 'SHP1009', 'DRV009')
    assert b.hold(db, again.options[0].option_id, DRV('DRV009'), 'hold-key-q', clock=clock).status == 'PENDING_EXISTS'


def test_approve_pending_replaces_old(db, clock):
    p = _pending(db, clock)
    assert b.approve(db, p.appointment_id, DRV('DRV009'), 'approve-key-1', clock=clock).status == 'NOT_ALLOWED'
    a = b.approve(db, p.appointment_id, WH, 'approve-key-1', warehouse_ref='WH-JAI-9999', clock=clock)
    assert a.status == 'CONFIRMED' and a.replaced_appointment_id == 'APT1009'
    new, old = appt(db, p.appointment_id), appt(db, 'APT1009')
    assert (new['appointment_status'], new['is_current'], new['warehouse_confirmation_ref']) == ('CONFIRMED', 1, 'WH-JAI-9999')
    assert (old['appointment_status'], old['is_current']) == ('CANCELLED', 0)
    assert q(db, 'SELECT status, decided_by FROM pending_confirmations WHERE appointment_id=?', (p.appointment_id,)) == \
        [('APPROVED', 'WAREHOUSE:WH-JAI')]
    assert b.approve(db, p.appointment_id, WH, 'approve-key-2', clock=clock).status == 'ILLEGAL_TRANSITION'
    assert b.reject(db, p.appointment_id, WH, 'reject-key-1', 'late', clock=clock).status == 'ILLEGAL_TRANSITION'


def test_reject_pending_keeps_old(db, clock):
    p = _pending(db, clock)
    r = b.reject(db, p.appointment_id, COORD, 'reject-key-1', 'dock crew unavailable', clock=clock)
    assert r.status == 'REJECTED' and 'earlier booking at 11:00 still stands' in r.message
    assert appt(db, p.appointment_id)['appointment_status'] == 'REJECTED'
    assert (appt(db, 'APT1009')['appointment_status'], appt(db, 'APT1009')['is_current']) == ('CONFIRMED', 1)


def test_pending_expires_after_fifteen_minutes(db, clock):
    p = _pending(db, clock)
    clock.advance(timedelta(minutes=14, seconds=59))
    # The two snapshot requests (deadline 16:45) lapse here; this request is not due yet.
    assert {n.appointment_id for n in b.expire_pending(db, clock)} == {'APT1013A', 'APT1014A'}
    clock.advance(timedelta(seconds=1))
    notices = b.expire_pending(db, clock)
    assert [(n.appointment_id, n.status) for n in notices] == [(p.appointment_id, 'EXPIRED')]
    assert 'not approved in time' in notices[0].message and 'still stands' in notices[0].message
    assert appt(db, p.appointment_id)['appointment_status'] == 'CANCELLED'
    assert appt(db, 'APT1009')['appointment_status'] == 'CONFIRMED'
    assert q(db, 'SELECT status FROM pending_confirmations WHERE appointment_id=?', (p.appointment_id,)) == [('EXPIRED',)]
    assert b.approve(db, p.appointment_id, WH, 'approve-key-1', clock=clock).status == 'EXPIRED'
    assert events(db, appointment_id=p.appointment_id)[-1][:3] == ('PENDING_CONFIRMATION', 'EXPIRED', 'SYSTEM:clock')


def test_approval_rechecks_capacity(db, clock):
    p = _pending(db, clock)
    db.execute("INSERT INTO dock_status_events VALUES ('DEVT-T',(SELECT dock_id FROM appointment_slots WHERE slot_id=?),'BREAKDOWN','2026-08-04T16:00:00+05:30',NULL,'test','2026-08-04T16:32:00+05:30')",
               (p.slot_id,))
    a = b.approve(db, p.appointment_id, COORD, 'approve-key-1', clock=clock)
    assert a.status == 'STALE_OPTION' and 'DOCK_EVENT_BREAKDOWN' in a.reasons
    assert appt(db, p.appointment_id)['appointment_status'] == 'REJECTED'
    assert appt(db, 'APT1009')['appointment_status'] == 'CONFIRMED'


def test_heavy_dock_change_goes_pending(db, clock):
    p = _pending(db, clock, 'SHP1016', 'DRV007')
    assert p.status == 'PENDING_CONFIRMATION' and 'REEFER_OR_HEAVY_DOCK_CHANGE' in p.reasons
    assert appt(db, p.appointment_id)['is_current'] == 1 and p.replaced_appointment_id is None


def test_start_after_last_new_start_time_goes_pending(db, clock):
    db.execute("INSERT INTO appointment_slots VALUES ('SLOT-JAI-T1','FAC-JAI-01','DOCK-JAI-D1','2026-08-04T21:15:00+05:30','2026-08-04T22:00:00+05:30','OPEN',NULL,'2026-08-04T16:00:00+05:30')")
    options = offer(db, clock, 'SHP1012', 'DRV012', arrival='21:01')
    option = next(o for o in options.options if o.slot_id == 'SLOT-JAI-T1')
    assert option.needs_human_approval
    h = b.hold(db, option.option_id, DRV('DRV012'), 'hold-key-1', clock=clock)
    c = b.confirm(db, h.hold_id, DRV('DRV012'), 'confirm-key-1', clock=clock)
    assert c.status == 'PENDING_CONFIRMATION' and c.reasons == ['START_AFTER_LAST_NEW_START_TIME_21:00']


def test_contradictory_data_goes_pending(db, clock):
    p = _pending(db, clock, 'SHP1006', 'DRV006', review_reasons=['driver says reefer; shipment record says dry'])
    assert p.status == 'PENDING_CONFIRMATION' and p.reasons[0].startswith('CONTRADICTORY_DATA')


def test_normal_load_on_standard_dock_confirms_automatically(db, clock):
    assert _pending(db, clock, 'SHP1006', 'DRV006').status == 'CONFIRMED'


# ------------------------------------------------------------- release, cancel, no-show, illegal moves

def test_release_and_illegal_hold_moves(db, clock):
    h = held(db, clock)
    again = offer(db, clock)
    assert b.hold(db, again.options[1].option_id, DRV('DRV006'), 'hold-key-2', clock=clock).status == 'HOLD_EXISTS'
    r = b.release(db, h.hold_id, DRV('DRV006'), 'release-key-1', clock=clock)
    assert r.status == 'RELEASED' and events(db, hold_id=h.hold_id)[-1][:2] == ('HELD', 'RELEASED')
    assert b.release(db, h.hold_id, DRV('DRV006'), 'release-key-2', clock=clock).reasons == ['HOLD_RELEASED']
    assert b.confirm(db, h.hold_id, DRV('DRV006'), 'confirm-key-1', clock=clock).status == 'ILLEGAL_TRANSITION'
    assert b.confirm(db, 'HLD-MISSING', COORD, 'confirm-key-2', clock=clock).status == 'NOT_ALLOWED'


def test_cancel_confirmed_and_pending(db, clock):
    c = b.cancel(db, 'APT1006', DRV('DRV006'), 'cancel-key-1', 'load delayed to tomorrow', clock=clock)
    assert c.status == 'CANCELLED' and appt(db, 'APT1006')['cancellation_reason'] == 'load delayed to tomorrow'
    assert b.cancel(db, 'APT1006', DRV('DRV006'), 'cancel-key-2', 'again', clock=clock).status == 'ILLEGAL_TRANSITION'
    assert b.cancel(db, 'APT1001', COORD, 'cancel-key-3', 'done already', clock=clock).reasons == ['APPOINTMENT_COMPLETED']
    assert b.cancel(db, 'APT1002', COORD, 'cancel-key-4', 'in dock', clock=clock).reasons == ['APPOINTMENT_IN_PROGRESS']
    p = _pending(db, clock)
    assert b.cancel(db, p.appointment_id, DRV('DRV009'), 'cancel-key-5', 'changed my mind', clock=clock).status == 'CANCELLED'
    assert q(db, 'SELECT status, decided_by FROM pending_confirmations WHERE appointment_id=?', (p.appointment_id,)) == \
        [('CANCELLED', 'DRIVER:DRV009')]
    assert appt(db, 'APT1009')['appointment_status'] == 'CONFIRMED'


def test_no_show_rules(db, clock):
    assert b.mark_no_show(db, 'APT1020', WH, 'noshow-key-1', clock=clock).reasons == ['NO_SHOW_GRACE_NOT_PASSED']
    assert b.mark_no_show(db, 'APT1003', WH, 'noshow-key-2', clock=clock).reasons == ['CHECKED_IN']
    assert b.mark_no_show(db, 'APT1013A', WH, 'noshow-key-3', clock=clock).reasons == ['APPOINTMENT_PENDING_CONFIRMATION']
    late = FixedClock(D('10:29'))
    assert b.mark_no_show(db, 'APT1006', WH, 'noshow-key-4', clock=late).reasons == ['NO_SHOW_GRACE_NOT_PASSED']
    n = b.mark_no_show(db, 'APT1006', b.SYSTEM, 'noshow-key-5', clock=FixedClock(D('10:30')))
    assert n.status == 'NO_SHOW' and 'within 30 minutes' in n.message
    assert (appt(db, 'APT1006')['appointment_status'], appt(db, 'APT1006')['is_current']) == ('NO_SHOW', 0)
    assert events(db, appointment_id='APT1006')[-1][:3] == ('CONFIRMED', 'NO_SHOW', 'SYSTEM:clock')


def test_every_change_has_an_append_only_event(db, clock):
    h = held(db, clock)
    b.confirm(db, h.hold_id, DRV('DRV006'), 'confirm-key-1', clock=clock)
    _pending(db, clock)
    rows = q(db, "SELECT actor, occurred_at, reason, to_state, idempotency_key FROM booking_events WHERE actor != 'SYSTEM:clock'")
    assert len(rows) == 7 and all(r[0] and r[1] and r[2] and r[3] and r[4] for r in rows)
    system = q(db, "SELECT occurred_at, reason, to_state FROM booking_events WHERE actor = 'SYSTEM:clock'")
    assert len(system) == 2 and all(r[0] and r[1] and r[2] for r in system)
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("UPDATE booking_events SET reason='edited'")


# ------------------------------------------------------------- snapshot requests with no deadline (founder decision 19)

def test_snapshot_pending_requests_get_a_deadline_once(db, clock):
    assert q(db, 'SELECT count(*) FROM pending_confirmations')[0][0] == 0
    assert b.expire_pending(db, clock) == []
    rows = q(db, 'SELECT appointment_id, requested_at, expires_at, status FROM pending_confirmations ORDER BY appointment_id')
    assert rows == [('APT1013A', '2026-08-04T09:32:00+05:30', '2026-08-04T16:45:00+05:30', 'PENDING'),
                    ('APT1014A', '2026-08-04T09:52:00+05:30', '2026-08-04T16:45:00+05:30', 'PENDING')]
    ev = events(db, appointment_id='APT1013A')
    assert ev[0][:3] == ('PENDING_CONFIRMATION', 'PENDING_CONFIRMATION', 'SYSTEM:clock') and 'no deadline' in ev[0][3]
    # Running again (even later in the day) adds nothing and keeps the same deadline.
    b.expire_holds(db, clock)
    offer(db, clock)
    assert q(db, 'SELECT count(*) FROM pending_confirmations')[0][0] == 2
    assert len(events(db, appointment_id='APT1013A')) == 1
    # Until it lapses the slot still counts as requested and the driver cannot hold another.
    assert appt(db, 'APT1013A')['is_current'] == 1
    again = offer(db, clock, 'SHP1013', 'DRV013')
    assert b.hold(db, again.options[0].option_id, DRV('DRV013'), 'hold-key-l', clock=clock).status == 'PENDING_EXISTS'


def test_snapshot_pending_requests_expire_at_1645_and_driver_is_told(db, clock):
    b.expire_pending(db, clock)
    assert b.expire_pending(db, FixedClock(D('16:44'))) == []
    notices = b.expire_pending(db, FixedClock(D('16:45')))
    assert sorted((n.appointment_id, n.driver_id, n.status) for n in notices) == \
        [('APT1013A', 'DRV013', 'EXPIRED'), ('APT1014A', 'DRV014', 'EXPIRED')]
    assert all('not approved in time' in n.message and 'fresh options' in n.message for n in notices)
    a = appt(db, 'APT1013A')
    assert (a['appointment_status'], a['is_current']) == ('CANCELLED', 0)
    assert q(db, "SELECT status, decided_by FROM pending_confirmations WHERE appointment_id='APT1013A'") == \
        [('EXPIRED', 'SYSTEM:clock')]
    assert events(db, appointment_id='APT1013A')[-1][:3] == ('PENDING_CONFIRMATION', 'EXPIRED', 'SYSTEM:clock')
    # The slot is released and the driver can now pick a fresh option.
    fresh = offer(db, FixedClock(D('16:46')), 'SHP1013', 'DRV013')
    assert fresh.options
    assert b.hold(db, fresh.options[0].option_id, DRV('DRV013'), 'hold-key-l2', clock=FixedClock(D('16:46'))).status == 'HELD'


def test_snapshot_pending_requests_can_be_decided_before_expiry(db, clock):
    # The 11:00 slot is long past at 16:30, so approval re-checks and refuses it with fresh options.
    a = b.approve(db, 'APT1013A', COORD, 'approve-key-l', clock=clock)
    assert a.status == 'STALE_OPTION' and a.fresh_options is not None
    assert appt(db, 'APT1013A')['appointment_status'] == 'REJECTED'
    r = b.reject(db, 'APT1014A', WH, 'reject-key-l', 'slot already passed', clock=clock)
    assert r.status == 'REJECTED' and 'slot already passed' in r.message
    assert q(db, "SELECT status FROM pending_confirmations ORDER BY appointment_id") == [('REJECTED',), ('REJECTED',)]


# ------------------------------------------------------------- review fixes (U04-F)

def _notices(db, **where):
    sql = 'SELECT shipment_id, status, hold_id, appointment_id, delivered_at, attempts FROM driver_notices'
    if where:
        sql += ' WHERE ' + ' AND '.join(f'{k}=?' for k in where)
    return q(db, sql + ' ORDER BY rowid', tuple(where.values()))


def test_expiry_during_unrelated_operation_persists_notices_for_both_legacy_requests(db, clock):
    clock.advance(timedelta(minutes=16))  # past 16:45
    offer(db, clock, 'SHP1007', 'DRV007')  # unrelated driver; its transaction expires the legacy requests
    rows = _notices(db)
    assert {r[3] for r in rows} == {'APT1013A', 'APT1014A'} and all(r[1] == 'EXPIRED' and r[4] is None for r in rows)
    pending = b.undelivered_notices(db)
    assert len(pending) == 2 and all(n.fresh_options and n.fresh_options.option_version for n in pending)
    # A later sweep cannot expire them again, but the notices are still there to deliver.
    assert b.expire_pending(db, clock) == []
    seen = []
    assert b.sweep(db, seen.append, clock) == 2 and len(seen) == 2
    assert b.undelivered_notices(db) == []


def test_expiry_during_idempotent_operation_persists_notice_for_hold(db, clock):
    h = held(db, clock)
    clock.advance(timedelta(minutes=6))
    other = offer(db, clock, 'SHP1007', 'DRV007')
    b.hold(db, other.options[0].option_id, DRV('DRV007'), 'hold-key-2', clock=clock)  # _run path
    assert [(r[0], r[2]) for r in _notices(db, status='EXPIRED') if r[2]] == [('SHP1006', h.hold_id)]


def test_sweep_expires_and_delivers_with_retry(db, clock):
    h = held(db, clock)
    clock.advance(timedelta(minutes=5))
    calls = []

    def flaky(n):
        calls.append(n.notice_id)
        if len(calls) == 1:
            raise RuntimeError('chat offline')

    b.sweep(db, flaky, clock)
    mine = [r for r in _notices(db) if r[2] == h.hold_id][0]
    assert mine[4] is None and mine[5] == 1  # failed once, still undelivered
    assert db.execute('SELECT last_error FROM driver_notices WHERE hold_id=?', (h.hold_id,)).fetchone()[0] == 'chat offline'
    b.sweep(db, flaky, clock)  # retry
    mine = [r for r in _notices(db) if r[2] == h.hold_id][0]
    assert mine[4] is not None and mine[5] == 2
    n_before = len(calls)
    b.sweep(db, flaky, clock)
    assert len(calls) == n_before  # delivered once only
    assert len(q(db, 'SELECT 1 FROM driver_notices WHERE hold_id=?', (h.hold_id,))) == 1


def test_run_sweeper_loop_runs_and_stops(db, clock):
    h = held(db, clock)
    clock.advance(timedelta(minutes=6))
    got = []
    assert b.run_sweeper(db, got.append, clock, interval_seconds=0, max_cycles=2) == 2
    assert h.hold_id in {n.hold_id for n in got}


def test_idempotency_key_cannot_be_reused_across_operations(db, clock):
    h = held(db, clock, key='shared-key-1')
    reuse = b.confirm(db, h.hold_id, DRV('DRV006'), 'shared-key-1', clock=clock)
    assert reuse.status == 'IDEMPOTENCY_CONFLICT'
    assert q(db, 'SELECT state FROM slot_holds WHERE hold_id=?', (h.hold_id,)) == [('HELD',)]
    release = b.release(db, h.hold_id, DRV('DRV006'), 'shared-key-1', clock=clock)
    assert release.status == 'IDEMPOTENCY_CONFLICT'
    # Another actor may use the same string; keys are private to each actor.
    assert b.cancel(db, 'APT1006', COORD, 'shared-key-1', 'test', clock=clock).status == 'CANCELLED'


def test_empty_newer_option_set_makes_older_set_stale(db, clock):
    old = offer(db, clock)
    assert old.options
    empty = b.offer_options(db, DRV('DRV006'), 'SHP1006', D('16:30'), latest_finish=D('16:31'), clock=clock)
    assert empty.options == [] and empty.option_version == old.option_version + 1
    result = b.hold(db, old.options[0].option_id, DRV('DRV006'), 'hold-key-1', clock=clock)
    assert result.status == 'STALE_OPTION' and result.reasons == ['OPTION_SET_SUPERSEDED']
    assert q(db, 'SELECT count(*) FROM slot_holds')[0][0] == 0


def _rv(db, **where):
    ev = [e for e in events(db, **where) if e[5]]
    return json.loads(ev[-1][5])['revalidation']


def test_release_paths_revalidate_but_never_block(db, clock):
    # release of a feasible hold
    h = held(db, clock)
    assert b.release(db, h.hold_id, DRV('DRV006'), 'release-key-1', clock=clock).ok
    rv = _rv(db, hold_id=h.hold_id)
    assert rv['still_feasible'] is True and 'recheck: still feasible' in events(db, hold_id=h.hold_id)[-1][3]
    # release after the slot became unsafe (dock breakdown): still allowed, and the audit says why
    h2 = held(db, clock, key='hold-key-2')
    db.execute("INSERT INTO dock_status_events VALUES ('DEVT-R','DOCK-JAI-D1','BREAKDOWN','2026-08-04T16:31:00+05:30',NULL,'test','2026-08-04T16:31:00+05:30')")
    db.execute("INSERT INTO dock_status_events VALUES ('DEVT-R2','%s','BREAKDOWN','2026-08-04T16:31:00+05:30',NULL,'test','2026-08-04T16:31:00+05:30')"
               % q(db, 'SELECT dock_id FROM appointment_slots WHERE slot_id=?', (h2.slot_id,))[0][0])
    rel = b.release(db, h2.hold_id, DRV('DRV006'), 'release-key-2', clock=clock)
    assert rel.ok and rel.status == 'RELEASED'
    assert _rv(db, hold_id=h2.hold_id)['still_feasible'] is False


def test_cancel_reject_noshow_and_expiry_record_revalidation(db, clock):
    p = _pending(db, clock)
    assert b.reject(db, p.appointment_id, WH, 'reject-key-1', 'no room', clock=clock).ok
    assert 'still_feasible' in _rv(db, appointment_id=p.appointment_id)
    assert b.cancel(db, 'APT1006', DRV('DRV006'), 'cancel-key-1', 'changed plan', clock=clock).ok
    assert 'still_feasible' in _rv(db, appointment_id='APT1006')
    # expiry of a pending request is also revalidated, and the legacy expiry still frees capacity
    clock.advance(timedelta(minutes=16))
    b.expire_pending(db, clock)
    assert 'still_feasible' in _rv(db, appointment_id='APT1013A')
    assert q(db, "SELECT appointment_status FROM appointments WHERE appointment_id='APT1013A'") == [('CANCELLED',)]


def test_no_show_records_revalidation(db, clock):
    h = held(db, clock)
    c = b.confirm(db, h.hold_id, DRV('DRV006'), 'confirm-key-1', clock=clock)
    clock.advance(timedelta(hours=3))
    res = b.mark_no_show(db, c.appointment_id, WH, 'noshow-key-1', clock=clock)
    assert res.status == 'NO_SHOW'
    assert 'still_feasible' in _rv(db, appointment_id=c.appointment_id)
