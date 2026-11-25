CREATE TABLE escalation_resolutions (
    escalation_id TEXT PRIMARY KEY REFERENCES escalations(escalation_id),
    coordinator_id TEXT NOT NULL,
    reason TEXT NOT NULL,
    resolved_at TEXT NOT NULL,
    idempotency_key TEXT NOT NULL
);
CREATE TRIGGER escalation_resolutions_no_update BEFORE UPDATE ON escalation_resolutions
BEGIN SELECT RAISE(ABORT, 'resolution records are append-only'); END;
CREATE TRIGGER escalation_resolutions_no_delete BEFORE DELETE ON escalation_resolutions
BEGIN SELECT RAISE(ABORT, 'resolution records are append-only'); END;
CREATE TABLE api_message_keys (
    driver_id TEXT NOT NULL REFERENCES drivers(driver_id),
    idempotency_key TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    PRIMARY KEY (driver_id, idempotency_key)
);
