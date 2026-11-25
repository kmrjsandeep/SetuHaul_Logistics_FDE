SELECT name,sql FROM sqlite_master WHERE type='index' AND name IN ('ux_active_appointment_per_slot','ux_current_active_appointment_per_shipment') ORDER BY name;
