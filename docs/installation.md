# Installation guide (development)

Two ways to run it locally: **Docker Compose** (closest to production) or **native** (fastest to develop on).

## Prerequisites

| Native | Compose |
|---|---|
| Python 3.12+ (tested 3.13), Node 22, PostgreSQL 16, Redis 7 | Docker Engine 24+ with Compose v2 |

## Option A: Docker Compose

```bash
cp .env.example .env
# Replace EVERY placeholder in .env. Generate values with:
python -c "import secrets; print(secrets.token_urlsafe(48))"                                 # JWT secret, token pepper
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"    # encryption key
# For local HTTP testing set LMS_PUBLIC_APP_URL=http://localhost:8080 and
# LMS_ALLOWED_ORIGINS=["http://localhost:8080"] (keep LMS_COOKIE_SECURE=true; browsers treat localhost as secure).

docker compose up -d --build        # db, redis, migrate (one-shot), api, worker, worker-ml, beat, web
docker compose ps                   # migrate should be "exited (0)", the rest healthy
open http://localhost:8080
```

The `migrate` service runs `alembic upgrade head` and syncs the 10 built-in roles; everything else starts after
it succeeds. Demo data is refused in production mode; for a demo environment run it once with the
development flag:

```bash
docker compose run --rm -e LMS_ENV=development api python -m app.seed demo
```

### First administrator (production)

There is no hard-coded default account. Create the institution and a **single-use administrator registration
key** with the bootstrap command, then sign up with it at `/signup` → *Staff*:

```bash
docker compose run --rm api python -m app.seed bootstrap --slug my-uni --name "My University" --timezone Asia/Dhaka
# prints: "Single-use system_admin registration key (valid 3 days, shown once): LMS-..."
```

The new administrator confirms their email, signs in, and can then issue registration keys for other staff
(Administration → **Registration keys**) and open student sign-up.

### Sign-up settings (Administration → System settings)

| Setting | Default | Effect |
|---|---|---|
| `signup.students_open` | true | Students can create their own accounts (email confirmation required) |
| `signup.allowed_email_domains` | [] | If set (e.g. `["uni.edu"]`), student sign-up is limited to these domains |
| `signup.guardians_open` | true | Parents/guardians can sign up with a code issued by a student |

Staff never sign up without a key, whatever these settings are.

## Option B: native

```bash
# 1. Services
createdb lms_dev                                 # PostgreSQL
redis-server --daemonize yes                     # Redis

# 2. Backend
python -m venv .venv && . .venv/bin/activate
pip install -r backend/requirements-dev.txt
export LMS_ENV=development LMS_DATABASE_URL=postgresql+psycopg://$USER@localhost:5432/lms_dev \
       LMS_REDIS_URL=redis://localhost:6379/0 LMS_COOKIE_SECURE=false LMS_MODEL_DIR=$PWD/.models
cd backend
alembic upgrade head                # 0001 → 0006
python -m app.seed roles
python -m app.seed demo            # NON-PRODUCTION demo data; trains all 10 models as candidates (LMS_DEMO_SKIP_ML=1 to skip)
uvicorn app.main:app --reload --port 8000

# 3. Workers (two more terminals, same environment)
celery -A app.controllers.tasks worker -Q default,ml --loglevel INFO
celery -A app.controllers.tasks beat --loglevel INFO

# 4. Frontend
cd frontend && npm ci && npm run dev            # http://localhost:3000 (proxies /api/* to :8000)
```

In development, secrets that are not set are generated per process. If you run the API and workers as
separate processes, set `LMS_JWT_SECRET`, `LMS_TOKEN_PEPPER` and `LMS_ENCRYPTION_KEY` explicitly so that they
agree.

## Demo accounts

Password for all: `Demo-password-2026!` (printed by the seed). Domain `@demo.example.edu`.

| Role | Sign in as |
|---|---|
| Student | `student1` … `student20` |
| Instructor | `instructor1` … `instructor5` |
| Teaching Assistant | `ta` |
| Course Coordinator | `coordinator` |
| Department Head | `head` |
| Academic Advisor | `advisor` |
| Parent / Guardian | `guardian` |
| Registrar | `registrar` |
| System Administrator | `admin` |
| Support / Helpdesk | `helpdesk` |

2FA is optional by default; set `LMS_MFA_REQUIRED_ROLES` (e.g. `["system_admin"]`) to make it mandatory for
roles. Simulated emails (verification links, sign-in codes, reset links) are visible to the signed-in user at
`GET /api/v1/dev/outbox` in development only (404 in production).

## Running the tests

See `testing.md` §Commands. Short version:

```bash
cd backend && pytest                       # needs PostgreSQL + Redis; creates lms_test
cd frontend && npm test && npm run test:e2e
```

## Configuration reference

All settings are environment variables with the `LMS_` prefix (see `.env.example` and
`backend/app/config.py`). The important ones:

| Variable | Default | Meaning |
|---|---|---|
| `LMS_ENV` | development | `production` enforces strong secrets, secure cookies, no wildcard origins, no API docs |
| `LMS_DATABASE_URL`, `LMS_REDIS_URL` | local | PostgreSQL and Redis |
| `LMS_JWT_SECRET`, `LMS_TOKEN_PEPPER`, `LMS_ENCRYPTION_KEY` | none | required in production (≥ 32 chars, not placeholders; Fernet key) |
| `LMS_PUBLIC_APP_URL`, `LMS_ALLOWED_ORIGINS` | | used for links in emails, CORS and Origin checks |
| `LMS_ACCESS_TOKEN_MINUTES`, `LMS_REFRESH_TOKEN_DAYS` | 15, 7 | token lifetimes |
| `LMS_MFA_REQUIRED_ROLES` | `[]` | roles that must enrol 2FA |
| `LMS_REQUIRE_EMAIL_VERIFICATION`, `LMS_EMAIL_VERIFICATION_HOURS` | true, 48 | verification links |
| `LMS_RATE_LIMIT_*` | see `api.md` | request-volume limits |
| `LMS_EMAIL_PROVIDER` | simulated | `smtp` with `LMS_SMTP_*` to send real email (adapter written, not verified here) |
| `LMS_GOOGLE_CLIENT_ID`, `LMS_GOOGLE_CLIENT_SECRET` | none | Turn on Sign in with Google and live Google Calendar sync. See [oauth-setup.md](oauth-setup.md) |
| `LMS_APPLE_TEAM_ID`, `LMS_APPLE_CLIENT_ID`, `LMS_APPLE_KEY_ID`, `LMS_APPLE_PRIVATE_KEY` | none | Turn on Sign in with Apple (HTTPS domain required). See [oauth-setup.md](oauth-setup.md) |
| `LMS_MODEL_DIR` | /var/lib/lms/models | ML artifacts (outside production, the default falls back to `<repo>/.models`) |
| `LMS_REPORT_DIR` / `LMS_UPLOAD_DIR` | /var/lib/lms/reports, /var/lib/lms/uploads | Outside production the defaults fall back to `<repo>/.reports` and `<repo>/.uploads`, so the API and the worker find the same files |
| `LMS_TASKS_EAGER` | false | Run background jobs (report generation, deliveries) inside the API process instead of a Celery worker; for single-process development only |
| `LMS_DB_POOL_SIZE`, `LMS_DB_MAX_OVERFLOW` | 5, 5 | connections per process |
