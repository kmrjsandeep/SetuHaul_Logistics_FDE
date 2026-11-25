"""Redis helpers with a real Redis protocol double (fakeredis) and with Redis unavailable."""
import fakeredis
import pytest

from setuhaul import cache


@pytest.fixture
def fake(monkeypatch):
    server = fakeredis.FakeRedis()
    monkeypatch.setattr(cache, 'client', lambda: server)
    return server


def test_rate_limit_counts_across_instances(fake):
    assert [cache.hit('driver:D1', 3, 60) for _ in range(4)] == [True, True, True, False]


def test_run_once_is_exclusive(fake):
    assert cache.run_once('sweep', 30) is True
    assert cache.run_once('sweep', 30) is False


def test_falls_back_to_memory_when_redis_is_down(monkeypatch):
    class Broken:
        def pipeline(self):
            raise ConnectionError('down')

        def set(self, *a, **k):
            raise ConnectionError('down')
    monkeypatch.setattr(cache, 'client', lambda: Broken())
    memory = cache.Memory()
    assert cache.hit('driver:D2', 1, 60, memory) is True
    assert cache.hit('driver:D2', 1, 60, memory) is False
    assert cache.run_once('job', 30, memory) is True
    assert cache.run_once('job', 30, memory) is False


def test_ping_reports_not_configured(monkeypatch):
    monkeypatch.delenv('REDIS_URL', raising=False)
    monkeypatch.delenv('KV_URL', raising=False)
    assert cache.ping() == 'not_configured'
