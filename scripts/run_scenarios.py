#!/usr/bin/env python3
"""Replay the eight scenarios through the real API from a clean runtime database.

    .venv/bin/python scripts/run_scenarios.py

It resets data/runtime/setuhaul.db, starts the API in-process (FastAPI TestClient, no network), plays scripted
drivers at a controlled clock, and writes deliverables/04_scenario_run/ (one transcript per scenario plus
metrics.md). Nothing is mocked: replies, bookings and hand-off records come from the service. The script stops
with an error if an expected outcome does not happen, so it cannot quietly report a result it did not get.
"""
import json
import re
import sqlite3
import subprocess
import sys
import time
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from setuhaul import booking  # noqa: E402
from setuhaul.api.app import create_app  # noqa: E402
from setuhaul.booking import service as booking_service  # noqa: E402
from setuhaul.clock import IST, FixedClock  # noqa: E402
from setuhaul.config import RUNTIME_DB  # noqa: E402
from setuhaul.db.connection import connect  # noqa: E402
from setuhaul.scheduling import Interval, metrics as sched_metrics, propose  # noqa: E402
from setuhaul.scheduling.comparison import real_snapshot  # noqa: E402

OUT = ROOT / "deliverables/04_scenario_run"
DAY = "2026-08-04"
DESK = {"kind": "COORDINATOR", "id": "desk"}
HANDOFF_FIELDS = ["driver", "shipment", "facts", "eta", "eta_confidence", "what_was_tried", "why_it_failed",
                  "suggested_next_actions", "sla", "facility_contacts", "booking_changes_made", "driver_messages",
                  "created_at"]


class Clock(FixedClock):
    def set(self, hhmm: str, sec: int = 0):
        h, m = hhmm.split(":")
        self._now = datetime(2026, 8, 4, int(h), int(m), sec, tzinfo=IST)


def hm(ts) -> str:
    return datetime.fromisoformat(ts).strftime("%H:%M") if isinstance(ts, str) else ts.strftime("%H:%M")


class Case:
    """One driver conversation: the unit for turns, clarification and takeover measures."""

    def __init__(self, scenario, driver, thread, intent):
        self.scenario, self.driver, self.thread, self.intent = scenario, driver, thread, intent
        self.first = self.last = None
        self.turns = self.asks = self.retries = 0
        self.final = None
        self.arrival = self.booked_start = None
        self.outcome_at = self.outcome_kind = None  # first usable outcome: a booking, a request sent to a human, or a hand-off
        self.appointment_id = None
        self.scn_turns: dict[str, int] = defaultdict(int)
        self.scn_asks: dict[str, int] = defaultdict(int)
        self.scn_last: dict[str, str] = {}


class Runner:
    def __init__(self, client, db, clock):
        self.client, self.db, self.clock = client, db, clock
        self.db.row_factory = sqlite3.Row
        self.names = {r[0]: r[1] for r in db.execute("SELECT driver_id, driver_name FROM drivers")}
        self.cases: dict[tuple, Case] = {}
        self.scenario = None
        self.doc: dict[str, list[str]] = defaultdict(list)
        self.titles: dict[str, str] = {}
        self.wall: dict[str, float] = defaultdict(float)
        self.sim_span: dict[str, list] = {}
        self.caught_at_pick = 0
        self.offers: dict[str, dict] = {}       # option_id -> evidence for every distinct option ever shown
        self.thread_sets: dict[str, list] = defaultdict(list)
        self.shown_log: list[tuple] = []        # (time shown, driver, options) for the cross-driver priority audit
        self.seen_messages: set[tuple] = set()
        self.commits: list[dict] = []           # every committed selection and its recheck evidence
        self.chat_span: dict[str, list] = {}
        self.n = 0
        self.expect_failures: list[str] = []

    # ------------------------------------------------------------ transcript helpers
    def begin(self, key, title, intro):
        self.scenario = key
        self.titles[key] = title
        self.doc[key] += [f"# {title}", "", intro, ""]

    def note(self, text):
        self.doc[self.scenario] += [f"> *{text}*", ""]

    def write(self, *lines):
        self.doc[self.scenario] += list(lines) + [""]

    def event(self, hhmm, text):
        self.clock.set(hhmm)
        self.doc[self.scenario] += [f"**[{hhmm}] Event:** {text}", ""]
        self._span(hhmm)

    def _span(self, hhmm):
        span = self.sim_span.setdefault(self.scenario, [hhmm, hhmm])
        span[1] = hhmm

    # ------------------------------------------------------------ chat
    def say(self, driver, thread, at, text, *, intent="rebook", message_id=None, key=None, expect=None, tag=None):
        self.clock.set(at)
        self.n += 1
        mid = message_id or f"sc-{self.scenario}-{self.n:03}"
        key = key or "idem-" + mid
        case = self.cases.setdefault(tag or thread, Case(self.scenario, driver, thread, intent))
        fresh_message = (driver, thread, mid) not in self.seen_messages  # a retried message is not a new confirmation moment
        self.seen_messages.add((driver, thread, mid))
        # Confirmation moment: before the service handles this message, ask the capacity rules again, right now, about
        # every option shown so far on this thread (all sets, not only the latest).
        checked_now = self._recheck_shown(thread) if fresh_message and self.thread_sets.get(thread) else {}
        t0 = time.perf_counter()
        resp = self.client.post("/v1/driver/messages", headers={"Authorization": "Bearer tok-" + driver, "Idempotency-Key": key},
                                json={"driver_id": driver, "thread_id": thread, "message_id": mid, "text": text})
        self.wall[self.scenario] += time.perf_counter() - t0
        if resp.status_code != 200:
            raise SystemExit(f"API error {resp.status_code} for {driver}/{thread}: {resp.text}")
        r = resp.json()
        who = f"{self.names[driver]} ({driver})"
        self.write(f"**[{at}] {who}:** {text}", f"**Service:** {r['text']}")
        self._span(at)
        span = self.chat_span.setdefault(self.scenario, [at, at])
        span[1] = at
        case.first = case.first or at
        case.last = at
        case.turns += 1
        case.asks += r["kind"] == "ASK"
        case.scn_turns[self.scenario] += 1
        case.scn_asks[self.scenario] += r["kind"] == "ASK"
        case.scn_last[self.scenario] = r["kind"]
        case.retries += bool(r.get("duplicate"))
        case.final = r["kind"]
        if r["kind"] in ("CONFIRMED", "PENDING_CONFIRMATION", "ESCALATED") and not case.outcome_at:
            case.outcome_at, case.outcome_kind = at, r["kind"]
        if r.get("options") and fresh_message:
            self._record_shown(thread, driver, r["options"])
        if r["kind"] in ("CONFIRMED", "PENDING_CONFIRMATION") and fresh_message and r.get("appointment_id"):
            self._record_commit(thread, driver, at, r, checked_now)
        if r["kind"] in ("CONFIRMED", "PENDING_CONFIRMATION"):
            case.appointment_id = r["appointment_id"]
            row = self.db.execute("""SELECT s.slot_start_ts FROM appointments a JOIN appointment_slots s ON s.slot_id=a.slot_id
                WHERE a.appointment_id=?""", (r["appointment_id"],)).fetchone()
            case.booked_start = row[0] if row else None
        if r["kind"] != "ASK":
            m = re.search(r"arrival (\d\d:\d\d)", r["text"])
            if m:
                case.arrival = m.group(1)
        if expect and r["kind"] not in (expect if isinstance(expect, tuple) else (expect,)):
            raise SystemExit(f"Scenario {self.scenario}: expected {expect} from {driver} but got {r['kind']}: {r['text']}")
        return r

    def _feasible_now(self, option_id):
        row = self.db.execute("SELECT * FROM booking_options WHERE option_id=?", (option_id,)).fetchone()
        cur = [r[0] for r in self.db.execute(
            "SELECT appointment_id FROM appointments WHERE shipment_id=? AND is_current=1 AND appointment_status IN ('CONFIRMED','PENDING_CONFIRMATION')",
            (row["shipment_id"],))]
        return booking_service._recheck(self.db, dict(row), self.clock.now(), ignore_appointments=cur)

    def _record_shown(self, thread, driver, options):
        """Every option on a screen is tracked; whether it was feasible at the moment it was shown is checked at once."""
        self.thread_sets[thread].append(options)
        self.shown_log.append((self.clock.now(), driver, options))
        for o in options:
            if o["option_id"] in self.offers:
                continue
            ok, reasons = self._feasible_now(o["option_id"])
            self.offers[o["option_id"]] = {"id": o["option_id"], "thread": thread, "driver": driver, "scenario": self.scenario,
                                           "slot_id": o["slot_id"], "dock": o["dock"], "start": o["start"], 
                                           "shown_ok": bool(ok), "shown_reasons": list(reasons), "checks": [], "set_no": len(self.thread_sets[thread])}

    def _recheck_shown(self, thread):
        """Re-ask the capacity rules about every distinct option shown on this thread so far. Returns option_id -> (feasible, reasons)."""
        result = {}
        for oid in dict.fromkeys(o["option_id"] for st in self.thread_sets[thread] for o in st):
            ok, reasons = self._feasible_now(oid)
            result[oid] = (bool(ok), list(reasons))
            self.offers[oid]["checks"].append((self.clock.now().strftime("%H:%M"), bool(ok), list(reasons)))
        return result

    def _record_commit(self, thread, driver, at, r, checked_now):
        """A selection was committed (booked or sent to a human). It must have been on screen and feasible just before."""
        row = self.db.execute("SELECT slot_id FROM appointments WHERE appointment_id=?", (r["appointment_id"],)).fetchone()
        slot = row[0]
        shown = [o for st in self.thread_sets[thread] for o in st if o["slot_id"] == slot]
        if not shown:
            raise SystemExit(f"Scenario {self.scenario}: {driver} was booked into {slot} which was never shown to them")
        chosen = shown[-1]
        ok, reasons = checked_now.get(chosen["option_id"], (None, ["not rechecked"]))
        self.commits.append({"scenario": self.scenario, "driver": driver, "at": at, "option": chosen["option_id"], "slot": slot,
                             "feasible_before": ok, "reasons": reasons, "outcome": r["kind"]})
        if ok is not True:
            raise SystemExit(f"Scenario {self.scenario}: {driver} was booked into {chosen['option_id']} but the pre-confirmation recheck said {reasons}")

    def count_refusal(self, r):
        """A pick the service refused because the option had gone stale (the service's own check at confirmation)."""
        if r["kind"] == "OPTIONS" and re.search(r"no longer available|out of date", r["text"]):
            self.caught_at_pick += 1

    # ------------------------------------------------------------ database helpers
    def q(self, sql, args=()):
        return self.db.execute(sql, args).fetchall()

    def open_appointments(self, shipment):
        return self.q("""SELECT a.appointment_id, a.appointment_status, s.slot_start_ts, s.dock_id FROM appointments a
            JOIN appointment_slots s ON s.slot_id=a.slot_id WHERE a.shipment_id=? AND a.appointment_status IN
            ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS')""", (shipment,))


def utilisation(db, start_hhmm="09:29"):
    """Slots in use vs usable slots from the first message to the 21:00 last start, one facility, Jaipur."""
    rows = db.execute("""SELECT availability_status, count(*) FROM v_slot_availability WHERE facility_id='FAC-JAI-01'
        AND slot_start_ts>=? AND slot_start_ts<=? GROUP BY 1""", (f"{DAY}T{start_hhmm}:00+05:30", f"{DAY}T21:00:00+05:30")).fetchall()
    c = dict(rows)
    used, free = c.get("OCCUPIED", 0), c.get("AVAILABLE", 0)
    return used, free, c.get("BLOCKED", 0)


def invariants(db, now):
    sql = (ROOT / "tests/concurrency/run_invariants.sql").read_text()
    return dict(db.execute(sql, {"now": now}).fetchall())


# =========================================================================================== scenarios

def s1(R):
    R.begin("01", "Scenario 1: a delay report and clarification questions",
            "Driver DRV012 (shipment SHP1012) reports a repaired tyre. This is the seeded thread THR002, in the style of the "
            "Neemrana tyre message. The service asks only what it does not know, one question at a time. "
            "The driver's scripted answer to the last question changes the deadline (the original 1:30 pm cannot be met by any slot today).")
    d, t = "DRV012", "THR002"
    R.say(d, t, "09:29", "Tyre repaired near Neemrana. I can reach 11:10. I need to leave the warehouse before 1:30 for another pickup.",
          message_id="wa-9002", expect="ASK")
    R.say(d, t, "09:30", "11:10 am", expect="ASK")
    R.say(d, t, "09:31", "Sorry, the pickup is flexible: I can leave by 3 pm", expect="OPTIONS")
    R.write("**What this shows:** the service asked for AM or PM twice (it never guesses), kept the driver's facts between messages, "
            "and showed options only after it had an arrival time and a latest finish. Nothing was reserved: the booking tables are unchanged "
            "until the driver picks one (checked: no hold, no new appointment).")
    held = R.q("SELECT count(*) FROM slot_holds")[0][0]
    assert held == 0 and not [a for a in R.open_appointments("SHP1012")], "options must not reserve anything"


def s2(R):
    R.begin("02", "Scenario 2: the driver asks for later options and compares them",
            "Same driver and thread as scenario 1. The driver asks for later slots, asks which is best, then chooses.")
    d, t = "DRV012", "THR002"
    r = R.say(d, t, "09:33", "Anything later, after 2 pm?", expect="OPTIONS")
    first = r["options"]
    r2 = R.say(d, t, "09:34", "Which is faster?", expect="OPTIONS")
    assert r2["text"].startswith("Nothing is booked. Comparing"), r2["text"]
    same = len({(o["start"], o["finish"]) for o in first}) == 1
    assert ("none is faster" in r2["text"] or "neither is faster" in r2["text"]) == same and ("(fastest)" in r2["text"]) == (not same), r2["text"]
    R.write("**What this shows (comparison):** the service answered the question itself from the option data it had just checked: "
            + ("all the later options start and finish at the same time, so it said none is faster and that only the dock differs, "
               if same else "it named the fastest option and how much later each other one finishes, ")
            + "how long after the driver's arrival the earliest one starts, and whether any needs warehouse approval. Nothing was held or booked.")
    pick = next(o for o in first if o["dock"] == "D3")
    pick_at = hm(pick["start"]).lstrip("0")
    other = next(o for o in first if o["dock"] != "D3" and hm(o["start"]) == hm(pick["start"]))
    q = R.say(d, t, "09:35", f"Is D3 at {pick_at} better than {other['dock']} at {pick_at}?", expect="OPTIONS")
    assert "Nothing is booked" in q["text"] or "Nothing is reserved" in q["text"], q["text"]
    assert not R.open_appointments("SHP1012") and R.q("SELECT count(*) FROM slot_holds")[0][0] == 0, "a question must not hold or book"
    assert "Comparing option" in q["text"], q["text"]
    R.write("**What this shows (question about named slots):** the driver named two slots in a question. The service compared exactly those two and booked nothing "
            "(checked in the database: no hold, no appointment). Only an explicit choice books.")
    r = R.say(d, t, "09:35", str(pick["n"]), expect="CONFIRMED")
    R.count_refusal(r)
    R.write("**What this shows:** a narrower search (after 2 pm) gave a second, versioned set of options. The driver picked D3 at 14:00; "
            "the slot was held, all checks ran again, and it was booked in one step. The earlier option set is now out of date and cannot be booked.")
    assert len(R.open_appointments("SHP1012")) == 1


def s3(R):
    R.begin("03", "Scenario 3: several requests against the same facility schedule",
            "Four more drivers contact Jaipur within a few minutes, each with a different need (heavy load, urgent load, pending request, "
            "reefer). All of them are served from the same schedule, so each answer already reflects the bookings made before it.")
    r = R.say("DRV007", "THR006", "09:36", "Heavy trailer ETA 12:00. Original heavy-bay slot will be missed. What is next?", message_id="wa-9006", expect="ASK")
    R.say("DRV007", "THR006", "09:37", "12 pm", expect="OPTIONS")
    R.say("DRV007", "THR006", "09:38", "1", expect="PENDING_CONFIRMATION")
    R.say("DRV014", "THR004", "09:40", "Origin released me late. ETA 11:25. This load is urgent. Can I get the first possible dock?", message_id="wa-9004", expect="ASK")
    R.say("DRV014", "THR004", "09:41", "11:25 am", expect="OPTIONS")
    R.say("DRV014", "THR004", "09:42", "1", expect="INFO")
    R.say("DRV013", "THR003", "09:44", "I am late by one hour.", message_id="wa-9003", expect="ASK")
    R.say("DRV013", "THR003", "09:45", "reaching 11:00 am", expect="OPTIONS")
    R.say("DRV010", "THR-SHP1010", "09:47", "Reaching 10:55 am, which slots are possible?", expect="OPTIONS")
    R.say("DRV010", "THR-SHP1010", "09:48", "1", expect="CONFIRMED")
    desk = {"Authorization": "Bearer tok-desk"}
    day = R.client.get(f"/v1/coordinator/day?day={DAY}", headers=desk).json()
    new = [b for b in day["bookings"] if b["appointment_id"] not in R.baseline_ids]
    R.write("**Coordinator view (from the API) of what this run has added to the Jaipur schedule so far:**", "",
            "| Appointment | Shipment | Status | Dock | Start | Answer due |", "|---|---|---|---|---|---|",
            *[f"| {b['appointment_id']} | {b['shipment_id']} | {b['appointment_status']} | {b['dock_id'].split('-')[-1]} | {hm(b['start'])} | {hm(b['expires_at']) if b['expires_at'] else '—'} |" for b in sorted(new, key=lambda b: b['start'])])
    R.write("**What this shows:** the heavy load only ever saw the heavy dock (D6), and its booking went to the warehouse because heavy-dock "
            "changes need a human. The reefer saw only the reefer dock (D5) and was booked at once. The urgent driver DRV014 already had a "
            "request waiting for the warehouse, so the service told them plainly and booked nothing new (one open request per truck). "
            "The driver DRV013 was shown options and reminded of their waiting request. No slot appears twice in the table above.")


def s4(R):
    R.begin("04", "Scenario 4: two drivers compete for the same capacity",
            "DRV009 (CRITICAL priority) and DRV001 (LOW priority) both want an early-afternoon dock at Jaipur. Policy (decision 7, Sandeep: "
            "reorder only): while a higher-priority load is weighing a slot, a lower-priority driver still sees it, but after the free slots and "
            "marked. Showing options reserves nothing, nobody is bumped, and whoever confirms first wins.")
    b = R.say("DRV009", "THR-SHP1009", "09:51", "Late. ORD-260804-009 reaching 12:30 pm, which slots are possible?", expect="OPTIONS")
    assert not any(o["priority_contested"] for o in b["options"]), "nothing outranks a CRITICAL load"
    R.say("DRV001", "THR011", "09:52", "What slots are possible after 1 PM if I reach around 12:45?", message_id="wa-9011", intent="rebook", expect="ASK")
    a = R.say("DRV001", "THR011", "09:52", "12:45 pm", expect="OPTIONS")
    marks = [o["priority_contested"] for o in a["options"]]
    assert any(marks) and marks == sorted(marks), marks
    weighed = {o["slot_id"] for o in b["options"]}
    target = next(o for o in a["options"] if o["priority_contested"] and o["slot_id"] == b["options"][0]["slot_id"])
    R.write(f"**What this shows (priority order):** the LOW-priority driver's free slots come first; the slots the CRITICAL load is weighing "
            f"({sum(o['slot_id'] in weighed for o in a['options'])} of the ones shown, including dock {target['dock']} at {hm(target['start'])}) "
            "are still offered, last and marked. Nothing is reserved for either driver.")
    R.say("DRV001", "THR011", "09:53", f"I'll take {target['dock']} at {hm(target['start'])}", expect="CONFIRMED")
    lost = R.say("DRV009", "THR-SHP1009", "09:53", "1", expect="OPTIONS")
    R.count_refusal(lost)
    assert "no longer available" in lost["text"] and "Nothing was booked for you" in lost["text"]
    R.say("DRV009", "THR-SHP1009", "09:54", "1", expect=("PENDING_CONFIRMATION", "CONFIRMED"))
    R.write("**What this shows:** priority changed the order of the LOW driver's list, not the rule that the first confirmation wins: the LOW "
            "driver took a marked slot by name before the CRITICAL driver confirmed, so it was booked. The CRITICAL driver was told plainly "
            "(\"no longer available ... Nothing was booked for you\") and re-offered fresh options; its pick needs warehouse approval because "
            "CRITICAL loads always do. No confirmed slot was taken from anyone.")
    n = R.q("""SELECT count(*) FROM appointments WHERE slot_id=? AND appointment_status IN
        ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS')""", (target["slot_id"],))[0][0]
    assert n == 1, "exactly one appointment must hold the contested slot"


def s5(R):
    R.begin("05", "Scenario 5: an option changes or disappears during the conversation",
            "Three real-world changes happen while a driver is mid-conversation: a cancellation (APT1008 is already cancelled in the data and "
            "its dock D2 10:00 slot is open), a second cancellation that frees capacity the driver can then be offered, and a dock breakdown "
            "that removes an option the driver was about to pick.")
    d, t = "DRV004", "THR008"
    R.say(d, t, "09:56", "I reached late and am in the yard. Has a new dock been assigned?", message_id="wa-9008", expect="OPTIONS")
    R.write("*Driver DRV004's own truck was recorded at the gate at 09:25 (check-in CHK1004), so the service searched from now.*")
    R.say(d, t, "09:56", "Can I have 10:00 at D2? Someone cancelled it.", expect="REFUSED")
    R.write("**What this shows (APT1008):** the cancellation did free the 10:00 slot on D2 in the records, but the slot is still not "
            "usable: a truck (SHP1002) is still unloading at D2 and nothing there is promised until it leaves. The service said so and "
            "offered other docks instead of selling the freed slot.")
    row = R.q("SELECT appointment_id, slot_id FROM appointments WHERE shipment_id='SHP1017' AND appointment_status='CONFIRMED'")[0]
    was = R.q("SELECT dock_id, slot_start_ts FROM appointment_slots WHERE slot_id=?", (row[1],))[0]
    was_txt = f"dock {was[0].rsplit('-', 1)[-1]} at {hm(was[1])}"
    R.event("09:57", f"The customer cancels the receipt for shipment SHP1017 (driver DRV001's booking from scenario 4: {was_txt}), the same way APT1008 was cancelled. A coordinator records it.")
    res = booking.cancel(R.db, row[0], DESK, "run-cancel-shp1017", "Customer cancelled receipt", clock=R.clock)
    assert res.status == "CANCELLED", res
    r = R.say(d, t, "09:57", "Anything after 1 pm?", expect="OPTIONS")
    assert r["options"][0]["slot_id"] == row[1], "the freed slot must be offered"
    pick = r["options"][0]
    R.write(f"**What this shows (cancellation frees capacity):** {was_txt}, taken a few minutes ago, is offered again as option 1, because the cancellation released it.")
    R.event("09:58", f"Dock {pick['dock']} breaks down (door jammed) from 09:30 with no end time, after the options above were shown. It is written into the dock status records.")
    R.db.execute("INSERT INTO dock_status_events VALUES ('DEVT-RUN1',?,'BREAKDOWN','2026-08-04T09:30:00+05:30',NULL,'Door jammed','2026-08-04T09:58:00+05:30')", ("DOCK-JAI-" + pick["dock"],))
    r = R.say(d, t, "09:58", "1", expect="OPTIONS")
    R.count_refusal(r)
    assert "closed then (breakdown)" in r["text"]
    R.say(d, t, "09:59", "1", expect="CONFIRMED")
    R.write(f"**What this shows (breakdown):** option 1 was {pick['dock']} at {hm(pick['start'])}. The check at confirmation found the dock closed, so nothing was booked, "
            f"the driver was told why in plain words, got new options without {pick['dock']}, and picked again.")

def s6(R):
    R.begin("06", "Scenario 6: duplicate and retried messages produce no second booking",
            "Driver DRV006's message is delivered twice (THR001 and THR009, the same WhatsApp message), and then the final \"1\" is sent three "
            "times, twice with the same idempotency key and once with a new key but the same message id.")
    d = "DRV006"
    first = R.say(d, "THR001", "10:05", "Traffic after Shahpura. Reaching around 11:20. Any slot after 12?", message_id="wa-9001", expect="ASK")
    dup = R.say(d, "THR009", "10:05", "Traffic after Shahpura. Reaching around 11:20. Any slot after 12?", message_id="wa-9001",
                key="retry-wa-9001-b", expect="ASK", tag="THR001")
    assert dup["text"] == first["text"] and dup["duplicate"], "the second delivery must get the first reply and be marked duplicate"
    R.say(d, "THR001", "10:06", "11:20 am", expect="OPTIONS")
    R.say(d, "THR001", "10:06", "12 pm", expect="OPTIONS")
    p1 = R.say(d, "THR001", "10:07", "1", message_id="wa-9101", key="idem-wa-9101", expect="CONFIRMED")
    p2 = R.say(d, "THR001", "10:07", "1", message_id="wa-9101", key="idem-wa-9101", expect="CONFIRMED")
    p3 = R.say(d, "THR001", "10:07", "1", message_id="wa-9101", key="idem-wa-9101-b", expect="CONFIRMED")
    assert p1["text"] == p2["text"] == p3["text"]
    count = R.q("SELECT count(*) FROM appointments WHERE shipment_id='SHP1006' AND appointment_status='CONFIRMED'")[0][0]
    ex = R.q("SELECT count(*) FROM escalations WHERE shipment_id='SHP1006'")[0][0]
    assert count == 1 and ex == 0, (count, ex)
    R.write(f"**What this shows:** database check after all five sends: shipment SHP1006 has **{count}** confirmed appointment and **{ex}** hand-off records. "
            "The repeated delivery got the first reply word for word (marked as a duplicate), and the repeated \"1\" returned the first booking "
            "result each time. No second hold, booking or exception was created.")


def s7(R):
    R.begin("07", "Scenario 7: the scheduling tool proposes a new sequence after an ETA update or a gate check-in",
            "The scheduling tool is advisory: it proposes an order of trucks and reserves nothing. This scenario uses the supplied 16:30 "
            "snapshot (the Jaipur evening window 17:00–21:00; SHP1002 still unloading on D2, so D2 is kept unavailable) with three trucks still to place: "
            "SHP1012 (no booking), SHP1013 and SHP1014 (pending requests). The tool is not yet connected to the chat agent, so the events below are fed to it as new facts.")
    R.clock.set("16:30")
    snap = real_snapshot()

    def show(label, at, snapshot):
        result = propose(snapshot)
        m = sched_metrics(snapshot, result)
        order = ", ".join(f"{a.shipment} on {a.dock} at {a.start:%H:%M}" for a in result.assignments) or "none"
        R.write(f"**[{at}] {label}:** {order}.", f"Waiting {m.waiting_minutes:g} min, priority violations {m.priority_violations}, "
                f"schedule changes {m.schedule_changes}, utilisation {m.dock_utilisation:.1%}.")
        for a in result.assignments:  # the tool must never use protected time
            for b in snapshot.blocked:
                assert not (a.dock == b.dock and a.start < b.end and b.start < a.end), "tool used protected capacity"
        for x in result.assignments:
            for y in result.assignments:
                assert x is y or not (x.dock == y.dock and x.start < y.end and y.start < x.end), "tool double-booked"
        R._s7[label] = (result, m)
        return result

    R._s7 = {}
    show("Starting sequence", "16:30", snap)
    R.event("16:34", "Driver of SHP1012 reports a new ETA of 18:30.")
    eta = snap.model_copy(update={"now": snap.now.replace(minute=34), "trucks": tuple(
        t.model_copy(update={"available": snap.now.replace(hour=18, minute=30)}) if t.shipment == "SHP1012" else t for t in snap.trucks)})
    r2 = show("After the ETA update", "16:34", eta)
    R.event("17:05", "SHP1012 checks in at the gate at 17:05.")
    chk = snap.model_copy(update={"now": snap.now.replace(hour=17, minute=5), "trucks": tuple(
        t.model_copy(update={"available": snap.now.replace(hour=17, minute=5)}) if t.shipment == "SHP1012" else t for t in snap.trucks)})
    r3 = show("After the gate check-in", "17:05", chk)
    start = {a.shipment: a for a in R._s7["Starting sequence"][0].assignments}
    new_eta = {a.shipment: a for a in r2.assignments}
    assert any((start[s].dock, start[s].start) != (new_eta[s].dock, new_eta[s].start) for s in start if s in new_eta), "the ETA update must change the sequence"
    R.write("**What this shows:** after the ETA update, SHP1012 moves later (it cannot use a slot before it arrives) and the freed slot goes to the "
            "next truck; after the gate check-in the 17:00 starts have passed, so every proposal starts later. Priority decides order when slots are short (CRITICAL SHP1014 first), "
            "an early or waiting truck never wins by being early alone, and no proposal touched protected capacity or overlapped another (checked by this script). "
            "These are proposals: nothing was booked or promised to a driver.")


def s8(R):
    R.begin("08", "Scenario 8: no safe automatic outcome, so a coordinator gets the full hand-off",
            "Two cases have no safe automatic answer. First, DRV006's Gurugram shipment: the data has no operating-hour or dock rules for that site, "
            "so the service offers nothing automatically. Second, DRV015's reefer (THR005): the only refrigerated dock is in planned maintenance, "
            "and the email to the night shift (OM004) failed, so it is not a confirmation.")
    r = R.say("DRV006", "THR-GGN", "16:31", "ORD-260804-021 reaching 7 pm, which slots are available?", expect="ESCALATED", tag="THR-GGN")
    t = R.say("DRV015", "THR005", "16:32", "Evening traffic. ETA 6:30. Can the reefer unload tonight?", message_id="wa-9005", expect="ESCALATED")
    again = R.say("DRV015", "THR005", "16:33", "Evening traffic. ETA 6:30. Can the reefer unload tonight?", message_id="wa-9005", expect="ESCALATED")
    assert again["text"] == t["text"]
    follow = R.say("DRV015", "THR005", "16:34", "Any update?", expect="ESCALATED")
    desk = {"Authorization": "Bearer tok-desk"}
    rows = R.client.get("/v1/escalations", headers=desk).json()
    rows += R.client.get("/v1/escalations", headers={"Authorization": "Bearer tok-desk-ggn"}).json()
    R.escalations = rows
    R.write("## What the coordinator sees (from the coordinator hand-off list in the API)", "")
    for row in rows:
        h = json.loads(row["handoff_json"])
        missing = [f for f in HANDOFF_FIELDS if h.get(f) in (None, "", [], {})]
        row["_missing"] = missing
        R.write(f"### Hand-off for {row['shipment_id']} ({row['reason_code']}, status {row['status']}, respond by {hm(row['sla_due_at'])})", "",
                "| Part | Content |", "|---|---|",
                f"| Driver | {h['driver']['driver_name']} ({h['driver']['driver_id']}), {h['driver']['phone']} |",
                f"| Shipment | {json.dumps(h['shipment'], default=str)[:600]} |",
                f"| Facts gathered | {json.dumps(h['facts'])} |",
                f"| ETA and confidence | {hm(h['eta']) if h['eta'] else 'none'} ({h['eta_confidence']}) |",
                f"| What was tried | {'; '.join(x['tool'] + ' → ' + str(x.get('outcome', x.get('result', '')))[:60] for x in h['what_was_tried'])} |",
                f"| Why it failed | {' / '.join(h['why_it_failed'])} |",
                f"| Suggested next actions | {' / '.join(h['suggested_next_actions'])} |",
                f"| Response deadline | {h['sla']} |",
                f"| Booking changes made | {h['booking_changes_made']} |",
                f"| Who to call | {json.dumps(h['facility_contacts'])} |",
                f"| Completeness check | {'all 13 required parts present' if not missing else 'MISSING: ' + ', '.join(missing)} |", "",
                "<details><summary>Full record (JSON)</summary>", "", "```json", json.dumps(h, indent=2, sort_keys=True), "```", "", "</details>")
    reefer = next(r for r in rows if r["shipment_id"] == "SHP1015")
    hr = json.loads(reefer["handoff_json"])
    assert any("OM004" in m for m in hr["shipment"]["communication_issues"]), "OM004 failed email must be in the record"
    assert not reefer["_missing"], reefer["_missing"]
    assert R.q("SELECT count(*) FROM escalations WHERE shipment_id='SHP1015'")[0][0] == 1, "retries must not open a second record"
    R.write("**What this shows:** the driver is told no slot exists, the main reason, that a person has the case and by when, and that nothing changed. "
            "The retry and the follow-up (\"Any update?\") opened no second record. The record carries the failed OM004 email so the coordinator knows "
            "the night shift was never told.")


# =========================================================================================== output

def simulate_arrivals(R, cases):
    """Simulate gate-in and dock-in for every rescheduled truck still confirmed at the end, and record them as check-in events.

    Assumptions (stated in metrics.md): a truck reaches the gate at the arrival time it gave (or its recorded gate time); it docks at the
    later of its gate time, its booked start, and the moment the truck before it on the same dock finishes; unloading takes the
    shipment's expected unload minutes. Trucks earlier on the same dock are simulated the same way, from their own records."""
    rows = []
    for c in cases:
        if not c.appointment_id:
            continue
        st = R.q("SELECT appointment_status, shipment_id, slot_id FROM appointments WHERE appointment_id=?", (c.appointment_id,))[0]
        gate_known = R.q("SELECT 1 FROM facility_checkins WHERE shipment_id=? AND gate_in_ts IS NOT NULL", (st[1],))
        if st[0] != "CONFIRMED" or not (c.arrival or gate_known):
            continue
        rows.append((c, st[1], st[2]))
    finish_cache = {}

    def unload_end(appointment_id):
        """When the dock is free again after this appointment (recorded unload end, else simulated)."""
        if appointment_id in finish_cache:
            return finish_cache[appointment_id]
        a = R.q("""SELECT a.shipment_id, sl.dock_id, sl.slot_start_ts, s.expected_unload_min FROM appointments a
            JOIN appointment_slots sl ON sl.slot_id=a.slot_id JOIN shipments s ON s.shipment_id=a.shipment_id
            WHERE a.appointment_id=?""", (appointment_id,))[0]
        chk = R.q("SELECT gate_in_ts, unload_start_ts, unload_end_ts FROM facility_checkins WHERE shipment_id=?", (a[0],))
        if chk and chk[0][2]:
            end = datetime.fromisoformat(chk[0][2])
        else:
            start = datetime.fromisoformat(chk[0][1]) if chk and chk[0][1] else datetime.fromisoformat(a[2])
            end = start + timedelta(minutes=a[3])
        finish_cache[appointment_id] = end
        return end

    out = []
    for c, shipment, slot in sorted(rows, key=lambda r: r[0].booked_start):
        dock, start = R.q("SELECT dock_id, slot_start_ts FROM appointment_slots WHERE slot_id=?", (slot,))[0]
        start = datetime.fromisoformat(start)
        chk = R.q("SELECT checkin_id, gate_in_ts FROM facility_checkins WHERE shipment_id=?", (shipment,))
        gate = datetime.fromisoformat(chk[0][1]) if chk and chk[0][1] else datetime.fromisoformat(f"{DAY}T{c.arrival}:00+05:30")
        before = [r[0] for r in R.q("""SELECT a.appointment_id FROM appointments a JOIN appointment_slots sl ON sl.slot_id=a.slot_id
            WHERE sl.dock_id=? AND sl.slot_start_ts<? AND a.appointment_status IN ('CONFIRMED','IN_PROGRESS','COMPLETED')
            AND a.appointment_id<>?""", (dock, start.isoformat(), c.appointment_id))]
        free = max([unload_end(x) for x in before], default=start)
        dock_in = max(gate, start, free)
        minutes = R.q("SELECT expected_unload_min FROM shipments WHERE shipment_id=?", (shipment,))[0][0]
        end = dock_in + timedelta(minutes=minutes)
        finish_cache[c.appointment_id] = end
        values = (gate.isoformat(), gate.isoformat(), dock_in.isoformat(), dock_in.isoformat(), end.isoformat(), dock,
                  "SIMULATED by the scenario run (gate-in and dock-in)", end.isoformat())
        if chk:
            R.db.execute("""UPDATE facility_checkins SET gate_in_ts=?, yard_queue_enter_ts=coalesce(yard_queue_enter_ts, ?), dock_in_ts=?,
                unload_start_ts=?, unload_end_ts=?, actual_dock_id=?, notes=?, updated_at=?, queue_state='COMPLETED' WHERE shipment_id=?""",
                         (*values, shipment))
        else:
            fac = R.q("SELECT destination_facility_id FROM shipments WHERE shipment_id=?", (shipment,))[0][0]
            R.db.execute("""INSERT INTO facility_checkins(checkin_id, shipment_id, facility_id, gate_in_ts, yard_queue_enter_ts, dock_in_ts,
                unload_start_ts, unload_end_ts, actual_dock_id, notes, updated_at, queue_state) VALUES (?,?,?,?,?,?,?,?,?,?,?,'COMPLETED')""",
                         ("SIM-" + shipment, shipment, fac, *values))
        # Read the wait back from the recorded events, not from the variables above.
        g, d = R.q("SELECT gate_in_ts, dock_in_ts FROM facility_checkins WHERE shipment_id=?", (shipment,))[0]
        wait = int((datetime.fromisoformat(d) - datetime.fromisoformat(g)).total_seconds() // 60)
        out.append({"driver": c.driver, "shipment": shipment, "dock": dock.rsplit("-", 1)[-1], "gate": hm(g), "booked": hm(start.isoformat()),
                    "free": hm(free.isoformat()), "dock_in": hm(d), "wait": wait,
                    "gate_source": "gate record" if chk and chk[0][1] else "arrival the driver gave"})
    return out


def minutes_between(a, b):
    return int((datetime.strptime(b, "%H:%M") - datetime.strptime(a, "%H:%M")).total_seconds() // 60)


def classify(R, c):
    """Final outcome of one conversation, read from the database at the end of the run (not from the last reply)."""
    if c.appointment_id:
        # the audit trail is the truth: an expired request is stored as CANCELLED with an EXPIRED event
        status = R.q("SELECT to_state FROM booking_events WHERE appointment_id=? ORDER BY rowid DESC LIMIT 1", (c.appointment_id,))[0][0]
        return {"CONFIRMED": "booked, no human step", "PENDING_CONFIRMATION": "waiting for a human decision",
                "EXPIRED": "sent to a human, expired unanswered", "CANCELLED": "booked, then cancelled (scripted customer cancellation)",
                }.get(status, status), status
    if c.final == "ESCALATED":
        return "handed to a person (no safe automatic answer)", None
    return "no outcome yet (options shown or told to wait)", None


def metrics_md(R, util_before, util_after, inv, audit, elapsed_wall):
    cases = [c for c in R.cases.values() if c.scenario != "07"]
    cls = {id(c): classify(R, c) for c in cases}
    count = defaultdict(int)
    for c in cases:
        count[cls[id(c)][0]] += 1
    n = len(cases)
    booked = count["booked, no human step"] + count["booked, then cancelled (scripted customer cancellation)"]
    times = [(c, minutes_between(c.first, c.outcome_at)) for c in cases if c.outcome_at]
    offers = list(R.offers.values())
    rechecked = [o for o in offers if o["checks"]]
    never = [o for o in offers if not o["checks"]]
    bad_shown = [o for o in offers if not o["shown_ok"]]
    ever_bad = [o for o in rechecked if any(not ok for _, ok, _ in o["checks"])]
    committed_ok = sum(1 for k in R.commits if k["feasible_before"] is True)
    # simulated waiting covers only appointments still CONFIRMED at the end with a stated arrival or a gate record
    excluded = []
    for c in cases:
        label, status = cls[id(c)]
        if not c.appointment_id:
            continue
        if status != "CONFIRMED":
            excluded.append(f"{c.driver} ({label})")
        elif not any(x["driver"] == c.driver for x in R.sim_waits):
            excluded.append(f"{c.driver} (booked, but no arrival time was stated and no gate record exists)")
    sim = R.sim_waits
    wait_row = ((f"**simulated**: {sum(x['wait'] for x in sim) / len(sim):.0f} min on average from gate-in to dock-in, longest "
                 f"{max(x['wait'] for x in sim)} min, over {len(sim)} rescheduled trucks still confirmed at the end (gate-in and dock-in events "
                 "recorded by the run, see below)") if sim else "no rescheduled truck was still confirmed at the end, so nothing was simulated")
    L = ["# Scenario run metrics", "",
         "Reproduce with `.venv/bin/python scripts/run_scenarios.py`. It resets the runtime database, plays the eight scenarios through the API "
         "at a controlled clock (4 August 2026, Asia/Kolkata, drivers' messages from 09:29 to 16:34) and rewrites every file in this folder. "
         "The run is repeatable: the clock is injected, not the wall clock.", "",
         "Transcripts: " + ", ".join(f"[{R.titles[k].split(':')[0]}]({k}_{SLUG[k]}.md)" for k in sorted(R.titles)) + ".", "",
         "## Summary", "",
         "| Measure (from the brief's judging table) | Result |", "|---|---|",
         "| Turns and time per scenario | see the table below |",
         f"| Outcome of the {n} driver conversations | {'; '.join(f'{k}: {v}' for k, v in sorted(count.items(), key=lambda kv: -kv[1]))} |",
         f"| Share booked without a human step | {booked} of {n} ({booked / n:.0%}); {count['booked, then cancelled (scripted customer cancellation)']} of these was later cancelled by the scripted customer cancellation. "
         f"A request waiting for a human, or expired unanswered, is not counted as resolved. |",
         f"| Time to a usable outcome | {('average ' + format(sum(m for _, m in times) / len(times), '.1f') + ' scripted minutes from first message to the first booking, request to a human or hand-off, over ' + str(len(times)) + ' conversations (details per conversation below)') if times else 'no conversation reached an outcome'}; "
         f"{n - len(times)} conversation(s) reached none |",
         f"| Conflicting or duplicate allocations | **{inv['overlapping_dock_pairs'] + inv['duplicate_current_shipments']}** (overlapping dock pairs {inv['overlapping_dock_pairs']}, shipments with two current bookings {inv['duplicate_current_shipments']}, new bookings without an audit event {inv['new_occupancy_without_event']}) |",
         f"| Options later found infeasible | {len(offers)} distinct options shown in {sum(len(v) for v in R.thread_sets.values())} option sets: "
         f"{len(rechecked)} rechecked at one or more later messages, **{len(never)} never rechecked** (conversation ended or no further message). "
         f"{len(ever_bad)} of the {len(rechecked)} rechecked were no longer feasible at some recheck; {len(bad_shown)} of {len(offers)} were not feasible even when shown. "
         f"Committed selections: **{committed_ok} of {len(R.commits)}** were feasible at the moment of confirmation; {R.caught_at_pick} pick(s) were refused by the service and nothing was booked. |",
         f"| No-slot escalations handled correctly (hand-off complete) | {sum(1 for r in R.escalations if not r['_missing'])} of {len(R.escalations)} records complete |",
         f"| Driver waiting after rescheduling (gate-in to dock-in) | {wait_row} |",
         f"| Warehouse slot utilisation | {util_before[0]} of {util_before[0] + util_before[1]} usable slots in use before the run ({util_before[0] / (util_before[0] + util_before[1]):.1%}), {util_after[0]} of {util_after[0] + util_after[1]} after ({util_after[0] / (util_after[0] + util_after[1]):.1%}) |",
         f"| Priority-policy violations | **{audit['violations']} found by the checks listed below**; this is a bounded audit, not a proof of the whole policy (limits listed below) |",
         f"| Driver clarification turns | {sum(c.asks for c in cases)} questions in {n} conversations = {sum(c.asks for c in cases) / n:.2f} per conversation ({sum(c.asks for c in cases if cls[id(c)][0] == 'booked, no human step' or cls[id(c)][0].startswith('booked, then')) / max(booked, 1):.2f} per booked conversation) |",
         "", "## Turns and time per scenario", "",
         "Messages and questions are counted in the scenario in which they were sent (a conversation that continues in the next scenario is counted "
         "again there, for the messages sent there). The scripted span runs from the first to the last scripted message or event of the scenario. "
         "These are scripted gaps, not human reaction times. The last column is the service's real processing time.", "",
         "| Scenario | Driver messages | Clarification questions | Scripted span (min) | Service processing (s) | Conversations active in this scenario (last reply there) |",
         "|---|---:|---:|---:|---:|---|"]
    for k in sorted(R.titles):
        active = [c for c in cases if c.scn_turns.get(k)]
        span = R.sim_span.get(k, ["00:00", "00:00"])
        out = "; ".join(f"{c.driver} {c.thread}: {c.scn_last[k]}" for c in active) if active else "no chat, advisory proposals only"
        L.append(f"| {R.titles[k].split(':')[0]} | {sum(c.scn_turns[k] for c in active)} | {sum(c.scn_asks[k] for c in active)} | {minutes_between(*span)} | {R.wall[k]:.2f} | {out} |")
    L += ["", "## Conversations", "",
          "| Conversation | Scenarios | Driver | Messages | Questions | First message | Time to outcome (min) | Final status in the database | Counted as |",
          "|---|---|---|---:|---:|---|---|---|---|"]
    for c in cases:
        label, status = cls[id(c)]
        scn = ", ".join(sorted(c.scn_turns))
        tto = f"{minutes_between(c.first, c.outcome_at)} ({c.outcome_kind})" if c.outcome_at else "none reached"
        L.append(f"| {c.thread} | {scn} | {c.driver} | {c.turns} | {c.asks} | {c.first} | {tto} | {status or c.final} | {label} |")
    L += ["", "## Options shown and rechecked", "",
          "Every distinct option on any screen is tracked (a retried message does not count twice). It is checked when shown, and again before every "
          "later driver message on the same thread, covering all earlier sets as well as the latest. A selection is committed when a message ends in a "
          "booking or a request to a human; the option chosen must have been on screen and feasible in the check made immediately before that message was processed. "
          "The run is single-threaded at one injected clock, so nothing can change between that check and the booking.", "",
          "| Measure | Count |", "|---|---:|",
          f"| Option sets shown | {sum(len(v) for v in R.thread_sets.values())} |", f"| Distinct options shown (denominator) | {len(offers)} |",
          f"| Feasible when shown | {len(offers) - len(bad_shown)} |", f"| Rechecked at one or more later messages | {len(rechecked)} |",
          f"| Never rechecked (no later message on that thread) | {len(never)} |",
          f"| No longer feasible at some recheck | {len(ever_bad)} |",
          f"| Committed selections | {len(R.commits)} |", f"| Committed selections feasible at the moment of confirmation | {committed_ok} |",
          f"| Picks refused by the service as stale or no longer feasible | {R.caught_at_pick} |", ""]
    if never:
        L += ["Never rechecked: " + ", ".join(f"{o['id']} (dock {o['dock']} {hm(o['start'])})" for o in never) + ". These were shown and not followed by any message, so this run has no evidence about them after they were shown.", ""]
    if ever_bad:
        L += ["No longer feasible at a recheck: " + "; ".join(f"{o['id']} (dock {o['dock']} {hm(o['start'])}): " + ", ".join(sorted({x for _, ok, rs in o['checks'] if not ok for x in rs})) for o in ever_bad) + ". Each is either an option that another driver took or a dock that broke down; none of them was booked (the committed-selection row and the integrity query show it).", ""]
    L += ["## Commits", "", "| Scenario | Driver | Time | Option chosen | Feasible just before | Result |", "|---|---|---|---|---|---|"]
    L += [f"| {k['scenario']} | {k['driver']} | {k['at']} | {k['option']} | {k['feasible_before']} | {k['outcome']} |" for k in R.commits]
    L += ["", "## How each measure was computed", "",
          "- **Turns and time.** Turns are the driver messages the script sent, counted in the scenario where they were sent (a retried message counts). "
          "Time to outcome is the scripted time from the conversation's first message to its first booking, request to a human, or hand-off. Scenario 7 has no chat.",
          "- **Share booked.** Each driver conversation is one case. Its outcome is read from the database at the end of the run, not from the last reply: "
          "booked (confirmed with no human step), waiting for a human decision, expired unanswered, booked then cancelled, handed to a person, or no outcome. "
          "Only booked counts as resolved; a request waiting for a human always needs a human decision. Scenario 7 is excluded.",
          "- **Conflicting or duplicate allocations.** After the run the integrity query used by the test suite (`tests/concurrency/run_invariants.sql`) "
          "runs on the runtime database: two bookings or live holds overlapping on one dock, one shipment with two current "
          "bookings, and any new booking without an audit event. All three must be zero.",
          "- **Escalations handled correctly.** Every hand-off record is checked for 13 required parts (driver, shipment, facts, ETA, ETA confidence, what was tried, "
          "why it failed, suggested next actions, response deadline, who to call, booking changes made, driver messages, created time), none empty. "
          "The reefer record must also list the failed OM004 email.",
          "- **Driver waiting (simulated).** The measure is gate-in to dock-in. The snapshot has no such events for rescheduled trucks, so after the "
          "conversations the run simulates them and writes them into the check-in records (notes: SIMULATED): each truck reaches the gate at the arrival "
          "it gave (or its recorded gate time) and docks at the later of that time, its booked start, and the moment the truck before it on the same dock "
          "finishes (recorded unload end, else start plus expected unload minutes). The wait is then read back from the recorded events. "
          "Only appointments still confirmed at the end are included; excluded: " + ("; ".join(excluded) if excluded else "none") + ".", "",
          "| Driver | Shipment | Dock | Gate-in | Booked start | Dock free from | Dock-in | Wait (min) | Gate-in source |", "|---|---|---|---|---|---|---|---:|---|",
          *[f"| {x['driver']} | {x['shipment']} | {x['dock']} | {x['gate']} | {x['booked']} | {x['free']} | {x['dock_in']} | {x['wait']} | {x['gate_source']} |" for x in R.sim_waits], "",
          "- **Warehouse slot utilisation.** Jaipur slots starting between 09:29 and 21:00 on 4 August in the slot availability view. In use = slots occupied by a pending, "
          "confirmed or in-progress appointment; usable = in use + still available. Slots blocked for maintenance or breakdown are excluded. Before = the supplied "
          f"snapshot ({util_before[2]} blocked); after = end of the run ({util_after[2]} blocked). Live holds expire in 5 minutes and none is open at the end.",
          "- **Driver clarification turns.** Number of questions the service asked (reply kind ASK) divided by conversations."]
    L += ["", "## Priority-policy audit", "",
          "The founder's policy: priority only orders the options offered when capacity is short; nobody loses a slot that is confirmed, held or in progress; "
          "whoever confirms first wins; being early never wins automatically.", "",
          "| Check | Scope | Violations |", "|---|---|---:|"]
    L += [f"| {name} | {scope} | {v} |" for name, scope, v in audit["rows"]]
    L += ["", "Not covered by this run's audit (so the zero above is not a proof of the whole policy):", ""]
    L += [f"- {x}" for x in audit["limits"]]
    L += ["", "## Integrity checks at the end of the run", "", "```", json.dumps(inv, indent=2), "```", "",
          "## Known gaps found while running (also in the worklog)", "",
          "1. **The scheduling tool is not connected to the chat agent.** Scenario 7 feeds it a snapshot and events directly.",
          "2. **Driver waiting is simulated, not observed.** The gate-in and dock-in events come from the stated simulation rules above, not from real trucks.",
          "", f"Whole run: {elapsed_wall:.1f} s of real time."]
    return "\n".join(L) + "\n"


SLUG = {"01": "delay_and_clarification", "02": "later_options_and_comparison", "03": "shared_schedule", "04": "competing_drivers",
        "05": "options_change_mid_chat", "06": "duplicate_messages", "07": "scheduling_tool_resequence", "08": "escalation_handoff"}


def priority_audit(R, base_event_rowid, base_slots):
    """Check the run against the parts of the priority policy that can be tested from the audit trail. Returns rows and limits."""
    owner = {r[0]: r[1] for r in R.q("SELECT shipment_id, driver_id FROM shipments")}
    protected = ("HELD", "CONFIRMED", "IN_PROGRESS", "PENDING_CONFIRMATION")
    events = R.q("SELECT rowid, shipment_id, slot_id, appointment_id, from_state, to_state, actor FROM booking_events WHERE rowid>? ORDER BY rowid",
                 (base_event_rowid,))
    # A. nobody but the owning driver or a coordinator ends a protected state; the clock only expires holds and pending requests; in-progress never ends
    a_bad = []
    for e in events:
        actor, frm = e["actor"], e["from_state"]
        if actor.startswith("DRIVER:") and actor != f"DRIVER:{owner[e['shipment_id']]}":
            a_bad.append(e["rowid"])
        elif frm == "IN_PROGRESS":
            a_bad.append(e["rowid"])
        elif frm in protected and e["to_state"] != frm and actor.startswith("SYSTEM:") and frm not in ("HELD", "PENDING_CONFIRMATION"):
            a_bad.append(e["rowid"])
    # B. first confirmation wins: replay the run's events slot by slot; a hold or booking on a slot another truck holds is a violation
    active = dict(base_slots)  # slot -> shipment that holds it at the start
    released = ("CANCELLED", "EXPIRED", "REJECTED", "RELEASED", "NO_SHOW", "COMPLETED", "SUPERSEDED")
    b_bad = []
    for e in events:
        slot, ship, to = e["slot_id"], e["shipment_id"], e["to_state"]
        if to in released:
            if active.get(slot) == ship:
                del active[slot]
        elif e["from_state"] == "OFFERED" and to == "HELD":
            if slot in active and active[slot] != ship:
                b_bad.append(e["rowid"])
            active[slot] = ship
    # C. inside each displayed set: free slots first, then slots marked as weighed by a higher-priority load; each group earliest first
    def ordered(st):
        marks = [bool(o.get("priority_contested")) for o in st]
        groups = [[o["start"] for o in st if bool(o.get("priority_contested")) == g] for g in (False, True)]
        return marks == sorted(marks) and all(g == sorted(g) for g in groups)
    c_bad = sum(1 for sets in R.thread_sets.values() for st in sets if not ordered(st))
    # E. cross-driver priority order, recomputed from the database independently of the service: at the moment each set was shown,
    # which slots were in a higher-priority shipment's latest, still-undecided option set from the last 10 minutes?
    rank = {"CRITICAL": 0, "HIGH": 1, "NORMAL": 2, "LOW": 3}
    pri = {r[0]: r[1] for r in R.q("SELECT shipment_id, priority_code FROM shipments")}
    fac = {r[0]: r[1] for r in R.q("SELECT shipment_id, destination_facility_id FROM shipments")}
    versions = R.q("SELECT shipment_id, option_version, created_at FROM option_set_versions")
    e_bad, e_marked, e_sets = 0, 0, 0
    for at, driver, st in R.shown_log:
        if not st:
            continue
        me = R.q("SELECT shipment_id, slot_ids_json FROM booking_options WHERE option_id=?", (st[0]["option_id"],))[0][0]
        weighed = set()
        for other in {v[0] for v in versions if v[0] != me and fac[v[0]] == fac[me] and rank.get(pri[v[0]], 4) < rank.get(pri[me], 4)}:
            known = [v for v in versions if v[0] == other and datetime.fromisoformat(v[2]) <= at]
            if not known:
                continue
            ver, created = max((v[1], datetime.fromisoformat(v[2])) for v in known)
            if at - created > timedelta(minutes=10):
                continue
            acted = [datetime.fromisoformat(t[0]) for t in R.q("SELECT created_at FROM slot_holds WHERE shipment_id=? UNION ALL "
                                                                 "SELECT updated_at FROM appointments WHERE shipment_id=?", (other, other)) if t[0]]
            if any(created <= t <= at for t in acted):
                continue
            for (ids,) in R.q("SELECT slot_ids_json FROM booking_options WHERE shipment_id=? AND option_version=?", (other, ver)):
                weighed |= set(json.loads(ids))
        e_sets += 1
        for o in st:
            ids = set(json.loads(R.q("SELECT slot_ids_json FROM booking_options WHERE option_id=?", (o["option_id"],))[0][0]))
            expected = bool(ids & weighed)
            e_marked += expected
            e_bad += expected != bool(o.get("priority_contested"))
    # D. the scheduling tool's own priority metric in every step of scenario 7
    d_bad = sum(m.priority_violations for _, m in getattr(R, "_s7", {}).values())
    rows = [("Authority over protected bookings", f"all {len(events)} audit events written during the run: only the owning driver or a coordinator ends a confirmed, held or pending state; the clock only expires holds and pending requests; nothing in progress changes", len(a_bad)),
            ("First confirmation wins", f"holds replayed per slot in audit order over {len({e['slot_id'] for e in events})} slots touched: nobody holds a slot another truck holds", len(b_bad)),
            ("Offer order inside a set", f"{sum(len(v) for v in R.thread_sets.values())} displayed option sets: free slots first, then slots a higher-priority load is weighing; earliest first within each", c_bad),
            ("Priority order across drivers", f"{e_sets} displayed sets recomputed from the database: every slot a higher-priority shipment was weighing at that moment (its latest undecided set, last 10 minutes) is marked and listed last, and no other slot is ({e_marked} such slots shown)", e_bad),
            ("Scheduling tool", f"{len(getattr(R, '_s7', {}))} proposals in scenario 7: the tool's own priority metric", d_bad)]
    limits = ["Priority orders offers; it never allocates. Whether a higher-priority load ended up with a better slot depends on who confirms first, by design (Scenario 4).",
              "Offers that were never shown to a driver are not audited: the check covers displayed sets and audit events, not every option the service could have generated.",
              "Early arrival: the check does not test that an early truck gained nothing; it only shows no allocation was taken from another truck's confirmed, held or in-progress slot."]
    return {"rows": rows, "limits": limits, "violations": len(a_bad) + len(b_bad) + c_bad + d_bad + e_bad}


def main():
    started = time.perf_counter()
    if RUNTIME_DB.exists():  # a previous run that stopped early can leave journal files behind; checkpoint and close them first
        old = sqlite3.connect(RUNTIME_DB)
        old.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        old.close()
    subprocess.run([sys.executable, str(ROOT / "scripts/reset_db.py")], check=True, stdout=subprocess.DEVNULL)
    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.glob("*.md"):
        old.unlink()
    clock = Clock()
    clock.set("09:29")
    tokens = {f"tok-DRV{i:03}": {"kind": "DRIVER", "id": f"DRV{i:03}"} for i in range(1, 16)}
    tokens["tok-desk"] = {"kind": "COORDINATOR", "id": "desk", "facility_id": "FAC-JAI-01"}
    tokens["tok-desk-ggn"] = {"kind": "COORDINATOR", "id": "deskggn", "facility_id": "FAC-GGN-01"}
    # Tokens are made up for this run and live only in memory.
    app = create_app(RUNTIME_DB, tokens, clock=clock, sweep_interval=3600)
    db = connect(RUNTIME_DB)
    db.execute("CREATE TEMP TABLE baseline_appointments (id TEXT PRIMARY KEY)")
    db.execute("INSERT INTO baseline_appointments SELECT appointment_id FROM appointments")
    client_cm = TestClient(app)
    client = client_cm.__enter__()
    try:
        R = Runner(client, db, clock)
        R.baseline_ids = {r[0] for r in db.execute("SELECT appointment_id FROM appointments")}
        base_event_rowid = db.execute("SELECT coalesce(max(rowid),0) FROM booking_events").fetchone()[0]
        base_slots = {r[0]: r[1] for r in db.execute("""SELECT slot_id, shipment_id FROM appointments
            WHERE appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS')""")}
        util_before = utilisation(db)
        for step in (s1, s2, s3, s4, s5, s6, s7, s8):
            step(R)
        R.audit = priority_audit(R, base_event_rowid, base_slots)
        clock.set("16:35")
        inv = invariants(db, clock.now().isoformat())
        util_after = utilisation(db)
        assert inv == {"overlapping_dock_pairs": 0, "duplicate_current_shipments": 0, "new_occupancy_without_event": 0}, inv
        assert R.audit["violations"] == 0, R.audit
        R.sim_waits = simulate_arrivals(R, [c for c in R.cases.values() if c.scenario != "07"])
        for k, lines in R.doc.items():
            (OUT / f"{k}_{SLUG[k]}.md").write_text("\n".join(lines).rstrip() + "\n")
        (OUT / "metrics.md").write_text(metrics_md(R, util_before, util_after, inv, R.audit, time.perf_counter() - started))
        print(f"Wrote {len(R.doc)} transcripts and metrics.md to {OUT.relative_to(ROOT)}; conflicting allocations: 0")
    finally:
        client_cm.__exit__(None, None, None)
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        db.close()


if __name__ == "__main__":
    main()
