SELECT operational_message_id,shipment_id,appointment_id,delivery_status,subject FROM operational_messages WHERE delivery_status IN ('FAILED','QUEUED','SENT') ORDER BY operational_message_id;
