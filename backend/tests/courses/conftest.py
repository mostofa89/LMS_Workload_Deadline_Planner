"""Asif's features (3, 4, 6, 9, 10) on tables made by the migrations, in a transaction that is never saved."""

from contextlib import nullcontext
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.controllers.controls import create_session
from app.database import get_db, utcnow
from app.main import app
from app.models import (
    Cohort,
    Course,
    Department,
    Enrollment,
    Institution,
    Program,
    Role,
    Section,
    Term,
    User,
    UserRole,
)
from tests.postgres import temporary_server


@pytest.fixture(scope="session")
def migrated(tmp_path_factory):
    """One transaction on a temporary server, with the tables that the migrations make."""
    with temporary_server(tmp_path_factory.mktemp("postgres")) as url:
        engine = create_engine(url)
        with engine.connect() as conn:
            outer = conn.begin()
            cfg = Config()
            cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[2] / "migrations"))
            # env.py normally opens a separate engine. Keep all DDL on this transaction.
            with pytest.MonkeyPatch.context() as patch:
                patch.setattr(
                    "sqlalchemy.engine_from_config",
                    lambda *a, **kw: SimpleNamespace(connect=lambda: nullcontext(conn)),
                )
                command.upgrade(cfg, "head")
            yield conn
            outer.rollback()
        engine.dispose()


@pytest.fixture
def db(migrated):
    checkpoint = migrated.begin_nested()
    try:
        with Session(bind=migrated, join_transaction_mode="create_savepoint", expire_on_commit=False) as session:
            yield session
    finally:
        checkpoint.rollback()


@pytest.fixture
def client(db):
    def request_db():
        with Session(bind=db.get_bind(), join_transaction_mode="create_savepoint", autoflush=False) as session:
            yield session

    app.dependency_overrides[get_db] = request_db
    try:
        with TestClient(app) as api:
            yield api
    finally:
        app.dependency_overrides.pop(get_db)


@pytest.fixture
def world(db):
    def add(model, **kw):
        row = model(**kw)
        db.add(row)
        db.flush()
        return row

    inst = add(Institution, name="University")
    inst2 = add(Institution, name="Other")
    dept = add(Department, institution_id=inst.id, code="CSE", name="Computer Science")
    program = add(Program, institution_id=inst.id, department_id=dept.id, code="CS", name="CS")
    cohort = add(Cohort, institution_id=inst.id, program_id=program.id, code="2024", name="Class")
    today = utcnow().date()
    term = add(
        Term,
        institution_id=inst.id,
        code="T1",
        name="Current Term",
        start_date=today - timedelta(days=10),
        end_date=today + timedelta(days=90),
    )

    def course(code):
        return add(Course, institution_id=inst.id, department_id=dept.id, term_id=term.id, code=code, title=code)

    c1 = course("CSE470")
    s1 = add(Section, institution_id=inst.id, course_id=c1.id, code="01", cohort_id=cohort.id)
    s2 = add(Section, institution_id=inst.id, course_id=course("CSE422").id, code="01")
    roles = {}
    headers = {}

    def account(name, key, scope="institution", sid=None):
        if key not in roles:
            roles[key] = add(Role, key=key, name=key, institution_id=inst.id)
        user = add(
            User, full_name=name, email=name.lower().replace(" ", ".") + "@example.org", institution_id=inst.id
        )
        add(UserRole, user_id=user.id, role_id=roles[key].id, scope_type=scope, scope_id=sid)
        pair = create_session(db, user, method="password", mfa_verified=False, ip=None, ua=None)
        headers[user.id] = {"Authorization": f"Bearer {pair.access_token}"}
        return user

    students = [account(f"Student {i}", "student", "self") for i in range(12)]
    for student in students:
        add(Enrollment, section_id=s1.id, student_id=student.id)
    add(Enrollment, section_id=s2.id, student_id=students[0].id)
    return SimpleNamespace(
        inst=inst,
        inst2=inst2,
        dept=dept,
        cohort=cohort,
        term=term,
        c1=c1,
        s1=s1,
        s2=s2,
        students=students,
        student=students[0],
        other_student=account("Other", "student", "self"),
        admin=account("Admin", "admin"),
        registrar=account("Registrar", "registrar"),
        instructor=account("Ivan Instructor", "instructor", "section", s1.id),
        instructor2=account("Iris Instructor", "instructor", "section", s2.id),
        ta=account("Assistant", "teaching_assistant", "section", s1.id),
        guardian=account("Guardian", "parent"),
        advisor=account("Avi Advisor", "advisor"),
        dept_head=account("Head", "department_head", "department", dept.id),
        h=lambda user: headers[user.id],
    )
