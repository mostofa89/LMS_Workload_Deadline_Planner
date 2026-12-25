"""Authorization: the capability catalogue, built-in roles, the scoped `Principal`, resource-level checks and the
permission-driven UI flags and navigation.

Model: a user holds role grants, each over a data scope (institution | department | program | section | self).
A capability is allowed on a resource when some grant carrying it covers the resource's scope. List and
aggregate queries apply scope inside SQL through the `*_stmt` functions, never by filtering in Python.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import Select, cast, false, or_, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from app.constants import ADMIN_ROLES
from app.controllers.queries import get_setting
from app.exceptions import Conflict, NotFound, PermissionDenied, ValidationFailed
from app.models.models import (
    AdvisorAssignment,
    Assessment,
    Board,
    BoardMember,
    Cohort,
    Course,
    Enrollment,
    ExtensionRequest,
    GuardianLink,
    PermissionOverride,
    Section,
    StoredFile,
    Submission,
    Term,
    User,
    UserPreferences,
    UserRole,
)

# ============================================================
# FEATURE 02: ROLE-BASED ACCESS CONTROL - CATALOGUE
# ============================================================

CAPABILITIES: dict[str, str] = {
    # Own data (student)
    "self.read": "Read own courses, assessments, submissions, plans, time logs",
    "submission.create": "Submit own work",
    "extension.request": "Request an extension for own assessment",
    "studyplan.manage": "Manage own study plan",
    "timelog.manage": "Manage own time logs",
    "deadline_swap.request": "Request a deadline change",
    # Courses and assessments
    "course.read": "Read courses, sections and rosters in scope",
    "course.manage": "Create and edit courses and sections",
    "enrollment.manage": "Enroll and drop students, import rosters",
    "term.archive": "Archive a term",
    "term.manage": "Create and edit academic terms and holidays",
    "assessment.read": "Read assessments in scope",
    "assessment.create": "Create assessments",
    "assessment.update": "Edit and reschedule assessments",
    "assessment.publish": "Publish assessments",
    "submission.read": "Read submissions in scope",
    "submission.grade": "Grade submissions",
    "penalty.waive": "Waive late penalties (reason required)",
    "latepolicy.manage": "Configure late-submission policies on assessments in scope",
    # Extensions
    "extension.read": "Read extension requests in scope",
    "extension.approve": "Approve, reject or counter extension requests",
    "extension.coordinate": "Final approval for long extensions",
    "extension.review": "Add a recorded review or recommendation to an extension request",
    "deadline_swap.decide": "Decide deadline change requests",
    # Workload, analytics, reports
    "workload.read": "Read aggregated workload in scope",
    "analytics.read": "Read analytics in scope",
    "risk.read": "Read early-warning indicators in scope",
    "report.export": "Export reports",
    "report.export_student": "Export a progress report for an assigned or linked student",
    # Advising and guardians
    "student.read_assigned": "Read assigned students (advisor)",
    "timelog.read_assigned": "Read time logs of assigned students (advisor, with consent)",
    "intervention.manage": "Record and update interventions for assigned students",
    "guardian.read_linked": "Read verified linked students (guardian)",
    # Registrar
    "exam.read": "Read exam calendars",
    "exam.manage": "Manage exam scheduling and publish the exam timetable",
    # Collaboration
    "announcement.manage": "Create announcements",
    "discussion.moderate": "Moderate discussions",
    "board.manage": "Create and manage group boards",
    # Support
    "support.read": "Search users and read support-relevant data",
    "support.manage": "Work support tickets (assign, comment, change status)",
    "audit.read_minimal": "Read minimal audit and dispute detail",
    # Machine learning
    "ml.read": "Read ML model versions, metrics and drift",
    "ml.manage": "Train, activate and retire ML model versions",
    # Administration
    "admin.manage": "Grant or revoke administrator roles and change administrator permissions",
    "audit.read": "Read the full audit log",
    "config.manage": "Change system configuration",
    "role.manage": "Manage roles and grants",
    "user.manage": "Create and manage users, guardian links, advisor assignments",
    "mfa.reset": "Reset another user's second factor",
    "integration.manage": "Configure integrations",
}

STUDENT_CAPS = [
    "self.read",
    "submission.create",
    "extension.request",
    "studyplan.manage",
    "timelog.manage",
    "deadline_swap.request",
]
_STAFF_READ = ["course.read", "assessment.read", "submission.read", "extension.read"]
_ADMIN_CAPS = [
    "audit.read",
    "audit.read_minimal",
    "config.manage",
    "role.manage",
    "user.manage",
    "mfa.reset",
    "integration.manage",
    "course.read",
    "course.manage",
    "enrollment.manage",
    "term.archive",
    "term.manage",
    "submission.read",
    "extension.read",
    "analytics.read",
    "risk.read",
    "report.export",
    "support.read",
    "support.manage",
    "ml.read",
    "ml.manage",
    "announcement.manage",
    "discussion.moderate",
]

# key -> (display name, default grant scope, capabilities)
SYSTEM_ROLES: dict[str, tuple[str, str, list[str]]] = {
    "student": ("Student", "self", STUDENT_CAPS),
    "instructor": (
        "Instructor",
        "section",
        [
            *_STAFF_READ,
            "assessment.create",
            "assessment.update",
            "assessment.publish",
            "submission.grade",
            "penalty.waive",
            "extension.approve",
            "deadline_swap.decide",
            "workload.read",
            "analytics.read",
            "risk.read",
            "report.export",
            "announcement.manage",
            "discussion.moderate",
            "board.manage",
            "enrollment.manage",
        ],
    ),
    # Upper bound for TAs; each TA grant can narrow it via granted_capabilities.
    "teaching_assistant": (
        "Teaching Assistant",
        "section",
        [
            *_STAFF_READ,
            "submission.grade",
            "workload.read",
            "discussion.moderate",
            "assessment.create",
            "assessment.update",
            "analytics.read",
            "board.manage",
            "announcement.manage",
        ],
    ),
    "coordinator": (
        "Course Coordinator",
        "program",
        [
            *_STAFF_READ,
            "extension.coordinate",
            "extension.approve",
            "workload.read",
            "analytics.read",
            "risk.read",
            "report.export",
            "deadline_swap.decide",
            "announcement.manage",
            "latepolicy.manage",
            "penalty.waive",
        ],
    ),
    "department_head": (
        "Department Head",
        "department",
        [
            "course.read",
            "assessment.read",
            "workload.read",
            "analytics.read",
            "report.export",
            "announcement.manage",
        ],
    ),
    "advisor": (
        "Academic Advisor",
        "institution",
        [
            "student.read_assigned",
            "risk.read",
            "intervention.manage",
            "extension.review",
            "timelog.read_assigned",
            "report.export_student",
        ],
    ),
    "parent": ("Parent / Guardian", "institution", ["guardian.read_linked", "report.export_student"]),
    "registrar": (
        "Registrar",
        "institution",
        ["exam.read", "exam.manage", "course.read", "term.archive", "term.manage"],
    ),
    "admin": ("System Administrator", "institution", _ADMIN_CAPS),
    "superadmin": ("Super Administrator", "institution", [*_ADMIN_CAPS, "admin.manage"]),
    "support": (
        "Support / Help Desk",
        "institution",
        [
            "support.read",
            "support.manage",
            "audit.read_minimal",
            "extension.review",
        ],
    ),
}
ROLE_LABELS = {key: name for key, (name, _, _) in SYSTEM_ROLES.items()}
# A user holding several roles is shown as the first match in this order.
ROLE_PRECEDENCE = [
    "superadmin",
    "admin",
    "registrar",
    "department_head",
    "coordinator",
    "instructor",
    "teaching_assistant",
    "advisor",
    "support",
    "parent",
    "student",
]
# Capabilities only administrators hold: whoever grants a role must hold every one it carries.
GOVERNANCE_CAPS = frozenset(
    set(SYSTEM_ROLES["superadmin"][2])
    - {c for k, (_, _, caps) in SYSTEM_ROLES.items() if k not in ADMIN_ROLES for c in caps}
)


# ============================================================
# FEATURE 02: ROLE-BASED ACCESS CONTROL - PRINCIPAL
# ============================================================


@dataclass(frozen=True)
class Grant:
    role_key: str
    caps: frozenset[str]
    scope_type: str
    scope_id: uuid.UUID | None


@dataclass
class Principal:
    """The signed-in user and every capability they hold, per scope."""

    user: User
    session_id: uuid.UUID | None
    grants: list[Grant]
    ip: str | None = None
    _scope_cache: dict[str, dict[str, set[uuid.UUID]]] = field(default_factory=dict)

    @property
    def id(self) -> uuid.UUID:
        return self.user.id

    @property
    def institution_id(self) -> uuid.UUID:
        return self.user.institution_id

    @property
    def role_keys(self) -> set[str]:
        return {g.role_key for g in self.grants}

    @property
    def caps(self) -> set[str]:
        return {c for g in self.grants for c in g.caps}

    def has(self, cap: str) -> bool:
        return any(cap in g.caps for g in self.grants)

    def has_self(self, cap: str) -> bool:
        return any(cap in g.caps and g.scope_type == "self" for g in self.grants)

    def scopes(self, cap: str) -> dict[str, set[uuid.UUID]]:
        if cap not in self._scope_cache:
            out: dict[str, set[uuid.UUID]] = defaultdict(set)
            for g in self.grants:
                if cap in g.caps and g.scope_id is not None:
                    out[g.scope_type].add(g.scope_id)
            self._scope_cache[cap] = out
        return self._scope_cache[cap]

    def require(self, cap: str) -> None:
        if not self.has(cap):
            raise PermissionDenied()

    def require_any(self, *caps: str) -> None:
        if not any(self.has(c) for c in caps):
            raise PermissionDenied()


def role_overrides(db: Session, institution_id: uuid.UUID) -> dict[str, dict[str, bool]]:
    """Per built-in role capability changes an administrator made for this institution."""
    rows = db.scalars(select(PermissionOverride).where(PermissionOverride.institution_id == institution_id))
    return {r.role_key: dict(r.overrides or {}) for r in rows}


def apply_overrides(caps: set[str], overrides: dict[str, bool] | None) -> set[str]:
    if not overrides:
        return caps
    added = {c for c, on in overrides.items() if on and c in CAPABILITIES}
    removed = {c for c, on in overrides.items() if not on}
    return (caps | added) - removed


def load_principal(db: Session, user: User, session_id: uuid.UUID | None, ip: str | None = None) -> Principal:
    rows = db.scalars(select(UserRole).where(UserRole.user_id == user.id)).all()
    overrides = role_overrides(db, user.institution_id) if rows else {}
    grants = []
    for ur in rows:
        caps = {c.capability for c in ur.role.capabilities}
        if ur.role.is_system:
            caps = apply_overrides(caps, overrides.get(ur.role.key))
        if ur.granted_capabilities is not None:
            caps &= set(ur.granted_capabilities)  # TA narrowing
        scope_id = ur.scope_id
        if ur.scope_type in ("institution", "self") and scope_id is None:
            scope_id = user.institution_id
        grants.append(Grant(ur.role.key, frozenset(caps), ur.scope_type, scope_id))
    return Principal(user=user, session_id=session_id, grants=grants, ip=ip)


def primary_role(p: Principal) -> str:
    keys = p.role_keys
    return next((k for k in ROLE_PRECEDENCE if k in keys), next(iter(sorted(keys)), "student"))


def check_caps_known(caps: list[str] | set[str]) -> None:
    unknown = sorted(set(caps) - set(CAPABILITIES))
    if unknown:
        raise ValidationFailed("Unknown capabilities: " + ", ".join(unknown), code="UNKNOWN_CAPABILITY")


def ensure_no_escalation(actor: Principal, caps: set[str], role_key: str | None = None) -> None:
    """Nobody hands out administrative capabilities they don't hold, and only super administrators
    (`admin.manage`) grant the administrator roles."""
    held = actor.caps
    if (role_key in ADMIN_ROLES or "admin.manage" in caps) and "admin.manage" not in held:
        raise PermissionDenied("Only a super administrator can give administrator access.", code="ESCALATION_DENIED")
    if (caps & GOVERNANCE_CAPS) - held:
        raise PermissionDenied(
            "You can't give administrative access you don't hold yourself.", code="ESCALATION_DENIED"
        )


# ============================================================
# FEATURE 02: ROLE-BASED ACCESS CONTROL - SCOPE CHECKS
# ============================================================


@dataclass(frozen=True)
class SectionCtx:
    section_id: uuid.UUID
    course_id: uuid.UUID
    department_id: uuid.UUID
    program_id: uuid.UUID | None
    institution_id: uuid.UUID


def section_ctx(db: Session, section_id: uuid.UUID) -> SectionCtx:
    row = db.execute(
        select(Section.id, Course.id, Course.department_id, Cohort.program_id, Course.institution_id)
        .join(Course, Section.course_id == Course.id)
        .outerjoin(Cohort, Section.cohort_id == Cohort.id)
        .where(Section.id == section_id)
    ).first()
    if row is None:
        raise NotFound()
    return SectionCtx(*row)


def can_on_section(p: Principal, cap: str, ctx: SectionCtx) -> bool:
    s = p.scopes(cap)
    return (
        ctx.institution_id in s.get("institution", set())
        or ctx.department_id in s.get("department", set())
        or (ctx.program_id is not None and ctx.program_id in s.get("program", set()))
        or ctx.section_id in s.get("section", set())
    )


def require_section(db: Session, p: Principal, cap: str, section_id: uuid.UUID) -> SectionCtx:
    ctx = section_ctx(db, section_id)
    if ctx.institution_id != p.institution_id or not can_on_section(p, cap, ctx):
        raise PermissionDenied()
    return ctx


def can_on_department(p: Principal, cap: str, department_id: uuid.UUID) -> bool:
    s = p.scopes(cap)
    return p.institution_id in s.get("institution", set()) or department_id in s.get("department", set())


def section_ids_stmt(p: Principal, cap: str) -> Select[tuple[uuid.UUID]]:
    """Section ids where `p` holds `cap`, as a subquery."""
    s = p.scopes(cap)
    conds = []
    if s.get("institution"):
        conds.append(Course.institution_id.in_(s["institution"]))
    if s.get("department"):
        conds.append(Course.department_id.in_(s["department"]))
    if s.get("program"):
        conds.append(Cohort.program_id.in_(s["program"]))
    if s.get("section"):
        conds.append(Section.id.in_(s["section"]))
    stmt = (
        select(Section.id)
        .join(Course, Section.course_id == Course.id)
        .outerjoin(Cohort, Section.cohort_id == Cohort.id)
    )
    return stmt.where(or_(*conds)) if conds else stmt.where(false())


def enrolled_section_ids_stmt(student_id: uuid.UUID) -> Select[tuple[uuid.UUID]]:
    return select(Enrollment.section_id).where(Enrollment.student_id == student_id, Enrollment.status == "active")


def readable_section_ids_stmt(p: Principal, staff_cap: str) -> Select[tuple[uuid.UUID]]:
    """Sections readable as staff (`staff_cap`) or as an enrolled student."""
    staff = section_ids_stmt(p, staff_cap)
    if p.has_self("self.read"):
        return staff.union(enrolled_section_ids_stmt(p.id))  # type: ignore[return-value]
    return staff


def is_enrolled(db: Session, student_id: uuid.UUID, section_id: uuid.UUID) -> bool:
    stmt = select(Enrollment.id).where(
        Enrollment.student_id == student_id, Enrollment.section_id == section_id, Enrollment.status == "active"
    )
    return db.scalar(stmt) is not None


def can_read_section(db: Session, p: Principal, ctx: SectionCtx, staff_cap: str) -> bool:
    if can_on_section(p, staff_cap, ctx):
        return True
    return p.has_self("self.read") and is_enrolled(db, p.id, ctx.section_id)


def ensure_writable(db: Session, section: Section) -> None:
    """Archived terms and courses are read-only."""
    course = db.get(Course, section.course_id)
    term = db.get(Term, course.term_id) if course else None
    if course is None or course.status == "archived" or (term is not None and term.status == "archived"):
        raise Conflict("This course's term is archived. Archived terms are read-only.", code="TERM_ARCHIVED")


# ============================================================
# FEATURE 02: ROLE-BASED ACCESS CONTROL - STUDENTS, ADVISORS, GUARDIANS
# ============================================================


def advisor_level(db: Session, p: Principal, student_id: uuid.UUID) -> str | None:
    """None unless `p` is the student's active advisor; else the student's chosen visibility
    ("aggregate" or "detail")."""
    if not p.has("student.read_assigned"):
        return None
    assigned = db.scalar(
        select(AdvisorAssignment.id).where(
            AdvisorAssignment.advisor_id == p.id,
            AdvisorAssignment.student_id == student_id,
            AdvisorAssignment.active.is_(True),
        )
    )
    if assigned is None:
        return None
    pref = db.get(UserPreferences, student_id)
    return pref.advisor_visibility if pref else "aggregate"


def guardian_fields(db: Session, p: Principal, student_id: uuid.UUID) -> set[str] | None:
    """Fields a guardian may see for this student, or None (no access). Requires an active, verified link,
    the student's consent when policy requires it, and stays within the institution's field ceiling."""
    if not p.has("guardian.read_linked"):
        return None
    link = db.scalar(
        select(GuardianLink).where(
            GuardianLink.guardian_id == p.id,
            GuardianLink.student_id == student_id,
            GuardianLink.status == "active",
            GuardianLink.verified_at.is_not(None),
            GuardianLink.revoked_at.is_(None),
        )
    )
    if link is None:
        return None
    if get_setting(db, p.institution_id, "guardian.require_student_consent") and link.student_consented_at is None:
        return None
    return set(link.permitted_fields) & set(get_setting(db, p.institution_id, "guardian.allowed_fields"))


def can_access_student(
    db: Session, p: Principal, student_id: uuid.UUID, staff_cap: str | None, *, detail: bool = True
) -> bool:
    """The student themself; staff holding `staff_cap` on one of the student's sections; or the assigned
    advisor (for detail, only when the student allows it)."""
    if p.id == student_id and p.has_self("self.read"):
        return True
    student = db.get(User, student_id)
    if student is None or student.institution_id != p.institution_id:
        return False
    if staff_cap is not None:
        in_scope = db.scalar(
            select(Enrollment.id)
            .where(
                Enrollment.student_id == student_id,
                Enrollment.status == "active",
                Enrollment.section_id.in_(section_ids_stmt(p, staff_cap)),
            )
            .limit(1)
        )
        if in_scope is not None:
            return True
    level = advisor_level(db, p, student_id)
    return level is not None and (level == "detail" or not detail)


def require_student(
    db: Session, p: Principal, student_id: uuid.UUID, staff_cap: str | None, *, detail: bool = True
) -> None:
    if not can_access_student(db, p, student_id, staff_cap, detail=detail):
        raise PermissionDenied()


def require_assigned(db: Session, p: Principal, student_id: uuid.UUID) -> tuple[User, str]:
    """The advisee and the advisor's visibility level. 404 (not 403) so existence isn't revealed."""
    level = advisor_level(db, p, student_id)
    student = db.get(User, student_id) if level else None
    if level is None or student is None or student.institution_id != p.institution_id:
        raise NotFound()
    return student, level


def _active_section_ids(db: Session, student_id: uuid.UUID) -> list[uuid.UUID]:
    return list(db.scalars(enrolled_section_ids_stmt(student_id)))


def can_view_student_risk(db: Session, p: Principal, student_id: uuid.UUID) -> bool:
    if p.has("ml.read") or advisor_level(db, p, student_id) is not None:
        return True
    return any(can_on_section(p, "risk.read", section_ctx(db, s)) for s in _active_section_ids(db, student_id))


def can_export_student(db: Session, p: Principal, student_id: uuid.UUID) -> bool:
    """One student's progress report: the advisor (student allows "detail"), a linked guardian, or staff
    holding `report.export` with submission access on one of the student's sections."""
    if p.has("report.export_student") and (
        advisor_level(db, p, student_id) == "detail" or guardian_fields(db, p, student_id)
    ):
        return True
    if p.has("report.export"):
        sections = _active_section_ids(db, student_id)
        return any(can_on_section(p, "submission.read", section_ctx(db, s)) for s in sections)
    return False


# ============================================================
# FEATURE 05 / 08 / 19 / 24: RESOURCE CHECKS
# ============================================================


def can_view_assessment(db: Session, p: Principal, a: Assessment) -> bool:
    """Staff with `assessment.read` in scope, or an enrolled student once it is published."""
    ctx = section_ctx(db, a.section_id)
    if ctx.institution_id != p.institution_id:
        return False
    if can_on_section(p, "assessment.read", ctx):
        return True
    published = a.state == "published" and a.canceled_at is None
    return p.has_self("self.read") and published and is_enrolled(db, p.id, a.section_id)


def require_assessment_staff(db: Session, p: Principal, a: Assessment, cap: str) -> SectionCtx:
    return require_section(db, p, cap, a.section_id)


def can_manage_late_policy(db: Session, p: Principal, a: Assessment) -> bool:
    ctx = section_ctx(db, a.section_id)
    if ctx.institution_id != p.institution_id:
        return False
    return can_on_section(p, "latepolicy.manage", ctx) or can_on_section(p, "assessment.update", ctx)


def can_review_extension(db: Session, p: Principal, req: ExtensionRequest) -> bool:
    """Advisors (assigned student's open request) and the help desk (disputed request) may add a recorded
    review. Neither decides - that needs `extension.approve`."""
    if not p.has("extension.review"):
        return False
    student = db.get(User, req.student_id)
    if student is None or student.institution_id != p.institution_id:
        return False
    if advisor_level(db, p, req.student_id) is not None:
        return req.status in ("requested", "pending_coordinator", "countered") or req.disputed
    return p.has("support.read") and req.disputed


def is_board_member(db: Session, board_id: uuid.UUID, user_id: uuid.UUID) -> bool:
    return db.get(BoardMember, (board_id, user_id)) is not None


def can_manage_board(db: Session, p: Principal, b: Board) -> bool:
    return is_board_member(db, b.id, p.id) or can_on_section(p, "board.manage", section_ctx(db, b.section_id))


def can_read_board(db: Session, p: Principal, b: Board) -> bool:
    return can_manage_board(db, p, b) or can_on_section(p, "course.read", section_ctx(db, b.section_id))


def can_download(db: Session, p: Principal, f: StoredFile) -> bool:
    """The owner, or staff who can read the submission or extension request the file belongs to."""
    if f.owner_id == p.id:
        return True
    sub = db.scalar(select(Submission).where(Submission.file_id == f.id))
    if sub is not None:
        a = db.get(Assessment, sub.assessment_id)
        return a is not None and can_on_section(p, "submission.read", section_ctx(db, a.section_id))
    ext = db.scalar(select(ExtensionRequest).where(cast(ExtensionRequest.file_ids, JSONB).contains([str(f.id)])))
    if ext is not None:
        a = db.get(Assessment, ext.assessment_id)
        return a is not None and can_on_section(p, "extension.read", section_ctx(db, a.section_id))
    return False


# ============================================================
# FEATURE 02 / 03: PERMISSION-DRIVEN UI FLAGS AND NAVIGATION
# ============================================================
# The web UI uses page-level keys (e.g. "grading.grade"). They are not a second permission system: each is
# derived from real capabilities, so the server stays the single authority. `grants` is what an
# administrator's override adds when switching a key on; switching it off removes every capability in `any`.

UI_PERMISSIONS: dict[str, dict[str, Any]] = {
    "dashboard.access": {"always": True},
    "notifications.access": {"always": True},
    "settings.access": {"always": True},
    "support.access": {"always": True},
    "courses.access": {"any": ["self.read", "course.read"], "grants": ["course.read"]},
    "calendar.access": {
        "any": ["self.read", "course.read", "exam.read", "guardian.read_linked"],
        "grants": ["course.read"],
    },
    "workload.access": {"any": ["self.read", "workload.read"], "grants": ["workload.read"]},
    "planner.access": {"any": ["studyplan.manage"], "grants": ["studyplan.manage"]},
    "analytics.access": {"any": ["analytics.read", "risk.read"], "grants": ["analytics.read"]},
    "assessments.access": {"any": ["self.read", "assessment.read"], "grants": ["assessment.read"]},
    "extensions.access": {"any": ["extension.request", "extension.read"], "grants": ["extension.read"]},
    "projects.access": {
        "any": ["self.read", "course.read", "student.read_assigned", "board.manage"],
        "grants": ["board.manage"],
    },
    "messages.access": {
        "any": ["self.read", "course.read", "student.read_assigned", "board.manage"],
        "grants": ["course.read"],
    },
    "announcements.access": {"any": ["self.read", "course.read", "announcement.manage"], "grants": ["course.read"]},
    "advisees.access": {"any": ["student.read_assigned"], "grants": ["student.read_assigned"]},
    "exams.access": {"any": ["exam.read"], "grants": ["exam.read"]},
    "terms.access": {"any": ["term.manage"], "grants": ["term.manage"]},
    "courses.manage": {"any": ["course.manage", "enrollment.manage"], "grants": ["enrollment.manage"]},
    "admins.manage": {"any": ["admin.manage"], "grants": ["admin.manage"]},
    "users.access": {"any": ["user.manage"], "grants": ["user.manage"]},
    "regkeys.access": {"any": ["user.manage"], "grants": ["user.manage"]},
    "roles.access": {"any": ["role.manage"], "grants": ["role.manage"]},
    "settings.manage": {"any": ["config.manage"], "grants": ["config.manage"]},
    "ml.access": {"any": ["ml.read"], "grants": ["ml.read"]},
    "audit.access": {"any": ["audit.read", "audit.read_minimal"], "grants": ["audit.read_minimal"]},
    "grading.grade": {"any": ["submission.grade"], "grants": ["submission.grade"]},
    "extensions.review": {"any": ["extension.approve", "extension.coordinate"], "grants": ["extension.approve"]},
    "exams.publish": {"any": ["exam.manage"], "grants": ["exam.manage"]},
    "report_export": {"any": ["report.export", "report.export_student"], "grants": ["report.export"]},
    "extensions.advise": {"any": ["extension.review"], "grants": ["extension.review"]},
    "latepolicy.manage": {"any": ["latepolicy.manage", "assessment.update"], "grants": ["latepolicy.manage"]},
    "timelogs.advisee": {"any": ["timelog.read_assigned"], "grants": ["timelog.read_assigned"]},
}

NAV_TREE: list[dict[str, Any]] = [
    {
        "title": "Overview",
        "items": [
            {
                "label": "Dashboard",
                "href": "/dashboard",
                "icon": "LayoutDashboard",
                "permission": "dashboard.access",
                "roleHome": True,
            },
            {"label": "Courses", "href": "/courses", "icon": "BookOpen", "permission": "courses.access"},
            {"label": "Calendar", "href": "/calendar", "icon": "CalendarDays", "permission": "calendar.access"},
            {"label": "Workload", "href": "/workload", "icon": "Gauge", "permission": "workload.access"},
            {"label": "Planner", "href": "/planner", "icon": "GanttChartSquare", "permission": "planner.access"},
            {"label": "Analytics", "href": "/analytics", "icon": "ChartColumnBig", "permission": "analytics.access"},
            {"label": "Reports", "href": "/reports", "icon": "FileBarChart", "permission": "report_export"},
            {
                "label": "Notifications",
                "href": "/notifications",
                "icon": "Bell",
                "permission": "notifications.access",
                "badge": "notifications",
            },
        ],
    },
    {
        "title": "Teaching & learning",
        "items": [
            {
                "label": "Assessments",
                "href": "/assessments",
                "icon": "ClipboardList",
                "permission": "assessments.access",
                "badge": "grading",
            },
            {"label": "Extensions", "href": "/extensions", "icon": "FileClock", "permission": "extensions.access"},
            {"label": "Project boards", "href": "/projects", "icon": "KanbanSquare", "permission": "projects.access"},
            {"label": "Groups", "href": "/projects", "icon": "Users", "permission": "projects.access"},
            {"label": "Messages", "href": "/messages", "icon": "Mail", "permission": "messages.access"},
            {"label": "Advisees", "href": "/advisees", "icon": "Users", "permission": "advisees.access"},
            {
                "label": "Announcements",
                "href": "/announcements",
                "icon": "Megaphone",
                "permission": "announcements.access",
            },
        ],
    },
    {
        "title": "Administration",
        "items": [
            {"label": "Examinations", "href": "/examinations", "icon": "FileSpreadsheet", "permission": "exams.access"},
            {"label": "Super admin", "href": "/super-admin", "icon": "Crown", "permission": "admins.manage"},
            {
                "label": "Course management",
                "href": "/course-management",
                "icon": "LibraryBig",
                "permission": "courses.manage",
            },
            {"label": "Terms & holidays", "href": "/terms", "icon": "CalendarRange", "permission": "terms.access"},
            {"label": "Users", "href": "/users", "icon": "Users", "permission": "users.access"},
            {
                "label": "Registration keys",
                "href": "/registration-keys",
                "icon": "KeyRound",
                "permission": "regkeys.access",
            },
            {
                "label": "Roles & permissions",
                "href": "/roles-permissions",
                "icon": "ShieldCheck",
                "permission": "roles.access",
            },
            {
                "label": "System settings",
                "href": "/settings?tab=system",
                "icon": "Settings",
                "permission": "settings.manage",
            },
            {"label": "ML models", "href": "/ml-models", "icon": "BrainCircuit", "permission": "ml.access"},
            {"label": "Audit log", "href": "/audit-log", "icon": "ScrollText", "permission": "audit.access"},
            {
                "label": "Support",
                "href": "/support",
                "icon": "LifeBuoy",
                "permission": "support.access",
                "badge": "tickets",
            },
        ],
    },
]

ROLE_HOME = {
    "student": "/dashboard",
    "instructor": "/instructor",
    "teaching_assistant": "/teaching-assistant",
    "coordinator": "/coordinator",
    "department_head": "/department-head",
    "advisor": "/advisor",
    "parent": "/parent",
    "registrar": "/registrar",
    "admin": "/admin",
    "superadmin": "/super-admin",
    "support": "/support",
}


def ui_flags_for_caps(caps: set[str]) -> dict[str, bool]:
    return {k: bool(d.get("always")) or bool(caps & set(d.get("any", []))) for k, d in UI_PERMISSIONS.items()}


def ui_flags(p: Principal) -> dict[str, bool]:
    return ui_flags_for_caps(p.caps)


def nav_for(p: Principal) -> list[dict[str, Any]]:
    """The sidebar, derived from capabilities (never hard-coded per role)."""
    flags = ui_flags(p)
    home = ROLE_HOME.get(primary_role(p), "/dashboard")
    groups = []
    for group in NAV_TREE:
        items = []
        for item in group["items"]:
            if not flags.get(item["permission"]):
                continue
            entry = {k: v for k, v in item.items() if k != "roleHome"}
            if item.get("roleHome"):
                entry["href"] = home
            items.append(entry)
        if items:
            groups.append({"title": group["title"], "items": items})
    return groups
