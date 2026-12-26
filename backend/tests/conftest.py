"""Academic tests use the actual Alembic chain inside a disposable PostgreSQL transaction."""

import uuid
from contextlib import nullcontext
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select, text
from sqlalchemy.orm import Session

from app.config import settings
from app.controllers.controls import create_session
from app.database import engine, get_db, utcnow
from app.main import app
from app.models import (
    Assessment,
    Cohort,
    Course,
    Department,
    Enrollment,
    Institution,
    Milestone,
    MilestoneDependency,
    Program,
    Role,
    Section,
    Term,
    User,
    UserRole,
)


def _check_calendar_upgrade(conn, cfg, schema, institution_id):
    previous = set(inspect(conn).get_table_names(schema=schema))
    new = {"milestones", "due_date_overrides", "exam_sessions", "study_blocks"}
    now = utcnow()
    term, course, section, task = (uuid.uuid4() for _ in range(4))
    department = conn.scalar(select(Department.id).where(Department.institution_id == institution_id))
    conn.execute(
        Term.__table__.insert().values(
            id=term,
            institution_id=institution_id,
            code="T",
            name="T",
            start_date=now.date(),
            end_date=now.date() + timedelta(days=90),
        )
    )
    conn.execute(
        Course.__table__.insert().values(
            id=course,
            institution_id=institution_id,
            term_id=term,
            department_id=department,
            code="OLD",
            title="Existing",
        )
    )
    conn.execute(
        Section.__table__.insert().values(id=section, institution_id=institution_id, course_id=course, code="A")
    )
    # Use the old assessment columns before the two new columns exist.
    conn.execute(
        text("""INSERT INTO assessments
        (id,section_id,title,due_at,max_marks,state,created_at,updated_at)
        VALUES (:task,:section,'Existing quiz',:now,40,'published',:now,:now)"""),
        dict(task=task, section=section, now=now),
    )
    for direction in ("upgrade", "downgrade", "upgrade"):
        if direction == "upgrade":
            command.upgrade(cfg, "e5f6a7b8c9d0")
            assert set(inspect(conn).get_table_names(schema=schema)) == previous | new
            assert conn.execute(
                select(Assessment.kind, Assessment.description).where(Assessment.id == task)
            ).one() == ("assignment", "")
        else:
            command.downgrade(cfg, "d4e5f6a7b8c9")
            assert set(inspect(conn).get_table_names(schema=schema)) == previous
            assert not {"kind", "description"} & {
                c["name"] for c in inspect(conn).get_columns("assessments", schema=schema)
            }
        assert conn.execute(
            select(
                Assessment.section_id, Assessment.title, Assessment.due_at, Assessment.max_marks, Assessment.state
            ).where(Assessment.id == task)
        ).one() == (section, "Existing quiz", now, 40, "published")

    _check_dependency_upgrade(conn, cfg, schema, task, now)


def _check_dependency_upgrade(conn, cfg, schema, task, now):
    original = set(inspect(conn).get_table_names(schema=schema))
    assert "milestone_dependencies" not in original
    first, second = uuid.uuid4(), uuid.uuid4()
    conn.execute(
        Milestone.__table__.insert(),
        [
            dict(id=key, assessment_id=task, title="Existing", due_at=now, position=pos)
            for pos, key in enumerate((first, second))
        ],
    )
    for direction in ("upgrade", "downgrade", "upgrade"):
        if direction == "upgrade":
            command.upgrade(cfg, "f6a7b8c9d0e1")
            assert set(inspect(conn).get_table_names(schema=schema)) == original | {"milestone_dependencies"}
            conn.execute(MilestoneDependency.__table__.insert().values(milestone_id=second, depends_on_id=first))
        else:
            command.downgrade(cfg, "e5f6a7b8c9d0")
            assert set(inspect(conn).get_table_names(schema=schema)) == original
        assert conn.scalars(
            select(Milestone.id).where(Milestone.assessment_id == task).order_by(Milestone.position)
        ).all() == [first, second]

    original.add("milestone_dependencies")
    tables = {"student_estimates", "effort_logs", "time_entries"}
    for direction in ("upgrade", "downgrade", "upgrade"):
        if direction == "upgrade":
            command.upgrade(cfg, "head")
            assert conn.scalar(select(Assessment.estimated_effort_hours).where(Assessment.id == task)) == 0
            assert set(inspect(conn).get_table_names(schema=schema)) == original | tables
        else:
            command.downgrade(cfg, "f6a7b8c9d0e1")
            assert set(inspect(conn).get_table_names(schema=schema)) == original
            assert "estimated_effort_hours" not in {
                c["name"] for c in inspect(conn).get_columns("assessments", schema=schema)
            }
        assert conn.execute(
            select(Assessment.title, Assessment.max_marks, Assessment.state, Assessment.due_at).where(
                Assessment.id == task
            )
        ).one() == ("Existing quiz", 40, "published", now)
        assert (
            conn.scalar(
                select(MilestoneDependency.depends_on_id).where(MilestoneDependency.milestone_id == second)
            )
            == first
        )


@pytest.fixture(scope="module")
def migrated():
    if settings.env != "test" or engine.url.database != "lms_test" or engine.dialect.name != "postgresql":
        pytest.skip("Requires PostgreSQL lms_test with ENV=test")
    with engine.connect() as conn:
        outer = conn.begin()
        assert conn.scalar(text("select current_database()")) == "lms_test"
        name = "courses_" + uuid.uuid4().hex
        conn.execute(text(f"CREATE SCHEMA {name}"))
        conn.execute(text(f"SET LOCAL search_path TO {name}"))
        assert conn.scalar(text("select current_schema()")) == name
        cfg = Config()
        cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "migrations"))
        # env.py normally opens a separate engine. Keep all DDL on this transaction.
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(
                "sqlalchemy.engine_from_config",
                lambda *a, **kw: SimpleNamespace(connect=lambda: nullcontext(conn)),
            )
            command.upgrade(cfg, "b2c3d4e5f6a7")
            original = set(inspect(conn).get_table_names(schema=name))
            marker = uuid.uuid4()
            conn.execute(Institution.__table__.insert().values(id=marker, name="Existing"))
            command.upgrade(cfg, "c3d4e5f6a7b8")
            assert len(set(inspect(conn).get_table_names(schema=name)) - original) == 11
            command.downgrade(cfg, "b2c3d4e5f6a7")
            assert set(inspect(conn).get_table_names(schema=name)) == original
            command.upgrade(cfg, "c3d4e5f6a7b8")
            academic = set(inspect(conn).get_table_names(schema=name))
            conn.execute(
                Department.__table__.insert().values(institution_id=marker, code="OLD", name="Existing dept")
            )
            command.upgrade(cfg, "d4e5f6a7b8c9")
            added = {"assessments", "submissions", "grades", "attendance_records"}
            assert set(inspect(conn).get_table_names(schema=name)) == academic | added
            command.downgrade(cfg, "c3d4e5f6a7b8")
            assert set(inspect(conn).get_table_names(schema=name)) == academic
            command.upgrade(cfg, "d4e5f6a7b8c9")
            assert (
                conn.scalar(select(Department.name).where(Department.institution_id == marker)) == "Existing dept"
            )
            assert conn.scalar(select(Institution.name).where(Institution.id == marker)) == "Existing"
            _check_calendar_upgrade(conn, cfg, name, marker)
        yield conn
        outer.rollback()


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
