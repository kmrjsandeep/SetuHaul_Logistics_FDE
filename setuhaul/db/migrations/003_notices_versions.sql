-- U04 review fixes.
-- 1) Option-set versions are recorded per search, even when the search found nothing, so an older set
--    can never be picked after a newer (possibly empty) search.
CREATE TABLE option_set_versions (
    shipment_id TEXT NOT NULL REFERENCES shipments(shipment_id),
    option_version INTEGER NOT NULL CHECK (option_version > 0),
    option_count INTEGER NOT NULL CHECK (option_count >= 0),
    created_at TEXT NOT NULL,
    PRIMARY KEY (shipment_id, option_version)
);
INSERT INTO option_set_versions(shipment_id, option_version, option_count, created_at)
    SELECT shipment_id, option_version, COUNT(*), MIN(created_at) FROM booking_options GROUP BY shipment_id, option_version;
-- 2) Driver notices are written in the same transaction as the expiry they describe, so they cannot be
--    lost; a sweeper delivers them and retries until delivery succeeds.
CREATE TABLE driver_notices (
    notice_id TEXT PRIMARY KEY,
    shipment_id TEXT NOT NULL REFERENCES shipments(shipment_id),
    driver_id TEXT NOT NULL REFERENCES drivers(driver_id),
    status TEXT NOT NULL,
    hold_id TEXT REFERENCES slot_holds(hold_id),
    appointment_id TEXT REFERENCES appointments(appointment_id),
    message TEXT NOT NULL,
    fresh_options_json TEXT,
    created_at TEXT NOT NULL,
    delivered_at TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT
);
CREATE INDEX ix_driver_notices_undelivered ON driver_notices(created_at) WHERE delivered_at IS NULL;
