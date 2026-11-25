# Facility scheduling tool

The tool proposes a sequence from structured records. It does not hold, book, change a schedule or tell drivers. A proposed change to a pending request requires coordinator approval. Confirmed, in-progress and live-held work is protected. The caller must provide all protected intervals, including full reservations and overruns, and must never submit protected work as candidates. Candidate status validation rejects confirmed, in-progress and held work, but cannot detect a caller that mislabels or omits an existing commitment. Booking still requires current, transactional checks. The tool is not yet wired into the agent or booking service.

Recalculate from a fresh facility snapshot after a validated ETA update, gate check-in, booking or hold change, dock outage or recovery, or facility rule change. The caller supplies compatible docks, arrival or gate-in times, durations, feasible intervals, protected intervals and the last permitted automatic start. The tool checks release time, compatibility, duration, overlapping protected or proposed work, and that last start. Unscheduled work needs human review. Low ETA confidence is reported, not treated as a guaranteed arrival.

The dispatch rule considers feasible starts chronologically and docks by name. At each start it ranks released trucks by priority, then appointment end, then a change penalty: an unchanged communicated dock and start ranks ahead of a changed or absent plan when the earlier criteria tie. Arrival and shipment ID break remaining ties. Each moved pending plan counts as a schedule change. Priority is not traded away to avoid a change. FIFO uses arrival order; earliest appointment uses the window end; priority-first uses the same ranking as dispatch. Early arrival alone never automatically wins under the dispatch rule. A lower-priority truck may start before a higher-priority truck that has not yet arrived. This greedy rule is not a global optimiser; the comparison does not establish that it is best for all conditions.

## Real snapshot comparison

This is the primary comparison, using the supplied seed and its 4 August 2026 16:30 Asia/Kolkata snapshot clock. SHP1012 is uncommitted; SHP1013 and SHP1014 are pending requests, movable in this comparison with a change penalty and coordinator approval required for any resulting move. Their recorded 11:00–12:00 windows have already passed. SHP1002 is still recorded in dock D2 with no reliable completion time, so D2 is conservatively unavailable throughout the observation window. SHP1003, SHP1004, SHP1006 and SHP1009 retain their confirmed bookings; SHP1003 is not moved ahead for arriving early. The input uses the source's available standard dock slots from 17:00 to 21:00 on D1, D2 and D4, joining consecutive available intervals to fit an unload longer than one hour. Other occupied source slots are excluded. No live holds are present in the supplied seed; any live hold must be included in protected intervals by the caller. This restricted comparison is not a complete facility plan or a claim that the inconsistent recorded state is operationally current.

| Rule | Proposed order (dock and start) | Waiting min | Missed | Changes | Priority violations | Utilisation | Unscheduled |
|---|---|---:|---:|---:|---:|---:|---|
| dispatch | SHP1014 D1 17:00, SHP1013 D4 17:00, SHP1012 D4 18:00 | 150 | 2 | 2 | 0 | 37.5% | — |
| fifo | SHP1013 D1 17:00, SHP1012 D4 17:00, SHP1014 D1 18:00 | 150 | 2 | 2 | 2 | 37.5% | — |
| appointment | SHP1014 D1 17:00, SHP1013 D4 17:00, SHP1012 D4 18:00 | 150 | 2 | 2 | 0 | 37.5% | — |
| priority | SHP1014 D1 17:00, SHP1013 D4 17:00, SHP1012 D4 18:00 | 150 | 2 | 2 | 0 | 37.5% | — |

## Synthetic stress scenario

This is a separate made-up disruption spike, not snapshot data: 10 trucks arrive within 20 minutes, three docks have four hourly starts, and D3 is unavailable for the first two hours. All unloads take one hour. Priorities and appointment ends vary. It illustrates a 20–35 messages per 30 minutes operating-profile spike only as a smaller ten-truck scheduling sample, not a full production load test.

| Rule | Proposed order (dock and start) | Waiting min | Missed | Changes | Priority violations | Utilisation | Unscheduled |
|---|---|---:|---:|---:|---:|---:|---|
| dispatch | T04 D1 10:00, T07 D2 10:00, T08 D1 11:00, T03 D2 11:00, T10 D1 12:00, T02 D2 12:00, T06 D3 12:00, T01 D1 13:00, T05 D2 13:00, T09 D3 13:00 | 930 | 6 | 0 | 0 | 100.0% | — |
| fifo | T01 D1 10:00, T04 D2 10:00, T07 D1 11:00, T10 D2 11:00, T02 D1 12:00, T05 D2 12:00, T08 D3 12:00, T03 D1 13:00, T06 D2 13:00, T09 D3 13:00 | 930 | 5 | 0 | 5 | 100.0% | — |
| appointment | T01 D1 10:00, T10 D2 10:00, T05 D1 11:00, T09 D2 11:00, T02 D1 12:00, T06 D2 12:00, T07 D3 12:00, T03 D1 13:00, T04 D2 13:00, T08 D3 13:00 | 930 | 5 | 0 | 8 | 100.0% | — |
| priority | T04 D1 10:00, T07 D2 10:00, T08 D1 11:00, T03 D2 11:00, T10 D1 12:00, T02 D2 12:00, T06 D3 12:00, T01 D1 13:00, T05 D2 13:00, T09 D3 13:00 | 930 | 6 | 0 | 0 | 100.0% | — |

## How the numbers are calculated

Run `.venv/bin/python -m setuhaul.scheduling.comparison` to reproduce both tables and the replay. Waiting is the sum of proposed start minus the later of the snapshot time and recorded arrival or ETA for assigned trucks. It estimates waiting after the snapshot; it is not measured waiting. Unscheduled trucks contribute no waiting because their start is unknown. A missed appointment is a candidate with a window that starts at or after its end, or remains unscheduled; it is counted once per truck. Changes count assigned candidates with a known communicated dock and start whose proposal differs. Unscheduled candidates are not counted as changes. A priority violation is one assignment where a higher-priority remaining candidate was released, compatible and able to fit that same dock and start without overlapping earlier assignments or protected work. This counts decisions, not pairs. Utilisation is proposed unloading minutes divided by the union of candidate observation intervals minus protected time; it excludes fixed work, so it is not facility-wide utilisation. Overlapping candidate intervals are counted once. The numbers describe only these candidates and observation windows. In the real comparison, both misses are SHP1013 and SHP1014: their recorded windows ended before the snapshot. The three proposed unloads use 180 minutes of the 480 available minutes on D1 and D4 from 17:00 to 21:00, giving 37.5%. D2 is excluded because the truck already in dock has no reliable completion time. The total waiting is 150 minutes for every rule because all three trucks have pre-snapshot ETAs and every rule uses two 17:00 starts and one 18:00 start.

## Replay

The replay starts at the snapshot clock, with hypothetical subsequent events; neither event is claimed to have occurred. Initially dispatch proposes SHP1014 at D1 17:00, SHP1013 at D4 17:00, and SHP1012 at D4 18:00. If SHP1012's ETA is updated to 18:00, it moves to D1 19:00. If it instead checks in at 17:05, recalculation at 17:05 proposes SHP1014 at D1 18:00, SHP1013 at D4 18:00 and SHP1012 at D4 19:00, since 17:00 starts have passed. Protected work remains fixed. These are proposals only.
