# Driver exception service: operations readout

For the head of operations and Jaipur warehouse planner · 25 November 2026

The service helps a driver report a delay, identify the right shipment and get suitable dock times. It asks for missing details rather than guessing, checks the warehouse schedule and explains whether a time is an option, a request or a confirmed booking. Coordinators can see the dock day, requests needing approval and cases handed over with the facts, attempts and suggested next steps. The local web page and API run on one machine with the supplied sample data.

## How a booking is made

Showing times does not reserve them. Once a driver picks a time, the service checks again and holds it for five minutes while it checks and books. If another driver has taken it or the facts have changed, the driver is told and offered fresh choices. A retry using the same message ID returns the same result instead of creating another booking.

The intended order when capacity is tight is CRITICAL, HIGH, NORMAL, then LOW. The ranking tool supports this, but live chat handles drivers individually and does not yet queue competing requests in that order. Priority never removes a confirmed booking, a live hold or a truck already unloading. If two drivers choose the same time, the first completed booking wins; arriving early does not automatically win. A request that is waiting for a warehouse decision also occupies its requested capacity until it is decided or expires.

The service confirms automatically when its checks pass. A person must approve a start after Jaipur's 21:00 last new start time, a change involving a temperature-controlled or heavy dock, or a CRITICAL load. Contradictory information also requires approval, but chat does not yet flag it for that check. The request expires after 15 minutes if unanswered, releases the time and prompts a fresh offer or hand-off. The target response for a hand-off is 15 minutes, or 10 minutes for temperature-controlled and CRITICAL loads. Today all hand-offs get a 15-minute deadline; tracking a response, re-alerting overdue cases and updating the driver still need to be built.

## What still needs a person

A coordinator decides on special approvals, no-safe-slot cases, conflicting facts, safety, emergencies, regulated loads, customer commitments, compensation and penalties. The service will not make those decisions by itself, invent an available dock, or move a protected booking. It does not yet detect safety or emergency messages reliably for immediate hand-off, so a person must monitor them. The optional facility schedule is advice only; a proposed change to a pending request needs approval. At Gurugram, operating hours and dock rules are missing, so the service offers no times automatically and hands the case over.

## What the sample run showed

The scripted run covered eight scenarios and 11 driver conversations. Five of 11 conversations (45%) reached a booking without a human step; one of those bookings was later cancelled by the scripted customer. Two requests expired unanswered, two conversations had no final outcome, and two were handed to a person. Across the nine conversations that reached a booking, request or hand-off, the average scripted time was two minutes; this is not a measurement of real human response time.

All 68 displayed options passed the initial check. Of 63 checked again later, eight had become unsuitable; five were not checked again because the conversation ended. All seven selected times that became bookings or requests passed the check at selection; two picks were refused. Both hand-offs had all required information. The end-of-run check found no new overlapping dock use, duplicate current bookings or new bookings without a recorded event. The source snapshot itself contains two overlapping appointment pairs and 14 active appointments without historical booking events; these old issues were excluded from the new-work counts, not repaired.

In a separate test, ten processes competed for one time in each of 200 rounds: there were 200 winners and 1,800 refusals, with no new conflicts in the checks. This is strong evidence for those tests, not proof against every possible timing. Actual waiting from gate arrival to dock entry could not be measured: the run did not record those events for rescheduled trucks. Jaipur's sample-window use rose from 10 of 61 usable slots (16.4%) to 11 of 61 (18.0%); this is not a live utilisation forecast. The priority check found no violations in its limited checks, but did not audit priority order between different drivers.

## Before live use

- Add safety-message detection, contradictory-information checks, priority ordering across competing chats and the missing hand-off response tracking and alerts.
- Collect real unloading times and labour availability, and validate dock rules, hours and exceptions with each warehouse. The sample has two facilities, nine docks and 21 shipments; the intended operation has six facilities, 32 docks and 280–360 loads a day. Small-sample results do not establish performance at that scale.
- There is no live GPS. Arrival times come from plans or people; a confidence label describes the information available, not a guarantee. Confirm uncertain arrivals with drivers and measure actual gate and dock times.
- Move the shared system to Postgres and test its booking protections under real load. Add monitoring, alerts, operational ownership, a real clock, secure sign-in and encrypted connections and storage before shared use. Test recovery and the coordinator response process.
- The local language rules work by default. The optional Anthropic service is off; enabling it needs a hosted model key and model setting. It receives only masked message text and the answer format, not database records. Its validated reply is currently discarded, so it does not yet improve understanding. It cannot decide bookings.
- Chat and phone deletion after 90 days from shipment closure, and keeping hand-offs and booking history for 12 months with phone numbers masked, are recommended defaults for legal review against India's Digital Personal Data Protection Act. Automatic deletion is not yet built. Access controls, rate limits and dependency scanning also need work; see [security review](../docs/security_review.md).
