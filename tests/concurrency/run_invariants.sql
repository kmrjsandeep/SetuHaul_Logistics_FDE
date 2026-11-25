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
