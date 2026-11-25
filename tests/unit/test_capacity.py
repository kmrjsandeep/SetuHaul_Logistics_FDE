import sqlite3
from datetime import datetime
from pathlib import Path

import pytest

from setuhaul.capacity import Preferences, feasible_slots, rank_requests
from setuhaul.clock import FixedClock
from setuhaul.db.migrate import migrate

ROOT = Path(__file__).resolve().parents[2]
D = lambda t: datetime.fromisoformat('2026-08-04T' + t + ':00+05:30')


@pytest.fixture
def db():
    source = sqlite3.connect(ROOT / 'data/source/setuhaul_freight_operations.db')
    conn = sqlite3.connect(':memory:')
    source.backup(conn)
    source.close()
    migrate(conn)
    yield conn
    conn.close()


def check(db, shipment='SHP1006', arrival='11:20', now='09:00', **kw):
    return feasible_slots(shipment, D(arrival), db=db, clock=FixedClock(D(now)), **kw)


def codes(result):
    return {reason for slot in result.rejected for reason in slot.reasons}


def test_seeded_cases_and_compatibility(db):
    standard = check(db)
    assert standard.options and all(x.start >= D('11:20') for x in standard.options)
    reefer = check(db, 'SHP1010', '10:55')
    assert reefer.options and all(x.dock_id == 'DOCK-JAI-D5' for x in reefer.options)
    assert 'TEMPERATURE_INCOMPATIBLE' in codes(reefer)
    for shipment in ('SHP1016', 'SHP1011'):
        heavy = check(db, shipment, '12:00')
        assert heavy.options and all(x.dock_id == 'DOCK-JAI-D6' and (x.finish-x.start).seconds == 5400 for x in heavy.options)
        assert 'HEAVY_DOCK_REQUIRED' in codes(heavy)
    maintenance = check(db, 'SHP1015', '18:30')
    assert not maintenance.options and 'DOCK_EVENT_MAINTENANCE' in codes(maintenance)
    breakdown = check(db, 'SHP1005', '09:05')
    assert 'DOCK_EVENT_BREAKDOWN' in codes(breakdown)
    assert any(len(x.slot_ids) == 2 for x in breakdown.options)
    assert check(db, 'SHP1019', '16:00').reasons == ['SHIPMENT_CANCELLED']
    assert check(db, 'missing').reasons == ['SHIPMENT_NOT_FOUND']
    assert check(db, 'SHP1001').reasons == ['SHIPMENT_COMPLETED']


def test_constraints_and_ranking(db):
    result = check(db, latest_finish=D('13:00'), preferences=Preferences(checkin_buffer_min=50))
    assert 'BEFORE_READY' in codes(result) and 'LATEST_FINISH_EXCEEDED' in codes(result)
    assert all(x.finish <= D('13:00') for x in result.options)
    assert result.options == sorted(result.options, key=lambda x: (x.start, x.schedule_changes, x.dock_id, x.slot_id))
    assert [x.priority for x in rank_requests([check(db), check(db, 'SHP1014'), check(db, 'SHP1017')])] == ['CRITICAL', 'HIGH', 'LOW']
    assert 'AVAILABILITY_OCCUPIED' in codes(result)
    assert 'SLOT_BLOCKED' in codes(result)
    assert 'PROTECTED_IN_PROGRESS' in codes(result)


def test_rule_values_and_hours(db):
    db.execute("UPDATE facility_rules SET rule_value='10' WHERE rule_type='CHECKIN_EARLY_LIMIT_MIN'")
    result = check(db, preferences={'checkin_buffer_min': 20})
    assert not result.options and 'BEFORE_READY' in codes(result)
    db.execute("UPDATE facility_rules SET rule_value='20:00' WHERE rule_type='LAST_NEW_START_TIME'")
    db.execute("UPDATE facility_rules SET rule_value='60' WHERE rule_type='CHECKIN_EARLY_LIMIT_MIN'")
    result = check(db, arrival='20:00')
    assert any(x.start == D('21:00') and x.needs_human_approval for x in result.options)
    db.execute("UPDATE facilities SET close_time='20:30' WHERE facility_id='FAC-JAI-01'")
    assert 'OUTSIDE_OPERATING_HOURS' in codes(check(db, arrival='20:00'))
    db.execute("UPDATE facility_rules SET rule_value='5000' WHERE rule_type='HEAVY_DOCK_REQUIRED_KG'")
    assert not check(db).options
    assert 'HEAVY_DOCK_REQUIRED' in codes(check(db))


def test_hold_expiry_and_overlap(db):
    db.execute("INSERT INTO slot_holds VALUES ('h','SLOT-JAI-019','SHP1012','DRV012','HELD','2026-08-04T08:59:00+05:30','2026-08-04T09:05:00+05:30','v',NULL)")
    result = check(db)
    assert 'LIVE_HOLD' in next(x for x in result.rejected if x.slot_id == 'SLOT-JAI-019').reasons
    assert any(x.slot_id == 'SLOT-JAI-019' for x in check(db, now='09:05').options)


def test_capacity_reduction_inactive_and_read_only(db):
    before = db.total_changes
    result = check(db, 'SHP1005', '08:00', now='08:00')
    assert 'DOCK_EVENT_CAPACITY_REDUCTION' in codes(result)
    assert db.total_changes == before
    db.execute("UPDATE docks SET dock_status='INACTIVE' WHERE dock_id='DOCK-JAI-D2'")
    assert 'DOCK_INACTIVE' in codes(check(db))
    db.execute("UPDATE facilities SET active_flag=0 WHERE facility_id='FAC-JAI-01'")
    assert check(db).reasons == ['FACILITY_INACTIVE']


def test_missing_rules_and_connected_read_only(db):
    result = check(db, 'SHP1021', '14:00')
    assert not result.options and 'MISSING_RULE_HEAVY_DOCK_REQUIRED_KG' in codes(result)
    db.execute('PRAGMA query_only=ON')
    assert check(db).options


def test_protected_work_and_missing_checkin_time(db):
    assert check(db, 'SHP1002').reasons == ['SHIPMENT_IN_PROGRESS']
    db.execute("UPDATE facility_checkins SET unload_start_ts=NULL, dock_in_ts=NULL, gate_in_ts=NULL WHERE shipment_id='SHP1002'")
    result = check(db)
    d2 = [x for x in result.rejected if x.dock_id == 'DOCK-JAI-D2']
    assert d2 and all('PROTECTED_IN_PROGRESS_UNKNOWN_START' in x.reasons for x in d2)


def test_coverage_and_slot_status(db):
    # SHP1005 needs 75 minutes, so both one-hour slots must be available.
    db.execute("UPDATE appointment_slots SET slot_status='CLOSED' WHERE slot_id='SLOT-JAI-020'")
    result = check(db, 'SHP1005', '11:20')
    slot = next(x for x in result.rejected if x.slot_id == 'SLOT-JAI-019')
    assert slot.slot_ids == ['SLOT-JAI-019', 'SLOT-JAI-020']
    assert 'SLOT_CLOSED' in slot.reasons and 'AVAILABILITY_CLOSED' in slot.reasons
    db.execute("DELETE FROM appointment_slots WHERE slot_id='SLOT-JAI-020'")
    slot = next(x for x in check(db, 'SHP1005', '11:20').rejected if x.slot_id == 'SLOT-JAI-019')
    assert 'INSUFFICIENT_CONTIGUOUS_SLOTS' in slot.reasons


def test_approval_and_outside_waiting(db):
    result = check(db, 'SHP1006', '08:00', preferences={'checkin_buffer_min': 30})
    assert any(x.start == D('12:00') for x in result.options)
    assert all(x.needs_human_approval for x in check(db, 'SHP1009', '11:00').options)
    db.execute("UPDATE appointments SET appointment_status='CANCELLED', is_current=0 WHERE shipment_id='SHP1016'")
    heavy = check(db, 'SHP1016', '12:00')
    assert heavy.options and all(x.needs_human_approval for x in heavy.options)
    db.execute("UPDATE facility_rules SET rule_value='20:00' WHERE rule_type='LAST_NEW_START_TIME'")
    assert any(x.start == D('21:00') and x.needs_human_approval for x in check(db, arrival='20:00').options)


def test_overlapping_appointment_and_reefer_change(db):
    result = check(db, 'SHP1010', '10:55')
    assert any('ACTIVE_APPOINTMENT' in x.reasons for x in result.rejected)
    # A change to the reefer dock from a different current dock needs approval.
    db.execute("UPDATE appointments SET appointment_status='CANCELLED', is_current=0 WHERE shipment_id='SHP1010'")
    result = check(db, 'SHP1010', '10:55')
    assert result.options and all(x.needs_human_approval for x in result.options)
