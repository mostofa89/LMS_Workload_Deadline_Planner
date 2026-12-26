"""The features that came from WorkloadHub, with its own test university: every role, two departments, three courses."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy.orm import Session

from app.controllers.controls import create_session, ensure_system_roles
from app.database import utcnow
from app.models import (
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
from tests.courses.conftest import client, db, migrated  # noqa: F401

API = "/api/v1"


def make_user(db: Session, inst: Institution, name: str, key: str, scope: str, scope_id: uuid.UUID | None = None,
              granted: list[str] | None = None, **prefs) -> User:
    user = User(institution_id=inst.id, email=f"{name.lower().replace(' ', '.')}@campus-test.edu", full_name=name,
                timezone="Asia/Dhaka", email_verified_at=utcnow())
    db.add(user)
    db.flush()
    db.add(UserPreferences(user_id=user.id, **prefs))
    db.add(UserRole(user_id=user.id, role_id=ensure_system_roles(db)[key].id, scope_type=scope, scope_id=scope_id,
                    granted_capabilities=granted))
    db.flush()
    return user


def make_assessment(db: Session, section: Section, *, kind: str = "assignment", due: datetime | None = None,
                    effort: float = 5, state: str = "published", release: datetime | None = None,
                    title: str | None = None, **more) -> Assessment:
    row = Assessment(section_id=section.id, kind=kind, title=title or f"{kind.title()} {uuid.uuid4().hex[:4]}",
                     due_at=due or utcnow() + timedelta(days=5), estimated_effort_hours=effort, state=state,
                     release_at=release, **more)
    db.add(row)
    db.flush()
    return row


@pytest.fixture
def world(db):  # noqa: F811
    def add(model, **values):
        row = model(**values)
        db.add(row)
        db.flush()
        return row

    inst = add(Institution, name="Test University", settings={"timezone": "Asia/Dhaka"})
    inst2 = add(Institution, name="Other University")
    dept = add(Department, institution_id=inst.id, code="CSE", name="Computer Science")
    dept2 = add(Department, institution_id=inst.id, code="EEE", name="Electrical Engineering")
    program = add(Program, institution_id=inst.id, department_id=dept.id, code="BSCSE", name="BSc in CSE")
    cohort = add(Cohort, institution_id=inst.id, program_id=program.id, code="2024", name="Intake 2024")
    today = utcnow().date()
    term = add(Term, institution_id=inst.id, code="T1", name="Current Term", start_date=today - timedelta(days=30),
               end_date=today + timedelta(days=90))

    def course(code, title, department=dept):
        return add(Course, institution_id=inst.id, department_id=department.id, term_id=term.id, code=code, title=title)

    c1 = course("CSE470", "Software Engineering")
    c2 = course("CSE422", "Artificial Intelligence")
    c3 = course("EEE101", "Circuits", dept2)
    meeting = {"weekday": 0, "start": "09:00", "end": "10:30", "room": "UB-101"}
    s1 = add(Section, course_id=c1.id, code="01", cohort_id=cohort.id, schedule=[meeting])
    s2 = add(Section, course_id=c2.id, code="01", cohort_id=cohort.id)
    s3 = add(Section, course_id=c3.id, code="01")

    def person(*args, **kw):
        return make_user(db, inst, *args, **kw)

    students = [person(f"Student {i:02d}", "student", "self", available_hours_per_week=20.0, daily_available_hours=4.0)
                for i in range(12)]
    other_student = person("Olive Other", "student", "self")
    for student in students:
        add(Enrollment, section_id=s1.id, student_id=student.id)
        add(Enrollment, section_id=s2.id, student_id=student.id)
    add(Enrollment, section_id=s3.id, student_id=other_student.id)
    advisor = person("Avi Advisor", "advisor", "institution")
    add(AdvisorAssignment, advisor_id=advisor.id, student_id=students[0].id)
    guardian = person("Gail Guardian", "parent", "institution")

    def link(consent=True, verified=True, fields=None, notify=False):
        return add(GuardianLink, guardian_id=guardian.id, student_id=students[0].id, status="active",
                   student_consented_at=utcnow() if consent else None, verified_at=utcnow() if verified else None,
                   permitted_fields=fields or ["deadlines", "workload_level"], notify=notify)

    def headers(user):
        pair = create_session(db, user, method="password", mfa_verified=True, ip="127.0.0.1", ua="pytest")
        db.flush()
        return {"Authorization": f"Bearer {pair.access_token}"}

    return SimpleNamespace(
        inst=inst, inst2=inst2, dept=dept, dept2=dept2, program=program, cohort=cohort, term=term,
        c1=c1, c2=c2, c3=c3, s1=s1, s2=s2, s3=s3, students=students, student=students[0], other_student=other_student,
        admin=person("Ada Admin", "admin", "institution"),
        superadmin=person("Sam Superadmin", "superadmin", "institution"),
        instructor=person("Ivan Instructor", "instructor", "section", s1.id),
        instructor2=person("Iris Instructor", "instructor", "section", s2.id),
        ta=person("Tara Assistant", "teaching_assistant", "section", s1.id,
                  granted=["course.read", "assessment.read", "submission.read"]),
        coordinator=person("Cora Coordinator", "coordinator", "program", program.id),
        dept_head=person("Dev Head", "department_head", "department", dept.id),
        registrar=person("Remy Registrar", "registrar", "institution"),
        helpdesk=person("Hal Helpdesk", "support", "institution"),
        advisor=advisor, guardian=guardian, foreign=make_user(db, inst2, "Fay Foreign", "admin", "institution"),
        link=link, h=headers, today=today,
    )
