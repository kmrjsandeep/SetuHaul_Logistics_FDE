"""Monitoring: LangSmith traces for every hosted-model call and eval run, plus daily counters for the ops status page.

LangSmith is off unless LANGSMITH_API_KEY is set (optional: LANGSMITH_PROJECT, default "setuhaul", and LANGSMITH_ENDPOINT).
What is sent: the masked message text, provider and model, which fields the model returned, used or had rejected, timing and
error type. Never the API key, raw message text, names, phone or vehicle numbers. A trace is one short HTTP call with a 2-second
limit; any failure is ignored so monitoring can never break a chat.
"""
from __future__ import annotations

import json
import logging
import os
import uuid
from datetime import datetime, timezone

import httpx

from setuhaul import cache

log = logging.getLogger("setuhaul.observability")
_memory = cache.Memory()


def langsmith_enabled() -> bool:
    return bool(os.environ.get("LANGSMITH_API_KEY"))


def trace(name: str, run_type: str, inputs: dict, outputs: dict | None, started: datetime, ended: datetime,
          error: str | None = None, metadata: dict | None = None, tags: list[str] | None = None) -> str | None:
    """Post one finished run to LangSmith. Returns the run id, or None when off or failed."""
    if not langsmith_enabled():
        return None
    run_id = str(uuid.uuid4())
    body = {"id": run_id, "name": name, "run_type": run_type, "inputs": inputs, "outputs": outputs or {},
            "start_time": started.astimezone(timezone.utc).isoformat(), "end_time": ended.astimezone(timezone.utc).isoformat(),
            "session_name": os.environ.get("LANGSMITH_PROJECT", "setuhaul"), "error": error,
            "extra": {"metadata": metadata or {}}, "tags": tags or []}
    try:
        r = httpx.post(os.environ.get("LANGSMITH_ENDPOINT", "https://api.smith.langchain.com").rstrip("/") + "/runs",
                       headers={"x-api-key": os.environ["LANGSMITH_API_KEY"], "content-type": "application/json"},
                       content=json.dumps(body, default=str), timeout=2.0)
        r.raise_for_status()
        return run_id
    except Exception as exc:  # monitoring must never break the request
        log.warning(json.dumps({"event": "langsmith_failed", "error_type": type(exc).__name__}))
        return None


def _local(key: str) -> int:
    return _memory._data.get(key, (0, 0.0))[0]


def count(name: str, day: str | None = None) -> None:
    key = f"setuhaul:count:{day or datetime.now(timezone.utc).date().isoformat()}:{name}"
    try:
        c = cache.client()
        if c is not None:
            c.incr(key)
            c.expire(key, 8 * 86400)
            return
    except Exception:
        pass
    _memory.incr_window(key, 8 * 86400)


def counts(names: list[str], day: str | None = None) -> dict[str, int]:
    day = day or datetime.now(timezone.utc).date().isoformat()
    out = {}
    for n in names:
        key = f"setuhaul:count:{day}:{n}"
        try:
            c = cache.client()
            out[n] = int(c.get(key) or 0) if c is not None else _local(key)
        except Exception:
            out[n] = _local(key)
    return out
