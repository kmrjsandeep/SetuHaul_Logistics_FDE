-- Driver conversation workflow.
-- 1) One conversation per chat thread.
CREATE UNIQUE INDEX ux_conversations_thread ON conversations(thread_id);
-- 2) Every processed driver message. (conversation, message key) is processed once; a repeat returns the
--    stored reply. text_hash lets a retry that arrives on a second thread be recognised as the same message.
CREATE TABLE conversation_turns (
    conversation_id TEXT NOT NULL REFERENCES conversations(conversation_id),
    message_key TEXT NOT NULL,
    driver_id TEXT NOT NULL REFERENCES drivers(driver_id),
    text_hash TEXT NOT NULL,
    received_at TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('PROCESSING','DONE')),
    reply_json TEXT,
    duplicate_of TEXT,
    lease_until REAL NOT NULL,
    PRIMARY KEY (conversation_id, message_key),
    CHECK ((status = 'DONE') = (reply_json IS NOT NULL))
);
CREATE INDEX ix_conversation_turns_driver_text ON conversation_turns(driver_id, text_hash, received_at);
-- 3) Hand-off records carry a response deadline and the complete record a coordinator reads.
ALTER TABLE escalations ADD COLUMN reason_code TEXT;
ALTER TABLE escalations ADD COLUMN sla_due_at TEXT;
ALTER TABLE escalations ADD COLUMN handoff_json TEXT;
-- At most one open hand-off per conversation, so a retried message never opens a second one.
CREATE UNIQUE INDEX ux_open_escalation_conversation ON escalations(conversation_id) WHERE status = 'OPEN';
