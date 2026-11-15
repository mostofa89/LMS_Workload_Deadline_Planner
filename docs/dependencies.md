# Dependency report (backend)

Pinned in `backend/requirements.txt` (runtime) and `backend/requirements-dev.txt` (checks). `pip-audit -r
requirements.txt` on 2026-11-15: **no known vulnerabilities**. `pip check`: no broken requirements.

## Runtime

| Package | Version | Why it is needed |
| --- | --- | --- |
| fastapi | 0.162.0 | Web framework, validation, OpenAPI (brings Starlette) |
| uvicorn[standard] | 0.34.2 | ASGI server |
| python-multipart | 0.0.33 | Form and file uploads (submissions, roster CSV) |
| sqlalchemy | 2.0.40 | ORM and SQL building |
| alembic | 1.15.2 | Schema migrations |
| psycopg[binary] | 3.2.6 | PostgreSQL driver |
| pydantic / pydantic-settings | 2.11.4 / 2.9.1 | Schemas; configuration from environment variables |
| email-validator | 2.2.0 | `EmailStr` validation |
| tzdata | 2025.2 | IANA time zones for `zoneinfo` on every platform |
| argon2-cffi | 23.1.0 | Argon2id password hashing |
| PyJWT | 2.15.1 | Access tokens; verifying Google/Apple ID tokens |
| cryptography | 50.0.2 | Fernet encryption of stored secrets (TOTP seeds, calendar tokens), Apple client-secret signing |
| httpx | 0.28.1 | Outbound HTTP: OAuth token exchange, Google Calendar, Ollama; also the test client |
| openpyxl | 3.1.5 | XLSX report exports |
| reportlab | 4.4.0 | PDF report exports |
| scikit-learn | 1.9.1 | The 10 prediction models (brings SciPy) |
| numpy / pandas | 2.5.4 / 3.1.0 | Feature frames for training and scoring |
| joblib | 1.6.0 | Model artifact files |

## Development

pytest 8.3.5, ruff 0.11.8, mypy 1.15.0, bandit 1.8.3, pip-audit 2.9.0.

## Removed in the rebuild

| Package | Why it went |
| --- | --- |
| celery, kombu, redis | Background work now runs in `python -m app.worker` with a PostgreSQL job ledger (ADR-0013) |
| pyotp | TOTP (RFC 6238) is about 30 lines with `hmac`/`hashlib` in `security.py` |
| starlette (explicit pin) | Comes with FastAPI at a compatible version |
| scipy (explicit pin) | Comes with scikit-learn |
| fakeredis, time-machine (dev) | No Redis to fake; tests pass explicit `now` values instead of freezing time |

The frontend's dependencies are unchanged; see ADR-0009.
