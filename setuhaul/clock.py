"""Injectable clock. Default "now" is the snapshot time from the data audit (F00), never the wall clock."""
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30), "Asia/Kolkata")
SNAPSHOT_NOW = datetime(2026, 8, 4, 16, 30, tzinfo=IST)


class FixedClock:
    """A clock that only moves when told to. Used by the service and by tests."""

    def __init__(self, now: datetime = SNAPSHOT_NOW):
        if now.tzinfo is None:
            raise ValueError("clock time must be timezone-aware")
        self._now = now

    def now(self) -> datetime:
        return self._now

    def advance(self, delta: timedelta) -> None:
        if delta < timedelta(0):
            raise ValueError("clock cannot move backwards")
        self._now += delta
