"""Exercise the local page's API flows using the supplied snapshot."""
import shutil
import sqlite3

from fastapi.testclient import TestClient

from setuhaul.api.app import create_app
from setuhaul.config import SOURCE_DB
from setuhaul.db.migrate import migrate


def test_local_page_and_driver_coordinator_flow(tmp_path):
    path = tmp_path / 'web.db'
    shutil.copyfile(SOURCE_DB, path)
    with sqlite3.connect(path) as db:
        migrate(db)
    tokens = {'driver-token': {'kind': 'DRIVER', 'id': 'DRV006'},
              'desk-token': {'kind': 'COORDINATOR', 'id': 'desk', 'facility_id': 'FAC-JAI-01'}}
    with TestClient(create_app(path, tokens)) as client:
        page = client.get('/')
        assert page.status_code == 200 and '/web/app.js' in page.text
        assert client.get('/web/app.js').status_code == 200
        assert client.get('/web/style.css').status_code == 200
        driver = {'Authorization': 'Bearer driver-token'}
        desk = {'Authorization': 'Bearer desk-token'}
        assert client.get('/v1/me', headers=driver).json()['id'] == 'DRV006'
        body = {'driver_id': 'DRV006', 'thread_id': 'WEB-TEST', 'message_id': 'message-1',
                'text': 'ORD-260804-006 I am late and will arrive at 6 PM'}
        reply = client.post('/v1/driver/messages', json=body, headers={**driver, 'Idempotency-Key': 'message-1'}).json()
        assert reply['options'], reply
        pick = {**body, 'message_id': 'message-2', 'text': str(reply['options'][0]['n'])}
        result = client.post('/v1/driver/messages', json=pick, headers={**driver, 'Idempotency-Key': 'message-2'}).json()
        assert result['kind'] in ('CONFIRMED', 'PENDING_CONFIRMATION'), result
        day = client.get('/v1/coordinator/day?day=2026-08-04', headers=desk)
        assert day.status_code == 200, day.text
        data = day.json()
        assert data['docks'] and data['bookings'] and data['blocked'] and data['dock_events']
        assert any(x['appointment_status'] == 'PENDING_CONFIRMATION' for x in data['bookings'])
        assert client.get('/v1/coordinator/day?day=2026-08-04', headers=driver).status_code == 403
        assert client.get('/v1/escalations', headers=desk).status_code == 200
        response = client.post('/v1/appointments/APT1013A/reject', json={'reason': 'Unable to accept'}, headers={**desk, 'Idempotency-Key': 'approve-web-1'})
        assert response.json()['status'] == 'REJECTED'


def test_page_files_load_nothing_from_the_internet():
    import re
    from pathlib import Path
    web = Path(__file__).resolve().parents[2] / 'setuhaul' / 'web'
    for name in ('index.html', 'app.js', 'style.css'):
        text = (web / name).read_text()
        assert not re.search(r'(https?:)?//[a-z0-9.-]+\.[a-z]{2,}', text, re.I), name
        assert '@import' not in text
