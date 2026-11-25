"""Open a writer connection with the settings every booking transaction relies on.

Production runs on Postgres (set ``DATABASE_URL``); local development and the main test suite can run
on SQLite with the same code. Both backends give callers the same contract: autocommit outside an
explicit ``BEGIN IMMEDIATE``, one writer at a time inside it, and partial unique indexes as the last
line of defence against double booking.
"""
import os
import sqlite3
from pathlib import Path

from setuhaul.config import BUSY_TIMEOUT_MS, RUNTIME_DB
from setuhaul.db.pg import PgConnection, is_postgres_url


def database_url() -> str | None:
    url = os.environ.get("DATABASE_URL") or os.environ.get("POSTGRES_URL")
    return url if is_postgres_url(url) else None


def connect(path: str | Path | None = None):
    """Postgres when given a postgres URL, or when no path is given and DATABASE_URL is set.

    Otherwise SQLite in autocommit mode (``isolation_level=None``) so callers issue ``BEGIN IMMEDIATE``
    themselves. WAL lets readers continue while one writer commits; the busy timeout makes a second
    writer wait instead of failing at once.
    """
    if is_postgres_url(path):
        return PgConnection(path)
    if path is None or (Path(path) == RUNTIME_DB and database_url()):
        url = database_url()
        if url:
            return PgConnection(url)
        path = RUNTIME_DB
    db = sqlite3.connect(str(path), timeout=BUSY_TIMEOUT_MS / 1000, isolation_level=None)
    db.execute("PRAGMA foreign_keys=ON")
    db.execute(f"PRAGMA busy_timeout={int(BUSY_TIMEOUT_MS)}")
    mode = db.execute("PRAGMA journal_mode=WAL").fetchone()[0].lower()
    if mode not in ("wal", "memory"):
        db.close()
        raise RuntimeError(f"could not enable WAL (got {mode})")
    return db
