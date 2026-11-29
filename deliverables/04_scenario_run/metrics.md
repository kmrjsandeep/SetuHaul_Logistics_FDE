# Scenario run metrics

Reproduce with `.venv/bin/python scripts/run_scenarios.py`. It resets the runtime database, plays the eight scenarios through the API at a controlled clock (4 August 2026, Asia/Kolkata, drivers' messages from 09:29 to 16:34) and rewrites every file in this folder. The run is repeatable: the clock is injected, not the wall clock.

Transcripts: [Scenario 1](01_delay_and_clarification.md), [Scenario 2](02_later_options_and_comparison.md), [Scenario 3](03_shared_schedule.md), [Scenario 4](04_competing_drivers.md), [Scenario 5](05_options_change_mid_chat.md), [Scenario 6](06_duplicate_messages.md), [Scenario 7](07_scheduling_tool_resequence.md), [Scenario 8](08_escalation_handoff.md).

## Summary

| Measure (from the brief's judging table) | Result |
|---|---|
| Turns and time per scenario | see the table below |
| Outcome of the 11 driver conversations | booked, no human step: 4; sent to a human, expired unanswered: 2; no outcome yet (options shown or told to wait): 2; handed to a person (no safe automatic answer): 2; booked, then cancelled (scripted customer cancellation): 1 |
| Share booked without a human step | 5 of 11 (45%); 1 of these was later cancelled by the scripted customer cancellation. A request waiting for a human, or expired unanswered, is not counted as resolved. |
| Time to a usable outcome | average 2.0 scripted minutes from first message to the first booking, request to a human or hand-off, over 9 conversations (details per conversation below); 2 conversation(s) reached none |
| Conflicting or duplicate allocations | **0** (overlapping dock pairs 0, shipments with two current bookings 0, new bookings without an audit event 0) |
| Options later found infeasible | 68 distinct options shown in 17 option sets: 63 rechecked at one or more later messages, **5 never rechecked** (conversation ended or no further message). 8 of the 63 rechecked were no longer feasible at some recheck; 0 of 68 were not feasible even when shown. Committed selections: **7 of 7** were feasible at the moment of confirmation; 2 pick(s) were refused by the service and nothing was booked. |
| No-slot escalations handled correctly (hand-off complete) | 2 of 2 records complete |
| Driver waiting after rescheduling (gate-in to dock-in) | **simulated**: 168 min on average from gate-in to dock-in, longest 220 min, over 4 rescheduled trucks still confirmed at the end (gate-in and dock-in events recorded by the run, see below) |
| Warehouse slot utilisation | 10 of 61 usable slots in use before the run (16.4%), 11 of 61 after (18.0%) |
| Priority-policy violations | **0 found by the checks listed below**; this is a bounded audit, not a proof of the whole policy (limits listed below) |
| Driver clarification turns | 8 questions in 11 conversations = 0.73 per conversation (1.00 per booked conversation) |

## Turns and time per scenario

Messages and questions are counted in the scenario in which they were sent (a conversation that continues in the next scenario is counted again there, for the messages sent there). The scripted span runs from the first to the last scripted message or event of the scenario. These are scripted gaps, not human reaction times. The last column is the service's real processing time.

| Scenario | Driver messages | Clarification questions | Scripted span (min) | Service processing (s) | Conversations active in this scenario (last reply there) |
|---|---:|---:|---:|---:|---|
| Scenario 1 | 3 | 2 | 2 | 0.04 | DRV012 THR002: OPTIONS |
| Scenario 2 | 4 | 0 | 2 | 0.05 | DRV012 THR002: CONFIRMED |
| Scenario 3 | 10 | 3 | 12 | 0.13 | DRV007 THR006: PENDING_CONFIRMATION; DRV014 THR004: INFO; DRV013 THR003: OPTIONS; DRV010 THR-SHP1010: CONFIRMED |
| Scenario 4 | 6 | 1 | 3 | 0.10 | DRV009 THR-SHP1009: PENDING_CONFIRMATION; DRV001 THR011: CONFIRMED |
| Scenario 5 | 5 | 0 | 3 | 0.09 | DRV004 THR008: CONFIRMED |
| Scenario 6 | 7 | 2 | 2 | 0.06 | DRV006 THR001: CONFIRMED |
| Scenario 7 | 0 | 0 | 31 | 0.00 | no chat, advisory proposals only |
| Scenario 8 | 4 | 0 | 3 | 0.04 | DRV006 THR-GGN: ESCALATED; DRV015 THR005: ESCALATED |

## Conversations

| Conversation | Scenarios | Driver | Messages | Questions | First message | Time to outcome (min) | Final status in the database | Counted as |
|---|---|---|---:|---:|---|---|---|---|
| THR002 | 01, 02 | DRV012 | 7 | 2 | 09:29 | 6 (CONFIRMED) | CONFIRMED | booked, no human step |
| THR006 | 03 | DRV007 | 3 | 1 | 09:36 | 2 (PENDING_CONFIRMATION) | EXPIRED | sent to a human, expired unanswered |
| THR004 | 03 | DRV014 | 3 | 1 | 09:40 | none reached | INFO | no outcome yet (options shown or told to wait) |
| THR003 | 03 | DRV013 | 2 | 1 | 09:44 | none reached | OPTIONS | no outcome yet (options shown or told to wait) |
| THR-SHP1010 | 03 | DRV010 | 2 | 0 | 09:47 | 1 (CONFIRMED) | CONFIRMED | booked, no human step |
| THR-SHP1009 | 04 | DRV009 | 3 | 0 | 09:51 | 3 (PENDING_CONFIRMATION) | EXPIRED | sent to a human, expired unanswered |
| THR011 | 04 | DRV001 | 3 | 1 | 09:52 | 1 (CONFIRMED) | CANCELLED | booked, then cancelled (scripted customer cancellation) |
| THR008 | 05 | DRV004 | 5 | 0 | 09:56 | 3 (CONFIRMED) | CONFIRMED | booked, no human step |
| THR001 | 06 | DRV006 | 7 | 2 | 10:05 | 2 (CONFIRMED) | CONFIRMED | booked, no human step |
| THR-GGN | 08 | DRV006 | 1 | 0 | 16:31 | 0 (ESCALATED) | ESCALATED | handed to a person (no safe automatic answer) |
| THR005 | 08 | DRV015 | 3 | 0 | 16:32 | 0 (ESCALATED) | ESCALATED | handed to a person (no safe automatic answer) |

## Options shown and rechecked

Every distinct option on any screen is tracked (a retried message does not count twice). It is checked when shown, and again before every later driver message on the same thread, covering all earlier sets as well as the latest. A selection is committed when a message ends in a booking or a request to a human; the option chosen must have been on screen and feasible in the check made immediately before that message was processed. The run is single-threaded at one injected clock, so nothing can change between that check and the booking.

| Measure | Count |
|---|---:|
| Option sets shown | 17 |
| Distinct options shown (denominator) | 68 |
| Feasible when shown | 68 |
| Rechecked at one or more later messages | 63 |
| Never rechecked (no later message on that thread) | 5 |
| No longer feasible at some recheck | 8 |
| Committed selections | 7 |
| Committed selections feasible at the moment of confirmation | 7 |
| Picks refused by the service as stale or no longer feasible | 2 |

Never rechecked: OPT-SHP1013-V1-1 (dock D1 13:00), OPT-SHP1013-V1-2 (dock D3 13:00), OPT-SHP1013-V1-3 (dock D1 14:00), OPT-SHP1013-V1-4 (dock D1 15:00), OPT-SHP1013-V1-5 (dock D4 13:00). These were shown and not followed by any message, so this run has no evidence about them after they were shown.

No longer feasible at a recheck: OPT-SHP1009-V1-1 (dock D1 13:00): ACTIVE_APPOINTMENT, AVAILABILITY_OCCUPIED; OPT-SHP1004-V1-2 (dock D1 14:00): DOCK_EVENT_BREAKDOWN; OPT-SHP1004-V1-3 (dock D1 15:00): DOCK_EVENT_BREAKDOWN; OPT-SHP1004-V2-2 (dock D1 14:00): DOCK_EVENT_BREAKDOWN; OPT-SHP1004-V2-3 (dock D1 15:00): DOCK_EVENT_BREAKDOWN; OPT-SHP1004-V3-1 (dock D1 13:00): DOCK_EVENT_BREAKDOWN; OPT-SHP1004-V3-3 (dock D1 14:00): DOCK_EVENT_BREAKDOWN; OPT-SHP1004-V3-4 (dock D1 15:00): DOCK_EVENT_BREAKDOWN. Each is either an option that another driver took or a dock that broke down; none of them was booked (the committed-selection row and the integrity query show it).

## Commits

| Scenario | Driver | Time | Option chosen | Feasible just before | Result |
|---|---|---|---|---|---|
| 02 | DRV012 | 09:35 | OPT-SHP1012-V2-2 | True | CONFIRMED |
| 03 | DRV007 | 09:38 | OPT-SHP1016-V1-1 | True | PENDING_CONFIRMATION |
| 03 | DRV010 | 09:48 | OPT-SHP1010-V1-1 | True | CONFIRMED |
| 04 | DRV001 | 09:53 | OPT-SHP1017-V1-5 | True | CONFIRMED |
| 04 | DRV009 | 09:54 | OPT-SHP1009-V2-1 | True | PENDING_CONFIRMATION |
| 05 | DRV004 | 09:59 | OPT-SHP1004-V4-1 | True | CONFIRMED |
| 06 | DRV006 | 10:07 | OPT-SHP1006-V1-1 | True | CONFIRMED |

## How each measure was computed

- **Turns and time.** Turns are the driver messages the script sent, counted in the scenario where they were sent (a retried message counts). Time to outcome is the scripted time from the conversation's first message to its first booking, request to a human, or hand-off. Scenario 7 has no chat.
- **Share booked.** Each driver conversation is one case. Its outcome is read from the database at the end of the run, not from the last reply: booked (confirmed with no human step), waiting for a human decision, expired unanswered, booked then cancelled, handed to a person, or no outcome. Only booked counts as resolved; a request waiting for a human always needs a human decision. Scenario 7 is excluded.
- **Conflicting or duplicate allocations.** After the run the integrity query used by the test suite (`tests/concurrency/run_invariants.sql`) runs on the runtime database: two bookings or live holds overlapping on one dock, one shipment with two current bookings, and any new booking without an audit event. All three must be zero.
- **Escalations handled correctly.** Every hand-off record is checked for 13 required parts (driver, shipment, facts, ETA, ETA confidence, what was tried, why it failed, suggested next actions, response deadline, who to call, booking changes made, driver messages, created time), none empty. The reefer record must also list the failed OM004 email.
- **Driver waiting (simulated).** The measure is gate-in to dock-in. The snapshot has no such events for rescheduled trucks, so after the conversations the run simulates them and writes them into the check-in records (notes: SIMULATED): each truck reaches the gate at the arrival it gave (or its recorded gate time) and docks at the later of that time, its booked start, and the moment the truck before it on the same dock finishes (recorded unload end, else start plus expected unload minutes). The wait is then read back from the recorded events. Only appointments still confirmed at the end are included; excluded: DRV007 (sent to a human, expired unanswered); DRV009 (sent to a human, expired unanswered); DRV001 (booked, then cancelled (scripted customer cancellation)).

| Driver | Shipment | Dock | Gate-in | Booked start | Dock free from | Dock-in | Wait (min) | Gate-in source |
|---|---|---|---|---|---|---|---:|---|
| DRV010 | SHP1010 | D5 | 10:55 | 12:00 | 12:00 | 12:00 | 65 | arrival the driver gave |
| DRV004 | SHP1004 | D3 | 09:25 | 13:00 | 10:15 | 13:00 | 215 | gate record |
| DRV012 | SHP1012 | D3 | 11:10 | 14:00 | 14:00 | 14:00 | 170 | arrival the driver gave |
| DRV006 | SHP1006 | D3 | 11:20 | 15:00 | 14:45 | 15:00 | 220 | arrival the driver gave |

- **Warehouse slot utilisation.** Jaipur slots starting between 09:29 and 21:00 on 4 August in the slot availability view. In use = slots occupied by a pending, confirmed or in-progress appointment; usable = in use + still available. Slots blocked for maintenance or breakdown are excluded. Before = the supplied snapshot (7 blocked); after = end of the run (7 blocked). Live holds expire in 5 minutes and none is open at the end.
- **Driver clarification turns.** Number of questions the service asked (reply kind ASK) divided by conversations.

## Priority-policy audit

The founder's policy: priority only orders the options offered when capacity is short; nobody loses a slot that is confirmed, held or in progress; whoever confirms first wins; being early never wins automatically.

| Check | Scope | Violations |
|---|---|---:|
| Authority over protected bookings | all 28 audit events written during the run: only the owning driver or a coordinator ends a confirmed, held or pending state; the clock only expires holds and pending requests; nothing in progress changes | 0 |
| First confirmation wins | holds replayed per slot in audit order over 11 slots touched: nobody holds a slot another truck holds | 0 |
| Offer order inside a set | 17 displayed option sets: free slots first, then slots a higher-priority load is weighing; earliest first within each | 0 |
| Priority order across drivers | 17 displayed sets recomputed from the database: every slot a higher-priority shipment was weighing at that moment (its latest undecided set, last 10 minutes) is marked and listed last, and no other slot is (2 such slots shown) | 0 |
| Scheduling tool | 3 proposals in scenario 7: the tool's own priority metric | 0 |

Not covered by this run's audit (so the zero above is not a proof of the whole policy):

- Priority orders offers; it never allocates. Whether a higher-priority load ended up with a better slot depends on who confirms first, by design (Scenario 4).
- Offers that were never shown to a driver are not audited: the check covers displayed sets and audit events, not every option the service could have generated.
- Early arrival: the check does not test that an early truck gained nothing; it only shows no allocation was taken from another truck's confirmed, held or in-progress slot.

## Integrity checks at the end of the run

```
{
  "overlapping_dock_pairs": 0,
  "duplicate_current_shipments": 0,
  "new_occupancy_without_event": 0
}
```

## Known gaps found while running (also in the worklog)

1. **The scheduling tool is not connected to the chat agent.** Scenario 7 feeds it a snapshot and events directly.
2. **Driver waiting is simulated, not observed.** The gate-in and dock-in events come from the stated simulation rules above, not from real trucks.

Whole run: 1.4 s of real time.
