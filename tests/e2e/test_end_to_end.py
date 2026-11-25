"""End to end over HTTP: two drivers chat at the same time, pick options, a coordinator reviews, and the database
invariants hold afterwards (no two bookings share a dock at the same time; one current booking per shipment)."""
import shutil
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi.testclient import TestClient

from setuhaul.api.app import create_app
from setuhaul.config import SOURCE_DB
from setuhaul.db.migrate import migrate

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'concurrency'))
from check_invariants import baseline, check  # noqa: E402


def test_two_drivers_chat_and_pick_in_parallel_without_double_booking(tmp_path):
    path = tmp_path / 'e2e.db'
    shutil.copyfile(SOURCE_DB, path)
    with sqlite3.connect(path) as db:
        migrate(db)
    tokens = {'a': {'kind': 'DRIVER', 'id': 'DRV006'}, 'b': {'kind': 'DRIVER', 'id': 'DRV007'},
              'desk': {'kind': 'COORDINATOR', 'id': 'desk', 'facility_id': 'FAC-JAI-01'}}
    drivers = {'a': ('DRV006', 'ORD-260804-006'), 'b': ('DRV007', 'ORD-260804-007')}
    with TestClient(create_app(path, tokens)) as client:
        def say(who, n, text):
            driver, _ = drivers[who]
            r = client.post('/v1/driver/messages', headers={'Authorization': 'Bearer ' + who, 'Idempotency-Key': f'e2e-{who}-{n:03d}'},
                            json={'driver_id': driver, 'thread_id': 'E2E-' + who, 'message_id': f'e2e-{who}-{n}', 'text': text})
            assert r.status_code == 200, r.text
            return r.json()

        def journey(who):
            first = say(who, 1, f'{drivers[who][1]} I am late and will arrive at 6 PM')
            assert first['options'], first
            return say(who, 2, str(first['options'][0]['n']))

        probe = sqlite3.connect(path)
        baseline(probe)
        with ThreadPoolExecutor(2) as pool:
            outcomes = list(pool.map(journey, ['a', 'b']))
        # Each driver either got a booking (confirmed or waiting for a human) or was plainly told and re-offered; never an error.
        for o in outcomes:
            assert o['kind'] in ('CONFIRMED', 'PENDING_CONFIRMATION', 'OPTIONS', 'ASK', 'REFUSED'), o
        assert any(o['kind'] in ('CONFIRMED', 'PENDING_CONFIRMATION') for o in outcomes), outcomes
        # Replaying the same message returns the first answer and creates nothing new.
        count = probe.execute('SELECT count(*) FROM appointments').fetchone()[0]
        again = client.post('/v1/driver/messages', headers={'Authorization': 'Bearer a', 'Idempotency-Key': 'e2e-a-002'},
                            json={'driver_id': 'DRV006', 'thread_id': 'E2E-a', 'message_id': 'e2e-a-2', 'text': '1'})
        assert again.status_code == 200 and again.json() == outcomes[0]
        assert probe.execute('SELECT count(*) FROM appointments').fetchone()[0] == count
        # The coordinator sees the day, and the audit trail has a reason for every new change.
        assert client.get('/v1/coordinator/day?day=2026-08-04', headers={'Authorization': 'Bearer desk'}).status_code == 200
        check(probe)
        probe.close()
