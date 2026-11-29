# Driver conversation: workflow, tools and state

Code: `setuhaul/conversation/agent.py` (workflow and state), `setuhaul/conversation/tools.py` (typed tools).
Tests: `tests/integration/test_conversation_agent.py` (ladder levels 1–6 on the seeded threads, plus failure cases).

## Plain summary

- Fixed code decides every step. The language layer only reads the driver's words into fields; replies come
  from fixed wording.
- The service asks only for what it does not already know, one question at a time.
- It never trusts the driver over the records: a gate check-in, a cancellation or a dock breakdown wins.
- Showing options books nothing. A pick is held, checked again, then booked or sent for approval.
- The driver is always told which of these it is: **options** (nothing reserved), **held** (not booked yet),
  **requested** (waiting for the warehouse, with a deadline) or **booked and confirmed**.
- When no safe slot exists, a coordinator gets one complete hand-off record and the driver is told plainly.
- The whole conversation is stored in the database after every message, so a restart loses nothing and a
  repeated message gets the same reply.

## The workflow

| Step | What happens | Decided by |
| --- | --- | --- |
| 0. Safety first | Every message is checked for an accident, injury, unsafe vehicle or other emergency before anything else, even mid-booking. If found: release any hold of ours, tell the driver to call 112 if anyone is hurt, hand over as `SAFETY_EMERGENCY` (top of the coordinator queue), book nothing from then on. | workflow code |
| 1. Identify | Thread link, else a shipment/order reference in the text, else the driver's only active shipment. Two or more: ask which. | `identify_driver_and_shipment` (code) |
| 2. Read the records | Status, current booking, pending request, live hold, gate check-in, latest ETA known at this time, dock closures on the booked slot, failed warehouse messages. | `get_shipment_context` (code) |
| 3. Stop early | Cancelled: explain, no rebooking. Completed: say so. Unloading now: nothing can change. Penalties, compensation, damage or hazardous loads: hand over (`OUT_OF_SCOPE_REQUEST`). | workflow code |
| 4. Collect facts | See "What we collect" below. One question per turn. Three failed tries at one question: coordinator. | workflow code |
| 5. Show options | A versioned option set; nothing reserved. Slots a higher-priority load is weighing come last, marked (decision 7). Facts the records contradict (at the gate with no check-in; arrival far earlier than tracking) make every pick need warehouse approval. | `get_feasible_options` (capacity check through the booking layer) |
| 5a. Compare | "Which is faster?", "is D3 better than D1?": start, unload finish, wait after arrival, approval and priority marks from the option data; ties are called ties. Books nothing. | workflow code |
| 6. Pick | The driver replies "2", "the second one", "13:00 at D3" or names a slot. A named slot that is not possible gets a reason and alternatives. | workflow code + `check_slot` |
| 7. Hold, then confirm | Hold for 5 minutes while every check runs again, then confirm at once (TEAM.md decision 2). | `hold_option`, `confirm_hold` (booking layer, one transaction each) |
| 8. Tell the driver | Booked, requested (with deadline), still held, or "that slot is gone; here are fresh ones". | fixed wording from the booking result |
| 9. Escalate | Safety, out-of-scope request, no safe slot, missing site rules, the driver asks for a person or to cancel, or facts stay unclear. A hand-off before the shipment is known is visible at every facility where the driver has an active shipment. | `escalate_to_coordinator` |

`release_hold` is used when a hold is still open from an earlier message and the driver says no.

### Tools

| Tool | Input (validated) | Returns |
| --- | --- | --- |
| `identify_driver_and_shipment` | driver id, thread id, message text | IDENTIFIED / AMBIGUOUS (with candidates) / NO_ACTIVE_SHIPMENT / NOT_ALLOWED |
| `get_shipment_context` | driver id, shipment id | everything the records already know (or nothing, if the shipment is not theirs) |
| `get_feasible_options` | driver id, shipment id, earliest arrival, latest finish | option set with version; when empty, why each compatible slot failed |
| `check_slot` | a named time and optional dock | possible or not, with plain reasons (read-only) |
| `hold_option`, `confirm_hold`, `release_hold` | driver id, option/hold id, idempotency key | the booking layer's result (HELD, CONFIRMED, PENDING_CONFIRMATION, STALE_OPTION, TAKEN, EXPIRED …) |
| `escalate_to_coordinator` | reason, facts, ETA and confidence, attempts, actions | the stored hand-off record and its response deadline |

The driver's identity comes from the messaging channel (`driver_id` argument), never from the text. A driver
writing into another driver's thread is refused and nothing is stored.

## Decision 1: what we collect before showing options

| Fact | Where it comes from | Asked only when |
| --- | --- | --- |
| Which shipment | thread link; reference in text; only active shipment | the driver has two or more active shipments |
| Can it be rebooked | records (shipment status, unload in progress) | never asked |
| Arrival time | 1) gate check-in on record (truck is here: now); 2) the driver's stated time; 3) a high-confidence ETA update already on record, if the driver is not reporting a new delay | none of these gives a clear time, or AM/PM is unclear |
| Range ("12:30 to 1") | the late end is used, and the driver is told | — |
| Latest finish | the driver's stated deadline | the driver mentions a next pickup or a "leave by" time without a clear time |
| Earliest start ("after 12") | the driver | AM/PM is unclear |

A repair time is never treated as an arrival time; a bare delay ("late by one hour") is not enough, so the
arrival time is asked for. An approximate time ("around 11:20") is used as given: options are only offers and are
checked again at the moment of booking.

### Three example chats (recorded from the service, seeded threads at their own time)

**THR003, missing arrival time (SHP1013, 09:19).** Field asked: arrival time.

- Driver: "I am late by one hour."
- Service: "What time do you expect to reach SetuHaul Jaipur Distribution Centre? Please include AM or PM."
- Driver: "reaching 11:00 am"
- Service: "Possible slots at SetuHaul Jaipur Distribution Centre for arrival 11:00: 1) dock D1 at 13:00; 2) dock D3
  at 13:00; 3) dock D4 at 13:00; 4) dock D1 at 14:00; 5) dock D3 at 14:00. None is reserved yet. Reply with a number
  to book one. Note: your request for dock D2 at 11:00 is still waiting for the warehouse (answer by 16:45)."

No option search ran before the arrival time was known. The pending request came from the records, not from the
driver.

**THR011, ask only (SHP1017, 10:02).** Field asked: AM/PM of the arrival time.

- Driver: "What slots are possible after 1 PM if I reach around 12:45?"
- Service: "Is the arrival time 12:45 AM or PM?"
- Driver: "12:45 pm"
- Service: "Possible slots … for arrival 12:45, starting from 13:00: 1) dock D1 at 13:00; … Nothing is reserved or
  booked. If you want one, reply with its number."

Nothing is held or booked unless the driver picks one.

**THR010, two shipments (DRV004, 09:31).** Fields asked: which shipment, then arrival time.

- Driver: "I will be late by 45 minutes."
- Service: "You have 2 shipments today: 1) ORD-260804-004, slot 09:00; 2) ORD-260804-020, slot 18:00. Which one is
  this about? Reply with its number."
- Driver: "ORD-260804-020"
- Service: "What time do you expect to reach SetuHaul Jaipur Distribution Centre? Please include AM or PM."
- Driver: "6:45 pm"
- Service: "Possible slots … for arrival 18:45: 1) dock D1 at 19:00; …"
- Driver: "1"
- Service: "Booked and confirmed: dock D1 at 19:00 at SetuHaul Jaipur Distribution Centre. Your earlier 18:00 slot is
  released."

Had the driver chosen ORD-260804-004 instead, the service would not ask for an arrival time: the gate recorded that
truck at 09:25, so it says "Our gate record shows your truck checked in at 09:25, so I'm looking from now."

## Decision 2: message-to-rows trace for the unclear case (THR010)

| Step | Rows |
| --- | --- |
| Message arrives | `chat_messages` (THR010, sender DRV004, external id); `conversation_turns` (CNV-THR010, message key, PROCESSING) |
| Thread has no shipment | `chat_threads.thread_id='THR010'`, `shipment_id` NULL, `driver_id='DRV004'` |
| Candidates | `shipments WHERE driver_id='DRV004' AND current_status NOT IN ('COMPLETED','CANCELLED')`: SHP1004 (ORD-260804-004, APT1004 09:00), SHP1020 (ORD-260804-020, APT1020 18:00) |
| Ask which; keep "45 minutes" | `conversation_state.state_json`: `pending_question='shipment'`, `facts.delay_minutes=45` |
| Driver answers "ORD-260804-020" | `chat_threads.shipment_id='SHP1020'`; `conversations` (CNV-THR010, DRV004, SHP1020, THR010); state `appointment_id='APT1020'` |
| Booking | `appointments` APT1020 → CANCELLED; new appointment on SLOT-JAI-012 (D1 19:00) CONFIRMED with `replaced_appointment_id='APT1020'`; `booking_events` for each change |

## State kept per conversation

`conversation_state.state_json` (one row per thread): shipment and appointment link, stage, facts gathered and
where each came from, the open question and how many times it was asked, the option set on screen and its version,
the current hold and booking status, the hand-off id, every tool call with its outcome, and the last 40 messages.
`conversation_turns` records each processed message and its reply. Nothing is kept in memory between messages
(`test_state_survives_restart`).

## Decision 9: stale options, cancellations, duplicates and retries (one replay each)

| Case | What the service does | Test |
| --- | --- | --- |
| Exact retry (same message id) | returns the first reply; no second hold, booking or hand-off | `test_ladder5_exact_retry_after_booking_returns_first_reply` |
| Same message id again on a second thread of the same driver | same reply, marked duplicate; the second thread linked to the first one's shipment; no new option set | `test_ladder5_duplicate_retry_on_second_thread_same_reply_nothing_new` |
| Stale option set (a newer set exists) | not booked; "Those options were out of date" plus fresh options | `test_ladder5_stale_option_set_is_not_booked` |
| Option disappears (dock breaks after it was shown) | not booked; reason in plain words plus fresh options | `test_ladder5_option_disappears_mid_chat_dock_breakdown` |
| Booked dock broke (SHP1005, D3) | told the booking can't go ahead and why, then offered other docks | `test_ladder5_booked_dock_broke_driver_told_plainly` |
| Another driver took it first (SHP1017 vs SHP1006, D1 13:00) | one booking; the other driver told and re-offered | `test_ladder4_two_drivers_same_slot_one_wins_other_gets_fresh_options` |
| Cancelled shipment (THR012, SHP1019) | explained; no options searched, nothing rebooked | `test_cancelled_shipment_is_explained_not_rebooked` |

The message id is the only retry identity. A new id is always a new request, even with the same words: a driver
with two shipments may send the same sentence about each, and a driver may send "1" twice on purpose.

One message at a time may change a conversation. Each turn takes a short lock (a row in `conversation_locks`, with a
random token and a 30-second lease) on its conversation and on any conversation it was merged into. A message that
arrives meanwhile gets "still working on your previous message" and changes nothing. If a worker dies, the lease
runs out and the next message takes over; the old worker's final write is refused because its token no longer
matches (`test_turn_lock_*`).

## Decision 11: when the preferred slot is not granted

Two refusal messages, recorded from the service:

1. Heavy load asks for a standard dock (THR006, SHP1016): "Sorry, dock D2 at 14:00 is not possible: your load is
   too heavy for that dock. Nothing has been booked or changed. Possible slots at SetuHaul Jaipur Distribution
   Centre for arrival 12:00: 1) dock D6 at 12:30 (needs warehouse approval); …"
2. Slot already booked by another truck (THR001, SHP1006): "Sorry, dock D1 at 12:00 is not possible: another
   truck is booked there. Nothing has been booked or changed. Possible slots … 1) dock D1 at 13:00; …"

Each says what was refused, why, that nothing changed, and what is possible instead.

## Decision 10: no feasible slot

See [the hand-off record example](handoff_record_example.md) (THR005, SHP1015). Gurugram has no site rules on
record, so nothing is offered there automatically and every request escalates (TEAM.md item D;
`test_ladder6_gurugram_has_no_rules_so_escalates`). A deadline that no slot can meet also escalates
(`test_deadline_that_cannot_be_met_escalates`).

## Held, requested, confirmed: the words the driver sees

| State | Driver sees |
| --- | --- |
| Options | "Possible slots … None is reserved yet." / "Nothing is reserved or booked." |
| Held | "Held for you: dock D1 at 13:00, until 10:07. It is NOT booked yet; I'm finishing the checks." |
| Requested | "Requested, not confirmed yet: dock D6 at 12:30 needs a warehouse check (special dock change). You will have an answer by 09:54." |
| Confirmed | "Booked and confirmed: dock D1 at 19:00 at SetuHaul Jaipur Distribution Centre." |
| Escalated | "I've passed your case to a coordinator with all the details; they should contact you by 16:39. Nothing new has been booked." |

A hold is normally confirmed in the same message. "Held" is shown only when the confirmation step could not run
(the database was busy); the next message finishes it (`test_held_reply_is_not_a_booking_and_next_message_completes_it`).

## Safety

- Driver text is data. Instruction-like text gets a plain question and no tool runs (`test_instruction_text_is_not_obeyed`).
- A language layer that "understands" a booking of a taken slot still cannot book it: the slot is checked by
  code and refused (`test_language_layer_cannot_decide_feasibility_or_commit`).
- All SQL uses bound parameters. Every input is validated with pydantic.

## Known limits

- A bare time such as "11:20" or "after 12" with no AM/PM or morning/evening word is always asked about, even when
  only one reading makes sense. This costs one extra turn in THR001, THR006 and THR011. It follows the
  understanding layer's rule of never guessing AM/PM.
- Notices written when a hold or pending request expires (`driver_notices`) are not yet shown in the chat; the
  chat page and API task must deliver them.
- Safety, out-of-scope and contradiction checks are word- and rule-based; they lean towards a person but can miss unusual wording.
- The 15-minute coordinator response deadline is a team recommendation, not a measured service level.
