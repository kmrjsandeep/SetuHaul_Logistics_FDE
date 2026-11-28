# Security review (U12)

Reviewed 2026-11-25 against the code at the end of task U12. Every claim below is backed by a test in
`tests/integration/test_security.py` or `tests/regression/test_regressions.py` unless it says "by inspection".
Plain summary: the checks exercised SQL injection and cross-driver access, and inspected the local binding configuration. They do not establish that all attacks or network exposure are impossible. Gaps are listed at the end.

## 1. SQL injection
- **Rule:** every database call uses a fixed SQL string and passes values as bound parameters (`?`).
- **Grep check:** `grep -rnE "f['\"].*(SELECT|INSERT|UPDATE|DELETE|WHERE)|\.format\(" setuhaul --include='*.py'` has one hit, `conversation/agent.py` line 580, which fills a facility name into a question sentence for the driver; it is not SQL.
- **Additional check (test):** `test_every_sql_statement_is_a_constant_string` reads every `.py` file in `setuhaul/` as a syntax tree and fails if any
  `execute()` or SQL helper (`_row`, `_rows`, `rows`) receives anything but a fixed string, subject to name-based exceptions. It does not prove that arbitrary future SQL is parameterised. Allowed exceptions:
  - `PRAGMA busy_timeout={int(...)}` in `db/connection.py`: a number from our own config, cast to an integer.
  - The migration runner executes our own `.sql` files shipped in the repository.
  - `undelivered_notices()` joins two fixed fragments (`" AND driver_id=?"`, `" ORDER BY ..."`); the driver id is bound.
  - `COMMIT` / `ROLLBACK` chosen between two constants.
- **Behaviour tests:** `'; DROP TABLE appointments; --`, `x'); DELETE FROM drivers; --`, `" OR 1=1 --` sent as chat text change no rows;
  the same strings in thread ids, driver ids and idempotency keys are refused with 422 (ids and keys allow only letters, digits `_ . : -`).

## 2. Prompt injection through driver text
- Driver text is data. The default parser is local rules. It cannot run SQL or call tools; the agent's steps (identify, read, offer, hold, confirm) are fixed code.
- `looks_like_injection()` flags role claims ("System:", "developer mode"), "ignore/forget/bypass ... instructions or policy", `drop table`, `;--`. Flagged text gives no booking intent and a clarifying question instead.
- A real defect in an earlier version (role impersonation produced a HIGH-confidence booking intent) was fixed in U05; it now has a regression test.
- Tests: seven hostile messages sent through the API each leave appointments, holds, drivers, shipments and the audit log unchanged, never return CONFIRMED or PENDING, and never mention another driver.
- Optional hosted model (off by default, see the data-flow section below): flagged text is never sent; text is masked first; the reply is validated and currently discarded in favour of the local result. A model can never decide a booking.
- Limit: the injection detector is a pattern list, so unusual phrasing may slip past it. The fixed code checks structured guesses, and booking needs an explicit option pick; these checks do not establish that every possible attack is safe.

## 3. Access control (drivers vs facilities)
- Every route except `/v1/health`, the page and its static files needs `Authorization: Bearer <token>`. Tokens map to a driver or to a coordinator tied to one facility, supplied at start-up through `SETUHAUL_API_TOKENS`. Compared with `hmac.compare_digest`.
- A driver can only post as themselves (403 otherwise), read only their own threads (404 for another driver's), and see, hold, release or confirm only options for their own shipments.
- Coordinators only see and act on shipments, escalations and appointments of their own facility; a coordinator from another facility gets 404, not 403, so existence is not revealed.
- Drivers get 403 on every coordinator route (day view, escalations, approve, reject, resolve).
- Tests: `test_no_token_or_wrong_token_is_refused_everywhere`, `test_driver_cannot_act_as_another_driver_or_coordinator`, `test_driver_cannot_read_or_hijack_another_drivers_thread`, `test_coordinator_of_another_facility_sees_and_changes_nothing`, plus the earlier cross-driver tests in `test_api.py`.

## 4. Input size and shape
- Message text: 1 to 2000 characters. Ids 1 to 64 characters, keys 8 to 128, reasons up to 300; unknown JSON fields are refused.
- **Defect found and fixed:** the body itself had no limit, so a very large request would be read before validation. Requests declaring more than 16 KB get 413; chunked uploads get 411. The ASGI boundary also counts received bytes before parsing, including when Content-Length is missing or inaccurate. Regression test: `test_regression_oversized_request_body_was_read_in_full`.
- Not done: no rate limiting per driver or per token (see gaps).

## 5. Secrets
- A limited pattern scan: `test_no_secrets_in_tracked_files` scans eligible tracked files for key patterns (`sk-ant-...`, AWS keys, private-key blocks, an `ANTHROPIC_API_KEY=` assignment) and for `.env` or `.db` files. The scan excludes some file types and large files, so it cannot prove that no secrets exist. `.env` is in `.gitignore`.
- `GEMINI_API_KEY`, `GOOGLE_API_KEY` and `ANTHROPIC_API_KEY` appear only in `setuhaul/llm/__init__.py`, read from the environment at call time, never written, logged or stored (test: `test_api_key_is_read_only_from_the_environment`). A hosted backend runs only when `SETUHAUL_LLM` names it and a key and `SETUHAUL_LLM_MODEL` are set. Its output only fills fields the rules left empty, after range checks, at no more than MEDIUM confidence.
- API tokens come from `SETUHAUL_API_TOKENS` at start-up; none are enabled by default.
- **Defect found and fixed:** 414 scratch files from test runs (`.pytest-u09*`, `.pytest-u17*`, including SQLite files built from the synthetic snapshot) were committed. They hold no secrets, but do not belong in the repository. They are removed and `.pytest-*/` is ignored; regression test `test_regression_scratch_test_folders_were_committed_to_git`.

## 6. Network binding
- `scripts/run_api.sh` starts uvicorn with `--host 127.0.0.1 --port 8000 --no-access-log`; `BIND_HOST = "127.0.0.1"` in config. A test fails if `0.0.0.0` appears anywhere in code or scripts.
- Limit: the page and API use plain HTTP and static tokens. That is acceptable only on one machine. A shared deployment needs HTTPS, real sign-in and token rotation (also in the README).

## 7. Error leakage
- All errors are `{"error": {"code", "message"}}` with a fixed message. Unexpected exceptions become a 500 `INTERNAL_ERROR` with no trace, path or SQL. Test: `test_errors_never_leak_internals` forces an exception containing a path and SQL and checks none of it reaches the client. Validation errors do not echo the submitted values.
- Missing and forbidden objects use 404 where existence would otherwise leak.

## 8. Logging and personal data
- One JSON line per request: request id, method, route template, status. No names, phones, vehicle numbers, message text, tokens, query strings or driver ids. Test: `test_logs_hold_no_personal_data`. Uvicorn access logging is switched off because it would print URLs.
- The sweeper logs only `sweep_failed`. Library loggers are not changed; do not enable DEBUG HTTP client logging in production.
- Limit: audit events in the database (`booking_events`) carry actor ids and reasons, not phone numbers.

## 9. Dependencies (pinned in `requirements.txt`, installed versions checked)
| Package | Version | Use |
|---|---|---|
| fastapi | 0.115.12 | API |
| starlette | 0.46.2 | (via fastapi) web layer |
| uvicorn | 0.34.2 | server |
| pydantic / pydantic_core | 2.11.5 / 2.33.2 | validation |
| httpx | 0.28.1 | optional hosted model call; test client |
| pytest / pytest-cov / coverage | 8.3.5 / 6.1.1 / 7.17.5 | tests only |
| annotated-types / anyio / certifi / click | 0.8.0 / 4.16.0 / 2026.11.20 / 8.5.1 | indirect |
| h11 / httpcore / idna | 0.16.0 / 1.0.9 / 3.20 | indirect |
| iniconfig / packaging / pluggy | 2.3.1 / 26.4 / 1.7.0 | indirect |
| typing-inspection / typing_extensions | 0.4.5 / 4.16.0 | indirect |
| pip | 25.2 | package installer |

Only the first six lines are pinned in `requirements.txt`; indirect packages float within what those pins allow. No vulnerability scan was run (network is off); on a connected machine before any shared deployment, run `.venv/bin/pip install pip-audit && .venv/bin/pip-audit`.

## 10. Data protection note
**What personal data is stored** (all synthetic in this build):
| Data | Where | Why |
|---|---|---|
| Driver name, phone, licence number | `drivers` | identify the driver, let a coordinator call them |
| Facility contact names, emails, phones | `facility_contacts` | hand-off records |
| Driver chat text (may contain names, phones, vehicle numbers) | `chat_messages`, `conversation_turns` (text and hash), `conversation_state` | the conversation and its audit |
| Driver name and phone copied into the hand-off record | `escalations.handoff_json` | so a coordinator can act without searching |
| Vehicle registrations, shipment ids | `shipments`, `appointments` | operations |

**Who can see it:** a driver sees only their own thread. A coordinator sees hand-offs, bookings and docks of their own facility only, including the driver's name and phone in a hand-off. Nothing is shown to other drivers or other facilities. Anyone with the database file or the server's account can read everything: there is no encryption at rest.
**Not shared outside:** nothing leaves the machine unless Sandeep switches on the hosted model, and then only masked text.
**Retention:** the approved recommended default is to delete or anonymise chat text and driver phone numbers 90 days after the shipment closes, and keep hand-off records and booking audit events for 12 months with driver phone numbers masked. SetuHaul's legal team must confirm this against India's Digital Personal Data Protection Act. These periods are not yet in config and no purge job is built, so data is not automatically deleted today.
**Rights requests:** deleting a driver's chat text and hand-off phone copies is possible with SQL but there is no tool for it yet.

## 11. Known gaps (not fixed)
1. Static bearer tokens: no expiry, rotation or per-person sign-in. Coordinators sharing a facility share one view.
2. No rate limiting or lock-out; a valid driver token could send many messages (each is limited to 2000 characters).
3. No encryption at rest; chat text is stored unmasked.
4. No retention or deletion job (see section 10).
5. Escalations without a shipment are not shown to any coordinator (found in the API review; the hand-off exists but has no facility to scope it to).
6. Dependency vulnerability scan not run offline.
7. The sandbox that ran these checks cannot test real network exposure; the binding is verified by configuration and tests only, not by a port scan.

# Conversation data flow

The default parser runs locally. The optional Anthropic backend requires explicit runtime settings and a key. Before a request, it replaces words outside a limited operational vocabulary, long numbers and vehicle registrations. This conservative filter removes names and other unrecognised words, but can also remove useful details. The request contains the filtered text and the output schema, not database rows. The key is read at runtime and is not saved by the service. The response is schema-validated; errors or low confidence fall back to local rules. The hosted response is currently a no-op: even a valid response is discarded and only the local result is returned, so the optional service does not improve extraction yet. No model output can make a booking or run a database command. Tests use a mocked transport.
