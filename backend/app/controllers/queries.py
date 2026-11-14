"""Shared read-only database access: list/lookup queries, SQL statement builders and fetch-or-404 getters."""

from __future__ import annotations

import uuid
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import Select, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.config import get_settings
from app.controllers.constants import ADMIN_ROLES
from app.controllers.controllers import get_setting
from app.controllers.data_types import Filters
from app.controllers.formatting import (
    _iso,
    initials_of,
    is_major,
    normalize_email,
)
from app.controllers.permissions import (
    ROLE_LABELS,
    ROLE_PRECEDENCE,
    SYSTEM_ROLES,
    Principal,
    apply_overrides,
    can_manage,
    can_on_department,
    can_on_section,
    can_read,
    can_read_section,
    can_view,
    guardian_fields,
    is_agent,
    primary_role,
    readable_section_ids_stmt,
    require_staff,
    section_ctx,
    section_ids_stmt,
)
from app.controllers.workload_math import WorkItem
from app.models.models import (
    AdvisorAssignment,
    AdvisorIntervention,
    Assessment,
    AttendanceRecord,
    AuditEvent,
    AuthSession,
    Board,
    BoardMember,
    CalendarConnection,
    Card,
    CardActivity,
    CardComment,
    Cohort,
    ConversationMember,
    Course,
    DeadlineChangeRequest,
    Department,
    DiscussionThread,
    DueDateOverride,
    EffortLog,
    Enrollment,
    ExtensionRequest,
    Grade,
    GuardianInvite,
    GuardianLink,
    Holiday,
    Institution,
    InstructorAssignment,
    JobRun,
    MfaFactor,
    MLPrediction,
    ModelVersion,
    Notification,
    NotificationDelivery,
    PermissionOverride,
    Program,
    RecoveryCode,
    RefreshToken,
    RegistrationKey,
    ReportExport,
    ReportSchedule,
    Role,
    Section,
    StudentEstimate,
    StudentRiskScore,
    StudyBlock,
    StudyPlan,
    Submission,
    SupportTicket,
    Term,
    TimeEntry,
    User,
    UserPreferences,
    UserRole,
)
from app.security import (
    token_digest,
)
from app.utils import (
    NotFound,
    PermissionDenied,
    escape_like,
    utcnow,
    zone,
)

# ==================================================================================================
# SHARED — used by several features
# ==================================================================================================


def confirmed_factors(db: Session, user_id: uuid.UUID) -> list[MfaFactor]:
    return list(db.scalars(select(MfaFactor).where(MfaFactor.user_id == user_id, MfaFactor.confirmed_at.is_not(None))))


def current_term(db: Session, institution_id: uuid.UUID) -> Term | None:
    """The active term containing today; else the next upcoming; else the latest."""
    today = utcnow().date()
    terms = list(db.scalars(select(Term).where(Term.institution_id == institution_id, Term.status == "active")))
    inside = [t for t in terms if t.start_date <= today <= t.end_date]
    if inside:
        return min(inside, key=lambda t: t.end_date)
    upcoming = [t for t in terms if t.start_date > today]
    if upcoming:
        return min(upcoming, key=lambda t: t.start_date)
    if not terms:
        return None
    return max(terms, key=lambda t: t.end_date)


def get(db: Session, assessment_id: uuid.UUID) -> Assessment:
    a = db.get(Assessment, assessment_id)
    if a is None:
        raise NotFound()
    return a


def _min_n(db: Session, p: Principal) -> int:
    return int(get_setting(db, p.institution_id, "analytics.min_cohort_size"))


def _students_in(db: Session, section_ids: list[uuid.UUID]) -> set[uuid.UUID]:
    if not section_ids:
        return set()
    return set(
        db.scalars(
            select(Enrollment.student_id).where(Enrollment.section_id.in_(section_ids), Enrollment.status == "active")
        )
    )


def ui_linked_student(db: Session, u: User) -> User | None:
    sid = db.scalar(
        select(GuardianLink.student_id).where(GuardianLink.guardian_id == u.id, GuardianLink.status == "active")
    )
    return db.get(User, sid) if sid else None


# ==================================================================================================
# F1 / FR-01 — User Authentication
# ==================================================================================================


def session_for_refresh_token(db: Session, raw: str) -> AuthSession | None:
    rt = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == token_digest(raw)))
    return db.get(AuthSession, rt.session_id) if rt else None


def active_sessions(db: Session, p: Principal) -> list[AuthSession]:
    """The caller's own live sessions, most recently used first."""
    return list(
        db.scalars(
            select(AuthSession)
            .where(AuthSession.user_id == p.id, AuthSession.revoked_at.is_(None), AuthSession.expires_at > func.now())
            .order_by(AuthSession.last_seen_at.desc())
        )
    )


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
def mfa_status(db: Session, p: Principal) -> dict[str, Any]:
    """Which second factors the caller has, whether their role requires one, and what is available."""

    s = get_settings()
    kinds = {f.kind for f in confirmed_factors(db, p.id)}
    remaining = (
        db.scalar(
            select(func.count())
            .select_from(RecoveryCode)
            .where(RecoveryCode.user_id == p.id, RecoveryCode.used_at.is_(None))
        )
        or 0
    )
    return {
        "totp_enabled": "totp" in kinds,
        "required_for_role": mfa_required_for(db, p.user),
        "recovery_codes_remaining": remaining,
        "email_otp_available": s.mfa_email_otp_enabled,
        "sms_otp_available": s.mfa_sms_otp_enabled and bool(p.user.phone),
    }


# ==================================================================================================
# F2 / FR-02 — Role-Based Access Control
# ==================================================================================================


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
def get_role(db: Session, institution_id: uuid.UUID, key: str) -> Role:
    role = db.scalar(
        select(Role).where(Role.key == key, (Role.institution_id == institution_id) | Role.institution_id.is_(None))
    )
    if role is None:
        raise NotFound(f"There's no role called '{key}'.")
    return role


def _role_caps(db: Session, institution_id: uuid.UUID, role_key: str) -> tuple[set[str], dict[str, bool]]:
    base = set(SYSTEM_ROLES[role_key]["caps"])
    row = db.get(PermissionOverride, (institution_id, role_key))
    ov = dict(row.overrides) if row else {}
    return apply_overrides(base, ov), ov


def users_stmt(p: Principal, q: str | None) -> Any:
    """Users in the caller's institution for user managers and the helpdesk, optionally searched."""
    if not (p.has("user.manage") or p.has("support.read")):
        raise PermissionDenied()
    stmt = select(User).where(User.institution_id == p.institution_id)
    if q:
        term = f"%{escape_like(q)}%"
        stmt = stmt.where(or_(User.email.ilike(term, escape="\\"), User.full_name.ilike(term, escape="\\")))
    return stmt


def visible_roles(db: Session, p: Principal) -> list[Role]:
    """Built-in and this institution's custom roles, for role managers and the helpdesk."""
    if not (p.has("role.manage") or p.has("support.read")):
        raise PermissionDenied()
    return list(
        db.scalars(
            select(Role)
            .where(or_(Role.institution_id.is_(None), Role.institution_id == p.institution_id))
            .order_by(Role.name)
        )
    )


def _privileged_grants(db: Session, institution_id: uuid.UUID) -> list[tuple[UserRole, User, Role]]:
    return [
        (ur, u, r)
        for ur, u, r in db.execute(
            select(UserRole, User, Role)
            .join(User, User.id == UserRole.user_id)
            .join(Role, Role.id == UserRole.role_id)
            .where(User.institution_id == institution_id, Role.key.in_(tuple(ADMIN_ROLES)))
            .order_by(Role.key.desc(), User.full_name)
        ).all()
    ]


# ==================================================================================================
# F4 / FR-04 — Course and Section Management
# ==================================================================================================


def is_student(db: Session, user_id: uuid.UUID) -> bool:
    return (
        db.scalar(select(UserRole.id).join(Role).where(UserRole.user_id == user_id, Role.key == "student")) is not None
    )


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def _assessments_course(db: Session, a: Assessment) -> Course:
    s = db.get(Section, a.section_id)
    assert s is not None
    c = db.get(Course, s.course_id)
    assert c is not None
    return c


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def user_in_institution_by_email(db: Session, p: Principal, email: str) -> User:
    u = db.scalar(select(User).where(User.institution_id == p.institution_id, User.email == normalize_email(email)))
    if u is None:
        raise NotFound("There's no account with that email address in your institution.")
    return u


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def section_students(db: Session, section_id: uuid.UUID) -> set[uuid.UUID]:
    return set(
        db.scalars(
            select(Enrollment.student_id).where(Enrollment.section_id == section_id, Enrollment.status == "active")
        )
    )


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def _section_labels(db: Session, ids: list[uuid.UUID]) -> dict[uuid.UUID, dict[str, Any]]:
    if not ids:
        return {}
    rows = db.execute(
        select(Section.id, Section.code, Course.id, Course.code, Course.title)
        .join(Course, Course.id == Section.course_id)
        .where(Section.id.in_(ids))
    )
    return {
        sid: {"section_id": sid, "section_code": sc, "course_id": cid, "course_code": cc, "course_title": ct}
        for sid, sc, cid, cc, ct in rows
    }


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def _instructor_sections(db: Session, p: Principal) -> list[uuid.UUID]:
    return list(db.scalars(select(InstructorAssignment.section_id).where(InstructorAssignment.instructor_id == p.id)))


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
def _extensions_course(db: Session, a: Assessment) -> Course:
    s = db.get(Section, a.section_id)
    c = db.get(Course, s.course_id) if s else None
    assert c is not None
    return c


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
# Feature F18 / FR-18 — Escalation Alerts (Owner: Member 4)
def _section_staff(db: Session, section_id: uuid.UUID, role_key: str) -> list[User]:
    return list(
        db.scalars(
            select(User)
            .join(UserRole, UserRole.user_id == User.id)
            .join(Role, Role.id == UserRole.role_id)
            .where(Role.key == role_key, UserRole.scope_type == "section", UserRole.scope_id == section_id)
        )
    )


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def _visible_sections(db: Session, p: Principal) -> tuple[set[Any], bool]:
    staff = set(db.scalars(section_ids_stmt(p, "course.read")))
    mine = set(
        db.scalars(select(Enrollment.section_id).where(Enrollment.student_id == p.id, Enrollment.status == "active"))
    )
    return staff | mine, bool(staff)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def _section_or_404(db: Session, p: Principal, section_id: uuid.UUID, cap: str = "course.read") -> Section:
    sec = db.get(Section, section_id)
    if sec is None or sec.course.institution_id != p.institution_id:
        raise NotFound()
    if sec.id not in set(db.scalars(readable_section_ids_stmt(p, cap))):
        raise PermissionDenied()
    return sec


def _instructor_of(db: Session, section_id: uuid.UUID) -> User | None:
    uid = db.scalar(
        select(InstructorAssignment.instructor_id)
        .where(InstructorAssignment.section_id == section_id)
        .order_by(InstructorAssignment.is_primary.desc())
    )
    return db.get(User, uid) if uid else None


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def _coordinator_sections(db: Session, p: Principal) -> list[uuid.UUID]:
    secs = list(db.scalars(section_ids_stmt(p, "workload.read")))
    if not secs:
        raise PermissionDenied()
    return secs


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def readable_sections(db: Session, p: Principal, include_archived: bool = False) -> list[Section]:
    """Sections the caller can read: enrolled (student) or in staff scope."""

    stmt = select(Section).join(Course).where(Section.id.in_(readable_section_ids_stmt(p, "course.read")))
    if not include_archived:
        stmt = stmt.where(Course.status == "active")
    return list(db.scalars(stmt.order_by(Course.code, Section.code).limit(500)))


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def section_roster(db: Session, p: Principal, section_id: uuid.UUID) -> list[tuple[Enrollment, User]]:
    """Student-level roster: teaching staff (submission.read) or enrollment managers only. Department heads
    see aggregates, not rosters."""
    ctx = section_ctx(db, section_id)
    if ctx.institution_id != p.institution_id or not (
        can_on_section(p, "submission.read", ctx) or can_on_section(p, "enrollment.manage", ctx)
    ):
        raise PermissionDenied()
    return [
        (e, u)
        for e, u in db.execute(
            select(Enrollment, User)
            .join(User, User.id == Enrollment.student_id)
            .where(Enrollment.section_id == section_id)
            .order_by(User.full_name)
        ).all()
    ]


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def section_staff(db: Session, p: Principal, section_id: uuid.UUID) -> list[tuple[UserRole, User, Role]]:
    """Instructors and TAs of a section, for anyone who can read the section as staff."""

    if not can_read_section(db, p, section_ctx(db, section_id), "course.read"):
        raise PermissionDenied()
    return [
        (ur, u, r)
        for ur, u, r in db.execute(
            select(UserRole, User, Role)
            .join(User, User.id == UserRole.user_id)
            .join(Role, Role.id == UserRole.role_id)
            .where(UserRole.scope_type == "section", UserRole.scope_id == section_id)
        ).all()
    ]


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
def cohort_heatmap_sections(db: Session, p: Principal, cohort_id: uuid.UUID) -> list[uuid.UUID]:
    """Sections of a cohort the caller may read workload for (404 outside the institution, 403 if none)."""
    c = db.get(Cohort, cohort_id)
    if c is None or c.institution_id != p.institution_id:
        raise NotFound()
    ids = [
        sid
        for sid in db.scalars(select(Section.id).where(Section.cohort_id == cohort_id))
        if can_on_section(p, "workload.read", section_ctx(db, sid))
    ]
    if not ids:
        raise PermissionDenied()
    return ids


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
def department_heatmap_sections(db: Session, p: Principal, department_id: uuid.UUID) -> list[uuid.UUID]:
    """Active sections of a department, for callers with workload.read on that department."""

    dept = db.get(Department, department_id)
    if dept is None or dept.institution_id != p.institution_id or not can_on_department(p, "workload.read", dept.id):
        raise PermissionDenied()
    return list(
        db.scalars(select(Section.id).join(Course).where(Course.department_id == dept.id, Course.status == "active"))
    )


def institution_timezone(db: Session, institution_id: uuid.UUID) -> str:
    i = db.get(Institution, institution_id)
    return i.timezone if i else "UTC"


def institution_departments(db: Session, p: Principal) -> list[Department]:
    return list(
        db.scalars(select(Department).where(Department.institution_id == p.institution_id).order_by(Department.code))
    )


def institution_programs(db: Session, p: Principal) -> list[Program]:
    return list(db.scalars(select(Program).where(Program.institution_id == p.institution_id).order_by(Program.code)))


def institution_cohorts(db: Session, p: Principal) -> list[Cohort]:
    return list(db.scalars(select(Cohort).where(Cohort.institution_id == p.institution_id).order_by(Cohort.code)))


def institution_terms(db: Session, p: Principal) -> list[Term]:
    return list(
        db.scalars(select(Term).where(Term.institution_id == p.institution_id).order_by(Term.start_date.desc()))
    )


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def institution_holidays(db: Session, p: Principal) -> list[Holiday]:
    return list(db.scalars(select(Holiday).where(Holiday.institution_id == p.institution_id).order_by(Holiday.day)))


# ==================================================================================================
# F5 / FR-05 — Assessment and Deadline Creation
# ==================================================================================================


def _students(db: Session, section_id: uuid.UUID) -> list[User]:
    return list(
        db.scalars(
            select(User)
            .join(Enrollment, Enrollment.student_id == User.id)
            .where(Enrollment.section_id == section_id, Enrollment.status == "active")
        )
    )


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
def assessments_list_stmt(
    p: Principal,
    *,
    section_id: uuid.UUID | None = None,
    course_id: uuid.UUID | None = None,
    kind: str | None = None,
    state: str | None = None,
    due_from: datetime | None = None,
    due_to: datetime | None = None,
    q: str | None = None,
) -> Any:
    """Assessments the caller may list. Students only ever see published items in their own sections;
    staff see every state in their sections and published items elsewhere in scope."""

    stmt = (
        select(Assessment)
        .join(Section, Section.id == Assessment.section_id)
        .where(Assessment.section_id.in_(readable_section_ids_stmt(p, "assessment.read")))
    )
    if not p.has("assessment.read"):
        stmt = stmt.where(Assessment.state == "published")
    else:
        stmt = stmt.where(
            (Assessment.section_id.in_(section_ids_stmt(p, "assessment.read"))) | (Assessment.state == "published")
        )
    if section_id:
        stmt = stmt.where(Assessment.section_id == section_id)
    if course_id:
        stmt = stmt.where(Section.course_id == course_id)
    if kind:
        stmt = stmt.where(Assessment.kind == kind)
    if state:
        stmt = stmt.where(Assessment.state == state)
    if due_from:
        stmt = stmt.where(Assessment.due_at >= due_from)
    if due_to:
        stmt = stmt.where(Assessment.due_at < due_to)
    if q:
        stmt = stmt.where(Assessment.title.ilike(f"%{escape_like(q)}%", escape="\\"))
    return stmt


# ==================================================================================================
# F6 / FR-06 — Unified Deadline Calendar
# ==================================================================================================


# Feature F6 / FR-06 — Unified Deadline Calendar (Owner: Member 2)
def overrides_for_student(
    db: Session, student_id: uuid.UUID, assessment_ids: list[uuid.UUID]
) -> dict[uuid.UUID, datetime]:
    if not assessment_ids:
        return {}
    rows = db.execute(
        select(DueDateOverride.assessment_id, DueDateOverride.due_at).where(
            DueDateOverride.student_id == student_id, DueDateOverride.assessment_id.in_(assessment_ids)
        )
    ).all()
    return {r[0]: r[1] for r in rows}


# ==================================================================================================
# F7 / FR-07 — Deadline Extension Workflow
# ==================================================================================================


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
def extension_requests_stmt(p: Principal, scope: str, status: str | None = None) -> Any:
    """`mine`: the caller's own requests. `review`: requests in sections where the caller holds extension.read."""
    stmt = select(ExtensionRequest)
    if scope == "mine":
        stmt = stmt.where(ExtensionRequest.student_id == p.id)
    else:
        if not p.has("extension.read"):
            raise PermissionDenied()
        stmt = stmt.join(Assessment, Assessment.id == ExtensionRequest.assessment_id).where(
            Assessment.section_id.in_(section_ids_stmt(p, "extension.read"))
        )
    if status:
        stmt = stmt.where(ExtensionRequest.status == status)
    return stmt.order_by(ExtensionRequest.created_at.desc())


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
def disputes_stmt(p: Principal) -> Any:
    """Helpdesk: disputed extension requests in the institution (shown with reasons redacted)."""
    return (
        select(ExtensionRequest)
        .join(User, User.id == ExtensionRequest.student_id)
        .where(ExtensionRequest.disputed.is_(True), User.institution_id == p.institution_id)
        .order_by(ExtensionRequest.updated_at.desc())
    )


# ==================================================================================================
# F8 / FR-08 — Late Submission Policies
# ==================================================================================================


def own_submission(db: Session, p: Principal, assessment_id: uuid.UUID) -> Submission | None:
    return db.scalar(select(Submission).where(Submission.assessment_id == assessment_id, Submission.student_id == p.id))


def assessment_submissions(db: Session, p: Principal, a: Assessment) -> list[Submission]:
    """All submissions for an assessment; staff with submission.read on its section only."""
    require_staff(db, p, a, "submission.read")
    return list(
        db.scalars(select(Submission).where(Submission.assessment_id == a.id).order_by(Submission.submitted_at))
    )


# ==================================================================================================
# F10 / FR-10 — Task Effort Estimation
# ==================================================================================================


# Feature F10 / FR-10 — Task Effort Estimation (Owner: Member 3)
def reported_effort(db: Session, student_id: uuid.UUID, assessment_id: uuid.UUID) -> float | None:
    return db.scalar(
        select(EffortLog.hours).where(EffortLog.student_id == student_id, EffortLog.assessment_id == assessment_id)
    )


# Feature F10 / FR-10 — Task Effort Estimation (Owner: Member 3)
def _estimate_rows(db: Session, student_id: uuid.UUID, assessment_id: uuid.UUID) -> list[StudentEstimate]:
    return list(
        db.scalars(
            select(StudentEstimate)
            .where(StudentEstimate.student_id == student_id, StudentEstimate.assessment_id == assessment_id)
            .order_by(StudentEstimate.created_at.desc(), StudentEstimate.id.desc())
            .limit(50)
        )
    )


def logged_hours(db: Session, student_id: uuid.UUID, assessment_id: uuid.UUID) -> float:
    secs = (
        db.scalar(
            select(func.coalesce(func.sum(TimeEntry.accumulated_seconds), 0)).where(
                TimeEntry.student_id == student_id,
                TimeEntry.assessment_id == assessment_id,
                TimeEntry.state == "stopped",
            )
        )
        or 0
    )
    return float(secs) / 3600


# ==================================================================================================
# F11 / FR-11 — Personal Workload Dashboard
# ==================================================================================================


def _workload_prefs(db: Session, user_id: uuid.UUID) -> UserPreferences:
    return db.get(UserPreferences, user_id) or UserPreferences(
        user_id=user_id, available_hours_per_week=20.0, daily_available_hours=4.0
    )


def linked_student_ids(db: Session, p: Principal) -> list[uuid.UUID]:
    """Students a guardian may view: active links whose fields are within the policy ceiling."""
    if not p.has("guardian.read_linked"):
        raise PermissionDenied()
    links = db.scalars(active_guardian_links(p.id))
    return [link.student_id for link in links if guardian_fields(db, p, link.student_id) is not None]


# ==================================================================================================
# F14 / FR-14 — Smart Study Planner
# ==================================================================================================


def plan_history(db: Session, student_id: uuid.UUID, limit: int = 10) -> list[StudyPlan]:
    return list(
        db.scalars(
            select(StudyPlan)
            .where(StudyPlan.student_id == student_id)
            .order_by(StudyPlan.horizon_start.desc())  # generation time (app clock)
            .limit(limit)
        )
    )


def _block(db: Session, p: Principal, block_id: uuid.UUID) -> StudyBlock:
    b = db.get(StudyBlock, block_id)
    if b is None or b.student_id != p.id:
        raise NotFound()
    return b


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
def study_blocks_between(
    db: Session, p: Principal, start: datetime | None = None, end: datetime | None = None
) -> list[StudyBlock]:
    """The student's own study blocks in a window (default: yesterday to four weeks ahead)."""
    if not p.has_self("self.read"):
        raise PermissionDenied("This view is for students.")
    start = start or utcnow() - timedelta(days=1)
    end = end or start + timedelta(days=28)
    return list(
        db.scalars(
            select(StudyBlock)
            .where(StudyBlock.student_id == p.id, StudyBlock.start_at < end, StudyBlock.end_at > start)
            .order_by(StudyBlock.start_at)
        )
    )


# ==================================================================================================
# F15 / FR-15 — Cross-Course Workload Balancing
# ==================================================================================================


# Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)
def visible_swaps(db: Session, p: Principal, limit: int = 200) -> list[DeadlineChangeRequest]:
    """Deadline-swap requests the caller made, or may decide in their sections."""
    stmt = (
        select(DeadlineChangeRequest)
        .join(Assessment, Assessment.id == DeadlineChangeRequest.assessment_id)
        .where(
            or_(
                DeadlineChangeRequest.requested_by == p.id,
                Assessment.section_id.in_(section_ids_stmt(p, "deadline_swap.decide")),
            )
        )
    )
    return list(db.scalars(stmt.order_by(DeadlineChangeRequest.created_at.desc()).limit(limit)))


# ==================================================================================================
# F16 / FR-16 — Time Tracking per Task
# ==================================================================================================


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
def active_timer(db: Session, student_id: uuid.UUID) -> TimeEntry | None:
    return db.scalar(
        select(TimeEntry).where(TimeEntry.student_id == student_id, TimeEntry.state.in_(("running", "paused")))
    )


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
def _timer(db: Session, p: Principal, entry_id: uuid.UUID) -> TimeEntry:
    e = db.get(TimeEntry, entry_id)
    if e is None or e.student_id != p.id:
        raise NotFound()
    return e


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
def recent_time_entries(db: Session, p: Principal, days: int) -> list[TimeEntry]:
    return list(
        db.scalars(
            select(TimeEntry)
            .where(TimeEntry.student_id == p.id, TimeEntry.started_at >= utcnow() - timedelta(days=days))
            .order_by(TimeEntry.started_at.desc())
            .limit(500)
        )
    )


# ==================================================================================================
# F17 / FR-17 — Multi-Channel Reminders
# ==================================================================================================


def _own_notification(db: Session, p: Principal, nid: uuid.UUID) -> Notification:
    n = db.get(Notification, nid)
    if n is None or n.user_id != p.id:
        raise NotFound()
    return n


def notifications_stmt(p: Principal, unread_only: bool = False) -> Any:
    """The caller's own notifications, newest first."""
    stmt = select(Notification).where(Notification.user_id == p.id)
    if unread_only:
        stmt = stmt.where(Notification.read_at.is_(None))
    return stmt.order_by(Notification.created_at.desc())


def deliveries_by_notification(db: Session, ids: list[uuid.UUID]) -> dict[uuid.UUID, list[NotificationDelivery]]:
    out: dict[uuid.UUID, list[NotificationDelivery]] = {}
    if ids:
        for d in db.scalars(select(NotificationDelivery).where(NotificationDelivery.notification_id.in_(ids))):
            assert d.notification_id is not None
            out.setdefault(d.notification_id, []).append(d)
    return out


def unread_count(db: Session, p: Principal) -> int:
    return int(
        db.scalar(
            select(func.count())
            .select_from(Notification)
            .where(Notification.user_id == p.id, Notification.read_at.is_(None))
        )
        or 0
    )


def dev_outbox(db: Session, p: Principal, limit: int) -> list[NotificationDelivery]:
    """Development only, own messages only: simulated deliveries (codes, links). 404 in production."""
    if get_settings().env == "production":
        raise NotFound()
    return list(
        db.scalars(
            select(NotificationDelivery)
            .where(NotificationDelivery.user_id == p.id, NotificationDelivery.simulated.is_(True))
            .order_by(NotificationDelivery.created_at.desc())
            .limit(limit)
        )
    )


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
def _role_holders(db: Session, institution_id: uuid.UUID, role_key: str) -> list[User]:
    return list(
        db.scalars(
            select(User)
            .join(UserRole, UserRole.user_id == User.id)
            .join(Role, Role.id == UserRole.role_id)
            .where(Role.key == role_key, User.institution_id == institution_id, User.status == "active")
            .distinct()
        )
    )


# ==================================================================================================
# F18 / FR-18 — Escalation Alerts
# ==================================================================================================


# Feature F18 / FR-18 — Escalation Alerts (Owner: Member 4)
def _advisors(db: Session, student_id: uuid.UUID) -> list[User]:
    return list(
        db.scalars(
            select(User)
            .join(AdvisorAssignment, AdvisorAssignment.advisor_id == User.id)
            .where(AdvisorAssignment.student_id == student_id, AdvisorAssignment.active.is_(True))
        )
    )


# ==================================================================================================
# F19 / FR-19 — Group Project Task Board
# ==================================================================================================


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def get_board(db: Session, p: Principal, board_id: uuid.UUID, write: bool = False) -> Board:
    b = db.get(Board, board_id)
    if b is None or not can_read(db, p, b):
        raise NotFound()
    if write and not can_manage(db, p, b):
        raise PermissionDenied("Only group members and course staff can change this board.")
    return b


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def _card_and_board(db: Session, p: Principal, card_id: uuid.UUID, write: bool = True) -> tuple[Card, Board]:
    c = db.get(Card, card_id)
    if c is None:
        raise NotFound()
    return c, get_board(db, p, c.board_id, write=write)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def visible_boards(db: Session, p: Principal, limit: int = 100) -> list[Board]:
    """Boards the caller is a member of, or manages in their sections."""
    # Filter by id instead of SELECT DISTINCT: boards has JSON columns, which PostgreSQL can't compare.
    member_of = select(BoardMember.board_id).where(BoardMember.user_id == p.id)
    stmt = select(Board).where(or_(Board.id.in_(member_of), Board.section_id.in_(section_ids_stmt(p, "board.manage"))))
    return list(db.scalars(stmt.order_by(Board.created_at).limit(limit)))


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def card_comments(db: Session, p: Principal, card_id: uuid.UUID) -> list[Any]:
    _card_and_board(db, p, card_id, write=False)
    return list(db.scalars(select(CardComment).where(CardComment.card_id == card_id).order_by(CardComment.created_at)))


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def card_activity(db: Session, p: Principal, card_id: uuid.UUID) -> list[CardActivity]:
    _card_and_board(db, p, card_id, write=False)
    return list(db.scalars(select(CardActivity).where(CardActivity.card_id == card_id).order_by(CardActivity.at)))


# ==================================================================================================
# F20 / FR-20 — Announcements and Discussion Threads
# ==================================================================================================


def _thread_assessment(db: Session, p: Principal, t: DiscussionThread) -> Assessment:
    a = db.get(Assessment, t.assessment_id)
    if a is None or not can_view(db, p, a):
        raise NotFound()
    return a


def _thread(db: Session, p: Principal, thread_id: uuid.UUID) -> tuple[DiscussionThread, Assessment, Section]:
    t = db.get(DiscussionThread, thread_id)
    if t is None:
        raise NotFound()
    a = _thread_assessment(db, p, t)
    return t, a, db.get(Section, a.section_id)  # type: ignore[return-value]


def _member(db: Session, p: Principal, conversation_id: uuid.UUID) -> ConversationMember:
    m = db.get(ConversationMember, (conversation_id, p.id))
    if m is None:
        raise NotFound()
    return m


def _role_label(db: Session, u: User) -> str:
    keys = set(db.scalars(select(Role.key).join(UserRole, UserRole.role_id == Role.id).where(UserRole.user_id == u.id)))

    k = next((k for k in ROLE_PRECEDENCE if k in keys), "student")
    return ROLE_LABELS.get(k, k)


def visible_threads(db: Session, p: Principal, assessment_id: uuid.UUID) -> list[DiscussionThread]:
    """Discussion threads on an assessment the caller can see; hidden threads only for moderators."""
    a = db.get(Assessment, assessment_id)
    if a is None or not can_view(db, p, a):
        raise NotFound()
    mod = can_on_section(p, "discussion.moderate", section_ctx(db, a.section_id))
    rows = db.scalars(
        select(DiscussionThread)
        .where(DiscussionThread.assessment_id == assessment_id)
        .order_by(DiscussionThread.created_at.desc())
    )
    return [t for t in rows if not t.hidden or mod]


# ==================================================================================================
# F22 / FR-22 — At-Risk Student Early Warning
# ==================================================================================================


def latest_scores(db: Session, student_ids: list[uuid.UUID]) -> dict[uuid.UUID, StudentRiskScore]:
    if not student_ids:
        return {}
    sub = (
        select(StudentRiskScore.student_id, func.max(StudentRiskScore.computed_at).label("m"))
        .where(StudentRiskScore.student_id.in_(student_ids))
        .group_by(StudentRiskScore.student_id)
        .subquery()
    )
    rows = db.scalars(
        select(StudentRiskScore).join(
            sub, (sub.c.student_id == StudentRiskScore.student_id) & (sub.c.m == StudentRiskScore.computed_at)
        )
    )
    return {r.student_id: r for r in rows}


# Feature F22 / FR-22 — At-Risk Student Early Warning (Owner: Member 4)
def _risk_counts(db: Session, student_ids: set[uuid.UUID]) -> dict[str, int]:
    c = Counter(s.level for s in latest_scores(db, list(student_ids)).values())
    return {
        "low": c.get("low", 0),
        "medium": c.get("medium", 0),
        "high": c.get("high", 0),
        "unscored": len(student_ids) - sum(c.values()),
    }


# ==================================================================================================
# F23 / FR-23 — Report Export
# ==================================================================================================


# Feature F23 / FR-23 — Report Export (Owner: Member 4)
def my_report_exports(db: Session, p: Principal, limit: int = 50) -> list[ReportExport]:
    return list(
        db.scalars(
            select(ReportExport)
            .where(ReportExport.requested_by == p.id)
            .order_by(ReportExport.created_at.desc())
            .limit(limit)
        )
    )


# Feature F23 / FR-23 — Report Export (Owner: Member 4)
def my_report_schedules(db: Session, p: Principal) -> list[Any]:
    return list(db.scalars(select(ReportSchedule).where(ReportSchedule.owner_id == p.id)))


# ==================================================================================================
# F24 / FR-24 — Calendar Synchronization
# ==================================================================================================


# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
def my_calendar_connections(db: Session, p: Principal) -> list[Any]:
    return list(db.scalars(select(CalendarConnection).where(CalendarConnection.user_id == p.id)))


# ==================================================================================================
# F25 / FR-25 — Audit Logs and System Configuration
# ==================================================================================================


def audit_events_stmt(
    p: Principal,
    *,
    action: str | None = None,
    category: str | None = None,
    target_id: str | None = None,
    actor_id: uuid.UUID | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> tuple[Any, bool]:
    """Audit events in the caller's institution, newest first. Returns (query, full_detail). Helpdesk
    (audit.read_minimal) sees support-relevant categories only and no actor, IP or metadata."""
    stmt, full = audit_scope(p, minimal_categories=("security", "academic", "access"))
    if action:
        stmt = stmt.where(AuditEvent.action == action)
    if category:
        stmt = stmt.where(AuditEvent.category == category)
    if target_id:
        stmt = stmt.where(AuditEvent.target_id == target_id)
    if actor_id:
        stmt = stmt.where(AuditEvent.actor_id == actor_id)
    if since:
        stmt = stmt.where(AuditEvent.at >= since)
    if until:
        stmt = stmt.where(AuditEvent.at < until)
    return stmt.order_by(AuditEvent.at.desc()), full


def recent_job_runs(db: Session, limit: int = 100) -> list[JobRun]:
    return list(db.scalars(select(JobRun).order_by(JobRun.started_at.desc()).limit(limit)))


# ==================================================================================================
# F26 / FR-26 — Role Dashboards   [extra feature, outside F1–F25]
# ==================================================================================================


def assigned_student_ids(db: Session, advisor_id: uuid.UUID) -> list[uuid.UUID]:
    return list(
        db.scalars(
            select(AdvisorAssignment.student_id).where(
                AdvisorAssignment.advisor_id == advisor_id, AdvisorAssignment.active.is_(True)
            )
        )
    )


def _term(db: Session, p: Principal) -> dict[str, Any] | None:
    t = current_term(db, p.institution_id)
    return (
        {"id": t.id, "code": t.code, "name": t.name, "start_date": t.start_date, "end_date": t.end_date} if t else None
    )


# Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
def _dashboards_activity(db: Session, actor_id: uuid.UUID, limit: int = 8) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(AuditEvent)
        .where(AuditEvent.actor_id == actor_id, AuditEvent.category.in_(("academic", "export")))
        .order_by(AuditEvent.at.desc())
        .limit(limit)
    )
    return [{"at": e.at, "action": e.action, "summary": e.summary} for e in rows]


def _submission_stats(db: Session, assessment_ids: list[uuid.UUID]) -> dict[uuid.UUID, dict[str, int]]:
    out: dict[uuid.UUID, dict[str, int]] = defaultdict(lambda: {"submitted": 0, "late": 0, "graded": 0})
    if not assessment_ids:
        return out
    for aid, is_late, gid in db.execute(
        select(Submission.assessment_id, Submission.is_late, Grade.id)
        .outerjoin(Grade, Grade.submission_id == Submission.id)
        .where(Submission.assessment_id.in_(assessment_ids))
    ):
        d = out[aid]
        d["submitted"] += 1
        d["late"] += 1 if is_late else 0
        d["graded"] += 1 if gid else 0
    return out


# ==================================================================================================
# F27 / FR-27 — Exam Timetable   [extra feature, outside F1–F25]
# ==================================================================================================


def get_term(db: Session, p: Principal, term_id: uuid.UUID) -> Term:
    t = db.get(Term, term_id)
    if t is None or t.institution_id != p.institution_id:
        raise NotFound()
    return t


def _exams_tz(db: Session, institution_id: uuid.UUID) -> str:
    inst = db.get(Institution, institution_id)
    return inst.timezone if inst else "UTC"


def _current_term_or_404(db: Session, p: Principal) -> Term:
    t = current_term(db, p.institution_id)
    if t is None:
        raise NotFound("No current term is set up.")
    return t


# ==================================================================================================
# F28 / FR-28 — Support Tickets   [extra feature, outside F1–F25]
# ==================================================================================================


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
def get_ticket(db: Session, p: Principal, ticket_id: uuid.UUID) -> SupportTicket:
    t = db.get(SupportTicket, ticket_id)
    if t is None or t.institution_id != p.institution_id:
        raise NotFound()
    if t.requester_id != p.id and not is_agent(p):
        raise NotFound()  # don't reveal other users' tickets exist
    return t


# ==================================================================================================
# F29 / FR-29 — Advising and Interventions   [extra feature, outside F1–F25]
# ==================================================================================================


# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
def interventions_for(db: Session, student_id: uuid.UUID) -> list[AdvisorIntervention]:
    return list(
        db.scalars(
            select(AdvisorIntervention)
            .where(AdvisorIntervention.student_id == student_id)
            .order_by(AdvisorIntervention.created_at.desc())
        )
    )


# ==================================================================================================
# F31 / FR-31 — Self Sign-up   [extra feature, outside F1–F25]
# ==================================================================================================


def _own_key(db: Session, p: Principal, key_id: uuid.UUID) -> RegistrationKey:
    p.require("user.manage")
    k = db.get(RegistrationKey, key_id)
    if k is None or k.institution_id != p.institution_id:
        raise NotFound()
    return k


def visible_guardian_links(db: Session, p: Principal) -> list[GuardianLink]:
    """Students and guardians see their own links; user managers see the institution's."""
    stmt = select(GuardianLink)
    if not p.has("user.manage"):
        stmt = stmt.where(or_(GuardianLink.student_id == p.id, GuardianLink.guardian_id == p.id))
    else:
        stmt = stmt.join(User, User.id == GuardianLink.student_id).where(User.institution_id == p.institution_id)
    return list(db.scalars(stmt.limit(200)))


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
def signup_options(db: Session) -> list[dict[str, Any]]:
    """Public: institutions that accept self sign-up (names and switches only)."""

    return [
        {
            "id": inst.id,
            "name": inst.name,
            "students_open": bool(get_setting(db, inst.id, "signup.students_open")),
            "guardians_open": bool(get_setting(db, inst.id, "signup.guardians_open")),
            "email_domains": list(get_setting(db, inst.id, "signup.allowed_email_domains")),
        }
        for inst in db.scalars(select(Institution).order_by(Institution.name).limit(100))
    ]


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
def institution_registration_keys(db: Session, p: Principal, limit: int = 200) -> list[RegistrationKey]:
    return list(
        db.scalars(
            select(RegistrationKey)
            .where(RegistrationKey.institution_id == p.institution_id)
            .order_by(RegistrationKey.created_at.desc())
            .limit(limit)
        )
    )


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
def my_guardian_invites(db: Session, p: Principal, limit: int = 50) -> list[GuardianInvite]:
    return list(
        db.scalars(
            select(GuardianInvite)
            .where(GuardianInvite.student_id == p.id)
            .order_by(GuardianInvite.created_at.desc())
            .limit(limit)
        )
    )


# ==================================================================================================
# ML — Machine-Learning Models ML01–ML09   [extra feature, outside F1–F25]
# ==================================================================================================


def get_version(db: Session, version_id: uuid.UUID) -> ModelVersion:
    mv = db.get(ModelVersion, version_id)
    if mv is None:
        raise NotFound()
    return mv


def active_version(db: Session, task: str) -> ModelVersion | None:
    return db.scalar(select(ModelVersion).where(ModelVersion.task == task, ModelVersion.status == "active"))


def history(db: Session, task: str | None, subject_id: uuid.UUID | None, limit: int = 100) -> list[MLPrediction]:
    stmt = select(MLPrediction).order_by(MLPrediction.created_at.desc()).limit(limit)
    if task:
        stmt = stmt.where(MLPrediction.task == task)
    if subject_id:
        stmt = stmt.where(MLPrediction.subject_id == subject_id)
    return list(db.scalars(stmt))


def _inst_zone(db: Session, institution_id: uuid.UUID) -> ZoneInfo:
    inst = db.get(Institution, institution_id)
    return zone(inst.timezone if inst else "UTC")


def _attendance_pct(db: Session, section_id: uuid.UUID, student_id: uuid.UUID | None) -> float | None:
    stmt = select(func.count(), func.count().filter(AttendanceRecord.status.in_(("present", "late", "excused")))).where(
        AttendanceRecord.section_id == section_id
    )
    if student_id is not None:
        stmt = stmt.where(AttendanceRecord.student_id == student_id)
    total, present = db.execute(stmt).one()
    return round(100.0 * present / total, 1) if total else None


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
def model_versions(db: Session, task: str | None = None) -> list[ModelVersion]:
    stmt = select(ModelVersion).order_by(ModelVersion.task, ModelVersion.version.desc())
    if task:
        stmt = stmt.where(ModelVersion.task == task)
    return list(db.scalars(stmt))


def student_assessments(stmt: Select[Any], student_id: uuid.UUID) -> Select[Any]:
    """Limit a select over Assessment to one student's published, non-canceled assessments, joined to their
    active enrollment, their due-date override (if any) and their submission (if any)."""
    return (
        stmt.join(
            Enrollment,
            (Enrollment.section_id == Assessment.section_id)
            & (Enrollment.student_id == student_id)
            & (Enrollment.status == "active"),
        )
        .outerjoin(
            DueDateOverride,
            (DueDateOverride.assessment_id == Assessment.id) & (DueDateOverride.student_id == student_id),
        )
        .outerjoin(Submission, (Submission.assessment_id == Assessment.id) & (Submission.student_id == student_id))
        .where(Assessment.state == "published", Assessment.canceled_at.is_(None))
    )


def enrolled_published_assessments(institution_id: uuid.UUID) -> Select[Any]:
    """(Assessment, course code, student id) for every actively enrolled student and every published,
    non-canceled assessment in the institution."""
    return (
        join_section_course(select(Assessment, Course.code, Enrollment.student_id))
        .join(Enrollment, (Enrollment.section_id == Section.id) & (Enrollment.status == "active"))
        .where(
            Assessment.institution_id == institution_id,
            Assessment.state == "published",
            Assessment.canceled_at.is_(None),
        )
    )


def section_user_role(db: Session, user_id: uuid.UUID, role_id: uuid.UUID, section_id: uuid.UUID) -> UserRole | None:
    """The user's assignment to a role on one section, if any."""
    return db.scalar(
        select(UserRole).where(
            UserRole.user_id == user_id,
            UserRole.role_id == role_id,
            UserRole.scope_type == "section",
            UserRole.scope_id == section_id,
        )
    )


def active_guardian_links(guardian_id: uuid.UUID) -> Select[tuple[GuardianLink]]:
    """The guardian's active links to students."""
    return select(GuardianLink).where(GuardianLink.guardian_id == guardian_id, GuardianLink.status == "active")


def join_section_course(stmt: Select[Any]) -> Select[Any]:
    """Join a select over Assessment to the assessment's section and that section's course."""
    return stmt.join(Section, Section.id == Assessment.section_id).join(Course, Course.id == Section.course_id)


def audit_scope(p: Principal, minimal_categories: tuple[str, ...]) -> tuple[Select[Any], bool]:
    """Audit events in the caller's institution, and whether the caller sees full detail. Callers with only
    `audit.read_minimal` see just `minimal_categories`."""
    full = p.has("audit.read")
    if not full and not p.has("audit.read_minimal"):
        raise PermissionDenied()
    stmt = select(AuditEvent).where(AuditEvent.institution_id == p.institution_id)
    if not full:
        stmt = stmt.where(AuditEvent.category.in_(minimal_categories))
    return stmt, full


def users_per_role(institution_id: uuid.UUID) -> Select[Any]:
    """(role key, number of distinct users holding it) in the institution."""
    return (
        select(Role.key, func.count(func.distinct(UserRole.user_id)))
        .join(UserRole, UserRole.role_id == Role.id)
        .join(User, User.id == UserRole.user_id)
        .where(User.institution_id == institution_id)
        .group_by(Role.key)
    )


def ui_user_public(db: Session, u: User, p: Principal | None = None) -> dict[str, Any]:
    """The `User` shape of the web UI (mirrors models.User.public_dict in the brief)."""
    keys = sorted({ur.role.key for ur in u.roles}) if p is None else sorted(p.role_keys)
    if p is not None:
        role = primary_role(p)
    else:
        role = next((k for k in ROLE_PRECEDENCE if k in keys), keys[0] if keys else "student")
    out: dict[str, Any] = {
        "id": str(u.id),
        "name": u.full_name,
        "email": u.email,
        "role": role,
        "roleName": ROLE_LABELS.get(role, role.replace("_", " ").title()),
        "roles": keys,
        "department": u.department or None,
        "avatarInitials": u.avatar_initials or initials_of(u.full_name),
        "title": u.title or ROLE_LABELS.get(role, ""),
        "status": u.status,
        "lastActive": _iso(u.last_active_at or u.last_login_at),
        "created_at": _iso(u.created_at),
        "timezone": u.timezone,
    }
    if "student" in keys:
        out["studentId"] = u.external_id
        term = current_term(db, u.institution_id)
        if term is not None:
            out["semester"] = term.name
    elif u.external_id:
        out["employeeId"] = u.external_id
    if role == "parent":
        s = ui_linked_student(db, u)
        out["linkedStudentId"] = (s.external_id or str(s.id)) if s else None
    return out


def _score_pct(
    db: Session,
    section_id: uuid.UUID,
    student_id: uuid.UUID | None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> float | None:
    stmt = _avg_score_pct().where(Assessment.section_id == section_id)
    if student_id is not None:
        stmt = stmt.where(Submission.student_id == student_id)
    if since is not None:
        stmt = stmt.where(Grade.graded_at >= since)
    if until is not None:
        stmt = stmt.where(Grade.graded_at < until)
    v = db.scalar(stmt)
    return round(float(v), 1) if v is not None else None


def _workload_students(db: Session, p: Principal) -> list[User]:
    if p.has_self("self.read") and "student" in p.role_keys:
        return [p.user]
    secs = list(db.scalars(section_ids_stmt(p, "workload.read")))
    if not secs:
        raise PermissionDenied()
    ids = list(
        db.scalars(
            select(Enrollment.student_id)
            .where(Enrollment.section_id.in_(secs), Enrollment.status == "active")
            .distinct()
            .limit(200)
        )
    )
    return load_users(db, ids)


def _deadlines_in(
    db: Session, secs: list[uuid.UUID], start: datetime, end: datetime
) -> list[tuple[Assessment, Course]]:
    return list(
        db.execute(
            join_section_course(select(Assessment, Course)).where(
                Assessment.section_id.in_(secs),
                Assessment.state == "published",
                Assessment.canceled_at.is_(None),
                Assessment.due_at >= start,
                Assessment.due_at < end,
            )
        ).all()
    )


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
def mfa_required_for(db: Session, user: User) -> bool:
    keys = set(db.scalars(select(UserRole.role_id).where(UserRole.user_id == user.id)).all())
    if not keys:
        return False

    role_keys = set(db.scalars(select(Role.key).where(Role.id.in_(keys))).all())
    return bool(role_keys & set(get_settings().mfa_required_roles))


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
# Feature F21 / FR-21 — Submission and Progress Analytics (Owner: Member 4)
def scoped_sections(db: Session, p: Principal, f: Filters, cap: str = "analytics.read") -> list[uuid.UUID]:
    stmt = (
        select(Section.id)
        .join(Course, Course.id == Section.course_id)
        .outerjoin(Cohort, Cohort.id == Section.cohort_id)
        .where(Section.id.in_(section_ids_stmt(p, cap)), Course.institution_id == p.institution_id)
    )
    if f.term_id:
        stmt = stmt.where(Course.term_id == f.term_id)
    if f.department_id:
        stmt = stmt.where(Course.department_id == f.department_id)
    if f.course_id:
        stmt = stmt.where(Course.id == f.course_id)
    if f.section_id:
        stmt = stmt.where(Section.id == f.section_id)
    if f.cohort_id:
        stmt = stmt.where(Section.cohort_id == f.cohort_id)
    return list(db.scalars(stmt))


# Feature F6 / FR-06 — Unified Deadline Calendar (Owner: Member 2)
def effective_due(db: Session, a: Assessment, student_id: uuid.UUID) -> datetime:
    ov = db.scalar(
        select(DueDateOverride.due_at).where(
            DueDateOverride.assessment_id == a.id, DueDateOverride.student_id == student_id
        )
    )
    return max(a.due_at, ov) if ov is not None else a.due_at


# Feature F6 / FR-06 — Unified Deadline Calendar (Owner: Member 2)
def student_items(
    db: Session,
    student: User,
    start: datetime,
    end: datetime,
    *,
    include_submitted: bool = True,
    extra: list[WorkItem] | None = None,
    exclude_ids: set[uuid.UUID] | None = None,
) -> list[WorkItem]:
    """Published, non-canceled assessments in the student's active sections
    with effective due date in [start, end), plus assigned Kanban cards."""
    items = student_items_many(db, [student], start, end, include_submitted=include_submitted)[student.id]
    if exclude_ids:
        items = [it for it in items if not (it.source == "assessment" and it.id in exclude_ids)]
    if extra:
        items.extend(extra)
    return items


def student_items_many(
    db: Session, students: list[User], start: datetime, end: datetime, *, include_submitted: bool = True
) -> dict[uuid.UUID, list[WorkItem]]:
    """`student_items` for several students with one set of queries per institution (no per-student queries).

    The window is widened by the institution's `workload.spread_days`: an item due after `end` can still load days
    inside it. Each student's list keeps the same order as a single-student load (assessments, then cards)."""
    out: dict[uuid.UUID, list[WorkItem]] = {s.id: [] for s in students}
    by_inst: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    for s in students:
        by_inst[s.institution_id].append(s.id)
    for inst, ids in by_inst.items():
        w_min = float(get_setting(db, inst, "clash.major_weight_min"))
        types = list(get_setting(db, inst, "clash.major_types"))
        spread = int(get_setting(db, inst, "workload.spread_days"))
        q_end = end + timedelta(days=spread)
        rows = db.execute(
            join_section_course(select(Assessment, Course.code, Enrollment.student_id))
            .join(
                Enrollment,
                (Enrollment.section_id == Section.id)
                & (Enrollment.student_id.in_(ids))
                & (Enrollment.status == "active"),
            )
            .where(
                Assessment.state == "published",
                Assessment.canceled_at.is_(None),
                Assessment.due_at < q_end + timedelta(days=60),
            )
        ).all()
        assessment_ids = list({a.id for a, _, _ in rows})
        overrides: dict[tuple[uuid.UUID, uuid.UUID], datetime] = {}
        submitted: set[tuple[uuid.UUID, uuid.UUID]] = set()
        if assessment_ids:
            overrides = {
                (sid, aid): due
                for sid, aid, due in db.execute(
                    select(DueDateOverride.student_id, DueDateOverride.assessment_id, DueDateOverride.due_at).where(
                        DueDateOverride.student_id.in_(ids), DueDateOverride.assessment_id.in_(assessment_ids)
                    )
                )
            }
            submitted = {
                (sid, aid)
                for sid, aid in db.execute(
                    select(Submission.student_id, Submission.assessment_id).where(
                        Submission.student_id.in_(ids), Submission.assessment_id.in_(assessment_ids)
                    )
                )
            }
        for a, code, sid in rows:
            ov = overrides.get((sid, a.id))
            due = max(a.due_at, ov) if ov is not None else a.due_at
            if not (start <= due < q_end):
                continue
            sub = (sid, a.id) in submitted
            if sub and not include_submitted:
                continue
            out[sid].append(
                WorkItem(
                    "assessment",
                    a.id,
                    a.title,
                    code,
                    a.kind,
                    float(a.weight),
                    due,
                    a.release_at,
                    a.estimated_effort_hours,
                    sub,
                    is_major(a.kind, float(a.weight), w_min, types),
                )
            )
        # Kanban card deadlines feed members' workload (assigned cards only).
        cards = db.execute(
            select(Card, Course.code, BoardMember.user_id)
            .join(Board, Board.id == Card.board_id)
            .join(BoardMember, (BoardMember.board_id == Board.id) & (BoardMember.user_id.in_(ids)))
            .join(Section, Section.id == Board.section_id)
            .join(Course, Course.id == Section.course_id)
            .where(Card.due_at.is_not(None), Card.due_at >= start, Card.due_at < q_end)
        ).all()
        for card, code, uid in cards:
            if str(uid) in (card.assignee_ids or []):
                assert card.due_at is not None
                out[uid].append(
                    WorkItem(
                        "card", card.id, card.title, code, "task", 0.0, card.due_at, None, card.effort_hours, False
                    )
                )
    return out


def load_users(db: Session, ids: list[uuid.UUID]) -> list[User]:
    """Users with their preferences in one round trip, in the order of `ids` (missing ids are skipped)."""
    if not ids:
        return []
    found = {u.id: u for u in db.scalars(select(User).where(User.id.in_(ids)).options(selectinload(User.preferences)))}
    return [found[i] for i in ids if i in found]


def _avg_score_pct() -> Select[Any]:
    """Average grade as a percentage of the assessment's maximum marks (assessments with marks only)."""
    return (
        select(func.avg(Grade.adjusted_score * 100.0 / Assessment.max_marks))
        .select_from(Grade)
        .join(Submission, Submission.id == Grade.submission_id)
        .join(Assessment, Assessment.id == Submission.assessment_id)
        .where(Assessment.max_marks > 0)
    )
