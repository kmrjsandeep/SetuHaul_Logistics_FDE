#!/usr/bin/env python3
"""Rebuild the evidence report from the unmodified snapshot, without writing to it."""
from pathlib import Path
import sqlite3

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / 'data/source/setuhaul_freight_operations.db'
QUERIES = ROOT / 'audit/queries'
OUTPUT = ROOT / 'audit/results.md'


def main():
    paths = sorted(QUERIES.glob('*.sql'))
    if not paths:
        raise SystemExit('No audit queries found')
    report = ['# Audit query results', '', 'Source: supplied SQLite snapshot, opened with URI `mode=ro` and `query_only=ON`. NULL is shown as `NULL`. Each query is executed as one statement.', '']
    with sqlite3.connect(DB.resolve().as_uri() + '?mode=ro', uri=True) as db:
        db.execute('PRAGMA query_only=ON')
        for path in paths:
            sql = path.read_text(encoding='utf-8').strip()
            cursor = db.execute(sql)
            if cursor.description is None:
                raise ValueError(f'{path.name} did not return rows')
            rows = cursor.fetchall()
            report += [f'## {path.stem}', '', f'Query: [queries/{path.name}](queries/{path.name})', '', '```sql', sql, '```', '', f'{len(rows)} row(s):', '', '```text', ' | '.join(col[0] for col in cursor.description)]
            report += [' | '.join('NULL' if v is None else str(v).replace('\n', '\\n') for v in row) for row in rows]
            report += ['```', '']
    OUTPUT.write_text('\n'.join(report), encoding='utf-8')
    print(f'Wrote {OUTPUT.relative_to(ROOT)} ({len(paths)} queries)')


if __name__ == '__main__':
    main()
