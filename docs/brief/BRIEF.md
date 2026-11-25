# SetuHaul Logistics — FDE Challenge brief (text version)

Full original: `SetuHaul_FDE_Challenge_Brief.pdf`; page images in `pages/` (page-01.png … page-10.png). Read the images for diagrams.

## The client
SetuHaul Logistics Pvt. Ltd., third-party logistics, full-truckload freight across North and West India.
Operating profile (design for this): 280–360 loads/day · 6 destination facilities · 32 dock doors · 190–240 receiving appointments/day · 15–25 driver exception messages on a normal day · 20–35 messages within 30 minutes in a disruption spike · 5 operations coordinators per shift · 0 live GPS feeds (ETAs come from the plan or the driver).
ATRI context (US, not SetuHaul data): detention at 39.3% of stops in 2023; 135M+ hours lost.

## Terms
Dock door (the limited resource) · Appointment slot (time window on one dock; one active booking per slot) · Compatible dock (accepts the truck and load; reefer and heavy have few choices) · ETA (from plan or driver; can be wrong) · Exception (event that makes the plan uncertain; starts a conversation) · Detention (waiting beyond expected unloading; cost of a poor schedule).

## Six stages of one truck
Each stage creates/changes data. Only the dock stage is scarce. Five parties hold the truth: transport system (shipments), dock scheduler (capacity), gate check-in (who arrived), chat + ETA updates (what the driver says), messaging system (confirmations). The database joins these into one snapshot. No live GPS: ETA comes from original plan, driver declaration, warehouse estimate or operations override.

## Read one message like an FDE
Example: "Tyre damaged near Neemrana. Around 90 minutes late. Can I get something after 7? I also have another pickup tonight."
Ask the driver: what broke and is it fixed; is 90 min the repair time or total delay; latest time you can finish unloading; see options or book one.
Check the backend: which active shipment; current appointment and when it stops working; priority; which docks and later slots accept this truck and load; has the truck arrived, is any slot held/requested/confirmed.
Rule: don't ask the driver for facts the backend holds; don't trust the driver over facts the backend holds.

## Where the agent helps and where it stops
| Layer | Should | Should not |
|---|---|---|
| Conversation (AI agent + memory) | Read free text, ask questions, keep context, explain options, call tools | Invent availability, promise capacity, choose business priority in silence |
| Business tools | Read shipments, calculate feasibility, search capacity, request changes, return structured results | Interpret vague driver language without context |
| Scheduling logic | Apply compatibility, timing, priority and concurrency rules across all trucks | Use an LLM guess as source of truth |
| Database (system of record) | Store current shipment, appointment, confirmed state | Allow conflicting commits or unclear booking status |
| Human operations | Safety, disputed data, no-slot cases, penalties, exceptional commitments | Leave the loop on high-risk decisions |
Workflows (fixed code paths) vs agents (choose their own steps): use the simplest solution that works, per part.

## The problem
How might SetuHaul give drivers a conversational way to report delays, ask questions and consider revised appointments, while many simultaneous requests meet limited warehouse capacity without infeasible or conflicting promises? Covers: replies, re-scheduling, warehouse constraints (docks, hours, local rules, other bookings), truck and driver constraints (vehicle, load, next pickup, latest acceptable finish), many requests at once.
Race example: Driver A and B both ask "anything after 18:00", both read slot D2 18:00 as free, both say "take it" within seconds. Only one promise can be true. What does the service do and what does each driver hear?

## Work flow
Frame (problem sheet, data audit) → Design (decision register, architecture) → Build (service, tools, slot state) → [optional scheduling tool] → Break (concurrency and failure tests on your own system) → Defend (scenario run, client readout).

## Learn / apply / build
Build: a conversational exception service for drivers; a capacity layer that holds, confirms and releases slots; an escalation path to a human coordinator; a test that tries to double-book capacity and fails; optional facility-level scheduling tool.

## Deliverables (six items)
1. **Problem Definition Sheet and data audit** — separate facts, estimates, assumptions and unknowns. Every data issue reported comes with the query that proves it.
2. **Decision register** — answer, reason and evidence for each decision below.
3. **Working prototype** — conversation layer, the tools it calls, the state it keeps. Library versions named in the README.
4. **Scenario run** — recorded or scripted run of the demonstration list, ending in one escalation.
5. **Integrity proof** — a test that sends competing requests for the same slot and shows no double booking.
6. **Client readout** — short plain-language note for the head of operations and a warehouse planner: policy, limits, open risks.
+ Optional: **scheduling tool** — facility-level tool with an explicit objective, compared with simple dispatch rules on the competing-trucks snapshot.

Scenario run must show: (1) a driver reports a delay and answers clarification questions; (2) the driver asks for later options and compares them; (3) several requests run against the same facility schedule; (4) at least two requests compete for the same capacity; (5) the driver sees what happens when an option changes or disappears; (6) at least one case ends in escalation because no safe automatic outcome exists; (7, optional) a scheduling tool receives the facility snapshot and proposes a new sequence after an ETA update or gate check-in.

## Data
SQLite snapshot 4 August 2026 (Asia/Kolkata), 18 tables, 2 facilities, 9 docks, 21 shipments. Design for the operating-profile scale; test on the snapshot.
Ladder of situations (climb in order):
1. Driver only asks about options — THR011, SHP1017 — separate asking from booking.
2. Message misses key facts — THR003, SHP1013, THR010, DRV004 — ask before calling a tool.
3. Rules and compatibility narrow choices — SHP1010, SHP1015, SHP1016, RULE005 — feasibility is more than an empty row.
4. Several delayed trucks chase nearby slots — SHP1006, SHP1012, SHP1013, SHP1014, SHP1009 — defensible allocation policy.
5. The world changes mid-conversation — SHP1005, APT1008, THR001, THR009, SHP1002 — recover and handle retries safely.
6. No feasible slot exists — SHP1015, THR005, OM004 — escalate instead of inventing an answer.
+ An early truck, a late truck and work in progress share one facility — SHP1002, SHP1003, SHP1004, SHP1006 — optional facility-level objective with protected work.
Treat data as evidence, not truth: gaps, conflicts, clashing rules. Find issues and prove each with a query. DB already enforces one active appointment per slot and one current active appointment per shipment (partial unique indexes). Ask what these rules do not cover.

## Decisions you must make (answer + reason + evidence for each)
UNDERSTAND
1. What must you collect before you show useful options? — missing inputs produce wrong options — evidence: three example chats with the fields you ask for.
2. How does a conversation link to the right driver, shipment and appointment? — one driver can hold two shipments — evidence: a message-to-rows trace for an unclear case.
3. How do you set the revised ETA and show how sure it is? — a repair time is not an arrival time — evidence: your ETA rule applied to two messages.
DECIDE
4. What makes a slot feasible for this shipment? — many rules at once — evidence: a written check run on three shipments.
5. What does "available" mean while another driver is deciding? — two readers can see one slot — evidence: a definition and the state it needs.
COMMIT
6. When does an option become a hold, request, reservation or confirmed booking? — showing is not reserving; reserving is not confirming — evidence: your states, who moves each one and what the driver sees.
7. How do you order simultaneous requests when capacity runs short? — fairness and service levels conflict — evidence: a policy tested on competing trucks.
8. (Optional) When does the facility schedule recalculate, which work is fixed, and what is the objective? — evidence: a rule, an objective and one replay.
9. How do you handle stale options, cancellations, duplicate messages and retries? — chat channels repeat messages — evidence: one replayed case for each.
FAIL SAFELY
10. What happens when no feasible slot exists? — an invented answer is worse than an escalation — evidence: the escalation message and the hand-off record.
11. What do you say when the preferred slot is not granted? — refusals without a reason cost trust — evidence: two refusal messages in plain words.
12. Which decisions need human approval or takeover? — safety, penalties and disputes carry risk — evidence: a list with the trigger for each.
PROVE
13. How will you prove the system did not double-book capacity? — the business trusts allocation only with evidence — evidence: a concurrency test and its result.

## How work is judged
Measures: time from first message to usable outcome (turns, elapsed time per scenario) · share resolved without manual takeover · conflicting or duplicate allocations (integrity test result) · options later found infeasible (re-check each shown option at confirmation) · no-slot escalations handled correctly (completeness of hand-off record) · average driver waiting after rescheduling (gate-in to dock-in in scenario run) · warehouse slot utilisation (slots used vs open in the window) · priority-policy violations (check each decision against stated policy) · driver clarification turns (questions per resolved case).
Rubric: Framing and data audit (separates facts/estimates/assumptions; finds data issues and proves each; says what the snapshot cannot tell) · Conversation design (asks for missing facts, keeps context, states status without overpromising) · Capacity integrity (code not a prompt decides feasibility and commitment; competing requests cannot double-book; explicit state model) · Failure and escalation (no-slot cases, stale options, duplicates; hands a human a complete record) · Decision defence (trade-offs stated openly, every claim backed by evidence, readout works for a non-technical operations lead).

## Boundaries
The agent never decides alone: whether two drivers can be promised the same capacity; whether a vehicle fits a dock; how scarce capacity is ranked when rules conflict; whether a booking committed in the system of record.
A person approves or takes over: driver safety decisions; penalties, compensation and customer commitments; cases with no feasible slot; contradictory data, regulated loads and emergencies.
Out of scope: national transport-network optimisation; carrier selection and freight-rate talks; autonomous driver-safety decisions; customs, hazardous-material and legal workflows; commercial penalty approval.
Not supplied: a finished allocation algorithm, tool list or orchestration graph, slot-hold model, final priority policy, or table of correct answers. You design these.

## Optional scheduling tool
Agent handles one driver; the scheduling tool looks at one facility and all its trucks. Called as a controlled tool; reads structured data only, never free text; returns a proposed sequence or ranked options.
Mapping: truck/shipment = job · dock door = machine · latest ETA = release time · gate-in = available now · unload duration = processing time · appointment = promised window/due time · truck already unloading = fixed task · priority = weight on waiting or lateness.
Start with a simple dispatch rule and a transparent score; move to constraint programming only if you can explain why. Objective in plain words: less waiting, fewer missed appointments, fewer changes to a schedule already told to a driver. Show an early truck, a late truck and a truck in progress sharing one facility.

## Further reading (offline summaries only; network is off)
Anthropic "Building effective agents" (workflows vs agents, start simple) · SQLite partial indexes · OR-Tools CP-SAT job shop · ATRI detention research (context only).
