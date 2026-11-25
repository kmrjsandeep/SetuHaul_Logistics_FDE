"""Fresh Postgres databases for tests (used when SETUHAUL_TEST_PG is set to an admin Postgres URL).

A template database is built once per test session (schema + supplied snapshot); each test gets its own
copy via CREATE DATABASE ... TEMPLATE, so tests never share state."""
import os
import sys
import uuid
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

ADMIN = os.environ.get("SETUHAUL_TEST_PG")  # e.g. postgresql://postgres@localhost/postgres
TEMPLATE = "setuhaul_test_template"
_built = False


def enabled() -> bool:
    return bool(ADMIN)


def _url(name: str) -> str:
    base, _, _db = ADMIN.rpartition("/")
    return f"{base}/{name}"


def _admin():
    return psycopg.connect(ADMIN, autocommit=True)


def build_template() -> None:
    global _built
    if _built:
        return
    from seed_postgres import seed
    with _admin() as a:
        a.execute(f'DROP DATABASE IF EXISTS "{TEMPLATE}" WITH (FORCE)')
        a.execute(f'CREATE DATABASE "{TEMPLATE}"')
    seed(_url(TEMPLATE))
    _built = True


def fresh_database(prefix: str = "t") -> str:
    build_template()
    name = f"{prefix}_{uuid.uuid4().hex[:12]}"
    with _admin() as a:
        a.execute(f'CREATE DATABASE "{name}" TEMPLATE "{TEMPLATE}"')
    return _url(name)


def drop_database(url: str) -> None:
    name = url.rpartition("/")[2]
    with _admin() as a:
        a.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
