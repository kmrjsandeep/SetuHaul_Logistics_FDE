"""Read-only dock feasibility. Offers do not reserve capacity."""
from __future__ import annotations

import sqlite3
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field

from setuhaul.clock import FixedClock
from setuhaul.config import RUNTIME_DB


class Preferences(BaseModel):
    model_config = ConfigDict(extra='forbid')
    checkin_buffer_min: int = Field(default=0, ge=0)


class SlotResult(BaseModel):
    slot_id: str
    dock_id: str
    start: datetime
    finish: datetime
    slot_ids: list[str]
    reasons: list[str] = Field(default_factory=list)
    needs_human_approval: bool = False
    schedule_changes: int = 1


class FeasibilityResult(BaseModel):
    shipment_id: str
    priority: str | None = None
    reasons: list[str] = Field(default_factory=list)
    options: list[SlotResult] = Field(default_factory=list)
    rejected: list[SlotResult] = Field(default_factory=list)


def _dt(value: str | datetime) -> datetime:
    result = value if isinstance(value, datetime) else datetime.fromisoformat(value)
    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError('timestamps must include a UTC offset')
    return result


def _rows(db: sqlite3.Connection, sql: str, args: tuple = ()) -> list[dict]:
    cur = db.execute(sql, args)
    names = [x[0] for x in cur.description]
    return [dict(zip(names, row)) for row in cur.fetchall()]


def feasible_slots(shipment_id: str, earliest_arrival: datetime, latest_finish: datetime | None = None,
                   preferences: Preferences | dict | None = None, *, db: sqlite3.Connection | None = None,
                   clock: object | None = None, ignore_hold_ids: frozenset[str] | set[str] = frozenset(),
                   ignore_appointment_ids: frozenset[str] | set[str] = frozenset()) -> FeasibilityResult:
    """Calculate an offer snapshot; callers must recheck under the booking transaction.

    ``db`` can be the caller's transaction connection. The default connection is read-only.
    ``ignore_hold_ids`` / ``ignore_appointment_ids`` let the booking layer recheck a slot without
    counting the caller's own hold, the appointment being replaced, or the pending request itself.
    """
    arrival = _dt(earliest_arrival)
    deadline = _dt(latest_finish) if latest_finish else None
    prefs = Preferences.model_validate(preferences or {})
    now = _dt((clock or FixedClock()).now())
    owned = db is None
    if owned:
        from setuhaul.db.connection import connect, database_url
        db = connect() if database_url() else sqlite3.connect(f'{Path(RUNTIME_DB).as_uri()}?mode=ro', uri=True)
        db.execute("BEGIN")
    try:
        return _calculate(db, shipment_id, arrival, deadline, prefs, now, frozenset(ignore_hold_ids),
                          frozenset(ignore_appointment_ids))
    finally:
        if owned:
            db.close()


def _calculate(db, shipment_id, arrival, deadline, prefs, now, ignore_holds=frozenset(), ignore_appointments=frozenset()):
    shipments = _rows(db, 'SELECT s.*, f.open_time, f.close_time, f.timezone, f.active_flag FROM shipments s JOIN facilities f ON f.facility_id=s.destination_facility_id WHERE s.shipment_id=?', (shipment_id,))
    result = FeasibilityResult(shipment_id=shipment_id)
    if not shipments:
        result.reasons.append('SHIPMENT_NOT_FOUND')
        return result
    s = shipments[0]
    result.priority = s['priority_code']
    if s['current_status'] in ('CANCELLED', 'COMPLETED'):
        result.reasons.append('SHIPMENT_' + s['current_status'])
        return result
    if s['current_status'] == 'IN_DOCK':
        result.reasons.append('SHIPMENT_IN_PROGRESS')
        return result
    if not s['active_flag']:
        result.reasons.append('FACILITY_INACTIVE')
        return result
    facility = s['destination_facility_id']
    rules = _rows(db, 'SELECT * FROM facility_rules WHERE facility_id=? AND active_flag=1', (facility,))
    slots = _rows(db, '''SELECT sl.*, d.dock_type, d.dock_status, d.supports_refrigerated, d.max_vehicle_weight_kg, v.availability_status,
        v.appointment_id AS occupying_appointment_id
        FROM appointment_slots sl JOIN docks d ON d.dock_id=sl.dock_id AND d.facility_id=sl.facility_id
        JOIN v_slot_availability v ON v.slot_id=sl.slot_id WHERE sl.facility_id=? ORDER BY sl.slot_start_ts, sl.dock_id, sl.slot_id''', (facility,))
    events = _rows(db, 'SELECT e.* FROM dock_status_events e JOIN docks d ON d.dock_id=e.dock_id WHERE d.facility_id=?', (facility,))
    appointments = _rows(db, '''SELECT a.*, sl.dock_id, sl.slot_start_ts, sl.slot_end_ts, s.expected_unload_min
        FROM appointments a JOIN appointment_slots sl ON sl.slot_id=a.slot_id JOIN shipments s ON s.shipment_id=a.shipment_id
        WHERE sl.facility_id=? AND a.appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS')''', (facility,))
    holds = _rows(db, '''SELECT h.*, sl.dock_id, sl.slot_start_ts, sl.slot_end_ts, s.expected_unload_min
        FROM slot_holds h JOIN appointment_slots sl ON sl.slot_id=h.slot_id JOIN shipments s ON s.shipment_id=h.shipment_id
        WHERE sl.facility_id=? AND h.state='HELD' ''', (facility,))
    holds = [h for h in holds if h['hold_id'] not in ignore_holds]
    blocking = [a for a in appointments if a['appointment_id'] not in ignore_appointments]
    progress = _rows(db, '''SELECT c.*, s.expected_unload_min FROM facility_checkins c JOIN shipments s ON s.shipment_id=c.shipment_id
        WHERE c.facility_id=? AND c.queue_state='IN_DOCK' AND c.unload_end_ts IS NULL''', (facility,))
    zone = ZoneInfo(s['timezone'])
    for slot in slots:
        start = _dt(slot['slot_start_ts'])
        finish = start + timedelta(minutes=s['expected_unload_min'])
        local = start.astimezone(zone)
        date = local.date().isoformat()
        active_rules = [r for r in rules if (not r['effective_from'] or r['effective_from'] <= date) and (not r['effective_to'] or r['effective_to'] >= date)]
        rulemap = {}
        for rule in active_rules:
            rulemap.setdefault(rule['rule_type'], []).append(rule['rule_value'])
        r = SlotResult(slot_id=slot['slot_id'], dock_id=slot['dock_id'], start=start, finish=finish, slot_ids=[slot['slot_id']])
        def reject(code):
            if code not in r.reasons:
                r.reasons.append(code)
        def rule(name):
            values = rulemap.get(name, [])
            if len(values) > 1:
                reject('CONFLICTING_RULE_' + name)
                return None
            return values[0] if values else None
        early = rule('CHECKIN_EARLY_LIMIT_MIN')
        heavy = rule('HEAVY_DOCK_REQUIRED_KG')
        reefer = rule('REEFER_DOCK_REQUIRED')
        last = rule('LAST_NEW_START_TIME')
        buffer_rule = rule('CHECKIN_BUFFER_MIN')
        for required in ('CHECKIN_EARLY_LIMIT_MIN', 'HEAVY_DOCK_REQUIRED_KG', 'REEFER_DOCK_REQUIRED', 'LAST_NEW_START_TIME'):
            if not rulemap.get(required): reject('MISSING_RULE_' + required)
        if slot['dock_status'] != 'ACTIVE': reject('DOCK_INACTIVE')
        if s['required_dock_type'] != 'ANY' and s['required_dock_type'] != slot['dock_type']: reject('DOCK_TYPE_INCOMPATIBLE')
        if s['temperature_control_required'] and (not slot['supports_refrigerated'] or (reefer and reefer.upper() == 'TRUE' and slot['dock_type'] != 'REEFER')): reject('TEMPERATURE_INCOMPATIBLE')
        if s['load_weight_kg'] > slot['max_vehicle_weight_kg']: reject('DOCK_WEIGHT_EXCEEDED')
        if heavy is not None and s['load_weight_kg'] > int(heavy) and slot['dock_type'] != 'HEAVY': reject('HEAVY_DOCK_REQUIRED')
        buffer = max(prefs.checkin_buffer_min, int(buffer_rule or 0))
        # A driver who arrives early may wait outside until permitted check-in.
        checkin = max(arrival, start - timedelta(minutes=int(early))) if early is not None else arrival
        if start < max(arrival, now, checkin + timedelta(minutes=buffer)): reject('BEFORE_READY')
        if deadline and finish > deadline: reject('LATEST_FINISH_EXCEEDED')
        opening, closing = time.fromisoformat(s['open_time']), time.fromisoformat(s['close_time'])
        local_finish = finish.astimezone(zone)
        if local.time().replace(tzinfo=None) < opening or local_finish.date() != local.date() or local_finish.time().replace(tzinfo=None) > closing: reject('OUTSIDE_OPERATING_HOURS')
        if last and local.time().replace(tzinfo=None) > time.fromisoformat(last): r.needs_human_approval = True
        if s['priority_code'] == 'CRITICAL': r.needs_human_approval = True
        current = next((a for a in appointments if a['shipment_id'] == shipment_id and a['is_current']), None)
        if current and current['slot_id'] == slot['slot_id']: r.schedule_changes = 0
        if slot['dock_type'] in ('REEFER', 'HEAVY') and (not current or current['dock_id'] != slot['dock_id']): r.needs_human_approval = True
        # Cover the whole unloading interval by contiguous slots on this dock.
        covered = _dt(slot['slot_end_ts'])
        while covered < finish:
            following = next((x for x in slots if x['dock_id'] == slot['dock_id'] and _dt(x['slot_start_ts']) == covered), None)
            if following is None:
                reject('INSUFFICIENT_CONTIGUOUS_SLOTS')
                break
            r.slot_ids.append(following['slot_id'])
            covered = _dt(following['slot_end_ts'])
        for part in (x for x in slots if x['slot_id'] in r.slot_ids):
            if part['slot_status'] != 'OPEN': reject('SLOT_' + part['slot_status'])
            if part['availability_status'] != 'AVAILABLE' and not (part['availability_status'] == 'OCCUPIED' and part['occupying_appointment_id'] in ignore_appointments):
                reject('AVAILABILITY_' + part['availability_status'])
        for e in events:
            if e['dock_id'] == slot['dock_id'] and e['event_type'] != 'REOPENED' and _dt(e['event_start_ts']) < finish and (not e['event_end_ts'] or _dt(e['event_end_ts']) > start): reject('DOCK_EVENT_' + e['event_type'])
        for a in blocking:
            astart = _dt(a['slot_start_ts'])
            aend = max(_dt(a['slot_end_ts']), astart + timedelta(minutes=a['expected_unload_min']))
            if a['dock_id'] == slot['dock_id'] and astart < finish and aend > start: reject('ACTIVE_APPOINTMENT')
            if a['dock_id'] == slot['dock_id'] and a['appointment_status'] == 'IN_PROGRESS' and start >= aend and not any(p['shipment_id'] == a['shipment_id'] for p in progress): reject('IN_PROGRESS_UNKNOWN_FINISH')
        for h in holds:
            hstart = _dt(h['slot_start_ts'])
            hend = max(_dt(h['slot_end_ts']), hstart + timedelta(minutes=h['expected_unload_min']))
            if h['dock_id'] == slot['dock_id'] and _dt(h['expires_at']) > now and hstart < finish and hend > start: reject('LIVE_HOLD')
        for p in progress:
            if p['actual_dock_id'] == slot['dock_id']:
                started = p['unload_start_ts'] or p['dock_in_ts'] or p['gate_in_ts']
                if not started:
                    # Missing timing cannot establish that the dock is free.
                    reject('PROTECTED_IN_PROGRESS_UNKNOWN_START')
                    continue
                pstart = _dt(started)
                # An unfinished overrun has no known end: do not invent one.
                pend = pstart + timedelta(minutes=p['expected_unload_min'])
                if pstart < finish and (pend > start or now >= pend): reject('PROTECTED_IN_PROGRESS')
        (result.rejected if r.reasons else result.options).append(r)
    result.options.sort(key=lambda x: (x.start, x.schedule_changes, x.dock_id, x.slot_id))
    return result


def rank_requests(results: list[FeasibilityResult]) -> list[FeasibilityResult]:
    """Order competing requests by policy; does not allocate or reserve slots."""
    priority = {'CRITICAL': 0, 'HIGH': 1, 'NORMAL': 2, 'LOW': 3}
    return sorted(results, key=lambda r: (priority.get(r.priority, 4), r.options[0].start if r.options else datetime.max.replace(tzinfo=timezone.utc), r.shipment_id))
