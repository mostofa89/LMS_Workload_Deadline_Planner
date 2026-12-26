"""Characterization tests: record what the API does today, bugs included, so a refactoring can be checked.

- Database: a temporary PostgreSQL server started for the run and deleted after it. `.env` is not used.
- Time: frozen. It moves one second per API call, or when a test calls `clock.tick(...)`.
- Snapshots: full answers, audit rows and emails in `snapshots/`. After an intended change of
  behaviour, rewrite them with `UPDATE_SNAPSHOTS=1 python -m pytest tests/characterization`, then
  review the diff.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import uuid
from datetime import datetime, timedelta, timezone
from itertools import count
from pathlib import Path
from types import SimpleNamespace

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker

from app import database
from app.config import Settings, get_settings
from app.controllers import notifications
from app.controllers.security import hash_password
from app.main import app
from app.models import Record, User

SNAPSHOTS = Path(__file__).parent / "snapshots"
PASSWORD = "Correct-Horse-42"
PASSWORD_HASH = hash_password(PASSWORD)


# ---------------------------------------------------------------- temporary PostgreSQL


@pytest.fixture(scope="session")
def postgres(tmp_path_factory):
    if not (shutil.which("initdb") and shutil.which("pg_ctl")):
        pytest.skip("needs PostgreSQL's initdb and pg_ctl on PATH")
    data = str(tmp_path_factory.mktemp("postgres") / "data")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    subprocess.run(["initdb", "-D", data, "-U", "test", "-A", "trust", "-E", "UTF8", "--locale=C"],
                   check=True, capture_output=True)
    options = f"-p {port} -c listen_addresses=127.0.0.1 -c unix_socket_directories='' -c fsync=off -c timezone=UTC"
    subprocess.run(["pg_ctl", "-D", data, "-o", options, "-l", data + ".log", "-w", "start"],
                   check=True, stdout=subprocess.DEVNULL)
    engine = create_engine(f"postgresql+psycopg://test@127.0.0.1:{port}/postgres")
    try:
        database.Base.metadata.create_all(engine)
        yield engine
    finally:
        engine.dispose()
        subprocess.run(["pg_ctl", "-D", data, "-m", "immediate", "stop"], check=True, stdout=subprocess.DEVNULL)
        shutil.rmtree(data)


@pytest.fixture
def db_factory(postgres, monkeypatch):
    """Replaces the SQLite `db_factory`, so every fixture in tests/conftest.py uses PostgreSQL here."""
    tables = ", ".join(f'"{name}"' for name in database.Base.metadata.tables)
    with postgres.begin() as connection:
        connection.execute(text(f"TRUNCATE {tables} CASCADE"))
    factory = sessionmaker(bind=postgres, autoflush=False)

    def override():
        with factory() as session:
            yield session

    monkeypatch.setattr(database, "SessionLocal", factory)  # app start-up seeds the built-in roles
    monkeypatch.setitem(app.dependency_overrides, database.get_db, override)
    notifications.DEV_OUTBOX.clear()
    return factory


@pytest.fixture
def client(db_factory):
    with TestClient(app, raise_server_exceptions=False) as c:  # a crash is a 500 answer, as for a browser
        yield c


# ---------------------------------------------------------------- repeatable time, ids and settings


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 3, 11, 9, tzinfo=timezone.utc)  # a Wednesday

    def tick(self, **delta: float) -> None:
        self.now += timedelta(**(delta or {"seconds": 1}))


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    clock = Clock()

    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock.now.astimezone(tz)

    monkeypatch.setattr(database, "datetime", Frozen)  # utcnow()
    monkeypatch.setattr(jwt.api_jwt, "datetime", Frozen)  # token expiry
    return clock


@pytest.fixture(autouse=True)
def repeatable(monkeypatch):
    """Default settings whatever `.env` says, and ids that sort in creation order."""
    defaults = Settings.model_construct()
    for name in [n for n, field in Settings.model_fields.items() if not field.is_required()]:
        monkeypatch.setattr(get_settings(), name, getattr(defaults, name))
    numbers = count(1)
    monkeypatch.setattr(uuid, "os", SimpleNamespace(urandom=lambda size: (next(numbers) << 80).to_bytes(size, "big")))


# ---------------------------------------------------------------- people


@pytest.fixture
def person(account, db):
    """Like `account`, but able to sign in with PASSWORD."""

    def create(name, role="student", scope=None, tenant=None, **fields):
        who = account(name, role, scope, tenant)
        user = db.get(User, who.id)
        user.password_hash, user.email_verified_at = PASSWORD_HASH, database.utcnow()
        for field, value in fields.items():
            setattr(user, field, value)
        db.commit()
        return who

    return create


# ---------------------------------------------------------------- recording


SECRET_FIELDS = {"access_token", "refresh_token", "mfa_token", "signup_token", "secret", "otpauth_uri", "raw_key",
                 "recovery_codes", "key_hint", "code_hint"}
PATTERNS = [
    (re.compile(r"eyJ[\w-]+\.[\w-]+\.[\w-]+"), "<jwt>"),
    (re.compile(r"token=[\w-]+"), "token=<token>"),
    (re.compile(r"\b[A-Z]{2,5}(-[A-Z2-9]{4}){3,}\b"), "<code>"),
    (re.compile(r"••••\w{4}"), "••••<hint>"),
    (re.compile(r"(?<= is )\d{6}\b"), "<6 digits>"),  # emailed codes
]
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")


class Recorder:
    """Calls the API and keeps a transcript: `api(who, method, path, **request)`."""

    def __init__(self, client, clock, db_factory) -> None:
        self.client, self.clock, self.db_factory = client, clock, db_factory
        self.calls: list[dict] = []
        self.state: dict[str, list] = {}

    def __call__(self, who, method, path, **request):
        self.clock.tick()
        headers = {**(who.headers if who else {}), **request.pop("headers", {})}
        response = self.client.request(method, "/api/v1" + path, headers=headers, follow_redirects=False, **request)
        call = {"call": f"{method} {path}", "status": response.status_code, "body": self._body(response)}
        for name in ("cache-control", "content-disposition", "location", "retry-after"):
            if name in response.headers:
                call[name] = response.headers[name]
        cookies = response.headers.get_list("set-cookie")
        if cookies:
            call["set-cookie"] = [re.sub(r"=[^;]*", "=" + ("<value>" if c.split(";")[0].split("=")[1].strip('"') else ""),
                                         re.sub(r"expires=[^;]+; ", "", c), count=1) for c in cookies]
        self.calls.append(call)
        return response

    @staticmethod
    def _body(response):
        if response.headers.get("content-type", "").startswith("application/json"):
            return response.json()
        return response.text or None

    def rows(self, model, *columns) -> None:
        """Adds a table's rows, in the order they were written, to the snapshot."""
        with self.db_factory() as db:
            found = db.execute(select(*(getattr(model, c) for c in columns)).order_by(text(f'"{model.__tablename__}".ctid')))
            self.state[model.__tablename__] = [dict(zip(columns, row)) for row in found]

    def check(self, name: str) -> None:
        """Compares everything recorded with `snapshots/<name>.json`."""
        self.rows(Record, "action", "category", "actor_id", "institution_id", "target_type", "target_id", "summary",
                  "ip", "meta")
        found = {"calls": self.calls, **self.state, "emails": list(notifications.DEV_OUTBOX)}
        found = _clean(json.loads(json.dumps(found, default=str)))
        ids: dict[str, str] = {}
        content = UUID.sub(lambda m: ids.setdefault(m[0], f"<id {len(ids) + 1}>"),
                           json.dumps(found, indent=1, ensure_ascii=False)) + "\n"
        file = SNAPSHOTS / f"{name}.json"
        if os.environ.get("UPDATE_SNAPSHOTS"):
            file.write_text(content, encoding="utf-8")
        assert json.loads(content) == json.loads(file.read_text(encoding="utf-8"))


def _clean(value, field=None):
    if isinstance(value, dict):
        return {_clean(k): _clean(v, k) for k, v in value.items()}
    if field in SECRET_FIELDS and value is not None:
        return f"<{len(value)} codes>" if isinstance(value, list) else "<secret>"
    if isinstance(value, list):
        return [_clean(v) for v in value]
    if isinstance(value, str):
        for pattern, replacement in PATTERNS:
            value = pattern.sub(replacement, value)
    return value


@pytest.fixture
def api(client, clock, db_factory):
    return Recorder(client, clock, db_factory)


def answer(response) -> tuple[int, str | None]:
    """(status, code), which is what a refusal test compares."""
    return response.status_code, response.json().get("code")
