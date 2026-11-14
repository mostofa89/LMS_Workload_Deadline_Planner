# V-model testing documentation

The project follows the V-model inside Agile sprints: each sprint's stories go down the left side
(requirements → system design → architecture → module design → code) and come back up the right side
(unit → integration → system → acceptance) before the sprint closes. A story is Done only when its right side
is green (Definition of Done in `agile/sprint-reports.md`).

```mermaid
flowchart LR
  R["1 Requirements<br/>srs.md"] --- AT["Acceptance testing<br/>role walkthroughs, traceability"]
  SD["2 System design<br/>architecture.md"] --- ST["System testing<br/>E2E journey, Playwright, stack smoke"]
  AR["3 Architecture<br/>database.md, api.md, uml.md"] --- IT["Integration testing<br/>API + PostgreSQL + Redis + Celery + WebSocket"]
  MD["4 Module design<br/>mvc-architecture.md"] --- UT["Unit testing<br/>pure rules, components"]
  MD --> C["5 Implementation"] --> UT
```

## Levels, tools and what they verify

| V level | Verifies | Tools | Suites / evidence | Count |
|---|---|---|---|---|
| Unit | Module design: pure rules and components | Pytest, Vitest + Testing Library (jsdom) | late-policy table, workload levels/distribution (incl. DST), clash window, planner, percentile, ML metrics; frontend API client, components, heatmap keyboard, nav, login form | backend unit-level cases inside 233; 26 frontend |
| Integration | Architecture: modules working together through the real API, DB and infrastructure | Pytest + FastAPI TestClient on **real PostgreSQL 16** (schema built by Alembic, one rolled-back transaction per test) and **real Redis 7**; a **real Celery worker process** (JOB-02); WebSocket client (RT-TEST-*) | all backend suites | 233 cases |
| Contract | API stability, default deny | OpenAPI contract test; anonymous sweep over every operation; error-shape test; CI OpenAPI snapshot diff | API-01, RBAC-13 | |
| Migration | Schema evolution | Alembic upgrade/check/downgrade; populated 0001 → head; 0003 data backfill and downgrade | MIG-01, MIG-TEST-001 | |
| Security | Threat model | auth, CSRF/origin/CORS, token tampering, IDOR, injection-safe search/sort, uploads, redaction, rate limits, production config refusal, sign-up abuse, privilege escalation; bandit, pip-audit, npm audit | AUTH-*, RBAC-*, SEC-*, SIGNUP-TEST-*, CFG-TEST-001, E2E-SEC-* | |
| System | SRS end-to-end | Pytest API journey (E2E-TEST-001: the journey named in the brief); Playwright on a real API + seeded DB (journey, 10 role dashboards, security); production-mode stack smoke | `evidence/e2e-playwright.txt`, `evidence/compose-smoke.txt` | 18 E2E + 4 smoke |
| Accessibility / responsive | NFR | axe-core (serious + critical = 0) and a 390 px no-horizontal-scroll check on every role dashboard | E2E-ROLE-* | 10 |
| Acceptance | User needs | role walkthroughs with screenshots; traceability matrix with acceptance status | `evidence/screenshots/`, `traceability.md` | 10 roles |
| ML evaluation | ML requirements | held-out evaluation on synthetic data, gates, baselines | ML-TEST-009, ML-TEST-024, `evidence/ml-offline-evaluation.txt` | 4 models |

## The specified journey (brief §12)

Student signs in → instructor creates an assessment → student is notified → student submits → TA grades →
student sees the grade → student requests an extension → instructor approves → workload recalculates →
advisor sees the information. Covered twice:

- **E2E-TEST-001** (`backend/tests/test_fullstack.py::test_specified_user_journey`): through the public API,
  asserting each step's data (notification kind, submission, grade and feedback, effective due date,
  workload change, advisor detail).
- **E2E-JOURNEY-001** (`frontend/e2e/journey.spec.ts`): the same journey through the UI in Chromium, each
  role signing in separately.

## All ten roles validated

| Role | Backend (scope and permissions) | UI (Playwright: renders, axe, 390 px) |
|---|---|---|
| Student | RBAC-04, DASH-TEST-001 | E2E-ROLE-student1 |
| Instructor | RBAC-02, RBAC-11 | E2E-ROLE-instructor1 |
| Teaching Assistant | RBAC-03, ASMT-TEST-002 | E2E-ROLE-ta |
| Course Coordinator | RBAC-06, ACAD-03 | E2E-ROLE-coordinator |
| Department Head | RBAC-05, DASH-TEST-003 | E2E-ROLE-head |
| Academic Advisor | RBAC-07, ADV-TEST-001 | E2E-ROLE-advisor |
| Parent / Guardian | RBAC-08, DASH-TEST-003 | E2E-ROLE-guardian |
| Registrar | RBAC-10, EXAM-TEST-001…002 | E2E-ROLE-registrar |
| System Administrator | RBAC-11, ML-TEST-002 | E2E-ROLE-admin |
| Support / Helpdesk | RBAC-09, SUP-TEST-001 | E2E-ROLE-helpdesk |

## Commands

```bash
# Backend (PostgreSQL + Redis running; database lms_test is created/migrated by the fixtures)
cd backend
pytest                                   # 233 cases
ruff format --check app tests && ruff check app tests && mypy app
bandit -r app -c pyproject.toml && pip-audit -r requirements.txt
alembic upgrade head && alembic check && alembic downgrade base

# Frontend
cd frontend
npm run lint && npm run typecheck && npm test && npm run build
npm audit --omit=dev
npx playwright install chromium          # once
npm run test:e2e                         # starts API :8001 (DB lms_e2e, recreated) + Vite :5174

# Stack smoke (production mode, native processes mirroring docker-compose)
export SMOKE_DB_URL=postgresql+psycopg://postgres@localhost:5432/lms_smoke
ops/smoke_stack.sh migrate && ops/smoke_stack.sh seed && ops/smoke_stack.sh up
python ops/smoke_async.py && ops/smoke_stack.sh train && ops/smoke_stack.sh logscan && ops/smoke_stack.sh down
```

## Results in this build (2026-11-05)

| Run | Result | Evidence |
|---|---|---|
| Backend pytest | **233 passed** | `evidence/backend-tests.txt` |
| ruff, mypy, bandit, pip-audit, alembic check | all clean, 0 issues, 0 known vulnerabilities, no drift | `evidence/backend-quality-gates.txt` |
| Frontend typecheck, lint, Vitest, build | clean; **26 passed** | `evidence/frontend-quality-gates.txt` |
| npm audit (production deps) | **0 vulnerabilities**; 1 moderate advisory in dev-only lint tooling (reported 7× across dependents), accepted with reason | same |
| Playwright E2E | **18 passed** (journey, 10 roles with axe + 390 px, 4 security, 3 sign-up flows) | `evidence/e2e-playwright.txt` |
| Stack smoke (production mode) | all checks pass | `evidence/compose-smoke.txt` |
| ML offline evaluation | 10/10 gates pass (synthetic data), each new model beats its rule baseline | `evidence/ml-offline-evaluation.txt` |

Every test case with its result: `test-catalogue.md`. Requirement coverage: `traceability.md`.

## Known gaps (not covered)

Docker images were not built in the build environment (Docker Hub unreachable); the CI `compose` job builds
and boots them. Load test not re-run this build (performance requirement In progress). No manual
screen-reader pass (NVDA/VoiceOver), no cross-browser runs beyond Chromium, no contract tests against real
providers (SMTP, SMS, Google/Microsoft calendar, IdPs, AI), no UAT with real users, no external penetration
test or DAST.
