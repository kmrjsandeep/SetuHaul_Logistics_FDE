#!/usr/bin/env python3
"""Create the Postgres schema and load the supplied snapshot into it.

    DATABASE_URL=postgresql://... python scripts/seed_postgres.py [--reset]

Idempotent: migrations are versioned and every snapshot row is inserted with ON CONFLICT DO NOTHING,
so running it twice changes nothing. --reset drops every SetuHaul table first (destructive; never on a
database with real bookings you want to keep). The supplied SQLite file is opened read-only.
"""
import argparse
import os
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from setuhaul.db.migrate import MIGRATIONS_PG, migrate_pg
from setuhaul.db.pg import PgConnection

SOURCE_DB = ROOT / "data/source/setuhaul_freight_operations.db"


def seed(url: str, reset: bool = False) -> dict:
    db = PgConnection(url)
    try:
        if reset:
            db.execute_script("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
        migrate_pg(db)
        order = (MIGRATIONS_PG / "table_order.txt").read_text().split()
        src = sqlite3.connect(f"{SOURCE_DB.as_uri()}?mode=ro", uri=True)
        counts = {}
        db.execute("BEGIN IMMEDIATE")
        try:
            for table in order:
                cur = src.execute(f'SELECT * FROM "{table}"')
                cols = [c[0] for c in cur.description]
                sql = (f'INSERT INTO "{table}" ({", ".join(cols)}) VALUES ({", ".join("?" * len(cols))}) '
                       "ON CONFLICT DO NOTHING")
                rows = cur.fetchall()
                for row in rows:
                    db.execute(sql, row)
                counts[table] = len(rows)
            db.commit()
        except BaseException:
            db.rollback()
            raise
        return counts
    finally:
        db.close()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset", action="store_true")
    args = parser.parse_args()
    url = os.environ.get("DATABASE_URL_UNPOOLED") or os.environ.get("DATABASE_URL")
    if not url:
        raise SystemExit("Set DATABASE_URL (or DATABASE_URL_UNPOOLED) to a Postgres URL")
    counts = seed(url, reset=args.reset)
    print("Seeded:", ", ".join(f"{t}={n}" for t, n in counts.items()))


if __name__ == "__main__":
    main()
