# System architecture

V-model level 2 (system design). Code layout: one file per MVC layer (ADR-0011, `mvc-architecture.md`).
Companion documents: `mvc-architecture.md` (module design), `database.md`,
`uml.md`, `api.md`, `ml-models.md`, ADRs in `adr/`.

## Shape: a modular monolith with background workers

One stateless API process type (scales horizontally), Celery workers split by queue, one Celery Beat
scheduler, PostgreSQL as the system of record, Redis as broker, result backend, pub/sub bus for real-time
events and rate-limit counters. No service split: there is no throughput, ownership or operational reason for
one yet (ADR-0001…0004).

```mermaid
flowchart LR
  B["Browser SPA<br/>React + TS + Vite"] -->|"HTTPS, same origin<br/>/api/v1 + WebSocket /api/v1/ws"| N["Nginx<br/>static files, proxy,<br/>security headers"]
  N --> A["API × N<br/>FastAPI + Pydantic v2"]
  A --> P[("PostgreSQL 16<br/>system of record")]
  A <--> R[("Redis 7<br/>broker · results ·<br/>pub/sub · rate limits")]
  W["Celery worker<br/>queue: default"] <--> R
  M["Celery worker<br/>queue: ml (concurrency 1)"] <--> R
  BT["Celery Beat<br/>periodic schedule"] --> R
  W --> P
  M --> P
  M --> F[("Model volume<br/>joblib + SHA-256")]
  A --> F
  A -.adapters.-> X["Email · SMS · SSO · Calendar · AI<br/>(Simulated unless configured)"]
  W -.adapters.-> X
```

| Container (Compose service) | Role | Scaling |
|---|---|---|
| `web` | Nginx: serves the built SPA, proxies `/api` (incl. WebSocket upgrade), sets security headers, overwrites `X-Forwarded-For` | 1+ |
| `api` | FastAPI (REST + WebSocket); stateless | N |
| `worker` | Celery, `default` queue: notifications, reminders, escalations, exports, scheduled publication, clash pass | N |
| `worker-ml` | Celery, `ml` queue: model training, nightly risk scoring (CPU-heavy, isolated) | 1+ |
| `beat` | Celery Beat: the periodic schedule | exactly 1 |
| `migrate` | One-shot: `alembic upgrade head` then `python -m app.seed roles` | per deploy |
| `db`, `redis` | PostgreSQL 16, Redis 7 (AOF) | managed services in production |

All backend containers run as a non-root user, read-only root filesystem, `no-new-privileges`, all Linux
capabilities dropped; only `web` publishes a port.

## Request path

1. Nginx serves `index.html`/assets; `/api/*` is proxied with `Upgrade` support.
2. Middleware (outermost first): request ID + access log + metrics → CORS allow-list → security headers →
   body-size limit → **rate limiting** (per token, per IP, auth burst) → strict Origin check on unsafe methods.
3. Route (view) → dependency `require(capability)` resolves the **Principal** (JWT verified, session still
   active, user enabled) and checks capability; resource-level scope is checked in the controller
   (`can_on_section`, `section_ids_stmt` inside SQL for lists).
4. Controller runs the use case in one transaction, writes the audit record in the same transaction, queues
   real-time events and post-commit tasks; the view commits and returns the schema.
5. After commit: real-time events are published to `lms:user:<id>`; queued tasks (e.g. `lms.deliver_now`) are
   sent to Celery. On rollback both are discarded.

## Asynchronous work

| Task (`lms.*`) | Trigger | Queue | Idempotency |
|---|---|---|---|
| `deliver_now` | after commit of a notification with due deliveries | default | rows claimed `FOR UPDATE SKIP LOCKED`; terminal states never re-sent |
| `process_deliveries` | Beat, every minute (retries, deferred quiet-hours mail) | default | job ledger (`job_runs`) per minute + row locks |
| `publish_scheduled` | Beat, every minute | default | ledger per minute |
| `send_reminders` | Beat, every 5 min (7d/3d/24h/2h, extension-aware) | default | ledger per 5-min slot + per-reminder key |
| `run_escalations`, `scheduled_reports`, `digests`, `nightly_clash_pass`, `retention_cleanup` | Beat (hourly/daily) | default | ledger per period |
| `advisor_risk_review` | Beat, Mondays | default | ledger per week |
| `score_risk` | Beat nightly | ml | ledger per day |
| `train_model` | admin action (`POST /ml/models/train`) | ml | creates a candidate; never activates |
| `generate_report` | user export request | default | export row status machine |

Celery uses JSON serialization only (no pickle on the wire), `acks_late`, retries with backoff; in
`LMS_ENV=test` tasks run eagerly. A real-worker test (JOB-02) and the stack smoke test cover the non-eager path.

## Real time

`/api/v1/ws`: Origin must be allow-listed (close 4403); the client must send `{"type":"auth","token":…}`
within 5 s (tokens are never put in the URL); the session is re-validated every 60 s and the socket closes with
4401 when it ends. Each socket subscribes to its user's Redis channel, so any API replica can deliver any
event. Events carry only identifiers and text the recipient may already see.

## Security architecture (summary; details in `threat-model.md`)

Argon2id; JWT access 15 min (memory only in the SPA, never localStorage); refresh 7 days in an HttpOnly,
Secure, SameSite cookie scoped to `/api/v1/auth`, rotated with reuse detection; CSRF header for cookie
refresh; Origin check; CORS allow-list; optional TOTP 2FA (mandatory per role by configuration), email OTP,
recovery codes; email verification for new accounts; failure throttling + lockout; request-volume rate
limits; capability × scope authorization, default deny, IDOR → 404; audit log with redaction; secrets only from
the environment, refused in production if weak; security headers (CSP, HSTS, frame denial).

## ML subsystem (details in `ml-models.md`)

`app/controllers/ml.py` holds the framework code (features, synthetic data generator, pipelines, registry,
explainability, drift); the ML sections of `models.py`/`views.py`/`controllers.py`/`schemas.py` expose it. Artifacts are joblib files whose SHA-256 is stored with the
model version and verified before every load; paths are confined to `LMS_MODEL_DIR`. Activation is a human
action that requires the validation gate to pass and an explicit acknowledgement that training data is
synthetic. With no active model, documented rules answer and responses say so (`source: "rule"`).

## Conventions

- **Contracts**: typed request/response models on every route; OpenAPI at `/api/v1/openapi.json`, snapshot
  in `openapi.json` (CI fails if stale). Breaking changes go to `/api/v2`.
- **Errors**: `{"error": {code, message, details, request_id}}` with stable codes; internals never leak.
- **Transactions**: one per use case; audit written in the same transaction; conflicting decisions use row
  locks (`SELECT … FOR UPDATE`) and optimistic versions (`VERSION_CONFLICT`).
- **Time**: UTC `timestamptz`; naive datetimes rejected; day boundaries computed in the user's or
  institution's IANA zone (DST-safe).
- **Logs**: JSON lines with request ID; never passwords, OTPs, tokens or Authorization headers; path templates
  only (no query strings).
- **Config**: secrets from environment; institution policy in `institution_settings` (typed registry, audited).

## Frontend architecture

React 18 + TypeScript 5.9 + Vite 7; Tailwind CSS v4 with design tokens (`src/index.css`); shadcn/ui-style components
on Radix primitives; Lucide icons; React Router (lazy routes, `RequireCap` guards mirroring server
capabilities); TanStack Query for server state; Axios client with in-memory access token, single-flight
refresh and CSRF header; React Hook Form + Zod; Recharts (with table alternatives); FullCalendar; Framer
Motion; sonner toasts; `useRealtime` WebSocket hook invalidating queries. Feature folders mirror backend
modules (`src/features/<feature>/`). See `mvc-architecture.md` §Frontend.

## Key workflows

Sequence and activity diagrams for sign-in, the extension workflow, asynchronous notification delivery,
assessment publication and the planner are in `uml.md`. Data model: `database.md` and `er-diagram.svg`
(74 tables, generated from the SQLAlchemy metadata).
