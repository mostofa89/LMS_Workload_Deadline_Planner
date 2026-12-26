"""F04 tests use the actual Alembic chain inside a disposable PostgreSQL transaction."""

import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from alembic.script import ScriptDirectory
from sqlalchemy import select, text

from app.database import utcnow
from app.models import (
    Assessment,
    AttendanceRecord,
    Cohort,
    CourseLesson,
    CourseModule,
    Department,
    Enrollment,
    Grade,
    LessonProgress,
    Program,
    Record,
    Role,
    Section,
    Submission,
    Term,
    User,
    UserRole,
)

API = "/api/v1"


def test_migration(migrated):
    newest = ScriptDirectory(str(Path(__file__).resolve().parents[2] / "migrations")).get_current_head()
    assert migrated.scalar(text("SELECT version_num FROM alembic_version")) == newest


def hdr(world, user):
    return world.h(user)


def test_student_course_cards(client, world, db):  # type: ignore[no-untyped-def]
    cards = client.get(f"{API}/app/courses", headers=world.h(world.student)).json()
    codes = {c["code"] for c in cards}
    assert codes == {"CSE470", "CSE422"}
    card = next(c for c in cards if c["code"] == "CSE470")
    assert card["instructor"] == "Ivan Instructor" and card["nextDeadlineTitle"] is None
    assert card["totalAssignments"] == 0 and card["enrolledStudents"] == 12


def test_staff_sees_only_their_sections(client, world):  # type: ignore[no-untyped-def]
    cards = client.get(f"{API}/app/courses", headers=world.h(world.instructor)).json()
    assert [c["code"] for c in cards] == ["CSE470"]
    assert client.get(f"{API}/app/courses/{world.s2.id}", headers=world.h(world.instructor)).status_code == 403


def test_catalog_and_self_enrollment(client, world, db):  # type: ignore[no-untyped-def]
    h = hdr(world, world.other_student)
    catalog = client.get(f"{API}/app/course-catalog", headers=h).json()
    target = next(c for c in catalog if c["code"] == "CSE470")
    assert target["enrolled"] is False
    assert client.post(f"{API}/app/courses/{target['id']}/enroll", headers=h).json()["status"] == "active"
    again = client.post(f"{API}/app/courses/{target['id']}/enroll", headers=h)
    assert again.status_code == 409 and again.json()["code"] == "ALREADY_ENROLLED"
    assert client.get(f"{API}/app/course-catalog", headers=world.h(world.instructor)).status_code == 403


def test_modules_and_lesson_progress(client, world, db):  # type: ignore[no-untyped-def]
    module = CourseModule(course_id=world.c1.id, title="Week 1", position=0)
    db.add(module)
    db.flush()
    lesson = CourseLesson(module_id=module.id, title="Intro", kind="video", duration_minutes=75)
    db.add(lesson)
    db.flush()
    h = hdr(world, world.student)
    modules = client.get(f"{API}/app/courses/{world.s1.id}/modules", headers=h).json()
    assert modules[0]["lessons"][0]["duration"] == "1:15:00" and modules[0]["completed"] is False
    assert client.post(f"{API}/app/lessons/{lesson.id}/complete", headers=h, json={"done": True}).json()[
        "completed"
    ]
    assert client.get(f"{API}/app/courses/{world.s1.id}/modules", headers=h).json()[0]["completed"] is True
    assert client.get(f"{API}/app/courses/{world.s1.id}", headers=h).json()["progress"] == 100.0
    other = hdr(world, world.other_student)
    assert (
        client.post(f"{API}/app/lessons/{lesson.id}/complete", headers=other, json={"done": True}).status_code
        == 403
    )


def test_roster_enroll_and_drop(client, world, db):  # type: ignore[no-untyped-def]
    h = hdr(world, world.instructor)
    roster = client.get(f"{API}/sections/{world.s1.id}/roster", headers=h).json()
    assert len(roster) == 12
    assert client.get(f"{API}/sections/{world.s1.id}/roster", headers=world.h(world.dept_head)).status_code == 403
    r = client.post(
        f"{API}/sections/{world.s1.id}/enrollments", headers=h, json={"email": world.other_student.email}
    )
    assert r.status_code == 201
    bad = client.post(f"{API}/sections/{world.s1.id}/enrollments", headers=h, json={"email": world.ta.email})
    assert bad.status_code == 400 and bad.json()["code"] == "NOT_A_STUDENT"
    assert (
        client.delete(f"{API}/sections/{world.s1.id}/enrollments/{world.other_student.id}", headers=h).status_code
        == 204
    )


def test_roster_csv_error_order(client, world):  # type: ignore[no-untyped-def]
    from app.controllers.courses import MAX_IMPORT_ROWS

    def upload(content: bytes):  # type: ignore[no-untyped-def]
        return client.post(
            f"{API}/sections/{world.s1.id}/enrollments/import",
            headers=hdr(world, world.instructor),
            files={"file": ("roster.csv", content, "text/csv")},
        )

    for content, code in (
        (b"email\n\xff", "CSV_ENCODING"),
        (b"name\nAlice", "CSV_MISSING_COLUMN"),
        (b"email\nx\n" + b"x\n" * MAX_IMPORT_ROWS, "CSV_TOO_LARGE"),
    ):
        response = upload(content)
        assert response.status_code == 400
        assert response.json()["code"] == code

    report = upload(b"email\nmissing@example.com\ninvalid\nMISSING@example.com\n").json()
    assert report["applied"] is False
    assert [error["row"] for error in report["errors"]] == [3, 4, 2]


def test_roster_preview_and_apply_audit(client, world, db):  # type: ignore[no-untyped-def]
    endpoint = f"{API}/sections/{world.s1.id}/enrollments/import"
    headers = hdr(world, world.instructor)
    content = f"\ufeff Email \n{world.other_student.email}\n{world.student.email}\n".encode()
    files = {"file": ("roster.csv", content, "text/csv")}
    enrollment = select(Enrollment).where(
        Enrollment.section_id == world.s1.id, Enrollment.student_id == world.other_student.id
    )
    audits = select(Record).where(Record.action == "academic.roster_imported", Record.target_id == world.s1.id)
    preview = client.post(endpoint, params={"dry_run": True}, headers=headers, files=files)
    assert preview.status_code == 200
    assert preview.json() == {
        "applied": False,
        "total_rows": 2,
        "enrolled": 0,
        "already_enrolled": 1,
        "errors": [],
    }
    assert db.scalar(enrollment) is None
    assert db.scalar(audits) is None

    result = client.post(endpoint, headers=headers, files=files)
    assert result.status_code == 200
    assert result.json() == {**preview.json(), "applied": True, "enrolled": 1}
    assert db.scalars(enrollment).one().source == "csv"
    event = db.scalars(audits).one()
    assert event.actor_id == world.instructor.id
    assert event.meta == {"rows": 2, "enrolled": 1}


def test_csv_import_is_all_or_nothing(client, world, db):  # type: ignore[no-untyped-def]
    h = hdr(world, world.instructor)
    csv = f"email\n{world.other_student.email}\nnot-an-email\n".encode()
    r = client.post(
        f"{API}/sections/{world.s1.id}/enrollments/import", headers=h, files={"file": ("r.csv", csv, "text/csv")}
    )
    report = r.json()
    assert report["applied"] is False and report["errors"][0]["row"] == 3
    good = f"email\n{world.other_student.email}\n{world.students[1].email}\n".encode()
    report = client.post(
        f"{API}/sections/{world.s1.id}/enrollments/import", headers=h, files={"file": ("r.csv", good, "text/csv")}
    ).json()
    assert report == {"applied": True, "total_rows": 2, "enrolled": 1, "already_enrolled": 1, "errors": []}
    assert (
        db.scalar(
            select(Enrollment).where(
                Enrollment.student_id == world.other_student.id, Enrollment.section_id == world.s1.id
            )
        ).source
        == "csv"
    )


def test_staff_assignment_rules(client, world):  # type: ignore[no-untyped-def]
    h = hdr(world, world.instructor)
    instr = client.put(
        f"{API}/sections/{world.s1.id}/staff",
        headers=h,
        json={"email": world.instructor2.email, "role_key": "instructor"},
    )
    assert instr.status_code == 403  # only course managers assign instructors
    ta = client.put(
        f"{API}/sections/{world.s1.id}/staff",
        headers=h,
        json={
            "email": world.advisor.email,
            "role_key": "teaching_assistant",
            "granted_capabilities": ["course.read"],
        },
    )
    assert ta.status_code == 200 and ta.json()["granted_capabilities"] == ["course.read"]
    admin = hdr(world, world.admin)
    assert (
        client.put(
            f"{API}/sections/{world.s1.id}/staff",
            headers=admin,
            json={"email": world.instructor2.email, "role_key": "instructor"},
        ).status_code
        == 200
    )
    staff = client.get(f"{API}/sections/{world.s1.id}/staff", headers=admin).json()
    assert {s["full_name"] for s in staff} >= {"Ivan Instructor", "Iris Instructor", "Avi Advisor"}
    assert (
        client.delete(
            f"{API}/sections/{world.s1.id}/staff/{world.advisor.id}?role_key=teaching_assistant", headers=h
        ).status_code
        == 204
    )


def test_terms_holidays_and_archive(client, world):  # type: ignore[no-untyped-def]
    h = hdr(world, world.registrar)
    created = client.post(
        f"{API}/terms",
        headers=h,
        json={"code": "S27", "name": "Spring 2027", "start_date": "2099-02-01", "end_date": "2099-06-01"},
    )
    assert created.status_code == 201
    assert (
        client.post(
            f"{API}/terms",
            headers=h,
            json={"code": "S27", "name": "x", "start_date": "2099-02-01", "end_date": "2099-06-01"},
        ).status_code
        == 409
    )
    term_id = created.json()["id"]
    assert (
        client.patch(f"{API}/terms/{term_id}", headers=h, json={"name": "Spring '27"}).json()["name"]
        == "Spring '27"
    )
    holiday = client.post(f"{API}/holidays", headers=h, json={"day": "2099-03-26", "name": "Independence Day"})
    assert holiday.status_code == 201
    assert client.post(f"{API}/holidays", headers=h, json={"day": "2099-03-26", "name": "Dup"}).status_code == 409
    overview = client.get(f"{API}/app/terms", headers=h).json()
    assert any(t["code"] == "S27" and t["status"] == "upcoming" for t in overview["terms"])
    archived = client.post(f"{API}/terms/{world.term.id}/archive", headers=h).json()
    assert archived["status"] == "archived"
    # Archived terms are read-only.
    r = client.post(
        f"{API}/sections/{world.s1.id}/enrollments",
        headers=hdr(world, world.instructor),
        json={"email": world.other_student.email},
    )
    assert r.status_code == 409 and r.json()["code"] == "TERM_ARCHIVED"
    assert (
        client.post(
            f"{API}/terms",
            headers=hdr(world, world.student),
            json={"code": "X", "name": "x", "start_date": "2099-02-01", "end_date": "2099-06-01"},
        ).status_code
        == 403
    )


def test_course_management_by_admin(client, world):  # type: ignore[no-untyped-def]
    h = hdr(world, world.admin)
    course = client.post(
        f"{API}/courses",
        headers=h,
        json={
            "department_id": str(world.dept.id),
            "term_id": str(world.term.id),
            "code": "CSE999",
            "title": "Capstone",
        },
    )
    assert course.status_code == 201
    section = client.post(
        f"{API}/courses/{course.json()['id']}/sections",
        headers=h,
        json={
            "code": "02",
            "cohort_id": None,
            "schedule": [{"weekday": 1, "start": "10:00", "end": "11:30", "room": "R1"}],
        },
    )
    assert section.status_code == 201 and section.json()["course_code"] == "CSE999"
    listed = client.get(f"{API}/courses", headers=h).json()
    assert any(c["code"] == "CSE999" and len(c["sections"]) == 1 for c in listed)
    assert (
        client.post(
            f"{API}/courses",
            headers=hdr(world, world.instructor),
            json={"department_id": str(world.dept.id), "term_id": str(world.term.id), "code": "X", "title": "X"},
        ).status_code
        == 403
    )
    assert client.get(f"{API}/departments", headers=h).status_code == 200
    assert client.get(f"{API}/cohorts", headers=h).json()[0]["code"] == "2024"


def test_semester(client, world):  # type: ignore[no-untyped-def]
    out = client.get(f"{API}/app/semester", headers=world.h(world.student)).json()
    assert out["current"] == "Current Term" and out["weeksElapsed"] >= 1


def test_cannot_create_section_in_archived_term(client, world):
    archived = client.post(f"{API}/terms/{world.term.id}/archive", headers=hdr(world, world.registrar))

    assert archived.status_code == 200

    response = client.post(
        f"{API}/courses/{world.c1.id}/sections",
        headers=hdr(world, world.admin),
        json={"code": "99", "cohort_id": None, "schedule": []},
    )

    assert response.status_code == 409
    assert response.json()["code"] == "TERM_ARCHIVED"


def test_section_rejects_invalid_meeting_times(client, world):
    h = hdr(world, world.admin)

    for start, end in [("12:00", "10:00"), ("10:00", "10:00")]:
        response = client.post(
            f"{API}/courses/{world.c1.id}/sections",
            headers=h,
            json={
                "code": "98",
                "cohort_id": None,
                "schedule": [{"weekday": 1, "start": start, "end": end, "room": "R101"}],
            },
        )

        assert response.status_code == 422


def test_course_rejects_foreign_term(client, world, db):
    other_term = Term(
        institution_id=world.inst2.id,
        code="OTHER",
        name="Other University Term",
        start_date=world.term.start_date,
        end_date=world.term.end_date,
    )

    db.add(other_term)
    db.flush()

    response = client.post(
        f"{API}/courses",
        headers=hdr(world, world.admin),
        json={
            "department_id": str(world.dept.id),
            "term_id": str(other_term.id),
            "code": "CSE998",
            "title": "Test Course",
        },
    )

    assert response.status_code == 404


def test_section_rejects_unknown_cohort(client, world):
    response = client.post(
        f"{API}/courses/{world.c1.id}/sections",
        headers=hdr(world, world.admin),
        json={"code": "97", "cohort_id": str(uuid.uuid4()), "schedule": []},
    )

    assert response.status_code == 404


def test_section_rejects_foreign_cohort(client, world, db):
    department = Department(institution_id=world.inst2.id, code="CSE", name="Computer Science")
    db.add(department)
    db.flush()

    program = Program(
        institution_id=world.inst2.id, department_id=department.id, code="BSCSE", name="Computer Science"
    )
    db.add(program)
    db.flush()

    cohort = Cohort(
        institution_id=world.inst2.id, program_id=program.id, code="2027", name="Other University Cohort"
    )
    db.add(cohort)
    db.flush()

    response = client.post(
        f"{API}/courses/{world.c1.id}/sections",
        headers=hdr(world, world.admin),
        json={"code": "96", "cohort_id": str(cohort.id), "schedule": []},
    )

    assert response.status_code == 404


def test_section_accepts_own_cohort(client, world):
    response = client.post(
        f"{API}/courses/{world.c1.id}/sections",
        headers=hdr(world, world.admin),
        json={"code": "95", "cohort_id": str(world.cohort.id), "schedule": []},
    )

    assert response.status_code == 201
    assert response.json()["cohort_id"] == str(world.cohort.id)


def test_archived_term_blocks_staff_changes(client, world):
    admin = hdr(world, world.admin)
    registrar = hdr(world, world.registrar)

    archived = client.post(
        f"{API}/terms/{world.term.id}/archive",
        headers=registrar,
    )

    assert archived.status_code == 200

    assigned = client.put(
        f"{API}/sections/{world.s1.id}/staff",
        headers=admin,
        json={
            "email": world.instructor2.email,
            "role_key": "instructor",
        },
    )

    assert assigned.status_code == 409

    removed = client.delete(
        f"{API}/sections/{world.s1.id}/staff/{world.instructor.id}?role_key=instructor",
        headers=admin,
    )

    assert removed.status_code == 409


def test_profile_semester_follows_active_institution_term(client, world, db):
    today = utcnow().date()
    db.add(
        Term(
            institution_id=world.inst2.id,
            code="foreign",
            name="Foreign",
            start_date=today,
            end_date=today + timedelta(days=1),
        )
    )
    db.add(
        Term(
            institution_id=world.inst.id,
            code="next",
            name="Next",
            start_date=today + timedelta(days=100),
            end_date=today + timedelta(days=200),
        )
    )
    db.flush()
    h = world.h(world.student)
    profile = client.get(API + "/app/me", headers=h).json()
    assert profile["user"]["semester"] == "Current Term"
    assert profile["permissions"]["courses.access"] and not profile["permissions"]["courses.manage"]
    assert client.patch(API + "/me", headers=h, json={"phone": "01712345678"}).json()["semester"] == "Current Term"
    assert client.post(f"{API}/terms/{world.term.id}/archive", headers=world.h(world.registrar)).status_code == 200
    assert client.get(API + "/app/me", headers=h).json()["user"]["semester"] == "Next"
    assert client.get(API + "/app/semester", headers=h).json()["current"] == "Next"
    assert "semester" not in client.get(API + "/app/me", headers=world.h(world.instructor)).json()["user"]


def test_duplicate_and_missing_course_inputs(client, world, db):
    h = world.h(world.admin)
    body = {"department_id": str(world.dept.id), "term_id": str(world.term.id), "code": "CSE470", "title": "Other"}
    dup = client.post(API + "/courses", headers=h, json=body)
    assert dup.status_code == 409 and dup.json()["code"] == "COURSE_EXISTS"
    for field in ("department_id", "term_id"):
        assert client.post(API + "/courses", headers=h, json={**body, field: str(uuid.uuid4())}).status_code == 404
    assert (
        client.post(
            API + "/terms",
            headers=h,
            json={"code": "BAD", "name": "Bad", "start_date": "2027-01-02", "end_date": "2027-01-01"},
        ).status_code
        == 422
    )
    assert (
        client.patch(
            f"{API}/terms/{world.term.id}", headers=h, json={"start_date": world.term.end_date.isoformat()}
        ).status_code
        == 400
    )
    path = f"{API}/courses/{world.c1.id}/sections"
    meeting = {"weekday": 2, "start": "09:00", "end": "10:00", "room": "R1"}
    assert (
        client.post(path, headers=h, json={"code": "Z", "schedule": [dict(meeting, weekday=7)]}).status_code == 422
    )
    created = client.post(path, headers=h, json={"code": "Z", "schedule": [meeting]})
    assert created.status_code == 201
    sid = uuid.UUID(created.json()["id"])
    assert db.get(Section, sid).schedule == [meeting]
    duplicate = client.post(path, headers=h, json={"code": "Z"})
    assert duplicate.status_code == 409 and duplicate.json()["code"] == "SECTION_EXISTS"
    audit = db.scalars(
        select(Record).where(Record.action == "academic.section_created", Record.target_id == sid)
    ).one()
    assert audit.actor_id == world.admin.id and audit.institution_id == world.inst.id


def test_ta_scope_narrowing(client, world):
    path = f"{API}/sections/{world.s1.id}"
    body = {"role_key": "teaching_assistant", "email": world.advisor.email}
    h = world.h(world.instructor)
    assert (
        client.put(path + "/staff", headers=h, json=dict(body, granted_capabilities=["term.manage"])).status_code
        == 400
    )
    assert (
        client.put(path + "/staff", headers=h, json=dict(body, granted_capabilities=["course.read"])).status_code
        == 200
    )
    narrowed = world.h(world.advisor)
    assert client.get(path + "/staff", headers=narrowed).status_code == 200
    assert client.get(path + "/roster", headers=narrowed).status_code == 403
    assert client.get(f"{API}/sections/{world.s2.id}/staff", headers=narrowed).status_code == 403
    assert client.get(f"{API}/sections/{world.s2.id}/roster", headers=h).status_code == 403


def test_institution_constraint_and_foreign_user(client, world, db):
    from sqlalchemy.exc import IntegrityError

    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(Section(course_id=world.c1.id, institution_id=world.inst2.id, code="X"))
        db.flush()
    foreign = User(email="other.school@example.org", full_name="Other", institution_id=world.inst2.id)
    db.add(foreign)
    db.flush()
    endpoint = f"{API}/sections/{world.s1.id}/enrollments"
    response = client.post(endpoint, headers=world.h(world.admin), json={"email": foreign.email})
    assert response.status_code == 404
    assert not db.scalar(select(Enrollment.id).where(Enrollment.student_id == foreign.id))


def test_archived_modules_and_profile_without_active_terms(client, world, db):
    module = CourseModule(course_id=world.c1.id, title="Module")
    db.add(module)
    db.flush()
    lesson = CourseLesson(module_id=module.id, title="Intro")
    db.add(lesson)
    db.flush()
    assert client.post(f"{API}/terms/{world.term.id}/archive", headers=world.h(world.registrar)).status_code == 200
    h = world.h(world.student)
    assert "semester" not in client.get(API + "/app/me", headers=h).json()["user"]
    response = client.post(f"{API}/app/lessons/{lesson.id}/complete", headers=h, json={"done": True})
    assert response.status_code == 409 and response.json()["code"] == "TERM_ARCHIVED"


def test_department_scope_and_staff_limits(client, world, db):
    from app.models import RoleCapability

    role = Role(institution_id=world.inst.id, key="department_manager", name="Manager")
    db.add(role)
    db.flush()
    db.add(RoleCapability(role_id=role.id, capability="course.manage"))
    db.add(UserRole(user_id=world.advisor.id, role_id=role.id, scope_type="department", scope_id=world.dept.id))
    other = Department(institution_id=world.inst.id, code="OTH", name="Other")
    foreign = Department(institution_id=world.inst2.id, code="F", name="Foreign")
    db.add_all([other, foreign])
    db.flush()
    h = world.h(world.advisor)
    for department, status in [(other, 403), (foreign, 404), (world.dept, 201)]:
        response = client.post(
            API + "/courses",
            headers=h,
            json={
                "department_id": str(department.id),
                "term_id": str(world.term.id),
                "code": "NEW",
                "title": "Course",
            },
        )
        assert response.status_code == status
    assert [item["code"] for item in client.get(API + "/departments", headers=h).json()] == ["CSE", "OTH"]
    db.add(RoleCapability(role_id=world.ta.roles[0].role_id, capability="auth.manage"))
    db.flush()
    attempt = client.put(
        f"{API}/sections/{world.s1.id}/staff",
        headers=world.h(world.instructor),
        json={"email": world.advisor.email, "role_key": "teaching_assistant"},
    )
    assert attempt.status_code == 403


@pytest.fixture
def results(db, world, monkeypatch):
    now = datetime(2026, 10, 15, 12, tzinfo=timezone.utc)
    monkeypatch.setattr("app.controllers.courses.utcnow", lambda: now)

    def assignment(title, days, marks=100, **fields):
        fields.setdefault("state", "published")
        row = Assessment(
            section_id=world.s1.id, title=title, due_at=now + timedelta(days=days), max_marks=marks, **fields
        )
        db.add(row)
        db.flush()
        return row

    def grade(task, user, points, days):
        when = now - timedelta(days=days)
        sub = Submission(assessment_id=task.id, student_id=user.id, submitted_at=when)
        db.add(sub)
        db.flush()
        db.add(Grade(submission_id=sub.id, raw_score=points + 1, adjusted_score=points, graded_at=when))

    old = assignment("Past", -61, 50)
    recent = assignment("Due now", 0)
    assignment("Later", 7)
    upcoming = assignment("Report", 2)
    grade(old, world.student, 30, 60)
    grade(recent, world.student, 90, 30)
    grade(old, world.students[1], 20, 40)
    grade(recent, world.students[1], 50, 2)
    grade(assignment("Draft", 1, state="draft"), world.student, 1, 1)
    grade(assignment("Canceled", 1, canceled_at=now), world.student, 1, 1)
    # A submitted assignment still appears as the next deadline.
    db.add(Submission(assessment_id=upcoming.id, student_id=world.student.id, submitted_at=now))
    for i, status in enumerate(("late", "present", "excused", "absent")):
        db.add(
            AttendanceRecord(
                section_id=world.s1.id,
                student_id=world.student.id,
                session_date=now.date() - timedelta(days=i),
                status=status,
            )
        )
    db.add(
        AttendanceRecord(
            section_id=world.s1.id, student_id=world.students[1].id, session_date=now.date(), status="absent"
        )
    )
    db.flush()
    return now


def test_personal_results_and_progress(client, world, db, results):
    module = CourseModule(course_id=world.c1.id, title="Readings")
    db.add(module)
    db.flush()
    lesson = CourseLesson(module_id=module.id, title="Intro")
    db.add_all([lesson, CourseLesson(module_id=module.id, title="Part 2")])
    db.flush()
    db.add(LessonProgress(lesson_id=lesson.id, student_id=world.student.id))
    db.flush()
    cards = client.get(API + "/app/courses", headers=world.h(world.student)).json()
    card = next(c for c in cards if c["id"] == str(world.s1.id))
    assert card["totalAssignments"] == 4 and card["completedAssignments"] == 3
    assert card["nextDeadlineTitle"] == "Report"
    assert datetime.fromisoformat(card["nextDeadline"]) == results + timedelta(days=2)
    assert (card["performanceScore"], card["improvement"], card["grade"], card["attendance"]) == (75, 30, "B", 75)
    assert (card["progress"], card["remainingLessons"], card["totalModules"]) == (50, 1, 1)
    other = client.get(f"{API}/app/courses/{world.s1.id}", headers=world.h(world.students[1])).json()
    assert (other["performanceScore"], other["improvement"], other["grade"], other["attendance"]) == (
        45,
        10,
        "F",
        0,
    )
    assert other["completedAssignments"] == 2 and other["progress"] == 0
    empty = next(c for c in cards if c["id"] == str(world.s2.id))
    assert empty["totalAssignments"] == empty["completedAssignments"] == 0
    assert empty["grade"] is empty["nextDeadline"] is empty["nextDeadlineTitle"] is None
    assert empty["performanceScore"] == empty["attendance"] == empty["improvement"] == 0


def test_staff_results_and_section_scope(client, world, results):
    url = f"{API}/app/courses/{world.s1.id}"
    card = client.get(url, headers=world.h(world.instructor)).json()
    assert card["totalAssignments"] == 4 and card["completedAssignments"] == 2
    assert card["nextDeadlineTitle"] == "Report" and card["grade"] is None
    assert (card["performanceScore"], card["improvement"], card["attendance"]) == (60, 20, 60)
    assert client.get(url, headers=world.h(world.instructor2)).status_code == 403
    assert client.get(url).status_code == 401


def test_unenrolled_catalog_does_not_expose_results(client, world, results):
    h = world.h(world.other_student)
    assert client.get(f"{API}/app/courses/{world.s1.id}", headers=h).status_code == 403
    catalog = client.get(API + "/app/course-catalog", headers=h).json()
    card = next(c for c in catalog if c["id"] == str(world.s1.id))
    assert not card["enrolled"] and card["grade"] is None
    assert card["performanceScore"] == card["attendance"] == card["improvement"] == 0
    assert card["nextDeadlineTitle"] is None and card["totalAssignments"] == 0


def test_zero_marks_and_real_zero_score(client, world, db, results):
    now = results
    for marks in (0, 100):
        task = Assessment(section_id=world.s2.id, title="Quiz", state="published", max_marks=marks, due_at=now)
        db.add(task)
        db.flush()
        sub = Submission(assessment_id=task.id, student_id=world.student.id, submitted_at=now)
        db.add(sub)
        db.flush()
        db.add(Grade(submission_id=sub.id, graded_at=now, raw_score=0, adjusted_score=0))
    db.flush()
    card = client.get(f"{API}/app/courses/{world.s2.id}", headers=world.h(world.student)).json()
    assert card["grade"] == "F" and card["performanceScore"] == 0 and card["improvement"] == 0
    assert card["completedAssignments"] == 2 and card["nextDeadline"] is None


def test_transferred_student_results_are_isolated(client, world, db, results):
    # Historical enrollment rows must not leak records after an institution transfer.
    world.students[1].institution_id = world.inst2.id
    db.flush()
    url = f"{API}/app/courses/{world.s1.id}"
    assert client.get(url, headers=world.h(world.students[1])).status_code == 404
    card = client.get(url, headers=world.h(world.instructor)).json()
    assert (card["performanceScore"], card["improvement"], card["attendance"]) == (75, 30, 75)
    assert card["enrolledStudents"] == 11
    assert card["grade"] is None


def test_enrolled_staff_member_sees_own_results(client, world, db, results):
    db.add(
        UserRole(
            user_id=world.student.id,
            role_id=world.instructor.roles[0].role_id,
            scope_type="section",
            scope_id=world.s1.id,
        )
    )
    db.flush()
    card = client.get(f"{API}/app/courses/{world.s1.id}", headers=world.h(world.student)).json()
    assert (card["grade"], card["performanceScore"], card["attendance"]) == ("B", 75, 75)
    assert card["completedAssignments"] == 3


def test_dropped_student_cannot_fetch_results(client, world, db, results):
    enrollment = db.scalars(
        select(Enrollment).where(Enrollment.student_id == world.student.id, Enrollment.section_id == world.s1.id)
    ).one()
    enrollment.status = "dropped"
    db.flush()
    h = world.h(world.student)
    assert client.get(f"{API}/app/courses/{world.s1.id}", headers=h).status_code == 403
    cards = client.get(API + "/app/courses", headers=h).json()
    assert [c["id"] for c in cards] == [str(world.s2.id)]
