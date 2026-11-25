WITH events AS (
  SELECT 'shipments.actual_departure_ts' AS source, actual_departure_ts AS ts FROM shipments WHERE actual_departure_ts IS NOT NULL
  UNION ALL SELECT 'shipments.created_at' AS source, created_at AS ts FROM shipments WHERE created_at IS NOT NULL
  UNION ALL SELECT 'shipments.updated_at' AS source, updated_at AS ts FROM shipments WHERE updated_at IS NOT NULL
  UNION ALL SELECT 'appointments.booked_at' AS source, booked_at AS ts FROM appointments WHERE booked_at IS NOT NULL
  UNION ALL SELECT 'appointments.confirmed_at' AS source, confirmed_at AS ts FROM appointments WHERE confirmed_at IS NOT NULL
  UNION ALL SELECT 'appointments.cancelled_at' AS source, cancelled_at AS ts FROM appointments WHERE cancelled_at IS NOT NULL
  UNION ALL SELECT 'appointments.updated_at' AS source, updated_at AS ts FROM appointments WHERE updated_at IS NOT NULL
  UNION ALL SELECT 'appointment_slots.created_at' AS source, created_at AS ts FROM appointment_slots WHERE created_at IS NOT NULL
  UNION ALL SELECT 'dock_status_events.created_at' AS source, created_at AS ts FROM dock_status_events WHERE created_at IS NOT NULL
  UNION ALL SELECT 'facility_checkins.gate_in_ts' AS source, gate_in_ts AS ts FROM facility_checkins WHERE gate_in_ts IS NOT NULL
  UNION ALL SELECT 'facility_checkins.yard_queue_enter_ts' AS source, yard_queue_enter_ts AS ts FROM facility_checkins WHERE yard_queue_enter_ts IS NOT NULL
  UNION ALL SELECT 'facility_checkins.dock_in_ts' AS source, dock_in_ts AS ts FROM facility_checkins WHERE dock_in_ts IS NOT NULL
  UNION ALL SELECT 'facility_checkins.unload_start_ts' AS source, unload_start_ts AS ts FROM facility_checkins WHERE unload_start_ts IS NOT NULL
  UNION ALL SELECT 'facility_checkins.unload_end_ts' AS source, unload_end_ts AS ts FROM facility_checkins WHERE unload_end_ts IS NOT NULL
  UNION ALL SELECT 'facility_checkins.gate_out_ts' AS source, gate_out_ts AS ts FROM facility_checkins WHERE gate_out_ts IS NOT NULL
  UNION ALL SELECT 'facility_checkins.updated_at' AS source, updated_at AS ts FROM facility_checkins WHERE updated_at IS NOT NULL
  UNION ALL SELECT 'chat_threads.opened_at' AS source, opened_at AS ts FROM chat_threads WHERE opened_at IS NOT NULL
  UNION ALL SELECT 'chat_threads.closed_at' AS source, closed_at AS ts FROM chat_threads WHERE closed_at IS NOT NULL
  UNION ALL SELECT 'chat_messages.message_ts' AS source, message_ts AS ts FROM chat_messages WHERE message_ts IS NOT NULL
  UNION ALL SELECT 'driver_exceptions.reported_at' AS source, reported_at AS ts FROM driver_exceptions WHERE reported_at IS NOT NULL
  UNION ALL SELECT 'eta_updates.created_at' AS source, created_at AS ts FROM eta_updates WHERE created_at IS NOT NULL
  UNION ALL SELECT 'operational_messages.sent_at' AS source, sent_at AS ts FROM operational_messages WHERE sent_at IS NOT NULL
) SELECT source,ts FROM events WHERE julianday(ts) IS NULL OR length(ts)<>25 OR substr(ts,20,6)<>'+05:30' ORDER BY source,ts;
