SELECT (SELECT count(*) FROM facilities) facilities, (SELECT count(*) FROM docks) docks, (SELECT count(*) FROM shipments) shipments, (SELECT count(*) FROM appointment_slots) slots;
