"""Last line of defence only: separate processes race to hold one slot; the partial unique index admits one.

This does not test the booking workflow (not built yet); it proves the migration's index works across processes.
"""
import multiprocessing as mp
import shutil
import sqlite3
from pathlib import Path

from setuhaul.db.migrate import migrate

ROOT = Path(__file__).resolve().parents[2]


def _try_hold(path, n, start, results):
    db = sqlite3.connect(path, timeout=10)
    db.execute("PRAGMA foreign_keys=ON")
    start.wait()
    try:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "INSERT INTO slot_holds(hold_id, slot_id, shipment_id, driver_id, state, created_at, expires_at, option_version)"
            " SELECT ?, 'SLOT-JAI-001', shipment_id, driver_id, 'HELD', '2026-08-04T16:30:00+05:30',"
            " '2026-08-04T16:35:00+05:30', 'v1' FROM shipments ORDER BY shipment_id LIMIT 1 OFFSET ?",
            (f"H{n}", n),
        )
        db.commit()
        results.put("won")
    except sqlite3.IntegrityError:
        db.rollback()
        results.put("refused")
    finally:
        db.close()


def test_only_one_process_gets_a_live_hold(tmp_path):
    path = tmp_path / "race.db"
    shutil.copyfile(ROOT / "data/source/setuhaul_freight_operations.db", path)
    db = sqlite3.connect(path)
    db.execute("PRAGMA journal_mode=WAL")
    assert db.execute("SELECT 1 FROM appointment_slots WHERE slot_id='SLOT-JAI-001'").fetchone()
    migrate(db)
    db.close()
    ctx = mp.get_context("spawn")
    start, results = ctx.Event(), ctx.Queue()
    procs = [ctx.Process(target=_try_hold, args=(str(path), n, start, results)) for n in range(6)]
    for p in procs:
        p.start()
    start.set()
    for p in procs:
        p.join(30)
        assert p.exitcode == 0
    outcomes = sorted(results.get(timeout=5) for _ in procs)
    assert outcomes == ["refused"] * 5 + ["won"]
    db = sqlite3.connect(path)
    assert db.execute("SELECT count(*) FROM slot_holds WHERE slot_id='SLOT-JAI-001' AND state='HELD'").fetchone()[0] == 1
    db.close()
