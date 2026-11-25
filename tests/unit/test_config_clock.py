from datetime import datetime, timedelta

import pytest

from setuhaul import config
from setuhaul.clock import IST, SNAPSHOT_NOW, FixedClock


def test_policy_durations_match_team_decisions():
    assert config.HOLD_TTL == timedelta(minutes=5)
    assert config.PENDING_CONFIRMATION_TTL == timedelta(minutes=15)
    assert config.BIND_HOST == "127.0.0.1"


def test_default_clock_is_snapshot_not_wall_clock():
    assert FixedClock().now() == SNAPSHOT_NOW
    assert SNAPSHOT_NOW.isoformat() == "2026-08-04T16:30:00+05:30"


def test_clock_advances_forward_only_and_rejects_naive_time():
    clock = FixedClock()
    clock.advance(config.HOLD_TTL)
    assert clock.now() == datetime(2026, 8, 4, 16, 35, tzinfo=IST)
    with pytest.raises(ValueError):
        clock.advance(timedelta(seconds=-1))
    with pytest.raises(ValueError):
        FixedClock(datetime(2026, 8, 4, 16, 30))
