# Feasibility check on three shipments

Run against an in-memory copy of the supplied snapshot with migration 001, on 4 August 2026. The clock was fixed at 09:00 India time; arrival times below were supplied to the check. No driver deadline or extra check-in buffer was supplied. These are offers from the snapshot, not reservations. They must be checked again when a driver selects and confirms an option.

| Shipment | Arrival | Result | Evidence |
| --- | --- | --- | --- |
| SHP1006 | 11:20 | 36 options, 43 rejected | First is D2, 12:00–12:45. The D3 breakdown, existing appointments and unfinished work rule out other slots. |
| SHP1015 | 18:30 | No options, 79 rejected | The refrigerated dock has maintenance from 18:00 to 22:00. Other docks do not meet the refrigeration requirement. A coordinator must handle this case. |
| SHP1016 | 12:00 | 6 options, 73 rejected | First is heavy dock D6, 12:30–14:00. A dock change needs human approval. Other docks cannot take this load. |

Every rejected slot has one or more coded reasons. The count includes slots before arrival and at incompatible docks. An option can cover multiple consecutive slots on the same dock: standard slots in the seed are one hour, while the heavy dock has 90-minute windows. The full unload interval must be covered and each covered slot must be free. The reservation workflow must protect all covered slots and overlapping intervals; that workflow is not implemented here.

The check treats an unfinished overrun as protected until completion is recorded. A capacity reduction is treated as unavailable because the event does not say how much capacity remains. A driver who arrives earlier than the permitted check-in time is assumed to wait outside, then check in at the earliest permitted time. Sandeep approved outside waiting on 24 November 2026. The optional check-in buffer can be supplied by the caller or by a CHECKIN_BUFFER_MIN facility rule, whichever is greater. No such rule is in the seed.

Gurugram has no seeded early check-in limit, heavy threshold, reefer rule, or last-new-start rule. The check rejects its slots with missing-rule codes rather than guessing. Facility hours come from facilities; timing and compatibility policies come from effective facility rules. Request ordering by priority is available to a caller, but no allocation, hold, booking, or recheck transaction is implemented by this layer. A caller supplying a database connection must provide a consistent read transaction; the default opens a read-only snapshot.
