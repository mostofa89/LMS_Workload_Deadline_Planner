# Backend architecture

The backend is one FastAPI application in `backend/app/` plus one background worker process. It was rebuilt
from scratch in November 2026, frontend first: `frontend/src/lib/api-remote.ts` is the contract, and
`tests/test_api.py` fails if the frontend calls a path the API doesn't serve.

## Layout

```text
backend/app/
  main.py            create_app(): middleware, error handlers, router at /api/v1, /health, /ready, /metrics
  config.py          Settings (env vars with the LMS_ prefix), production secret checks
  database.py        Base, UUID primary key and timestamp mixins, engine, sessions, get_db()
  security.py        Argon2id passwords, JWT, tokens, encryption, TOTP, authenticate() dependency
  middleware.py      request IDs, JSON access log, body size limit, origin check, rate limits, headers, metrics
  exceptions.py      AppError family and the error envelope
  constants.py       fixed values per feature (templates, thresholds, role maps, ML labels)
  utils.py           time zones, logging, redaction, small text helpers
  models/models.py   84 SQLAlchemy tables, one FEATURE section each
  controllers/
    controllers.py        business logic, FEATURE 01 to FEATURE 32
    controller_helpers.py shared steps used by several features (audit, notify, sessions, clash checks...)
    permissions.py        capabilities, built-in roles, Principal, scoped access checks, UI flags, navigation
    queries.py            reusable read queries (batched, no N+1)
    formatting.py         pure output formatting (dates, grades, ICS, XLSX, PDF)
    workload_math.py      pure workload and study-plan arithmetic
    providers.py          outside services: email, SSO, calendar, chat model, file storage
    ml.py                 the 10 scikit-learn models: synthetic data, training, gates, artifacts
  views/
    views.py         every HTTP endpoint, grouped and tagged by feature ("F01 authentication" ...)
    view_helpers.py  cookies, CSRF, principal loading, downloads, upload limits
    schemas.py       Pydantic request and response models (camelCase where the frontend expects it)
  worker.py          python -m app.worker: periodic and queued jobs
  seed.py            python -m app.seed roles | bootstrap | demo | more
```

Features don't get their own directories. Each central file has numbered `FEATURE nn` sections in the same
order, so one feature can be read top to bottom across `models.py`, `controllers.py`, `schemas.py` and
`views.py`. `docs/feature-registry.md` maps each feature to its sections, routes and tests.

## Dependency rules (no circular imports)

```text
views ──▶ controllers ──▶ models ──▶ database
  │            │
  └────────────┴──▶ foundation: config, security, exceptions, constants, utils, middleware
```

- The foundation modules never import controllers or views.
- `controllers.py` imports the helper modules; helper modules never import `controllers.py`.
- Views hold no business rules. They parse input, call one controller function, commit, and shape the
  response.
- Controllers `flush()` and never `commit()`. The view commits once per request, so a request either fully
  happens or doesn't. The exception is failure bookkeeping (failed sign-ins, throttling), which uses
  `commit_then_raise` so the record survives the error response.

## Request path

1. `RequestContextMiddleware` assigns or echoes `X-Request-ID`, times the request and writes a JSON log line.
2. `SecurityMiddleware` rejects bodies over `LMS_MAX_REQUEST_MB` (413), checks `Origin` on state-changing
   requests (403 `ORIGIN_REJECTED`), applies rate limits (429) and adds security headers.
3. `authenticate()` checks the HS256 access token and that its session is still live, every request.
4. `get_principal()` loads the user's role grants (capability × scope, with overrides) once per request.
5. The controller checks access with `Principal.require(...)` and scoped helpers (`require_section`,
   `require_student`, ...). List queries are filtered in SQL through `section_ids_stmt`, never in Python.
6. Errors leave as `{"error": {"code", "message", "details", "request_id"}}`.

Endpoints are plain `def` functions (FastAPI runs them in its thread pool). File uploads are `async` and move
blocking work to `run_in_threadpool`.

## Access control

Built-in roles (`SYSTEM_ROLES` in `permissions.py`) are sets of capabilities such as `assessment.update`,
granted at a scope: institution, department, program, section or self. An institution can override a role's
capabilities, but `ensure_no_escalation` stops anyone from granting governance capabilities they don't hold.
The frontend's permission flags and navigation are derived from the same capabilities (`ui_flags`,
`nav_for`), so the UI and the API can't disagree.

## Authentication

Passkeys (WebAuthn, `py_webauthn`): discoverable credentials with user verification required, single-use
challenges in `webauthn_challenges`, only public keys stored; a passkey sign-in counts as two-step verification.
Adding a passkey needs the current password (or a sign-in within 15 minutes for accounts without one) and emails
the owner. Argon2id passwords; 15-minute access tokens; rotating refresh tokens in an HttpOnly cookie scoped to
`/api/v1/auth`, with reuse detection that revokes the whole session family; double-submit CSRF cookie for
refresh; TOTP and recovery codes (stdlib implementation), email one-time codes; email verification; Google
and Apple sign-in (OIDC, state plus a binder cookie); progressive delay and lockout after failed sign-ins.

## Background work: no broker

`python -m app.worker` loops every `LMS_WORKER_TICK_SECONDS` (default 15). Each tick:

- **Periodic jobs** run at most once per period. `run_once(name, key)` inserts a row in `job_runs` with a
  unique `(job_name, run_key)`, so a second worker, a restart or an overlapping tick can't repeat a period.

  | Job | Period |
  | --- | --- |
  | deadline reminders, scheduled announcements | 5 minutes |
  | escalation alerts | hourly |
  | term clash pass, daily digests, retention cleanup | daily |
  | advisor risk review | ISO week |

- **Continuous jobs** then run: queued email deliveries (`FOR UPDATE SKIP LOCKED`, exponential backoff),
  scheduled assessment publishing, any report export still queued after 30 seconds, and queued model
  training (claimed one at a time with `SKIP LOCKED`).

Report exports are normally built straight after the request by FastAPI `BackgroundTasks`; the worker only
sweeps up ones that were left behind. Rate limits are kept in memory per API process (see Known
limitations in `final-report.md`).

## Machine learning

`ml.py` trains 10 models on synthetic data. A trained version is a candidate until it passes its quality
gates and is activated; with no active version, each prediction card falls back to a documented rule and
says so. Artifacts are joblib files whose SHA-256 is checked before loading. The model chat sends a role's
prediction data to a local Ollama model and falls back to built-in answers. Details: `ml-models.md`.

## Observability

`/health` (process up), `/ready` (database reachable, 503 otherwise), `/metrics` (Prometheus text: request
counts and latency by route and status). Logs are JSON lines with the request ID and user ID, and secrets
are redacted.
