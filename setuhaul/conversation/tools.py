"""Typed business tools the driver conversation calls.

Each tool validates its input with pydantic, uses bound SQL parameters only and returns a structured
result. Feasibility comes from ``setuhaul.capacity`` and every commitment from ``setuhaul.booking``; the
language layer never decides either. A driver can only see and act on shipments assigned to them.
"""
from __future__ import annotations

import json
import re
import sqlite3
import uuid
from collections import Counter
from datetime import datetime, timedelta
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from setuhaul import booking, capacity
from setuhaul.booking import Actor, BookingResult, OfferResult
from setuhaul.clock import IST, FixedClock
from setuhaul.config import ESCALATION_RESPONSE_SLA, LEGACY_PENDING_BASE, PENDING_CONFIRMATION_TTL

_ID = TypeAdapter(Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.:-]+$")])
TERMINAL = ("COMPLETED", "CANCELLED")
# Rejections that mean "this dock can never take this load"; the rest explain why a compatible slot failed.
INCOMPATIBLE = {"DOCK_TYPE_INCOMPATIBLE", "TEMPERATURE_INCOMPATIBLE", "DOCK_WEIGHT_EXCEEDED", "HEAVY_DOCK_REQUIRED"}


def _rows(db, sql, args=()):
    cur = db.execute(sql, args)
    names = [c[0] for c in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


def _row(db, sql, args=()):
    found = _rows(db, sql, args)
    return found[0] if found else None


def _dt(value):
    return datetime.fromisoformat(value) if isinstance(value, str) else value


def hhmm(value) -> str:
    return _dt(value).astimezone(IST).strftime("%H:%M")


def dock_code(dock_id: str) -> str:
    return dock_id.rsplit("-", 1)[-1]


def _driver(driver_id: str) -> Actor:
    return Actor(kind="DRIVER", id=_ID.validate_python(driver_id))


# ------------------------------------------------------------------ plain words for check results

PLAIN_REASON = {
    "ACTIVE_APPOINTMENT": "another truck is booked there",
    "AVAILABILITY_OCCUPIED": "another truck is booked there",
    "LIVE_HOLD": "another driver is holding it right now",
    "DOCK_TYPE_INCOMPATIBLE": "that dock cannot take your type of load",
    "TEMPERATURE_INCOMPATIBLE": "your load needs the cold-storage dock",
    "DOCK_WEIGHT_EXCEEDED": "your load is too heavy for that dock",
    "HEAVY_DOCK_REQUIRED": "your load is too heavy for that dock",
    "BEFORE_READY": "it starts before you can be there",
    "LATEST_FINISH_EXCEEDED": "unloading would end after the time you must leave",
    "OUTSIDE_OPERATING_HOURS": "it is outside the warehouse opening hours",
    "INSUFFICIENT_CONTIGUOUS_SLOTS": "there is not enough free time on that dock for your unload",
    "PROTECTED_IN_PROGRESS": "a truck is still unloading on that dock",
    "PROTECTED_IN_PROGRESS_UNKNOWN_START": "a truck is still unloading on that dock",
    "IN_PROGRESS_UNKNOWN_FINISH": "a truck is still unloading on that dock",
    "DOCK_INACTIVE": "that dock is out of service",
}


def plain_reason(code: str) -> str:
    if code in PLAIN_REASON:
        return PLAIN_REASON[code]
    if code.startswith("DOCK_EVENT_"):
        return "the dock is closed then (" + code.removeprefix("DOCK_EVENT_").replace("_", " ").lower() + ")"
    if code.startswith(("MISSING_RULE_", "CONFLICTING_RULE_")):
        return "the warehouse rules for this site are not on record"
    if code.startswith(("SLOT_", "AVAILABILITY_")):
        return "that slot is not open"
    return "it failed a safety check"


def plain_reasons(codes: list[str]) -> list[str]:
    out = []
    for code in codes:
        text = plain_reason(code)
        if text not in out:
            out.append(text)
    return out


# ------------------------------------------------------------------ identify_driver_and_shipment

class ShipmentCandidate(BaseModel):
    shipment_id: str
    order_reference: str
    facility_name: str
    status: str
    slot_start: datetime | None = None
    dock: str | None = None


class Identification(BaseModel):
    status: Literal["IDENTIFIED", "AMBIGUOUS", "NO_ACTIVE_SHIPMENT", "NOT_ALLOWED"]
    driver_id: str
    shipment_id: str | None = None
    appointment_id: str | None = None
    candidates: list[ShipmentCandidate] = Field(default_factory=list)
    how: str = ""


def _candidates(db, driver_id, active_only=True) -> list[ShipmentCandidate]:
    rows = _rows(db, """SELECT s.shipment_id, s.order_reference, s.current_status, s.original_eta_ts, f.facility_name,
            sl.slot_start_ts, sl.dock_id
        FROM shipments s JOIN facilities f ON f.facility_id=s.destination_facility_id
        LEFT JOIN appointments a ON a.shipment_id=s.shipment_id AND a.is_current=1
        LEFT JOIN appointment_slots sl ON sl.slot_id=a.slot_id
        WHERE s.driver_id=? ORDER BY COALESCE(sl.slot_start_ts, s.original_eta_ts), s.shipment_id""", (driver_id,))
    return [ShipmentCandidate(shipment_id=r["shipment_id"], order_reference=r["order_reference"],
                              facility_name=r["facility_name"], status=r["current_status"],
                              slot_start=_dt(r["slot_start_ts"]) if r["slot_start_ts"] else None,
                              dock=dock_code(r["dock_id"]) if r["dock_id"] else None)
            for r in rows if not active_only or r["current_status"] not in TERMINAL]


def _current_appointment_id(db, shipment_id):
    row = _row(db, "SELECT appointment_id FROM appointments WHERE shipment_id=? AND is_current=1", (shipment_id,))
    return row["appointment_id"] if row else None


def resolve_candidate(text: str, candidates: list[ShipmentCandidate]) -> ShipmentCandidate | None:
    """Match a driver's answer ("2", "the second", "ORD-260804-020", "020", "the 18:00 one") to one candidate."""
    t = text.lower()
    hits = [c for c in candidates if c.shipment_id.lower() in t or c.order_reference.lower() in t
            or re.search(r"\b" + re.escape(c.order_reference.rsplit("-", 1)[-1]) + r"\b", t)]
    if len(hits) == 1:
        return hits[0]
    ordinal = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3}
    m = re.fullmatch(r"\s*(?:no\.?\s*|number\s*|option\s*|#)?([1-9])\s*[.!]?\s*", t)
    n = int(m.group(1)) if m else next((v for k, v in ordinal.items() if re.search(r"\b" + k + r"\b", t)), None)
    if n and 1 <= n <= len(candidates):
        return candidates[n - 1]
    times = [c for c in candidates if c.slot_start and hhmm(c.slot_start) in t]
    return times[0] if len(times) == 1 else None


def identify_driver_and_shipment(db: sqlite3.Connection, driver_id: str, thread_id: str,
                                 hint_text: str = "") -> Identification:
    """Decision 2: link a conversation to the right driver, shipment and appointment.

    Order: the thread's own shipment link; a shipment or order reference in the text; the driver's only
    active shipment. Two or more active shipments and no clear hint is AMBIGUOUS: the caller asks which.
    """
    driver_id, thread_id = _ID.validate_python(driver_id), _ID.validate_python(thread_id)
    if not _row(db, "SELECT 1 FROM drivers WHERE driver_id=?", (driver_id,)):
        return Identification(status="NOT_ALLOWED", driver_id=driver_id)
    thread = _row(db, "SELECT driver_id, shipment_id FROM chat_threads WHERE thread_id=?", (thread_id,))
    if thread and thread["driver_id"] != driver_id:
        return Identification(status="NOT_ALLOWED", driver_id=driver_id)
    if thread and thread["shipment_id"]:
        owner = _row(db, "SELECT driver_id FROM shipments WHERE shipment_id=?", (thread["shipment_id"],))
        if not owner or owner["driver_id"] != driver_id:
            return Identification(status="NOT_ALLOWED", driver_id=driver_id)
        return Identification(status="IDENTIFIED", driver_id=driver_id, shipment_id=thread["shipment_id"],
                              appointment_id=_current_appointment_id(db, thread["shipment_id"]), how="thread link")
    active = _candidates(db, driver_id)
    named = resolve_candidate(hint_text, active) if hint_text and re.search(r"(shp|ord)-?\d|\b\d{3}\b", hint_text.lower()) else None
    if named:
        return Identification(status="IDENTIFIED", driver_id=driver_id, shipment_id=named.shipment_id,
                              appointment_id=_current_appointment_id(db, named.shipment_id), how="reference in message")
    if len(active) == 1:
        return Identification(status="IDENTIFIED", driver_id=driver_id, shipment_id=active[0].shipment_id,
                              appointment_id=_current_appointment_id(db, active[0].shipment_id), how="only active shipment")
    if len(active) > 1:
        return Identification(status="AMBIGUOUS", driver_id=driver_id, candidates=active)
    return Identification(status="NO_ACTIVE_SHIPMENT", driver_id=driver_id, candidates=_candidates(db, driver_id, False))


# ------------------------------------------------------------------ get_shipment_context

class AppointmentView(BaseModel):
    appointment_id: str
    status: str
    slot_id: str
    dock: str
    start: datetime
    end: datetime


class PendingView(BaseModel):
    appointment_id: str
    dock: str
    start: datetime
    expires_at: datetime


class BackendEta(BaseModel):
    eta: datetime
    confidence: str
    source: str
    recorded_at: datetime


class ShipmentContext(BaseModel):
    shipment_id: str
    order_reference: str
    driver_id: str
    facility_id: str
    facility_name: str
    status: str
    priority: str
    required_dock_type: str
    temperature_control: bool
    load_weight_kg: int
    expected_unload_min: int
    current_appointment: AppointmentView | None = None
    cancelled_appointment: AppointmentView | None = None
    open_pending: PendingView | None = None
    live_hold_id: str | None = None
    checked_in_at: datetime | None = None
    queue_state: str | None = None
    backend_eta: BackendEta | None = None
    appointment_problems: list[str] = Field(default_factory=list)
    failed_messages: list[str] = Field(default_factory=list)


def get_shipment_context(db: sqlite3.Connection, driver_id: str, shipment_id: str, clock=None) -> ShipmentContext | None:
    """Everything the backend already knows, so the driver is never asked for it. None if not theirs."""
    driver_id, shipment_id = _ID.validate_python(driver_id), _ID.validate_python(shipment_id)
    now = (clock or FixedClock()).now()
    s = _row(db, """SELECT s.*, f.facility_name FROM shipments s JOIN facilities f ON f.facility_id=s.destination_facility_id
        WHERE s.shipment_id=? AND s.driver_id=?""", (shipment_id, driver_id))
    if s is None:
        return None
    ctx = ShipmentContext(shipment_id=shipment_id, order_reference=s["order_reference"], driver_id=driver_id,
                          facility_id=s["destination_facility_id"], facility_name=s["facility_name"],
                          status=s["current_status"], priority=s["priority_code"], required_dock_type=s["required_dock_type"],
                          temperature_control=bool(s["temperature_control_required"]), load_weight_kg=s["load_weight_kg"],
                          expected_unload_min=s["expected_unload_min"])
    appts = _rows(db, """SELECT a.*, sl.dock_id, sl.slot_start_ts, sl.slot_end_ts FROM appointments a
        JOIN appointment_slots sl ON sl.slot_id=a.slot_id WHERE a.shipment_id=? ORDER BY a.updated_at DESC""", (shipment_id,))
    view = lambda a: AppointmentView(appointment_id=a["appointment_id"], status=a["appointment_status"], slot_id=a["slot_id"],
                                     dock=dock_code(a["dock_id"]), start=_dt(a["slot_start_ts"]), end=_dt(a["slot_end_ts"]))
    current = next((a for a in appts if a["is_current"] and a["appointment_status"] in booking.service.ACTIVE), None)
    if current:
        ctx.current_appointment = view(current)
        # A dock closure that overlaps what is left of the booked slot means the booking cannot work.
        from_ts = max(now, _dt(current["slot_start_ts"]))
        for e in _rows(db, """SELECT event_type, event_start_ts, event_end_ts, reason FROM dock_status_events
                WHERE dock_id=? AND event_type <> 'REOPENED'""", (current["dock_id"],)):
            end = _dt(e["event_end_ts"]) if e["event_end_ts"] else None
            if _dt(e["event_start_ts"]) < _dt(current["slot_end_ts"]) and (end is None or end > from_ts):
                ctx.appointment_problems.append(f"dock {dock_code(current['dock_id'])} {e['event_type'].lower().replace('_', ' ')}: {e['reason']}")
    cancelled = next((a for a in appts if a["appointment_status"] == "CANCELLED"), None)
    if cancelled:
        ctx.cancelled_appointment = view(cancelled)
    pending = _row(db, """SELECT p.appointment_id, p.expires_at, sl.dock_id, sl.slot_start_ts FROM pending_confirmations p
        JOIN appointments a USING(appointment_id) JOIN appointment_slots sl ON sl.slot_id=a.slot_id
        WHERE a.shipment_id=? AND p.status='PENDING' AND a.appointment_status='PENDING_CONFIRMATION'""", (shipment_id,))
    if pending:
        ctx.open_pending = PendingView(appointment_id=pending["appointment_id"], dock=dock_code(pending["dock_id"]),
                                       start=_dt(pending["slot_start_ts"]), expires_at=_dt(pending["expires_at"]))
    elif current and current["appointment_status"] == "PENDING_CONFIRMATION":
        # A snapshot request the booking layer has not yet given a deadline (founder decision 19).
        ctx.open_pending = PendingView(appointment_id=current["appointment_id"], dock=dock_code(current["dock_id"]),
                                       start=_dt(current["slot_start_ts"]),
                                       expires_at=LEGACY_PENDING_BASE + PENDING_CONFIRMATION_TTL)
    hold = _row(db, "SELECT hold_id, expires_at FROM slot_holds WHERE shipment_id=? AND state='HELD'", (shipment_id,))
    if hold and _dt(hold["expires_at"]) > now:
        ctx.live_hold_id = hold["hold_id"]
    checkin = _row(db, "SELECT gate_in_ts, queue_state FROM facility_checkins WHERE shipment_id=? ORDER BY updated_at DESC", (shipment_id,))
    if checkin and checkin["gate_in_ts"] and _dt(checkin["gate_in_ts"]) <= now:
        ctx.checked_in_at, ctx.queue_state = _dt(checkin["gate_in_ts"]), checkin["queue_state"]
    # Only updates recorded by "now" count; a later row in the snapshot was not yet known.
    for e in _rows(db, """SELECT declared_eta_ts, confidence_code, source_type, created_at FROM eta_updates
            WHERE shipment_id=? ORDER BY created_at DESC""", (shipment_id,)):
        if _dt(e["created_at"]) <= now:
            ctx.backend_eta = BackendEta(eta=_dt(e["declared_eta_ts"]), confidence=e["confidence_code"],
                                         source=e["source_type"], recorded_at=_dt(e["created_at"]))
            break
    for m in _rows(db, """SELECT operational_message_id, channel, recipient_address, subject, delivery_status, sent_at
            FROM operational_messages WHERE shipment_id=? AND delivery_status IN ('FAILED','QUEUED') ORDER BY sent_at""", (shipment_id,)):
        ctx.failed_messages.append(f"{m['operational_message_id']} {m['channel']} to {m['recipient_address']} "
                                   f"'{m['subject']}' is {m['delivery_status']} (not a confirmation)")
    return ctx


# ------------------------------------------------------------------ get_feasible_options (S03 via S04)

class OptionsResult(BaseModel):
    offer: OfferResult
    blocked_by: dict[str, int] = Field(default_factory=dict)
    blocking_codes: list[str] = Field(default_factory=list)
    main_reason: str | None = None


# Which blocking reason best explains "no slot" to a driver, most telling first.
_MAIN_ORDER = ("MISSING_RULE_", "CONFLICTING_RULE_", "DOCK_EVENT_", "LATEST_FINISH_EXCEEDED", "OUTSIDE_OPERATING_HOURS",
               "ACTIVE_APPOINTMENT", "LIVE_HOLD", "PROTECTED_IN_PROGRESS", "IN_PROGRESS_UNKNOWN_FINISH",
               "INSUFFICIENT_CONTIGUOUS_SLOTS", "DOCK_INACTIVE", "SLOT_", "AVAILABILITY_", "BEFORE_READY")


def _rank(code: str) -> int:
    return next((i for i, p in enumerate(_MAIN_ORDER) if code.startswith(p)), len(_MAIN_ORDER))


def main_reason(rejections: list[list[str]]) -> str | None:
    """The reason that blocks the most compatible slots the driver could reach (ties: most telling first)."""
    reachable = [r for r in rejections if "BEFORE_READY" not in r] or rejections
    counts = Counter(c for r in reachable for c in set(r))
    if not counts:
        return None
    best = sorted(counts, key=lambda c: (-counts[c], _rank(c)))[0]
    return plain_reason(best)


def _blockers(db, shipment_id, arrival, latest, clock) -> tuple[dict[str, int], list[str], str | None]:
    """Why each compatible slot failed, in plain words with counts (for the hand-off record)."""
    feas = capacity.feasible_slots(shipment_id, arrival, latest, db=db, clock=clock)
    compatible = [r.reasons for r in feas.rejected if not INCOMPATIBLE & set(r.reasons)]
    # Slots that start before the truck can arrive explain nothing, unless they are all there is.
    reachable = [r for r in compatible if "BEFORE_READY" not in r] or compatible
    codes = Counter(c for r in reachable for c in set(r))
    plain = Counter()
    for code, n in codes.items():
        plain[plain_reason(code)] = max(plain[plain_reason(code)], n)
    return dict(plain.most_common()), sorted(codes) + list(feas.reasons), main_reason(compatible)


def get_feasible_options(db: sqlite3.Connection, driver_id: str, shipment_id: str, earliest_arrival: datetime,
                         latest_finish: datetime | None = None, review_reasons: list[str] | None = None,
                         clock=None) -> OptionsResult:
    """Record a versioned option set. Showing options reserves nothing (TEAM.md decision 2)."""
    offer = booking.offer_options(db, _driver(driver_id), _ID.validate_python(shipment_id), earliest_arrival,
                                  latest_finish, review_reasons=review_reasons, clock=clock)
    result = OptionsResult(offer=offer)
    if not offer.options and "NOT_ALLOWED" not in offer.reasons:
        result.blocked_by, result.blocking_codes, result.main_reason = _blockers(db, shipment_id, earliest_arrival,
                                                                                 latest_finish, clock)
    return result


class SlotCheck(BaseModel):
    found: bool
    feasible: bool = False
    dock: str | None = None
    start: datetime | None = None
    reasons: list[str] = Field(default_factory=list)


def check_slot(db: sqlite3.Connection, driver_id: str, shipment_id: str, at: str, dock: str | None,
               earliest_arrival: datetime, latest_finish: datetime | None = None, clock=None) -> SlotCheck:
    """Explain why a named slot (e.g. 12:00, optionally on D1) is or is not possible. Read-only."""
    if get_shipment_context(db, driver_id, shipment_id, clock) is None:
        return SlotCheck(found=False)
    if not re.fullmatch(r"\d{1,2}:\d{2}", at) or (dock and not re.fullmatch(r"D\d{1,2}", dock)):
        return SlotCheck(found=False)
    h, m = (int(x) for x in at.split(":"))
    wanted = {f"{h:02d}:{m:02d}", f"{(h % 12) + 12:02d}:{m:02d}"} if h <= 12 else {f"{h:02d}:{m:02d}"}
    feas = capacity.feasible_slots(shipment_id, earliest_arrival, latest_finish, db=db, clock=clock)
    match = [r for r in feas.options + feas.rejected if hhmm(r.start) in wanted and (dock is None or dock_code(r.dock_id) == dock)]
    if not match:
        return SlotCheck(found=False)
    ok = [r for r in match if not r.reasons]
    pick = ok[0] if ok else sorted(match, key=lambda r: (len(INCOMPATIBLE & set(r.reasons)) > 0, r.start))[0]
    # Lead with the reason that can never change (the dock cannot take this load); otherwise the top two.
    root = [c for c in ("HEAVY_DOCK_REQUIRED", "DOCK_WEIGHT_EXCEEDED", "TEMPERATURE_INCOMPATIBLE", "DOCK_TYPE_INCOMPATIBLE")
            if c in pick.reasons]
    codes = root[:1] or sorted(pick.reasons, key=_rank)[:2]
    return SlotCheck(found=True, feasible=bool(ok), dock=dock_code(pick.dock_id), start=pick.start, reasons=plain_reasons(codes))


# ------------------------------------------------------------------ hold_option / confirm_hold / release_hold (S04)

def hold_option(db: sqlite3.Connection, driver_id: str, option_id: str, idempotency_key: str, clock=None) -> BookingResult:
    return booking.hold(db, option_id, _driver(driver_id), idempotency_key, clock=clock)


def confirm_hold(db: sqlite3.Connection, driver_id: str, hold_id: str, idempotency_key: str, clock=None) -> BookingResult:
    return booking.confirm(db, hold_id, _driver(driver_id), idempotency_key, clock=clock)


def release_hold(db: sqlite3.Connection, driver_id: str, hold_id: str, idempotency_key: str, clock=None) -> BookingResult:
    return booking.release(db, hold_id, _driver(driver_id), idempotency_key, clock=clock)


# ------------------------------------------------------------------ escalate_to_coordinator

class EscalationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    conversation_id: str = Field(pattern=r"^[A-Za-z0-9_.:-]+$", max_length=80)
    driver_id: str
    shipment_id: str | None = None
    reason_code: str = Field(pattern=r"^[A-Z_]+$", max_length=64)
    reason: str = Field(min_length=1, max_length=300)
    why_failed: list[str] = Field(default_factory=list)
    facts: dict = Field(default_factory=dict)
    eta: datetime | None = None
    eta_confidence: str | None = None
    tried: list[dict] = Field(default_factory=list)
    suggested_actions: list[str] = Field(min_length=1)
    driver_messages: list[str] = Field(default_factory=list)


class EscalationRecord(BaseModel):
    escalation_id: str
    created: bool
    created_at: datetime
    sla_due_at: datetime
    handoff: dict


def escalate_to_coordinator(db: sqlite3.Connection, request: EscalationRequest | dict, clock=None) -> EscalationRecord:
    """Write one complete hand-off record. A repeat for the same open conversation returns the first record."""
    req = EscalationRequest.model_validate(request)
    now = (clock or FixedClock()).now()
    db.execute("BEGIN IMMEDIATE")
    try:
        prior = _row(db, "SELECT * FROM escalations WHERE conversation_id=? AND status='OPEN'", (req.conversation_id,))
        if prior:
            db.execute("COMMIT")
            return EscalationRecord(escalation_id=prior["escalation_id"], created=False, created_at=_dt(prior["created_at"]),
                                    sla_due_at=_dt(prior["sla_due_at"]), handoff=json.loads(prior["handoff_json"]))
        driver = _row(db, "SELECT driver_id, driver_name, phone FROM drivers WHERE driver_id=?", (req.driver_id,))
        ctx = get_shipment_context(db, req.driver_id, req.shipment_id, FixedClock(now)) if req.shipment_id else None
        contacts = _rows(db, """SELECT contact_role, contact_name, email, phone FROM facility_contacts
            WHERE facility_id=? AND active_flag=1 ORDER BY contact_id""", (ctx.facility_id,)) if ctx else []
        eid, due = "ESC-" + uuid.uuid4().hex[:12].upper(), now + ESCALATION_RESPONSE_SLA
        handoff = {
            "escalation_id": eid, "status": "OPEN", "created_at": now.isoformat(), "sla_due_at": due.isoformat(),
            "sla": f"coordinator to contact the driver within {int(ESCALATION_RESPONSE_SLA.total_seconds() // 60)} minutes",
            "reason_code": req.reason_code, "reason": req.reason,
            "driver": driver,
            "shipment": None if ctx is None else {
                "shipment_id": ctx.shipment_id, "order_reference": ctx.order_reference, "facility": ctx.facility_name,
                "status": ctx.status, "priority": ctx.priority, "required_dock_type": ctx.required_dock_type,
                "temperature_control": ctx.temperature_control, "load_weight_kg": ctx.load_weight_kg,
                "expected_unload_min": ctx.expected_unload_min,
                "current_appointment": ctx.current_appointment.model_dump(mode="json") if ctx.current_appointment else None,
                "open_pending_request": ctx.open_pending.model_dump(mode="json") if ctx.open_pending else None,
                "checked_in_at": ctx.checked_in_at.isoformat() if ctx.checked_in_at else None,
                "appointment_problems": ctx.appointment_problems,
                "communication_issues": ctx.failed_messages},
            "facts": req.facts,
            "eta": req.eta.isoformat() if req.eta else None, "eta_confidence": req.eta_confidence,
            "what_was_tried": req.tried, "why_it_failed": req.why_failed,
            "suggested_next_actions": req.suggested_actions,
            "driver_messages": req.driver_messages,
            "facility_contacts": contacts,
            "booking_changes_made": "none by this hand-off; current bookings are unchanged",
        }
        db.execute("""INSERT INTO escalations(escalation_id, conversation_id, driver_id, shipment_id, facts_json, attempts_json,
            reason, suggested_actions, status, created_at, reason_code, sla_due_at, handoff_json)
            VALUES (?,?,?,?,?,?,?,?,'OPEN',?,?,?,?)""",
                   (eid, req.conversation_id, req.driver_id, req.shipment_id,
                    json.dumps({**req.facts, "eta": handoff["eta"], "eta_confidence": req.eta_confidence}, sort_keys=True),
                    json.dumps(req.tried), req.reason + (" | " + "; ".join(req.why_failed) if req.why_failed else ""),
                    json.dumps(req.suggested_actions), now.isoformat(), req.reason_code, due.isoformat(),
                    json.dumps(handoff, sort_keys=True, default=str)))
        db.execute("UPDATE chat_threads SET thread_status='ESCALATED' WHERE thread_id=(SELECT thread_id FROM conversations WHERE conversation_id=?)",
                   (req.conversation_id,))
        db.execute("COMMIT")
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise
    return EscalationRecord(escalation_id=eid, created=True, created_at=now, sla_due_at=due, handoff=handoff)


def raise_escalation(db: sqlite3.Connection, escalation_id: str, reason_code: str, driver_message: str, clock=None) -> None:
    """An open case gets a more serious reason (a safety report after a no-slot hand-off): update it in place."""
    now = (clock or FixedClock()).now()
    db.execute("BEGIN IMMEDIATE")
    try:
        row = _row(db, "SELECT handoff_json FROM escalations WHERE escalation_id=? AND status='OPEN'", (escalation_id,))
        if row:
            handoff = json.loads(row["handoff_json"])
            handoff["previous_reason_code"] = handoff.get("reason_code")
            handoff["reason_code"] = reason_code
            handoff["driver_messages"] = (handoff.get("driver_messages") or []) + [driver_message]
            handoff["raised_at"] = now.isoformat()
            db.execute("UPDATE escalations SET reason_code=?, handoff_json=? WHERE escalation_id=?",
                       (reason_code, json.dumps(handoff, sort_keys=True, default=str), escalation_id))
        db.execute("COMMIT")
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise


def suggested_actions_for(codes: list[str], ctx: ShipmentContext | None) -> list[str]:
    """Next steps a coordinator can take, derived from why the automatic search failed."""
    actions = []
    joined = " ".join(codes)
    if "DOCK_EVENT_MAINTENANCE" in joined or "DOCK_EVENT_BREAKDOWN" in joined:
        actions.append("Ask the warehouse whether the dock closure can be shortened or moved for this truck.")
    if "MISSING_RULE" in joined or "CONFLICTING_RULE" in joined:
        actions.append("Confirm this facility's operating and dock rules; none are on record, so nothing can be offered automatically.")
    if "OUTSIDE_OPERATING_HOURS" in joined or "LAST_NEW_START" in joined:
        actions.append("Decide whether an after-hours start can be approved, or offer the first slot on the next operating day.")
    if "LATEST_FINISH_EXCEEDED" in joined:
        actions.append("Ask the driver whether the next pickup can move; otherwise agree a later delivery with the customer.")
    if ctx and ctx.temperature_control:
        actions.append("Check whether the cold-chain load can wait safely (reefer unit running) until a reefer dock is free.")
    if ctx and ctx.current_appointment:
        a = ctx.current_appointment
        actions.append(f"Decide whether to keep or cancel the current booking (dock {a.dock} at {hhmm(a.start)}), which the driver will likely miss.")
    if ctx and ctx.failed_messages:
        actions.append("Re-send the failed warehouse message by phone; it was never delivered.")
    actions.append("Call the driver and agree the plan.")
    return actions
