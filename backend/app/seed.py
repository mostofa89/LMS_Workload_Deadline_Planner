"""Command-line seeding: built-in roles, first-run bootstrap (institution + admin key), non-production demo data.

python -m app.seed roles
python -m app.seed bootstrap --slug example --name "Example University"
python -m app.seed demo        (refuses to run in production)
python -m app.seed more        (extra demo content)
"""

from __future__ import annotations

import argparse
import os
import random
import sys
import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.constants import STAFF_SIGNUP_ROLES
from app.controllers import ml
from app.controllers.controller_helpers import ensure_system_roles
from app.controllers.controller_helpers import sync_teaching_assignment as sync_assignment
from app.controllers.controllers import activate_models, train_model
from app.controllers.formatting import ROLE_KEY_PREFIX, human_code, normalize_code_text
from app.database import new_session
from app.models.models import (
    AdvisorAssignment,
    AdvisorIntervention,
    Announcement,
    Assessment,
    AttendanceRecord,
    AuditEvent,
    Board,
    BoardColumn,
    BoardMember,
    Card,
    Cohort,
    Conversation,
    ConversationMember,
    Course,
    CourseLesson,
    CourseModule,
    DeadlineChangeRequest,
    Department,
    DiscussionLike,
    DiscussionPost,
    DiscussionThread,
    DueDateOverride,
    EffortLog,
    Enrollment,
    ExamSession,
    ExtensionEvent,
    ExtensionRequest,
    Grade,
    GuardianLink,
    Holiday,
    Institution,
    LessonProgress,
    Message,
    Program,
    RegistrationKey,
    Section,
    Submission,
    SupportTicket,
    Term,
    TicketEvent,
    TimeEntry,
    User,
    UserPreferences,
    UserRole,
)
from app.security import hash_password, token_digest
from app.utils import utcnow

# ==================================================================================================
# ROLES   (formerly app/seed/roles.py)
# ==================================================================================================
# Synchronize built-in roles with the catalogue in app/controllers/permissions.py (idempotent).
#
# Run after every migration so capability changes in a release reach the
# database:  python -m app.seed roles


def roles_main() -> None:
    db = new_session()
    try:
        roles = ensure_system_roles(db)
        db.commit()
        print(f"Synchronized {len(roles)} built-in roles.")
    finally:
        db.close()


# ==================================================================================================
# BOOTSTRAP   (formerly app/seed/bootstrap.py)
# ==================================================================================================
# First-run bootstrap for a real (non-demo) installation.
#
# Creates the institution if it does not exist, syncs the built-in roles, and
# prints ONE single-use registration key for a system administrator. The first
# administrator then signs up at /signup with that key and confirms their email.
# Nothing secret is stored: only the key's digest is kept.
#
#     python -m app.seed bootstrap --name "Example University" --slug example --timezone Asia/Dhaka
#     python -m app.seed bootstrap --slug example --role admin --days 2      # another key later


def bootstrap_main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--slug", required=True)
    ap.add_argument("--name", help="Institution name (needed when it doesn't exist yet)")
    ap.add_argument("--timezone", default="UTC")
    ap.add_argument("--role", default="superadmin", choices=STAFF_SIGNUP_ROLES)
    ap.add_argument("--days", type=int, default=3)
    a = ap.parse_args()

    db = new_session()
    try:
        ensure_system_roles(db)
        inst = db.scalar(select(Institution).where(Institution.slug == a.slug))
        if inst is None:
            if not a.name:
                raise SystemExit("Institution not found; pass --name to create it.")
            inst = Institution(name=a.name, slug=a.slug, timezone=a.timezone)
            db.add(inst)
            db.flush()
            print(f"Created institution {a.name!r} ({a.slug}).")
        raw = ROLE_KEY_PREFIX.get(a.role, "KEY") + "-" + human_code(6)
        db.add(
            RegistrationKey(
                institution_id=inst.id,
                role_key=a.role,
                scope_type="institution",
                scope_id=None,
                label="bootstrap (CLI)",
                key_hash=token_digest("regkey:" + normalize_code_text(raw)),
                key_hint=raw[-4:],
                max_uses=1,
                expires_at=utcnow() + timedelta(days=a.days),
            )
        )
        db.commit()
        print(f"Single-use {a.role} registration key (valid {a.days} days, shown once):\n\n    {raw}\n")
        print("Sign up at <your app>/signup -> Staff, enter this key, then confirm your email.")
    finally:
        db.close()


# ==================================================================================================
# DEMO   (formerly app/seed/demo.py)
# ==================================================================================================
# DEMO / NON-PRODUCTION seed data.
#
#     python -m app.seed demo            (refuses to run when LMS_ENV=production)
#
# Creates "Demo University (non-production)" with every role, ~20 students,
# assessments over the next six weeks (including a deliberate clash), some
# submissions, an extension request, a group board and announcements.
# All accounts share LMS_DEMO_PASSWORD (default printed below). Staff roles
# that require 2FA (admin, instructor, registrar) enroll an authenticator on
# first sign-in.

DEMO_SLUG = "demo-university"


def demo_main() -> None:
    if get_settings().env == "production":
        sys.exit("Refusing to load demo data in production.")
    password = os.environ.get("LMS_DEMO_PASSWORD", "Demo-password-2026!")
    rnd = random.Random(470)  # nosec B311  (deterministic demo data, not a security use)
    db = new_session()
    if db.scalar(select(Institution).where(Institution.slug == DEMO_SLUG)):
        print("Demo data already present; nothing to do.")
        return
    roles = ensure_system_roles(db)
    inst = Institution(name="Demo University (non-production)", slug=DEMO_SLUG, timezone="Asia/Dhaka")
    db.add(inst)
    db.flush()
    cse = Department(institution_id=inst.id, code="CSE", name="Computer Science and Engineering")
    eee = Department(institution_id=inst.id, code="EEE", name="Electrical and Electronic Engineering")
    db.add_all([cse, eee])
    db.flush()
    prog = Program(institution_id=inst.id, department_id=cse.id, code="BSCSE", name="BSc in CSE")
    db.add(prog)
    db.flush()
    cohort = Cohort(institution_id=inst.id, program_id=prog.id, code="2024", name="Intake 2024")
    today = utcnow().date()
    term = Term(
        institution_id=inst.id,
        code="F26",
        name="Fall 2026",
        start_date=today - timedelta(days=60),
        end_date=today + timedelta(days=60),
    )
    db.add_all([cohort, term])
    db.flush()
    db.add(Holiday(institution_id=inst.id, day=today + timedelta(days=16), name="Demo holiday"))
    courses = [
        ("CSE470", "Software Engineering", cse),
        ("CSE422", "Artificial Intelligence", cse),
        ("CSE331", "Automata and Computability", cse),
        ("CSE370", "Database Systems", cse),
        ("EEE101", "Electrical Circuits", eee),
    ]
    looks = {  # colour, icon, description, objectives (demo content)
        "CSE470": (
            "#6366f1",
            "Workflow",
            "Requirements, design, testing and delivery of team software projects.",
            ["Write a requirements specification", "Model a system with UML", "Run a sprint as a team"],
        ),
        "CSE422": (
            "#0ea5e9",
            "BrainCircuit",
            "Search, constraint satisfaction, probabilistic reasoning and learning.",
            ["Implement informed search", "Model problems as CSPs", "Reason with Bayes nets"],
        ),
        "CSE331": (
            "#f59e0b",
            "Binary",
            "Finite automata, regular languages, grammars and Turing machines.",
            ["Construct DFAs and NFAs", "Apply the pumping lemma", "Classify decidable problems"],
        ),
        "CSE370": (
            "#10b981",
            "Database",
            "Relational modelling, SQL, normalisation and transactions.",
            ["Design a normalised schema", "Write multi-table SQL", "Explain isolation levels"],
        ),
        "EEE101": (
            "#ef4444",
            "Zap",
            "Circuit laws, network theorems and AC analysis.",
            ["Apply KVL and KCL", "Use Thevenin equivalents", "Analyse RLC circuits"],
        ),
    }
    sections = []
    for i, (code, title, dept) in enumerate(courses):
        color, icon, desc, objectives = looks[code]
        c = Course(
            institution_id=inst.id,
            department_id=dept.id,
            term_id=term.id,
            code=code,
            title=title,
            color=color,
            icon=icon,
            description=desc,
            objectives=objectives,
        )
        db.add(c)
        db.flush()
        s = Section(
            course_id=c.id,
            code="01",
            cohort_id=cohort.id if dept is cse else None,
            schedule=[
                {"weekday": i % 5, "start": "09:30", "end": "11:00", "room": f"UB-{301 + i}"},
                {"weekday": (i + 2) % 5, "start": "14:00", "end": "15:30", "room": f"UB-{301 + i}"},
            ],
        )
        db.add(s)
        sections.append(s)
    db.flush()
    pw = hash_password(password)

    def user(
        email: str,
        name: str,
        grants: list[tuple[str, str, object]],
        dept: str = "",
        title: str = "",
        ext: str | None = None,
    ) -> User:
        u = User(
            institution_id=inst.id,
            email=email,
            full_name=name,
            password_hash=pw,
            timezone="Asia/Dhaka",
            email_verified_at=utcnow(),
            department=dept,
            title=title,
            external_id=ext,
            avatar_initials="".join(w[0] for w in name.replace("Dr. ", "").replace("Prof. ", "").split()[:2]).upper(),
        )
        db.add(u)
        db.flush()
        db.add(UserPreferences(user_id=u.id, quiet_hours_start="23:00", quiet_hours_end="07:00"))
        for key, scope, sid in grants:
            ur = UserRole(user_id=u.id, role_id=roles[key].id, scope_type=scope, scope_id=sid)
            db.add(ur)
            db.flush()
            sync_assignment(db, ur, key, None)
        return u

    cs, it = "Computer Science and Engineering", "IT Services"
    user(
        "super@demo.example.edu",
        "Samira Haque",
        [("superadmin", "institution", None)],
        it,
        "Super Administrator",
        "ITS-0000",
    )
    admin = user(
        "n.rahman@demo.example.edu",
        "Nadia Rahman",
        [("admin", "institution", None)],
        it,
        "System Administrator",
        "ITS-0001",
    )
    instructors = [
        user(
            e,
            n,
            [("instructor", "section", sections[i].id)],
            cs if i < 4 else "Electrical and Electronic Engineering",
            t,
            f"FAC-{231 + i:04d}",
        )
        for i, (e, n, t) in enumerate(
            [
                ("e.whitfield@demo.example.edu", "Dr. Elias Whitfield", "Associate Professor"),
                ("s.karim@demo.example.edu", "Sadia Karim", "Assistant Professor"),
                ("t.ahmed@demo.example.edu", "Tanvir Ahmed", "Lecturer"),
                ("f.islam@demo.example.edu", "Farhana Islam", "Assistant Professor"),
                ("i.chowdhury@demo.example.edu", "Imran Chowdhury", "Lecturer"),
            ]
        )
    ]
    ta = user(
        "priya.nair@demo.example.edu",
        "Priya Nair",
        [("teaching_assistant", "section", sections[0].id)],
        cs,
        "Teaching Assistant · CSE470",
        "TA-0088",
    )
    db.flush()
    ta_grant = db.scalar(select(UserRole).where(UserRole.user_id == ta.id))
    assert ta_grant is not None
    ta_grant.granted_capabilities = ["course.read", "assessment.read", "submission.read", "submission.grade"]
    coordinator = user(
        "m.oyelaran@demo.example.edu",
        "Marcus Oyelaran",
        [("coordinator", "program", prog.id)],
        cs,
        "Course Coordinator · BSc CSE",
        "COR-0012",
    )
    user(
        "i.halvorsen@demo.example.edu",
        "Prof. Ingrid Halvorsen",
        [("department_head", "department", cse.id)],
        cs,
        "Department Head",
        "FAC-0042",
    )
    advisor = user(
        "s.delgado@demo.example.edu",
        "Sofia Delgado",
        [("advisor", "institution", None)],
        "Student Affairs",
        "Academic Advisor",
        "ADV-0071",
    )
    guardian = user("wei.chen@demo.example.edu", "Wei Chen", [("parent", "institution", None)], "", "Parent / Guardian")
    registrar = user(
        "h.kimani@demo.example.edu",
        "Harold Kimani",
        [("registrar", "institution", None)],
        "Registry",
        "Exam Controller",
        "REG-0003",
    )
    helpdesk = user(
        "t.lindqvist@demo.example.edu",
        "Tomas Lindqvist",
        [("support", "institution", None)],
        it,
        "Support Agent · Tier 2",
        "SUP-0017",
    )
    first = [
        "Asif",
        "Nabila",
        "Rohan",
        "Tasnim",
        "Fahim",
        "Ishrat",
        "Zayan",
        "Mim",
        "Sami",
        "Tahsin",
        "Anika",
        "Rafi",
        "Nusrat",
        "Shuvo",
        "Maliha",
        "Ayaan",
        "Labiba",
        "Omar",
        "Priya",
        "Yusuf",
    ]
    first[0] = "Amara"
    students = [
        user(
            "amara.chen@demo.example.edu" if i == 0 else f"student{i + 1}@demo.example.edu",
            "Amara Chen" if i == 0 else f"{n} {['Rahman', 'Hossain', 'Akter', 'Islam', 'Khan'][i % 5]}",
            [("student", "self", None)],
            cs,
            "BSc CSE · Year 3",
            f"STU-2024-{417 + i:04d}",
        )
        for i, n in enumerate(first)
    ]
    db.flush()
    for st in students:
        for s in sections[:4]:
            db.add(Enrollment(section_id=s.id, student_id=st.id))
    for st in students[:8]:
        db.add(AdvisorAssignment(advisor_id=advisor.id, student_id=st.id))
    db.flush()
    pref0 = db.get(UserPreferences, students[0].id)
    assert pref0 is not None
    pref0.advisor_visibility = "detail"  # student1 chose to share detail with their advisor
    db.add(
        GuardianLink(
            guardian_id=guardian.id,
            student_id=students[0].id,
            status="active",
            student_consented_at=utcnow(),
            verified_at=utcnow(),
            verified_by=admin.id,
            permitted_fields=["deadlines", "workload_level", "submission_status"],
        )
    )
    db.flush()
    now = utcnow().replace(hour=17, minute=59, second=0, microsecond=0)  # 23:59 in Dhaka
    plan = [  # (section idx, kind, title, days from now, weight, effort)
        (0, "project", "Requirements specification", 4, 15, 10),
        (0, "assignment", "Use-case diagrams", 11, 5, 4),
        (0, "presentation", "Design review", 18, 10, 6),
        (0, "exam", "Midterm exam", 25, 25, 12),
        (1, "assignment", "Search algorithms lab", 3, 10, 6),
        (1, "project", "Game-playing agent", 5, 20, 14),
        (1, "quiz", "Quiz 3: CSPs", 12, 5, 2),
        (1, "lab", "Bayes nets lab", 19, 8, 5),
        (2, "assignment", "DFA construction", 6, 8, 5),
        (2, "exam", "Midterm exam", 26, 25, 12),
        (2, "quiz", "Pumping lemma quiz", 14, 4, 2),
        (3, "lab", "SQL joins lab", 2, 6, 4),
        (3, "project", "Schema design project", 20, 20, 15),
        (3, "assignment", "Normalization worksheet", 9, 7, 4),
        (0, "assignment", "Sprint retrospective", -6, 5, 3),
        (1, "quiz", "Quiz 2: heuristics", -4, 5, 2),
    ]
    made = []
    for si, kind, title, days, weight, effort in plan:
        a = Assessment(
            institution_id=inst.id,
            section_id=sections[si].id,
            kind=kind,
            title=title,
            description=f"{title}. Demo content.",
            due_at=now + timedelta(days=days),
            release_at=now + timedelta(days=days - 14),
            weight=weight,
            estimated_effort_hours=effort,
            difficulty=rnd.randint(2, 4),
            state="published",
            published_at=now - timedelta(days=15),
            created_by=instructors[si].id,
        )
        db.add(a)
        made.append(a)
    db.flush()
    for a in made:
        if a.due_at < now:
            for st in students:
                r = rnd.random()
                if r < 0.75:
                    sub = Submission(
                        assessment_id=a.id,
                        student_id=st.id,
                        submitted_at=a.due_at - timedelta(hours=6),
                        effective_due_at=a.due_at,
                    )
                    score = float(rnd.randint(60, 98))
                    sub.grade = Grade(raw_score=score, adjusted_score=score, graded_at=a.due_at + timedelta(days=3))
                    db.add(sub)
                    db.add(EffortLog(student_id=st.id, assessment_id=a.id, hours=round(rnd.uniform(1, 6), 1)))
                elif r < 0.9:
                    db.add(
                        Submission(
                            assessment_id=a.id,
                            student_id=st.id,
                            submitted_at=a.due_at + timedelta(hours=20),
                            effective_due_at=a.due_at,
                            is_late=True,
                            late_days=1,
                            penalty_percent=10,
                        )
                    )
                    db.add(EffortLog(student_id=st.id, assessment_id=a.id, hours=round(rnd.uniform(2, 7), 1)))
    req = ExtensionRequest(
        assessment_id=made[5].id,
        student_id=students[1].id,
        reason="Two major deadlines on the same day; requesting two extra days.",
        original_due_at=made[5].due_at,
        requested_due_at=made[5].due_at + timedelta(days=2),
        status="requested",
    )
    db.add(req)
    db.flush()
    db.add(
        ExtensionEvent(
            request_id=req.id,
            actor_id=students[1].id,
            actor_role="student",
            action="requested",
            due_at=req.requested_due_at,
            at=utcnow(),
        )
    )
    board = Board(section_id=sections[0].id, name="Team Orion", created_by=students[0].id)
    board.columns = [
        BoardColumn(name=n, position=i) for i, n in enumerate(["To do", "In progress", "Under review", "Done"])
    ]
    db.add(board)
    db.flush()
    for st in students[:4]:
        db.add(BoardMember(board_id=board.id, user_id=st.id))
    for i, (t, col) in enumerate(
        [
            ("Interview stakeholders", 3),
            ("Draft functional requirements", 1),
            ("Write non-functional requirements", 0),
            ("Peer review SRS", 0),
        ]
    ):
        db.add(
            Card(
                board_id=board.id,
                column_id=board.columns[col].id,
                title=t,
                position=i,
                effort_hours=2,
                due_at=now + timedelta(days=1 + i),
                assignee_ids=[str(students[i].id)],
                priority=["high", "critical", "medium", "low"][i],
                labels=[["research"], ["docs"], ["docs"], ["review"]][i],
                checklist=[{"text": "Draft", "done": col == 3}, {"text": "Review", "done": False}],
            )
        )
    db.add(
        Announcement(
            institution_id=inst.id,
            scope_type="section",
            scope_id=sections[0].id,
            pinned=True,
            title="Office hours moved",
            body="Office hours move to Thursday 15:00-16:00 this week.",
            publish_at=utcnow(),
            author_id=instructors[0].id,
        )
    )
    # Exams scheduled by the registrar (timetable not yet published).
    for a in made:
        if a.kind == "exam":
            db.add(
                ExamSession(
                    assessment_id=a.id,
                    term_id=term.id,
                    starts_at=a.due_at - timedelta(hours=8),
                    duration_minutes=120,
                    room="Hall A",
                    seats=120,
                    invigilator_ids=[str(instructors[1].id), str(ta.id)],
                    scheduled_by=registrar.id,
                )
            )
    # A student question for the TA dashboard.
    db.add(
        DiscussionThread(
            assessment_id=made[0].id,
            author_id=students[3].id,
            title="Do we need non-functional requirements for every module?",
            body="The template lists NFRs per module. Is one shared section acceptable?",
        )
    )
    # Support tickets and advisor interventions.
    for st, subject, cat, status in [
        (students[2], "Can't upload my lab PDF", "technical", "open"),
        (students[4], "Extension decision looks wrong", "extension_dispute", "in_progress"),
        (students[6], "Please update my phone number", "account", "resolved"),
    ]:
        _add_demo_ticket(db, inst, helpdesk, st, subject, cat, status)
    db.add(
        AdvisorIntervention(
            advisor_id=advisor.id,
            student_id=students[0].id,
            kind="meeting",
            summary="Planned the week around two project deadlines",
            notes="Agreed to start the requirements document early.",
            outcome="pending",
            follow_up_on=today + timedelta(days=5),
            risk_level_at_time="medium",
        )
    )
    add_ui_demo_content(db, inst.id, sections, students, instructors, coordinator, advisor, made, rnd)
    db.commit()
    add_demo_signin_activity(db, inst.id, students)
    db.commit()
    # Rule-based risk scores now; ML versions are trained as *candidates* only.
    # An administrator reviews their metrics and activates them (Admin > ML models).

    ml_tasks = list(ml.TRAINERS)  # all ten models
    if os.environ.get("LMS_DEMO_SKIP_ML") != "1":
        for task in ml_tasks:
            train_model(db, task, None, rows=1500, seed=7, fast=True)
    db.commit()
    print("Demo data loaded (NON-PRODUCTION).")
    print(f"Password for every account: {password}")
    print("Sign in as amara.chen@demo.example.edu, e.whitfield@demo.example.edu, n.rahman@demo.example.edu, ...")


def _add_demo_ticket(
    db: Session, inst: Institution, helpdesk: User, st: User, subject: str, cat: str, status: str
) -> None:
    ticket = SupportTicket(
        institution_id=inst.id,
        requester_id=st.id,
        subject=subject,
        description=f"{subject}. (Demo ticket.)",
        category=cat,
        status=status,
        assignee_id=helpdesk.id if status != "open" else None,
        resolved_at=utcnow() if status == "resolved" else None,
    )
    ticket.events.append(TicketEvent(actor_id=st.id, kind="created", to_value="open"))
    db.add(ticket)


def add_demo_signin_activity(db: Session, institution_id: uuid.UUID, students: list[User]) -> None:
    """DEMO ONLY: ordinary sign-ins for everyone, plus one simulated credential-stuffing night for the last
    demo student, so the administrator's unusual-activity card has something to show. Uses the
    documentation-reserved address ranges 198.51.100.0/24 and 203.0.113.0/24 (RFC 5737)."""

    now = utcnow()
    for i, st in enumerate(students):
        for d in range(1, 6):
            db.add(
                AuditEvent(
                    institution_id=institution_id,
                    actor_id=st.id,
                    action="auth.login_succeeded",
                    category="security",
                    ip=f"198.51.100.{10 + i}",
                    summary="Signed in (demo data)",
                    at=now - timedelta(days=d, hours=(i % 8)),
                )
            )
    target = students[-1]
    night = (now - timedelta(days=1)).replace(hour=19, minute=30, second=0, microsecond=0)  # 01:30 in UTC+6
    for k in range(11):
        db.add(
            AuditEvent(
                institution_id=institution_id,
                actor_id=target.id,
                action="auth.login_failed",
                category="security",
                ip=f"203.0.113.{20 + k % 5}",
                summary="Failed sign-in attempt (demo data)",
                at=night + timedelta(minutes=3 * k),
            )
        )


# ==================================================================================================
# MORE DEMO DATA   (python -m app.seed more)
# ==================================================================================================
# Tops up an existing demo institution (run `demo` first) with a larger, still synthetic, data set:
# 40 more students, past and upcoming terms, holidays, EEE and extra CSE assessments (past, upcoming,
# draft, scheduled), submissions with on-time/late/missing mixes, extension requests in every state
# (approved ones get a per-student due-date override), announcements, discussion threads with replies,
# support tickets and advisor interventions. Deterministic and idempotent; refuses to run in production.

MORE_MARKER_EMAIL = "student21@demo.example.edu"


def _ensure_demo_superadmin(db: Session, inst: Institution, roles: dict[str, Any]) -> None:
    """Older demo databases were seeded without a super administrator; add the persona (idempotent)."""
    has_super = db.scalar(
        select(UserRole.id)
        .join(User, User.id == UserRole.user_id)
        .where(User.institution_id == inst.id, UserRole.role_id == roles["superadmin"].id)
    )
    if has_super:
        return
    email = "super@demo.example.edu"
    u = db.scalar(select(User).where(User.email == email))
    if u is None:
        u = User(
            institution_id=inst.id,
            email=email,
            full_name="Samira Haque",
            password_hash=hash_password(os.environ.get("LMS_DEMO_PASSWORD", "Demo-password-2026!")),
            timezone="Asia/Dhaka",
            email_verified_at=utcnow(),
            department="IT Services",
            title="Super Administrator",
            external_id="ITS-0000",
            avatar_initials="SH",
        )
        db.add(u)
        db.flush()
        db.add(UserPreferences(user_id=u.id, quiet_hours_start="23:00", quiet_hours_end="07:00"))
    db.add(UserRole(user_id=u.id, role_id=roles["superadmin"].id, scope_type="institution", scope_id=None))
    db.commit()
    print(f"Added the demo super administrator ({email}).")


def more_main() -> None:
    from datetime import date

    if get_settings().env == "production":
        sys.exit("Refusing to load demo data in production.")
    rnd = random.Random(4701)  # nosec B311  (deterministic demo data)
    db = new_session()
    inst = db.scalar(select(Institution).where(Institution.slug == DEMO_SLUG))
    if inst is None:
        sys.exit("No demo institution. Run `python -m app.seed demo` first.")
    roles = ensure_system_roles(db)
    _ensure_demo_superadmin(db, inst, roles)
    if db.scalar(select(User.id).where(User.email == MORE_MARKER_EMAIL)):
        print("Extra demo data already present; nothing else to do.")
        return
    password = os.environ.get("LMS_DEMO_PASSWORD", "Demo-password-2026!")
    pw = hash_password(password)
    today = utcnow().date()
    now = utcnow().replace(hour=17, minute=59, second=0, microsecond=0)  # 23:59 in Dhaka

    term = db.scalar(select(Term).where(Term.institution_id == inst.id, Term.code == "F26"))
    sections = list(
        db.scalars(
            select(Section)
            .join(Course, Course.id == Section.course_id)
            .where(Course.institution_id == inst.id)
            .order_by(Course.code)
        )
    )
    by_code = {s.course.code: s for s in sections}

    def holder(role_key: str) -> User | None:
        return db.scalar(
            select(User)
            .join(UserRole, UserRole.user_id == User.id)
            .where(User.institution_id == inst.id, UserRole.role_id == roles[role_key].id)
            .order_by(User.created_at)
        )

    fallback = holder("admin")
    if fallback is None:
        sys.exit("The demo institution has no administrator; run `python -m app.seed demo` on a fresh database.")
    instructor_of = {}
    for s in sections:
        ur = db.scalar(
            select(UserRole).where(
                UserRole.scope_type == "section", UserRole.scope_id == s.id, UserRole.role_id == roles["instructor"].id
            )
        )
        instructor_of[s.id] = ur.user_id if ur else fallback.id
    advisor = holder("advisor") or fallback
    helpdesk = holder("support") or fallback

    # --- terms and holidays
    if term is not None:
        for code, name, start, end, status in [
            (
                "S26",
                "Spring 2026",
                term.start_date - timedelta(days=150),
                term.start_date - timedelta(days=30),
                "archived",
            ),
            ("S27", "Spring 2027", term.end_date + timedelta(days=21), term.end_date + timedelta(days=141), "active"),
        ]:
            if not db.scalar(select(Term.id).where(Term.institution_id == inst.id, Term.code == code)):
                db.add(
                    Term(institution_id=inst.id, code=code, name=name, start_date=start, end_date=end, status=status)
                )
    existing_days = set(db.scalars(select(Holiday.day).where(Holiday.institution_id == inst.id)))
    for offset, name in [
        (-40, "Founders' Day"),
        (-12, "Mid-term break"),
        (9, "Cultural festival"),
        (30, "Victory Day"),
        (45, "Winter recess"),
    ]:
        d: date = today + timedelta(days=offset)
        if d not in existing_days:
            db.add(Holiday(institution_id=inst.id, day=d, name=name))
    db.flush()

    # --- 40 more students
    first = [
        "Arif",
        "Bushra",
        "Chayan",
        "Dilruba",
        "Ehsan",
        "Farzana",
        "Galib",
        "Habiba",
        "Imtiaz",
        "Jannat",
        "Kawsar",
        "Lamia",
        "Mahir",
        "Nafisa",
        "Opu",
        "Parisa",
        "Quazi",
        "Rumana",
        "Sakib",
        "Tania",
        "Udoy",
        "Afroza",
        "Wasif",
        "Ximena",
        "Yasmin",
        "Zarif",
        "Adnan",
        "Barsha",
        "Diya",
        "Emon",
        "Faria",
        "Hasib",
        "Ira",
        "Jubayer",
        "Koli",
        "Liton",
        "Moumita",
        "Nayeem",
        "Orpa",
        "Raihan",
    ]
    last = ["Rahman", "Hossain", "Akter", "Islam", "Khan", "Chowdhury", "Sarkar", "Biswas"]
    new_students: list[User] = []
    for i, n in enumerate(first):
        name = f"{n} {last[i % len(last)]}"
        u = User(
            institution_id=inst.id,
            email=f"student{21 + i}@demo.example.edu",
            full_name=name,
            password_hash=pw,
            timezone="Asia/Dhaka",
            email_verified_at=utcnow(),
            department="Computer Science and Engineering" if i < 30 else "Electrical and Electronic Engineering",
            title="BSc CSE · Year 2" if i < 30 else "BSc EEE · Year 1",
            external_id=f"STU-2025-{501 + i:04d}",
            avatar_initials=(n[0] + last[i % len(last)][0]).upper(),
        )
        db.add(u)
        db.flush()
        db.add(UserPreferences(user_id=u.id, quiet_hours_start="23:00", quiet_hours_end="07:00"))
        db.add(UserRole(user_id=u.id, role_id=roles["student"].id, scope_type="self", scope_id=None))
        new_students.append(u)
    db.flush()
    cse_secs = [by_code[c] for c in ("CSE331", "CSE370", "CSE422", "CSE470") if c in by_code]
    eee = by_code.get("EEE101")
    for i, st in enumerate(new_students):
        if i < 30:
            for s in rnd.sample(cse_secs, k=min(3, len(cse_secs))):
                db.add(Enrollment(section_id=s.id, student_id=st.id))
            if eee is not None and i % 4 == 0:
                db.add(Enrollment(section_id=eee.id, student_id=st.id))
        elif eee is not None:
            db.add(Enrollment(section_id=eee.id, student_id=st.id))
    for st in new_students[:10]:
        db.add(AdvisorAssignment(advisor_id=advisor.id, student_id=st.id))
    db.flush()

    # --- more assessments
    plan = [  # (course, kind, title, days from now, weight, effort, state)
        ("EEE101", "assignment", "KVL and KCL problem set", -18, 8, 4, "published"),
        ("EEE101", "quiz", "Quiz 1: Ohm's law", -11, 5, 1, "published"),
        ("EEE101", "lab", "Thevenin equivalents lab", -3, 10, 5, "published"),
        ("EEE101", "exam", "Midterm exam", 13, 25, 12, "published"),
        ("EEE101", "project", "RLC filter design", 27, 20, 14, "published"),
        ("CSE470", "assignment", "Class diagrams", -20, 5, 4, "published"),
        ("CSE422", "assignment", "Uninformed search lab", -16, 8, 5, "published"),
        ("CSE331", "quiz", "Quiz 1: regular expressions", -9, 4, 2, "published"),
        ("CSE370", "assignment", "ER diagram exercise", -13, 6, 4, "published"),
        ("CSE370", "quiz", "SQL quiz", 7, 5, 2, "published"),
        ("CSE331", "assignment", "CFG worksheet", 16, 8, 5, "published"),
        ("CSE422", "exam", "Final exam", 40, 35, 16, "scheduled"),
        ("CSE470", "project", "Final system demo", 44, 30, 25, "draft"),
    ]
    made: list[Assessment] = []
    for code, kind, title, days, weight, effort, state in plan:
        if code not in by_code:
            continue
        s = by_code[code]
        a = Assessment(
            institution_id=inst.id,
            section_id=s.id,
            kind=kind,
            title=title,
            description=f"{title}. Demo content.",
            due_at=now + timedelta(days=days),
            release_at=now + timedelta(days=days - 14),
            weight=weight,
            estimated_effort_hours=effort,
            difficulty=rnd.randint(1, 5),
            state=state,
            published_at=now - timedelta(days=20) if state == "published" else None,
            publish_at=now + timedelta(days=5) if state == "scheduled" else None,
            created_by=instructor_of[s.id],
        )
        db.add(a)
        made.append(a)
    db.flush()

    # --- submissions: new assessments for everyone enrolled; existing past work for new students
    all_past = list(
        db.scalars(
            select(Assessment).where(
                Assessment.institution_id == inst.id, Assessment.state == "published", Assessment.due_at < now
            )
        )
    )
    new_ids = {st.id for st in new_students}
    made_ids = {a.id for a in made}
    for a in all_past:
        enrolled = list(
            db.scalars(
                select(Enrollment.student_id).where(
                    Enrollment.section_id == a.section_id, Enrollment.status == "active"
                )
            )
        )
        targets = enrolled if a.id in made_ids else [sid for sid in enrolled if sid in new_ids]
        for sid in targets:
            r = rnd.random()
            if r < 0.72:
                sub = Submission(
                    assessment_id=a.id,
                    student_id=sid,
                    submitted_at=a.due_at - timedelta(hours=rnd.randint(1, 48)),
                    effective_due_at=a.due_at,
                )
                score = float(rnd.randint(45, 99))
                sub.grade = Grade(raw_score=score, adjusted_score=score, graded_at=a.due_at + timedelta(days=3))
                db.add(sub)
                db.add(EffortLog(student_id=sid, assessment_id=a.id, hours=round(rnd.uniform(0.5, 8), 1)))
            elif r < 0.86:
                days_late = rnd.randint(1, 3)
                db.add(
                    Submission(
                        assessment_id=a.id,
                        student_id=sid,
                        submitted_at=a.due_at + timedelta(days=days_late, hours=-2),
                        effective_due_at=a.due_at,
                        is_late=True,
                        late_days=days_late,
                        penalty_percent=10 * days_late,
                    )
                )
                db.add(EffortLog(student_id=sid, assessment_id=a.id, hours=round(rnd.uniform(1, 9), 1)))
            # else: missing
    db.flush()

    # --- extension requests in every state
    upcoming = [a for a in made if a.state == "published" and a.due_at > now]
    reasons = [
        "Two major deadlines fall on the same day.",
        "I was ill for three days (medical note attached separately).",
        "Family emergency travel this week.",
        "Lab equipment was unavailable during the booked slot.",
        "Clash with a university sports tournament.",
    ]
    for i, (status, days) in enumerate(
        [("requested", 2), ("requested", 3), ("approved", 2), ("approved", 4), ("rejected", 3), ("countered", 5)]
    ):
        if not upcoming:
            break
        a = upcoming[i % len(upcoming)]
        enrolled = list(db.scalars(select(Enrollment.student_id).where(Enrollment.section_id == a.section_id)))
        sid = enrolled[(i * 7) % len(enrolled)]
        req = ExtensionRequest(
            assessment_id=a.id,
            student_id=sid,
            reason=reasons[i % len(reasons)],
            original_due_at=a.due_at,
            requested_due_at=a.due_at + timedelta(days=days),
            status=status,
            requires_coordinator=days > 7,
        )
        if status == "countered":
            req.counter_due_at = a.due_at + timedelta(days=2)
        if status in ("approved", "rejected", "countered"):
            req.decided_at = utcnow() - timedelta(hours=6)
        if status == "approved":
            req.approved_due_at = req.requested_due_at
        db.add(req)
        db.flush()
        db.add(
            ExtensionEvent(
                request_id=req.id,
                actor_id=sid,
                actor_role="student",
                action="requested",
                due_at=req.requested_due_at,
                at=utcnow() - timedelta(days=1),
            )
        )
        if status != "requested":
            db.add(
                ExtensionEvent(
                    request_id=req.id,
                    actor_id=instructor_of[a.section_id],
                    actor_role="instructor",
                    action=status,
                    due_at=req.approved_due_at or req.counter_due_at,
                    comment="Demo decision.",
                    at=req.decided_at,
                )
            )
        if status == "approved":
            db.add(
                DueDateOverride(
                    assessment_id=a.id,
                    student_id=sid,
                    due_at=req.requested_due_at,
                    source="extension",
                    extension_id=req.id,
                )
            )
    db.flush()

    # --- announcements
    for code, title, body, pinned, days in [
        ("EEE101", "Lab safety briefing", "Attend the safety briefing before your first lab session.", True, -10),
        (
            "CSE422",
            "Project teams finalised",
            "Team lists are on the course page; contact me about changes.",
            False,
            -4,
        ),
        ("CSE370", "Extra SQL practice", "Optional practice set posted ahead of the SQL quiz.", False, -1),
        ("CSE331", "Guest lecture on Thursday", "Dr. Rao will talk about formal verification in industry.", False, 0),
        ("CSE470", "Final demo schedule", "Demo slots will open next week; book one per team.", False, 3),
    ]:
        if code in by_code:
            s = by_code[code]
            db.add(
                Announcement(
                    institution_id=inst.id,
                    scope_type="section",
                    scope_id=s.id,
                    pinned=pinned,
                    title=title,
                    body=body,
                    publish_at=utcnow() + timedelta(days=days),
                    author_id=instructor_of[s.id],
                )
            )

    # --- discussion threads with replies
    published = [a for a in made if a.state == "published"]
    questions = [
        (
            "Is partial credit given for the derivation?",
            "If the final value is wrong but the method is right?",
            ["grading"],
        ),
        ("Can we use a library for the search?", "Or do we need to implement the queue ourselves?", ["implementation"]),
        ("Lab report format", "Is there a template for the lab write-up?", ["lab", "format"]),
        ("Which chapters does the quiz cover?", "Just chapter 2, or chapter 3 as well?", ["quiz"]),
        ("Group size for the project", "Can we work in a team of four?", ["project"]),
    ]
    for i, (title, body, tags) in enumerate(questions):
        if not published:
            break
        a = published[(i * 3) % len(published)]
        enrolled = list(db.scalars(select(Enrollment.student_id).where(Enrollment.section_id == a.section_id)))
        author = enrolled[(i * 5) % len(enrolled)]
        t = DiscussionThread(
            assessment_id=a.id, author_id=author, title=title, body=body, tags=tags, view_count=rnd.randint(3, 60)
        )
        db.add(t)
        db.flush()
        reply = DiscussionPost(
            thread_id=t.id,
            author_id=instructor_of[a.section_id],
            body="Good question; see the brief, section 2. Yes, within reason.",
        )
        db.add(reply)
        db.flush()
        if i % 2 == 0:
            t.accepted_post_id = reply.id
        db.add(
            DiscussionPost(
                thread_id=t.id, author_id=enrolled[(i * 5 + 1) % len(enrolled)], body="Thanks, that helps me too."
            )
        )

    # --- support tickets
    for st, subject, cat, status in [
        (new_students[0], "Two-factor code never arrives", "account", "open"),
        (new_students[3], "Wrong section on my timetable", "access", "in_progress"),
        (new_students[7], "Late penalty applied after approved extension", "extension_dispute", "open"),
        (new_students[12], "Calendar export shows old due date", "technical", "resolved"),
        (new_students[31], "Can't see EEE101 lab materials", "access", "in_progress"),
    ]:
        _add_demo_ticket(db, inst, helpdesk, st, subject, cat, status)

    # --- advisor interventions
    for i, (kind, summary, outcome) in enumerate(
        [
            ("email", "Checked in after two missed lab submissions", "pending"),
            ("meeting", "Built a catch-up plan for the midterm", "improved"),
            ("call", "Discussed workload across three courses", "pending"),
            ("referral", "Referred to the writing centre for lab reports", "no_change"),
        ]
    ):
        db.add(
            AdvisorIntervention(
                advisor_id=advisor.id,
                student_id=new_students[i].id,
                kind=kind,
                summary=summary,
                outcome=outcome,
                follow_up_on=today + timedelta(days=3 + i),
                risk_level_at_time=["high", "medium", "medium", "low"][i],
            )
        )
    db.commit()
    db.commit()
    print(f"Extra demo data loaded (NON-PRODUCTION): {len(new_students)} students, {len(made)} assessments.")
    print(f"Password for every new account: {password}")


def activate_models_main() -> None:
    """Activate the newest gate-passing candidate of each model (all tasks, or the ones named)."""
    ap = argparse.ArgumentParser(prog="python -m app.seed activate-models")
    ap.add_argument("tasks", nargs="*", help=f"any of: {', '.join(ml.TRAINERS)} (default: all)")
    tasks = ap.parse_args().tasks or None
    unknown = sorted(set(tasks or []) - set(ml.TRAINERS))
    if unknown:
        ap.error(f"unknown task(s): {', '.join(unknown)}")
    with new_session() as db:
        done = activate_models(db, tasks)
        db.commit()
    for task, version in done.items():
        print(f"activated {task} v{version} (trained on synthetic data)")
    skipped = sorted(set(tasks or ml.TRAINERS) - set(done))
    if skipped:
        print("left unchanged (no gate-passing candidate):", ", ".join(skipped))


def main() -> None:
    """python -m app.seed roles | bootstrap ... | demo | more"""
    import sys

    commands = {
        "roles": roles_main,
        "bootstrap": bootstrap_main,
        "demo": demo_main,
        "more": more_main,
        "activate-models": activate_models_main,
    }
    if len(sys.argv) < 2 or sys.argv[1] not in commands:
        raise SystemExit(
            "usage: python -m app.seed roles | bootstrap --slug S [--name N] | demo | more | activate-models [TASK ...]"
        )
    cmd = sys.argv.pop(1)
    commands[cmd]()


DEMO_LESSONS = [
    (
        "Foundations",
        [("Course overview", "video", 12), ("Reading: chapter 1", "reading", 25), ("Warm-up quiz", "quiz", 10)],
    ),
    ("Core techniques", [("Lecture 2", "video", 48), ("Worked examples", "pdf", 20), ("Practice set", "quiz", 15)]),
    ("Applying it", [("Case study", "reading", 30), ("Lecture 3", "video", 52), ("Lab walkthrough", "video", 35)]),
    ("Review", [("Summary notes", "pdf", 15), ("Self-check", "quiz", 20)]),
]


def add_ui_demo_content(
    db: Session,
    institution_id: uuid.UUID,
    sections: list[Section],
    students: list[User],
    instructors: list[User],
    coordinator: User,
    advisor: User,
    made: list[Assessment],
    rnd: random.Random,
) -> None:
    """Course content, attendance, study time, discussions, messages and a deadline-swap request,
    so every screen of the web UI has (clearly demo) data to show."""
    today = utcnow().date()
    for sec in sections:
        for mi, (mtitle, lessons) in enumerate(DEMO_LESSONS):
            m = CourseModule(course_id=sec.course_id, title=f"{mi + 1}. {mtitle}", position=mi)
            m.lessons = [
                CourseLesson(title=t, kind=k, duration_minutes=d, position=i) for i, (t, k, d) in enumerate(lessons)
            ]
            db.add(m)
        db.flush()
        lesson_ids = [
            lsn.id
            for m in db.scalars(select(CourseModule).where(CourseModule.course_id == sec.course_id))
            for lsn in m.lessons
        ]
        roster = list(db.scalars(select(Enrollment.student_id).where(Enrollment.section_id == sec.id)))
        for sid in roster:
            done = rnd.randint(len(lesson_ids) // 3, len(lesson_ids))
            for lid in lesson_ids[:done]:
                db.add(LessonProgress(lesson_id=lid, student_id=sid))
            weekdays = {int(m["weekday"]) for m in sec.schedule or []}
            d = today - timedelta(days=56)
            reliability = rnd.uniform(0.7, 0.98)
            while d < today:
                if d.weekday() in weekdays:
                    r = rnd.random()
                    status = "present" if r < reliability else "late" if r < reliability + 0.05 else "absent"
                    db.add(AttendanceRecord(section_id=sec.id, student_id=sid, session_date=d, status=status))
                d += timedelta(days=1)
    # Two weeks of logged study time for the first five students.
    now = utcnow()
    for st in students[:5]:
        for back in range(14):
            if rnd.random() < 0.7:
                start = now - timedelta(days=back, hours=rnd.randint(2, 10))
                secs = rnd.randint(30, 150) * 60
                db.add(
                    TimeEntry(
                        student_id=st.id,
                        assessment_id=made[rnd.randrange(len(made))].id,
                        started_at=start,
                        ended_at=start + timedelta(seconds=secs),
                        accumulated_seconds=secs,
                        state="stopped",
                        source="timer",
                    )
                )
    # Discussions with replies and likes.
    threads = [
        (
            made[1],
            students[0],
            "How detailed should the use-case diagrams be?",
            "Do we include <<extend>> relationships?",
            ["uml", "scope"],
        ),
        (
            made[4],
            students[2],
            "Is A* allowed for the search lab?",
            "The brief mentions uninformed search only.",
            ["search"],
        ),
        (
            made[11],
            students[5],
            "LEFT JOIN vs. subquery for question 3",
            "Both give the same rows; is either fine?",
            ["sql"],
        ),
    ]
    for a, author, title, body, tags in threads:
        t = DiscussionThread(
            assessment_id=a.id, author_id=author.id, title=title, body=body, tags=tags, view_count=rnd.randint(8, 40)
        )
        db.add(t)
        db.flush()
        staff = instructors[sections.index(next(s for s in sections if s.id == a.section_id))]
        reply = DiscussionPost(
            thread_id=t.id,
            author_id=staff.id,
            body="Good question. Keep it to the level shown in "
            "the lecture examples; extra detail won't cost marks but isn't needed.",
        )
        db.add(reply)
        db.add(DiscussionPost(thread_id=t.id, author_id=students[7].id, body="Thanks, I was wondering the same."))
        db.flush()
        t.accepted_post_id = reply.id
        for st in students[: rnd.randint(2, 6)]:
            db.add(DiscussionLike(user_id=st.id, thread_id=t.id))
    # Direct messages.
    for first, second, subject, lines in [
        (
            students[0],
            instructors[0],
            "Requirements specification",
            [
                (0, "Hi Dr. Whitfield, can our team include a glossary appendix in the SRS?"),
                (1, "Yes, an appendix is fine and won't count towards the page limit."),
            ],
        ),
        (advisor, students[0], "Check-in", [(0, "Hi Amara, how is the week looking with the two project deadlines?")]),
    ]:
        c = Conversation(institution_id=institution_id, subject=subject, last_message_at=now)
        c.members = [ConversationMember(user_id=first.id, last_read_at=now), ConversationMember(user_id=second.id)]
        db.add(c)
        db.flush()
        for i, (who, text) in enumerate(lines):
            db.add(
                Message(
                    conversation_id=c.id,
                    sender_id=(first, second)[who].id,
                    body=text,
                    sent_at=now - timedelta(hours=len(lines) - i),
                )
            )
    # A deadline-swap request waiting for the coordinator.
    db.add(
        DeadlineChangeRequest(
            assessment_id=made[5].id,
            requested_by=instructors[1].id,
            proposed_due_at=made[5].due_at + timedelta(days=3),
            reason="Clashes with the CSE470 requirements specification for the same cohort.",
        )
    )
    del coordinator


if __name__ == "__main__":
    main()
