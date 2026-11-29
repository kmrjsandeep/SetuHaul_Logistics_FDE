"""Booking workflows: offer, hold, confirm, approve, reject, release, cancel, expire, no-show.

Rules (TEAM.md decisions 2-4 and the engineering bar):
- Every operation is ONE ``BEGIN IMMEDIATE`` transaction on a WAL connection with a busy timeout.
- Each transaction first expires stale holds and pending requests, then re-runs the capacity check.
- The partial unique indexes are the last line of defence: an ``IntegrityError`` is rolled back to a
  savepoint inside the same transaction and returned as a clean ``TAKEN`` result, never raised.
- Every state change appends to ``booking_events`` with who, what, when, why and before/after rows.
- Idempotency: (actor, key) maps to the first result; the same key with a different
  payload is refused with ``IDEMPOTENCY_CONFLICT``.
- A driver can only act on shipments assigned to them.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, time, timedelta
from typing import Annotated, Callable, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from setuhaul import capacity
from setuhaul.clock import IST, FixedClock
from setuhaul.config import HOLD_TTL, LEGACY_PENDING_BASE, PENDING_CONFIRMATION_TTL, PRIORITY_OFFER_WINDOW

MAX_OPTIONS = 5
ACTIVE = ("PENDING_CONFIRMATION", "CONFIRMED", "IN_PROGRESS")
SPECIAL_DOCKS = ("REEFER", "HEAVY")


class BookingBusy(Exception):
    """The database stayed locked past the busy timeout. Nothing was changed; the caller may retry."""


class Actor(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    kind: Literal["DRIVER", "COORDINATOR", "WAREHOUSE", "SYSTEM"]
    id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.:-]+$")

    @property
    def label(self) -> str:
        return f"{self.kind}:{self.id}"


SYSTEM = Actor(kind="SYSTEM", id="clock")
_KEY = TypeAdapter(Annotated[str, Field(min_length=8, max_length=128, pattern=r"^[A-Za-z0-9_.:-]+$")])
_ID = TypeAdapter(Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.:-]+$")])
_REASON = TypeAdapter(Annotated[str, Field(min_length=1, max_length=300)])


class Option(BaseModel):
    option_id: str
    option_version: int
    slot_id: str
    dock_id: str
    start: datetime
    finish: datetime
    needs_human_approval: bool
    # Decision 7: a higher-priority load is weighing this slot right now. Still offered (nobody is bumped and the
    # first confirmation wins), but listed after the uncontested slots.
    priority_contested: bool = False


class OfferResult(BaseModel):
    shipment_id: str
    option_version: int | None = None
    options: list[Option] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)
    message: str = ""


class BookingResult(BaseModel):
    ok: bool
    status: str
    message: str
    shipment_id: str | None = None
    hold_id: str | None = None
    appointment_id: str | None = None
    replaced_appointment_id: str | None = None
    slot_id: str | None = None
    start: datetime | None = None
    expires_at: datetime | None = None
    reasons: list[str] = Field(default_factory=list)
    fresh_options: OfferResult | None = None


class Notice(BaseModel):
    """Told to a driver when the clock moves something on their behalf."""
    shipment_id: str
    driver_id: str
    status: str
    hold_id: str | None = None
    appointment_id: str | None = None
    message: str
    notice_id: str | None = None
    fresh_options: "OfferResult | None" = None


# ---------------------------------------------------------------- helpers

def _ts(value: datetime) -> str:
    if value.tzinfo is None:
        raise ValueError("timestamps must be timezone-aware")
    return value.astimezone(IST).isoformat(timespec="seconds")


def _dt(value: str) -> datetime:
    return datetime.fromisoformat(value)


def _hhmm(value: datetime | str) -> str:
    return (_dt(value) if isinstance(value, str) else value).astimezone(IST).strftime("%H:%M")


def _now(clock) -> datetime:
    now = (clock or FixedClock()).now()
    if now.tzinfo is None:
        raise ValueError("clock time must be timezone-aware")
    return now


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12].upper()}"


def _row(db: sqlite3.Connection, sql: str, args: tuple = ()) -> dict | None:
    cur = db.execute(sql, args)
    row = cur.fetchone()
    return dict(zip([c[0] for c in cur.description], row)) if row else None


def _rows(db: sqlite3.Connection, sql: str, args: tuple = ()) -> list[dict]:
    cur = db.execute(sql, args)
    names = [c[0] for c in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


def _appointment(db, appointment_id):
    return _row(db, """SELECT a.*, sl.dock_id, sl.slot_start_ts, sl.facility_id FROM appointments a
        JOIN appointment_slots sl ON sl.slot_id=a.slot_id WHERE a.appointment_id=?""", (appointment_id,))


def _hold(db, hold_id):
    return _row(db, "SELECT * FROM slot_holds WHERE hold_id=?", (hold_id,))


def _shipment(db, shipment_id):
    return _row(db, "SELECT * FROM shipments WHERE shipment_id=?", (shipment_id,))


def _current(db, shipment_id):
    return _row(db, """SELECT a.*, sl.dock_id, sl.slot_start_ts, d.dock_type FROM appointments a
        JOIN appointment_slots sl ON sl.slot_id=a.slot_id JOIN docks d ON d.dock_id=sl.dock_id
        WHERE a.shipment_id=? AND a.is_current=1 AND a.appointment_status IN (?,?,?)""", (shipment_id, *ACTIVE))


def _open_pending(db, shipment_id):
    return _row(db, """SELECT p.*, a.slot_id FROM pending_confirmations p JOIN appointments a USING(appointment_id)
        WHERE a.shipment_id=? AND p.status='PENDING'""", (shipment_id,))


def _event(db, *, shipment_id, to_state, from_state, actor, now, reason, key=None, slot_id=None,
           hold_id=None, appointment_id=None, before=None, after=None):
    db.execute("""INSERT INTO booking_events(event_id, shipment_id, slot_id, hold_id, appointment_id, from_state,
        to_state, actor, occurred_at, reason, before_json, after_json, idempotency_key)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
               (_new_id("EVT"), shipment_id, slot_id, hold_id, appointment_id, from_state, to_state,
                actor.label if isinstance(actor, Actor) else actor, _ts(now), reason,
                json.dumps(before, sort_keys=True) if before is not None else None,
                json.dumps(after, sort_keys=True) if after is not None else None, key))


@contextmanager
def _transaction(db: sqlite3.Connection):
    if db.in_transaction:
        raise RuntimeError("booking operations must start outside a transaction")
    try:
        db.execute("BEGIN IMMEDIATE")
    except sqlite3.OperationalError as exc:
        raise BookingBusy(str(exc)) from exc
    try:
        yield
        db.execute("COMMIT")
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise


def _denied(actor: Actor, shipment_id=None) -> BookingResult:
    return BookingResult(ok=False, status="NOT_ALLOWED", shipment_id=None if actor.kind == "DRIVER" else shipment_id,
                         message="I can't find that booking for your account.")


def _authorized(actor: Actor, shipment: dict | None, kinds: tuple[str, ...]) -> bool:
    if shipment is None or actor.kind not in kinds:
        return False
    return actor.kind != "DRIVER" or shipment["driver_id"] == actor.id


# ---------------------------------------------------------------- revalidation on release-type paths

def _option_for(db, shipment_id, slot_id, now, hold_id=None, appointment_id=None) -> dict:
    """The recorded option behind a hold/appointment, or a synthetic one (arrival = now or slot start)
    for snapshot rows that never had an offer."""
    option = _hold_option(db, hold_id) if hold_id else None
    if option is None and appointment_id:
        option = _row(db, """SELECT o.* FROM slot_holds h JOIN slot_hold_options l USING(hold_id)
            JOIN booking_options o USING(option_id) WHERE h.appointment_id=?""", (appointment_id,))
    if option is not None:
        return option
    start = _dt(_row(db, "SELECT slot_start_ts FROM appointment_slots WHERE slot_id=?", (slot_id,))["slot_start_ts"])
    return {"shipment_id": shipment_id, "slot_id": slot_id, "earliest_arrival_ts": _ts(max(now, start)),
            "latest_finish_ts": None, "preferences_json": "{}", "review_reasons_json": "[]"}


def _revalidate(db, shipment_id, slot_id, now, hold_id=None, appointment_id=None) -> dict:
    """Re-run the capacity check inside the caller's transaction for a slot that is about to be freed.

    It never blocks: release, cancel, rejection, no-show and expiry must always be able to free unsafe or
    expired capacity. The answer is written to the audit event so a reviewer can see whether the slot was
    still safe at the moment it was freed."""
    option = _option_for(db, shipment_id, slot_id, now, hold_id, appointment_id)
    slot, why = _recheck(db, option, now, ignore_holds=[hold_id] if hold_id else [],
                         ignore_appointments=[appointment_id] if appointment_id else [])
    return {"still_feasible": slot is not None, "reasons": why, "checked_at": _ts(now)}


def _note(rv: dict) -> str:
    return "; recheck: still feasible" if rv["still_feasible"] else "; recheck: not feasible (" + ", ".join(rv["reasons"]) + ") - freed anyway"


def _persist_notices(db, notices: list[Notice], now) -> list[Notice]:
    """Write each notice (with fresh options for the driver) in the transaction that caused it."""
    out = []
    for n in notices:
        slot_id = (_hold(db, n.hold_id) if n.hold_id else _appointment(db, n.appointment_id))["slot_id"]
        option = _option_for(db, n.shipment_id, slot_id, now, n.hold_id, n.appointment_id)
        fresh = _fresh(db, option, now)
        n = n.model_copy(update={"notice_id": _new_id("NTC"), "fresh_options": fresh})
        db.execute("""INSERT INTO driver_notices(notice_id, shipment_id, driver_id, status, hold_id, appointment_id,
            message, fresh_options_json, created_at) VALUES (?,?,?,?,?,?,?,?,?)""",
                   (n.notice_id, n.shipment_id, n.driver_id, n.status, n.hold_id, n.appointment_id, n.message,
                    fresh.model_dump_json() if fresh else None, _ts(now)))
        out.append(n)
    return out


def _expire_all_tx(db, now) -> list[Notice]:
    raw = _expire_holds_tx(db, now) + _expire_pending_tx(db, now)
    return _persist_notices(db, raw, now)


# ---------------------------------------------------------------- expiry (runs first in every transaction)

LEGACY_REASON = "legacy request had no deadline; given the standard approval window from the snapshot as-of time"


def _adopt_legacy_pending_tx(db, now) -> int:
    """Give snapshot requests that are PENDING_CONFIRMATION but have no deadline row a deadline of
    LEGACY_PENDING_BASE + PENDING_CONFIRMATION_TTL (founder decision 19). Idempotent: a row is only
    added once, and the deadline does not depend on when this runs."""
    legacy = _rows(db, """SELECT a.appointment_id FROM appointments a
        LEFT JOIN pending_confirmations p USING(appointment_id)
        WHERE a.appointment_status='PENDING_CONFIRMATION' AND p.appointment_id IS NULL""")
    deadline = LEGACY_PENDING_BASE + PENDING_CONFIRMATION_TTL
    for row in legacy:
        a = _appointment(db, row["appointment_id"])
        db.execute("INSERT INTO pending_confirmations(appointment_id, requested_at, expires_at, reason) VALUES (?,?,?,?)",
                   (a["appointment_id"], a["booked_at"], _ts(deadline), LEGACY_REASON))
        _event(db, shipment_id=a["shipment_id"], slot_id=a["slot_id"], appointment_id=a["appointment_id"],
               from_state="PENDING_CONFIRMATION", to_state="PENDING_CONFIRMATION", actor=SYSTEM, now=now,
               reason=f"{LEGACY_REASON}; answer due by {_ts(deadline)}", before=a,
               after={**a, "pending_expires_at": _ts(deadline)})
    return len(legacy)


def _expire_holds_tx(db, now) -> list[Notice]:
    notices = []
    for h in _rows(db, "SELECT * FROM slot_holds WHERE state='HELD'"):
        if _dt(h["expires_at"]) > now:
            continue
        rv = _revalidate(db, h["shipment_id"], h["slot_id"], now, hold_id=h["hold_id"])
        db.execute("UPDATE slot_holds SET state='EXPIRED' WHERE hold_id=? AND state='HELD'", (h["hold_id"],))
        _event(db, shipment_id=h["shipment_id"], slot_id=h["slot_id"], hold_id=h["hold_id"], from_state="HELD",
               to_state="EXPIRED", actor=SYSTEM, now=now, reason=f"hold passed its expiry {h['expires_at']}" + _note(rv),
               before=h, after={**h, "state": "EXPIRED", "revalidation": rv})
        notices.append(Notice(shipment_id=h["shipment_id"], driver_id=h["driver_id"], status="EXPIRED",
                              hold_id=h["hold_id"],
                              message="Your held slot ran out before it was confirmed. Ask me for fresh options."))
    return notices


def _expire_pending_tx(db, now) -> list[Notice]:
    _adopt_legacy_pending_tx(db, now)
    notices = []
    for p in _rows(db, "SELECT * FROM pending_confirmations WHERE status='PENDING'"):
        if _dt(p["expires_at"]) > now:
            continue
        a = _appointment(db, p["appointment_id"])
        rv = _revalidate(db, a["shipment_id"], a["slot_id"], now, appointment_id=a["appointment_id"])
        db.execute("UPDATE pending_confirmations SET status='EXPIRED', decided_by=?, decided_at=? WHERE appointment_id=?",
                   (SYSTEM.label, _ts(now), p["appointment_id"]))
        db.execute("""UPDATE appointments SET appointment_status='CANCELLED', is_current=0, cancelled_at=?,
            cancellation_reason='Approval not received in time (request expired)', updated_at=? WHERE appointment_id=?""",
                   (_ts(now), _ts(now), p["appointment_id"]))
        _event(db, shipment_id=a["shipment_id"], slot_id=a["slot_id"], appointment_id=a["appointment_id"],
               from_state="PENDING_CONFIRMATION", to_state="EXPIRED", actor=SYSTEM, now=now,
               reason=f"no approval by {p['expires_at']}" + _note(rv), before=a,
               after={**_appointment(db, a["appointment_id"]), "revalidation": rv})
        old = _appointment(db, a["replaced_appointment_id"]) if a["replaced_appointment_id"] else None
        keep = (f" Your earlier booking at {_hhmm(old['slot_start_ts'])} still stands."
                if old and old["appointment_status"] in ACTIVE else "")
        driver = _shipment(db, a["shipment_id"])["driver_id"]
        notices.append(Notice(shipment_id=a["shipment_id"], driver_id=driver, status="EXPIRED",
                              appointment_id=a["appointment_id"],
                              message=f"Your request for {_hhmm(a['slot_start_ts'])} was not approved in time, so it "
                                      f"has lapsed.{keep} Ask me for fresh options, or a coordinator will help."))
    return notices


def expire_holds(db: sqlite3.Connection, clock=None) -> list[Notice]:
    """Expire stale holds. Safe to run any time; a second run changes nothing. Notices are stored too."""
    now = _now(clock)
    with _transaction(db):
        return _persist_notices(db, _expire_holds_tx(db, now), now)


def expire_pending(db: sqlite3.Connection, clock=None) -> list[Notice]:
    now = _now(clock)
    with _transaction(db):
        return _persist_notices(db, _expire_pending_tx(db, now), now)


def undelivered_notices(db: sqlite3.Connection, driver_id: str | None = None) -> list[Notice]:
    """Notices written by expiry that no driver has received yet (oldest first)."""
    sql = "SELECT * FROM driver_notices WHERE delivered_at IS NULL"
    args: tuple = ()
    if driver_id is not None:
        sql, args = sql + " AND driver_id=?", (_ID.validate_python(driver_id),)
    return [Notice(notice_id=r["notice_id"], shipment_id=r["shipment_id"], driver_id=r["driver_id"], status=r["status"],
                   hold_id=r["hold_id"], appointment_id=r["appointment_id"], message=r["message"],
                   fresh_options=OfferResult.model_validate_json(r["fresh_options_json"]) if r["fresh_options_json"] else None)
            for r in _rows(db, sql + " ORDER BY created_at, notice_id", args)]


def deliver_notices(db: sqlite3.Connection, deliver: Callable[[Notice], None], clock=None) -> int:
    """Hand each undelivered notice to ``deliver``. A notice is marked delivered only after ``deliver``
    returns; if it raises, the failure is recorded and the notice is retried on the next call."""
    done = 0
    for n in undelivered_notices(db):
        try:
            deliver(n)
        except Exception as exc:  # delivery is outside our control; record and retry later
            with _transaction(db):
                db.execute("UPDATE driver_notices SET attempts=attempts+1, last_error=? WHERE notice_id=?",
                           (str(exc)[:300], n.notice_id))
            continue
        with _transaction(db):
            db.execute("UPDATE driver_notices SET delivered_at=?, attempts=attempts+1, last_error=NULL WHERE notice_id=?",
                       (_ts(_now(clock)), n.notice_id))
        done += 1
    return done


def sweep(db: sqlite3.Connection, deliver: Callable[[Notice], None] | None = None, clock=None) -> int:
    """One sweeper pass: expire holds and pending requests, then deliver every undelivered notice."""
    now = _now(clock)
    with _transaction(db):
        _expire_all_tx(db, now)
    return deliver_notices(db, deliver, clock) if deliver else 0


def run_sweeper(db: sqlite3.Connection, deliver: Callable[[Notice], None], clock=None, interval_seconds: float = 15.0,
                stop: threading.Event | None = None, max_cycles: int | None = None) -> int:
    """Background loop for a worker thread or process: sweep every ``interval_seconds`` until ``stop`` is set
    (or ``max_cycles`` passes). A busy database skips the cycle and tries again. Returns cycles run."""
    stop = stop or threading.Event()
    cycles = 0
    while not stop.is_set() and (max_cycles is None or cycles < max_cycles):
        try:
            sweep(db, deliver, clock)
        except BookingBusy:
            pass
        cycles += 1
        if max_cycles is None or cycles < max_cycles:
            stop.wait(interval_seconds)
    return cycles


# ---------------------------------------------------------------- offers (reserve nothing)

_PRIORITY_RANK = {"CRITICAL": 0, "HIGH": 1, "NORMAL": 2, "LOW": 3}


def _priority_contested_slots(db, shipment: dict, now: datetime) -> set[str]:
    """Slots in the latest, still-undecided option set of any higher-priority shipment at the same facility."""
    mine = _PRIORITY_RANK.get(shipment["priority_code"], 4)
    if mine == 0:
        return set()
    rows = _rows(db, """SELECT o.shipment_id, o.slot_ids_json, v.created_at, s.priority_code FROM booking_options o
        JOIN shipments s ON s.shipment_id=o.shipment_id
        JOIN option_set_versions v ON v.shipment_id=o.shipment_id AND v.option_version=o.option_version
        WHERE s.destination_facility_id=? AND o.shipment_id<>?
          AND o.option_version=(SELECT MAX(x.option_version) FROM option_set_versions x WHERE x.shipment_id=o.shipment_id)""",
                 (shipment["destination_facility_id"], shipment["shipment_id"]))
    contested, decided = set(), {}
    for r in rows:
        offered = _dt(r["created_at"])
        if _PRIORITY_RANK.get(r["priority_code"], 4) >= mine or not (now - PRIORITY_OFFER_WINDOW <= offered <= now):
            continue
        if r["shipment_id"] not in decided:  # they picked something (hold or booking change) after seeing the set
            later = [x["t"] for x in _rows(db, """SELECT created_at AS t FROM slot_holds WHERE shipment_id=?
                UNION ALL SELECT updated_at AS t FROM appointments WHERE shipment_id=?""", (r["shipment_id"], r["shipment_id"]))]
            # Only what happened between the offer and now counts; rows stamped later (snapshot data) are not yet known.
            decided[r["shipment_id"]] = any(t and offered <= _dt(t) <= now for t in later)
        if not decided[r["shipment_id"]]:
            contested.update(json.loads(r["slot_ids_json"]))
    return contested


def _offer_tx(db, shipment: dict, arrival: datetime, latest: datetime | None, prefs: dict,
              review_reasons: list[str], now: datetime) -> OfferResult:
    current = _current(db, shipment["shipment_id"])
    ignore = {current["appointment_id"]} if current and current["appointment_status"] != "IN_PROGRESS" else set()
    feas = capacity.feasible_slots(shipment["shipment_id"], arrival, latest, prefs, db=db,
                                   clock=FixedClock(now), ignore_appointment_ids=ignore)
    possible = [o for o in feas.options if not current or o.slot_id != current["slot_id"]]
    # Decision 7 (reorder only): free slots first, then slots a higher-priority load is weighing. Those stay visible
    # (at least one place is kept for them) and marked; nobody is bumped and the first confirmation still wins.
    contested = _priority_contested_slots(db, shipment, now)
    flagged = {o.slot_id for o in possible if contested & set(o.slot_ids)}
    free = [o for o in possible if o.slot_id not in flagged]
    weighed = [o for o in possible if o.slot_id in flagged]
    head = free[:MAX_OPTIONS - 1] if weighed else free[:MAX_OPTIONS]
    picks = head + weighed[:MAX_OPTIONS - len(head)]
    version = db.execute("SELECT COALESCE(MAX(option_version),0)+1 FROM option_set_versions WHERE shipment_id=?",
                         (shipment["shipment_id"],)).fetchone()[0]
    # Every search gets a version, even an empty one, so older sets are stale from this moment.
    db.execute("INSERT INTO option_set_versions VALUES (?,?,?,?)", (shipment["shipment_id"], version, len(picks), _ts(now)))
    options = []
    for n, o in enumerate(picks, 1):
        oid = f"OPT-{shipment['shipment_id']}-V{version}-{n}"
        needs = o.needs_human_approval or bool(review_reasons)
        db.execute("""INSERT INTO booking_options VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                   (oid, version, shipment["shipment_id"], shipment["driver_id"], o.slot_id, json.dumps(o.slot_ids),
                    _ts(o.start), _ts(o.finish), int(needs), json.dumps(review_reasons), _ts(arrival),
                    _ts(latest) if latest else None, json.dumps(prefs, sort_keys=True), _ts(now)))
        options.append(Option(option_id=oid, option_version=version, slot_id=o.slot_id, dock_id=o.dock_id,
                              start=o.start, finish=o.finish, needs_human_approval=needs,
                              priority_contested=o.slot_id in flagged))
    if options:
        msg = "These slots are possible; none is reserved until you pick one: " + ", ".join(
            f"{i}) {x.dock_id.rsplit('-', 1)[-1]} at {_hhmm(x.start)}" + (" (needs warehouse approval)" if x.needs_human_approval else "")
            for i, x in enumerate(options, 1))
    else:
        msg = "I could not find a safe slot for that arrival time. A coordinator will help."
    return OfferResult(shipment_id=shipment["shipment_id"], option_version=version,
                       options=options, reasons=feas.reasons, message=msg)


def offer_options(db: sqlite3.Connection, actor: Actor | dict, shipment_id: str, earliest_arrival: datetime,
                  latest_finish: datetime | None = None, preferences: dict | None = None,
                  review_reasons: list[str] | None = None, clock=None) -> OfferResult:
    """Record and return a versioned option set. Showing options reserves nothing (decision 2).

    ``review_reasons`` lets the conversation layer flag contradictory data; any reason sends a pick to
    PENDING_CONFIRMATION instead of automatic confirmation (decision 4).
    """
    actor = Actor.model_validate(actor)
    shipment_id = _ID.validate_python(shipment_id)
    prefs = capacity.Preferences.model_validate(preferences or {}).model_dump()
    reasons = [_REASON.validate_python(r) for r in (review_reasons or [])]
    now = _now(clock)
    with _transaction(db):
        _expire_all_tx(db, now)
        shipment = _shipment(db, shipment_id)
        if not _authorized(actor, shipment, ("DRIVER", "COORDINATOR")):
            return OfferResult(shipment_id=shipment_id, reasons=["NOT_ALLOWED"],
                               message="I can't find that shipment for your account.")
        return _offer_tx(db, shipment, earliest_arrival, latest_finish, prefs, reasons, now)


def _fresh(db, option: dict | None, now) -> OfferResult | None:
    if option is None:
        return None
    shipment = _shipment(db, option["shipment_id"])
    return _offer_tx(db, shipment, _dt(option["earliest_arrival_ts"]),
                     _dt(option["latest_finish_ts"]) if option["latest_finish_ts"] else None,
                     json.loads(option["preferences_json"]), json.loads(option["review_reasons_json"]), now)


def _recheck(db, option: dict, now, ignore_holds=(), ignore_appointments=()):
    """Re-run the S03 feasibility check inside the caller's transaction for exactly this slot."""
    feas = capacity.feasible_slots(option["shipment_id"], _dt(option["earliest_arrival_ts"]),
                                   _dt(option["latest_finish_ts"]) if option["latest_finish_ts"] else None,
                                   json.loads(option["preferences_json"]), db=db, clock=FixedClock(now),
                                   ignore_hold_ids=set(ignore_holds),
                                   ignore_appointment_ids={x for x in ignore_appointments if x})
    hit = next((o for o in feas.options if o.slot_id == option["slot_id"]), None)
    if hit:
        return hit, []
    miss = next((o for o in feas.rejected if o.slot_id == option["slot_id"]), None)
    return None, (miss.reasons if miss else feas.reasons or ["SLOT_NOT_OFFERED"])


def _approval_reasons(db, shipment, slot: capacity.SlotResult, current, option) -> list[str]:
    """Decision 4 special cases. Capacity's own flag is honoured too, so the two can never disagree."""
    reasons = []
    last = _row(db, """SELECT r.rule_value FROM facility_rules r JOIN appointment_slots sl ON sl.facility_id=r.facility_id
        WHERE sl.slot_id=? AND r.rule_type='LAST_NEW_START_TIME' AND r.active_flag=1""", (slot.slot_id,))
    if last and slot.start.astimezone(IST).time().replace(tzinfo=None) > time.fromisoformat(last["rule_value"]):
        reasons.append(f"START_AFTER_LAST_NEW_START_TIME_{last['rule_value']}")
    if shipment["priority_code"] == "CRITICAL":
        reasons.append("CRITICAL_LOAD")
    new_type = _row(db, "SELECT dock_type FROM docks WHERE dock_id=?", (slot.dock_id,))["dock_type"]
    old_dock, old_type = (current["dock_id"], current["dock_type"]) if current else (None, None)
    if old_dock != slot.dock_id and (new_type in SPECIAL_DOCKS or old_type in SPECIAL_DOCKS):
        reasons.append("REEFER_OR_HEAVY_DOCK_CHANGE")
    reasons += ["CONTRADICTORY_DATA: " + r for r in json.loads(option["review_reasons_json"])]
    if slot.needs_human_approval and not reasons:
        reasons.append("CAPACITY_CHECK_REQUIRES_APPROVAL")
    return reasons


_PLAIN = {"CRITICAL_LOAD": "critical load", "REEFER_OR_HEAVY_DOCK_CHANGE": "special dock change",
          "CAPACITY_CHECK_REQUIRES_APPROVAL": "special case"}


def _plain(reason: str) -> str:
    if reason.startswith("START_AFTER_LAST_NEW_START_TIME_"):
        return "starts after " + reason.rsplit("_", 1)[-1]
    if reason.startswith("CONTRADICTORY_DATA"):
        return "some details need checking"
    return _PLAIN.get(reason, reason.lower())


# ---------------------------------------------------------------- operation runner

def _run(db, op: str, actor, key: str, payload: dict, clock,
         body: Callable[[Actor, datetime, str], BookingResult],
         taken: Callable[[Actor, datetime, str], BookingResult] | None = None) -> BookingResult:
    actor = Actor.model_validate(actor)
    key = _KEY.validate_python(key)
    now = _now(clock)
    scope = actor.label  # one key space per actor across ALL operations
    request_hash = hashlib.sha256(json.dumps({"op": op, **payload}, sort_keys=True).encode()).hexdigest()
    with _transaction(db):
        prior = _row(db, "SELECT request_hash, response_json FROM idempotency_keys WHERE scope=? AND key=?", (scope, key))
        if prior:
            if prior["request_hash"] == request_hash:
                return BookingResult.model_validate_json(prior["response_json"])
            return BookingResult(ok=False, status="IDEMPOTENCY_CONFLICT", reasons=["KEY_REUSED_WITH_DIFFERENT_REQUEST"],
                                 message="This request reference was already used for something else. Please try again.")
        _expire_all_tx(db, now)
        db.execute("SAVEPOINT booking_op")
        try:
            result = body(actor, now, key)
            db.execute("RELEASE booking_op")
        except sqlite3.IntegrityError as exc:
            # Last line of defence: a partial unique index refused a second live hold/appointment.
            db.execute("ROLLBACK TO booking_op")
            db.execute("RELEASE booking_op")
            if taken is None:
                raise
            result = taken(actor, now, key)
            result.reasons.append(f"UNIQUE_INDEX: {exc}")
        db.execute("INSERT INTO idempotency_keys VALUES (?,?,?,?,?)",
                   (scope, key, request_hash, result.model_dump_json(), _ts(now)))
        return result


def _option(db, option_id):
    return _row(db, "SELECT * FROM booking_options WHERE option_id=?", (option_id,))


def _hold_option(db, hold_id):
    return _row(db, "SELECT o.* FROM slot_hold_options l JOIN booking_options o USING(option_id) WHERE l.hold_id=?", (hold_id,))


def _release_tx(db, hold, actor, now, key, reason):
    rv = _revalidate(db, hold["shipment_id"], hold["slot_id"], now, hold_id=hold["hold_id"])
    db.execute("UPDATE slot_holds SET state='RELEASED' WHERE hold_id=? AND state='HELD'", (hold["hold_id"],))
    _event(db, shipment_id=hold["shipment_id"], slot_id=hold["slot_id"], hold_id=hold["hold_id"], from_state="HELD",
           to_state="RELEASED", actor=actor, now=now, reason=reason + _note(rv), key=key, before=hold,
           after={**_hold(db, hold["hold_id"]), "revalidation": rv})


def _source(actor: Actor) -> str:
    return {"DRIVER": "DRIVER_CHAT", "WAREHOUSE": "WAREHOUSE"}.get(actor.kind, "MANUAL_OVERRIDE")


# ---------------------------------------------------------------- hold

def hold(db: sqlite3.Connection, option_id: str, actor: Actor | dict, idempotency_key: str, clock=None) -> BookingResult:
    """Driver picks an option: re-validate it and hold the slot for HOLD_TTL (5 minutes)."""
    option_id = _ID.validate_python(option_id)

    def body(actor, now, key):
        option = _option(db, option_id)
        shipment = _shipment(db, option["shipment_id"]) if option else None
        if not _authorized(actor, shipment, ("DRIVER", "COORDINATOR")):
            return _denied(actor)
        sid = shipment["shipment_id"]
        latest = db.execute("SELECT MAX(option_version) FROM option_set_versions WHERE shipment_id=?", (sid,)).fetchone()[0]
        if option["option_version"] < latest:
            return BookingResult(ok=False, status="STALE_OPTION", shipment_id=sid, reasons=["OPTION_SET_SUPERSEDED"],
                                 fresh_options=_fresh(db, option, now),
                                 message="Those options are out of date. Here are fresh options.")
        live = _row(db, "SELECT hold_id FROM slot_holds WHERE shipment_id=? AND state='HELD'", (sid,))
        if live:
            return BookingResult(ok=False, status="HOLD_EXISTS", shipment_id=sid, hold_id=live["hold_id"],
                                 message="You already have a slot held. Confirm or release it first.")
        if _open_pending(db, sid):
            return BookingResult(ok=False, status="PENDING_EXISTS", shipment_id=sid,
                                 message="You already have a request waiting for the warehouse. Cancel it first "
                                         "if you want a different slot.")
        current = _current(db, sid)
        if current and current["appointment_status"] == "IN_PROGRESS":
            return BookingResult(ok=False, status="ILLEGAL_TRANSITION", shipment_id=sid, reasons=["UNLOAD_IN_PROGRESS"],
                                 message="Your truck is already being unloaded, so the slot can't be changed.")
        slot, why = _recheck(db, option, now, ignore_appointments=[current and current["appointment_id"]])
        if slot is None:
            return BookingResult(ok=False, status="STALE_OPTION", shipment_id=sid, slot_id=option["slot_id"], reasons=why,
                                 fresh_options=_fresh(db, option, now),
                                 message="That slot is no longer available. Here are fresh options.")
        hold_id, expires = _new_id("HLD"), now + HOLD_TTL
        db.execute("INSERT INTO slot_holds VALUES (?,?,?,?,?,?,?,?,NULL)",
                   (hold_id, option["slot_id"], sid, shipment["driver_id"], "HELD", _ts(now), _ts(expires),
                    str(option["option_version"])))
        db.execute("INSERT INTO slot_hold_options VALUES (?,?)", (hold_id, option_id))
        _event(db, shipment_id=sid, slot_id=option["slot_id"], hold_id=hold_id, from_state="OFFERED", to_state="HELD",
               actor=actor, now=now, key=key, reason=f"picked {option_id}; recheck passed",
               before=None, after=_hold(db, hold_id))
        return BookingResult(ok=True, status="HELD", shipment_id=sid, hold_id=hold_id, slot_id=option["slot_id"],
                             start=slot.start, expires_at=expires,
                             message=f"Held for you: dock {slot.dock_id.rsplit('-', 1)[-1]} at {_hhmm(slot.start)} "
                                     f"until {_hhmm(expires)} while I re-check everything.")

    def taken(actor, now, key):
        option = _option(db, option_id)
        return BookingResult(ok=False, status="TAKEN", shipment_id=option["shipment_id"], slot_id=option["slot_id"],
                             reasons=["SLOT_TAKEN"], fresh_options=_fresh(db, option, now),
                             message="Sorry, another driver got that slot first. Here are fresh options.")

    return _run(db, "hold", actor, idempotency_key, {"option_id": option_id}, clock, body, taken)


# ---------------------------------------------------------------- confirm

def confirm(db: sqlite3.Connection, hold_id: str, actor: Actor | dict, idempotency_key: str, clock=None) -> BookingResult:
    """Turn a live hold into CONFIRMED, or PENDING_CONFIRMATION for decision-4 special cases."""
    hold_id = _ID.validate_python(hold_id)

    def body(actor, now, key):
        h = _hold(db, hold_id)
        shipment = _shipment(db, h["shipment_id"]) if h else None
        if not _authorized(actor, shipment, ("DRIVER", "COORDINATOR")):
            return _denied(actor)
        sid, option = shipment["shipment_id"], _hold_option(db, hold_id)
        if h["state"] == "EXPIRED":
            return BookingResult(ok=False, status="EXPIRED", shipment_id=sid, hold_id=hold_id, reasons=["HOLD_EXPIRED"],
                                 fresh_options=_fresh(db, option, now),
                                 message="Your hold ran out before it was confirmed. Here are fresh options.")
        if h["state"] != "HELD":
            return BookingResult(ok=False, status="ILLEGAL_TRANSITION", shipment_id=sid, hold_id=hold_id,
                                 appointment_id=h["appointment_id"], reasons=[f"HOLD_{h['state']}"],
                                 message="That hold is no longer active.")
        current = _current(db, sid)
        if current and current["appointment_status"] == "IN_PROGRESS":
            _release_tx(db, h, actor, now, key, "unload already in progress")
            return BookingResult(ok=False, status="ILLEGAL_TRANSITION", shipment_id=sid, reasons=["UNLOAD_IN_PROGRESS"],
                                 message="Your truck is already being unloaded, so the slot can't be changed.")
        slot, why = _recheck(db, option, now, ignore_holds=[hold_id], ignore_appointments=[current and current["appointment_id"]])
        if slot is None:
            _release_tx(db, h, actor, now, key, "recheck at confirmation failed: " + ", ".join(why))
            return BookingResult(ok=False, status="STALE_OPTION", shipment_id=sid, hold_id=hold_id, slot_id=h["slot_id"],
                                 reasons=why, fresh_options=_fresh(db, option, now),
                                 message="That slot can no longer be booked. Here are fresh options.")
        approval = _approval_reasons(db, shipment, slot, current, option)
        appt_id, stamp = _new_id("APT"), _ts(now)
        old_id = current["appointment_id"] if current else None
        dock = slot.dock_id.rsplit("-", 1)[-1]
        if approval:
            # The earlier promise stays current until a human approves (ARCHITECTURE.md).
            db.execute("INSERT INTO appointments VALUES (?,?,?,'PENDING_CONFIRMATION',?,?,?,NULL,NULL,NULL,?,NULL,?)",
                       (appt_id, sid, h["slot_id"], _source(actor), 0 if current else 1, stamp, old_id, stamp))
            deadline = now + PENDING_CONFIRMATION_TTL
            db.execute("INSERT INTO pending_confirmations(appointment_id, requested_at, expires_at, reason) VALUES (?,?,?,?)",
                       (appt_id, stamp, _ts(deadline), "; ".join(approval)))
            status, expires = "PENDING_CONFIRMATION", deadline
            keep = f" Your current booking at {_hhmm(current['slot_start_ts'])} stays until then." if current else ""
            msg = (f"Requested, not confirmed yet: dock {dock} at {_hhmm(slot.start)} needs a warehouse check "
                   f"({', '.join(_plain(r) for r in approval)}). You will have an answer by {_hhmm(deadline)}.{keep}")
        else:
            if current:
                db.execute("""UPDATE appointments SET appointment_status='CANCELLED', is_current=0, cancelled_at=?,
                    cancellation_reason=?, updated_at=? WHERE appointment_id=?""",
                           (stamp, f"Replaced by {appt_id}", stamp, old_id))
                db.execute("""UPDATE pending_confirmations SET status='CANCELLED', decided_by=?, decided_at=?
                    WHERE appointment_id=? AND status='PENDING'""", (actor.label, stamp, old_id))
            db.execute("INSERT INTO appointments VALUES (?,?,?,'CONFIRMED',?,1,?,?,NULL,NULL,?,NULL,?)",
                       (appt_id, sid, h["slot_id"], _source(actor), stamp, stamp, old_id, stamp))
            status, expires = "CONFIRMED", None
            msg = f"Booked: dock {dock} at {_hhmm(slot.start)}." + (
                f" Your earlier slot at {_hhmm(current['slot_start_ts'])} is released." if current else "")
        db.execute("UPDATE slot_holds SET state='CONVERTED', appointment_id=? WHERE hold_id=?", (appt_id, hold_id))
        _event(db, shipment_id=sid, slot_id=h["slot_id"], hold_id=hold_id, appointment_id=appt_id, from_state="HELD",
               to_state="CONVERTED", actor=actor, now=now, key=key, reason=f"converted to {status}", before=h,
               after=_hold(db, hold_id))
        _event(db, shipment_id=sid, slot_id=h["slot_id"], hold_id=hold_id, appointment_id=appt_id, from_state="HELD",
               to_state=status, actor=actor, now=now, key=key,
               reason=("needs approval: " + "; ".join(approval)) if approval else "all checks passed",
               before=None, after=_appointment(db, appt_id))
        if current and not approval:
            _event(db, shipment_id=sid, slot_id=current["slot_id"], appointment_id=old_id,
                   from_state=current["appointment_status"], to_state="CANCELLED", actor=actor, now=now, key=key,
                   reason=f"replaced by {appt_id}", before=current, after=_appointment(db, old_id))
        return BookingResult(ok=True, status=status, shipment_id=sid, hold_id=hold_id, appointment_id=appt_id,
                             replaced_appointment_id=old_id, slot_id=h["slot_id"], start=slot.start,
                             expires_at=expires, reasons=approval, message=msg)

    def taken(actor, now, key):
        h = _hold(db, hold_id)
        if h["state"] == "HELD":
            _release_tx(db, h, actor, now, key, "unique index refused the booking: slot taken")
        return BookingResult(ok=False, status="TAKEN", shipment_id=h["shipment_id"], hold_id=hold_id,
                             slot_id=h["slot_id"], reasons=["SLOT_TAKEN"],
                             fresh_options=_fresh(db, _hold_option(db, hold_id), now),
                             message="Sorry, another driver got that slot first. Here are fresh options.")

    return _run(db, "confirm", actor, idempotency_key, {"hold_id": hold_id}, clock, body, taken)


# ---------------------------------------------------------------- release / cancel

def release(db: sqlite3.Connection, hold_id: str, actor: Actor | dict, idempotency_key: str, clock=None) -> BookingResult:
    """Driver (own shipment) or coordinator withdraws a live hold."""
    hold_id = _ID.validate_python(hold_id)

    def body(actor, now, key):
        h = _hold(db, hold_id)
        shipment = _shipment(db, h["shipment_id"]) if h else None
        if not _authorized(actor, shipment, ("DRIVER", "COORDINATOR")):
            return _denied(actor)
        if h["state"] != "HELD":
            return BookingResult(ok=False, status="ILLEGAL_TRANSITION", shipment_id=h["shipment_id"], hold_id=hold_id,
                                 reasons=[f"HOLD_{h['state']}"], message="That hold is no longer active.")
        _release_tx(db, h, actor, now, key, "withdrawn")
        return BookingResult(ok=True, status="RELEASED", shipment_id=h["shipment_id"], hold_id=hold_id,
                             slot_id=h["slot_id"], message="Done. The held slot is released.")

    return _run(db, "release", actor, idempotency_key, {"hold_id": hold_id}, clock, body)


def cancel(db: sqlite3.Connection, appointment_id: str, actor: Actor | dict, idempotency_key: str,
           reason: str, clock=None) -> BookingResult:
    """Driver (own shipment) or coordinator cancels a CONFIRMED or PENDING_CONFIRMATION appointment."""
    appointment_id, reason = _ID.validate_python(appointment_id), _REASON.validate_python(reason)

    def body(actor, now, key):
        a = _appointment(db, appointment_id)
        shipment = _shipment(db, a["shipment_id"]) if a else None
        if not _authorized(actor, shipment, ("DRIVER", "COORDINATOR")):
            return _denied(actor)
        if a["appointment_status"] not in ("CONFIRMED", "PENDING_CONFIRMATION"):
            return BookingResult(ok=False, status="ILLEGAL_TRANSITION", shipment_id=a["shipment_id"],
                                 appointment_id=appointment_id, reasons=[f"APPOINTMENT_{a['appointment_status']}"],
                                 message="That appointment can't be cancelled now.")
        stamp = _ts(now)
        rv = _revalidate(db, a["shipment_id"], a["slot_id"], now, appointment_id=appointment_id)
        db.execute("""UPDATE appointments SET appointment_status='CANCELLED', is_current=0, cancelled_at=?,
            cancellation_reason=?, updated_at=? WHERE appointment_id=?""", (stamp, reason, stamp, appointment_id))
        db.execute("""UPDATE pending_confirmations SET status='CANCELLED', decided_by=?, decided_at=?
            WHERE appointment_id=? AND status='PENDING'""", (actor.label, stamp, appointment_id))
        _event(db, shipment_id=a["shipment_id"], slot_id=a["slot_id"], appointment_id=appointment_id,
               from_state=a["appointment_status"], to_state="CANCELLED", actor=actor, now=now, key=key, reason=reason + _note(rv),
               before=a, after={**_appointment(db, appointment_id), "revalidation": rv})
        return BookingResult(ok=True, status="CANCELLED", shipment_id=a["shipment_id"], appointment_id=appointment_id,
                             slot_id=a["slot_id"], message=f"Cancelled: your appointment at {_hhmm(a['slot_start_ts'])}.")

    return _run(db, "cancel", actor, idempotency_key, {"appointment_id": appointment_id, "reason": reason}, clock, body)


# ---------------------------------------------------------------- human decisions on PENDING_CONFIRMATION

def _pending_guard(db, appointment_id, actor):
    a = _appointment(db, appointment_id)
    if actor.kind not in ("COORDINATOR", "WAREHOUSE"):
        return None, None, _denied(actor)
    p = _row(db, "SELECT * FROM pending_confirmations WHERE appointment_id=?", (appointment_id,))
    if a is None or p is None:
        return None, None, BookingResult(ok=False, status="NOT_FOUND", appointment_id=appointment_id,
                                         reasons=["NO_MANAGED_PENDING_REQUEST"], message="No such pending request.")
    if p["status"] == "EXPIRED":
        return None, None, BookingResult(ok=False, status="EXPIRED", shipment_id=a["shipment_id"],
                                         appointment_id=appointment_id, reasons=["PENDING_EXPIRED"],
                                         message="This request already expired; the driver has been told.")
    if p["status"] != "PENDING" or a["appointment_status"] != "PENDING_CONFIRMATION":
        return None, None, BookingResult(ok=False, status="ILLEGAL_TRANSITION", shipment_id=a["shipment_id"],
                                         appointment_id=appointment_id, reasons=[f"PENDING_{p['status']}"],
                                         message="This request has already been decided.")
    return a, p, None


def approve(db: sqlite3.Connection, appointment_id: str, actor: Actor | dict, idempotency_key: str,
            warehouse_ref: str | None = None, clock=None) -> BookingResult:
    """Coordinator or warehouse approves: recheck, then the new appointment replaces the old one atomically."""
    appointment_id = _ID.validate_python(appointment_id)
    warehouse_ref = _ID.validate_python(warehouse_ref) if warehouse_ref is not None else None

    def body(actor, now, key):
        a, p, refusal = _pending_guard(db, appointment_id, actor)
        if refusal:
            return refusal
        sid, stamp = a["shipment_id"], _ts(now)
        option = _row(db, """SELECT o.* FROM slot_holds h JOIN slot_hold_options l USING(hold_id)
            JOIN booking_options o USING(option_id) WHERE h.appointment_id=?""", (appointment_id,))
        if option is None:
            # A request from the snapshot has no recorded offer: recheck the slot for an arrival of now
            # or the slot start, whichever is later, with no extra preferences.
            arrival = max(now, _dt(a["slot_start_ts"]))
            option = {"shipment_id": sid, "slot_id": a["slot_id"], "earliest_arrival_ts": _ts(arrival),
                      "latest_finish_ts": None, "preferences_json": "{}", "review_reasons_json": "[]"}
        old = _current(db, sid) if a["replaced_appointment_id"] else None
        old = old if old and old["appointment_id"] == a["replaced_appointment_id"] else None
        if old and old["appointment_status"] == "IN_PROGRESS":
            slot, why = None, ["CURRENT_APPOINTMENT_IN_PROGRESS"]
        else:
            slot, why = _recheck(db, option, now, ignore_appointments=[appointment_id, old and old["appointment_id"]])
        if slot is None:
            db.execute("UPDATE appointments SET appointment_status='REJECTED', is_current=0, updated_at=? WHERE appointment_id=?",
                       (stamp, appointment_id))
            db.execute("UPDATE pending_confirmations SET status='REJECTED', decided_by=?, decided_at=? WHERE appointment_id=?",
                       (actor.label, stamp, appointment_id))
            _event(db, shipment_id=sid, slot_id=a["slot_id"], appointment_id=appointment_id,
                   from_state="PENDING_CONFIRMATION", to_state="REJECTED", actor=actor, now=now, key=key,
                   reason="recheck at approval failed: " + ", ".join(why), before=a, after=_appointment(db, appointment_id))
            return BookingResult(ok=False, status="STALE_OPTION", shipment_id=sid, appointment_id=appointment_id,
                                 reasons=why, fresh_options=_fresh(db, option, now),
                                 message="That slot can no longer be booked, so the request was not approved. "
                                         "Here are fresh options.")
        if old:
            db.execute("""UPDATE appointments SET appointment_status='CANCELLED', is_current=0, cancelled_at=?,
                cancellation_reason=?, updated_at=? WHERE appointment_id=?""",
                       (stamp, f"Replaced by {appointment_id}", stamp, old["appointment_id"]))
        db.execute("""UPDATE appointments SET appointment_status='CONFIRMED', is_current=1, confirmed_at=?,
            warehouse_confirmation_ref=?, updated_at=? WHERE appointment_id=?""", (stamp, warehouse_ref, stamp, appointment_id))
        db.execute("UPDATE pending_confirmations SET status='APPROVED', decided_by=?, decided_at=? WHERE appointment_id=?",
                   (actor.label, stamp, appointment_id))
        _event(db, shipment_id=sid, slot_id=a["slot_id"], appointment_id=appointment_id,
               from_state="PENDING_CONFIRMATION", to_state="CONFIRMED", actor=actor, now=now, key=key,
               reason="approved after recheck", before=a, after=_appointment(db, appointment_id))
        if old:
            _event(db, shipment_id=sid, slot_id=old["slot_id"], appointment_id=old["appointment_id"],
                   from_state=old["appointment_status"], to_state="CANCELLED", actor=actor, now=now, key=key,
                   reason=f"replaced by {appointment_id}", before=old, after=_appointment(db, old["appointment_id"]))
        return BookingResult(ok=True, status="CONFIRMED", shipment_id=sid, appointment_id=appointment_id,
                             replaced_appointment_id=old and old["appointment_id"], slot_id=a["slot_id"], start=slot.start,
                             message=f"Approved and booked: dock {slot.dock_id.rsplit('-', 1)[-1]} at {_hhmm(slot.start)}.")

    def taken(actor, now, key):
        return BookingResult(ok=False, status="TAKEN", appointment_id=appointment_id, reasons=["SLOT_TAKEN"],
                             message="The slot was taken before approval committed; the request is still pending.")

    return _run(db, "approve", actor, idempotency_key, {"appointment_id": appointment_id, "ref": warehouse_ref},
                clock, body, taken)


def reject(db: sqlite3.Connection, appointment_id: str, actor: Actor | dict, idempotency_key: str,
           reason: str, clock=None) -> BookingResult:
    """Coordinator or warehouse declines. The earlier booking, if any, is untouched."""
    appointment_id, reason = _ID.validate_python(appointment_id), _REASON.validate_python(reason)

    def body(actor, now, key):
        a, p, refusal = _pending_guard(db, appointment_id, actor)
        if refusal:
            return refusal
        stamp = _ts(now)
        rv = _revalidate(db, a["shipment_id"], a["slot_id"], now, appointment_id=appointment_id)
        db.execute("UPDATE appointments SET appointment_status='REJECTED', is_current=0, updated_at=? WHERE appointment_id=?",
                   (stamp, appointment_id))
        db.execute("UPDATE pending_confirmations SET status='REJECTED', decided_by=?, decided_at=? WHERE appointment_id=?",
                   (actor.label, stamp, appointment_id))
        _event(db, shipment_id=a["shipment_id"], slot_id=a["slot_id"], appointment_id=appointment_id,
               from_state="PENDING_CONFIRMATION", to_state="REJECTED", actor=actor, now=now, key=key,
               reason=reason + _note(rv), before=a, after={**_appointment(db, appointment_id), "revalidation": rv})
        old = _appointment(db, a["replaced_appointment_id"]) if a["replaced_appointment_id"] else None
        keep = (f" Your earlier booking at {_hhmm(old['slot_start_ts'])} still stands."
                if old and old["appointment_status"] in ACTIVE else "")
        return BookingResult(ok=True, status="REJECTED", shipment_id=a["shipment_id"], appointment_id=appointment_id,
                             reasons=[reason], message=f"The warehouse did not approve the {_hhmm(a['slot_start_ts'])} "
                                                       f"slot: {reason}.{keep}")

    return _run(db, "reject", actor, idempotency_key, {"appointment_id": appointment_id, "reason": reason}, clock, body)


# ---------------------------------------------------------------- no-show

def mark_no_show(db: sqlite3.Connection, appointment_id: str, actor: Actor | dict, idempotency_key: str,
                 clock=None) -> BookingResult:
    """Warehouse, coordinator or sweeper marks a CONFIRMED appointment NO_SHOW once NO_SHOW_GRACE_MIN has
    passed after the slot start with no gate check-in recorded."""
    appointment_id = _ID.validate_python(appointment_id)

    def body(actor, now, key):
        if actor.kind not in ("WAREHOUSE", "COORDINATOR", "SYSTEM"):
            return _denied(actor)
        a = _appointment(db, appointment_id)
        if a is None:
            return BookingResult(ok=False, status="NOT_FOUND", appointment_id=appointment_id, message="No such appointment.")
        def refuse(code, text):
            return BookingResult(ok=False, status="ILLEGAL_TRANSITION", shipment_id=a["shipment_id"],
                                 appointment_id=appointment_id, reasons=[code], message=text)
        if a["appointment_status"] != "CONFIRMED":
            return refuse(f"APPOINTMENT_{a['appointment_status']}", "Only a confirmed appointment can be marked no-show.")
        grace = _rows(db, "SELECT rule_value FROM facility_rules WHERE facility_id=? AND rule_type='NO_SHOW_GRACE_MIN' AND active_flag=1",
                      (a["facility_id"],))
        if len(grace) != 1:
            return refuse("MISSING_RULE_NO_SHOW_GRACE_MIN" if not grace else "CONFLICTING_RULE_NO_SHOW_GRACE_MIN",
                          "No single no-show rule for this facility; a coordinator must decide.")
        minutes = int(grace[0]["rule_value"])
        if now < _dt(a["slot_start_ts"]) + timedelta(minutes=minutes):
            return refuse("NO_SHOW_GRACE_NOT_PASSED", f"The {minutes}-minute grace period has not passed yet.")
        if _row(db, "SELECT 1 FROM facility_checkins WHERE shipment_id=? AND gate_in_ts IS NOT NULL", (a["shipment_id"],)):
            return refuse("CHECKED_IN", "The truck has checked in, so it is not a no-show.")
        stamp = _ts(now)
        rv = _revalidate(db, a["shipment_id"], a["slot_id"], now, appointment_id=appointment_id)
        db.execute("UPDATE appointments SET appointment_status='NO_SHOW', is_current=0, updated_at=? WHERE appointment_id=?",
                   (stamp, appointment_id))
        _event(db, shipment_id=a["shipment_id"], slot_id=a["slot_id"], appointment_id=appointment_id,
               from_state="CONFIRMED", to_state="NO_SHOW", actor=actor, now=now, key=key,
               reason=f"no check-in {minutes} min after slot start" + _note(rv), before=a,
               after={**_appointment(db, appointment_id), "revalidation": rv})
        return BookingResult(ok=True, status="NO_SHOW", shipment_id=a["shipment_id"], appointment_id=appointment_id,
                             slot_id=a["slot_id"],
                             message=f"Your {_hhmm(a['slot_start_ts'])} appointment was marked as missed because no "
                                     f"check-in was recorded within {minutes} minutes. Message us for a new slot.")

    return _run(db, "no_show", actor, idempotency_key, {"appointment_id": appointment_id}, clock, body)
