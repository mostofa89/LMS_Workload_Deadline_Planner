"""Test harness: a real PostgreSQL database (schema built by the Alembic migrations), one rolled-back
transaction per test, and a seeded "world" with every role, scope and a few courses."""

from __future__ import annotations

import os
import tempfile

os.environ["LMS_ENV"] = "test"
os.environ.setdefault("LMS_DATABASE_URL", "postgresql+psycopg://postgres@localhost:5432/lms_test")
os.environ["LMS_JWT_SECRET"] = "test-jwt-secret-that-is-long-enough-0123456789"
os.environ["LMS_TOKEN_PEPPER"] = "test-pepper-that-is-long-enough-0123456789abcd"
os.environ["LMS_ENCRYPTION_KEY"] = "q3eY0M0yQyqQvC1cU1q7oM8i7hT3j8xZ7a3fK2m4Y5s="
os.environ["LMS_COOKIE_SECURE"] = "false"
os.environ["LMS_RATE_LIMIT_ENABLED"] = "false"
os.environ["LMS_ALLOWED_ORIGINS"] = '["http://testserver","http://localhost:3000"]'
os.environ["LMS_CHAT_PROVIDER"] = "none"
os.environ["LMS_UPLOAD_DIR"] = tempfile.mkdtemp(prefix="lms-up-")
os.environ["LMS_REPORT_DIR"] = tempfile.mkdtemp(prefix="lms-rep-")
os.environ["LMS_MODEL_DIR"] = tempfile.mkdtemp(prefix="lms-models-")

import uuid  # noqa: E402
from collections.abc import Iterator  # noqa: E402
from datetime import date, datetime, timedelta  # noqa: E402
from types import SimpleNamespace  # noqa: E402
from typing import Any  # noqa: E402

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.controllers import controller_helpers  # noqa: E402
from app.controllers.controller_helpers import (  # noqa: E402
    create_session,
    ensure_system_roles,
    sync_teaching_assignment,
)
from app.models.models import (  # noqa: E402
    AdvisorAssignment,
    Assessment,
    Cohort,
    Course,
    Department,
    Enrollment,
    GuardianLink,
    Institution,
    Program,
    Section,
    Term,
    User,
    UserPreferences,
    UserRole,
)
from app.security import hash_password  # noqa: E402
from app.utils import utcnow  # noqa: E402

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
API = "/api/v1"
PASSWORD = "Correct-horse-battery-42"
_PASSWORD_HASH = hash_password(PASSWORD)


@pytest.fixture(scope="session")
def engine():  # type: ignore[no-untyped-def]
    """Fresh schema from the migrations, so tests also prove the migrations and models agree."""
    url = get_settings().database_url
    assert url.rsplit("/", 1)[-1].startswith("lms_test"), "tests must never run against a non-test database"
    eng = create_engine(url)
    with eng.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
    cfg = Config(os.path.join(BACKEND, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(BACKEND, "migrations"))
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")
    yield eng
    eng.dispose()


class _SharedSession:
    """Lets background-job code (which opens its own session) run inside the test transaction."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def __enter__(self) -> Session:
        return self._session

    def __exit__(self, *exc: object) -> bool:
        return False


@pytest.fixture()
def db(engine, monkeypatch) -> Iterator[Session]:  # type: ignore[no-untyped-def]
    conn = engine.connect()
    trans = conn.begin()
    session = Session(bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False, autoflush=False)
    monkeypatch.setattr(controller_helpers, "new_session", lambda: _SharedSession(session))
    yield session
    session.close()
    trans.rollback()
    conn.close()


@pytest.fixture()
def client(db: Session) -> Iterator[TestClient]:
    from app.database import get_db
    from app.main import app

    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


# ============================================================
# TEST WORLD
# ============================================================


def make_user(
    db: Session,
    inst: Institution,
    name: str,
    roles: list[tuple[str, str, uuid.UUID | None]],
    role_rows: dict[str, Any],
    granted: list[str] | None = None,
    verified: bool = True,
    **prefs: Any,
) -> User:
    user = User(
        institution_id=inst.id,
        email=f"{name.lower().replace(' ', '.')}@campus-test.edu",
        full_name=name,
        password_hash=_PASSWORD_HASH,
        timezone="Asia/Dhaka",
        email_verified_at=utcnow() if verified else None,
    )
    db.add(user)
    db.flush()
    db.add(UserPreferences(user_id=user.id, **prefs))
    for key, scope_type, scope_id in roles:
        grant = UserRole(
            user_id=user.id,
            role_id=role_rows[key].id,
            scope_type=scope_type,
            scope_id=scope_id,
            granted_capabilities=granted if key == "teaching_assistant" else None,
        )
        db.add(grant)
        db.flush()
        sync_teaching_assignment(db, grant, key, None)
    db.flush()
    return user


def auth_headers(db: Session, user: User) -> dict[str, str]:
    pair = create_session(db, user, method="password", mfa_verified=True, ip="127.0.0.1", ua="pytest")
    db.flush()
    return {"Authorization": f"Bearer {pair.access_token}"}


def make_assessment(
    db: Session,
    section: Section,
    *,
    kind: str = "assignment",
    weight: float = 10,
    due: datetime | None = None,
    effort: float = 5,
    state: str = "published",
    release: datetime | None = None,
    title: str | None = None,
) -> Assessment:
    a = Assessment(
        institution_id=section.course.institution_id,
        section_id=section.id,
        kind=kind,
        title=title or f"{kind.title()} {uuid.uuid4().hex[:4]}",
        due_at=due or utcnow() + timedelta(days=5),
        weight=weight,
        estimated_effort_hours=effort,
        state=state,
        release_at=release,
        published_at=utcnow() if state == "published" else None,
    )
    db.add(a)
    db.flush()
    return a


@pytest.fixture()
def world(db: Session) -> SimpleNamespace:
    roles = ensure_system_roles(db)
    inst = Institution(name="Test University", slug=f"tu-{uuid.uuid4().hex[:6]}", timezone="Asia/Dhaka")
    inst2 = Institution(name="Other University", slug=f"ou-{uuid.uuid4().hex[:6]}", timezone="UTC")
    db.add_all([inst, inst2])
    db.flush()
    dept = Department(institution_id=inst.id, code="CSE", name="Computer Science")
    dept2 = Department(institution_id=inst.id, code="EEE", name="Electrical Engineering")
    db.add_all([dept, dept2])
    db.flush()
    prog = Program(institution_id=inst.id, department_id=dept.id, code="BSCSE", name="BSc in CSE")
    db.add(prog)
    db.flush()
    cohort = Cohort(institution_id=inst.id, program_id=prog.id, code="2024", name="Intake 2024")
    today = utcnow().date()
    term = Term(
        institution_id=inst.id,
        code="T1",
        name="Current Term",
        start_date=today - timedelta(days=30),
        end_date=today + timedelta(days=90),
    )
    db.add_all([cohort, term])
    db.flush()
    c1 = Course(
        institution_id=inst.id, department_id=dept.id, term_id=term.id, code="CSE470", title="Software Engineering"
    )
    c2 = Course(
        institution_id=inst.id, department_id=dept.id, term_id=term.id, code="CSE422", title="Artificial Intelligence"
    )
    c3 = Course(institution_id=inst.id, department_id=dept2.id, term_id=term.id, code="EEE101", title="Circuits")
    db.add_all([c1, c2, c3])
    db.flush()
    s1 = Section(
        course_id=c1.id,
        code="01",
        cohort_id=cohort.id,
        schedule=[{"weekday": 0, "start": "09:00", "end": "10:30", "room": "UB-101"}],
    )
    s2 = Section(course_id=c2.id, code="01", cohort_id=cohort.id, schedule=[])
    s3 = Section(course_id=c3.id, code="01", cohort_id=None, schedule=[])
    db.add_all([s1, s2, s3])
    db.flush()
    w = SimpleNamespace(
        inst=inst,
        inst2=inst2,
        dept=dept,
        dept2=dept2,
        program=prog,
        cohort=cohort,
        term=term,
        c1=c1,
        c2=c2,
        c3=c3,
        s1=s1,
        s2=s2,
        s3=s3,
        roles=roles,
    )

    def mk(name: str, grants: list[tuple[str, str, uuid.UUID | None]], **kw: Any) -> User:
        return make_user(db, inst, name, grants, roles, **kw)

    w.admin = mk("Ada Admin", [("admin", "institution", None)])
    w.superadmin = mk("Sam Superadmin", [("superadmin", "institution", None)])
    w.instructor = mk("Ivan Instructor", [("instructor", "section", s1.id)])
    w.instructor2 = mk("Iris Instructor", [("instructor", "section", s2.id)])
    w.ta = mk(
        "Tara Assistant",
        [("teaching_assistant", "section", s1.id)],
        granted=["course.read", "assessment.read", "submission.read"],
    )
    w.coordinator = mk("Cora Coordinator", [("coordinator", "program", prog.id)])
    w.dept_head = mk("Dev Head", [("department_head", "department", dept.id)])
    w.advisor = mk("Avi Advisor", [("advisor", "institution", None)])
    w.guardian = mk("Gail Guardian", [("parent", "institution", None)])
    w.registrar = mk("Remy Registrar", [("registrar", "institution", None)])
    w.helpdesk = mk("Hal Helpdesk", [("support", "institution", None)])
    w.students = [
        mk(f"Student {i:02d}", [("student", "self", None)], available_hours_per_week=20.0, daily_available_hours=4.0)
        for i in range(12)
    ]
    w.student = w.students[0]
    w.other_student = mk("Olive Other", [("student", "self", None)])
    for st in w.students:
        db.add_all([Enrollment(section_id=s1.id, student_id=st.id), Enrollment(section_id=s2.id, student_id=st.id)])
    db.add(Enrollment(section_id=s3.id, student_id=w.other_student.id))
    db.add(AdvisorAssignment(advisor_id=w.advisor.id, student_id=w.student.id))
    w.foreign = make_user(db, inst2, "Fay Foreign", [("admin", "institution", None)], roles)
    db.flush()
    w.h = lambda u: auth_headers(db, u)

    def link(
        consent: bool = True, verified: bool = True, fields: list[str] | None = None, notify: bool = False
    ) -> GuardianLink:
        row = GuardianLink(
            guardian_id=w.guardian.id,
            student_id=w.student.id,
            status="active",
            student_consented_at=utcnow() if consent else None,
            verified_at=utcnow() if verified else None,
            permitted_fields=fields or ["deadlines", "workload_level"],
            notify=notify,
        )
        db.add(row)
        db.flush()
        return row

    w.link = link
    w.today = date.today()
    return w
