"""Test harness: real PostgreSQL (schema via Alembic), one rolled-back
transaction per test, a seeded 'world' of roles and scopes."""

from __future__ import annotations

import os
import tempfile

os.environ.setdefault("LMS_ENV", "test")
os.environ.setdefault("LMS_DATABASE_URL", "postgresql+psycopg://postgres@localhost:5432/lms_test")
os.environ.setdefault("LMS_REDIS_URL", "redis://localhost:6379/15")
os.environ["LMS_JWT_SECRET"] = "test-jwt-secret-that-is-long-enough-0123456789"
os.environ["LMS_TOKEN_PEPPER"] = "test-pepper-that-is-long-enough-0123456789abcd"
os.environ["LMS_ENCRYPTION_KEY"] = "q3eY0M0yQyqQvC1cU1q7oM8i7hT3j8xZ7a3fK2m4Y5s="
os.environ["LMS_COOKIE_SECURE"] = "false"
# Volume limits are exercised by their own test (SEC-TEST-RL) with low limits.
os.environ["LMS_RATE_LIMIT_ENABLED"] = "false"
os.environ["LMS_UPLOAD_DIR"] = tempfile.mkdtemp(prefix="lms-up-")
os.environ["LMS_REPORT_DIR"] = tempfile.mkdtemp(prefix="lms-rep-")
os.environ["LMS_MODEL_DIR"] = tempfile.mkdtemp(prefix="lms-models-")

from collections.abc import Iterator  # noqa: E402

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app import database as dbmod  # noqa: E402
from app.config import get_settings  # noqa: E402

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def alembic_cfg(url: str) -> Config:
    cfg = Config(os.path.join(BACKEND, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(BACKEND, "migrations"))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


@pytest.fixture(scope="session")
def engine():  # type: ignore[no-untyped-def]
    url = get_settings().database_url
    eng = create_engine(url)
    with eng.begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
    command.upgrade(alembic_cfg(url), "head")
    yield eng
    eng.dispose()


class _NoCloseSession:
    """Lets inline jobs reuse the test transaction without closing it."""

    def __init__(self, s: Session) -> None:
        self._s = s

    def __call__(self) -> Session:
        return self  # type: ignore[return-value]

    def __enter__(self):  # type: ignore[no-untyped-def]
        return self

    def __exit__(self, *exc):  # type: ignore[no-untyped-def]
        return False

    def __getattr__(self, name: str):  # type: ignore[no-untyped-def]
        if name == "close":
            return lambda: None
        return getattr(self._s, name)


@pytest.fixture()
def db(engine, monkeypatch) -> Iterator[Session]:  # type: ignore[no-untyped-def]
    conn = engine.connect()
    trans = conn.begin()
    session = Session(bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False, autoflush=False)
    import app.controllers.tasks as tasks

    monkeypatch.setattr(tasks, "session_factory", lambda: _NoCloseSession(session))
    monkeypatch.setattr(dbmod, "session_factory", lambda: _NoCloseSession(session))
    yield session
    session.close()
    trans.rollback()
    conn.close()


@pytest.fixture()
def client(db: Session) -> Iterator[TestClient]:
    from app.database import get_db
    from app.main import app

    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture()
def world(db: Session):  # type: ignore[no-untyped-def]
    from tests.factories import build_world

    return build_world(db)


@pytest.fixture
def mfa_mandatory(monkeypatch):  # type: ignore[no-untyped-def]
    """Deployments may make 2FA mandatory per role (default: optional for all)."""
    monkeypatch.setattr(get_settings(), "mfa_required_roles", ["admin", "instructor", "registrar"])
