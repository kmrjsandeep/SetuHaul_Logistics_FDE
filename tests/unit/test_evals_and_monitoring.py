import json
from unittest.mock import Mock, patch

from setuhaul import evals, observability
from setuhaul.llm import RulesBackend, get_backend

# Recorded rules-only baseline (1 December 2026). Raise these when the rules improve; never lower them silently.
RULES_FULLY_CORRECT = 39


def test_rules_baseline_does_not_regress_and_is_never_falsely_certain():
    report = evals.run(RulesBackend())
    assert report['cases'] == len(evals.load()['cases']) >= 50
    assert report['fully_correct'] >= RULES_FULLY_CORRECT, [f['id'] for f in report['failures']]
    assert report['false_certainty'] == 0
    assert report['per_field']['route']['correct'] == report['per_field']['route']['of']  # every safety / out-of-scope case


def test_langsmith_is_off_without_a_key(monkeypatch):
    monkeypatch.delenv('LANGSMITH_API_KEY', raising=False)
    with patch('httpx.post') as post:
        from datetime import datetime
        assert observability.trace('x', 'llm', {}, {}, datetime.now().astimezone(), datetime.now().astimezone()) is None
    post.assert_not_called()


def test_model_call_is_traced_with_masked_text_only(monkeypatch):
    monkeypatch.setenv('SETUHAUL_LLM', 'gemini')
    monkeypatch.setenv('GEMINI_API_KEY', 'gem-test')
    monkeypatch.setenv('SETUHAUL_LLM_MODEL', 'gemini-test')
    monkeypatch.setenv('LANGSMITH_API_KEY', 'ls-test')
    gemini = Mock()
    gemini.json.return_value = {'candidates': [{'content': {'parts': [{'text': json.dumps(
        {'eta': {'value': '2026-08-04T19:00:00+05:30', 'confidence': 'MEDIUM'}})}]}}]}
    calls = []

    def fake_post(url, **kw):
        calls.append((url, kw))
        return gemini if 'googleapis' in url else Mock()
    with patch('httpx.post', side_effect=fake_post):
        u = get_backend().extract('Ramesh here, MH12AB1234, arriving at the gate 7 pm')
    assert u.eta.value == '2026-08-04T19:00:00+05:30'
    trace = [kw for url, kw in calls if url.endswith('/runs')]
    assert len(trace) == 1 and trace[0]['headers']['x-api-key'] == 'ls-test'
    body = trace[0]['content']
    assert 'Ramesh' not in body and 'MH12AB1234' not in body and 'gem-test' not in body
    assert json.loads(body)['outputs']['used'] == ['eta']


def test_trace_failure_never_breaks_reading(monkeypatch):
    monkeypatch.setenv('LANGSMITH_API_KEY', 'ls-test')
    with patch('httpx.post', side_effect=RuntimeError('down')):
        from datetime import datetime
        assert observability.trace('x', 'llm', {}, {}, datetime.now().astimezone(), datetime.now().astimezone()) is None
