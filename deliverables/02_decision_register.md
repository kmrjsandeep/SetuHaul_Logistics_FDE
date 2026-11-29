# Deliverable 2: Decision register

The 13 decisions from the brief, in the brief's order. Each one has the decision in one line, the reason, the trade-off, and the evidence the brief asks for. Every piece of evidence links to a file, test or transcript in this repository.

**Who decided.** Each decision is marked with one of these:
- **Sandeep's decision**: Sandeep made it (TEAM.md "Decisions already made", the READ FIRST block, or "Founder decisions"). Implementation gaps are called out where the service does not yet match it.
- **Team recommendation for Sandeep's confirmation**: the team chose it because nothing in TEAM.md or the brief settles it. Its implementation status is stated below.

Several decisions mix both kinds, so each part is marked separately.

**How the evidence was produced.** Transcripts in [`04_scenario_run/`](04_scenario_run/metrics.md) come from `scripts/run_scenarios.py`. That script plays the seeded situations through the JSON API using a fixed clock (4 August 2026, Asia/Kolkata), so every rerun gives the same result. Test names refer to functions in `tests/`. The previous register author recorded a full suite run on 25 November 2026 (`scripts/test.sh`): **230 passed, 0 failed, 0 skipped**, in 66 s. The only warning comes from a library deprecation notice. Driver names in the transcripts are synthetic seed data. Below, drivers are named only by their IDs.

| # | Decision | Who decided |
|---|---|---|
| 1 | What to collect before showing options | Team recommendation |
| 2 | Linking a message to driver, shipment and appointment | Team recommendation (identity and ownership rule: Sandeep) |
| 3 | Revised ETA and how sure it is | Team recommendation |
| 4 | What makes a slot feasible | Team recommendation, built on Sandeep's decisions (outside waiting, Gurugram) |
| 5 | What "available" means while someone decides | Sandeep's decision |
| 6 | Option → hold → request → booking | Sandeep's decision (15-minute expiry: Sandeep) |
| 7 | Ordering competing requests | Sandeep's decision |
| 8 | Scheduling tool: when, what is fixed, objective | Sandeep (what is fixed) + team (when it recalculates, the objective) |
| 9 | Stale options, cancellations, duplicates, retries | Sandeep (idempotency rule) + team (message id is the only retry identity) |
| 10 | No feasible slot | Sandeep (hand-off, Gurugram, and response targets) |
| 11 | Refusal wording | Team recommendation |
| 12 | What needs a human | Sandeep's decision (approval list) + brief boundaries + team additions |
| 13 | Proving no double booking | Sandeep (the method required by TEAM.md) + team (the test design) |

---

## UNDERSTAND

### 1. What must we collect before we show useful options?

**Decision:** Collect only what the records cannot tell us: which shipment (only if the driver has two or more active ones), an arrival time with AM/PM, and a latest finish time (only if the driver mentions a next pickup). One question per message. *Team recommendation for Sandeep's confirmation.*

**Reason:** Options for the wrong shipment or the wrong arrival time are wrong options. Asking for what the records already hold wastes the driver's time, and the brief says the records win when they and the driver disagree. So rebookability, the current booking, any pending request, gate check-in, priority, load and dock type are always read from the database and never asked. A gate check-in on record replaces the driver's ETA. A bare time with no AM/PM is always asked about and never guessed.

**Trade-off:** Never guessing AM/PM costs an extra turn even when only one reading makes sense (THR001, THR006, THR011, and scenario 1 asks twice). We chose one extra question over a wrong slot. Measured cost in the scenario run: 8 questions in 11 conversations, 0.73 per conversation ([metrics](04_scenario_run/metrics.md)).

**Evidence: three example chats with the fields asked**

| Chat | Field(s) asked | What the records supplied without asking | Transcript |
|---|---|---|---|
| THR003, DRV013, SHP1013: "I am late by one hour." | arrival time (a delay alone is not an arrival time) | the pending D2 11:00 request and its 16:45 deadline | [Scenario 3](04_scenario_run/03_shared_schedule.md) (09:44–09:45) |
| THR010, DRV004: "I will be late by 45 minutes." | which shipment (two active), then arrival time | both orders and their slot times; for SHP1004, the 09:25 gate check-in, so no ETA is asked | [conversation design, decision 1](../docs/conversation_agent.md#three-example-chats-recorded-from-the-service-seeded-threads-at-their-own-time) |
| THR002, DRV012, SHP1012: "Tyre repaired near Neemrana. I can reach 11:10. I need to leave … before 1:30 for another pickup." | AM/PM of the arrival time, then AM/PM of the latest finish | the shipment from the thread link | [Scenario 1](04_scenario_run/01_delay_and_clarification.md) |

The ask-only case (THR011, SHP1017) asks only for AM/PM and books nothing ([Scenario 4](04_scenario_run/04_competing_drivers.md), 09:51).

Tests: [`test_ladder2_missing_eta_is_asked_before_any_tool`](../tests/integration/test_conversation_agent.py), `test_ladder2_two_active_shipments_asks_which_and_links_thread`, `test_ladder1_ask_only_shows_options_and_books_nothing`, `test_backend_wins_over_driver_checked_in_truck`, `test_arrival_already_in_backend_is_not_asked_again` (same file).

### 2. How does a conversation link to the right driver, shipment and appointment?

**Decision:** The driver's identity comes from the messaging channel, never from the message text. The shipment link is chosen in this order: the thread's own shipment link; else an order or shipment reference in the text; else the driver's only active shipment; else we ask which one, listing order references and slot times. The answer is stored on the thread. *The identity and ownership rule ("drivers can only see and change their own shipments") is Sandeep's (TEAM.md engineering bar). The order of lookup is a team recommendation for confirmation.*

**Reason:** Audit finding [I11](01_problem_definition_and_data_audit.md) shows four drivers with more than one active assignment, and [I10](01_problem_definition_and_data_audit.md) shows that THR010 has no shipment link. Guessing would rebook the wrong truck.

**Trade-off:** A driver with two shipments always gets one extra question, even when the message hints at one of them ("45 minutes late" fits a 09:00 slot better than an 18:00 one). We do not infer from hints.

**Evidence: message-to-rows trace for THR010 / DRV004.** Rows checked against the supplied database (`data/source/setuhaul_freight_operations.db`) for this register:

| Step | Rows |
|---|---|
| Message arrives | `chat_messages` MSG016: thread THR010, sender DRV004, external id `wa-9010`, "I will be late by 45 minutes." |
| Thread has no shipment | `chat_threads`: THR010, driver DRV004, `shipment_id` NULL |
| Candidates | `shipments WHERE driver_id='DRV004' AND current_status NOT IN ('COMPLETED','CANCELLED')` returns SHP1004 (ORD-260804-004, WAITING, APT1004 CONFIRMED 09:00) and SHP1020 (ORD-260804-020, ASSIGNED, APT1020 CONFIRMED 18:00) |
| Ask which; keep "45 minutes" | `conversation_state.state_json`: `pending_question='shipment'`, `facts.delay_minutes=45` |
| Driver answers "ORD-260804-020" | `chat_threads.shipment_id='SHP1020'`; `conversations` row (THR010, DRV004, SHP1020); state `appointment_id='APT1020'` |
| Arrival "6:45 pm", picks option 1 | APT1020 becomes CANCELLED ("Replaced by …"); a new CONFIRMED appointment on D1 19:00 with `replaced_appointment_id='APT1020'`; one `booking_events` row per change |

Source: [conversation design, decision 2](../docs/conversation_agent.md#decision-2-message-to-rows-trace-for-the-unclear-case-thr010). Tests: `test_ladder2_two_active_shipments_asks_which_and_links_thread` ([test_conversation_agent.py](../tests/integration/test_conversation_agent.py)). Writing into another driver's thread is refused and nothing is stored: `test_driver_cannot_read_or_hijack_another_drivers_thread` ([test_security.py](../tests/integration/test_security.py)).

### 3. How do we set the revised ETA and show how sure it is?

**Decision:** A stated arrival time is the ETA (high confidence). A stated total time until arrival is added to the current clock time, not to the old appointment (medium confidence). A repair time alone is never an arrival time; we ask. For a range, we use the late end and tell the driver. A gate check-in on record beats everything. Each ETA carries its source and confidence through to the hand-off record. *Team recommendation for Sandeep's confirmation.*

**Reason:** The brief warns that "a repair time is not an arrival time". There is no live GPS, so the ETA is only as good as its source. Recording the source (DRIVER, BACKEND, GATE) and the confidence (HIGH, MEDIUM, LOW) lets a coordinator judge it.

**Trade-off:** Asking instead of estimating adds a turn for repair-only messages. Using the late end of a range may offer a later slot than the driver could have made. We accept both to avoid promising a slot the truck cannot reach.

**Evidence: the rule applied to two messages** ([ETA rule examples](../docs/eta_rule_examples.md)):
1. "I will reach by 18:45." The revised ETA is 18:45, HIGH confidence, a reported arrival time. Test case `('reach by 18:45', 'eta', '…T18:45…')` in [`test_messages`](../tests/unit/test_understanding.py).
2. "Repair will take 90 minutes." This sets `delay_kind=repair` and gives **no** ETA. The service asks when the driver expects to arrive. Test case `('repair will take 90 minutes', 'delay_kind', 'repair')` and `understand('90 minutes').eta is None` in `test_ambiguity_and_range` (same file).

By contrast, "I will reach in 90 minutes total" at 09:00 gives 10:30 (`test_messages`), and the service still asks the driver to confirm it (`test_approximate_total_time_requests_confirmation`). In the recorded reefer case, the hand-off shows "ETA 18:30 (HIGH (DRIVER))" ([Scenario 8](04_scenario_run/08_escalation_handoff.md)).

---

## DECIDE

### 4. What makes a slot feasible for this shipment?

**Decision:** Code, not the language layer, checks every rule at once. A slot is feasible only if all of these hold: the dock type, temperature and weight match the load; the slot is open (not blocked, no maintenance or breakdown, no capacity reduction); it starts at or after the time the truck can check in; the whole unload fits in free consecutive slots on one dock; no other appointment, live hold or unfinished overrun overlaps it; it is inside facility hours; and it is before the driver's latest finish, if one was given. Every rejected slot gets coded reasons. *Team recommendation, built on Sandeep's decisions: an early truck may wait outside until check-in opens (Founder decision 2); Gurugram, which has no rules on record, offers nothing automatically (READ FIRST item D).*

**Reason:** The brief says "feasibility is more than an empty row". The data shows heavy loads that fit only D6, a reefer load that fits only D5, unload times longer than one slot ([I13](01_problem_definition_and_data_audit.md)), and dock breakdowns and maintenance.

**Trade-off:** A capacity reduction event does not say how much capacity remains, so we treat the slot as fully unavailable. That may hide a usable slot. An overrun with no recorded completion stays protected, which can keep a dock idle after the truck has actually left (D2 with SHP1002 all day).

**Evidence: check run on three shipments.** Rerun for this register on the current code (`setuhaul.capacity.feasible_slots`, a fresh in-memory copy of the supplied database, clock 09:00). The result matches [the written check run](../docs/feasibility_check_run.md).

| Shipment | Arrival | Result | Main reasons slots were rejected |
|---|---|---|---|
| SHP1006 (standard, HIGH) | 11:20 | 36 options, 43 rejected; first is D2 12:00–12:45 | BEFORE_READY 23, DOCK_TYPE_INCOMPATIBLE 23, ACTIVE_APPOINTMENT 16, AVAILABILITY_OCCUPIED 14, SLOT_BLOCKED 7 |
| SHP1015 (reefer, HIGH) | 18:30 | **0 options**, 79 rejected → escalation | DOCK_TYPE / TEMPERATURE_INCOMPATIBLE 65, BEFORE_READY 62; D5's later slots are blocked by maintenance from 18:00 to 22:00 |
| SHP1016 (heavy, RULE005) | 12:00 | 6 options, 73 rejected; first is D6 12:30–14:00, which **needs human approval** | DOCK_WEIGHT_EXCEEDED / HEAVY_DOCK_REQUIRED / DOCK_TYPE_INCOMPATIBLE 70 |

Note: [feasibility_check_run.md](../docs/feasibility_check_run.md) still says the reservation workflow "is not implemented here". That was true when it was written. The hold, confirm and recheck path now exists; see decisions 5 and 6.

Tests: `test_seeded_cases_and_compatibility`, `test_constraints_and_ranking`, `test_rule_values_and_hours`, `test_missing_rules_and_connected_read_only`, `test_protected_work_and_missing_checkin_time`, `test_approval_and_outside_waiting` ([test_capacity.py](../tests/unit/test_capacity.py)); `test_ladder3_heavy_load_only_heavy_dock_refusal_and_pending`, `test_ladder3_reefer_load_only_reefer_dock` ([test_conversation_agent.py](../tests/integration/test_conversation_agent.py)). Recorded in [Scenario 3](04_scenario_run/03_shared_schedule.md): the heavy truck sees only D6 and the reefer truck only D5.

### 5. What does "available" mean while another driver is deciding?

**Decision:** A slot is **available** to a shipment when, at that moment and inside one database transaction, it passes every check in decision 4 and no one else's PENDING_CONFIRMATION, CONFIRMED or IN_PROGRESS appointment or live (unexpired) HELD hold covers any part of the unload interval. Showing a slot does not make it unavailable to anyone. *Sandeep's decision (TEAM.md decision 2: showing options reserves nothing; a pick is held for 5 minutes).*

**Reason:** Two drivers can read the same free slot (the brief's D2 18:00 race). If showing reserved the slot, one chatty driver could block capacity for everyone. If nothing reserved it until booking, the recheck could pass for two drivers at once. A short hold, taken and rechecked inside one transaction, gives exactly one owner.

**Trade-off:** A driver can be shown a slot and lose it seconds later. They are told plainly and get fresh options. During those 5 minutes a held slot is invisible to others even if the holder then walks away.

**Evidence: the state this needs.** `booking_options` holds option sets with a version number (showing reserves nothing). `slot_holds` (`state`, `expires_at` = 5 minutes, `HOLD_TTL` in [config.py](../setuhaul/config.py)) is protected by a partial unique index allowing one live hold per slot. `appointments` (`appointment_status`, `is_current`) is protected by the supplied partial unique indexes (one active appointment per slot, one current per shipment). `pending_confirmations.expires_at` holds the 15-minute deadline. All of this is described in [booking states](../docs/booking_states.md#states). Each transaction first expires holds and requests that have run out, then decides ("clock first").

Tests: `test_offer_reserves_nothing_and_is_versioned`, `test_hold_expires_after_five_minutes`, `test_expired_hold_is_swept_by_next_transaction`, `test_option_taken_by_another_driver_gets_fresh_options` ([test_booking.py](../tests/integration/test_booking.py)); `test_only_one_process_gets_a_live_hold` ([test_hold_index_multiprocess.py](../tests/concurrency/test_hold_index_multiprocess.py)). In the recorded run, two drivers both saw D1 13:00 and only one got it ([Scenario 4](04_scenario_run/04_competing_drivers.md)).

---

## COMMIT

### 6. When does an option become a hold, request, reservation or confirmed booking?

**Decision:** OFFERED (nothing reserved) → the driver picks → HELD for 5 minutes while every check runs again → CONFIRMED at once if all checks pass, or PENDING_CONFIRMATION (a "request") for a warehouse or coordinator if a special case applies. While a request is pending, the driver's old booking stays in place. Holds expire after 5 minutes; requests expire after 15 minutes. Expiry is processed on the next booking transaction or by the sweeper, which is not started automatically ([booking states](../docs/booking_states.md#known-limits)). *Sandeep's decision (TEAM.md decisions 2 and 4; Founder decisions 1 and 19 for the 15-minute expiry, including the snapshot's two legacy requests, which lapse at 16:45).*

**Reason:** "Showing is not reserving; reserving is not confirming." Each state means a different promise, so the driver must always be told which one they have.

**Trade-off:** A hold briefly takes the slot away from other drivers. Requests can expire with no human answer. In the recorded run, two requests (DRV007 heavy, DRV009 critical) expired unanswered because the script plays no coordinator ([metrics](04_scenario_run/metrics.md)). That is the cost of never leaving a slot tied up indefinitely.

**Evidence: states, who moves each one, what the driver sees.** The full table is in [booking states](../docs/booking_states.md#transitions-who-may-make-them-and-what-the-driver-sees). In short:

| State | Moved by | Driver sees (recorded wording) |
|---|---|---|
| OFFERED | driver (own shipment) or coordinator | "Possible slots … None is reserved yet. Reply with a number to book one." ([Scenario 1](04_scenario_run/01_delay_and_clarification.md)) |
| HELD | driver or coordinator; expires by clock (system) | "Held for you: dock D1 at 13:00, until 10:07. It is NOT booked yet; I'm finishing the checks." (shown only if the confirm step could not run: `test_held_reply_is_not_a_booking_and_next_message_completes_it`) |
| PENDING_CONFIRMATION | confirm with a special case; approve or reject by coordinator or warehouse; expiry by clock | "Requested, not confirmed yet: dock D6 at 12:30 needs a warehouse check (special dock change). You will have an answer by 09:53." ([Scenario 3](04_scenario_run/03_shared_schedule.md)) |
| CONFIRMED | confirm (all checks pass) or approve | "Booked and confirmed: dock D3 at 14:00 at SetuHaul Jaipur Distribution Centre." ([Scenario 2](04_scenario_run/02_later_options_and_comparison.md)) |
| EXPIRED / REJECTED / CANCELLED / NO_SHOW | clock / coordinator / driver or coordinator / warehouse after RULE002's 30 minutes | for example "Your request for 17:00 was not approved in time, so it has lapsed. Your earlier booking at 11:00 still stands." |

IN_PROGRESS and COMPLETED belong to the warehouse floor. The service never changes them (`test_ladder5_truck_in_dock_cannot_be_changed`). Any other move is refused as `ILLEGAL_TRANSITION`. Tests: `test_hold_then_confirm_replaces_old_appointment_atomically`, `test_critical_load_goes_pending_and_keeps_old_promise`, `test_approve_pending_replaces_old`, `test_reject_pending_keeps_old`, `test_pending_expires_after_fifteen_minutes`, `test_snapshot_pending_requests_expire_at_1645_and_driver_is_told`, `test_release_and_illegal_hold_moves`, `test_every_change_has_an_append_only_event` ([test_booking.py](../tests/integration/test_booking.py)).

### 7. How do we order simultaneous requests when capacity runs short?

**Decision:** Priority (CRITICAL > HIGH > NORMAL > LOW) decides the **order** in which competing requests are ranked and offered. It never takes away a slot that is already confirmed, held or in progress. Between two drivers who want the same slot, whoever's confirmation commits first wins, and the other gets fresh options. Arriving early never wins automatically. *Sandeep's decision (TEAM.md decision 3).* **In live chat (Sandeep, 29 November 2026: "reorder only"):** while a higher-priority shipment at the same facility has an undecided option set from the last 10 minutes (`PRIORITY_OFFER_WINDOW`, team setting), a lower-priority driver's list shows free slots first; slots the higher-priority load is weighing are still offered, after the free ones and marked "a higher-priority load is also considering it". At least one place is kept for them. Nothing is reserved by this.

**Reason:** Bumping a driver who already has a confirmation destroys trust in every confirmation. A simple first-commit rule can be proved in the database (decision 13). Steering lower-priority drivers to free capacity first makes collisions with a higher-priority load less likely without changing who wins a collision ([offer ordering](../setuhaul/booking/service.py), [capacity ranking](../setuhaul/capacity/__init__.py)).

**Trade-off:** Fairness can lose to service level. A LOW-priority truck that confirms first keeps the slot over a CRITICAL truck that confirms seconds later. The critical load then also needs a human approval, so it can end up waiting longer.

**Evidence: the policy tested on competing trucks.**
- **Real competing drivers, recorded through the API** ([Scenario 4](04_scenario_run/04_competing_drivers.md)). DRV009 (CRITICAL) is shown D1 13:00 first. DRV001 (LOW) then sees its free slots first and D1 13:00 last, marked. DRV001 takes it by name before DRV009 confirms and is booked (first confirmation wins). DRV009 is told "dock D1 at 13:00 is no longer available (another truck is booked there). Nothing was booked for you", gets fresh options, and their pick goes to warehouse approval (CRITICAL load).
- **Ranking of the brief's competing trucks** (ladder 4, rerun for this register with `rank_requests` at 09:00): SHP1014 CRITICAL → SHP1009 CRITICAL → SHP1006 HIGH → SHP1012 NORMAL → SHP1013 NORMAL. Within a priority level, the earliest feasible start goes first, then the shipment id. Test: `test_constraints_and_ranking` ([test_capacity.py](../tests/unit/test_capacity.py)).
- **Rule comparison on the real snapshot** ([scheduling tool](07_scheduling_tool.md#real-snapshot-comparison)). The priority-respecting dispatch rule has 0 priority violations; first-in-first-out has 2.
- **Audit of the scenario run** ([metrics, priority-policy audit](04_scenario_run/metrics.md#priority-policy-audit)): 0 violations. It now also recomputes, from the database and independently of the service, which slots a higher-priority load was weighing when each of the 17 displayed sets was shown, and checks that exactly those were marked and listed last.
- Tests: `test_lower_priority_driver_sees_contested_slots_last_and_marked`, `test_priority_never_reorders_for_a_lower_priority_offer`, `test_contest_ends_when_the_higher_priority_driver_picks_or_the_window_passes`, `test_ladder4_two_drivers_same_slot_one_wins_other_gets_fresh_options` ([test_conversation_agent.py](../tests/integration/test_conversation_agent.py)); `test_many_drivers_one_slot_one_winner` ([concurrency](../tests/concurrency/test_booking_race_multiprocess.py)).

### 8. (Optional) When does the facility schedule recalculate, which work is fixed, and what is the objective?

**Decision:**
- **What is fixed** (*Sandeep's decision*, READ FIRST item B and Founder decisions 7–17): CONFIRMED, IN_PROGRESS/in-dock (SHP1002) and live-held work never moves. PENDING_CONFIRMATION requests (SHP1013, SHP1014) may be moved, but each move costs a change penalty and is only a proposal for a coordinator to approve. Early trucks (SHP1003) never automatically win.
- **When it recalculates** (*team recommendation*): from a fresh facility snapshot after a validated ETA update, a gate check-in, a booking or hold change, a dock outage or recovery, or a facility rule change.
- **The objective** (*team recommendation*): in plain words, less waiting, fewer missed appointments, and fewer changes to what drivers were already told. The rule ranks by priority, then appointment end, then the change penalty; priority is never traded away to avoid a change.

**Reason:** The brief asks us to "start with a simple dispatch rule and a transparent score". A coordinator can explain a greedy rule to a driver. They cannot do that with a solver's answer.

**Trade-off:** A greedy rule is not a global optimum. The tool is advisory only and is **not yet connected** to the chat or booking service, so these triggers are recommended, not automatic.

**Evidence: rule, objective and one replay** ([scheduling tool](07_scheduling_tool.md); [Scenario 7](04_scenario_run/07_scheduling_tool_resequence.md)). At the 16:30 snapshot, the tool proposes SHP1014 D1 17:00, SHP1013 D4 17:00, SHP1012 D4 18:00. After SHP1012 reports a new ETA of 18:30, SHP1012 moves to D1 19:00. After SHP1012 checks in at 17:05, the 17:00 starts have passed, so the proposals become 18:00, 18:00 and 19:00. Protected work stays fixed throughout, and every result is a proposal only. The real-snapshot table shows 0 priority violations for dispatch against 2 for first-in-first-out. A separately labelled synthetic 10-truck spike is reported beside it. Reproduce with `.venv/bin/python -m setuhaul.scheduling.comparison`. Tests: `test_real_comparison_protects_work_and_pending_moves_are_penalised`, `test_protected_status_cannot_be_a_movable_candidate`, `test_priority_release_blocking_and_replay`, `test_change_penalty_breaks_equal_priority_and_due_ties` ([test_scheduling.py](../tests/unit/test_scheduling.py)).

### 9. How do we handle stale options, cancellations, duplicate messages and retries?

**Decision:** Every option set has a version, and an option is rechecked when it is held and again when it is confirmed. Picking a stale or no-longer-feasible option books nothing and returns fresh options. Every state-changing request carries an idempotency key, so a repeat returns the first result. A chat message's channel id is its only retry identity: the same id gets the first reply word for word. A cancellation frees the slot only when the dock is really usable. *The idempotency and stale-option rules are Sandeep's (TEAM.md engineering bar). "The message id is the only retry identity; similar text is never merged" is a team recommendation for confirmation.*

**Reason:** Chat channels deliver the same message more than once. Matching on similar text could hand a driver the reply meant for their other shipment, or swallow a deliberate repeat.

**Trade-off:** The seeded THR001 and THR009 carry the same words 62 seconds apart but different ids, so they are handled as two requests. That can cost the driver one extra question. It still cannot book twice, because booking keys are idempotent and a shipment can have only one current booking.

**Evidence: one replayed case each**

| Case | Replay | Result | Test |
|---|---|---|---|
| Stale option | [Scenario 5](04_scenario_run/05_options_change_mid_chat.md), 09:58: D1 breaks down after D1 13:00 was shown; the driver picks it | "Sorry, dock D1 at 13:00 is no longer available (the dock is closed then (breakdown)). Nothing was booked for you. Fresh options: …"; the next pick books D3 13:00 | `test_ladder5_option_disappears_mid_chat_dock_breakdown`, `test_ladder5_stale_option_set_is_not_booked`, `test_breakdown_between_hold_and_confirmation` (multi-process) |
| Cancellation | [Scenario 5](04_scenario_run/05_options_change_mid_chat.md): APT1008 (cancelled in the data) frees D2 10:00, but SHP1002 is still unloading there, so it is refused with a reason. Then SHP1017's D1 13:00 is cancelled at 09:57 and offered again as option 1 a minute later | a freed slot is offered only if it is really free | `test_cancel_confirmed_and_pending`, `test_cancelled_shipment_is_explained_not_rebooked` (THR012, SHP1019) |
| Duplicate message | [Scenario 6](04_scenario_run/06_duplicate_messages.md): DRV006's message is delivered twice | the same reply word for word, marked as a duplicate; the replay uses the same message ID for both deliveries, unlike the distinct IDs in the seed | `test_ladder5_duplicate_retry_on_second_thread_same_reply_nothing_new`, `test_ladder5_same_words_on_two_shipments_are_not_merged` |
| Retry | [Scenario 6](04_scenario_run/06_duplicate_messages.md): the final "1" is sent three times (same key twice, then a new key with the same message id) | database check: SHP1006 has **1** confirmed appointment and 0 hand-offs | `test_ladder5_exact_retry_after_booking_returns_first_reply`, `test_idempotent_repeats_return_first_result`, `test_same_key_parallel_confirm_replays_one_result` (multi-process) |

Each scenario test above lives in [test_conversation_agent.py](../tests/integration/test_conversation_agent.py), [test_booking.py](../tests/integration/test_booking.py) or [test_integrity_additions.py](../tests/concurrency/test_integrity_additions.py). One message at a time may change a conversation (turn lock with a 30-second lease; `test_turn_lock_*`). Across the whole run, 68 options were shown and 8 later became infeasible; none of those was booked, and all 7 committed picks were feasible at confirmation ([metrics](04_scenario_run/metrics.md#options-shown-and-rechecked)).

---

## FAIL SAFELY

### 10. What happens when no feasible slot exists?

**Decision:** Never invent a slot. Tell the driver plainly: the main reason, that a coordinator has the case, by when, and that nothing changed. Write one complete hand-off record per conversation. Gurugram has no site rules on record, so every Gurugram request goes to a coordinator. *Sandeep's decision (TEAM.md engineering bar; READ FIRST item D for Gurugram). Sandeep also decided a 15-minute response target, shortened to 10 minutes for REEFER or CRITICAL loads, with a queue re-alert and a plain driver update if unacknowledged ([founder decision 31](../TEAM.md#founder-decisions-sandeep)). **Implementation gap:** [config.py](../setuhaul/config.py) and [handoff creation](../setuhaul/conversation/tools.py) currently apply 15 minutes to every case; acknowledgement tracking, overdue re-alert and driver update are not implemented ([escalation API](../setuhaul/api/app.py)).*

**Reason:** The brief says "an invented answer is worse than an escalation". With 5 coordinators per shift, the record must be complete enough that nobody has to call the driver just to rebuild the facts.

**Trade-off:** These cases are not resolved automatically. In the run, 2 of 11 conversations ended in a hand-off. A shorter target for reefer and critical loads adds urgency for coordinators; the response times are targets, not measured guarantees.

**Evidence: escalation message and hand-off record** ([Scenario 8](04_scenario_run/08_escalation_handoff.md); [hand-off record example](../docs/handoff_record_example.md)):
- **Reefer, SHP1015 / THR005, to the driver:** "I could not find a safe slot at SetuHaul Jaipur Distribution Centre for arrival 18:30. The main reason: the dock is closed then (maintenance). I've passed your case to a coordinator with all the details; they should contact you by 16:47. Nothing new has been booked. Your current booking (dock D5 at 17:00) is unchanged for now."
- **Hand-off record (13 required parts, all present):** driver and phone; shipment (reefer, 15,000 kg, HIGH, booked D5 17:00); facts gathered; ETA 18:30 and its confidence (HIGH, from the driver); what was tried (each tool call); why it failed (3 compatible slots, all blocked by maintenance from 18:00 to 22:00); suggested next actions (shorten or move maintenance, check the cold chain, decide on the 17:00 booking, re-send the **failed OM004 email** by phone, call the driver); response deadline; booking changes made (none); the driver's messages; facility contacts; created time.
- **Gurugram, SHP1021:** "the warehouse rules for this site are not on record. I've passed your case to a coordinator …"
- This historical run gave the reefer case 15 minutes, not the now-required 10 minutes. The run's completeness check found 2 of 2 records complete ([metrics](04_scenario_run/metrics.md)). Tests: `test_ladder6_no_reefer_slot_escalates_with_complete_handoff`, `test_ladder6_gurugram_has_no_rules_so_escalates`, `test_deadline_that_cannot_be_met_escalates` ([test_conversation_agent.py](../tests/integration/test_conversation_agent.py)).

### 11. What do we say when the preferred slot is not granted?

**Decision:** Every refusal says four things: what was refused; the plain reason, putting a permanent reason first (for example "too heavy for that dock"); that nothing was booked or changed; and the alternatives. *Team recommendation for Sandeep's confirmation.*

**Reason:** The brief says "refusals without a reason cost trust". Saying "nothing changed" stops a driver from assuming the old slot is gone.

**Trade-off:** Reasons are short fixed phrases, not a full explanation. "Not possible" for another driver's shipment uses the same wording as for an unknown shipment, so drivers cannot probe other bookings. That message can feel vague.

**Evidence: two refusal messages, recorded through the API**
1. **The slot was freed by a cancellation, but the dock is still in use** ([Scenario 5](04_scenario_run/05_options_change_mid_chat.md), DRV004, 09:56): "Sorry, dock D2 at 10:00 is not possible: a truck is still unloading on that dock. Nothing has been booked or changed. Possible slots … 1) dock D3 at 13:00; …"
2. **Another driver confirmed first** ([Scenario 4](04_scenario_run/04_competing_drivers.md), DRV009, 09:53): "Sorry, dock D1 at 13:00 is no longer available (another truck is booked there). Nothing was booked for you. Fresh options: …"

A third, for a heavy load asking for a standard dock (THR006): "Sorry, dock D2 at 14:00 is not possible: your load is too heavy for that dock …" ([conversation design](../docs/conversation_agent.md#decision-11-when-the-preferred-slot-is-not-granted)). Tests: `test_ladder3_heavy_load_only_heavy_dock_refusal_and_pending`, `test_ladder4_preferred_slot_taken_by_another_truck_is_refused`.

### 12. Which decisions need human approval or takeover?

**Decision:** A person approves or takes over in the cases listed below. A takeover ends automatic booking for that conversation: later picks such as "1" get the hand-off reply, and nothing is held or booked. *The approval list is Sandeep's decision (TEAM.md decision 4); the takeover cases come from the brief's boundaries and Sandeep's decisions; items marked "team" are team recommendations.*

**Reason:** The brief says safety, penalties, disputes and no-slot cases carry risk that code should not carry.

**Trade-off:** Approval can take up to 15 minutes before an unanswered request expires. In the run, both requests sent to a human expired, because no coordinator was scripted.

**Evidence: the list with the trigger for each**

| # | Human step | Trigger (exact code path) | Evidence |
|---|---|---|---|
| 1 | Warehouse/coordinator **approval** | slot starts after the facility's last new start time (21:00 at Jaipur): `START_AFTER_LAST_NEW_START_TIME_21:00` | `test_start_after_last_new_start_time_goes_pending` |
| 2 | Approval | reefer or heavy dock change, either direction: `REEFER_OR_HEAVY_DOCK_CHANGE` | `test_heavy_dock_change_goes_pending`; [Scenario 3](04_scenario_run/03_shared_schedule.md) (D6) |
| 3 | Approval | CRITICAL load: `CRITICAL_LOAD` | `test_critical_load_goes_pending_and_keeps_old_promise`; [Scenario 4](04_scenario_run/04_competing_drivers.md) |
| 4 | Approval | contradictory data flagged: `CONTRADICTORY_DATA`. The chat raises it when the driver says they are at the gate or yard but there is no gate check-in, or gives an arrival more than 60 minutes earlier than a high-confidence tracking ETA (team setting `ETA_CONTRADICTION_MINUTES`) | `test_contradictory_data_goes_pending`, `test_claim_of_arrival_without_gate_record_needs_approval`, `test_eta_much_earlier_than_tracking_needs_approval` |
| 5 | Approval | the capacity check itself asks for approval: `CAPACITY_CHECK_REQUIRES_APPROVAL` | [booking states](../docs/booking_states.md#when-a-person-must-approve-decision-4) |
| 6 | Coordinator **takeover** | no feasible slot: `NO_FEASIBLE_SLOT` (including "the chosen slot was lost and no other safe slot remains") | `test_ladder6_no_reefer_slot_escalates_with_complete_handoff` |
| 7 | Takeover | site rules missing (Gurugram): `FACILITY_RULES_MISSING` | `test_ladder6_gurugram_has_no_rules_so_escalates` |
| 8 | Takeover | three failed attempts at one question: `CLARIFICATION_FAILED` (`MAX_CLARIFICATION_ATTEMPTS=3`, team) | [agent.py](../setuhaul/conversation/agent.py) |
| 9 | Takeover | the driver asks for a person: `DRIVER_ASKED_FOR_COORDINATOR` | [agent.py](../setuhaul/conversation/agent.py); `('need human please','intent','human')` in `test_messages` |
| 10 | Takeover | the driver asks to cancel: `DRIVER_ASKED_TO_CANCEL` (team: cancelling a delivery is a customer commitment) | [agent.py](../setuhaul/conversation/agent.py) |
| 11 | Coordinator/warehouse only | approve, reject, no-show (after RULE002's 30 minutes) | `test_driver_cannot_act_as_another_driver_or_coordinator`, `test_no_show_rules` |
| 12 | Takeover | penalties, compensation, refunds, detention or demurrage charges, damage claims, hazardous or chemical loads (brief: out of scope): `OUT_OF_SCOPE_REQUEST` | `test_out_of_scope_requests_go_to_a_person` |
| 13 | Takeover, urgent | **driver safety and emergencies** (accident, injury, unsafe vehicle, brake or steering failure, fire, medical emergency, robbery): `SAFETY_EMERGENCY`. Checked before anything else on every message, even mid-booking; any hold of ours is released; the driver is told to call 112 if anyone is hurt; safety cases lead the coordinator queue; a safety report on an already open case upgrades it. "Nobody injured" alone is not an emergency. Detection is word-based, so it errs towards a person | `test_safety_report_goes_to_a_person_and_never_books`, `test_safety_report_after_options_releases_nothing_booked_and_stops`, `test_safety_report_on_an_open_case_marks_it_urgent`, `test_safety_cases_lead_the_coordinator_queue` |
| 14 | Visibility | a hand-off made before the shipment is known (the driver never said which of two shipments) is shown to the coordinators of every facility where that driver has an active shipment, and they can resolve it | `test_escalation_without_a_shipment_reaches_the_drivers_facilities` |

The optional language model never takes part in any of these decisions (`test_language_layer_cannot_decide_feasibility_or_commit`).

---

## PROVE

### 13. How will we prove the system did not double-book capacity?

**Decision:** Integrity lives in code and in the database, not in prompts. Every hold, confirm and release is one `BEGIN IMMEDIATE` transaction (WAL mode, 5-second busy timeout). Feasibility is rechecked inside that transaction. Partial unique indexes are the last line of defence: a refused write becomes "TAKEN" plus fresh options. We prove it with **multi-process** races and an invariant query run after every round. *The method is Sandeep's (TEAM.md engineering bar). The test design is the team's.*

**Reason:** The brief says the business trusts allocation only with evidence. Tests that use threads alone can pass while separate processes still collide.

**Trade-off:** SQLite serialises writers; the recorded spike is limited evidence and does not establish production capacity at the operating profile. A move to a multi-server database would need the same proof rebuilt on that database. A passing race test also cannot prove every possible timing is safe.

**Evidence: the concurrency test and its result** ([integrity proof](05_integrity_proof.md)):
- [`test_two_hundred_ten_driver_races`](../tests/concurrency/test_repeated_race.py): 10 separate processes hold and confirm the same slot, in 200 rounds with random timing. Result: **exactly 1 confirmed booking per round: 200 winners and 1,800 refusals, each refusal with fresh options; 0 violations** from the invariant query after every round (overlapping dock pairs 0, shipments with two current bookings 0, new bookings with no audit event 0).
- Further multi-process tests: crossed picks and overlapping 90-minute heavy loads (`test_crossed_heavy.py`); confirming at the moment of expiry never books (`test_parallel_confirmation_at_expiry_never_books`); the same key confirmed in parallel gives one appointment (`test_same_key_parallel_confirm_replays_one_result`); a 35-message spike across two facilities (`test_spike.py`).
- **Control:** `test_unprotected_read_then_write_double_books` runs the same race on a test-only table with no transaction and no unique index. It **does** double-book. This shows the race is real and the protection is what stops it.
- **End to end over HTTP:** `test_two_drivers_chat_and_pick_in_parallel_without_double_booking` ([e2e](../tests/e2e/test_end_to_end.py)).
- **Invariant query:** [run_invariants.sql](../tests/concurrency/run_invariants.sql), printed in full in the integrity proof. After the recorded scenario run it returned 0 / 0 / 0 ([metrics](04_scenario_run/metrics.md#integrity-checks-at-the-end-of-the-run)).
- The previous register worklog records a full suite run of 230 passing tests; this entry does not claim a new run.

---

## Known gaps that affect these decisions

These are honest limits, not open questions. Each has an owner task to raise.
1. **Safety, out-of-scope and contradiction detection is word- and rule-based** (decision 12, rows 4, 12, 13). It errs towards a person, but a message worded in a way the patterns do not know can still be read as an ordinary delay.
2. **The scheduling tool is not connected** to the chat or booking service (decision 8).
3. **Driver waiting (gate-in to dock-in) is simulated**, not observed: the run records simulated gate-in and dock-in events and reports the wait as simulated ([metrics](04_scenario_run/metrics.md)).
4. **The retention purge job is not built.** Sandeep decided the periods (Founder decisions 28–29); the job is still outstanding ([review U12](../reviews/U12.md)).
5. **The founder’s hand-off response rules are incomplete:** 10-minute reefer/critical deadlines, acknowledgement tracking, overdue re-alerts and driver updates are missing ([config](../setuhaul/config.py), [hand-off code](../setuhaul/conversation/tools.py), [API](../setuhaul/api/app.py)). The sweeper is not started automatically and notices are not connected to chat ([booking states](../docs/booking_states.md#known-limits)).
6. Some older documents still describe an earlier state: [feasibility_check_run.md](../docs/feasibility_check_run.md) ("reservation workflow not implemented") and parts of the [integrity proof](05_integrity_proof.md) ("HTTP message API is still a stub"). Both are now built (`setuhaul/api/app.py`, `tests/integration/test_api.py`).

## Open questions for Sandeep

1. Confirm the team recommendation to use the channel message ID as the retry identity. Different IDs with identical text are treated as separate messages, to avoid mixing two shipments ([decision 9](#9-how-do-we-handle-stale-options-cancellations-duplicate-messages-and-retries)).
2. Can SetuHaul supply Gurugram's operating hours and dock rules? Until then the service escalates instead of automatically offering a slot ([decision 10](#10-what-happens-when-no-feasible-slot-exists)).
3. Can SetuHaul supply the remaining capacity for a reduction event? Until then the check treats the affected capacity as unavailable ([decision 4](#4-what-makes-a-slot-feasible-for-this-shipment)).
