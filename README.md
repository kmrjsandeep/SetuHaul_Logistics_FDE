# SetuHaul Driver Exception Service

## Team

- Sandeep Kamarajugadda
- Shiva Krishna Shrigiri

## Evals, guardrails and monitoring

**Evals**
- 52 labelled driver messages in `setuhaul/evals/driver_messages.json`: English and Hinglish, vague or ambiguous times, ranges, slot picks, time windows, prompt-injection attempts, safety and out-of-scope messages.
- Results (1 December 2026): rules alone **39/52** fully correct; rules plus Gemini on the live site **44/52**; **0** wrong values marked HIGH confidence in either. The eval caught the model guessing AM/PM for "ETA 12:45"; that is now blocked and tested.
- Run it: `python scripts/run_evals.py` (local, rules or the configured model), or `POST /v1/ops/eval` with a coordinator key on the live site.
- A test fails if the rules-only score drops below its recorded baseline or if any wrong value is ever marked HIGH confidence.

**Guardrails**
- Bookings are decided by code, never by the model. The model only fills fields the rules left empty, after range checks, never at HIGH confidence, and never answers an open AM/PM question.
- The model sees masked text only (names, phone and vehicle numbers removed); instruction-like messages are never sent; any model error falls back to the rules.
- Safety reports (accident, injury, unsafe vehicle) and out-of-scope requests (penalties, compensation, hazardous loads) go straight to a person and stop automatic booking. Contradictory facts send picks to warehouse approval.
- Access is scoped per driver and per facility; requests are rate-limited (Redis); a test scans the code for SQL built from strings.

**Observability and monitoring**
- **LangSmith** (project `setuhaul`): every model call is traced (masked text, fields returned and used, timing, errors) and every eval run is logged. Dashboard: https://smith.langchain.com/o/1f38ad04-3b02-41fa-8158-54f72b5b1702/a/setuhaul/dashboards/projects/a79fb0fc-f4d1-4c93-b133-1e1d34a30669 (needs access to the SetuHaul LangSmith workspace). Enabled by `LANGSMITH_API_KEY`; a tracing failure never affects a chat.
- **Ops status:** `GET /v1/ops/status` (coordinator key) shows open safety cases, hand-offs past their response time, pending approvals, and today's model calls, gaps filled and fallbacks; it returns `attention` with reasons.
- **Health:** `GET /v1/health/deep` checks the database and Redis. Every request is logged as structured JSON with a request id; model fallbacks are logged with their HTTP status.

## Live demo and library versions

- Live: https://setuhaul-logistics.vercel.app (Vercel, Mumbai region; Postgres on Neon, Redis on Upstash, Google Gemini for message reading).
- Python 3.12 (Vercel) / 3.11+ locally.
- Runtime: fastapi 0.115.12, pydantic 2.11.5, httpx 0.28.1, psycopg[binary] 3.3.9, redis 8.2.0, tzdata 2025.2.
- Development and tests: uvicorn 0.34.2, pytest 8.3.5, pytest-cov 6.1.1, fakeredis 2.41.0.
- One command to test everything: `scripts/test.sh` (after `pip install -r requirements-dev.txt`).

The service handles driver delay conversations, checks dock capacity, holds a selected time and confirms or sends special cases to a coordinator. It includes a local web page, JSON API, booking event history, scenario replay and an advisory scheduling tool. It runs on the supplied synthetic snapshot, not live operations. Production storage is Postgres with Redis for shared rate limits and job locks, hosted on Vercel; SQLite remains available for quick local runs, and the same booking code and tests run on both. Start with the [submission pack](SUBMISSION.md), [client readout](deliverables/06_client_readout.md) and [architecture](ARCHITECTURE.md).

## Setup and run

Python 3.11 or newer is required. Use the project-local environment and pinned packages:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python scripts/reset_db.py
```

To run against Postgres instead of SQLite, set `DATABASE_URL` and load the snapshot once (idempotent):

```sh
DATABASE_URL=postgresql://user@host/db .venv/bin/python scripts/seed_postgres.py
```

## Hosted deployment

The service is deployed on Vercel (Python runtime, Mumbai region) with Neon Postgres as the system of record and Upstash Redis. See [deploy guide](docs/deploy_vercel.md) for environment variables, the one-time database bootstrap and the daily expiry job. Postgres keeps the same guarantees as SQLite: every booking change runs in one transaction under a transaction-scoped advisory lock, re-checks capacity inside it, and the partial unique indexes refuse a second active booking for a slot or shipment.

Reset replaces `data/runtime/setuhaul.db` and its local changes. Stop the server first. The source snapshot remains unchanged. To run tests, scenarios, the optional comparison and the local page, follow the five commands in [SUBMISSION.md](SUBMISSION.md). The page and API listen only on `127.0.0.1:8000`. Set `SETUHAUL_API_TOKENS` to a JSON mapping of private bearer tokens to driver or facility-scoped coordinator identities before starting `scripts/run_api.sh`; no tokens are configured by default. The submission pack has synthetic local demonstration identities. These static tokens and plain HTTP are suitable only for local use.

The clock defaults to 4 August 2026, 16:30 Asia/Kolkata for repeatable demonstrations. It does not advance with wall time; a live deployment needs a real clock. The API starts a 15-second sweep for expired holds and pending requests, but expiry follows the configured clock.

## Booking and human decisions

Options reserve nothing. Selection checks availability and holds a time for five minutes; confirmation checks again. An ordinary valid change is confirmed automatically. Starts after the facility's last new start time, reefer or heavy-dock changes, CRITICAL loads require a person. Contradictory facts also require approval (a claimed arrival with no gate check-in, or an arrival far earlier than tracking). Pending requests expire after 15 minutes. While a higher-priority load is weighing slots, lower-priority drivers see them last and marked. Safety reports (accident, injury, unsafe vehicle) and out-of-scope requests (penalties, compensation, hazardous loads) go straight to a coordinator and stop automatic booking; the chat answers "which is faster?" from the option data. Priority never displaces confirmed, held or in-progress work; the first successful confirmation wins. Gurugram lacks operating and dock rules, so cases there go to a coordinator without automatic offers. The schedule tool provides proposals only and is not connected to chat.

Every changing API request needs an `Idempotency-Key`; a repeated chat also needs the same `message_id`. Drivers can access their own shipments; coordinators are scoped to their facility. See [conversation details](docs/conversation_agent.md), [booking states](docs/booking_states.md), and [security review](docs/security_review.md). Local rules interpret messages by default. An optional hosted model (Google Gemini: `SETUHAUL_LLM=gemini`, `GEMINI_API_KEY`, `SETUHAUL_LLM_MODEL` such as `gemini-2.5-flash`; or Anthropic: `SETUHAUL_LLM=anthropic`, `ANTHROPIC_API_KEY`, `SETUHAUL_LLM_MODEL`) can read what the rules miss. It receives masked text, the schema and the current time only. Its answers fill gaps only, never override the rules, are range-checked and never marked high confidence; any error falls back to the rules. Booking decisions remain in deterministic code. Tests mock the backend.

## Evidence and limitations

The [scenario metrics](deliverables/04_scenario_run/metrics.md) and [integrity proof](deliverables/05_integrity_proof.md) describe the measured runs and their limits. The sample contains 2 facilities, 9 docks and 21 shipments, not the full operating scale. No live GPS or actual rescheduled gate-to-dock waiting measurements are available. Safety-message detection, contradictory-data flagging, priority ordering across chats, hand-off alerts, real data, warehouse rules, monitoring, stronger identity than static tokens, retention and scale testing are needed before live use; see the [client readout](deliverables/06_client_readout.md).

## Pinned direct libraries

| Library | Version | Used for |
| --- | --- | --- |
| fastapi | 0.115.12 | API |
| pydantic | 2.11.5 | input and model validation |
| httpx | 0.28.1 | optional hosted language model |
| psycopg[binary] | 3.3.9 | Postgres |
| redis | 8.2.0 | Redis |
| tzdata | 2025.2 | time zones |
| uvicorn | 0.34.2 | local server (dev) |
| pytest | 8.3.5 | tests (dev) |
| pytest-cov | 6.1.1 | coverage (dev) |
| fakeredis | 2.41.0 | Redis tests (dev) |

Indirect dependencies are not pinned. `scripts/test.sh` runs the suite on SQLite; `SETUHAUL_TEST_PG=postgresql://user@host/postgres scripts/test.sh` additionally runs the booking, conversation, API and 200-round race tests on a real Postgres (each test gets its own database cloned from a template). `shasum -a 256 -c docs/source_checksums.txt` checks the source files.
