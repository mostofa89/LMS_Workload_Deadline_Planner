"""Test setup: an in-memory SQLite database per test, shared by the app through `get_db`."""

from __future__ import annotations

import os
from datetime import timedelta
from types import SimpleNamespace

os.environ["DATABASE_URL"] = "sqlite://"
os.environ["ENV"] = "test"
os.environ["SMTP_HOST"] = ""
os.environ["JWT_SECRET"] = "for-tests-only-" + "j" * 32
os.environ["ENCRYPTION_KEY"] = "for-tests-only-" + "e" * 32
os.environ["RISK_MODEL_DIR"] = ""
os.environ["API_REQUESTS_PER_MINUTE"] = "0"  # the tests send more than a person would

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.controllers import controls, security
from app.database import Base, get_db, utcnow
from app.main import app
from app.models import Course, Institution, Program, Section, User, UserRole


@pytest.fixture
def db_factory():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False)

    def override():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override
    security.DEV_OUTBOX.clear()
    yield factory
    app.dependency_overrides.clear()
    engine.dispose()


@pytest.fixture
def db(db_factory):
    s = db_factory()
    yield s
    s.close()


@pytest.fixture
def client(db_factory):
    with TestClient(app) as c:
        yield c


@pytest.fixture
def institution(db):
    inst = Institution(name="Test University")
    db.add(inst)
    db.commit()
    return inst


@pytest.fixture
def account(db, institution):
    roles = controls.ensure_system_roles(db)

    def create(name, role, scope=None, tenant=None):
        user = User(institution_id=tenant or institution.id, email=f"{name}@example.com", full_name=name)
        db.add(user)
        db.flush()
        db.add(UserRole(user_id=user.id, role_id=roles[role].id,
                        scope_type=roles[role].default_scope, scope_id=scope))
        pair = controls.create_session(db, user, method="password", mfa_verified=True, ip=None, ua=None)
        db.commit()
        return SimpleNamespace(id=user.id, email=user.email,
                               headers={"Authorization": "Bearer " + pair.access_token})

    return create


@pytest.fixture
def course(client, account, db):
    admin = account("admin", "admin")
    alice, bob, cara = [account(name, "student") for name in ("alice", "bob", "cara")]
    today = utcnow().date()
    monday = today - timedelta(days=today.weekday())
    data = dict(code="CS", title="Computing", sections=[
        dict(code="A", student_emails=[alice.email, bob.email]),
        dict(code="B", student_emails=[cara.email]),
    ], assessments=[])
    batch = dict(term=dict(code="T", name="Term", start_date=str(monday - timedelta(days=42)),
                           end_date=str(monday + timedelta(days=42))),
                 department_code="D", department_name="Dept", program_code="P", program_name="Program",
                 courses=[data])

    def sync(*tasks):
        data["assessments"] = list(tasks)
        response = client.post("/api/v1/workload/import", headers=admin.headers, json=batch)
        assert response.status_code == 200, response.text
        return response.json()

    def task(title, day, hours=2, section="A", kind="assignment"):
        return dict(title=title, external_id=title, type=kind, section_codes=[section],
                    due_at=f"{monday + timedelta(days=day)}T12:00:00Z", estimated_hours=hours)

    term = sync()["term_id"]
    section = db.scalar(select(Section.id).where(Section.code == "A"))
    return SimpleNamespace(admin=admin, alice=alice, bob=bob, cara=cara, sync=sync, task=task,
                           monday=monday, term=term, section=section,
                           program=db.scalar(select(Course.program_id)),
                           department=db.scalar(select(Program.department_id)))
