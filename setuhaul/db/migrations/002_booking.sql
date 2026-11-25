-- Booking layer (U04). Options shown to a driver are recorded (they reserve nothing) so a pick can be
-- re-validated against the exact facts and option-set version it was offered with.
CREATE TABLE booking_options (
    option_id TEXT PRIMARY KEY,
    option_version INTEGER NOT NULL CHECK (option_version > 0),
    shipment_id TEXT NOT NULL REFERENCES shipments(shipment_id),
    driver_id TEXT NOT NULL REFERENCES drivers(driver_id),
    slot_id TEXT NOT NULL REFERENCES appointment_slots(slot_id),
    slot_ids_json TEXT NOT NULL,
    start_ts TEXT NOT NULL,
    finish_ts TEXT NOT NULL,
    needs_human_approval INTEGER NOT NULL CHECK (needs_human_approval IN (0,1)),
    review_reasons_json TEXT NOT NULL,
    earliest_arrival_ts TEXT NOT NULL,
    latest_finish_ts TEXT,
    preferences_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX ix_booking_options_shipment_version ON booking_options(shipment_id, option_version);
-- Which recorded option a hold was taken from (separate table: slot_holds keeps its original shape).
CREATE TABLE slot_hold_options (
    hold_id TEXT PRIMARY KEY REFERENCES slot_holds(hold_id),
    option_id TEXT NOT NULL REFERENCES booking_options(option_id)
);
ALTER TABLE booking_events ADD COLUMN before_json TEXT;
ALTER TABLE booking_events ADD COLUMN after_json TEXT;
ALTER TABLE booking_events ADD COLUMN idempotency_key TEXT;
CREATE INDEX ix_booking_events_shipment_time ON booking_events(shipment_id, occurred_at);
