# Final engineering report

Build date: 2026-11-05 (iteration 2: single-file MVC, self sign-up, ML for every user). Scope: the "LMS Workload & Deadline Planner" master prompt (`LMSFULLSTACK.md`) on top
of the original 25-feature brief. Status vocabulary: **Done**, **Done (Simulated)**, **In progress**,
**Not done**. Nothing below is claimed complete because an interface exists; every Done item has passing
tests (`traceability.md`).

## Delivered

- **Backend**: FastAPI + Pydantic v2 + SQLAlchemy 2 + Alembic + PostgreSQL, **one file per MVC layer**:
  all models in `models.py`, all routes in `views.py`, all logic in `controllers.py`, all schemas in
  `schemas.py`, sectioned by domain (ADR-0011, `mvc-architecture.md`); 216 operations on 182 paths plus a
  WebSocket; 74 tables covering all 30 required groups (`database.md`); migrations 0001–0006.
- **Security**: Argon2id; 15-min JWT access tokens kept in memory; rotating refresh cookie (HttpOnly, Secure,
  SameSite=Strict) with reuse detection; CSRF + Origin + CORS; optional TOTP 2FA (mandatory per role by
  configuration), email OTP, recovery codes; email verification links; password reset; session management;
  failure throttling + lockout; **request-volume rate limiting**; 10 roles × 45 capabilities × 5 scopes;
  default deny; redacted logs and audit; security headers; production refuses unsafe configuration.
- **Features**: all 25 original features plus exam timetable, support tickets, advising interventions,
  global search and ten role dashboards (§9.3–9.12) from live data.
- **Self sign-up**: students (institution open, optional email-domain list), parents/guardians (single-use code
  from the student, linked to that student only) and staff (administrator-issued registration key fixing role
  and scope); email confirmation; non-enumerating; throttled; bootstrap command for the first administrator.
- **Asynchronous work**: Celery workers (`default`, `ml`) + Beat; notifications delivered by workers, woken
  right after commit with a per-minute safety sweep; idempotent job ledger.
- **Real time**: authenticated, origin-checked WebSocket push via Redis pub/sub.
- **ML for every user**: every one of the ten roles has its **own dedicated model** behind an insight card on its
  dashboard (models 6–10 added for TA, coordinator, guardian, registrar and administrator); personal models for each student
  (effort) and instructor (estimate calibration), pooled to the population; plain-language risk reasons.
- **ML**: ten scikit-learn models (risk classification, effort prediction, workload forecast, estimation
  analysis, ticket triage, grading time, extension demand, week pressure, exam-slot conflict, sign-in anomaly)
  with pipelines, grid search, held-out evaluation, gates, SHA-256-verified artifacts, explanations,
  drift monitoring, human activation and rule-based fallback. **Trained on labelled synthetic data only.**
- **Frontend**: React + TypeScript + Vite, Tailwind v4 tokens (navy/slate/teal), shadcn-style Radix components,
  Lucide, React Router, TanStack Query, Axios, React Hook Form + Zod, Recharts (with table views), FullCalendar,
  Framer Motion; header with search, term, live notifications, help, profile; role-aware sidebar; skeletons,
  empty states, toasts, confirmation dialogs, validation.
- **Ops**: Docker Compose (api, worker, worker-ml, beat, migrate, web, db, redis; hardened), Nginx with
  WebSocket upgrade and anti-spoofing proxy headers, GitHub Actions (backend, frontend, E2E, compose boot),
  backup/restore scripts (drilled), smoke scripts.
- **Docs**: SRS, architecture, MVC, ER diagram, UML (use case, class, 4 sequence, 3 activity), API, database,
  ML, V-model testing, traceability, test catalogue, product backlog, sprint reports 0–14, bug log, installation,
  deployment, user manual, threat model, ADRs 0001–0011.

## Test and scan results (actual runs, evidence in `evidence/`)

| Check | Result |
|---|---|
| Backend pytest (real PostgreSQL 16 + Redis 7, real Celery worker) | **233 passed** |
| ruff format/lint, mypy | clean |
| bandit / pip-audit | 0 issues / no known vulnerabilities |
| alembic upgrade / check / downgrade | pass, no drift |
| Frontend typecheck, lint, Vitest, build | clean, **26 passed** |
| npm audit (production) | 0 vulnerabilities |
| Playwright: specified journey, 10 role dashboards (axe + 390 px), 4 security specs, 3 sign-up flows | **18 passed** |
| Production-mode stack smoke (Compose services as native processes) | all checks pass |
| ML offline evaluation (synthetic) | 10/10 gates pass: risk macro-F1 0.72 / AUC 0.91; effort R² 0.90; forecast R² 0.91 / overload AUC 0.98; estimation MAE 1.93 vs 2.69; triage macro-F1 0.96 / 0.93; grading R² 0.83; extension demand R² 0.60; week pressure AUC 0.90; exam slot AUC 0.81; sign-in anomaly AUC 0.99 (each new model beats its rule baseline) |
| Backup → restore drill | revision 0006, identical row counts |

## Security work

Iteration 2: found and fixed a **privilege escalation** (BUG-26): anyone given `user.manage` through a
custom role could issue a `system_admin` registration key and sign up as an administrator (or, with
`role.manage`, grant it directly). Granting or issuing now requires holding every administrator-only
capability involved (RBAC-14 fails without the fix). Sign-up reviewed for enumeration, code guessing and role
self-selection.

Iteration 1: Found and fixed: no request-volume limits on email-sending endpoints (BUG-23 → Redis rate limiter);
spoofable client IP through `X-Forwarded-For` (BUG-22 → Nginx overwrites the header); notification latency up
to 60 s (BUG-21 → post-commit wake-up); a security check written as `assert` (BUG-24). Added tests for rate
limits and production config refusal. Full list: `agile/bug-log.md`; analysis: `threat-model.md`.

## Known limitations (honest status)

- **Done (Simulated)**: email, SMS, SSO (Google/Microsoft/SAML), Google/Microsoft calendar sync, scheduled
  report email delivery. The SMTP and AI adapters are written but **unverified**. The UI labels all of these.
- **ML**: trained and evaluated on synthetic data only; metrics are not evidence of real-world accuracy;
  outputs are advisory.
- **Docker images not built in the build environment** (Docker Hub blocked). Compose is validated and its
  services ran natively in production mode; the CI `compose` job builds and boots the images.
- **In progress**: performance target (p95 < 1 s at 50 users / 2 vCPU) not met in the last measurement and
  not re-measured for this build.
- **Not done**: manual screen-reader testing, cross-browser runs beyond Chromium, UAT, external penetration
  test/DAST, account anonymisation workflow, Fernet key-rotation tooling, localisation beyond English.
- No regulatory compliance or certification is claimed.

## Recommended next steps

1. Run the CI pipeline (including the `compose` job) and fix anything image-specific.
2. Re-run the load test; implement the per-student-day load table and caching if p95 is still over target.
3. Connect and contract-test real providers (SMTP first, then IdP and calendar); flip statuses from Simulated.
4. Retrain ML models on governed institutional data; fairness review per subgroup; advisor pilot.
5. Manual accessibility review with screen readers; UAT with each role; external penetration test.
