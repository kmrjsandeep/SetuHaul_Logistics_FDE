"""Apply numbered SQLite migrations atomically and detect changed history."""
import hashlib
import re
import sqlite3
from pathlib import Path

MIGRATIONS = Path(__file__).parent / "migrations"


def migrate(connection: sqlite3.Connection, directory: Path = MIGRATIONS) -> None:
    files = sorted(directory.glob("*.sql"))
    versions = [path.name.split("_", 1)[0] for path in files]
    if any(not re.fullmatch(r"\d{3}", version) for version in versions) or len(set(versions)) != len(versions):
        raise ValueError("migration versions must be unique three-digit prefixes")
    connection.execute("BEGIN IMMEDIATE")
    try:
        connection.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version TEXT PRIMARY KEY, filename TEXT NOT NULL, checksum TEXT NOT NULL)")
        applied = {row[0]: (row[1], row[2]) for row in connection.execute("SELECT version, filename, checksum FROM schema_migrations")}
        if set(applied) - set(versions):
            raise ValueError("applied migration missing from directory")
        for version, path in zip(versions, files):
            sql = path.read_text(encoding="utf-8")
            checksum = hashlib.sha256(sql.encode()).hexdigest()
            if version in applied:
                if applied[version] != (path.name, checksum):
                    raise ValueError(f"applied migration changed: {path.name}")
                continue
            if any(old > version for old in applied):
                raise ValueError(f"out-of-order migration: {path.name}")
            statement = ""
            for line in sql.splitlines(keepends=True):
                statement += line
                if sqlite3.complete_statement(statement):
                    connection.execute(statement)
                    statement = ""
            if statement.strip():
                raise ValueError(f"incomplete SQL in {path.name}")
            connection.execute("INSERT INTO schema_migrations VALUES (?, ?, ?)", (version, path.name, checksum))
        connection.commit()
    except BaseException:
        connection.rollback()
        raise


MIGRATIONS_PG = Path(__file__).parent / "migrations_pg"


def migrate_pg(connection, directory: Path = MIGRATIONS_PG) -> None:
    """Postgres twin of ``migrate``: same version and checksum rules, one transaction for all files."""
    files = sorted(directory.glob("*.sql"))
    versions = [path.name.split("_", 1)[0] for path in files]
    if any(not re.fullmatch(r"\d{3}", version) for version in versions) or len(set(versions)) != len(versions):
        raise ValueError("migration versions must be unique three-digit prefixes")
    connection.execute("BEGIN IMMEDIATE")
    try:
        connection.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version TEXT PRIMARY KEY, filename TEXT NOT NULL, checksum TEXT NOT NULL)")
        applied = {row[0]: (row[1], row[2]) for row in connection.execute("SELECT version, filename, checksum FROM schema_migrations").fetchall()}
        if set(applied) - set(versions):
            raise ValueError("applied migration missing from directory")
        for version, path in zip(versions, files):
            sql = path.read_text(encoding="utf-8")
            checksum = hashlib.sha256(sql.encode()).hexdigest()
            if version in applied:
                if applied[version] != (path.name, checksum):
                    raise ValueError(f"applied migration changed: {path.name}")
                continue
            if any(old > version for old in applied):
                raise ValueError(f"out-of-order migration: {path.name}")
            connection.execute_script(sql)
            connection.execute("INSERT INTO schema_migrations VALUES (?, ?, ?)", (version, path.name, checksum))
        connection.commit()
    except BaseException:
        connection.rollback()
        raise
