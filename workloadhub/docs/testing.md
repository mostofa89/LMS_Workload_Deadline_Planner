# Testing report

Results below are from actual runs on 2026-11-15 after the backend rebuild (macOS, Python 3.13,
PostgreSQL 16). Nothing here is estimated.

## Backend test suite

`backend/tests/`, pytest against a real PostgreSQL database named `lms_test`. The session fixture drops the
schema and runs `alembic upgrade head` (0001 → 0012), so the migrations are tested on every run. Each test
runs in a transaction that is rolled back. The `world` fixture builds two institutions, a term, three
courses, every staff role, 12 enrolled students and a guardian link.

| File | Tests | Covers |
| --- | --- | --- |
| `test_auth.py` | 41 | F01 sign-in, passkeys (registration, sign-in, replay, tampering, ownership) with a software authenticator, blank-secret handling, throttling and lockout, refresh rotation and reuse, CSRF, Origin, MFA (TOTP, recovery, email), password change and reset, sessions, SSO; F02 users, permission switches, escalation guard, last super admin; F03 profile and preferences; F31 sign-up keys, guardian invites, registration keys |
| `test_features.py` | 67 | F04–F29 and F32, one or more tests per feature (see `feature-registry.md`), the worker (every periodic job runs once per period; queued training), and the specified end-to-end journey |
| `test_api.py` | 10 | Frontend contract, OpenAPI tags, error envelope, request IDs, security headers, 413 body limit, rate limit, health/ready/metrics, SQL-injection input |

```text
$ python -m pytest -o addopts="-p no:cacheprovider" -q
120 passed in 12.27s
```

(Some tests are parametrised, so the run count is higher than the number of test functions.)

### The specified journey

`test_specified_user_journey` goes through the public API only: the student signs in; the instructor creates
and publishes an assessment; the student gets the `assessment_published` notification and submits; the TA
grades; the student sees the grade and feedback; the instructor publishes a second assessment; the student
requests an extension and the instructor approves it; the student's weekly workload changes; the student
allows advisor detail; the advisor sees the advisee and the moved deadline.

## Static checks and scans

| Check | Result |
| --- | --- |
| `ruff format --check app tests` | clean |
| `ruff check app tests` (E, F, W, I, B, UP, S, BLE, C4, SIM, RUF) | clean |
| `mypy app` (strict defs) | no issues in 26 files |
| `bandit -r app` | 0 issues (justified `nosec`: seeded demo RNG, integrity-checked joblib load, two OAuth endpoint URLs flagged as passwords) |
| `pip-audit -r requirements.txt` | no known vulnerabilities |
| `pip check` | no broken requirements |
| `alembic check` on `lms_dev` | "No new upgrade operations detected" (models match migrations) |
| `ops/contract_inventory.py` | 199 frontend client methods, 0 without a route |
| OpenAPI snapshot | `docs/openapi.json` matches the CI export byte for byte |

## Integration runs

| Run | Result |
| --- | --- |
| API against the real development database `lms_dev` (read-only requests) | `/ready` ok; Swagger served; 172 paths; student screens 200 in 5–40 ms |
| Every parameterless GET (74) as every demo persona (11) on seeded demo data | 814 requests: 520 × 200, 294 × 403 (role not allowed), **0 server errors** |
| All 10 models trained, activated (`python -m app.seed activate-models`) and scored | 11 of 11 role cards answer with `method: "ml"`; 11 of 11 model chats answer (built-in engine) |
| Next.js dev server → FastAPI → seeded database | demo sign-in, `/app/me`, courses, workload, ML card all 200 through the Next proxy; refresh with cookie + CSRF header 200; `/`, `/login`, `/dashboard` render 200 |
| Frontend checks | `npm run lint` ok (one pre-existing warning), `npm run typecheck` ok, `npm test` 28 passed |
| Sign-in design, headless Chrome | 1440×900 in light and dark, and phone width: split screen, light layers, marquee and phone bands as designed |
| Signed-in app, headless Chrome (demo personas) | dashboard in the new theme; chat suggestions differ for student, TA, advisor and super admin |
| Passkeys on the running stack | options served with RP ID `localhost` and user verification required. A sign-in with a real device was not tried (it needs a person at a browser) |
| Demo seed on an empty schema | 74 users, 29 assessments, 10 model versions |
| Full training of all 10 models (3,000 rows each) | 102 s; every gate passed (metrics in `ml-models.md`) |

## Commands

```bash
cd backend
createdb lms_test                                      # once
python -m pytest -o addopts="-p no:cacheprovider" -q   # the pyproject's -q hides the summary without -o
ruff format --check app tests && ruff check app tests && mypy app
bandit -q -r app -c pyproject.toml && pip-audit -r requirements.txt
LMS_DATABASE_URL=… alembic check
PYTHONPATH=. python ../ops/contract_inventory.py

cd ../frontend && npm run lint && npm run typecheck && npm test
```

Stack smoke (native processes mirroring docker-compose): `ops/smoke_stack.sh migrate|seed|up|check|down`
with `SMOKE_DB_URL` pointing at a database whose name contains `smoke`.

## Not run (known gaps)

- **Playwright E2E** (`ops/e2e_stack.sh` + `npm run test:e2e`): the Playwright browsers aren't installed on this
  machine, so the browser tests were not run. The Next.js → FastAPI chain was checked with HTTP requests instead.
- **Docker images** were not built here; the CI `compose` job builds and boots them.
- **`ops/smoke_stack.sh` and `ops/smoke_async.py`** were rewritten for the new worker but not run end to end.
- **Load test** (`ops/loadtest.py`) not re-run; its paths were updated to the current API.
- No contract tests against real providers (SMTP, Google/Apple sign-in, Google Calendar, Ollama), no external
  penetration test or DAST, no manual screen-reader or cross-browser pass, no user acceptance testing.
