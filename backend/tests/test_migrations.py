"""The migrations, on a temporary PostgreSQL database with rows as they were before the members' work was merged."""

from __future__ import annotations

import uuid
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, text

from app.database import Base
from tests.postgres import temporary_server

BEFORE = "a8b9c0d1e2f3"  # where a database of the `joy` branch is


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    with temporary_server(tmp_path_factory.mktemp("postgres")) as url:
        yield url


@pytest.fixture
def database(server, monkeypatch):
    """`migrate("head")` on an empty database."""
    engine = create_engine(server)
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "migrations"))
    with engine.connect() as connection:
        # env.py normally opens its own connection, to the database of `.env`.
        monkeypatch.setattr("sqlalchemy.engine_from_config",
                            lambda *a, **k: SimpleNamespace(connect=lambda: nullcontext(connection)))

        def migrate(revision, move=command.upgrade):
            move(config, revision)
            connection.commit()

        yield SimpleNamespace(connection=connection, migrate=migrate)
        connection.rollback()
        connection.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
        connection.commit()
    engine.dispose()


def test_the_migrations_build_the_tables_of_the_models(database):
    database.migrate("head")
    differences = compare_metadata(MigrationContext.configure(database.connection), Base.metadata)
    assert differences == []


def _add(connection, table, **values):
    values = {"id": uuid.uuid4()} | values
    if table != "assessment_progress" and table != "assessment_sections":
        stamps = {"created_at": "2026-01-01", "updated_at": "2026-01-01"}
    else:
        values.pop("id")
        stamps = {"created_at": "2026-01-01", "updated_at": "2026-01-01"} if table == "assessment_progress" else {}
    values |= stamps
    connection.execute(text(f"INSERT INTO {table} ({', '.join(values)}) VALUES ({', '.join(':' + k for k in values)})"),
                       values)
    return values.get("id")


@pytest.fixture
def old_rows(database):
    """A quiz for sections A and B, homework for A, a course without a program and an unlinked assessment."""
    database.migrate(BEFORE)
    c = database.connection
    home = _add(c, "institutions", name="University", status="active", settings="{}")
    term = _add(c, "terms", institution_id=home, code="T", name="Term", start_date="2026-01-01", end_date="2026-06-30")
    department = _add(c, "departments", institution_id=home, code="D", name="Dept")
    program = _add(c, "programs", institution_id=home, department_id=department, code="P", name="Program")
    course = _add(c, "courses", institution_id=home, term_id=term, program_id=program, code="CS1", title="Computing")
    loose = _add(c, "courses", institution_id=home, term_id=term, program_id=None, code="ART", title="Art")
    a, b = (_add(c, "sections", course_id=course, code=code) for code in "AB")
    art = _add(c, "sections", course_id=loose, code="A")
    alice, bob = (_add(c, "users", institution_id=home, email=f"{name}@example.com", full_name=name, status="active",
                       timezone="UTC", locale="en") for name in ("alice", "bob"))
    for section, student in ((a, alice), (b, bob)):
        _add(c, "enrollments", section_id=section, student_id=student)
    task = {"course_id": course, "due_at": "2026-03-01T10:00Z", "estimated_hours": 3}
    quiz = _add(c, "assessments", external_id="q", title="Quiz", type="quiz", **task)
    homework = _add(c, "assessments", external_id="h", title="Homework", type="assignment", **task)
    lost = _add(c, "assessments", external_id="x", title="Lost", type="exam", **task | {"course_id": loose})
    for assessment, section in ((quiz, a), (quiz, b), (homework, a)):
        _add(c, "assessment_sections", assessment_id=assessment, section_id=section)
    for student, grade in ((alice, 80), (bob, 60)):
        _add(c, "assessment_progress", student_id=student, assessment_id=quiz, observed_at="2026-03-02",
             submission_status="submitted", grade_percent=grade)
    c.commit()
    return SimpleNamespace(connection=c, a=a, b=b, art=art, quiz=quiz, homework=homework, lost=lost)


def test_each_assessment_gets_one_section_and_back(database, old_rows):
    c = database.connection
    read = lambda sql: [tuple(row) for row in c.execute(text(sql))]  # noqa: E731
    old = "SELECT title, type, estimated_hours, state, course_id, release_at FROM assessments ORDER BY title"
    before = read(old)
    for _ in range(2):
        database.migrate("head")
        assert read("""SELECT a.title, s.code, a.kind, a.estimated_effort_hours, a.state, a.max_marks
                       FROM assessments a JOIN sections s ON s.id = a.section_id ORDER BY 1, 2""") == [
            ("Homework", "A", "assignment", 3, "published", 100), ("Lost", "A", "exam", 3, "draft", 100),
            ("Quiz", "A", "quiz", 3, "published", 100), ("Quiz", "B", "quiz", 3, "published", 100)]
        assert read("""SELECT u.full_name, s.code, p.grade_percent FROM assessment_progress p
                       JOIN users u ON u.id = p.student_id JOIN assessments a ON a.id = p.assessment_id
                       JOIN sections s ON s.id = a.section_id ORDER BY 1""") == [("alice", "A", 80), ("bob", "B", 60)]
        assert read("""SELECT c.code, d.code FROM courses c JOIN departments d ON d.id = c.department_id
                       ORDER BY 1""") == [("ART", "GENERAL"), ("CS1", "D")]

        database.migrate(BEFORE, command.downgrade)
        assert [row[:3] + row[4:] for row in read(old)] == [row[:3] + row[4:] for row in before]
        assert read("""SELECT a.title, s.code FROM assessment_sections l JOIN assessments a ON a.id = l.assessment_id
                       JOIN sections s ON s.id = l.section_id WHERE a.state = 'published' ORDER BY 1, 2""") == [
            ("Homework", "A"), ("Quiz", "A"), ("Quiz", "B")]
        assert read("""SELECT u.full_name, p.grade_percent FROM assessment_progress p
                       JOIN users u ON u.id = p.student_id JOIN assessments a ON a.id = p.assessment_id
                       WHERE a.title = 'Quiz' ORDER BY 1""") == [("alice", 80), ("bob", 60)]


COURSE_TABLES = {"cohorts", "holidays", "course_modules", "course_lessons", "lesson_progress", "attendance_records",
                 "milestones", "milestone_dependencies", "exam_sessions", "study_blocks", "student_estimates",
                 "effort_logs", "time_entries"}


def test_the_course_tables_leave_stored_rows_as_they_are(database, old_rows):
    c = database.connection
    read = lambda sql: [tuple(row) for row in c.execute(text(sql))]  # noqa: E731
    schema = """SELECT table_name, column_name, data_type, is_nullable, column_default FROM information_schema.columns
                WHERE table_schema = 'public' ORDER BY 1, 2"""
    rules = """SELECT conrelid::regclass::text, conname, pg_get_constraintdef(oid) FROM pg_constraint
               WHERE connamespace = 'public'::regnamespace ORDER BY 1, 2"""
    rows = {table: f"SELECT {columns} FROM {table} ORDER BY id" for table, columns in {
        "terms": "id, code, name, start_date, end_date, status", "courses": "id, code, title, color, department_id",
        "sections": "id, course_id, code", "enrollments": "id, section_id, student_id, status",
        "assessments": "id, section_id, title, kind, due_at, max_marks, state, estimated_effort_hours"}.items()}
    database.migrate("b9c0d1e2f3a4")
    before = [read(sql) for sql in (schema, rules, *rows.values())]
    tables = {row[0] for row in before[0]}
    for _ in range(2):
        database.migrate("c0d1e2f3a4b5")
        assert {row[0] for row in read(schema)} - tables == COURSE_TABLES
        assert [read(sql) for sql in rows.values()] == before[2:]
        assert read("""SELECT DISTINCT s.institution_id = c.institution_id, s.schedule::text, c.credits, c.icon
                       FROM sections s JOIN courses c ON c.id = s.course_id""") == [(True, "[]", 3, "BookOpen")]
        assert read("SELECT DISTINCT source FROM enrollments") == [("staff",)]

        database.migrate("b9c0d1e2f3a4", command.downgrade)
        assert [read(sql) for sql in (schema, rules, *rows.values())] == before
