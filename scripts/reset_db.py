#!/usr/bin/env python3
"""Replace the runtime database with a migrated copy of the supplied snapshot.

Stop any service using the runtime database before running this destructive reset.
"""
import shutil
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from setuhaul.db.migrate import migrate

SOURCE = ROOT / "data/source/setuhaul_freight_operations.db"
TARGET = ROOT / "data/runtime/setuhaul.db"


def main() -> None:
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    # A live SQLite connection can keep sidecars open; never reset a running service.
    for suffix in ("-wal", "-shm"):
        if Path(str(TARGET) + suffix).exists():
            raise RuntimeError("runtime database sidecars exist; stop the service and checkpoint it before reset")
    temp = TARGET.with_name("setuhaul.reset.db")
    try:
        shutil.copyfile(SOURCE, temp)
        db = sqlite3.connect(temp)
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA busy_timeout=5000")
            if db.execute("PRAGMA journal_mode=WAL").fetchone()[0].lower() != "wal":
                raise RuntimeError("could not enable WAL")
            migrate(db)
            if db.execute("PRAGMA foreign_key_check").fetchone():
                raise RuntimeError("foreign key check failed")
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            db.close()
        temp.replace(TARGET)
    finally:
        temp.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
    print(f"Reset {TARGET.relative_to(ROOT)}")
