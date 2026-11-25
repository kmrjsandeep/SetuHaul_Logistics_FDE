# Booking states

How a dock slot moves from "shown to a driver" to "booked", who may move it, and what the driver is told.
Code: `setuhaul/booking/service.py`. Rules come from TEAM.md decisions 2–4.

## Plain summary

- Showing options reserves nothing.
- When a driver picks one, the slot is **held** for 5 minutes while every check runs again.
- If all checks pass, it is **booked** at once. Special cases wait for a person (**pending**, 15 minutes).
- If another driver got there first, or the facts changed, the driver is told plainly and gets fresh options.
- Holds and pending requests run out by themselves.
- Every change is written to an audit log that cannot be edited.

## States

| State | Takes up the slot? | Stored as |
| --- | --- | --- |
| OFFERED | No | `booking_options` row (option set with a version number) |
| HELD | Yes, 5 min | `slot_holds.state='HELD'` |
| PENDING_CONFIRMATION | Yes, 15 min | `appointments` + `pending_confirmations.status='PENDING'` |
| CONFIRMED | Yes | `appointments.appointment_status='CONFIRMED'`, `is_current=1` |
| RELEASED | No | `slot_holds.state='RELEASED'` |
| EXPIRED (hold) | No | `slot_holds.state='EXPIRED'` |
| EXPIRED (pending) | No | `pending_confirmations.status='EXPIRED'`, appointment `CANCELLED` (the supplied table has no EXPIRED value) |
| REJECTED | No | appointment `REJECTED`, `pending_confirmations.status='REJECTED'` |
| CANCELLED | No | appointment `CANCELLED`, `is_current=0`, reason kept |
| NO_SHOW | No | appointment `NO_SHOW`, `is_current=0` |
| CONVERTED (hold) | — | the hold became an appointment; `slot_holds.appointment_id` points to it |

IN_PROGRESS and COMPLETED belong to the warehouse floor and are not changed by this layer. A shipment whose
unload is in progress cannot be rebooked or cancelled here.

## Transitions, who may make them, and what the driver sees

| From → To | Operation | Allowed actor | Driver sees |
| --- | --- | --- | --- |
| — → OFFERED | `offer_options` | Driver (own shipment), coordinator | "These slots are possible; none is reserved until you pick one: 1) D1 at 17:00 …" |
| OFFERED → HELD | `hold` | Driver (own), coordinator | "Held for you: dock D1 at 17:00 until 16:35 while I re-check everything." |
| HELD → CONFIRMED | `confirm` (all checks pass) | Driver (own), coordinator | "Booked: dock D1 at 17:00. Your earlier slot at 10:00 is released." |
| HELD → PENDING_CONFIRMATION | `confirm` (special case) | Driver (own), coordinator | "Requested, not confirmed yet: dock D1 at 17:00 needs a warehouse check (critical load). You will have an answer by 16:46. Your current booking at 11:00 stays until then." |
| HELD → RELEASED | `release` | Driver (own), coordinator | "Done. The held slot is released." |
| HELD → RELEASED | `confirm` recheck failed | Service | "That slot can no longer be booked. Here are fresh options." |
| HELD → EXPIRED | clock (any transaction, `expire_holds` or `sweep`) | System | "Your held slot ran out before it was confirmed. Ask me for fresh options." |
| PENDING → CONFIRMED | `approve` (recheck passes) | Coordinator, warehouse | "Approved and booked: dock D1 at 17:00." |
| PENDING → REJECTED | `reject` | Coordinator, warehouse | "The warehouse did not approve the 17:00 slot: <reason>. Your earlier booking at 11:00 still stands." |
| PENDING → REJECTED | `approve` recheck failed | Service | "That slot can no longer be booked, so the request was not approved. Here are fresh options." |
| PENDING → EXPIRED | clock (any transaction, `expire_pending` or `sweep`) | System | "Your request for 17:00 was not approved in time, so it has lapsed. Your earlier booking at 11:00 still stands. Ask me for fresh options, or a coordinator will help." |
| PENDING → CANCELLED | `cancel` | Driver (own), coordinator | "Cancelled: your appointment at 17:00." |
| PENDING (no deadline) → PENDING with deadline | clock (any transaction or `expire_pending`) | System | Nothing new; the driver is told when it is decided or lapses. Applies only to requests already in the snapshot. |
| CONFIRMED → CANCELLED | `cancel` | Driver (own), coordinator | "Cancelled: your appointment at 10:00." |
| CONFIRMED → CANCELLED (replaced) | `confirm` / `approve` of a new slot | same as that operation | (part of the "Booked" message) |
| CONFIRMED → NO_SHOW | `mark_no_show` after `NO_SHOW_GRACE_MIN` with no gate check-in | Warehouse, coordinator, system | "Your 10:00 appointment was marked as missed because no check-in was recorded within 30 minutes. Message us for a new slot." |

Anything not in this table is refused with `ILLEGAL_TRANSITION` and a reason code (for example
`HOLD_CONVERTED`, `APPOINTMENT_COMPLETED`, `PENDING_REJECTED`, `NO_SHOW_GRACE_NOT_PASSED`, `CHECKED_IN`).

## Refusals the driver may see

| Result | When | Driver sees |
| --- | --- | --- |
| TAKEN | The database's unique index refused the write (someone committed first) | "Sorry, another driver got that slot first. Here are fresh options." |
| STALE_OPTION | A newer option set exists, or the recheck failed | "That slot is no longer available. Here are fresh options." |
| EXPIRED | Confirming after the 5-minute hold ran out | "Your hold ran out before it was confirmed. Here are fresh options." |
| HOLD_EXISTS | The shipment already holds a slot | "You already have a slot held. Confirm or release it first." |
| PENDING_EXISTS | The shipment already has a request waiting | "You already have a request waiting for the warehouse. Cancel it first if you want a different slot." |
| NOT_ALLOWED | Not the driver's shipment, wrong role, or unknown id | "I can't find that booking for your account." (Same text either way, so a driver can't probe other shipments.) |
| IDEMPOTENCY_CONFLICT | Same request reference reused for a different request | "This request reference was already used for something else. Please try again." |

## When a person must approve (decision 4)

`confirm` sends the booking to PENDING_CONFIRMATION, never straight to CONFIRMED, when any of these holds:

- the slot starts after the facility's last new start time (`START_AFTER_LAST_NEW_START_TIME_21:00` at Jaipur);
- the move involves a reefer or heavy dock and the dock changes, in either direction (`REEFER_OR_HEAVY_DOCK_CHANGE`);
- the load is CRITICAL (`CRITICAL_LOAD`);
- the conversation layer flagged contradictory data when asking for options (`CONTRADICTORY_DATA: …`);
- the capacity check itself flagged approval (`CAPACITY_CHECK_REQUIRES_APPROVAL`), so the two can never disagree.

While pending, the new appointment is stored with `is_current=0` and the old promise stays current and
CONFIRMED. On approval, in one transaction, the old one becomes CANCELLED/`is_current=0` ("Replaced by …")
and the new one becomes CONFIRMED/`is_current=1`. On rejection or expiry the old promise is untouched.

## Integrity rules (how it is enforced)

- **One transaction per operation.** `BEGIN IMMEDIATE` on a WAL connection with a 5 s busy timeout
  (`setuhaul/db/connection.py`). If the lock is still busy after that, `BookingBusy` is raised and nothing changed.
- **Clock first.** Each transaction first expires holds and pending requests that ran out, then decides.
  Expiry also runs from `sweep` / `run_sweeper` (a loop for a worker thread or process), so it does not wait
  for other traffic.
- **Notices are never lost.** When anything expires, a driver notice (with fresh options already worked out)
  is written to `driver_notices` in the *same transaction*, whichever operation triggered it. `sweep` hands each
  undelivered notice to a delivery function and marks it delivered only after that function returns; a failure
  is recorded (`attempts`, `last_error`) and retried on the next pass. `undelivered_notices` lists what is waiting.
  The chat/API layer supplies the delivery function; it is not wired yet.
- **Snapshot requests with no deadline.** `APT1013A` and `APT1014A` were already pending in the snapshot with no
  deadline. Sandeep decided (2026-11-24) that they get the normal 15-minute window, counted from the snapshot
  as-of time (16:30), so they lapse at 16:45. The first booking transaction adds their deadline row once, with
  an audit event. Until 16:45 their slots count as requested and a coordinator or warehouse can approve or
  reject them. Approval re-checks the slot, so an 11:00 slot that has already passed is refused with fresh
  options. On expiry the driver is told and can ask for fresh options. The 15 minutes and the 16:30 base are
  in `setuhaul/config.py`.
- **Recheck inside the transaction.** `hold`, `confirm` and `approve` re-run the S03 capacity check for the
  exact slot, with the facts recorded when the option was offered. The driver's own hold and the appointment
  being replaced are ignored for that check; everything else counts.
- **Unique indexes as last defence.** If an index refuses a second live hold or appointment, the write is
  rolled back to a savepoint *inside the same transaction* and the result is `TAKEN` with fresh options.
- **History kept.** A replaced appointment is never deleted or overwritten: it becomes CANCELLED with
  `is_current=0` and reason "Replaced by <new id>"; the new row has `replaced_appointment_id`.
- **Audit.** Every change appends to `booking_events`: actor (`DRIVER:DRV006`, `SYSTEM:clock` …), from/to
  state, time, reason, full before/after row as JSON, and the request's idempotency key. Updates and
  deletes on that table are blocked by triggers.
- **Idempotency.** Each request carries a key (8–128 safe characters). Scope is the actor, across all
  operations. The same key with the same request returns the stored first result (including a first refusal).
  The same key with a different request, including a different operation, is refused and changes nothing.
- **Release-type paths re-check but never block.** Release, cancel, reject, no-show and expiry re-run the
  capacity check inside their transaction for the slot being freed. The answer ("still feasible" or "not
  feasible: reasons - freed anyway") goes into the audit event, so unsafe or expired capacity can always be freed.
- **Option-set versions.** Every search stores a version, even one that finds nothing. Picking an option from
  an older set is refused as stale.
- **Ownership.** A driver can act only on shipments where `shipments.driver_id` is their id. Approve, reject
  and no-show are for coordinators/warehouse only.
- **Times** are stored as ISO text in +05:30 and compared as datetimes in Python.

## Known limits

- Identity is passed in as `Actor`; real authentication is not built yet (ARCHITECTURE.md).
- The sweeper loop exists (`run_sweeper`) but nothing starts it yet, and the delivery function (chat/API) is
  not connected. Until the service process starts it, expiry still happens at the start of the next booking
  transaction and notices wait in `driver_notices`.
