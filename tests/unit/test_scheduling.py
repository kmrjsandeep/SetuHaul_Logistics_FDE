from datetime import datetime, timedelta, timezone
import pytest
from pydantic import ValidationError
from setuhaul.scheduling import Interval, Snapshot, Truck, propose

T = datetime(2026, 8, 4, 10, tzinfo=timezone.utc)

def test_priority_release_blocking_and_replay():
    slots = tuple(Interval(dock='D1', start=T + timedelta(hours=i), end=T + timedelta(hours=i+1)) for i in range(3))
    low = Truck(shipment='low', available=T, confidence='HIGH', minutes=60, priority='LOW', compatible_docks=('D1',))
    high = Truck(shipment='high', available=T + timedelta(minutes=30), confidence='LOW', minutes=60, priority='HIGH', compatible_docks=('D1',))
    snap = Snapshot(now=T, slots=slots, blocked=(slots[0],), trucks=(low, high), last_start=T+timedelta(hours=2))
    assert [a.shipment for a in propose(snap).assignments] == ['high', 'low']
    checked_in = high.model_copy(update={'available': T + timedelta(hours=2)})
    after = snap.model_copy(update={'trucks': (low, checked_in)})
    assert [a.shipment for a in propose(after).assignments] == ['low', 'high']
    assert propose(snap, 'fifo').assignments[0].shipment == 'low'

def test_structured_validation_and_no_fit():
    with pytest.raises(ValidationError):
        Snapshot.model_validate('free text')
    with pytest.raises(ValidationError):
        Interval(dock='D1', start=T, end=T)
    truck = Truck(shipment='x', available=T, confidence='LOW', minutes=90, priority='HIGH', compatible_docks=('D2',))
    snap = Snapshot(now=T, slots=(Interval(dock='D1', start=T, end=T+timedelta(hours=1)),), trucks=(truck,), last_start=T)
    assert propose(snap).unscheduled == ('x',)

def test_snapshot_comparison_and_illustrative_replay():
    # 11:20 IST represented in UTC; two available starts at 12:00 and 13:00 IST.
    now = datetime(2026, 8, 4, 5, 50, tzinfo=timezone.utc)
    slots = tuple(Interval(dock=d, start=now + timedelta(minutes=m), end=now + timedelta(minutes=m+60)) for m in (40, 100) for d in ('D1', 'D2'))
    # D1 at noon is occupied by another confirmed booking.
    truck = Truck(shipment='SHP1012', available=now-timedelta(minutes=10), confidence='HIGH', minutes=45, priority='NORMAL', compatible_docks=('D1', 'D2'))
    snap = Snapshot(now=now, slots=slots, blocked=(slots[0],), trucks=(truck,), last_start=now+timedelta(hours=10))
    for rule in ('dispatch', 'fifo', 'appointment', 'priority'):
        a = propose(snap, rule).assignments[0]
        assert (a.dock, a.start, (a.start-truck.available).total_seconds()/60) == ('D2', now+timedelta(minutes=40), 50)
    later = truck.model_copy(update={'available': now+timedelta(minutes=70)})
    assert (propose(snap.model_copy(update={'trucks': (later,)})).assignments[0].dock, propose(snap.model_copy(update={'trucks': (later,)})).assignments[0].start) == ('D1', now+timedelta(minutes=100))
    checked_in = truck.model_copy(update={'available': now+timedelta(minutes=45)})
    after = snap.model_copy(update={'now': now+timedelta(minutes=45), 'trucks': (checked_in,)})
    assert (propose(after).assignments[0].dock, propose(after).assignments[0].start) == ('D1', now+timedelta(minutes=100))


def test_rules_differ_under_competition_and_blocked_never_used():
    # Added in review: two trucks, one 60-minute slot; each rule picks its own winner.
    slots = (Interval(dock='D1', start=T, end=T + timedelta(hours=1)),)
    early_low = Truck(shipment='early', available=T - timedelta(hours=1), confidence='HIGH', minutes=60, priority='LOW', compatible_docks=('D1',), due_start=T, due_end=T + timedelta(hours=9))
    urgent = Truck(shipment='urgent', available=T, confidence='HIGH', minutes=60, priority='NORMAL', compatible_docks=('D1',), due_start=T, due_end=T + timedelta(hours=2))
    high = Truck(shipment='high', available=T, confidence='HIGH', minutes=60, priority='HIGH', compatible_docks=('D1',), due_start=T, due_end=T + timedelta(hours=12))
    snap = Snapshot(now=T, slots=slots, trucks=(early_low, urgent, high), last_start=T)
    pick = lambda r: propose(snap, r).assignments[0].shipment
    assert (pick('fifo'), pick('appointment'), pick('priority'), pick('dispatch')) == ('early', 'urgent', 'high', 'high')
    blocked = snap.model_copy(update={'blocked': slots})
    assert propose(blocked).assignments == ()


def test_metrics_count_wait_misses_changes_violations_and_utilisation():
    from setuhaul.scheduling import metrics
    slots = tuple(Interval(dock='D1', start=T + timedelta(hours=i), end=T + timedelta(hours=i+1)) for i in range(2))
    low = Truck(shipment='low', available=T-timedelta(minutes=10), confidence='HIGH', minutes=60,
                priority='LOW', compatible_docks=('D1',), due_start=T, due_end=T+timedelta(hours=1),
                told_dock='D1', told_start=T+timedelta(hours=1), booking_status='PENDING_CONFIRMATION')
    high = Truck(shipment='high', available=T, confidence='HIGH', minutes=60, priority='HIGH', compatible_docks=('D1',))
    snap = Snapshot(now=T, slots=slots, trucks=(low, high), last_start=slots[-1].start)
    m = metrics(snap, propose(snap, 'fifo'))
    assert (m.waiting_minutes, m.missed_appointments, m.schedule_changes, m.priority_violations, m.dock_utilisation) == (60, 0, 1, 1, 1)
    m = metrics(snap, propose(snap))
    assert (m.waiting_minutes, m.missed_appointments, m.schedule_changes, m.priority_violations) == (60, 1, 0, 0)
    blocked = snap.model_copy(update={'blocked': (slots[0],)})
    m = metrics(blocked, propose(blocked))
    assert (m.missed_appointments, m.dock_utilisation) == (1, 1)


@pytest.mark.parametrize('status', ['CONFIRMED', 'IN_PROGRESS', 'HELD'])
def test_protected_status_cannot_be_a_movable_candidate(status):
    with pytest.raises(ValidationError):
        Truck(shipment='protected', booking_status=status, available=T, confidence='HIGH', minutes=60,
              priority='HIGH', compatible_docks=('D1',))


def test_real_comparison_protects_work_and_pending_moves_are_penalised():
    from setuhaul.scheduling import metrics, overlaps
    from setuhaul.scheduling.comparison import real_snapshot
    snap = real_snapshot()
    assert {t.shipment for t in snap.trucks} == {'SHP1012', 'SHP1013', 'SHP1014'}
    assert all(t.booking_status == 'PENDING_CONFIRMATION' for t in snap.trucks if t.shipment != 'SHP1012')
    for rule in ('dispatch', 'fifo', 'appointment', 'priority'):
        result = propose(snap, rule)
        assert metrics(snap, result).schedule_changes == 2
        assert all(not overlaps(Interval(dock=a.dock, start=a.start, end=a.end), b)
                   for a in result.assignments for b in snap.blocked)
    assert propose(snap, 'fifo').assignments[0].shipment == 'SHP1013'
    assert propose(snap).assignments[0].shipment == 'SHP1014'


def test_change_penalty_breaks_equal_priority_and_due_ties():
    slot = Interval(dock='D1', start=T, end=T+timedelta(hours=1))
    common = dict(available=T, confidence='HIGH', minutes=60, priority='NORMAL', compatible_docks=('D1',),
                  booking_status='PENDING_CONFIRMATION')
    changed = Truck(shipment='a', told_dock='D2', told_start=T, **common)
    unchanged = Truck(shipment='z', told_dock='D1', told_start=T, **common)
    assert propose(Snapshot(now=T, slots=(slot,), trucks=(changed, unchanged), last_start=T)).assignments[0].shipment == 'z'
