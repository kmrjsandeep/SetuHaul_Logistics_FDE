-- Active appointments consume the longer of their slot or expected unloading time.
WITH active AS (
    SELECT a.appointment_id, a.shipment_id, a.is_current, s.slot_id, s.dock_id,
           julianday(s.slot_start_ts) AS start_time,
           max(julianday(s.slot_end_ts),
               julianday(s.slot_start_ts) + sh.expected_unload_min / 1440.0) AS finish_time
    FROM appointments a
    JOIN appointment_slots s ON s.slot_id = a.slot_id
    JOIN shipments sh ON sh.shipment_id = a.shipment_id
    WHERE a.appointment_status IN ('PENDING_CONFIRMATION', 'CONFIRMED', 'IN_PROGRESS')
)
SELECT 'slots_with_multiple_active', count(*) FROM (
    SELECT slot_id FROM active GROUP BY slot_id HAVING count(*) > 1
)
UNION ALL
SELECT 'overlapping_dock_pairs', count(*) FROM active a JOIN active b
    ON a.appointment_id < b.appointment_id AND a.dock_id = b.dock_id
    AND a.start_time < b.finish_time AND b.start_time < a.finish_time
UNION ALL
SELECT 'shipments_with_multiple_current', count(*) FROM (
    SELECT shipment_id FROM active WHERE is_current = 1 GROUP BY shipment_id HAVING count(*) > 1
)
UNION ALL
SELECT 'active_bookings_without_event', count(*) FROM active a
    WHERE NOT EXISTS (SELECT 1 FROM booking_events e WHERE e.appointment_id = a.appointment_id);
