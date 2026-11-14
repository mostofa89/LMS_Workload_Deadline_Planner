"""Test data builders. Not production seed data."""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from typing import Any

from sqlalchemy.orm import Session

from app.controllers.actions import sync_assignment
from app.controllers.domains.access_control import ensure_system_roles
from app.controllers.domains.identity import create_session
from app.models.models import (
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
from app.security import hash_password
from app.utils import utcnow

PASSWORD = "Correct-horse-battery-42"
_HASH: str | None = None


def pw_hash() -> str:
    global _HASH
    if _HASH is None:
        _HASH = hash_password(PASSWORD)
    return _HASH


def make_user(
    db: Session,
    inst: Institution,
    name: str,
    roles: list[tuple[str, str, uuid.UUID | None]],
    roles_by_key: dict[str, Any],
    tz: str = "Asia/Dhaka",
    granted: list[str] | None = None,
    **prefs: Any,
) -> User:
    u = User(
        institution_id=inst.id,
        email=f"{name.lower().replace(' ', '.')}@campus-test.edu",
        full_name=name,
        password_hash=pw_hash(),
        timezone=tz,
        email_verified_at=utcnow(),
    )
    db.add(u)
    db.flush()
    db.add(UserPreferences(user_id=u.id, **prefs))
    for key, scope_type, scope_id in roles:
        ur = UserRole(
            user_id=u.id,
            role_id=roles_by_key[key].id,
            scope_type=scope_type,
            scope_id=scope_id,
            granted_capabilities=granted if key == "teaching_assistant" else None,
        )
        db.add(ur)
        db.flush()
        sync_assignment(db, ur, key, None)
    db.flush()
    return u


def headers(db: Session, user: User) -> dict[str, str]:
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


def build_world(db: Session) -> SimpleNamespace:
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
    db.add(cohort)
    term = Term(
        institution_id=inst.id, code="F26", name="Fall 2026", start_date=date(2026, 9, 1), end_date=date(2027, 1, 15)
    )
    db.add(term)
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
    W = SimpleNamespace(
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
    mk = lambda name, r, **kw: make_user(db, inst, name, r, roles, **kw)  # noqa: E731
    W.admin = mk("Ada Admin", [("admin", "institution", None)])
    W.superadmin = mk("Sam Superadmin", [("superadmin", "institution", None)])
    W.instructor = mk("Ivan Instructor", [("instructor", "section", s1.id)])
    W.instructor2 = mk("Iris Instructor", [("instructor", "section", s2.id)])
    W.ta = mk(
        "Tara Assistant",
        [("teaching_assistant", "section", s1.id)],
        granted=["course.read", "assessment.read", "submission.read"],
    )
    W.coordinator = mk("Cora Coordinator", [("coordinator", "program", prog.id)])
    W.dept_head = mk("Dev Head", [("department_head", "department", dept.id)])
    W.advisor = mk("Avi Advisor", [("advisor", "institution", None)])
    W.guardian = mk("Gail Guardian", [("parent", "institution", None)])
    W.registrar = mk("Remy Registrar", [("registrar", "institution", None)])
    W.helpdesk = mk("Hal Helpdesk", [("support", "institution", None)])
    W.students = [
        mk(f"Student {i:02d}", [("student", "self", None)], available_hours_per_week=20.0, daily_available_hours=4.0)
        for i in range(12)
    ]
    W.student = W.students[0]
    W.other_student = mk("Olive Other", [("student", "self", None)])
    for st in W.students:
        db.add_all([Enrollment(section_id=s1.id, student_id=st.id), Enrollment(section_id=s2.id, student_id=st.id)])
    db.add(Enrollment(section_id=s3.id, student_id=W.other_student.id))
    db.add(AdvisorAssignment(advisor_id=W.advisor.id, student_id=W.student.id))
    W.parent, W.support = W.guardian, W.helpdesk  # role-key aliases (WorkloadHub naming)
    W.foreign = make_user(db, inst2, "Fay Foreign", [("admin", "institution", None)], roles)
    db.flush()
    W.h = lambda u: headers(db, u)  # noqa: E731
    W.link = lambda **kw: _link(db, W, **kw)  # noqa: E731
    return W


def _link(
    db: Session,
    W: SimpleNamespace,
    *,
    consent: bool = True,
    verified: bool = True,
    status: str = "active",
    fields: list[str] | None = None,
    notify: bool = False,
) -> GuardianLink:
    link = GuardianLink(
        guardian_id=W.guardian.id,
        student_id=W.student.id,
        status=status,
        student_consented_at=utcnow() if consent else None,
        verified_at=utcnow() if verified else None,
        verified_by=W.admin.id if verified else None,
        permitted_fields=fields or ["deadlines", "workload_level"],
        notify=notify,
    )
    db.add(link)
    db.flush()
    return link


def request_extension(client: Any, headers: dict[str, str], a: Assessment, reason: str, due: datetime) -> Any:
    """A student asks for assessment `a` to be due at `due` instead."""
    return client.post(
        "/api/v1/extensions",
        headers=headers,
        json={"assessment_id": str(a.id), "reason": reason, "requested_due_at": due.isoformat()},
    )


def reschedule(client: Any, world: SimpleNamespace, a: Assessment, days: int) -> Any:
    """The instructor moves assessment `a` by `days`, confirming the reschedule."""
    return client.patch(
        f"/api/v1/assessments/{a.id}",
        headers=world.h(world.instructor),
        json={
            "expected_version": a.version,
            "due_at": (a.due_at + timedelta(days=days)).isoformat(),
            "confirm_reschedule": True,
        },
    )


# Role key -> attribute on the test world holding a user with that role.
ROLE_USERS = {
    "student": "student",
    "instructor": "instructor",
    "teaching_assistant": "ta",
    "coordinator": "coordinator",
    "department_head": "dept_head",
    "advisor": "advisor",
    "parent": "parent",
    "registrar": "registrar",
    "admin": "admin",
    "support": "support",
}
