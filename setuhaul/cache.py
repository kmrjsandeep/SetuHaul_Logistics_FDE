"""Redis helpers: rate limits and single-run locks shared by every server instance.

Redis never decides a booking. Postgres stays the system of record and enforces one booking per slot by
itself. If Redis is not configured or is unreachable, these helpers fall back to a per-process memory
store, so the service keeps working (rate limits then apply per instance instead of globally).
"""
from __future__ import annotations

import logging
import os
import threading
import time

log = logging.getLogger("setuhaul.cache")


class Memory:
    def __init__(self):
        self._data: dict[str, tuple[int, float]] = {}
        self._lock = threading.Lock()

    def incr_window(self, key: str, window: int) -> int:
        now = time.monotonic()
        with self._lock:
            count, expires = self._data.get(key, (0, now + window))
            if expires <= now:
                count, expires = 0, now + window
            count += 1
            self._data[key] = (count, expires)
            return count

    def acquire(self, key: str, ttl: int) -> bool:
        now = time.monotonic()
        with self._lock:
            _, expires = self._data.get(key, (0, 0.0))
            if expires > now:
                return False
            self._data[key] = (1, now + ttl)
            return True


_memory = Memory()
_client = None
_client_url = None


def redis_url() -> str | None:
    return os.environ.get("REDIS_URL") or os.environ.get("KV_URL")


def client():
    """A shared redis-py client, or None when Redis is not configured."""
    global _client, _client_url
    url = redis_url()
    if not url:
        return None
    if _client is None or _client_url != url:
        import redis
        _client = redis.Redis.from_url(url, socket_timeout=2, socket_connect_timeout=2, health_check_interval=30)
        _client_url = url
    return _client


def hit(key: str, limit: int, window_seconds: int, memory: "Memory | None" = None) -> bool:
    """Count one request in a fixed window. True means the caller is still within ``limit``."""
    redis_client = client()
    if redis_client is not None:
        try:
            full = f"setuhaul:rate:{key}:{int(time.time()) // window_seconds}"
            pipe = redis_client.pipeline()
            pipe.incr(full)
            pipe.expire(full, window_seconds + 5)
            count = pipe.execute()[0]
            return count <= limit
        except Exception:  # Redis down: fall back, never fail the request
            log.warning("redis unavailable for rate limit; using per-instance memory")
    return (memory or _memory).incr_window(key, window_seconds) <= limit


def run_once(name: str, ttl_seconds: int, memory: "Memory | None" = None) -> bool:
    """True for exactly one caller per ``ttl_seconds`` across all instances (best effort without Redis)."""
    redis_client = client()
    if redis_client is not None:
        try:
            return bool(redis_client.set(f"setuhaul:once:{name}", "1", nx=True, ex=ttl_seconds))
        except Exception:
            log.warning("redis unavailable for run_once; using per-instance memory")
    return (memory or _memory).acquire(name, ttl_seconds)


def ping() -> str:
    redis_client = client()
    if redis_client is None:
        return "not_configured"
    try:
        return "ok" if redis_client.ping() else "error"
    except Exception:
        return "error"
