-- Postgres only (hand-written, not generated). SQLite gives every row an insertion-ordered rowid, and the
-- service orders booking events and conversation turns by it. Postgres has no rowid, so these tables get an
-- explicit, ever-increasing column with the same name and meaning.
ALTER TABLE booking_events ADD COLUMN rowid BIGSERIAL;
ALTER TABLE conversation_turns ADD COLUMN rowid BIGSERIAL;
ALTER TABLE driver_notices ADD COLUMN rowid BIGSERIAL;
