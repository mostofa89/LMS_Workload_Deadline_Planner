"""Fahim's features (5, 7, 8, 11, 20, 23) on a temporary PostgreSQL database, through the API."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app import database
from app.controllers import notifications
from app.main import app
from app.models import Department, Institution, Term
from tests.postgres import temporary_server

COURSES = "/api/v1/academics"  # courses, sections, enrollments, assessments
WORK = "/api/v1/academics"  # extensions, late policies, submissions
COMMUNITY = "/api/v1/community"
DASHBOARD = "/api/v1/dashboard/me"
REPORTS = "/api/v1/reports"


@pytest.fixture(scope="session")
def postgres(tmp_path_factory):
    with temporary_server(tmp_path_factory.mktemp("postgres")) as url:
        engine = create_engine(url)
        database.Base.metadata.create_all(engine)
        yield engine
        engine.dispose()


@pytest.fixture
def db_factory(postgres, monkeypatch):
    """Replaces the SQLite `db_factory` of tests/conftest.py."""
    tables = ", ".join(f'"{name}"' for name in database.Base.metadata.tables)
    with postgres.begin() as connection:
        connection.execute(text(f"TRUNCATE {tables} CASCADE"))
    factory = sessionmaker(bind=postgres, autoflush=False)

    def override():
        with factory() as session:
            yield session

    monkeypatch.setattr(database, "SessionLocal", factory)
    monkeypatch.setitem(app.dependency_overrides, database.get_db, override)
    notifications.DEV_OUTBOX.clear()
    return factory


@pytest.fixture
def call(client):
    """call(person, "GET", path, 200, json=...) checks the status and returns the answer."""

    def send(who, method, path, expected, **request):
        response = client.request(method, path, headers=who.headers if who else {}, **request)
        assert response.status_code == expected, response.text
        if response.headers.get("content-type", "").startswith("application/json"):
            return response.json()
        return response

    return send


@pytest.fixture
def other_institution(db):
    other = Institution(name="Other University")
    db.add(other)
    db.commit()
    return other.id


@pytest.fixture
def catalog(db, institution, other_institution):
    """The term and department that the courses below name."""
    today = database.utcnow().date()
    for key in (institution.id, other_institution):
        db.add(Department(institution_id=key, code="CSE", name="Computer Science"))
        db.add(Term(institution_id=key, code="F26", name="Fall 2026", start_date=today - timedelta(days=60),
                    end_date=today + timedelta(days=60)))
    db.commit()


def ahead(days: float) -> str:
    """A time this many days from now, as the API takes it."""
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


def moment(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def course_body(code="CS1", **fields) -> dict:
    return {"course_code": code, "title": "Computing", "department": "CSE", "term": "F26"} | fields


@pytest.fixture
def campus(call, account, catalog, other_institution):
    """A course with one section, its instructor, an enrolled student and people without a part in it."""
    admin, ines, omar = account("admin", "admin"), account("ines", "instructor"), account("omar", "instructor")
    sam, zoe = account("sam", "student"), account("zoe", "student")
    course = call(admin, "POST", f"{COURSES}/courses", 201, json=course_body())
    section = call(admin, "POST", f"{COURSES}/courses/{course['id']}/sections", 201,
                   json={"section_code": "A", "instructor_id": str(ines.id), "schedule_info": "Sun 10:00"})
    enrollments = f"{COURSES}/sections/{section['id']}/enrollments"
    call(admin, "POST", enrollments, 201, json={"student_id": str(sam.id)})

    def assessment(title="Essay", due=5, by=ines, **fields):
        body = {"title": title, "due_at": ahead(due), "status": "published", "estimated_effort_hours": 4} | fields
        return call(by, "POST", f"{COURSES}/sections/{section['id']}/assessments", 201, json=body)

    return SimpleNamespace(admin=admin, ines=ines, omar=omar, sam=sam, zoe=zoe, course=course, section=section,
                           enrollments=enrollments, assessments=f"{COURSES}/sections/{section['id']}/assessments",
                           assessment=assessment,
                           stranger=account("stranger", "instructor", tenant=other_institution))
