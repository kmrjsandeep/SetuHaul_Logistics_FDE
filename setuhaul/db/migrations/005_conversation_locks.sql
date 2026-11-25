-- Per-conversation turn lock with a fencing token. Only one message at a time may change a conversation (and any
-- conversation merged into it). A worker whose lock was taken over after its lease expired cannot write.
CREATE TABLE conversation_locks (
    conversation_id TEXT PRIMARY KEY REFERENCES conversations(conversation_id),
    token TEXT NOT NULL,
    lease_until REAL NOT NULL
);
-- Which claim owns a turn row, so a stale worker cannot delete or finish a newer claim's row.
ALTER TABLE conversation_turns ADD COLUMN claim_token TEXT;
-- A message id is unique per driver: the same id on another thread is a retry of the same message.
CREATE INDEX ix_conversation_turns_driver_message ON conversation_turns(driver_id, message_key);
