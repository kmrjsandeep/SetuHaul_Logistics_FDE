"""Service settings. Values come from TEAM.md decisions; see docs/decision-register.md."""
from datetime import timedelta
from pathlib import Path

from setuhaul.clock import SNAPSHOT_NOW

ROOT = Path(__file__).resolve().parents[1]
SOURCE_DB = ROOT / "data/source/setuhaul_freight_operations.db"
RUNTIME_DB = ROOT / "data/runtime/setuhaul.db"

# Decision 2 (TEAM.md): a picked slot is held for 5 minutes while checks rerun.
HOLD_TTL = timedelta(minutes=5)
# Founder decision 1 (2026-11-24): a request waiting for human approval expires after 15 minutes.
PENDING_CONFIRMATION_TTL = timedelta(minutes=15)
# Decision 7 (Sandeep, 2026-11-29: reorder only): for this long after a higher-priority load is shown a slot and has
# not yet picked, lower-priority drivers still see that slot but listed last and marked (team setting for the window).
PRIORITY_OFFER_WINDOW = timedelta(minutes=10)
# Founder decision 19 (2026-11-24): requests already pending in the snapshot have no deadline. They get
# PENDING_CONFIRMATION_TTL counted from the snapshot as-of time, so they lapse at 16:45 on 4 August 2026.
LEGACY_PENDING_BASE = SNAPSHOT_NOW
# Escalation hand-off: a coordinator should pick up the case within this time (team recommendation for
# Sandeep's confirmation; same window as a pending warehouse answer, see docs/decision-register.md).
ESCALATION_RESPONSE_SLA = timedelta(minutes=15)
# After this many unanswered attempts at one question, a coordinator takes over.
MAX_CLARIFICATION_ATTEMPTS = 3
# SQLite writer wait before giving up with "database is locked".
BUSY_TIMEOUT_MS = 5000
# Non-negotiable 4: servers bind to localhost only.
BIND_HOST = "127.0.0.1"
