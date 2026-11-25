from pathlib import Path

QUERY = (Path(__file__).parent / 'run_invariants.sql').read_text()
NOW = '2026-08-04T16:30:00+05:30'


def baseline(db):
    db.execute('CREATE TEMP TABLE baseline_appointments (id TEXT PRIMARY KEY)')
    db.execute('INSERT INTO baseline_appointments SELECT appointment_id FROM appointments')


def check(db, now=NOW):
    counts = dict(db.execute(QUERY, {'now': now}).fetchall())
    assert counts == {'overlapping_dock_pairs': 0, 'duplicate_current_shipments': 0,
                      'new_occupancy_without_event': 0}, counts
    return counts
