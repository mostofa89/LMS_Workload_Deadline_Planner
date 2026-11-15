# WorkloadHub: LMS Workload and Deadline Planner

A planner for universities: students see all of their deadlines and weekly workload in one place, staff
schedule assessments without creating clashes, and advisors spot students who are falling behind.

```text
Browser ──▶ Caddy :8080 ──▶ Next.js (frontend/) ──/api/*──▶ FastAPI (backend/app) ──▶ PostgreSQL 16
                                                                  ▲
                                         python -m app.worker ────┘  (emails, reminders, scheduled
                                                                      publishing, reports, model training)
```

There is no message broker and no Redis. PostgreSQL holds the data and the background-job ledger.

| Path | What it holds |
| --- | --- |
| `frontend/` | Next.js web app. `src/lib/api-remote.ts` is the single API client and the backend's contract |
| `backend/app/` | FastAPI backend (one package, organised by numbered FEATURE sections; see `docs/architecture.md`) |
| `backend/migrations/` | Alembic migrations (head `0012`) |
| `backend/tests/` | pytest suite against a real PostgreSQL database |
| `ops/` | Scripts: stack smoke test, E2E stack, backup and restore, load test, generated docs |
| `docs/` | Architecture, feature registry, API, database, ML, testing, deployment |

## Run it (development, with demo data)

Requirements: Python 3.12+ (tested on 3.13), Node 22, PostgreSQL 16. Optional: [Ollama](https://ollama.com)
for the model chat (it falls back to built-in answers without it).

```bash
createdb lms_dev
cd backend
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
export LMS_DATABASE_URL=postgresql+psycopg://postgres@localhost:5432/lms_dev \
       LMS_ENV=development LMS_DEMO_MODE=true LMS_COOKIE_SECURE=false \
       LMS_ALLOWED_ORIGINS='["http://localhost:3000"]'
alembic upgrade head
python -m app.seed roles          # built-in roles (idempotent)
python -m app.seed demo           # demo institution, people, courses (refuses production)
python -m app.seed more           # optional: 40 more students and 13 more assessments

uvicorn app.main:app --reload     # API on :8000, Swagger UI at http://localhost:8000/api/v1/docs
python -m app.worker              # second terminal, same environment: background jobs

cd ../frontend && npm ci && npm run dev    # third terminal: http://localhost:3000
```

Every demo account uses the password `Demo-password-2026!`. With `LMS_DEMO_MODE=true` the sign-in page
also offers one-click demo sign-in for each role.

In development, secrets you don't set are generated per process. If the API and the worker run as separate
processes, set `LMS_JWT_SECRET`, `LMS_TOKEN_PEPPER` and `LMS_ENCRYPTION_KEY` so they share them.

## Run it (production-like, Docker)

```bash
cp .env.example .env              # replace every placeholder
docker compose up -d --build      # db, migrate (one-shot), api, worker, web, proxy
docker compose exec api python -m app.seed bootstrap --slug my-uni --name "My University"
# prints a single-use registration key; sign up with it to create the first super administrator
```

The app is on `http://localhost:8080`. Details: `docs/deployment.md`.

## Checks

```bash
cd backend
createdb lms_test                                   # once; the suite rebuilds its schema on every run
python -m pytest -o addopts="-p no:cacheprovider" -q   # 113 tests
ruff format --check app tests && ruff check app tests && mypy app
bandit -q -r app -c pyproject.toml && pip-audit -r requirements.txt
alembic check                                       # models and migrations agree
cd ../frontend && npm run lint && npm run typecheck && npm test && npm run build
```

The test suite refuses to run against any database whose name isn't `lms_test`.

## Documentation

- `docs/architecture.md`: layers, request path, background jobs, security
- `docs/feature-registry.md`: features F01–F32, where each lives, its routes and tests
- `docs/api.md`, `docs/openapi.json`, `docs/contract-inventory.md`: the API and its match to the frontend
- `docs/database.md`, `docs/er-diagram.mmd`: schema, integrity rules, migrations, backups
- `docs/ml-models.md`: the 10 prediction models and the model chat
- `docs/testing.md`, `docs/dependencies.md`, `docs/deployment.md`, `docs/installation.md`
- `docs/final-report.md`: what the backend rebuild delivered, with test results and known limitations
