# Decision register

The full register (all 13 brief decisions, with evidence) is [Deliverable 2](../deliverables/02_decision_register.md). This file keeps the working notes it was built from. Decisions settled so far:

## Pending confirmation deadline — DECIDED: 15 minutes

- **Answer:** a request waiting for a warehouse or coordinator answer expires 15 minutes after it is made. Decided by Sandeep on 2026-11-24.
- **Reason:** gives a coordinator time to respond while not tying up a scarce dock slot for long. During a spike (20–35 messages in 30 minutes, 5 coordinators) a longer wait would block slots other drivers need.
- **What the driver hears:** the deadline when the request is made; on expiry, that it was not approved in time, plus fresh options or a coordinator hand-off.
- **Evidence and limits:** the brief gives no coordinator response-time data, so 15 minutes is a policy choice, not a measured service level. Audit finding I12 shows pending requests (`APT1013A`, `APT1014A`) left open long past their start times — the reason an expiry is needed.
- **Where it lives:** `setuhaul/config.py` (`PENDING_CONFIRMATION_TTL`), `pending_confirmations.expires_at`. Expiry is built in `setuhaul/booking/` (U04).
- **Requests already pending in the snapshot (decided by Sandeep, 2026-11-24):** `APT1013A` and `APT1014A` have no deadline in the supplied data. They get the same 15-minute window, counted from the snapshot as-of time (16:30, 4 August 2026), so they lapse at 16:45. Until then their slots count as requested and a coordinator can approve or reject them. On expiry they become EXPIRED with a reason in `booking_events`, the slot is released, and the driver is told and offered fresh options. Settings: `PENDING_CONFIRMATION_TTL` and `LEGACY_PENDING_BASE` in `setuhaul/config.py`.

## Hold length — DECIDED (TEAM.md): 5 minutes

`setuhaul/config.py` (`HOLD_TTL`), `slot_holds.expires_at`.

## Revised ETA — decision 3

Use a reported arrival time, or add an explicitly stated total time until arrival to the current clock time. Repair time is not arrival time. Ask about ambiguous durations and AM/PM. For uncertain ranges ask, or use their late end for feasibility and tell the driver. Two worked examples are in [ETA rule examples](eta_rule_examples.md).

## What to collect before showing options — decision 1

- **Answer:** which shipment (only if the driver has two or more active ones); that it can still be rebooked (from the records); an arrival time (gate check-in on record first, then the driver's stated time, then a high-confidence ETA update already on record if the driver is not reporting a new delay; otherwise ask); a latest finish time only when the driver mentions a next pickup; an earliest start only when AM/PM is unclear. One question per message.
- **Reason:** options for the wrong shipment or the wrong arrival time are wrong options. Asking for things the records already hold wastes the driver's time, and the records win where they disagree with the driver.
- **Evidence:** three recorded chats (THR003, THR011, THR010) in [the conversation design](conversation_agent.md); tests `test_ladder2_*`, `test_backend_wins_over_driver_checked_in_truck`, `test_arrival_already_in_backend_is_not_asked_again`.

## Linking a conversation to driver, shipment and appointment — decision 2

- **Answer:** the sender's identity comes from the messaging channel. The thread's shipment link wins; else a shipment or order reference in the text; else the driver's only active shipment; else ask which, listing order references and slot times. The answer is stored on the thread and the conversation.
- **Evidence:** message-to-rows trace for THR010 in [the conversation design](conversation_agent.md); `test_ladder2_two_active_shipments_asks_which_and_links_thread`.

## No feasible slot — decision 10

- **Answer:** never invent a slot. Tell the driver plainly (main reason, that a coordinator has it, by when, nothing changed) and write one complete hand-off record: driver, shipment, facts, ETA and confidence, what was tried, why it failed, suggested next steps, response deadline, failed messages, contacts. One open record per conversation.
- **Evidence:** [hand-off record example](handoff_record_example.md) (THR005, SHP1015); `test_ladder6_*`.

## Coordinator response deadline for a hand-off — Sandeep’s decision

- **Answer:** 15 minutes normally, 10 minutes for reefer or critical loads; if unacknowledged, re-alert the coordinator queue and update the driver. Sandeep decided this in founder decision 31. The current implementation uses 15 minutes for all cases and lacks acknowledgement tracking, re-alerts and driver updates; see [Deliverable 2](../deliverables/02_decision_register.md#10-what-happens-when-no-feasible-slot-exists).
- **Reason:** the same window already decided for warehouse approvals; a delayed truck needs an answer before it reaches the gate. With 5 coordinators and 20–35 messages in a 30-minute spike, a few escalations at once should fit. The brief gives no coordinator workload data, so this is a policy target, not a measured level.

## Preferred slot not granted — decision 11

- **Answer:** say what was refused, the plain reason (the one that can never change first, e.g. "your load is too heavy for that dock"), that nothing changed, and the alternatives.
- **Evidence:** two refusal messages in [the conversation design](conversation_agent.md); `test_ladder3_heavy_load_only_heavy_dock_refusal_and_pending`, `test_ladder4_preferred_slot_taken_by_another_truck_is_refused`.

## Duplicate messages — part of decision 9 (team recommendation for Sandeep's confirmation)

- **Answer:** the message id is the only retry identity. The same id is processed once and returns the first reply, including when it turns up again on another thread of the same driver. Similar text is never treated as a retry, so two requests about two shipments, or a driver repeating a message on purpose, are never merged.
- **Reason:** matching on text could hand a driver the reply meant for a different shipment. Seeded THR001/THR009 carry the same words 62 seconds apart but different ids; they are handled as two requests, and booking steps are idempotent by key and one shipment can hold only one active booking, so the repeat cannot book twice (it may cost the driver one extra question).
- **Concurrency:** one message at a time changes a conversation (and any conversation merged into it). A second message that arrives meanwhile is told to wait; a worker that lost its lease cannot write.
- **Evidence:** `test_ladder5_duplicate_retry_on_second_thread_same_reply_nothing_new`, `test_ladder5_same_words_on_two_shipments_are_not_merged`, `test_ladder5_exact_retry_after_booking_returns_first_reply`, `test_turn_lock_*`.
