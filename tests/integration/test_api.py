import shutil
import sqlite3
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from setuhaul.api.app import create_app
from setuhaul.clock import FixedClock
from setuhaul.db.migrate import migrate
from setuhaul.config import SOURCE_DB


@pytest.fixture
def api(tmp_path):
    path = tmp_path / 'api.db'
    shutil.copyfile(SOURCE_DB, path)
    db = sqlite3.connect(path)
    migrate(db)
    db.close()
    clock = FixedClock()
    tokens = {'driver-a': {'kind': 'DRIVER', 'id': 'DRV006'},
              'driver-b': {'kind': 'DRIVER', 'id': 'DRV001'},
              'coordinator': {'kind': 'COORDINATOR', 'id': 'CO1', 'facility_id': 'FAC-JAI-01'},
              'other-facility': {'kind': 'COORDINATOR', 'id': 'CO2', 'facility_id': 'FAC-GGN-01'}}
    with TestClient(create_app(path, tokens, clock, .01)) as client:
        yield client, path, clock


def headers(token, key=None):
    return {'Authorization': 'Bearer ' + token, **({'Idempotency-Key': key} if key else {})}


def test_auth_and_validation(api):
    client, _, _ = api
    assert client.get('/v1/health').json() == {'status': 'ok'}
    assert client.get('/v1/driver/threads/THR001').status_code == 401
    assert client.get('/v1/driver/threads/THR001', headers=headers('driver-b')).status_code == 404
    assert client.get('/v1/facilities/FAC-JAI-01/options?shipment_id=SHP1006', headers=headers('driver-b')).status_code == 404
    assert client.get('/v1/facilities/FAC-JAI-01/options?shipment_id=SHP1006', headers=headers('other-facility')).status_code == 404
    assert client.get('/v1/escalations', headers=headers('driver-a')).status_code == 403
    body = {'driver_id': 'DRV006', 'message_id': 'message01', 'text': 'x' * 2001}
    response = client.post('/v1/driver/messages', json=body, headers=headers('driver-a', 'message01'))
    assert response.status_code == 422 and response.json()['error']['code'] == 'VALIDATION_ERROR'
    assert client.post('/v1/holds', json={'option_id': 'x'}, headers=headers('driver-a')).status_code == 422


def test_hold_confirm_and_retry(api):
    client, _, _ = api
    options = client.get('/v1/facilities/FAC-JAI-01/options?shipment_id=SHP1006', headers=headers('driver-a')).json()['options']
    assert options
    payload = {'option_id': options[0]['option_id']}
    first = client.post('/v1/holds', json=payload, headers=headers('driver-a', 'hold-key-1'))
    assert first.status_code == 200 and first.json()['status'] == 'HELD'
    assert client.post('/v1/holds', json=payload, headers=headers('driver-a', 'hold-key-1')).json() == first.json()
    hold_id = first.json()['hold_id']
    assert client.post(f'/v1/holds/{hold_id}/confirm', headers=headers('driver-b', 'confirm01')).status_code == 404
    confirmed = client.post(f'/v1/holds/{hold_id}/confirm', headers=headers('driver-a', 'confirm01'))
    assert confirmed.json()['status'] in ('CONFIRMED', 'PENDING_CONFIRMATION')
    assert client.post(f'/v1/holds/{hold_id}/confirm', headers=headers('driver-a', 'confirm01')).json() == confirmed.json()


def test_message_retry_and_coordinator_scope(api):
    client, _, _ = api
    body = {'driver_id': 'DRV006', 'thread_id': 'THR001', 'message_id': 'message01', 'text': 'What is my appointment status?'}
    first = client.post('/v1/driver/messages', json=body, headers=headers('driver-a', 'message01'))
    assert first.status_code == 200
    again = client.post('/v1/driver/messages', json=body, headers=headers('driver-a', 'message01'))
    assert again.json() == first.json()
    assert client.post('/v1/driver/messages', json={**body, 'text': 'Different text'}, headers=headers('driver-a', 'message01')).status_code == 409
    assert client.get('/v1/driver/threads/THR001', headers=headers('driver-a')).status_code == 200
    assert client.post('/v1/appointments/APT1013A/approve', json={}, headers=headers('other-facility', 'approve01')).status_code == 404


def test_expiry_worker(api):
    import time
    client, path, clock = api
    options = client.get('/v1/facilities/FAC-JAI-01/options?shipment_id=SHP1006', headers=headers('driver-a')).json()['options']
    held = client.post('/v1/holds', json={'option_id': options[0]['option_id']}, headers=headers('driver-a', 'sweep-key')).json()
    clock.advance(timedelta(minutes=16))
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        with sqlite3.connect(path) as db:
            state = db.execute('SELECT state FROM slot_holds WHERE hold_id=?', (held['hold_id'],)).fetchone()[0]
            pending = db.execute("SELECT status FROM pending_confirmations WHERE appointment_id='APT1013A'").fetchone()
        if state == 'EXPIRED' and pending and pending[0] == 'EXPIRED':
            break
        time.sleep(.02)
    assert state == 'EXPIRED'
    assert pending[0] == 'EXPIRED'


def test_coordinator_actions(api):
    client, path, _ = api
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO escalations (escalation_id, driver_id, shipment_id, facts_json, attempts_json, reason, suggested_actions, status, created_at) VALUES ('ESC-API', 'DRV006', 'SHP1006', '{}', '[]', 'Needs review', '[]', 'OPEN', '2026-08-04T16:30:00+05:30')")
    assert any(e['escalation_id'] == 'ESC-API' for e in client.get('/v1/escalations', headers=headers('coordinator')).json())
    assert client.post('/v1/escalations/ESC-API/resolve', json={'reason': 'Handled'}, headers=headers('other-facility', 'resolve01')).status_code == 404
    response = client.post('/v1/escalations/ESC-API/resolve', json={'reason': 'Handled'}, headers=headers('coordinator', 'resolve01'))
    assert response.json()['status'] == 'RESOLVED'
    assert client.post('/v1/escalations/ESC-API/resolve', json={'reason': 'Handled'}, headers=headers('coordinator', 'resolve01')).json() == response.json()
    assert client.post('/v1/escalations/ESC-API/resolve', json={'reason': 'Changed'}, headers=headers('coordinator', 'resolve01')).status_code == 409
    approved = client.post('/v1/appointments/APT1013A/approve', json={}, headers=headers('coordinator', 'approve01'))
    assert approved.status_code == 200
    assert client.post('/v1/appointments/APT1013A/approve', json={}, headers=headers('coordinator', 'approve01')).json() == approved.json()


def test_review_access_and_idempotency_header(api):
    client, _, _ = api
    options = client.get('/v1/facilities/FAC-JAI-01/options?shipment_id=SHP1006', headers=headers('driver-a')).json()['options']
    payload = {'option_id': options[0]['option_id']}
    # Another driver and another facility cannot hold this option.
    assert client.post('/v1/holds', json=payload, headers=headers('driver-b', 'hold-key-2')).status_code == 404
    assert client.post('/v1/holds', json=payload, headers=headers('other-facility', 'hold-key-3')).status_code == 404
    held = client.post('/v1/holds', json=payload, headers=headers('driver-a', 'hold-key-4')).json()
    hold_id = held['hold_id']
    # State changes without the header are refused with the standard error shape.
    for call in (lambda: client.post(f'/v1/holds/{hold_id}/confirm', headers=headers('driver-a')),
                 lambda: client.delete(f'/v1/holds/{hold_id}', headers=headers('driver-a')),
                 lambda: client.post('/v1/holds', json=payload, headers=headers('driver-a')),
                 lambda: client.post('/v1/escalations/X/resolve', json={'reason': 'r'}, headers=headers('coordinator'))):
        response = call()
        assert response.status_code == 422 and response.json()['error']['code'] == 'VALIDATION_ERROR'
    assert client.delete(f'/v1/holds/{hold_id}', headers=headers('driver-b', 'release01')).status_code == 404
    released = client.delete(f'/v1/holds/{hold_id}', headers=headers('driver-a', 'release01'))
    assert released.status_code == 200
    assert client.delete(f'/v1/holds/{hold_id}', headers=headers('driver-a', 'release01')).json() == released.json()


def test_review_message_identity_and_reject(api):
    client, _, _ = api
    body = {'driver_id': 'DRV006', 'thread_id': 'THR001', 'message_id': 'message02', 'text': 'Status please'}
    assert client.post('/v1/driver/messages', json=body, headers=headers('driver-b', 'message02')).status_code == 403
    assert client.post('/v1/driver/messages', json={**body, 'driver_id': 'DRV001'}, headers=headers('driver-b', 'message03')).status_code == 404
    assert client.post('/v1/driver/messages', json={**body, 'extra': 1}, headers=headers('driver-a', 'message04')).status_code == 422
    assert client.post('/v1/driver/messages', json=body, headers=headers('coordinator', 'message05')).status_code == 403
    rejected = client.post('/v1/appointments/APT1013A/reject', json={'reason': 'No capacity'}, headers=headers('coordinator', 'reject01'))
    assert rejected.status_code == 200
    assert client.post('/v1/appointments/APT1013A/reject', json={'reason': 'No capacity'}, headers=headers('coordinator', 'reject01')).json() == rejected.json()


def _say(client, token, driver, thread, n, text):
    r = client.post('/v1/driver/messages', headers=headers(token, f'k-{thread}-{n}'),
                    json={'driver_id': driver, 'thread_id': thread, 'message_id': f'm-{thread}-{n}', 'text': text})
    assert r.status_code == 200, r.text
    return r.json()


def test_question_naming_a_slot_never_books_it(api):
    """Asking about or comparing slots is not a choice: nothing is held or booked until the driver picks."""
    client, path, clock = api
    clock._now = clock._now.replace(hour=9, minute=34)
    r = _say(client, 'driver-a', 'DRV006', 'THR001', 1, 'Traffic after Shahpura. Reaching around 11:20. Any slot after 12?')
    r = _say(client, 'driver-a', 'DRV006', 'THR001', 2, '11:20 am')
    r = _say(client, 'driver-a', 'DRV006', 'THR001', 3, '12 pm')
    assert r['kind'] == 'OPTIONS' and r['options']
    first = r['options'][0]
    start, dock = first['start'][11:16].lstrip('0'), first['dock']
    db = sqlite3.connect(path)
    before = (db.execute('SELECT count(*) FROM appointments').fetchone()[0], db.execute('SELECT count(*) FROM slot_holds').fetchone()[0])
    for text in (f'Is {dock} at {start} better than {dock} at {start}?', f'Which is faster, {dock} at {start} or option 2?',
                 f'Can you compare {dock} at {start} with the others?', f'{dock} at {start}?'):
        reply = _say(client, 'driver-a', 'DRV006', 'THR001', 10 + len(text), text)
        assert reply['kind'] in ('OPTIONS', 'ASK', 'REFUSED'), (text, reply)
        assert reply['kind'] not in ('CONFIRMED', 'PENDING_CONFIRMATION'), (text, reply)
        after = (db.execute('SELECT count(*) FROM appointments').fetchone()[0], db.execute('SELECT count(*) FROM slot_holds').fetchone()[0])
        assert after == before, (text, before, after)
    # An explicit choice by number still books.
    assert _say(client, 'driver-a', 'DRV006', 'THR001', 99, '1')['kind'] in ('CONFIRMED', 'PENDING_CONFIRMATION')
    db.close()


def test_escalation_without_a_shipment_reaches_the_drivers_facilities(api):
    """DRV006 has shipments at Jaipur and Gurugram and never says which: both coordinators see the case."""
    client, _, _ = api
    texts = ['Running late, ETA 2 pm', 'hmm', 'not sure', 'dunno', 'what']
    last = None
    for i, text in enumerate(texts):
        mid = f'noship-{i}'
        last = client.post('/v1/driver/messages', json={'driver_id': 'DRV006', 'message_id': mid, 'thread_id': 'THR-NOSHIP',
                                                        'text': text},
                           headers=headers('driver-a', mid)).json()
        if last['kind'] == 'ESCALATED':
            break
    assert last['kind'] == 'ESCALATED' and last['shipment_id'] is None
    for coordinator in ('coordinator', 'other-facility'):
        queue = client.get('/v1/escalations', headers=headers(coordinator)).json()
        assert last['escalation_id'] in [e['escalation_id'] for e in queue]
    resolved = client.post(f"/v1/escalations/{last['escalation_id']}/resolve", json={'reason': 'called the driver'},
                           headers=headers('coordinator', 'resolve-noship'))
    assert resolved.status_code == 200 and resolved.json()['status'] == 'RESOLVED'


def test_safety_cases_lead_the_coordinator_queue(api):
    client, _, _ = api
    for mid, text in (('queue-msg-1', 'I need a human please'), ('queue-msg-2', 'Accident on the highway, the cleaner is injured')):
        reply = client.post('/v1/driver/messages', json={'driver_id': 'DRV001', 'message_id': mid, 'thread_id': 'THR-Q' + mid,
                                                         'text': text}, headers=headers('driver-b', mid))
        assert reply.status_code == 200 and reply.json()['kind'] == 'ESCALATED', reply.text
    queue = [e for e in client.get('/v1/escalations', headers=headers('coordinator')).json() if e['status'] == 'OPEN']
    assert queue[0]['reason_code'] == 'SAFETY_EMERGENCY'


def test_ops_status_flags_open_safety_cases_for_coordinators_only(api):
    client, _, _ = api
    assert client.get('/v1/ops/status', headers=headers('driver-a')).status_code == 403
    before = client.get('/v1/ops/status', headers=headers('coordinator')).json()
    client.post('/v1/driver/messages', json={'driver_id': 'DRV001', 'message_id': 'ops-safety-1', 'thread_id': 'THR-OPS',
                                             'text': 'Accident, driver injured'}, headers=headers('driver-b', 'ops-safety-1'))
    after = client.get('/v1/ops/status', headers=headers('coordinator')).json()
    assert after['open_safety_cases'] == before['open_safety_cases'] + 1
    assert after['status'] == 'attention' and any('safety' in a for a in after['attention'])


def test_ops_eval_runs_the_labelled_set(api):
    client, _, _ = api
    r = client.post('/v1/ops/eval', headers=headers('coordinator', 'ops-eval-1'))
    assert r.status_code == 200
    body = r.json()
    assert body['cases'] >= 50 and body['false_certainty'] == 0 and body['backend'] == 'rules'
