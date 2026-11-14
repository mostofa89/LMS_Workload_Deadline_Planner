"""Authorization: capability catalogue and built-in roles, scoped RBAC (Principal), FastAPI auth dependencies.

Sections are ordered by feature: SHARED first, then F1 … F25, then the extra features (F26–F31, ML).
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from fastapi import Depends, Request
from sqlalchemy import Select, false, or_, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.models import (
    AdvisorAssignment,
    AuthSession,
    Cohort,
    Course,
    Enrollment,
    GuardianLink,
    Section,
    User,
    UserPreferences,
    UserRole,
)
from app.security import decode_jwt
from app.utils import NotAuthenticated, NotFound, PermissionDenied, user_id_ctx, utcnow

# ==================================================================================================
# SHARED — used by several features (routers, helpers, settings and base classes)
# ==================================================================================================


STUDENT_CAPS = [
    "self.read",
    "submission.create",
    "extension.request",
    "studyplan.manage",
    "timelog.manage",
    "deadline_swap.request",
]


STAFF_READ = ["course.read", "assessment.read", "submission.read", "extension.read"]


SYSTEM_ROLES: dict[str, dict[str, object]] = {
    "student": {
        "name": "Student",
        "scope": "self",
        "caps": STUDENT_CAPS,
    },
    "instructor": {
        "name": "Instructor",
        "scope": "section",
        "caps": [
            *STAFF_READ,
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
    },
    "teaching_assistant": {
        "name": "Teaching Assistant",
        "scope": "section",
        # Upper bound; each TA grant can narrow this via granted_capabilities.
        "caps": [
            *STAFF_READ,
            "submission.grade",
            "workload.read",
            "discussion.moderate",
            "assessment.create",
            "assessment.update",
            "analytics.read",  # F21: TAs see submission/progress analytics for their sections
            "board.manage",  # F19: TAs assign, update and monitor group project tasks
            "announcement.manage",  # F20: TAs are course staff and may publish section announcements
        ],
    },
    "coordinator": {
        "name": "Course Coordinator",
        "scope": "program",
        "caps": [
            *STAFF_READ,
            "extension.coordinate",
            "extension.approve",
            "workload.read",
            "analytics.read",
            "risk.read",
            "report.export",
            "deadline_swap.decide",
            "announcement.manage",
            "latepolicy.manage",  # F8: coordinators configure late-submission rules
            "penalty.waive",  # F8: and may waive a late penalty (reason required, audited)
        ],
    },
    "department_head": {
        "name": "Department Head",
        "scope": "department",
        "caps": [
            "course.read",
            "assessment.read",
            "workload.read",
            "analytics.read",
            "report.export",
            "announcement.manage",
        ],
    },
    "advisor": {
        "name": "Academic Advisor",
        "scope": "institution",
        "caps": [
            "student.read_assigned",
            "risk.read",
            "intervention.manage",
            "extension.review",  # F7: record a review on an advisee's extension request
            "timelog.read_assigned",  # F16: advisee time logs vs estimates (consent-checked)
            "report.export_student",  # F23: advisee progress report
        ],
    },
    "parent": {
        "name": "Parent / Guardian",
        "scope": "institution",
        "caps": [
            "guardian.read_linked",
            "report.export_student",  # F23: progress report for a linked student (permitted fields only)
        ],
    },
    "registrar": {
        "name": "Registrar",
        "scope": "institution",
        "caps": ["exam.read", "exam.manage", "course.read", "term.archive", "term.manage"],
    },
    "admin": {
        "name": "System Administrator",
        "scope": "institution",
        "caps": [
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
            "announcement.manage",  # F20: institution-wide announcements
            "discussion.moderate",  # F20: moderate discussion threads
        ],
    },
    "superadmin": {
        "name": "Super Administrator",
        "scope": "institution",
        # Everything an administrator can do, plus managing administrators themselves.
        "caps": ["admin.manage"],  # completed below from the admin role
    },
    "support": {
        "name": "Support / Help Desk",
        "scope": "institution",
        # Disputes are exposed through a dedicated, redacted endpoint.
        "caps": ["support.read", "support.manage", "audit.read_minimal", "extension.review"],  # F7: review disputes
    },
}


SYSTEM_ROLES["superadmin"]["caps"] = [*SYSTEM_ROLES["admin"]["caps"], "admin.manage"]  # type: ignore[misc]


# Display labels for role keys (as used by the web UI).
ROLE_LABELS: dict[str, str] = {k: str(v["name"]) for k, v in SYSTEM_ROLES.items()}


# When a user holds several roles, the one shown as their "role" is the first match in this order.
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


SCOPE_TYPES = ("institution", "department", "program", "section", "self")


def guardian_fields(db: Session, p: Principal, student_id: uuid.UUID) -> set[str] | None:
    """Fields a guardian may see for this student, or None (no access).
    Requires an active, verified link (and consent when policy requires)."""
    from app.controllers.controllers import get_setting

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
    if get_setting(db, p.institution_id, "guardian.require_student_consent") and (link.student_consented_at is None):
        return None
    ceiling = set(get_setting(db, p.institution_id, "guardian.allowed_fields"))
    return set(link.permitted_fields) & ceiling


# Request dependencies: authenticated principal, capability guard, client IP.
def client_ip(request: Request) -> str | None:
    # Behind a trusted reverse proxy, uvicorn --proxy-headers sets client.host.
    return request.client.host if request.client else None


def get_principal(request: Request, db: Session = Depends(get_db)) -> Principal:
    # Request-scoped caches (settings, course policies) start empty each request.
    for k in ("settings_cache", "course_policy_cache"):
        db.info.pop(k, None)
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        raise NotAuthenticated()
    claims = decode_jwt(auth[7:].strip(), "access")
    if claims is None:
        raise NotAuthenticated()
    try:
        user_id = uuid.UUID(claims["sub"])
        sid = uuid.UUID(claims["sid"])
    except (KeyError, ValueError) as exc:
        raise NotAuthenticated() from exc
    # Session check on every request => revocation takes effect immediately,
    # not only when the 15-minute access token expires.
    sess = db.get(AuthSession, sid)
    now = utcnow()
    if sess is None or sess.user_id != user_id or sess.revoked_at is not None or sess.expires_at <= now:
        raise NotAuthenticated()
    user = db.get(User, user_id)
    if user is None or user.status != "active":
        raise NotAuthenticated()
    if sess.last_seen_at is None or now - sess.last_seen_at > timedelta(minutes=5):
        sess.last_seen_at = now
        db.commit()
    user_id_ctx.set(str(user.id))
    return load_principal(db, user, sid, client_ip(request))


# The web UI works with 28 page-level keys (e.g. "grading.grade"). They are NOT a second permission
# system: each key is derived from the real capabilities above, so the server stays the single
# authority and a change to a grant changes the UI on the next request. `grants` is the capability
# set a per-role override adds when an administrator switches the key on; switching it off removes
# every capability in `any`.
UI_PERMISSIONS: dict[str, dict[str, Any]] = {
    "dashboard.access": {"always": True},
    "notifications.access": {"always": True},
    "settings.access": {"always": True},
    "support.access": {"always": True},
    "courses.access": {"any": ["self.read", "course.read"], "grants": ["course.read"]},
    # F6: guardians see the linked student's calendar (only when the student shares deadlines).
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
    "announcements.access": {
        "any": ["self.read", "course.read", "announcement.manage"],
        "grants": ["course.read"],
    },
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
    # F7: advisors / help desk add a recorded review to an extension request.
    "extensions.advise": {"any": ["extension.review"], "grants": ["extension.review"]},
    # F8: configure late policies (instructors/TAs through assessment edit, coordinators directly).
    "latepolicy.manage": {"any": ["latepolicy.manage", "assessment.update"], "grants": ["latepolicy.manage"]},
    # F16: advisors read an advisee's time logs vs estimates.
    "timelogs.advisee": {"any": ["timelog.read_assigned"], "grants": ["timelog.read_assigned"]},
}


UI_PERMISSION_KEYS = list(UI_PERMISSIONS)


# ==================================================================================================
# F2 / FR-02 — Role-Based Access Control
# ==================================================================================================


# Capability catalog and system role definitions (roles x capabilities).
#
# The data scope a capability applies to comes from the UserRole grant
# (institution | department | program | section | self). See
# docs/roles-permissions-matrix.md, generated from this file by
# `python -m app.controllers.permissions`.
CAPABILITIES: dict[str, str] = {
    # Own data (student)
    "self.read": "Read own courses, assessments, submissions, plans, time logs",
    "submission.create": "Submit own work",
    "extension.request": "Request an extension for own assessment",
    "studyplan.manage": "Manage own study plan",
    "timelog.manage": "Manage own time logs",
    "deadline_swap.request": "Request a deadline change",
    # Courses & assessments
    "course.read": "Read courses, sections and rosters in scope",
    "course.manage": "Create and edit courses and sections",
    "enrollment.manage": "Enroll and drop students, import rosters",
    "term.archive": "Archive a term",
    "assessment.read": "Read assessments in scope",
    "assessment.create": "Create assessments",
    "assessment.update": "Edit and reschedule assessments",
    "assessment.publish": "Publish assessments",
    "submission.read": "Read submissions in scope",
    "submission.grade": "Grade submissions",
    "penalty.waive": "Waive late penalties (reason required)",
    # F8: configure the late-submission policy of an assessment without editing the assessment itself.
    "latepolicy.manage": "Configure late-submission policies on assessments in scope",
    # Extensions
    "extension.read": "Read extension requests in scope",
    "extension.approve": "Approve, reject or counter extension requests",
    "extension.coordinate": "Final approval for long extensions",
    # F7: advisors (assigned students) and help desk (disputed requests) add a recorded review; they never decide.
    "extension.review": "Add a recorded review or recommendation to an extension request",
    "deadline_swap.decide": "Decide deadline change requests",
    # Workload & analytics
    "workload.read": "Read aggregated workload in scope",
    "analytics.read": "Read analytics in scope",
    "risk.read": "Read early-warning indicators in scope",
    "report.export": "Export reports",
    # F23: one student's progress report, limited to advisees (advisor) or linked students (guardian).
    "report.export_student": "Export a progress report for an assigned or linked student",
    "student.read_assigned": "Read assigned students (advisor)",
    # F16: advisors compare an advisee's logged time with their estimates (student consent required).
    "timelog.read_assigned": "Read time logs of assigned students (advisor, with consent)",
    "guardian.read_linked": "Read verified linked students (guardian)",
    # Registrar
    "exam.read": "Read exam calendars",
    "exam.manage": "Manage exam scheduling and publish the exam timetable",
    "term.manage": "Create and edit academic terms and holidays",
    # Collaboration
    "announcement.manage": "Create announcements",
    "discussion.moderate": "Moderate discussions",
    "board.manage": "Create group boards",
    # Support
    "support.read": "Search users and read support-relevant data",
    "audit.read_minimal": "Read minimal audit and dispute detail",
    "support.manage": "Work support tickets (assign, comment, change status)",
    # Advising
    "intervention.manage": "Record and update interventions for assigned students",
    # Machine learning
    "ml.read": "Read ML model versions, metrics and drift",
    "ml.manage": "Train, activate and retire ML model versions",
    "admin.manage": "Grant or revoke administrator roles and change administrator permissions",
    # Administration
    "audit.read": "Read the full audit log",
    "config.manage": "Change system configuration",
    "role.manage": "Manage roles and grants",
    "user.manage": "Create and manage users, guardian links, advisor assignments",
    "mfa.reset": "Reset another user's second factor",
    "integration.manage": "Configure integrations",
}


# Capabilities that may never be granted to custom roles at "self" scope.
STAFF_ONLY = set(CAPABILITIES) - set(STUDENT_CAPS)


def render_matrix_markdown() -> str:
    roles = list(SYSTEM_ROLES)
    header = "| Capability | " + " | ".join(str(SYSTEM_ROLES[r]["name"]) for r in roles) + " |"
    sep = "|---|" + "---|" * len(roles)
    lines = [header, sep]
    for cap, desc in CAPABILITIES.items():
        cells = ["Yes" if cap in SYSTEM_ROLES[r]["caps"] else "" for r in roles]  # type: ignore[operator]
        lines.append(f"| `{cap}` ({desc}) | " + " | ".join(cells) + " |")
    scopes = "\n".join(
        f"- **{SYSTEM_ROLES[r]['name']}**: default grant scope `{SYSTEM_ROLES[r]['scope']}`" for r in roles
    )
    return "\n".join(lines) + "\n\n### Default data scope per role\n\n" + scopes + "\n"


# Server-side authorization: capability x data scope.
#
# Every protected action calls one of these checks. List and aggregate queries
# use the `*_stmt` helpers so scope is applied inside SQL (never post-filtered
# in Python after loading unscoped data).


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
@dataclass(frozen=True)
class Grant:
    role_key: str
    caps: frozenset[str]
    scope_type: str
    scope_id: uuid.UUID | None


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
@dataclass
class Principal:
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


def role_overrides(db: Session, institution_id: uuid.UUID) -> dict[str, dict[str, bool]]:
    """Per-role capability overrides an administrator set for this institution (built-in roles only)."""
    from app.models.models import PermissionOverride

    return {
        r.role_key: dict(r.overrides or {})
        for r in db.scalars(select(PermissionOverride).where(PermissionOverride.institution_id == institution_id))
    }


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
def apply_overrides(caps: set[str], overrides: dict[str, bool] | None) -> set[str]:
    if not overrides:
        return caps
    return (caps | {c for c, on in overrides.items() if on and c in CAPABILITIES}) - {
        c for c, on in overrides.items() if not on
    }


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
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


@dataclass(frozen=True)
class SectionCtx:
    section_id: uuid.UUID
    course_id: uuid.UUID
    department_id: uuid.UUID
    program_id: uuid.UUID | None
    institution_id: uuid.UUID


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def can_on_section(p: Principal, cap: str, ctx: SectionCtx) -> bool:
    s = p.scopes(cap)
    return (
        ctx.institution_id in s.get("institution", set())
        or ctx.department_id in s.get("department", set())
        or (ctx.program_id is not None and ctx.program_id in s.get("program", set()))
        or ctx.section_id in s.get("section", set())
    )


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def require_section(db: Session, p: Principal, cap: str, section_id: uuid.UUID) -> SectionCtx:
    ctx = section_ctx(db, section_id)
    if ctx.institution_id != p.institution_id or not can_on_section(p, cap, ctx):
        raise PermissionDenied()
    return ctx


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def section_ids_stmt(p: Principal, cap: str) -> Select[tuple[uuid.UUID]]:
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


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def readable_section_ids_stmt(p: Principal, staff_cap: str) -> Select[tuple[uuid.UUID]]:
    staff = section_ids_stmt(p, staff_cap)
    if p.has_self("self.read"):
        return staff.union(enrolled_section_ids_stmt(p.id))  # type: ignore[return-value]
    return staff


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
def can_access_student(
    db: Session, p: Principal, student_id: uuid.UUID, staff_cap: str | None, *, detail: bool = True
) -> bool:
    """Self, staff with `staff_cap` on a section the student is enrolled in
    (pass None to exclude the staff path), or an assigned advisor (detail
    only if the student allows it)."""
    if p.id == student_id and p.has_self("self.read"):
        return True
    student = db.get(User, student_id)
    if student is None or student.institution_id != p.institution_id:
        return False
    in_scope = (
        None
        if staff_cap is None
        else db.scalar(
            select(Enrollment.id)
            .where(
                Enrollment.student_id == student_id,
                Enrollment.status == "active",
                Enrollment.section_id.in_(section_ids_stmt(p, staff_cap)),
            )
            .limit(1)
        )
    )
    if in_scope is not None:
        return True
    level = advisor_level(db, p, student_id)
    if level is not None:
        return level == "detail" or not detail
    return False


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
def require_student(
    db: Session, p: Principal, student_id: uuid.UUID, staff_cap: str | None, *, detail: bool = True
) -> None:
    if not can_access_student(db, p, student_id, staff_cap, detail=detail):
        raise PermissionDenied()


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
def require(cap: str) -> Callable[[Principal], Principal]:
    """Coarse gate: the principal holds `cap` in *some* scope. Endpoints then
    apply the resource-specific scope check."""

    def dep(p: Principal = Depends(get_principal)) -> Principal:
        p.require(cap)
        return p

    return dep


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
def require_any(*caps: str) -> Callable[[Principal], Principal]:
    """Coarse gate: the principal holds at least one of `caps` in some scope (F23 report export accepts
    `report.export` or `report.export_student`). Endpoints still apply resource-specific checks."""

    def dep(p: Principal = Depends(get_principal)) -> Principal:
        if not any(p.has(c) for c in caps):
            raise PermissionDenied()
        return p

    return dep


if __name__ == "__main__":
    print(render_matrix_markdown())


def ui_flags_for_caps(caps: set[str]) -> dict[str, bool]:
    return {k: bool(d.get("always")) or bool(caps & set(d.get("any", []))) for k, d in UI_PERMISSIONS.items()}


# ==================================================================================================
# F3 / FR-03 — Profile and Notification Preferences
# ==================================================================================================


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
            # F23: report export (staff reports, or one advisee / linked student's progress report).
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


def caps_held(p: Principal) -> set[str]:
    return {c for g in p.grants for c in g.caps}


def ui_flags(p: Principal) -> dict[str, bool]:
    return ui_flags_for_caps(caps_held(p))


def primary_role(p: Principal) -> str:
    keys = p.role_keys
    for k in ROLE_PRECEDENCE:
        if k in keys:
            return k
    return next(iter(sorted(keys)), "student")


def nav_for(p: Principal) -> list[dict[str, Any]]:
    """The permission-driven sidebar: derived from capabilities, never hard-coded per role."""
    flags = ui_flags(p)
    home = ROLE_HOME.get(primary_role(p), "/dashboard")
    groups = []
    for group in NAV_TREE:
        items = []
        for item in group["items"]:
            if not flags.get(item["permission"]):
                continue
            it = {k: v for k, v in item.items() if k != "roleHome"}
            if item.get("roleHome"):
                it["href"] = home
            items.append(it)
        if items:
            groups.append({"title": group["title"], "items": items})
    return groups


# ==================================================================================================
# F4 / FR-04 — Course and Section Management
# ==================================================================================================


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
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


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def is_enrolled(db: Session, student_id: uuid.UUID, section_id: uuid.UUID) -> bool:
    return (
        db.scalar(
            select(Enrollment.id).where(
                Enrollment.student_id == student_id,
                Enrollment.section_id == section_id,
                Enrollment.status == "active",
            )
        )
        is not None
    )


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def can_read_section(db: Session, p: Principal, ctx: SectionCtx, staff_cap: str) -> bool:
    """Staff via scoped capability, or a student enrolled in the section."""
    if can_on_section(p, staff_cap, ctx):
        return True
    return p.has_self("self.read") and is_enrolled(db, p.id, ctx.section_id)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def enrolled_section_ids_stmt(student_id: uuid.UUID) -> Select[tuple[uuid.UUID]]:
    return select(Enrollment.section_id).where(Enrollment.student_id == student_id, Enrollment.status == "active")


def can_on_department(p: Principal, cap: str, department_id: uuid.UUID) -> bool:
    s = p.scopes(cap)
    return p.institution_id in s.get("institution", set()) or department_id in s.get("department", set())


# ==================================================================================================
# EXTRA FEATURES — implemented in the code but outside the agreed F1–F25 list
# ==================================================================================================


# ==================================================================================================
# F29 / FR-29 — Advising and Interventions   [extra feature, outside F1–F25]
# ==================================================================================================


# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
def advisor_level(db: Session, p: Principal, student_id: uuid.UUID) -> str | None:
    """None if not an active assigned advisor, else 'aggregate' or 'detail'
    according to the student's own privacy setting."""
    if not p.has("student.read_assigned"):
        return None
    ok = db.scalar(
        select(AdvisorAssignment.id).where(
            AdvisorAssignment.advisor_id == p.id,
            AdvisorAssignment.student_id == student_id,
            AdvisorAssignment.active.is_(True),
        )
    )
    if ok is None:
        return None
    pref = db.get(UserPreferences, student_id)
    return pref.advisor_visibility if pref else "aggregate"
