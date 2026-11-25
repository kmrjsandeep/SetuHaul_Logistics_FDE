"""reset_db.py builds a migrated runtime copy, can run twice, and leaves data/source untouched."""
import hashlib
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def source_checksums():
    lines = (ROOT / "docs/source_checksums.txt").read_text().split("\n")
    return {path: digest for digest, path in (l.split("  ", 1) for l in lines if l.strip())}


def test_reset_twice_and_source_unchanged():
    for _ in range(2):
        subprocess.run([sys.executable, "scripts/reset_db.py"], cwd=ROOT, check=True, capture_output=True)
    db = sqlite3.connect(ROOT / "data/runtime/setuhaul.db")
    try:
        assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert [r[0] for r in db.execute("SELECT version FROM schema_migrations")] == sorted(
            p.name[:3] for p in (ROOT / "setuhaul/db/migrations").glob("*.sql"))
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"slot_holds", "idempotency_keys", "booking_events", "conversations",
                "conversation_state", "escalations", "pending_confirmations",
                "booking_options", "slot_hold_options", "option_set_versions", "driver_notices"} <= tables
        assert db.execute("SELECT count(*) FROM shipments").fetchone()[0] == 21
    finally:
        db.close()
    for path, digest in source_checksums().items():
        assert hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == digest, path
