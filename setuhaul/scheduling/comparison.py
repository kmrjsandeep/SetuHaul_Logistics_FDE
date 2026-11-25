"""Reproduce the advisory scheduling comparison with the supplied seed data."""
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import Interval, Snapshot, Truck, metrics, propose

ROOT = Path(__file__).resolve().parents[2]
IST = timezone(timedelta(hours=5, minutes=30))
RULES = ('dispatch', 'fifo', 'appointment', 'priority')


def real_snapshot():
    db = sqlite3.connect(':memory:')
    db.executescript((ROOT / 'data/source/setuhaul_schema_and_seed.sql').read_text())
    now = datetime(2026, 8, 4, 16, 30, tzinfo=IST)
    end = now.replace(hour=21, minute=0)
    rows = db.execute("""SELECT shipment_id, priority_code, expected_unload_min, effective_eta_ts,
        eta_confidence, slot_start_ts, slot_end_ts, planned_dock_code
        FROM v_inbound_operational_state WHERE shipment_id IN ('SHP1012','SHP1013','SHP1014')
        ORDER BY shipment_id""").fetchall()
    trucks = tuple(Truck(shipment=r[0], booking_status='PENDING_CONFIRMATION' if r[5] else 'UNCOMMITTED', priority=r[1], minutes=r[2], available=datetime.fromisoformat(r[3]),
                         confidence=r[4], compatible_docks=('D1', 'D2', 'D4'),
                         due_start=datetime.fromisoformat(r[5]) if r[5] else None,
                         due_end=datetime.fromisoformat(r[6]) if r[6] else None,
                         told_dock=r[7], told_start=datetime.fromisoformat(r[5]) if r[5] else None) for r in rows)
    # Join adjacent available source slots so a 75-minute unload uses two full slots.
    slots = []
    for dock in ('D1', 'D2', 'D4'):
        rows = db.execute("""SELECT slot_start_ts, slot_end_ts, availability_status FROM v_slot_availability
            WHERE facility_id='FAC-JAI-01' AND dock_code=? AND slot_start_ts>=? AND slot_start_ts<?
            ORDER BY slot_start_ts""", (dock, now.isoformat(), end.isoformat())).fetchall()
        available = [(datetime.fromisoformat(a), datetime.fromisoformat(b)) for a, b, state in rows if state == 'AVAILABLE']
        for start, finish in available:
            for a, b in available:
                if a == finish:
                    finish = b
            slots.append(Interval(dock=dock, start=start, end=finish))
    # Unknown completion of the in-dock truck: conservatively keep its dock unavailable.
    blocked = (Interval(dock='D2', start=now, end=end),)
    db.close()
    return Snapshot(now=now, slots=tuple(slots), blocked=blocked, trucks=trucks, last_start=end)


def stress_snapshot():
    now = datetime(2026, 8, 4, 10, tzinfo=IST)
    slots = tuple(Interval(dock=d, start=now + timedelta(hours=h), end=now + timedelta(hours=h+1))
                  for h in range(4) for d in ('D1', 'D2', 'D3'))
    trucks = tuple(Truck(shipment=f'T{i+1:02}', available=now + timedelta(minutes=(i % 3) * 10),
                         confidence='HIGH', minutes=60, priority=('LOW', 'NORMAL', 'HIGH', 'CRITICAL')[i % 4],
                         compatible_docks=('D1', 'D2', 'D3'), due_start=now,
                         due_end=now + timedelta(hours=1 + (i % 4))) for i in range(10))
    return Snapshot(now=now, slots=slots, blocked=(slots[2], slots[5]), trucks=trucks,
                    last_start=now + timedelta(hours=3))


def table(snapshot):
    lines = ['| Rule | Proposed order (dock and start) | Waiting min | Missed | Changes | Priority violations | Utilisation | Unscheduled |',
             '|---|---|---:|---:|---:|---:|---:|---|']
    for rule in RULES:
        result = propose(snapshot, rule)
        m = metrics(snapshot, result)
        order = ', '.join(f'{a.shipment} {a.dock} {a.start:%H:%M}' for a in result.assignments) or '—'
        lines.append(f'| {rule} | {order} | {m.waiting_minutes:g} | {m.missed_appointments} | {m.schedule_changes} | {m.priority_violations} | {m.dock_utilisation:.1%} | {", ".join(result.unscheduled) or "—"} |')
    return '\n'.join(lines)


def main():
    print('REAL SNAPSHOT\n' + table(real_snapshot()))
    print('\nSYNTHETIC STRESS\n' + table(stress_snapshot()))
    snap = real_snapshot()
    for label, available, clock in [('Initial', None, snap.now),
                                    ('ETA update', snap.now.replace(hour=18), snap.now),
                                    ('Gate check-in', snap.now.replace(hour=17, minute=5), snap.now.replace(hour=17, minute=5))]:
        trucks = tuple(t.model_copy(update={'available': available}) if t.shipment == 'SHP1012' and available else t for t in snap.trucks)
        result = propose(snap.model_copy(update={'now': clock, 'trucks': trucks}))
        print(label + ': ' + ', '.join(f'{a.shipment} {a.dock} {a.start:%H:%M}' for a in result.assignments))


if __name__ == '__main__':
    main()
