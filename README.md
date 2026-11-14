# WorkloadHub — LMS Workload & Deadline Planner

CSE470 (Software Engineering) project. The WorkloadHub web UI (Next.js 16 / React 19) on top of a
FastAPI + PostgreSQL backend: one backend, one database, one API base URL.

```
browser ──▶ Caddy (:8080) ──▶ Next.js server ──/api/*──▶ FastAPI (/api/v1) ──▶ PostgreSQL 16
                       └── /api/v1/ws (WebSocket) ──────▶ FastAPI          └──▶ Redis 7 ◀── Celery workers + beat
```

| Folder | What it is |
|---|---|
| `backend/app/models/` | Model layer: `models.py` (SQLAlchemy ORM) |
| `backend/app/controllers/` | Controller layer: `controllers.py` (business rules), `helpers/` (supporting queries, permission checks, formatters and small actions), `permissions.py` (RBAC), `ml.py` (models), `services.py`, `tasks.py` (Celery) |
| `backend/app/views/` | View layer: `views.py` (routes), `schemas.py` (Pydantic), `helpers/view_helpers.py` |
| `backend/app/` | Project infrastructure: `main.py`, `config.py`, `database.py`, `middleware.py`, `security.py`, `utils.py`, `seed.py` |
| `backend/migrations/` | Alembic migrations (0001–0008) |
| `backend/tests/` | 282 pytest tests (unit, integration, permission matrix for every role, actor coverage per feature) |
| `frontend/` | Next.js UI. `src/lib/api-remote.ts` is the only data layer |
| `frontend/e2e/` | Playwright: every role through the browser → Next proxy → FastAPI → PostgreSQL |
| `ops/` | Caddyfile, backup/restore, E2E stack, contract inventory, smoke and load scripts |
| `docs/` | Specs, architecture, ADRs, ML, testing, deployment, evidence |

Project boards support instructor-defined team roles, member role assignments and a private group
conversation. Students can message their project group, instructors and advisors; teaching staff,
advisors and department heads can use the same directory for cross-role conversations.

Every model, controller, route and screen is tagged with its feature (`Feature F7 / FR-07 — …`); search the
code for `Feature F7 ` to find a feature. After upgrading an existing database, run `python -m app.seed roles` so
the roles pick up new capabilities.

Start with **[docs/workloadhub.md](docs/workloadhub.md)**: what changed in this version, how auth and
permissions work, the ML models, how it was verified and what is not done.

## Run it (development, with demo data)

Requirements: Python 3.12+, Node 20+, PostgreSQL 16, Redis 7.

```bash
# backend
cd backend
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
export LMS_DATABASE_URL=postgresql+psycopg://lms:lms@localhost:5432/lms LMS_ENV=development LMS_DEMO_MODE=true \
       LMS_COOKIE_SECURE=false LMS_ALLOWED_ORIGINS='["http://localhost:3000"]'
alembic upgrade head && python -m app.seed roles && python -m app.seed demo
uvicorn app.main:app --port 8000

# worker (another terminal; required for report exports and background jobs)
celery -A app.controllers.tasks worker -Q default,ml --loglevel INFO --pool=solo

# frontend (another terminal)
cd frontend
npm ci && npm run dev            # http://localhost:3000 (proxies /api/* to :8000)
```

Development demo mode shows one-click sign-in buttons for the seeded personas (Amara Chen — student,
Dr. Elias Whitfield — instructor, Nadia Rahman — admin, Samira Haque — super admin, …). Demo mode is
impossible in production: the API refuses to start with `LMS_ENV=production` and `LMS_DEMO_MODE=true`,
and `POST /auth/demo-token` answers 404 whenever it's off.

## Run it (production-like, Docker)

```bash
cp .env.example .env     # replace every placeholder; never commit .env
docker compose up -d --build
docker compose run --rm api python -m app.seed bootstrap --slug my-uni --name "My University"
```

Only the Caddy proxy publishes a port (`WEB_PORT`, default 8080). See `docs/deployment.md`.

## Checks

```bash
cd backend && ruff check app tests && pytest                      # 282 passed
cd frontend && npm run lint && npm run typecheck && npm test && npm run build
ops/e2e_stack.sh && (cd frontend && npm run test:e2e)             # 14 passed
cd backend && python ../ops/contract_inventory.py                 # every client call has a route
```
