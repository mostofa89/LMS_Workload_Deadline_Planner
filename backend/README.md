# WorkloadHub backend

FastAPI + SQLAlchemy 2 + PostgreSQL. One package (`app/`), organised by numbered FEATURE sections
(F01–F32), plus one background worker. No broker and no Redis.

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env                 # development settings; edit the database URL if needed
alembic upgrade head
python -m app.seed roles && python -m app.seed demo
uvicorn app.main:app --reload        # http://localhost:8000/api/v1/docs
python -m app.worker                 # second terminal
```

| Command | What it does |
| --- | --- |
| `python -m app.seed roles` | Create or refresh the built-in roles (idempotent; safe in production) |
| `python -m app.seed bootstrap --slug S --name N` | Create an institution and print a single-use super-administrator registration key |
| `python -m app.seed demo` / `more` | Demo data (refuses to run in production) |
| `python -m app.seed activate-models [TASK ...]` | Activate the newest gate-passing model candidates |
| `python -m app.worker [--once]` | Background jobs: reminders, deliveries, scheduled publishing, reports, training |
| `python -m pytest -o addopts="-p no:cacheprovider" -q` | Test suite (needs a PostgreSQL database named `lms_test`) |

Where things are: `../docs/architecture.md`. Feature map: `../docs/feature-registry.md`.
