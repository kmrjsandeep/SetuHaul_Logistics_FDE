# Booking integrity: test evidence

The booking and message-handler checks below passed. They exercise real processes sharing one SQLite file, but cannot prove every possible timing is safe. The HTTP message API is still a stub, so the spike measures the conversation handler directly, not an end-to-end network request.

## Results on Postgres (production database)

On 25 November 2026 the same race ran on a real Postgres 16 server: ten separate processes, each with its own database connection, were released together to hold and confirm the same slot, in 200 independent rounds with randomly varied timing. Every round produced exactly one confirmed booking; all 1,800 losing attempts were refused cleanly and offered fresh options. After every round an invariant query found no slot with two active bookings, no shipment with two current bookings, and no new overlapping dock use or booking without an audit event. The 2,000 attempts took 74.5 seconds. The test is `tests/concurrency/test_pg_race.py`; the same booking, conversation and API test suites also pass on Postgres (`SETUHAUL_TEST_PG=... scripts/test.sh`).

How Postgres keeps the guarantee: each booking change is one transaction that first takes a transaction-scoped advisory lock (so changes run one at a time, as on SQLite), re-checks capacity inside the transaction, and relies on the partial unique indexes from the supplied schema to refuse a second active booking even if a check were ever wrong.

## Results on SQLite (local development database)

On 25 November 2026, ten separate processes competed to hold and confirm the same slot in 200 independent rounds. Timing was randomly varied. Each round produced exactly one confirmed booking and nine refusals with fresh options: 200 winners and 1,800 refusals in 2,000 attempts. The race and checks took 57.59 seconds on this machine. Each round used a fresh copy of the same starting database; the ten processes shared that copy within the round. The checker below found zero violations after each of the 200 rounds.

Two processes each held a different slot and then tried to pick the other's slot before confirming. Both second picks were refused because each driver already had a hold; both original picks confirmed. Two 90-minute heavy loads competed for adjacent one-hour starts in a synthetic slot grid. Exactly one was accepted, because the unloading intervals overlap. Both cases passed the checker.

At the five-minute expiry, two confirmation processes both received an expiry response, no appointment was made, and one expiry event was recorded. A separate controlled test recorded a dock breakdown after a hold and before confirmation; confirmation refused the slot, offered fresh options and released the hold. This tests that ordering, not every possible timing. Two processes confirming the same hold with the same request key received the same result and created one appointment and one confirmation event. These checks also passed the checker.

A deliberately unsafe test uses a separate test-only table without a transaction spanning the availability check and insert, or a uniqueness constraint. Both processes read an empty slot before either writes; both then book it. This produces two bookings and illustrates the failure the protected path is designed to prevent.

## Message spike

One compressed run sent 35 separate driver messages to the conversation handler from five processes sharing one database. The messages represented 30 simulated minutes, with 18 shipments at Jaipur and 17 at Gurugram. They all reported a one-hour delay and received a request for more information. The local rules handler was used; no outside service was called. All 35 replies were recorded, and the invariant checker returned zero violations after the run.

The run took 0.173 seconds from release of the workers to the last response, or 202.48 messages per second. The 95th-percentile handler processing time was 42.43 milliseconds (the 34th fastest of 35). These measurements include database work and process contention; individual times begin when a worker takes a message, so they exclude time waiting in the test queue. The compressed run is a stress measurement, not a prediction of live response time. It does not test the unfinished HTTP API or the full booking conversation.

## What the checker counts

The query checks overlaps on the same dock, multiple current appointments or multiple live holds for one shipment, and new active bookings or live holds without an event. It compares every new occupancy with other new occupancy and with the original snapshot. A shipment may temporarily have its old appointment and a hold while it is being moved, so that pair is excluded. A converted hold is not counted separately from its appointment. A hold is live only before its expiry, using the simulated time supplied to the query. Each appointment occupies the longer of its slot and expected unloading time.

The original snapshot has two overlapping appointment pairs and 14 active appointments with no recorded booking event. Those original-only pairs and missing historical events are excluded from the new-work count; they are not repaired or presented as zero. The query uses a temporary table containing the original appointment IDs, captured before each test round. Its result after every one of the 200 races was zero for each of the three counts.

```sql
-- :now is the simulated time. baseline_appointments contains the original snapshot IDs.
WITH occupancy AS (
  SELECT 'A:' || a.appointment_id AS id, a.shipment_id, a.is_current, s.slot_id, s.dock_id,
         julianday(s.slot_start_ts) AS start_time,
         max(julianday(s.slot_end_ts), julianday(s.slot_start_ts) + sh.expected_unload_min / 1440.0) AS finish_time,
         NOT EXISTS (SELECT 1 FROM baseline_appointments b WHERE b.id=a.appointment_id) AS new_row,
         a.appointment_id AS appointment_id, NULL AS hold_id
  FROM appointments a JOIN appointment_slots s ON s.slot_id=a.slot_id
  JOIN shipments sh ON sh.shipment_id=a.shipment_id
  WHERE a.appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED','IN_PROGRESS')
  UNION ALL
  SELECT 'H:' || h.hold_id, h.shipment_id, 1, s.slot_id, s.dock_id,
         julianday(s.slot_start_ts), max(julianday(s.slot_end_ts), julianday(s.slot_start_ts) + sh.expected_unload_min / 1440.0),
         1, NULL, h.hold_id
  FROM slot_holds h JOIN appointment_slots s ON s.slot_id=h.slot_id
  JOIN shipments sh ON sh.shipment_id=h.shipment_id
  WHERE h.state='HELD' AND julianday(h.expires_at)>julianday(:now)
)
SELECT 'overlapping_dock_pairs', count(*) FROM occupancy a JOIN occupancy b
 ON a.id < b.id AND a.dock_id=b.dock_id AND a.start_time < b.finish_time AND b.start_time < a.finish_time
 WHERE (a.new_row OR b.new_row) AND NOT (a.shipment_id=b.shipment_id AND (a.hold_id IS NOT NULL OR b.hold_id IS NOT NULL))
UNION ALL
SELECT 'duplicate_current_shipments', count(*) FROM occupancy a JOIN occupancy b
 ON a.id < b.id AND a.shipment_id=b.shipment_id AND a.is_current=1 AND b.is_current=1
 WHERE (a.new_row OR b.new_row) AND ((a.hold_id IS NULL AND b.hold_id IS NULL) OR (a.hold_id IS NOT NULL AND b.hold_id IS NOT NULL))
UNION ALL
SELECT 'new_occupancy_without_event', count(*) FROM occupancy o WHERE o.new_row AND NOT EXISTS
 (SELECT 1 FROM booking_events e WHERE (o.appointment_id IS NOT NULL AND e.appointment_id=o.appointment_id)
 OR (o.hold_id IS NOT NULL AND e.hold_id=o.hold_id));
```

## Verification

The full test suite passed: 176 tests in 60.43 seconds on 25 November 2026. The HTTP message API remains to be implemented and measured end to end.
