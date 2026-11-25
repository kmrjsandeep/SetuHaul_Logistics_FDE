CREATE TABLE slot_holds (
    hold_id TEXT PRIMARY KEY,
    slot_id TEXT NOT NULL REFERENCES appointment_slots(slot_id),
    shipment_id TEXT NOT NULL REFERENCES shipments(shipment_id),
    driver_id TEXT NOT NULL REFERENCES drivers(driver_id),
    state TEXT NOT NULL CHECK (state IN ('HELD','RELEASED','EXPIRED','CONVERTED')),
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    option_version TEXT NOT NULL,
    appointment_id TEXT REFERENCES appointments(appointment_id),
    CHECK ((state = 'CONVERTED') = (appointment_id IS NOT NULL))
);
CREATE UNIQUE INDEX ux_live_hold_slot ON slot_holds(slot_id) WHERE state = 'HELD';
CREATE UNIQUE INDEX ux_live_hold_shipment ON slot_holds(shipment_id) WHERE state = 'HELD';
CREATE TABLE idempotency_keys (
    scope TEXT NOT NULL, key TEXT NOT NULL, request_hash TEXT NOT NULL,
    response_json TEXT NOT NULL, created_at TEXT NOT NULL,
    PRIMARY KEY (scope, key)
);
CREATE TABLE booking_events (
    event_id TEXT PRIMARY KEY, shipment_id TEXT NOT NULL REFERENCES shipments(shipment_id),
    slot_id TEXT REFERENCES appointment_slots(slot_id),
    hold_id TEXT REFERENCES slot_holds(hold_id),
    appointment_id TEXT REFERENCES appointments(appointment_id),
    from_state TEXT, to_state TEXT NOT NULL, actor TEXT NOT NULL,
    occurred_at TEXT NOT NULL, reason TEXT NOT NULL
);
CREATE TRIGGER booking_events_no_update BEFORE UPDATE ON booking_events BEGIN
    SELECT RAISE(ABORT, 'booking events are append-only');
END;
CREATE TRIGGER booking_events_no_delete BEFORE DELETE ON booking_events BEGIN
    SELECT RAISE(ABORT, 'booking events are append-only');
END;
CREATE TABLE conversations (
    conversation_id TEXT PRIMARY KEY, driver_id TEXT NOT NULL REFERENCES drivers(driver_id),
    shipment_id TEXT REFERENCES shipments(shipment_id),
    thread_id TEXT REFERENCES chat_threads(thread_id), created_at TEXT NOT NULL
);
CREATE TABLE conversation_state (
    conversation_id TEXT PRIMARY KEY REFERENCES conversations(conversation_id),
    state_json TEXT NOT NULL, option_version TEXT, updated_at TEXT NOT NULL
);
CREATE TABLE escalations (
    escalation_id TEXT PRIMARY KEY, conversation_id TEXT REFERENCES conversations(conversation_id),
    driver_id TEXT NOT NULL REFERENCES drivers(driver_id), shipment_id TEXT REFERENCES shipments(shipment_id),
    facts_json TEXT NOT NULL, attempts_json TEXT NOT NULL, reason TEXT NOT NULL,
    suggested_actions TEXT NOT NULL, status TEXT NOT NULL CHECK (status IN ('OPEN','RESOLVED')),
    created_at TEXT NOT NULL
);
CREATE TABLE pending_confirmations (
    appointment_id TEXT PRIMARY KEY REFERENCES appointments(appointment_id),
    requested_at TEXT NOT NULL, expires_at TEXT NOT NULL, reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'PENDING'
        CHECK (status IN ('PENDING','APPROVED','REJECTED','EXPIRED','CANCELLED')),
    decided_by TEXT, decided_at TEXT
);
CREATE INDEX ix_pending_open_expiry ON pending_confirmations(expires_at) WHERE status = 'PENDING';
CREATE INDEX ix_hold_live_expiry ON slot_holds(expires_at) WHERE state = 'HELD';
