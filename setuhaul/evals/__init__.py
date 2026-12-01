"""Evaluation of message reading: rules alone, or rules plus the hosted model.

Scores a labelled set of driver messages (driver_messages.json). Each case lists only what a correct reading must contain.
Reports per-field accuracy, the share of cases fully correct, and 'false certainty': a wrong value marked HIGH confidence,
which must stay at zero because a HIGH fact is acted on without a question.
"""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from setuhaul.clock import FixedClock
from setuhaul.conversation.agent import _OUT_OF_SCOPE, _safety_report
from setuhaul.conversation.understanding import looks_like_injection

DATASET = Path(__file__).with_name("driver_messages.json")
TIME_FIELDS = {"eta", "eta_range_end", "earliest_start", "latest_finish"}
# The rules and the model name the same thing differently; compare meanings, not spellings.
_SAME = {"first": "1", "second": "2", "third": "3", "fourth": "4", "fifth": "5", "loading backlog": "loading_backlog"}


def load() -> dict:
    return json.loads(DATASET.read_text())


def _value(fact, name):
    if fact is None:
        return None
    if name in TIME_FIELDS:
        try:
            return datetime.fromisoformat(fact.value).strftime("%H:%M")
        except ValueError:
            return fact.value
    return _SAME.get(fact.value, fact.value)


def _route(text):
    if _safety_report(text):
        return "SAFETY_EMERGENCY"
    if _OUT_OF_SCOPE.search(text.lower()):
        return "OUT_OF_SCOPE_REQUEST"
    return None


def score_case(case: dict, backend, clock) -> dict:
    out = {"id": case["id"], "fields": {}, "ok": True, "false_certainty": []}
    if "route" in case:
        got = _route(case["text"])
        out["fields"]["route"] = {"want": case["route"], "got": got, "ok": got == case["route"]}
        out["ok"] = got == case["route"]
        return out
    blocked = looks_like_injection(case["text"])
    u = None if blocked else backend.extract(case["text"], clock)
    for name, want in case.get("expect", {}).items():
        fact = getattr(u, name) if u else None
        got = _value(fact, name)
        ok = got == want
        out["fields"][name] = {"want": want, "got": got, "ok": ok}
        out["ok"] &= ok
        if not ok and got is not None and fact is not None and fact.confidence == "HIGH":
            out["false_certainty"].append(name)
    if case.get("ask"):
        asked = bool(u and u.questions)
        out["fields"]["asks_question"] = {"want": True, "got": asked, "ok": asked}
        out["ok"] &= asked
    return out


def run(backend, workers: int = 8) -> dict:
    data = load()
    clock = FixedClock(datetime.fromisoformat(data["now"]))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(lambda c: score_case(c, backend, clock), data["cases"]))
    per_field: dict[str, list[bool]] = {}
    for r in results:
        for name, f in r["fields"].items():
            per_field.setdefault(name, []).append(f["ok"])
    return {
        "cases": len(results),
        "fully_correct": sum(r["ok"] for r in results),
        "accuracy": round(sum(r["ok"] for r in results) / len(results), 3),
        "per_field": {k: {"correct": sum(v), "of": len(v)} for k, v in sorted(per_field.items())},
        "false_certainty": sum(len(r["false_certainty"]) for r in results),
        "failures": [r for r in results if not r["ok"]],
    }
