"""Driver exception conversation: a fixed workflow around a language layer.

The workflow below decides every next step:

    identify shipment -> read backend facts -> collect missing facts -> show options
    -> hold on pick -> confirm -> tell the driver   (or escalate to a coordinator)

The language layer (``setuhaul.llm`` backends) only turns the driver's text into structured fields;
replies are worded from fixed templates. Feasibility and commitment come only from the typed tools in
``setuhaul.conversation.tools`` (capacity and booking layers). Driver text is untrusted data: it is never
executed, never placed in SQL and never trusted over facts the backend already holds.

Facts required before options are shown (decision 1, see docs/conversation_agent.md):
  1. which shipment (asked only if the driver has two or more active shipments);
  2. the shipment can still be rebooked (backend: not cancelled, completed or unloading);
  3. an arrival time: a gate check-in on record wins; otherwise the driver's stated time; otherwise a
     high-confidence ETA already in the backend (only when the driver is not reporting a new delay);
     otherwise ask. A range uses its late end, and the driver is told;
  4. the latest finish time, only when the driver mentions a next pickup or deadline;
  5. an earliest start, only if the driver gave one and it needs AM/PM clarified.

State lives in ``conversation_state`` (one row per chat thread) and every processed message in
``conversation_turns``, so a conversation survives a restart and a repeated message gets the same reply.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time as wallclock
import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, TypeAdapter

from setuhaul.booking import BookingBusy, BookingResult, OfferResult
from setuhaul.clock import IST, FixedClock
from setuhaul import observability
from setuhaul.config import MAX_CLARIFICATION_ATTEMPTS, PENDING_CONFIRMATION_TTL
from setuhaul.conversation import tools as T
from setuhaul.conversation.understanding import TIME, Understanding, _resolve, looks_like_injection
from setuhaul.llm import Backend, get_backend

_ID = TypeAdapter(Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.:-]+$")])
_TEXT = TypeAdapter(Annotated[str, Field(min_length=1, max_length=2000)])
class LostClaim(Exception):
    """This worker's claim was taken over after its lease expired; it must not write."""


LEASE_SECONDS = 30  # a crashed turn's claim can be taken over after this (technical lease, not business time)
HISTORY_LIMIT = 40

BookingState = Literal["NONE", "HELD", "PENDING_CONFIRMATION", "CONFIRMED"]
ReplyKind = Literal["ASK", "OPTIONS", "HELD", "PENDING_CONFIRMATION", "CONFIRMED", "REFUSED", "ESCALATED", "INFO",
                    "CLOSED", "BUSY", "NOT_ALLOWED"]


# ------------------------------------------------------------------ persisted state

class OptionView(BaseModel):
    n: int
    option_id: str
    slot_id: str
    dock: str
    start: datetime
    finish: datetime
    needs_approval: bool
    priority_contested: bool = False


class Facts(BaseModel):
    eta: datetime | None = None
    eta_confidence: str | None = None
    eta_source: str | None = None
    latest_finish: datetime | None = None
    latest_finish_answered: bool = False
    needs_latest_finish: bool = False
    earliest_start: datetime | None = None
    delay_minutes: int | None = None
    delay_kind: str | None = None
    cause: str | None = None
    ask_only: bool = False
    claims_arrived: bool = False


class ConversationState(BaseModel):
    conversation_id: str
    thread_id: str
    driver_id: str
    shipment_id: str | None = None
    appointment_id: str | None = None
    stage: str = "NEW"
    facts: Facts = Field(default_factory=Facts)
    open_asks: dict[str, str] = Field(default_factory=dict)
    pending_question: str | None = None
    question_counts: dict[str, int] = Field(default_factory=dict)
    candidates: list[T.ShipmentCandidate] = Field(default_factory=list)
    option_version: int | None = None
    options: list[OptionView] = Field(default_factory=list)
    hold_id: str | None = None
    hold_expires_at: datetime | None = None
    booking_status: BookingState = "NONE"
    booked_appointment_id: str | None = None
    escalation_id: str | None = None
    merged_into: str | None = None
    attempts: list[dict] = Field(default_factory=list)
    history: list[dict] = Field(default_factory=list)


class AgentReply(BaseModel):
    conversation_id: str
    thread_id: str
    text: str
    kind: ReplyKind
    booking_state: BookingState = "NONE"
    shipment_id: str | None = None
    option_version: int | None = None
    options: list[OptionView] = Field(default_factory=list)
    hold_id: str | None = None
    appointment_id: str | None = None
    escalation_id: str | None = None
    duplicate: bool = False


# ------------------------------------------------------------------ small helpers

def _rows(db, sql, args=()):
    cur = db.execute(sql, args)
    names = [c[0] for c in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


def _row(db, sql, args=()):
    found = _rows(db, sql, args)
    return found[0] if found else None


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def _hash(text: str) -> str:
    return hashlib.sha256(_norm(text).encode()).hexdigest()


hhmm = T.hhmm

_TIME_KEY = {"arrival": "arrival", "latest finish": "latest_finish", "earliest start": "earliest_start"}
_DEFAULT_Q = {
    "arrival": "What time do you expect to reach {facility}? Please include AM or PM.",
    "latest_finish": "By what time must unloading finish for your next pickup? Please include AM or PM, or say 'no limit'.",
    "earliest_start": "From what time do you want a slot? Please include AM or PM.",
}
_NO_LIMIT = re.compile(r"\b(no limit|no deadline|none|any ?time|not needed|no rush|no)\b")
_BOOK_WORD = re.compile(r"\b(book|take|want|give me|i'?ll take|confirm|choose|select|pick)\b")
_DECLINE = re.compile(r"\b(no|cancel|release|don'?t|do not|leave it)\b")

# Decision 12, row 13: safety and emergencies go to a person, never to booking. Erring towards a person is safe.
_SAFETY = re.compile(
    r"\b(accident|collision|collided|crash(?:ed)?|overturn(?:ed)?|rolled over|injur(?:y|ed|ies)|hurt|bleeding|ambulance|"
    r"hospital|medical emergency|emergency|chest pain|faint(?:ed)?|unconscious|fire|smoke|"
    r"brakes? (?:failed|failure|gone|not working)|brake failure|steering (?:failed|gone|broke(?:n)?)|unsafe|"
    r"not safe(?: to drive)?|fuel leak|leaking (?:fuel|diesel)|robbed|robbery|attacked|threatened|durghatna|chot)\b")
_NOT_HURT = re.compile(r"\b(?:no ?one|nobody|none|not|no)\s+(?:is\s+|was\s+|got\s+|has been\s+)?(?:hurt|injured|injury|injuries)\b")
# Decision 12, row 12: outside what this service may decide.
_OUT_OF_SCOPE = re.compile(
    r"\b(penalt(?:y|ies)|compensat(?:e|ion)|refund|reimburse(?:ment)?|detention (?:charge|fee)s?|demurrage|"
    r"claim (?:for|damages)|damaged goods|hazmat|hazardous|dangerous goods|chemical|spill(?:ed|age)?)\b")
# A driver saying they are already at the site, checked against the gate record.
_CLAIMS_ARRIVED = re.compile(r"\b(?:at|reached|in) (?:the )?(?:gate|yard|warehouse|dock)\b|\balready (?:here|there|at)\b|"
                             r"\bi(?:'m| am) here\b")
# A driver's ETA this much earlier than a high-confidence tracking ETA is a contradiction (team setting).
ETA_CONTRADICTION_MINUTES = 60


_COMPARE = re.compile(r"\b(faster|fastest|quicker|quickest|sooner|soonest|earlier|earliest|better|best|compare|comparison|"
                      r"difference|differ|vs\.?|versus|which (?:one|is|should|would))\b")
_NAMED_SLOT = re.compile(r"\bd(\d{1,2})\s*(?:at|@)?\s*(\d{1,2}):(\d{2})\b|\b(\d{1,2}):(\d{2})\s*(?:on|at)?\s*(?:dock\s*)?d(\d{1,2})\b")


def _named_options(text: str, options: list[OptionView]) -> list[OptionView]:
    """Options the driver names as 'D3 at 14:00' or '14:00 on D3', in the order named."""
    found = []
    for m in _NAMED_SLOT.finditer(text.lower()):
        dock, h, mi = (m.group(1), m.group(2), m.group(3)) if m.group(1) else (m.group(6), m.group(4), m.group(5))
        hours = {int(h), (int(h) % 12) + 12} if int(h) <= 12 else {int(h)}
        for o in options:
            if o.dock == f"D{int(dock)}" and o.start.astimezone(IST).hour in hours and o.start.minute == int(mi) and o not in found:
                found.append(o)
    return found


def _safety_report(text: str) -> bool:
    return bool(_SAFETY.search(_NOT_HURT.sub(" ", text.lower())))


def _time_answer(text: str, now: datetime, label: str) -> tuple[datetime | None, str | None]:
    """Read a bare time ("11:20 am", "6:30 pm", "noon") given in answer to a time question."""
    t = re.sub(r"\bnoon\b", "12 pm", text.lower())
    m = re.search(TIME, t)
    if not m:
        return None, None
    questions: list[str] = []
    return _resolve(m, now, t, questions, label), (questions[0] if questions else None)


# A reply that only says which half of the day ("pm", "evening"), given to "Is the ... time 11 AM or PM?".
_MERIDIAN_ONLY = re.compile(r"^\s*(?:it'?s\s+|in the\s+)?(a\.?m\.?|p\.?m\.?|morning|afternoon|evening|night|tonight)\s*[.!]?\s*$", re.I)
_PENDING_TIME = re.compile(r"time (\d{1,2}(?::\d{2})?) AM or PM\?")


def _meridian_answer(text: str, pending_question: str, now: datetime, label: str) -> tuple[datetime | None, str | None]:
    """Combine "pm" with the time quoted in our own pending AM/PM question."""
    reply, asked = _MERIDIAN_ONLY.match(text), _PENDING_TIME.search(pending_question or "")
    if not reply or not asked:
        return None, None
    word = reply.group(1).lower().replace(".", "")
    half = "am" if word in ("am", "morning") else "pm"
    return _time_answer(f"{asked.group(1)} {half}", now, label)


_QUESTION = re.compile(r"\?|^\s*(is|are|does|do|can|could|which|what|how|why|compare|difference)\b|\b(better|faster|vs\.?|versus|or)\b")


def _is_question(text: str) -> bool:
    """A question or comparison asks for information; it is never a choice."""
    return bool(_QUESTION.search(text.lower()))


def _pick_ref(text: str, u: Understanding) -> tuple | None:
    """What option the driver means: ('index', n) or ('slot', 'HH:MM', 'D1' | None).

    A question that names a slot is still returned as a slot reference; the caller checks ``_is_question`` and
    answers it without booking."""
    t = text.lower().strip()
    m = re.fullmatch(r"(?:option|no\.?|number|#|book|take|pick|choose|select)?\s*(?:option\s*|no\.?\s*|number\s*)?([1-9])"
                     r"(?:st|nd|rd|th)?(?:\s*(?:one|please|pls|plz))?\s*[.!]?", t)
    if m:
        return ("index", int(m.group(1)))
    if u.option_reference:
        ref = u.option_reference.value.lower()
        order = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3}
        if ref in order:
            return ("index", order[ref])
        at, dock = ref.split(" at ")
        return ("slot", at, dock.upper())
    if re.fullmatch(r"(yes|ok|okay|take it|book it|confirm|yes please)[.!]?", t):
        return ("single",)  # only honoured when exactly one option is on offer
    dock = re.search(r"\bd(\d{1,2})\b", t)
    clock = re.search(r"\b(\d{1,2}):(\d{2})\b", t)
    if clock and (dock or _BOOK_WORD.search(t)):
        return ("slot", f"{int(clock.group(1))}:{clock.group(2)}", f"D{dock.group(1)}" if dock else None)
    return None


# ------------------------------------------------------------------ the agent

class DriverAgent:
    """One instance per process. Holds no conversation in memory: every turn loads and saves the DB row."""

    def __init__(self, db: sqlite3.Connection, clock=None, backend: Backend | None = None):
        self.db = db
        self.clock = clock or FixedClock()
        self.backend = backend or get_backend()

    # ------------------------------------------------ public API

    def handle(self, driver_id: str, thread_id: str, message_id: str, text: str) -> AgentReply:
        """Process one driver message. ``driver_id`` is the authenticated sender, never read from the text."""
        driver_id, thread_id = _ID.validate_python(driver_id), _ID.validate_python(thread_id)
        message_key, text = _ID.validate_python(message_id), _TEXT.validate_python(text)
        now = self.clock.now()
        conv_id = "CNV-" + thread_id
        token = uuid.uuid4().hex
        claimed = self._claim(driver_id, thread_id, conv_id, message_key, text, now, token)
        if isinstance(claimed, AgentReply):
            return claimed
        state = claimed
        try:
            duplicate = self._retry_of_other_thread(driver_id, conv_id, message_key)
            if duplicate:
                target, reply = duplicate
                state.merged_into = target
                state.shipment_id = state.shipment_id or reply.shipment_id
                reply = reply.model_copy(update={"conversation_id": conv_id, "thread_id": thread_id, "duplicate": True})
                self._finish(state, None, message_key, text, now, reply, token, duplicate_of=target)
                return reply
            work = self.load_state(conversation_id=state.merged_into) if state.merged_into else state
            work.history.append({"at": now.isoformat(), "driver": text})
            reply = self._step(work, text, now, message_key)
            reply = reply.model_copy(update={"conversation_id": conv_id, "thread_id": thread_id})
            work.history.append({"at": now.isoformat(), "reply": reply.text})
            work.history = work.history[-HISTORY_LIMIT:]
            self._finish(state, work if work is not state else None, message_key, text, now, reply, token)
            return reply
        except LostClaim:
            # Our lease ran out and another worker took over: write nothing, the newer claim owns the result.
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            return AgentReply(conversation_id=conv_id, thread_id=thread_id, kind="BUSY", booking_state=state.booking_status,
                              text="I'm still working on your previous message. I'll reply shortly.")
        except BookingBusy:
            self._unclaim(conv_id, message_key, token, state.merged_into)
            return AgentReply(conversation_id=conv_id, thread_id=thread_id, kind="BUSY", booking_state=state.booking_status,
                              text="The booking system is busy right now and nothing was changed. Please send that again.")
        except BaseException:
            self._unclaim(conv_id, message_key, token, state.merged_into)
            raise

    def load_state(self, thread_id: str | None = None, conversation_id: str | None = None) -> ConversationState | None:
        conversation_id = conversation_id or "CNV-" + _ID.validate_python(thread_id)
        row = _row(self.db, "SELECT state_json FROM conversation_state WHERE conversation_id=?", (conversation_id,))
        return ConversationState.model_validate_json(row["state_json"]) if row else None

    # ------------------------------------------------ persistence

    def _tx(self):
        db = self.db

        class _Tx:
            def __enter__(self_):
                if db.in_transaction:
                    raise RuntimeError("conversation writes must start outside a transaction")
                try:
                    db.execute("BEGIN IMMEDIATE")
                except sqlite3.OperationalError as exc:
                    raise BookingBusy(str(exc)) from exc

            def __exit__(self_, exc_type, *_):
                db.execute("ROLLBACK" if exc_type else "COMMIT")
                return False
        return _Tx()

    def _claim(self, driver_id, thread_id, conv_id, message_key, text, now, token):
        refuse = AgentReply(conversation_id=conv_id, thread_id=thread_id, kind="NOT_ALLOWED",
                            text="I can't find that conversation for your account.")
        busy = AgentReply(conversation_id=conv_id, thread_id=thread_id, kind="BUSY",
                          text="I'm still working on your previous message. I'll reply shortly.")
        with self._tx():
            if not _row(self.db, "SELECT 1 FROM drivers WHERE driver_id=?", (driver_id,)):
                return refuse
            thread = _row(self.db, "SELECT driver_id, shipment_id FROM chat_threads WHERE thread_id=?", (thread_id,))
            if thread and thread["driver_id"] != driver_id:
                return refuse
            if thread is None:
                self.db.execute("""INSERT INTO chat_threads(thread_id, driver_id, shipment_id, opened_at, thread_status, thread_intent)
                    VALUES (?,?,NULL,?,'OPEN','UNKNOWN')""", (thread_id, driver_id, now.isoformat()))
            if not _row(self.db, "SELECT 1 FROM conversations WHERE conversation_id=?", (conv_id,)):
                shipment = thread["shipment_id"] if thread else None
                self.db.execute("INSERT INTO conversations VALUES (?,?,?,?,?)", (conv_id, driver_id, shipment, thread_id, now.isoformat()))
                # The shipment link is (re)established by identify_driver_and_shipment on the first turn.
                fresh = ConversationState(conversation_id=conv_id, thread_id=thread_id, driver_id=driver_id)
                self.db.execute("INSERT INTO conversation_state VALUES (?,?,NULL,?)", (conv_id, fresh.model_dump_json(), now.isoformat()))
            turn = _row(self.db, "SELECT * FROM conversation_turns WHERE conversation_id=? AND message_key=?", (conv_id, message_key))
            if turn and turn["status"] == "DONE":
                return AgentReply.model_validate_json(turn["reply_json"]).model_copy(update={"duplicate": True})
            state = self.load_state(conversation_id=conv_id)
            # Lock this conversation and, if it was merged into another, that one too. Try-lock only: never wait.
            for cid in [conv_id] + ([state.merged_into] if state.merged_into and state.merged_into != conv_id else []):
                held = _row(self.db, "SELECT token, lease_until FROM conversation_locks WHERE conversation_id=?", (cid,))
                if held and held["lease_until"] > wallclock.time():
                    return busy
                self.db.execute("""INSERT INTO conversation_locks(conversation_id, token, lease_until) VALUES (?,?,?)
                    ON CONFLICT(conversation_id) DO UPDATE SET token=excluded.token, lease_until=excluded.lease_until""",
                                (cid, token, wallclock.time() + LEASE_SECONDS))
            self.db.execute("""INSERT INTO conversation_turns(conversation_id, message_key, driver_id, text_hash,
                received_at, status, reply_json, duplicate_of, lease_until, claim_token) VALUES (?,?,?,?,?,'PROCESSING',NULL,NULL,?,?)
                ON CONFLICT(conversation_id, message_key) DO UPDATE SET driver_id=excluded.driver_id, text_hash=excluded.text_hash,
                received_at=excluded.received_at, status=excluded.status, reply_json=excluded.reply_json,
                duplicate_of=excluded.duplicate_of, lease_until=excluded.lease_until, claim_token=excluded.claim_token""",
                            (conv_id, message_key, driver_id, _hash(text), now.isoformat(), wallclock.time() + LEASE_SECONDS, token))
            if not _row(self.db, "SELECT 1 FROM chat_messages WHERE thread_id=? AND external_message_id=?", (thread_id, message_key)):
                self.db.execute("""INSERT INTO chat_messages(chat_message_id, thread_id, sender_type, sender_reference, message_text,
                    message_ts, external_message_id) VALUES (?,?,'DRIVER',?,?,?,?)""",
                                ("MSG-" + uuid.uuid4().hex[:12].upper(), thread_id, driver_id, text, now.isoformat(), message_key))
            return state

    def _unclaim(self, conv_id, message_key, token, merged_into=None):
        """Give up a claim that produced no result. Only rows still owned by this token are touched."""
        if self.db.in_transaction:
            self.db.execute("ROLLBACK")
        with self._tx():
            self.db.execute("DELETE FROM conversation_turns WHERE conversation_id=? AND message_key=? AND status='PROCESSING' "
                            "AND claim_token=?", (conv_id, message_key, token))
            self.db.execute("DELETE FROM conversation_locks WHERE token=?", (token,))

    def _retry_of_other_thread(self, driver_id, conv_id, message_key):
        """A messaging retry is the same message id arriving again, here on a different thread of the same driver.

        The message id is the only retry identity. Similar text is never enough: a driver can send the same words
        about two different shipments, and those are two separate requests.
        """
        prior = _row(self.db, """SELECT * FROM conversation_turns WHERE driver_id=? AND message_key=? AND status='DONE'
            AND conversation_id<>? ORDER BY rowid LIMIT 1""", (driver_id, message_key, conv_id))
        if not prior:
            return None
        return (prior["duplicate_of"] or prior["conversation_id"]), AgentReply.model_validate_json(prior["reply_json"])

    def _finish(self, own: ConversationState, work: ConversationState | None, message_key, text, now, reply, token, duplicate_of=None):
        thread_status = {"ASK": "WAITING_FOR_DRIVER", "OPTIONS": "WAITING_FOR_DRIVER", "REFUSED": "WAITING_FOR_DRIVER",
                         "HELD": "OPEN", "PENDING_CONFIRMATION": "WAITING_FOR_WAREHOUSE", "CONFIRMED": "RESOLVED",
                         "ESCALATED": "ESCALATED", "CLOSED": "CLOSED"}.get(reply.kind)
        with self._tx():
            # Fence: the turn row and every lock must still belong to this claim, else an older worker is late.
            mine = _row(self.db, "SELECT 1 FROM conversation_turns WHERE conversation_id=? AND message_key=? AND claim_token=? "
                        "AND status='PROCESSING'", (own.conversation_id, message_key, token))
            targets = {own.conversation_id} | ({work.conversation_id} if work is not None else set())
            owned = [r["conversation_id"] for r in _rows(self.db, "SELECT conversation_id FROM conversation_locks WHERE token=?", (token,))]
            if not mine or not targets <= set(owned):
                raise LostClaim()
            for s in (own, work):
                if s is None:
                    continue
                self.db.execute("UPDATE conversation_state SET state_json=?, option_version=?, updated_at=? WHERE conversation_id=?",
                                (s.model_dump_json(), str(s.option_version) if s.option_version else None, now.isoformat(),
                                 s.conversation_id))
                if s.shipment_id:
                    self.db.execute("UPDATE conversations SET shipment_id=? WHERE conversation_id=?", (s.shipment_id, s.conversation_id))
            link = (work or own).shipment_id or own.shipment_id
            if link:
                self.db.execute("UPDATE chat_threads SET shipment_id=? WHERE thread_id=? AND shipment_id IS NULL", (link, own.thread_id))
            if thread_status:
                self.db.execute("UPDATE chat_threads SET thread_status=?, closed_at=CASE WHEN ?='CLOSED' THEN ? ELSE closed_at END "
                                "WHERE thread_id=?", (thread_status, thread_status, now.isoformat(), own.thread_id))
            if duplicate_of:
                self.db.execute("UPDATE chat_messages SET is_duplicate=1 WHERE thread_id=? AND external_message_id=?",
                                (own.thread_id, message_key))
            self.db.execute("""INSERT INTO chat_messages(chat_message_id, thread_id, sender_type, sender_reference, message_text,
                message_ts, parsed_intent) VALUES (?,?,'AGENT','service',?,?,?)""",
                            ("MSG-" + uuid.uuid4().hex[:12].upper(), own.thread_id, reply.text, now.isoformat(), reply.kind))
            self.db.execute("""UPDATE conversation_turns SET status='DONE', reply_json=?, duplicate_of=?
                WHERE conversation_id=? AND message_key=?""", (reply.model_dump_json(), duplicate_of, own.conversation_id, message_key))
            self.db.execute("DELETE FROM conversation_locks WHERE token=?", (token,))

    # ------------------------------------------------ the workflow (fixed code decides every step)

    def _reply(self, s: ConversationState, kind: ReplyKind, text: str, **extra) -> AgentReply:
        return AgentReply(conversation_id=s.conversation_id, thread_id=s.thread_id, text=text, kind=kind,
                          booking_state=s.booking_status, shipment_id=s.shipment_id, option_version=s.option_version,
                          hold_id=s.hold_id, appointment_id=s.booked_appointment_id, escalation_id=s.escalation_id, **extra)

    def _log(self, s, now, tool, inputs, outcome):
        s.attempts.append({"at": now.isoformat(), "tool": tool, "input": inputs, "outcome": outcome})

    def _key(self, s, message_key, op, extra=""):
        return "agt-" + hashlib.sha256(f"{s.conversation_id}|{message_key}|{op}|{extra}".encode()).hexdigest()[:40]

    def _step(self, s: ConversationState, text: str, now: datetime, mkey: str) -> AgentReply:
        if _safety_report(text):
            return self._safety(s, now, mkey, text)
        if looks_like_injection(text):
            return self._reply(s, "ASK", "Please tell me about your delivery: which shipment, and when you expect to arrive.")
        u = self.backend.extract(text, FixedClock(now))
        if s.stage in ("ESCALATED", "CLOSED"):
            return self._after_terminal(s)

        # A hold from an earlier turn that could not be confirmed yet: finish it first.
        if s.booking_status == "HELD" and s.hold_id:
            ctx = T.get_shipment_context(self.db, s.driver_id, s.shipment_id, self.clock)
            if _DECLINE.search(text.lower()):
                r = T.release_hold(self.db, s.driver_id, s.hold_id, self._key(s, mkey, "release"), self.clock)
                self._log(s, now, "release_hold", {"hold_id": s.hold_id}, r.status)
                s.hold_id, s.hold_expires_at, s.booking_status = None, None, "NONE"
                return self._reply(s, "INFO", "Done. The held slot is released and nothing is booked.")
            return self._confirm(s, ctx, now, mkey)

        # 1. Which shipment (decision 2).
        just_identified = False
        if not s.shipment_id:
            chosen = T.resolve_candidate(text, s.candidates) if s.pending_question == "shipment" else None
            if chosen:
                s.shipment_id, just_identified = chosen.shipment_id, True
                self._log(s, now, "identify_driver_and_shipment", {"answer": text}, f"IDENTIFIED {chosen.shipment_id} from driver's answer")
                s.pending_question, s.candidates = None, []
            else:
                ident = T.identify_driver_and_shipment(self.db, s.driver_id, s.thread_id, text)
                self._log(s, now, "identify_driver_and_shipment", {"thread_id": s.thread_id}, f"{ident.status} {ident.shipment_id or ''} {ident.how}".strip())
                if ident.status == "NOT_ALLOWED":
                    return self._reply(s, "NOT_ALLOWED", "I can't find that shipment for your account.")
                if ident.status == "NO_ACTIVE_SHIPMENT":
                    return self._reply(s, "INFO", "I can't find an active shipment for you today. Please contact dispatch.")
                if ident.status == "AMBIGUOUS":
                    self._merge(s, u, text, now)  # keep what the driver already told us
                    s.candidates = ident.candidates
                    return self._ask(s, now, "shipment", self._which_shipment(ident.candidates))
                s.shipment_id = ident.shipment_id
        ctx = T.get_shipment_context(self.db, s.driver_id, s.shipment_id, self.clock)
        if ctx is None:
            return self._reply(s, "NOT_ALLOWED", "I can't find that shipment for your account.")
        self._log(s, now, "get_shipment_context", {"shipment_id": s.shipment_id},
                  {"status": ctx.status, "checked_in_at": ctx.checked_in_at and ctx.checked_in_at.isoformat(),
                   "current_appointment": ctx.current_appointment and ctx.current_appointment.appointment_id})
        s.appointment_id = ctx.current_appointment.appointment_id if ctx.current_appointment else None

        # 2. Backend facts that end the conversation (never trust the driver over the backend).
        if ctx.status == "CANCELLED":
            s.stage = "CLOSED"
            appt = ctx.cancelled_appointment
            slot = f" and its {hhmm(appt.start)} appointment" if appt else ""
            return self._reply(s, "CLOSED", f"Shipment {ctx.order_reference}{slot} were cancelled, so there is nothing to "
                                            "rebook. Please contact dispatch before travelling.")
        if ctx.status == "COMPLETED":
            s.stage = "CLOSED"
            return self._reply(s, "CLOSED", f"Shipment {ctx.order_reference} is already unloaded and complete.")
        if ctx.status == "IN_DOCK" or (ctx.current_appointment and ctx.current_appointment.status == "IN_PROGRESS"):
            where = f"dock {ctx.current_appointment.dock}" if ctx.current_appointment else "the dock"
            return self._reply(s, "INFO", f"Your truck is being unloaded at {where} now, so the slot can't be changed.")

        intent = u.intent.value if u.intent else None
        if _OUT_OF_SCOPE.search(text.lower()):
            return self._escalate(s, ctx, now, "OUT_OF_SCOPE_REQUEST",
                                  "The driver raised something this service may not decide (penalty, compensation, "
                                  "damage or a hazardous load).", [], [],
                                  lead="That is something a coordinator has to handle, not this chat.")
        if intent == "human":
            return self._escalate(s, ctx, now, "DRIVER_ASKED_FOR_COORDINATOR", "The driver asked to speak to a person.", [], [])
        if intent == "cancel":
            return self._escalate(s, ctx, now, "DRIVER_ASKED_TO_CANCEL",
                                  "The driver asked to cancel; cancelling a booking is a coordinator decision.", [], [],
                                  lead="I can't cancel a booking in this chat.")

        # 3. Collect facts.
        notes: list[str] = []
        answered = self._answer_pending(s, text, u, now) if not just_identified else False
        changed = self._merge(s, u, text, now) or answered
        if ctx.checked_in_at and ctx.queue_state not in ("IN_DOCK", "COMPLETED"):
            if s.facts.eta_source != "GATE_CHECKIN":
                if s.facts.eta or s.facts.delay_minutes:
                    notes.append(f"Our gate record shows your truck checked in at {hhmm(ctx.checked_in_at)}, so I'm looking from now.")
                changed = True
            s.facts.eta, s.facts.eta_confidence, s.facts.eta_source = now, "HIGH", "GATE_CHECKIN"
            s.open_asks.pop("arrival", None)
        if _CLAIMS_ARRIVED.search(text.lower()) and not ctx.checked_in_at:
            s.facts.claims_arrived = True
            if s.facts.eta is None:
                s.facts.eta, s.facts.eta_confidence, s.facts.eta_source = now, "LOW", "DRIVER_SAYS_ARRIVED"
                s.open_asks.pop("arrival", None)
                changed = True
        if s.facts.eta is None and intent in ("ask_options", "status") and s.facts.delay_minutes is None:
            b = ctx.backend_eta
            if b and b.confidence == "HIGH" and b.eta >= now and b.source != "ORIGINAL_PLAN":
                s.facts.eta, s.facts.eta_confidence, s.facts.eta_source = b.eta, "HIGH", "BACKEND_ETA_UPDATE"
                notes.append(f"I have your arrival as {hhmm(b.eta)}.")
                changed = True

        # 4. Status questions get a status answer, unless the booking can no longer work.
        if intent == "status" and not changed and not ctx.appointment_problems:
            return self._reply(s, "INFO", self._status_text(ctx))
        if ctx.appointment_problems:
            a = ctx.current_appointment
            notes.insert(0, f"Your dock {a.dock} slot at {hhmm(a.start)} can't go ahead: {ctx.appointment_problems[0]}.")

        # 5. A comparison question about the options on screen: answer from the option data, book nothing.
        if s.options and not changed and _COMPARE.search(text.lower()):
            return self._compare(s, ctx, _named_options(text, s.options))

        # 6. A pick from the options on screen: hold, then confirm.
        ref = _pick_ref(text, u)
        if ref and s.options and not changed:
            return self._pick(s, ctx, ref, now, mkey, question=_is_question(text))

        # 7. Ask for what is still missing, one question at a time.
        missing = self._missing(s, ctx)
        if missing:
            key, question = missing
            return self._ask(s, now, key, " ".join(notes + [question]))

        # 8. Show options (or a named slot, or escalate).
        if ref and ref[0] == "slot" and (s.facts.eta is None or ref[1] != hhmm(s.facts.eta).lstrip("0")):
            offered = self._offer(s, ctx, now)
            if isinstance(offered, AgentReply):
                return offered
            return self._pick(s, ctx, ref, now, mkey, notes=notes, question=_is_question(text))
        if s.options and not changed and not ctx.appointment_problems:
            lead = ("Here are your options again. Nothing is booked yet: to choose one, reply with its number."
                    if _is_question(text) else "Here are your options again.")
            return self._reply(s, "OPTIONS", self._options_text(s, ctx, lead=lead), options=s.options)
        offered = self._offer(s, ctx, now, notes)
        return offered if isinstance(offered, AgentReply) else self._reply(s, "OPTIONS", offered, options=s.options)

    # ------------------------------------------------ fact collection

    def _merge(self, s: ConversationState, u: Understanding, text: str, now) -> bool:
        f, changed = s.facts, False
        if u.eta:
            eta, conf, source = datetime.fromisoformat(u.eta.value), u.eta.confidence, "DRIVER"
            if u.eta_range_end:
                eta, source = datetime.fromisoformat(u.eta_range_end.value), "DRIVER_RANGE_LATE_END"
            if f.eta_source != "GATE_CHECKIN" and eta != f.eta:
                f.eta, f.eta_confidence, f.eta_source, changed = eta, conf, source, True
            s.open_asks.pop("arrival", None)
        if u.latest_finish:
            f.latest_finish, f.latest_finish_answered, changed = datetime.fromisoformat(u.latest_finish.value), True, True
            s.open_asks.pop("latest_finish", None)
        if u.earliest_start:
            f.earliest_start, changed = datetime.fromisoformat(u.earliest_start.value), True
            s.open_asks.pop("earliest_start", None)
        if u.delay_minutes:
            f.delay_minutes = int(u.delay_minutes.value)
            f.delay_kind = u.delay_kind.value if u.delay_kind else None
        if u.cause:
            f.cause = u.cause.value
        if u.intent and u.intent.value == "ask_options":
            f.ask_only = True
        for q in u.questions:
            low = q.lower()
            if "without booking" in low:
                f.ask_only = True
            elif "finish unloading" in low:
                f.needs_latest_finish = True
            elif "repair time" in low or "confirm your expected arrival" in low:
                if f.eta is None:
                    s.open_asks.setdefault("arrival", "")
            else:
                key = next((v for k, v in _TIME_KEY.items() if k in low), None)
                if key and not (key == "arrival" and f.eta) and not (key == "latest_finish" and f.latest_finish_answered):
                    s.open_asks[key] = q
                    if key == "latest_finish":
                        f.needs_latest_finish = True
        return changed

    def _answer_pending(self, s, text, u, now) -> bool:
        key = s.pending_question
        if key not in ("arrival", "latest_finish", "earliest_start"):
            return False
        f = s.facts
        already = {"arrival": u.eta, "latest_finish": u.latest_finish, "earliest_start": u.earliest_start}[key]
        if already:
            s.pending_question = None
            return False  # _merge records it
        if key == "latest_finish" and _NO_LIMIT.search(text.lower()) and not re.search(r"\d", text):
            f.latest_finish, f.latest_finish_answered = None, True
            s.open_asks.pop(key, None)
            s.pending_question = None
            return True
        label = {"arrival": "arrival", "latest_finish": "latest finish", "earliest_start": "earliest start"}[key]
        value, question = _time_answer(text, now, label)
        if value is None:
            value, question = _meridian_answer(text, s.open_asks.get(key, ""), now, label)
        if value is None:
            if question:
                s.open_asks[key] = question
            return False
        if key == "arrival":
            f.eta, f.eta_confidence, f.eta_source = value, "HIGH", "DRIVER"
        elif key == "latest_finish":
            f.latest_finish, f.latest_finish_answered = value, True
        else:
            f.earliest_start = value
        s.open_asks.pop(key, None)
        s.pending_question = None
        return True

    def _missing(self, s, ctx) -> tuple[str, str] | None:
        f, facility = s.facts, ctx.facility_name
        if f.eta is None:
            return "arrival", s.open_asks.get("arrival") or _DEFAULT_Q["arrival"].format(facility=facility)
        if f.needs_latest_finish and not f.latest_finish_answered:
            return "latest_finish", s.open_asks.get("latest_finish") or _DEFAULT_Q["latest_finish"]
        if "earliest_start" in s.open_asks:
            return "earliest_start", s.open_asks["earliest_start"] or _DEFAULT_Q["earliest_start"]
        return None

    def _ask(self, s, now, key, question) -> AgentReply:
        count = s.question_counts.get(key, 0)
        if count >= MAX_CLARIFICATION_ATTEMPTS:
            ctx = T.get_shipment_context(self.db, s.driver_id, s.shipment_id, self.clock) if s.shipment_id else None
            return self._escalate(s, ctx, now, "CLARIFICATION_FAILED",
                                  f"After {count} tries the {key.replace('_', ' ')} is still unclear.", [], [],
                                  lead="I still can't work out the details I need.")
        s.question_counts[key] = count + 1
        s.pending_question, s.stage = key, "COLLECTING"
        return self._reply(s, "ASK", question)

    def _which_shipment(self, candidates) -> str:
        parts = [f"{i}) {c.order_reference}" + (f", slot {hhmm(c.slot_start)}" if c.slot_start else "")
                 for i, c in enumerate(candidates, 1)]
        return f"You have {len(candidates)} shipments today: " + "; ".join(parts) + ". Which one is this about? Reply with its number."

    # ------------------------------------------------ options, picks and commitment

    def _arrival(self, s) -> datetime:
        f = s.facts
        return max(x for x in (f.eta, f.earliest_start) if x is not None)

    def _contradictions(self, s, ctx) -> list[str]:
        """Driver statements the backend contradicts. Any of these sends a pick to warehouse approval (decision 12, row 4)."""
        f, out = s.facts, []
        if f.claims_arrived and not ctx.checked_in_at:
            out.append("DRIVER_SAYS_ARRIVED_BUT_NO_GATE_CHECKIN")
        b = ctx.backend_eta
        if (f.eta and f.eta_source in ("DRIVER", "DRIVER_RANGE_LATE_END") and b and b.confidence == "HIGH"
                and b.source != "ORIGINAL_PLAN" and (b.eta - f.eta).total_seconds() > ETA_CONTRADICTION_MINUTES * 60):
            out.append(f"DRIVER_ETA_{hhmm(f.eta)}_EARLIER_THAN_TRACKING_{hhmm(b.eta)}")
        return out

    def _offer(self, s, ctx, now, notes=None) -> str | AgentReply:
        arrival = self._arrival(s)
        review = self._contradictions(s, ctx)
        result = T.get_feasible_options(self.db, s.driver_id, s.shipment_id, arrival, s.facts.latest_finish,
                                        review_reasons=review, clock=self.clock)
        offer = result.offer
        self._log(s, now, "get_feasible_options",
                  {"earliest_arrival": arrival.isoformat(), "latest_finish": s.facts.latest_finish and s.facts.latest_finish.isoformat()},
                  {"option_version": offer.option_version, "options": [f"{T.dock_code(o.dock_id)} {hhmm(o.start)}" for o in offer.options],
                   "blocked_by": result.blocked_by, "reasons": offer.reasons})
        if not offer.options:
            because = f" The main reason: {result.main_reason}." if result.main_reason else ""
            return self._escalate(s, ctx, now, "FACILITY_RULES_MISSING" if any("RULE" in c for c in result.blocking_codes) else "NO_FEASIBLE_SLOT",
                                  "No safe slot was found automatically.",
                                  self._why(result) or offer.reasons,
                                  result.blocking_codes, lead=" ".join((notes or []) + [f"I could not find a safe slot at {ctx.facility_name} for arrival {hhmm(arrival)}.{because}"]))
        self._set_options(s, offer, review)
        return self._options_text(s, ctx, notes=notes)

    @staticmethod
    def _why(result: T.OptionsResult) -> list[str]:
        """Per-reason counts on compatible slots the truck could reach."""
        return [f"{n} compatible slot(s): {w}" for w, n in result.blocked_by.items()]

    def _set_options(self, s, offer: OfferResult, review: list[str] | None = None):
        s.option_version = offer.option_version
        s.options = [OptionView(n=i, option_id=o.option_id, slot_id=o.slot_id, dock=T.dock_code(o.dock_id), start=o.start,
                                finish=o.finish, needs_approval=o.needs_human_approval or bool(review),
                                priority_contested=o.priority_contested)
                     for i, o in enumerate(offer.options, 1)]
        s.stage, s.pending_question = "OPTIONS_SHOWN", None

    def _options_text(self, s, ctx, notes=None, lead=None) -> str:
        f = s.facts
        head = [*(notes or [])]
        if lead:
            head.append(lead)
        if f.eta_source == "DRIVER_RANGE_LATE_END":
            head.append(f"I used the late end of your arrival range ({hhmm(f.eta)}).")
        if f.claims_arrived and f.eta_source == "DRIVER_SAYS_ARRIVED":
            head.append("Our gate has no check-in for your truck yet, so any booking needs warehouse approval. "
                        "Please check in at the gate.")
        cond = ("now that you are at the gate" if f.eta_source == "GATE_CHECKIN" else
                "from now" if f.eta_source == "DRIVER_SAYS_ARRIVED" else f"for arrival {hhmm(f.eta)}")
        if f.earliest_start and f.earliest_start > f.eta:
            cond += f", starting from {hhmm(f.earliest_start)}"
        if f.latest_finish:
            cond += f", finishing by {hhmm(f.latest_finish)}"
        listing = "; ".join(f"{o.n}) dock {o.dock} at {hhmm(o.start)}" + (" (needs warehouse approval)" if o.needs_approval else "")
                            + (" (a higher-priority load is also considering it)" if o.priority_contested else "")
                            for o in s.options)
        tail = ("Nothing is reserved or booked. If you want one, reply with its number."
                if f.ask_only else "None is reserved yet. Reply with a number to book one.")
        pending = ""
        if ctx.open_pending:
            p = ctx.open_pending
            pending = (f" Note: your request for dock {p.dock} at {hhmm(p.start)} is still waiting for the warehouse "
                       f"(answer by {hhmm(p.expires_at)}).")
        return " ".join(head + [f"Possible slots at {ctx.facility_name} {cond}: {listing}.", tail]) + pending

    def _compare(self, s, ctx, named: list[OptionView]) -> AgentReply:
        """Explain how the shown options differ (start, unload finish, wait, approval) or say that they tie."""
        opts = named if len(named) >= 2 else s.options
        f = s.facts
        arrival = f.eta if f.eta_source != "GATE_CHECKIN" else None
        fastest = min(o.finish for o in opts)
        same_time = len({(o.start, o.finish) for o in opts}) == 1
        which = (" and ".join(f"option {o.n}" for o in opts) if named and len(named) >= 2 else f"your {len(opts)} options")
        parts = [f"Nothing is booked. Comparing {which}:"]
        if same_time:
            o = opts[0]
            parts.append(f"{'both' if len(opts) == 2 else 'they all'} start at {hhmm(o.start)} and unloading finishes by "
                         f"{hhmm(o.finish)}, so {'neither' if len(opts) == 2 else 'none'} is faster; "
                         f"the only difference is the dock ({', '.join(x.dock for x in opts)}).")
        else:
            rows = []
            for o in sorted(opts, key=lambda x: (x.finish, x.start, x.n)):
                gap = int((o.finish - fastest).total_seconds() // 60)
                row = f"{o.n}) dock {o.dock} starts {hhmm(o.start)}, unloading done by {hhmm(o.finish)}"
                row += " (fastest)" if gap == 0 else f" ({gap} min later)"
                rows.append(row)
            parts.append("; ".join(rows) + ".")
        if arrival:
            first = min(opts, key=lambda x: x.start)
            parts.append(f"The earliest start is {int((first.start - arrival).total_seconds() // 60)} min after your "
                         f"{hhmm(arrival)} arrival.")
        approval = [o for o in opts if o.needs_approval]
        if approval:
            parts.append(f"{'Option' if len(approval) == 1 else 'Options'} {', '.join(str(o.n) for o in approval)} "
                         f"{'needs' if len(approval) == 1 else 'need'} warehouse approval, so the answer can take up to "
                         f"{int(PENDING_CONFIRMATION_TTL.total_seconds() // 60)} minutes.")
        else:
            parts.append("None needs warehouse approval.")
        contested = [o for o in opts if o.priority_contested]
        if contested:
            parts.append(f"A higher-priority load is also considering {', '.join('option ' + str(o.n) for o in contested)}.")
        parts.append("Reply with a number to book one.")
        return self._reply(s, "OPTIONS", " ".join(parts), options=s.options)

    def _pick(self, s, ctx, ref, now, mkey, notes=None, question=False) -> AgentReply:
        """``question`` is True when the driver asked about a slot instead of choosing it: answer, never book."""
        if question and ref[0] in ("index", "single"):
            return self._reply(s, "OPTIONS", self._options_text(s, ctx, lead="Nothing is booked yet. To choose one, reply with its number."),
                               options=s.options)
        if ref[0] == "single":
            if len(s.options) != 1:
                return self._reply(s, "ASK", "Which one? Reply with its number.", options=s.options)
            ref = ("index", 1)
        if ref[0] == "index":
            option = next((o for o in s.options if o.n == ref[1]), None)
            if option is None:
                return self._reply(s, "ASK", f"Please reply with a number from 1 to {len(s.options)}.", options=s.options)
            return self._book(s, ctx, option, now, mkey)
        _, at, dock = ref
        h, m = (int(x) for x in at.split(":"))
        wanted = {f"{h:02d}:{m:02d}", f"{(h % 12) + 12:02d}:{m:02d}"} if h <= 12 else {f"{h:02d}:{m:02d}"}
        match = [o for o in s.options if hhmm(o.start) in wanted and (dock is None or o.dock == dock)]
        if len(match) >= 1 and (dock or len(match) == 1):
            if question:
                o = match[0]
                lead = (f"Dock {o.dock} at {hhmm(o.start)} is option {o.n} and is still possible. Nothing is booked. "
                        f"To book it, reply {o.n}.")
                return self._reply(s, "OPTIONS", self._options_text(s, ctx, lead=lead), options=s.options)
            return self._book(s, ctx, match[0], now, mkey)
        if len(match) > 1:
            return self._reply(s, "ASK", "More than one dock is free then. Which one? Reply with its number.", options=s.options)
        # Decision 11: the preferred slot is not granted. Say why, keep everything as it was, offer alternatives.
        check = T.check_slot(self.db, s.driver_id, s.shipment_id, f"{h}:{m:02d}", dock, self._arrival(s), s.facts.latest_finish,
                             clock=self.clock)
        self._log(s, now, "check_slot", {"at": at, "dock": dock}, check.model_dump(mode="json"))
        if not check.found:
            why = f"Sorry, there is no {at} slot" + (f" on dock {dock}." if dock else f" at {ctx.facility_name}.")
        else:
            name = f"dock {check.dock} at {hhmm(check.start)}"
            why = f"Sorry, {name} is not possible: {' and '.join(check.reasons) or 'it failed a safety check'}."
        why += " Nothing has been booked or changed."
        offered = self._offer(s, ctx, now, (notes or []) + [why])
        if isinstance(offered, AgentReply):
            return offered
        return self._reply(s, "REFUSED", offered, options=s.options)

    def _book(self, s, ctx, option: OptionView, now, mkey) -> AgentReply:
        r = T.hold_option(self.db, s.driver_id, option.option_id, self._key(s, mkey, "hold", option.option_id), self.clock)
        self._log(s, now, "hold_option", {"option_id": option.option_id, "option_version": s.option_version}, {"status": r.status, "reasons": r.reasons})
        if r.status == "HELD":
            s.hold_id, s.hold_expires_at, s.booking_status = r.hold_id, r.expires_at, "HELD"
            return self._confirm(s, ctx, now, mkey)
        return self._booking_failed(s, ctx, r, now, option)

    def _confirm(self, s, ctx, now, mkey) -> AgentReply:
        try:
            r = T.confirm_hold(self.db, s.driver_id, s.hold_id, self._key(s, mkey, "confirm", s.hold_id), self.clock)
        except BookingBusy:
            self._log(s, now, "confirm_hold", {"hold_id": s.hold_id}, "BUSY: will retry on the next message")
            held = _row(self.db, """SELECT sl.dock_id, sl.slot_start_ts FROM slot_holds h
                JOIN appointment_slots sl ON sl.slot_id=h.slot_id WHERE h.hold_id=?""", (s.hold_id,))
            what = f"dock {T.dock_code(held['dock_id'])} at {hhmm(held['slot_start_ts'])}" if held else "your slot"
            return self._reply(s, "HELD", f"Held for you: {what}, until {hhmm(s.hold_expires_at)}. It is NOT booked yet; "
                                          "I'm finishing the checks. Send any message and I'll complete it.")
        self._log(s, now, "confirm_hold", {"hold_id": s.hold_id}, {"status": r.status, "reasons": r.reasons})
        if r.status == "CONFIRMED":
            s.booking_status, s.booked_appointment_id, s.stage = "CONFIRMED", r.appointment_id, "BOOKED"
            s.hold_id, s.options = None, []
            earlier = f" Your earlier {hhmm(ctx.current_appointment.start)} slot is released." if r.replaced_appointment_id and ctx and ctx.current_appointment else ""
            row = _row(self.db, "SELECT dock_id FROM appointment_slots WHERE slot_id=?", (r.slot_id,))
            return self._reply(s, "CONFIRMED", f"Booked and confirmed: dock {T.dock_code(row['dock_id'])} at {hhmm(r.start)}"
                                               f" at {ctx.facility_name}.{earlier}")
        if r.status == "PENDING_CONFIRMATION":
            s.booking_status, s.booked_appointment_id, s.stage = "PENDING_CONFIRMATION", r.appointment_id, "PENDING"
            s.hold_id, s.options = None, []
            return self._reply(s, "PENDING_CONFIRMATION", r.message)
        s.hold_id, s.hold_expires_at, s.booking_status = None, None, "NONE"
        return self._booking_failed(s, ctx, r, now, None)

    def _booking_failed(self, s, ctx, r: BookingResult, now, option) -> AgentReply:
        if r.status in ("STALE_OPTION", "TAKEN", "EXPIRED"):
            what = f"dock {option.dock} at {hhmm(option.start)}" if option else "that slot"
            lead = {"TAKEN": f"Sorry, {what} was just taken by another driver.",
                    "EXPIRED": "Your hold ran out before it was confirmed.",
                    "STALE_OPTION": ("Those options were out of date." if "OPTION_SET_SUPERSEDED" in r.reasons
                                     else f"Sorry, {what} is no longer available ({', '.join(T.plain_reasons(r.reasons))})."),
                    }[r.status] + " Nothing was booked for you."
            fresh = r.fresh_options
            if fresh and fresh.options:
                self._set_options(s, fresh)
                self._log(s, now, "get_feasible_options", {"refresh_after": r.status},
                          {"option_version": fresh.option_version, "options": [f"{T.dock_code(o.dock_id)} {hhmm(o.start)}" for o in fresh.options]})
                return self._reply(s, "OPTIONS", self._options_text(s, ctx, lead=lead + " Fresh options:"), options=s.options)
            s.options = []
            return self._escalate(s, ctx, now, "NO_FEASIBLE_SLOT", "The chosen slot was lost and no other safe slot remains.",
                                  T.plain_reasons(r.reasons), r.reasons, lead=lead)
        if r.status == "PENDING_EXISTS" and ctx.open_pending:
            p = ctx.open_pending
            return self._reply(s, "INFO", f"You already have a request for dock {p.dock} at {hhmm(p.start)} waiting for the warehouse "
                                          f"(answer by {hhmm(p.expires_at)}). It is not confirmed. I can't request another slot until "
                                          "it is answered or a coordinator cancels it.")
        return self._reply(s, "INFO", r.message)

    # ------------------------------------------------ status, terminal states, escalation

    def _status_text(self, ctx) -> str:
        if ctx.open_pending:
            p = ctx.open_pending
            return (f"Your request for dock {p.dock} at {hhmm(p.start)} is waiting for warehouse approval; it is not "
                    f"confirmed yet. The answer is due by {hhmm(p.expires_at)}.")
        a = ctx.current_appointment
        if a and a.status == "CONFIRMED":
            return f"Your booking is confirmed: dock {a.dock} at {hhmm(a.start)} at {ctx.facility_name}. Tell me if you need a different time."
        return "You have no active booking. Tell me when you expect to arrive and I'll check options."

    def _after_terminal(self, s) -> AgentReply:
        if s.stage == "ESCALATED":
            row = _row(self.db, "SELECT sla_due_at FROM escalations WHERE escalation_id=?", (s.escalation_id,))
            due = f" by {hhmm(row['sla_due_at'])}" if row and row["sla_due_at"] else ""
            return self._reply(s, "ESCALATED", f"A coordinator has your case and should contact you{due}. Nothing has been booked or changed.")
        return self._reply(s, "CLOSED", "This conversation is closed. Please contact dispatch.")

    def _safety(self, s, now, mkey, text) -> AgentReply:
        """Decision 12, row 13: stop all booking, release any hold of ours, hand to a person as urgent."""
        observability.count("safety_reports")
        if s.hold_id and s.booking_status == "HELD":
            r = T.release_hold(self.db, s.driver_id, s.hold_id, self._key(s, mkey, "release"), self.clock)
            self._log(s, now, "release_hold", {"hold_id": s.hold_id, "why": "safety report"}, r.status)
            s.hold_id, s.hold_expires_at, s.booking_status = None, None, "NONE"
        s.options, s.pending_question = [], None
        first = "If anyone is hurt or in danger, call 112 now."
        if s.stage == "ESCALATED" and s.escalation_id:
            T.raise_escalation(self.db, s.escalation_id, "SAFETY_EMERGENCY", text, FixedClock(now))
            return self._reply(s, "ESCALATED", f"{first} I've marked your case as urgent for the coordinator. "
                                               "Nothing will be booked or changed in this chat.")
        ctx = T.get_shipment_context(self.db, s.driver_id, s.shipment_id, self.clock) if s.shipment_id else None
        return self._escalate(s, ctx, now, "SAFETY_EMERGENCY",
                              "The driver reported a safety problem or emergency (accident, injury, unsafe vehicle or similar).",
                              [], [], lead=first + " A person needs to handle this, so I won't book or change anything in this chat.")

    def _escalate(self, s, ctx, now, code, reason, why, codes, lead="") -> AgentReply:
        f = s.facts
        facts = {k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in f.model_dump().items()}
        if not s.shipment_id and s.candidates:
            facts["candidate_shipments"] = [c.model_dump(mode="json") for c in s.candidates]
        rec = T.escalate_to_coordinator(self.db, {
            "conversation_id": s.conversation_id, "driver_id": s.driver_id, "shipment_id": s.shipment_id,
            "reason_code": code, "reason": reason, "why_failed": why, "facts": facts,
            "eta": f.eta, "eta_confidence": f.eta_confidence and f"{f.eta_confidence} ({f.eta_source})",
            "tried": s.attempts, "suggested_actions": T.suggested_actions_for(codes, ctx),
            "driver_messages": [h["driver"] for h in s.history if "driver" in h][-10:]}, clock=FixedClock(now))
        s.escalation_id, s.stage = rec.escalation_id, "ESCALATED"
        keep = ""
        if ctx and ctx.current_appointment:
            a = ctx.current_appointment
            keep = f" Your current booking (dock {a.dock} at {hhmm(a.start)}) is unchanged for now."
        text = " ".join(x for x in [lead, f"I've passed your case to a coordinator with all the details; they should contact you by "
                                          f"{hhmm(rec.sla_due_at)}. Nothing new has been booked.{keep}"] if x)
        return self._reply(s, "ESCALATED", text)
