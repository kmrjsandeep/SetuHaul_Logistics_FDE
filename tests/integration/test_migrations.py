"""Verify migration history, constraints and rollback against the real snapshot."""
import sqlite3
import tempfile
import unittest
from pathlib import Path
import shutil

from setuhaul.db.migrate import migrate

ROOT = Path(__file__).resolve().parents[2]


class MigrationTest(unittest.TestCase):
    def setUp(self):
        (ROOT / "data/runtime").mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / "data/runtime")
        path = Path(self.temp.name) / "test.db"
        shutil.copyfile(ROOT / "data/source/setuhaul_freight_operations.db", path)
        self.db = sqlite3.connect(path)
        self.db.execute("PRAGMA foreign_keys=ON")

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def test_repeat_and_append_only(self):
        migrate(self.db)
        migrate(self.db)
        # Repeating migrate must not re-apply: exactly one row per migration file.
        expected = len(list((ROOT / "setuhaul/db/migrations").glob("*.sql")))
        self.assertEqual(self.db.execute("SELECT count(*) FROM schema_migrations").fetchone()[0], expected)
        self.db.execute("INSERT INTO booking_events(event_id, shipment_id, to_state, actor, occurred_at, reason) VALUES ('e', 'SHP1001', 'COMPLETED', 'test', '2026-08-04', 'test')")
        for sql in ("UPDATE booking_events SET reason='changed'", "DELETE FROM booking_events"):
            with self.assertRaises(sqlite3.IntegrityError):
                self.db.execute(sql)
        self.db.rollback()
        self.assertEqual(self.db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_bad_migration_rolls_back(self):
        directory = Path(self.temp.name) / "migrations"
        directory.mkdir()
        (directory / "001_bad.sql").write_text("CREATE TABLE trial (id INTEGER);\nINVALID SQL;\n")
        with self.assertRaises(sqlite3.OperationalError):
            migrate(self.db, directory)
        self.assertIsNone(self.db.execute("SELECT name FROM sqlite_master WHERE name='trial'").fetchone())

    def test_changed_history_rejected(self):
        directory = Path(self.temp.name) / "migrations"
        directory.mkdir()
        migration = directory / "001_first.sql"
        migration.write_text("CREATE TABLE trial (id INTEGER);\n")
        migrate(self.db, directory)
        migration.write_text("CREATE TABLE trial (id TEXT);\n")
        with self.assertRaises(ValueError):
            migrate(self.db, directory)
