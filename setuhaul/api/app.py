"""Local HTTP interface for the driver exception service."""
import asyncio
import hashlib
import hmac
import json
import logging
import os
import uuid
from contextlib import asynccontextmanager, closing
from datetime import date, datetime
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from setuhaul import booking, cache, observability
from setuhaul.clock import FixedClock
from setuhaul.config import ESCALATION_RESPONSE_SLA, RUNTIME_DB
from setuhaul.conversation.agent import DriverAgent, _hash
from setuhaul.db.connection import connect, database_url

ID = Annotated[str, Field(min_length=1, max_length=64, pattern=r'^[A-Za-z0-9_.:-]+$')]
Key = Annotated[str, Field(min_length=8, max_length=128, pattern=r'^[A-Za-z0-9_.:-]+$')]
# Serverless hosts (Vercel) run no background tasks: expiry runs on requests and on the cron endpoint.
SERVERLESS = bool(os.environ.get('VERCEL'))
DRIVER_MESSAGES_PER_MINUTE = int(os.environ.get('SETUHAUL_DRIVER_MESSAGES_PER_MINUTE', '20'))
SWEEP_EVERY_SECONDS = 15
MAX_BODY_BYTES = 16 * 1024  # a chat message is at most 2000 characters; nothing legitimate is larger
log = logging.getLogger('setuhaul.api')
if not log.handlers:
    log.addHandler(logging.StreamHandler())
log.setLevel(logging.INFO)
log.propagate = False

class BodyLimitMiddleware:
    """Bound received HTTP body bytes before handing a request to the application."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            await self.app(scope, receive, send)
            return
        chunks = []
        size = 0
        while True:
            event = await receive()
            if event['type'] == 'http.disconnect':
                return
            chunk = event.get('body', b'')
            size += len(chunk)
            if size > MAX_BODY_BYTES:
                response = JSONResponse(status_code=413, content={'error': {'code': 'REQUEST_TOO_LARGE', 'message': 'Request could not be completed.'}})
                await response(scope, receive, send)
                return
            chunks.append(chunk)
            if not event.get('more_body', False):
                break
        body = b''.join(chunks)
        delivered = False

        async def replay():
            nonlocal delivered
            if not delivered:
                delivered = True
                return {'type': 'http.request', 'body': body, 'more_body': False}
            return await receive()

        await self.app(scope, replay, send)


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid')

class Message(Input):
    driver_id: ID
    thread_id: ID | None = None
    message_id: ID
    text: str = Field(min_length=1, max_length=2000)

class Hold(Input):
    option_id: ID

class Decision(Input):
    reason: str = Field(min_length=1, max_length=300)

class Approval(Input):
    warehouse_ref: ID | None = None

class Principal(BaseModel):
    kind: str
    id: ID
    facility_id: ID | None = None


def create_app(db_path: str | Path = RUNTIME_DB, tokens: dict | None = None, clock=None, sweep_interval: float = 15):
    clock = clock or FixedClock()
    # Token map is supplied at runtime, never stored in the repository.
    token_map = tokens if tokens is not None else json.loads(os.environ.get('SETUHAUL_API_TOKENS', '{}'))
    principals = {token: Principal.model_validate(value) for token, value in token_map.items()}
    if any(not token or p.kind not in ('DRIVER', 'COORDINATOR') or (p.kind == 'COORDINATOR' and not p.facility_id) for token, p in principals.items()):
        raise ValueError('Invalid API token configuration')

    async def sweep_loop():
        while True:
            try:
                with closing(connect(db_path)) as db:
                    booking.sweep(db, clock=clock)
            except Exception:
                log.error(json.dumps({'event': 'sweep_failed'}))
            await asyncio.sleep(sweep_interval)

    local_limits = cache.Memory()  # fallback store for this app instance when Redis is not configured

    def maybe_sweep():
        # Expire holds and pending requests and deliver notices at most every 15 s across all instances.
        if not cache.run_once('sweep', SWEEP_EVERY_SECONDS, local_limits):
            return False
        try:
            with closing(connect(db_path)) as db:
                booking.sweep(db, clock=clock)
            return True
        except Exception:
            log.error(json.dumps({'event': 'sweep_failed'}))
            return False

    def bearer_matches(header_value, secret_name):
        secret = os.environ.get(secret_name, '')
        supplied = header_value[7:] if header_value and header_value.startswith('Bearer ') else ''
        return bool(secret) and hmac.compare_digest(secret, supplied)

    @asynccontextmanager
    async def lifespan(app):
        if SERVERLESS:
            yield
            return
        task = asyncio.create_task(sweep_loop())
        yield
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    app = FastAPI(lifespan=lifespan)

    @app.middleware('http')
    async def request_log(request, call_next):
        request_id = uuid.uuid4().hex
        declared = request.headers.get('content-length', '')
        try:
            if 'chunked' in request.headers.get('transfer-encoding', '').lower():
                response = JSONResponse(status_code=411, content={'error': {'code': 'LENGTH_REQUIRED', 'message': 'Request could not be completed.'}})
            elif declared and (not declared.isdigit() or int(declared) > MAX_BODY_BYTES):
                response = JSONResponse(status_code=413, content={'error': {'code': 'REQUEST_TOO_LARGE', 'message': 'Request could not be completed.'}})
            else:
                response = await call_next(request)
        except Exception as exc:
            # Server-side only: the error type and stack, never sent to the client.
            log.exception(json.dumps({'event': 'unhandled_error', 'request_id': request_id, 'error_type': type(exc).__name__}))
            response = JSONResponse(status_code=500, content={'error': {'code': 'INTERNAL_ERROR', 'message': 'Request could not be completed.'}})
        response.headers['X-Request-ID'] = request_id
        log.info(json.dumps({'event': 'request', 'request_id': request_id, 'method': request.method, 'route': getattr(request.scope.get('route'), 'path', 'unmatched'), 'status': response.status_code}))
        return response

    app.add_middleware(BodyLimitMiddleware)

    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        return JSONResponse(status_code=exc.status_code, content={'error': {'code': str(exc.detail), 'message': 'Request could not be completed.'}})

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        return JSONResponse(status_code=422, content={'error': {'code': 'VALIDATION_ERROR', 'message': 'Invalid request.'}})

    def auth(authorization: Annotated[str | None, Header()] = None):
        supplied = authorization[7:] if authorization and authorization.startswith('Bearer ') else ''
        for token, principal in principals.items():
            if hmac.compare_digest(token, supplied):
                return principal
        raise HTTPException(401, 'UNAUTHORIZED')

    def driver(p=Depends(auth)):
        if p.kind != 'DRIVER':
            raise HTTPException(403, 'FORBIDDEN')
        return p

    def coordinator(p=Depends(auth)):
        if p.kind != 'COORDINATOR':
            raise HTTPException(403, 'FORBIDDEN')
        return p

    def actor(p):
        return booking.Actor(kind=p.kind, id=p.id)

    def scoped(db, p, shipment_id):
        row = db.execute('SELECT driver_id, destination_facility_id FROM shipments WHERE shipment_id=?', (shipment_id,)).fetchone()
        if not row or (p.kind == 'DRIVER' and row[0] != p.id) or (p.kind == 'COORDINATOR' and row[1] != p.facility_id):
            raise HTTPException(404, 'NOT_FOUND')

    def result(value):
        if value.status == 'NOT_ALLOWED':
            raise HTTPException(404, 'NOT_FOUND')
        if value.status == 'IDEMPOTENCY_CONFLICT':
            raise HTTPException(409, 'IDEMPOTENCY_CONFLICT')
        return value

    web_dir = Path(__file__).resolve().parent.parent / 'web'
    app.mount('/web', StaticFiles(directory=web_dir), name='web')

    @app.get('/')
    def web_page():
        return FileResponse(web_dir / 'index.html')

    @app.get('/v1/me')
    def me(p=Depends(auth)):
        return p

    @app.get('/v1/coordinator/day')
    def coordinator_day(day: date, p=Depends(coordinator)):
        with closing(connect(db_path)) as db:
            db.row_factory = __import__('sqlite3').Row
            def rows(query, args):
                return [dict(row) for row in db.execute(query, args)]
            facility = p.facility_id
            day_text = day.isoformat()
            docks = rows('SELECT dock_id, dock_code FROM docks WHERE facility_id=? ORDER BY dock_code', (facility,))
            bookings = rows("""SELECT a.appointment_id, a.shipment_id, a.appointment_status, s.dock_id,
                s.slot_start_ts AS start, s.slot_end_ts AS end, pc.expires_at, pc.reason
                FROM appointments a JOIN appointment_slots s ON s.slot_id=a.slot_id
                LEFT JOIN pending_confirmations pc ON pc.appointment_id=a.appointment_id
                WHERE s.facility_id=? AND substr(s.slot_start_ts,1,10)=? AND a.is_current=1
                AND a.appointment_status IN ('CONFIRMED','IN_PROGRESS','PENDING_CONFIRMATION','COMPLETED')""", (facility, day_text))
            holds = rows("""SELECT h.shipment_id, h.expires_at, s.dock_id, s.slot_start_ts AS start, s.slot_end_ts AS end
                FROM slot_holds h JOIN appointment_slots s ON s.slot_id=h.slot_id
                WHERE s.facility_id=? AND substr(s.slot_start_ts,1,10)=? AND h.state='HELD' AND h.expires_at>?""", (facility, day_text, clock.now().isoformat()))
            blocked = rows("""SELECT dock_id, slot_start_ts AS start, slot_end_ts AS end, block_reason AS reason
                FROM appointment_slots WHERE facility_id=? AND substr(slot_start_ts,1,10)=? AND slot_status='BLOCKED'""", (facility, day_text))
            events = rows("""SELECT e.dock_id, e.event_start_ts AS start, e.event_end_ts AS end, e.reason, e.event_type
                FROM dock_status_events e JOIN docks d ON d.dock_id=e.dock_id
                WHERE d.facility_id=? AND substr(e.event_start_ts,1,10)<=?
                AND (e.event_end_ts IS NULL OR substr(e.event_end_ts,1,10)>=?) AND e.event_type!='REOPENED'""", (facility, day_text, day_text))
            return {'facility_id': facility, 'day': day_text, 'now': clock.now().isoformat(), 'docks': docks,
                    'bookings': bookings, 'holds': holds, 'blocked': blocked, 'dock_events': events}

    @app.get('/v1/clock')
    def service_clock(p=Depends(auth)):
        return {'now': clock.now().isoformat()}

    @app.get('/v1/ops/status')
    def ops_status(p=Depends(coordinator)):
        """What needs attention at this coordinator's facility, plus today's model counters. 'attention' lists the reasons."""
        now = clock.now()
        with closing(connect(db_path)) as db:
            open_cases = db.execute("""SELECT e.reason_code, e.created_at FROM escalations e LEFT JOIN shipments s ON s.shipment_id=e.shipment_id
                WHERE e.status='OPEN' AND (s.destination_facility_id=? OR (e.shipment_id IS NULL AND EXISTS (SELECT 1 FROM shipments d
                WHERE d.driver_id=e.driver_id AND d.destination_facility_id=? AND d.current_status NOT IN ('CANCELLED','COMPLETED'))))""",
                                    (p.facility_id, p.facility_id)).fetchall()
            pending = db.execute("""SELECT count(*) FROM appointments a JOIN appointment_slots sl ON sl.slot_id=a.slot_id
                JOIN docks d ON d.dock_id=sl.dock_id WHERE d.facility_id=? AND a.appointment_status='PENDING_CONFIRMATION'""",
                                 (p.facility_id,)).fetchone()[0]
        age = lambda t: (now - datetime.fromisoformat(t)).total_seconds() / 60
        safety = [c for c in open_cases if c[0] == 'SAFETY_EMERGENCY']
        stale = [c for c in open_cases if age(c[1]) > ESCALATION_RESPONSE_SLA.total_seconds() / 60]
        c = observability.counts(['llm_calls', 'llm_fallbacks', 'llm_filled_gap', 'safety_reports'])
        attention = []
        if safety:
            attention.append(f'{len(safety)} open safety case(s)')
        if stale:
            attention.append(f'{len(stale)} hand-off(s) waiting longer than {int(ESCALATION_RESPONSE_SLA.total_seconds() // 60)} min')
        if c['llm_calls'] >= 5 and c['llm_fallbacks'] / c['llm_calls'] > 0.2:
            attention.append('language model failing on more than 20% of calls today')
        return {'status': 'attention' if attention else 'ok', 'attention': attention, 'as_of': now.isoformat(),
                'open_handoffs': len(open_cases), 'open_safety_cases': len(safety), 'pending_approvals': pending,
                'model_today': c, 'langsmith': observability.langsmith_enabled()}

    @app.post('/v1/ops/eval')
    def ops_eval(p=Depends(coordinator)):
        """Run the labelled message set through the configured reader (rules, or rules plus the hosted model)."""
        from setuhaul import evals
        from setuhaul.llm import get_backend
        started = datetime.now().astimezone()
        report = evals.run(get_backend())
        summary = {k: report[k] for k in ('cases', 'fully_correct', 'accuracy', 'false_certainty', 'per_field')}
        summary['backend'] = os.environ.get('SETUHAUL_LLM', 'rules')
        summary['langsmith_run'] = observability.trace('message_reading_eval', 'chain', {'dataset': 'driver_messages.json'},
                                                       summary, started, datetime.now().astimezone(), tags=['eval'])
        summary['failures'] = [{'id': f['id'], 'wrong': {k: v for k, v in f['fields'].items() if not v['ok']}} for f in report['failures']]
        return summary

    @app.get('/v1/health')
    def health():
        return {'status': 'ok'}

    @app.get('/v1/health/deep')
    def deep_health():
        try:
            with closing(connect(db_path)) as db:
                db.execute('SELECT 1 FROM facilities LIMIT 1').fetchone()
            database = 'ok'
        except Exception:
            database = 'error'
        return {'status': 'ok' if database == 'ok' else 'degraded', 'database': database,
                'backend': 'postgres' if database_url() else 'sqlite', 'redis': cache.ping()}

    @app.get('/v1/internal/sweep')
    def cron_sweep(authorization: Annotated[str | None, Header()] = None):
        # Vercel Cron calls this with "Authorization: Bearer $CRON_SECRET".
        if not bearer_matches(authorization, 'CRON_SECRET'):
            raise HTTPException(401, 'UNAUTHORIZED')
        return {'swept': maybe_sweep()}

    @app.post('/v1/internal/bootstrap')
    def bootstrap(authorization: Annotated[str | None, Header()] = None):
        # One-time (idempotent) schema migration and snapshot load on Postgres.
        if not bearer_matches(authorization, 'BOOTSTRAP_TOKEN'):
            raise HTTPException(401, 'UNAUTHORIZED')
        url = os.environ.get('DATABASE_URL_UNPOOLED') or database_url()
        if not url:
            raise HTTPException(409, 'NOT_POSTGRES')
        import sys as _sys
        _sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts'))
        from seed_postgres import seed
        return {'seeded': seed(url)}

    @app.post('/v1/driver/messages')
    def message(body: Message, key: Annotated[Key, Header(alias='Idempotency-Key')], p=Depends(driver)):
        if p.id != body.driver_id:
            raise HTTPException(403, 'FORBIDDEN')
        if not cache.hit(f'driver:{p.id}', DRIVER_MESSAGES_PER_MINUTE, 60, local_limits):
            raise HTTPException(429, 'RATE_LIMITED')
        if SERVERLESS:
            maybe_sweep()
        # A missing thread is stable across retries of the same message.
        thread = body.thread_id or 'THR-' + hashlib.sha256((p.id + ':' + body.message_id).encode()).hexdigest()[:24]
        with closing(connect(db_path)) as db:
            owner = db.execute('SELECT driver_id FROM chat_threads WHERE thread_id=?', (thread,)).fetchone()
            if owner and owner[0] != p.id:
                raise HTTPException(404, 'NOT_FOUND')
            fingerprint = hashlib.sha256(body.model_dump_json().encode()).hexdigest()
            db.execute('BEGIN IMMEDIATE')
            stored = db.execute('SELECT request_hash FROM api_message_keys WHERE driver_id=? AND idempotency_key=?', (p.id, key)).fetchone()
            if stored and stored[0] != fingerprint:
                raise HTTPException(409, 'IDEMPOTENCY_CONFLICT')
            if not stored:
                db.execute('INSERT INTO api_message_keys VALUES (?,?,?)', (p.id, key, fingerprint))
            db.execute('COMMIT')
            prior = db.execute('SELECT text_hash, reply_json FROM conversation_turns WHERE conversation_id=? AND message_key=?', ('CNV-' + thread, body.message_id)).fetchone()
            if prior and prior[0] != _hash(body.text):
                raise HTTPException(409, 'IDEMPOTENCY_CONFLICT')
            if prior and prior[1]:
                return json.loads(prior[1])
            return DriverAgent(db, clock=clock).handle(p.id, thread, body.message_id, body.text)

    @app.get('/v1/driver/threads/{thread_id}')
    def thread(thread_id: ID, p=Depends(driver)):
        with closing(connect(db_path)) as db:
            row = db.execute('SELECT driver_id, shipment_id, thread_status FROM chat_threads WHERE thread_id=?', (thread_id,)).fetchone()
            if not row or row[0] != p.id:
                raise HTTPException(404, 'NOT_FOUND')
            state = DriverAgent(db, clock=clock).load_state(thread_id=thread_id)
            return {'thread_id': thread_id, 'shipment_id': row[1], 'status': row[2], 'conversation': state}

    @app.get('/v1/facilities/{facility_id}/options')
    def options(facility_id: ID, shipment_id: ID, earliest_arrival: datetime | None = None, p=Depends(auth)):
        with closing(connect(db_path)) as db:
            scoped(db, p, shipment_id)
            facility = db.execute('SELECT destination_facility_id FROM shipments WHERE shipment_id=?', (shipment_id,)).fetchone()[0]
            if facility != facility_id:
                raise HTTPException(404, 'NOT_FOUND')
            if earliest_arrival is not None and earliest_arrival.utcoffset() is None:
                raise HTTPException(422, 'VALIDATION_ERROR')
            return booking.offer_options(db, actor(p), shipment_id, earliest_arrival or clock.now(), clock=clock)

    @app.post('/v1/holds')
    def hold(body: Hold, key: Annotated[Key, Header(alias='Idempotency-Key')], p=Depends(auth)):
        with closing(connect(db_path)) as db:
            row = db.execute('SELECT shipment_id FROM booking_options WHERE option_id=?', (body.option_id,)).fetchone()
            if not row: raise HTTPException(404, 'NOT_FOUND')
            scoped(db, p, row[0])
            return result(booking.hold(db, body.option_id, actor(p), key, clock=clock))

    def hold_action(hold_id, key, p, operation):
        with closing(connect(db_path)) as db:
            row = db.execute('SELECT shipment_id FROM slot_holds WHERE hold_id=?', (hold_id,)).fetchone()
            if not row: raise HTTPException(404, 'NOT_FOUND')
            scoped(db, p, row[0])
            return result(operation(db, hold_id, actor(p), key, clock=clock))

    @app.post('/v1/holds/{hold_id}/confirm')
    def confirm(hold_id: ID, key: Annotated[Key, Header(alias='Idempotency-Key')], p=Depends(auth)):
        return hold_action(hold_id, key, p, booking.confirm)

    @app.delete('/v1/holds/{hold_id}')
    def release(hold_id: ID, key: Annotated[Key, Header(alias='Idempotency-Key')], p=Depends(auth)):
        return hold_action(hold_id, key, p, booking.release)

    @app.get('/v1/escalations')
    def escalations(p=Depends(coordinator)):
        with closing(connect(db_path)) as db:
            db.row_factory = __import__('sqlite3').Row
            # A case with no shipment yet (the driver never said which) is shown at every facility the driver has an
            # active shipment for. Safety cases come first.
            rows = db.execute("""SELECT e.* FROM escalations e LEFT JOIN shipments s ON s.shipment_id=e.shipment_id
                WHERE (s.destination_facility_id=? OR (e.shipment_id IS NULL AND EXISTS (SELECT 1 FROM shipments d
                WHERE d.driver_id=e.driver_id AND d.destination_facility_id=? AND d.current_status NOT IN ('CANCELLED','COMPLETED'))))
                ORDER BY CASE WHEN e.status='OPEN' AND e.reason_code='SAFETY_EMERGENCY' THEN 0 ELSE 1 END, e.created_at""",
                (p.facility_id, p.facility_id)).fetchall()
            return [dict(row) for row in rows]

    @app.post('/v1/escalations/{escalation_id}/resolve')
    def resolve(escalation_id: ID, body: Decision, key: Annotated[Key, Header(alias='Idempotency-Key')], p=Depends(coordinator)):
        with closing(connect(db_path)) as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT shipment_id, status FROM escalations WHERE escalation_id=?', (escalation_id,)).fetchone()
            if not row: raise HTTPException(404, 'NOT_FOUND')
            if not db.execute("""SELECT 1 FROM escalations e LEFT JOIN shipments s ON s.shipment_id=e.shipment_id
                WHERE e.escalation_id=? AND (s.destination_facility_id=? OR (e.shipment_id IS NULL AND EXISTS (SELECT 1 FROM shipments d
                WHERE d.driver_id=e.driver_id AND d.destination_facility_id=? AND d.current_status NOT IN ('CANCELLED','COMPLETED'))))""", (escalation_id, p.facility_id, p.facility_id)).fetchone():
                raise HTTPException(404, 'NOT_FOUND')
            scope = 'API-RESOLVE:' + p.id
            digest = hashlib.sha256(json.dumps([escalation_id, body.reason]).encode()).hexdigest()
            prior = db.execute('SELECT request_hash, response_json FROM idempotency_keys WHERE scope=? AND key=?', (scope, key)).fetchone()
            if prior:
                if prior[0] != digest: raise HTTPException(409, 'IDEMPOTENCY_CONFLICT')
                return json.loads(prior[1])
            if row[1] != 'OPEN': raise HTTPException(409, 'ILLEGAL_TRANSITION')
            db.execute("UPDATE escalations SET status='RESOLVED' WHERE escalation_id=?", (escalation_id,))
            db.execute('INSERT INTO escalation_resolutions VALUES (?,?,?,?,?)', (escalation_id, p.id, body.reason, clock.now().isoformat(), key))
            answer = {'escalation_id': escalation_id, 'status': 'RESOLVED'}
            db.execute('INSERT INTO idempotency_keys VALUES (?,?,?,?,?)', (scope, key, digest, json.dumps(answer), clock.now().isoformat()))
            db.execute('COMMIT')
            return answer

    def appointment_action(appointment_id, key, p, operation, **kwargs):
        with closing(connect(db_path)) as db:
            row = db.execute('SELECT shipment_id FROM appointments WHERE appointment_id=?', (appointment_id,)).fetchone()
            if not row: raise HTTPException(404, 'NOT_FOUND')
            scoped(db, p, row[0])
            return result(operation(db, appointment_id, actor(p), key, clock=clock, **kwargs))

    @app.post('/v1/appointments/{appointment_id}/approve')
    def approve(appointment_id: ID, body: Approval, key: Annotated[Key, Header(alias='Idempotency-Key')], p=Depends(coordinator)):
        return appointment_action(appointment_id, key, p, booking.approve, warehouse_ref=body.warehouse_ref)

    @app.post('/v1/appointments/{appointment_id}/reject')
    def reject(appointment_id: ID, body: Decision, key: Annotated[Key, Header(alias='Idempotency-Key')], p=Depends(coordinator)):
        return appointment_action(appointment_id, key, p, booking.reject, reason=body.reason)

    return app

app = create_app()
