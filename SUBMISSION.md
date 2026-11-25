# Submission pack

## Live demo

- Driver chat and coordinator screen: https://setuhaul-logistics.vercel.app/
- Health check: https://setuhaul-logistics.vercel.app/v1/health/deep (shows Postgres and Redis status)
- Hosted on Vercel (Mumbai) with Neon Postgres and Upstash Redis; see [deploy guide](docs/deploy_vercel.md).
- Sign in with a demo access token for a driver (one per seeded driver) or a facility coordinator (Jaipur, Gurugram). Tokens are shared privately with reviewers, not stored in this repository.
- The clock is fixed at 4 August 2026 16:30 India time to match the supplied snapshot. Try driver DRV006: "Tyre burst near Neemrana, I will reach Jaipur by 18:30. Any slot after that?"

## Index

1. [Problem definition and data audit](deliverables/01_problem_definition_and_data_audit.md), with [query results](audit/results.md).
2. [Decision register](deliverables/02_decision_register.md).
3. Working service: [chat page](setuhaul/web/), [API](setuhaul/api/), [conversation](setuhaul/conversation/), [capacity](setuhaul/capacity/) and [booking](setuhaul/booking/); see [README](README.md) and [architecture](ARCHITECTURE.md).
4. [Scenario transcripts and measurements](deliverables/04_scenario_run/metrics.md).
5. [Integrity proof](deliverables/05_integrity_proof.md).
6. [Client readout](deliverables/06_client_readout.md).
7. Optional: [facility scheduling tool](deliverables/07_scheduling_tool.md) and [comparison](setuhaul/scheduling/comparison.py).

## Run in five commands

From the repository root, with Python 3.11+ and the existing project-local `.venv` containing the pinned packages. If it is absent, create it and install `requirements.txt` separately before running these commands. The first and third commands replace the local runtime database; stop the server first and save any local work. The scenario command also rewrites its transcripts. The last command runs until stopped; open http://127.0.0.1:8000/ and use the matching local demonstration token and account. These tokens are for synthetic local data only, not deployment.

```sh
.venv/bin/python scripts/reset_db.py
scripts/test.sh
.venv/bin/python scripts/run_scenarios.py
.venv/bin/python -m setuhaul.scheduling.comparison
SETUHAUL_API_TOKENS='{"demo-driver-token":{"kind":"DRIVER","id":"DRV006"},"demo-coordinator-token":{"kind":"COORDINATOR","id":"CO1","facility_id":"FAC-JAI-01"}}' scripts/run_api.sh
```

The scenario run leaves its final database state for the page. For a fresh page demonstration, stop the server and repeat the first command before the fifth. The default clock is fixed at 4 August 2026 16:30 India time. The optional hosted model is off; no key is needed for these commands. Tests use mocks, not the hosted service.

Direct library pins are listed in the [README](README.md); runtime in `requirements.txt`, development in `requirements-dev.txt`. Indirect dependencies are not pinned; see [security review](docs/security_review.md).

## Ten-minute walkthrough

- **0–1 minute:** Frame the problem: a delayed driver needs a safe, understandable answer against a shared warehouse schedule. The sample has no GPS.
- **1–3 minutes:** Open the local page as the driver and show a delay conversation. Explain that the service asks for missing facts and that displayed times are not reserved. A selection starts a five-minute hold and a fresh check. Use the recorded [delay transcript](deliverables/04_scenario_run/01_delay_and_clarification.md) if the final scenario state prevents a fresh chat.
- **3–4 minutes:** Explain the intended priority order: CRITICAL through LOW. The ranking tool supports it, but chat does not yet queue competing drivers in that order. Priority never bumps protected work; first completed confirmation wins. Show the [competition transcript](deliverables/04_scenario_run/04_competing_drivers.md). Special cases require a person; unanswered requests expire in 15 minutes.
- **4–5 minutes:** Switch to the coordinator account and show the hand-off and pending requests. Use the [no-safe-slot transcript](deliverables/04_scenario_run/08_escalation_handoff.md) to explain why a person must act and why Gurugram gets no automatic offer.
- **5–7 minutes:** Show [scenario metrics](deliverables/04_scenario_run/metrics.md): five of 11 booked without a human step, including one later cancelled; two complete hand-offs; seven of seven selected times checked as feasible. Explain the scripted timing and missing actual waiting times.
- **7–8 minutes:** Show the [integrity proof](deliverables/05_integrity_proof.md): 200 races, ten processes each, one winner per race and zero new conflicts in the checks. The two pre-existing overlapping pairs are separate; the tests do not prove every possible timing.
- **8–9 minutes:** Show the [scheduling comparison](deliverables/07_scheduling_tool.md). It proposes rather than books; pending requests may move only in the comparison, and any real change needs a coordinator. The synthetic stress set is separate from the real snapshot. The tool is not connected to chat.
- **9–10 minutes:** Close with the [client readout](deliverables/06_client_readout.md): safety-message detection, priority ordering across chats, hand-off alerts, real unload and labour data, warehouse rules, Postgres, monitoring, security, retention and scale testing are needed before live use. The outside language service is optional, off, and its result is currently discarded.
