"""The HTTP API end to end on real Postgres, plus the hosted-only endpoints (cron sweep, bootstrap) and
the Redis-backed rate limit. Postgres parts run only when SETUHAUL_TEST_PG is set."""
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pg_support  # noqa: E402
from setuhaul.api import app as api  # noqa: E402

TOKENS = {'drv006-token': {'kind': 'DRIVER', 'id': 'DRV006'},
          'coord-jai-token': {'kind': 'COORDINATOR', 'id': 'COORD1', 'facility_id': 'FAC-JAI-01'}}
DRIVER = {'Authorization': 'Bearer drv006-token'}


@pytest.fixture
def pg_url():
    if not pg_support.enabled():
        pytest.skip('set SETUHAUL_TEST_PG to run on Postgres')
    url = pg_support.fresh_database('api')
    yield url
    pg_support.drop_database(url)


def test_driver_conversation_over_http_on_postgres(pg_url):
    with TestClient(api.create_app(pg_url, TOKENS)) as client:
        assert client.get('/v1/health/deep').json()['database'] == 'ok'
        reply = client.post('/v1/driver/messages', headers={**DRIVER, 'Idempotency-Key': 'pg-msg-0001'},
                            json={'driver_id': 'DRV006', 'thread_id': 'THR001', 'message_id': 'PG-M1',
                                  'text': 'Running about two hours late, anything after 18:00?'})
        assert reply.status_code == 200, reply.text
        again = client.post('/v1/driver/messages', headers={**DRIVER, 'Idempotency-Key': 'pg-msg-0001'},
                             json={'driver_id': 'DRV006', 'thread_id': 'THR001', 'message_id': 'PG-M1',
                                   'text': 'Running about two hours late, anything after 18:00?'})
        assert again.status_code == 200 and again.json()['text'] == reply.json()['text']
        assert client.get('/v1/escalations', headers={'Authorization': 'Bearer coord-jai-token'}).status_code == 200


def test_cron_and_bootstrap_need_their_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv('CRON_SECRET', 'cron-secret-for-tests')
    monkeypatch.setenv('BOOTSTRAP_TOKEN', 'bootstrap-secret-for-tests')
    with TestClient(api.create_app(tmp_path / 'x.db', TOKENS)) as client:
        assert client.get('/v1/internal/sweep').status_code == 401
        assert client.get('/v1/internal/sweep', headers={'Authorization': 'Bearer wrong'}).status_code == 401
        assert client.post('/v1/internal/bootstrap', headers={'Authorization': 'Bearer wrong'}).status_code == 401


def test_bootstrap_is_idempotent_on_postgres(pg_url, monkeypatch):
    monkeypatch.setenv('BOOTSTRAP_TOKEN', 'bootstrap-secret-for-tests')
    monkeypatch.setenv('DATABASE_URL', pg_url)
    with TestClient(api.create_app(pg_url, TOKENS)) as client:
        headers = {'Authorization': 'Bearer bootstrap-secret-for-tests'}
        first = client.post('/v1/internal/bootstrap', headers=headers)
        second = client.post('/v1/internal/bootstrap', headers=headers)
        assert first.status_code == second.status_code == 200
        assert first.json()['seeded']['appointment_slots'] == 106


def test_driver_messages_are_rate_limited(tmp_path, monkeypatch):
    monkeypatch.setattr(api, 'DRIVER_MESSAGES_PER_MINUTE', 2)
    import shutil, sqlite3
    from setuhaul.config import SOURCE_DB
    from setuhaul.db.migrate import migrate
    path = tmp_path / 'rl.db'
    shutil.copyfile(SOURCE_DB, path)
    with sqlite3.connect(path) as db:
        migrate(db)
    with TestClient(api.create_app(path, TOKENS)) as client:
        codes = [client.post('/v1/driver/messages', headers={**DRIVER, 'Idempotency-Key': f'rl-key-000{i}'},
                             json={'driver_id': 'DRV006', 'thread_id': 'THR001', 'message_id': f'RL-{i}',
                                   'text': 'Any slot after 18:00?'}).status_code for i in range(3)]
        assert codes[-1] == 429 and codes[0] == 200
