# Driver exception service: one-page readout

For the head of operations and Jaipur warehouse planner · 29 November 2026 · Live: https://setuhaul-logistics.vercel.app

**What it does.** A driver reports a delay in chat. The service finds the right shipment, asks only for missing facts (never guesses AM or PM), checks the dock schedule and offers safe times. It says plainly whether a time is only an option, a request waiting for the warehouse, or a confirmed booking. Coordinators see the dock day, approvals and hand-offs with all facts attached.

## Policy

- **Showing times reserves nothing.** A pick is checked again, held for 5 minutes and booked in one step. If someone else got it first, the driver is told and offered fresh times. A repeated message never makes a second booking.
- **Priority** is CRITICAL > HIGH > NORMAL > LOW. While a higher-priority load is choosing, a lower-priority driver sees free slots first and the contested ones last, marked. Nobody loses a confirmed, held or in-progress slot, and the first confirmation wins. Arriving early does not jump the queue.
- **A person approves** starts after 21:00 at Jaipur, reefer or heavy-dock changes, CRITICAL loads, and contradictory facts (for example "I'm at the gate" with no gate record). Requests expire after 15 minutes if unanswered.
- **A person takes over** when no safe slot exists, site rules are missing (Gurugram), the driver asks for a person or to cancel, details stay unclear after three tries, or the driver raises penalties, compensation, damage or hazardous loads. Safety reports (accident, injury, unsafe truck) stop booking at once: the driver is told to call 112 and the case goes to the top of the queue.

## Results on the sample run

- 8 scenarios, 11 driver conversations.
- 5 of 11 were booked with no human step; both no-slot hand-offs were complete.
- 0 double or conflicting bookings.
- All 7 committed picks passed the check at the moment of booking.
- Race test: 2,000 competing attempts, 200 bookings, 0 double bookings, on both SQLite and Postgres.
- Gate-to-dock wait is **simulated**: 168 minutes on average for the 4 rebooked trucks, because the earliest free docks were in the early afternoon.

## Limits and risks

- Sample data only: 2 facilities, 9 docks, 21 shipments, against a target of 6 sites, 32 docks and 280–360 loads a day. The demo clock is fixed at 4 August 2026, and there is no live GPS.
- Safety and out-of-scope detection is word-based. It leans towards a person, but coordinators should still watch the queue.
- Not built yet:
  - coordinator response tracking and re-alerts
  - 10-minute deadlines for reefer and CRITICAL loads
  - automatic data deletion
  - connection between the scheduling tool and chat
- Google Gemini helps read messages. It sees masked text only, never decides bookings, and the rules take over if it fails.
- Before live use:
  - proper sign-in (the demo uses simple access tokens)
  - monitoring
  - load testing at real volume
  - dock rules confirmed by each warehouse
  - legal review of data retention under India's DPDP Act

Details: [decision register](02_decision_register.md) · [scenario metrics](04_scenario_run/metrics.md) · [integrity proof](05_integrity_proof.md) · [security review](../docs/security_review.md)
