# Service architecture

The service runs a local web page and FastAPI JSON API over a working SQLite copy of the supplied snapshot. The default clock is fixed at 4 August 2026 16:30 Asia/Kolkata and can be injected in tests. The snapshot has no live GPS. This is a demonstrated local service; shared production deployment requires the work listed below.

```mermaid
flowchart LR
 D[Driver] --> W[Local web page or API]
 H[Coordinator] --> W
 W --> C[Conversation workflow]
 C --> L[Local language rules]
 C --> T[Structured business tools]
 T --> B[Capacity and booking]
 B --> DB[(SQLite runtime copy)]
 C --> DB
 H --> DB
 S[Facility scheduling comparison] --> P[Advisory proposals]
```

The optional Anthropic backend is off by default. When explicitly configured, it receives masked message text and an output schema, never database rows. Responses are validated, but currently discarded in favour of local parsing; errors fall back to local rules. It cannot decide feasibility or bookings. Tests mock it. See [security review](docs/security_review.md) for the data flow and limits.

## Flow and ownership

The conversation workflow identifies the authenticated driver and shipment, asks for missing information, retrieves structured facts and requests feasible options. Driver text is untrusted data. Capacity checks consider facility rules, vehicle and dock compatibility, unloading duration, ETA, dock events, existing appointments and holds. Gurugram has insufficient rules and is handed to a coordinator without automatic offers. The scheduling comparison reads structured inputs separately; it is not wired into chat and cannot commit its proposals.

An offer reserves nothing. A pick rechecks the version and capacity in a write transaction and creates a five-minute hold. Confirmation rechecks capacity and either books automatically or creates a 15-minute pending request for a person. Special cases include after-last-start times, reefer or heavy-dock changes and CRITICAL loads. Contradictory data also requires approval; chat flags a claimed arrival with no gate check-in and an arrival far earlier than tracking. Expired or refused choices are released and fresh options or a hand-off are offered. Existing confirmed, held and in-progress work is protected. While a higher-priority load is weighing slots, a lower-priority driver sees free slots first and the weighed ones last, marked; first successful confirmation wins. Safety reports, out-of-scope requests and other takeovers stop automatic booking for that conversation. See [booking states](docs/booking_states.md) and [decision register](deliverables/02_decision_register.md).

Booking writes use one database transaction each (SQLite `BEGIN IMMEDIATE`, or on Postgres `BEGIN` plus a transaction-scoped advisory lock), rechecks inside the transaction and partial unique indexes as the last line of defence. Request keys and stored results handle retries; booking events record changes. Locally the API starts a background sweep every 15 seconds for expiry, using the configured clock. On Vercel, where functions run no background tasks, any booking transaction first expires overdue holds, driver messages trigger a sweep at most every 15 seconds across all instances (a Redis lock), and a daily cron calls the protected sweep endpoint. The default fixed clock means time does not advance automatically in a demonstration. Handoffs record facts and next actions. The response targets are 15 minutes, or 10 for reefer and CRITICAL cases; currently every handoff has a 15-minute deadline, and acknowledgement, overdue re-alerts and driver updates are not implemented.

The API validates inputs, uses scoped bearer-token identities and restricts drivers to their own shipments and coordinators to their facility. It binds to loopback and logs request metadata rather than message text. Driver messages are rate limited per driver through Redis (20 a minute by default; per-instance memory if Redis is down). The hosted deployment uses HTTPS and security headers; static bearer tokens remain a demonstration-grade identity and should be replaced by real sign-in before live use. Escalations without a shipment are not visible to a facility coordinator. See [security review](docs/security_review.md) for other limitations, including the unbuilt retention job.

## Hosting

```mermaid
flowchart LR
    D[Driver chat page] --> V[Vercel: FastAPI function, Mumbai]
    C[Coordinator screen] --> V
    V --> P[(Neon Postgres: system of record)]
    V --> R[(Upstash Redis: rate limits, sweep lock)]
    Cron[Vercel Cron, daily] -->|Bearer CRON_SECRET| V
```

Postgres decides every booking; Redis never does. If Redis is unavailable the service falls back to per-instance limits and keeps booking safely. Timestamps stay ISO-8601 text with the +05:30 offset, as in the supplied snapshot, so comparisons behave identically on both databases. The schema is generated from the supplied snapshot by `scripts/build_pg_schema.py` into `setuhaul/db/migrations_pg/`.

## Evidence and deployment path

The [scenario run](deliverables/04_scenario_run/metrics.md) records eight scripted scenarios and bounded metrics. The [integrity proof](deliverables/05_integrity_proof.md) records multi-process races and checks, including the pre-existing snapshot exceptions; it does not prove all possible races. The proof's references to a stub HTTP API describe its earlier test date: the API is now implemented, but that spike measured the conversation handler rather than end-to-end HTTP.

Before live use, add safety-message detection, contradictory-data flagging, priority ordering across chats and the missing hand-off response tracking and alerts. Validate real unload durations, labour availability and facility rules; use a real clock, secure identity and transport, encryption, monitoring, alerts, recovery and scale tests. Implement and legally validate retention and deletion. The intended operating profile is six facilities, 32 docks and 280–360 loads a day; the sample has two facilities, nine docks and 21 shipments. No live-scale performance claim follows from the sample.
