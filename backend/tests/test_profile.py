"""F03 integration tests. Run with ENV=test and DATABASE_URL pointing to lms_test."""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import settings
from app.controllers.controls import create_session
from app.database import Base, engine, get_db
from app.main import app
from app.models import Role, User, UserRole

API = "/api/v1"


@pytest.fixture
def accounts():
    if (
        settings.env != "test"
        or engine.url.database != "lms_test"
        or engine.dialect.name != "postgresql"
    ):
        pytest.skip("Requires a dedicated PostgreSQL lms_test database and ENV=test")
    with engine.connect() as conn:
        transaction = conn.begin()
        assert conn.scalar(text("select current_database()")) == "lms_test"
        schema = "profile_" + uuid.uuid4().hex
        conn.execute(text(f"CREATE SCHEMA {schema}"))
        conn.execute(text(f"SET LOCAL search_path TO {schema}"))
        Base.metadata.create_all(conn)

        def session():
            return Session(
                bind=conn, join_transaction_mode="create_savepoint", autoflush=False
            )

        def request_db():
            with session() as db:
                yield db

        headers = []
        with session() as db:
            role = Role(key="student", name="Student")
            for name in ("first", "second"):
                user = User(
                    email=f"{name}@example.org", full_name=name, avatar_initials="OLD"
                )
                user.roles.append(UserRole(role=role))
                db.add(user)
                db.flush()
                pair = create_session(
                    db, user, method="password", mfa_verified=False, ip=None, ua=None
                )
                headers.append({"Authorization": f"Bearer {pair.access_token}"})
            db.commit()

        app.dependency_overrides[get_db] = request_db
        try:
            with TestClient(app) as client:
                yield client, *headers
        finally:
            app.dependency_overrides.pop(get_db)
            transaction.rollback()


def test_profile_is_private_and_partial(accounts):
    client, first, second = accounts
    endpoint = API + "/app/me"
    assert client.get(endpoint).status_code == 401
    initial = client.get(endpoint, headers=first).json()
    assert initial["permissions"]["settings.access"]
    assert not initial["permissions"]["courses.access"]
    assert initial["nav"]
    data = {
        "phone": "01712345678",
        "full_name": "Dr Stu Dent",
        "timezone": "Asia/Dhaka",
        "email": "changed@example.org",
        "roles": ["admin"],
        "department": "Other",
    }
    saved = client.patch(API + "/me", headers=first, json=data)
    assert saved.status_code == 200
    user = saved.json()
    assert user["avatarInitials"] == "SD" and user["name"] == "Dr Stu Dent"
    assert user["timezone"] == "Asia/Dhaka" and user["phone"] == data["phone"]
    assert user["roles"] == ["student"] and user["email"] == "first@example.org"
    assert user["department"] is None
    assert client.get(endpoint, headers=first).json()["user"] == user
    assert client.get(endpoint, headers=second).json()["user"]["phone"] is None
    partial = client.patch(API + "/me", headers=first, json={"timezone": "UTC"}).json()
    assert partial["phone"] == data["phone"] and partial["name"] == user["name"]
    cleared = client.patch(API + "/me", headers=first, json={"phone": None})
    assert cleared.json()["phone"] is None
    assert client.get(endpoint, headers=first).json()["user"]["phone"] is None


def test_invalid_profile(accounts):
    client, headers, _ = accounts
    for body in (
        {"full_name": None},
        {"timezone": None},
        {"timezone": "Mars/Base"},
        {"phone": "abc"},
    ):
        assert client.patch(API + "/me", headers=headers, json=body).status_code == 422


def test_preferences_round_trip(accounts):
    client, first, second = accounts
    url = API + "/me/preferences"
    defaults = client.get(url, headers=first).json()
    assert defaults["digest"] == "none" and defaults["study_days"] == list(range(7))
    assert defaults["channels"] == {
        "in_app": True,
        "email": True,
        "sms": False,
        "push": False,
    }
    values = dict(
        defaults,
        quiet_hours_start="22:00",
        quiet_hours_end="07:00",
        study_days=[4, 2, 2],
        digest="weekly",
        events={"reminder": False},
    )
    saved = client.put(url, headers=first, json=values)
    assert saved.status_code == 200
    assert saved.json() == dict(values, study_days=[2, 4])
    for bad in (
        {"study_days": []},
        {"study_days": [7]},
        {"quiet_hours_start": "24:00"},
        {"study_window_end": "25:99"},
        {"study_block_minutes": 14},
        {"digest": "hourly"},
    ):
        assert client.put(url, headers=first, json=bad).status_code == 422
    assert client.get(url, headers=first).json() == saved.json()
    assert client.get(url, headers=second).json() == defaults
