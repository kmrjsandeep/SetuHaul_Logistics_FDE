"""Postgres backend with the same calling style the service uses for SQLite.

Booking integrity on Postgres:
* ``BEGIN IMMEDIATE`` becomes ``BEGIN`` plus a transaction-scoped advisory lock, so state-changing
  transactions run one at a time exactly as they do on SQLite. The lock is released automatically at
  COMMIT or ROLLBACK and works through Neon's transaction-mode connection pooler.
* The partial unique indexes from the supplied schema (one active appointment per slot, one current
  active appointment per shipment, one live hold per slot and per shipment) stay the last line of
  defence. A violation is raised as an ``IntegrityError`` the booking layer already handles.
* Timestamps stay ISO-8601 text with the +05:30 offset, as in the supplied snapshot, so ordering and
  comparisons behave identically on both backends.
"""
from __future__ import annotations

import re
import sqlite3
from datetime import date, datetime, time
from decimal import Decimal

import psycopg
from psycopg import errors as pg_errors

# One lock id for all booking writes (an arbitrary constant, unique within this database).
WRITE_LOCK_ID = 774_211_042


class IntegrityError(sqlite3.IntegrityError):
    """A constraint violation from Postgres, catchable wherever SQLite's IntegrityError is caught."""


class OperationalError(sqlite3.OperationalError):
    """A connection or lock failure from Postgres, catchable like SQLite's OperationalError."""


class Row(tuple):
    """Read a result by position or by column name, like ``sqlite3.Row``."""

    def __new__(cls, names: tuple[str, ...], values):
        row = super().__new__(cls, values)
        row._names = names
        return row

    def __getitem__(self, key):
        if isinstance(key, str):
            try:
                return tuple.__getitem__(self, self._names.index(key))
            except ValueError:
                raise IndexError(f"No item with that key: {key}") from None
        return tuple.__getitem__(self, key)

    def keys(self):
        return list(self._names)


def _value(value):
    # SQLite returns integers and floats; Postgres aggregates return Decimal.
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    return value


def _param(value):
    if isinstance(value, bool):
        return int(value)  # SQLite stores booleans as 0/1 in INTEGER columns.
    if isinstance(value, datetime):
        return value.isoformat(" ")  # sqlite3's default datetime adapter
    if isinstance(value, (date, time)):
        return value.isoformat()
    return value


_PLACEHOLDER = re.compile(r"('(?:[^']|'')*')|(\?)|(%)")


def translate(sql: str) -> str:
    """Turn SQLite-style ``?`` placeholders into psycopg's ``%s``; leave quoted text untouched."""
    def swap(match: re.Match) -> str:
        if match.group(1):
            return match.group(1).replace("%", "%%")
        return "%s" if match.group(2) else "%%"
    return _PLACEHOLDER.sub(swap, sql)


class Cursor:
    def __init__(self, cursor: psycopg.Cursor | None):
        self._cursor = cursor
        names = tuple(c.name for c in cursor.description) if cursor is not None and cursor.description else ()
        self._names = names
        self.description = tuple((n, None, None, None, None, None, None) for n in names) or None
        self.rowcount = cursor.rowcount if cursor is not None else -1

    def _wrap(self, values):
        return Row(self._names, tuple(_value(v) for v in values))

    def fetchone(self):
        if not self._names:
            return None
        values = self._cursor.fetchone()
        return None if values is None else self._wrap(values)

    def fetchall(self):
        if not self._names:
            return []
        return [self._wrap(v) for v in self._cursor.fetchall()]

    def __iter__(self):
        return iter(self.fetchall())


class PgConnection:
    """Autocommit connection: statements outside BEGIN commit at once, like ``isolation_level=None``."""

    def __init__(self, url: str):
        try:
            self._conn = psycopg.connect(url, autocommit=True, prepare_threshold=None)
        except psycopg.OperationalError as exc:
            raise OperationalError(str(exc)) from exc
        self.row_factory = None  # accepted for compatibility; rows are always Row objects

    @property
    def in_transaction(self) -> bool:
        return self._conn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE

    def execute(self, sql: str, params=()) -> Cursor:
        text = sql.strip().rstrip(";").strip()
        upper = text.upper()
        if upper.startswith("PRAGMA"):
            return Cursor(None)
        if upper in ("BEGIN IMMEDIATE", "BEGIN EXCLUSIVE"):
            self._run("BEGIN", ())
            return self._run("SELECT pg_advisory_xact_lock(%s)", (WRITE_LOCK_ID,))
        if upper in ("BEGIN", "BEGIN DEFERRED", "BEGIN TRANSACTION"):
            return self._run("BEGIN", ())
        if upper in ("COMMIT", "END", "END TRANSACTION"):
            return self._run("COMMIT", ()) if self.in_transaction else Cursor(None)
        if upper == "ROLLBACK":
            return self._run("ROLLBACK", ()) if self.in_transaction else Cursor(None)
        return self._run(translate(sql), tuple(_param(p) for p in (params or ())))

    def executemany(self, sql: str, rows) -> None:
        for params in rows:
            self.execute(sql, params)

    def _run(self, sql: str, params) -> Cursor:
        try:
            cursor = self._conn.cursor()
            cursor.execute(sql, params if params else None)
            return Cursor(cursor)
        except pg_errors.IntegrityError as exc:
            raise IntegrityError(str(exc)) from exc
        except (pg_errors.LockNotAvailable, pg_errors.DeadlockDetected, pg_errors.SerializationFailure,
                psycopg.OperationalError) as exc:
            raise OperationalError(str(exc)) from exc
        except pg_errors.RaiseException as exc:  # append-only triggers
            raise IntegrityError(str(exc)) from exc

    def execute_script(self, sql: str) -> None:
        """Run a whole migration file (no parameters) in one round trip."""
        self._run(sql, ())

    def commit(self) -> None:
        if self.in_transaction:
            self._run("COMMIT", ())

    def rollback(self) -> None:
        if self.in_transaction:
            self._run("ROLLBACK", ())

    def close(self) -> None:
        self._conn.close()

    def __enter__(self):
        return self

    def __exit__(self, kind, value, traceback):
        if kind is None:
            self.commit()
        else:
            self.rollback()
        return False


def is_postgres_url(target) -> bool:
    return isinstance(target, str) and target.startswith(("postgres://", "postgresql://"))
