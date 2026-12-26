"""Assignments, quizzes and exams from draft to mark: creating and publishing (feature 5), extensions (feature 7),
late policies and submissions (feature 8), who may see a student, and the exam timetable (feature 27).
"""

from __future__ import annotations

import hashlib
import math
import re
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import cast, func, or_, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session, selectinload

from app.config import get_settings
from app.controllers.courses import HIDDEN_STATES, get_academic_assessment, section_teachers
from app.controllers.dashboard import (
    WorkItem,
    daily_hours,
    effective_due,
    institution_timezone,
    join_section_course,
    level_for,
    load_users,
    notify,
    notify_guardians,
    notify_many,
    overrides_for,
    student_work_items,
    students_in_sections,
    submissions_for,
    user_names,
    week_start,
)
from app.controllers.security import (
    AppError,
    Conflict,
    NotFound,
    PermissionDenied,
    Principal,
    ValidationFailed,
    academic_principal,
    assessment_or_404,
    audit,
    can_manage_late_policy,
    can_on_section,
    current_term,
    deadlines_clash,
    difficulty_of,
    enrolled_section_ids_stmt,
    ensure_writable,
    file_size,
    format_when,
    get_setting,
    is_enrolled,
    is_major,
    iso,
    late_policy_text,
    priority_of,
    readable_section_ids_stmt,
    require_section,
    section_ctx,
    section_ids_stmt,
    zone,
)
from app.database import utcnow
from app.models import (
    AdvisorAssignment,
    Assessment,
    Course,
    DueDateOverride,
    Enrollment,
    ExamSession,
    ExtensionEvent,
    ExtensionRequest,
    Grade,
    GuardianLink,
    Holiday,
    LatePolicy,
    Role,
    Section,
    StoredFile,
    Submission,
    Term,
    User,
    UserPreferences,
    UserRole,
    WorkloadEstimate,
)
from app.views.schemas import (
    ExtensionRequestCreate,
    ExtensionReview,
    LatePolicyUpsert,
    PenaltyWaiver,
    Principal as SignedInUser,
    SubmissionCreate,
    SubmissionGrade,
)


# ==================================================================================================
# Late work (feature 8): which policy counts, and what it does to a submission.
# ==================================================================================================


@dataclass(frozen=True)
class PolicyValues:
    mode: str
    grace_minutes: int
    percent_per_day: float
    max_deduction_percent: float
    hard_cutoff_hours: int | None


@dataclass(frozen=True)
class LateResult:
    accepted: bool
    is_late: bool
    late_days: int
    penalty_percent: float
    within_grace: bool
    reason: str | None = None


# The web UI's named policies (create-assessment form) -> values. "default" = institution default.
UI_LATE_POLICIES: dict[str, dict[str, Any] | None] = {
    "default": None,
    "no_late": {
        "mode": "no_late",
        "grace_minutes": 0,
        "percent_per_day": 0,
        "max_deduction_percent": 0,
        "hard_cutoff_hours": None,
    },
    "grace_24h": {
        "mode": "grace_only",
        "grace_minutes": 1440,
        "percent_per_day": 0,
        "max_deduction_percent": 0,
        "hard_cutoff_hours": None,
    },
    "per_day_10": {
        "mode": "per_day",
        "grace_minutes": 0,
        "percent_per_day": 10,
        "max_deduction_percent": 50,
        "hard_cutoff_hours": None,
    },
    "per_day_5": {
        "mode": "per_day",
        "grace_minutes": 0,
        "percent_per_day": 5,
        "max_deduction_percent": 30,
        "hard_cutoff_hours": None,
    },
}
LATE_POLICY_FIELDS = ("mode", "grace_minutes", "percent_per_day", "max_deduction_percent", "hard_cutoff_hours")


def evaluate_late(policy: PolicyValues, effective_due: datetime, submitted_at: datetime) -> LateResult:
    """Grace first; then refuse (no_late / grace_only / past the hard cutoff) or deduct per started day."""
    delta = submitted_at - effective_due
    if delta <= timedelta(0):
        return LateResult(True, False, 0, 0.0, False)
    grace = timedelta(minutes=policy.grace_minutes)
    if delta <= grace:
        return LateResult(True, False, 0, 0.0, True)
    if policy.mode in ("no_late", "grace_only"):
        return LateResult(False, True, 0, 0.0, False, "Late work isn't accepted for this assessment.")
    if policy.hard_cutoff_hours is not None and delta > timedelta(hours=policy.hard_cutoff_hours):
        return LateResult(False, True, 0, 0.0, False, "The late-submission cutoff has passed.")
    days = max(1, math.ceil((delta - grace).total_seconds() / 86400))
    penalty = min(days * policy.percent_per_day, policy.max_deduction_percent)
    return LateResult(True, True, days, round(penalty, 4), False)


def adjusted_score(raw: float, penalty_percent: float, waived: bool) -> float:
    return raw if waived else round(raw * (1 - penalty_percent / 100.0), 4)


def policy_for(db: Session, a: Assessment) -> PolicyValues:
    """The assessment's own policy, or the institution's default."""
    if a.late_policy is not None:
        return PolicyValues(*(getattr(a.late_policy, f) for f in LATE_POLICY_FIELDS))
    default = get_setting(db, a.institution_id, "late.default_policy")
    return PolicyValues(*(default[f] for f in LATE_POLICY_FIELDS))


def late_policy_dict(a: Assessment) -> dict[str, Any] | None:
    return {f: getattr(a.late_policy, f) for f in LATE_POLICY_FIELDS} if a.late_policy is not None else None


def late_policy_label(a: Assessment) -> str:
    lp = a.late_policy
    if lp is None:
        return late_policy_text(None)
    return late_policy_text(
        lp.mode, lp.grace_minutes, lp.percent_per_day, lp.max_deduction_percent, lp.hard_cutoff_hours
    )


def apply_late_policy(a: Assessment, values: dict[str, Any] | None, user_id: uuid.UUID) -> None:
    if values is None:
        return
    if a.late_policy is None:
        a.late_policy = LatePolicy()
    for key in LATE_POLICY_FIELDS:
        setattr(a.late_policy, key, values[key])
    a.late_policy.updated_by = user_id


# ==================================================================================================
# What a due date does to the students (feature 13): clashes with other major work, overloaded
# weeks, better dates.
# ==================================================================================================


@dataclass
class ClashHit:
    assessment_id: uuid.UUID
    title: str
    course_code: str
    due_at: datetime
    affected_students: int


@dataclass
class DateCheck:
    """Everything needed to test candidate due dates for one assessment, loaded once."""

    a: Assessment
    students: set[uuid.UUID]
    others: list[tuple[Assessment, str, set[uuid.UUID]]]
    window_hours: int
    tz_name: str
    users: dict[uuid.UUID, User]
    items: dict[uuid.UUID, list[WorkItem]]
    thresholds: dict[str, float]
    spread_days: int


def clash_settings(db: Session, institution_id: uuid.UUID) -> tuple[float, list[str], int, str]:
    return (
        float(get_setting(db, institution_id, "clash.major_weight_min")),
        list(get_setting(db, institution_id, "clash.major_types")),
        int(get_setting(db, institution_id, "clash.window_hours")),
        institution_timezone(db, institution_id),
    )


def date_check(db: Session, a: Assessment, lo: datetime, hi: datetime) -> DateCheck:
    """Load the other major assessments due in [lo, hi] (with their students) and every affected student's
    work, so any number of candidate dates in that range can be evaluated without more queries."""
    min_weight, major_kinds, window, tz_name = clash_settings(db, a.institution_id)
    students = students_in_sections(db, [a.section_id])
    pad = timedelta(hours=max(window, 48))
    rows = db.execute(
        join_section_course(select(Assessment, Course.code)).where(
            Assessment.id != a.id,
            Assessment.institution_id == a.institution_id,
            Assessment.state.in_(("published", "scheduled")),
            Assessment.canceled_at.is_(None),
            Assessment.due_at >= lo - pad,
            Assessment.due_at <= hi + pad,
        )
    ).all()
    majors = [(o, code) for o, code in rows if is_major(o.kind, float(o.weight), min_weight, major_kinds)]
    members: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    if majors:
        for sid, student in db.execute(
            select(Enrollment.section_id, Enrollment.student_id).where(
                Enrollment.section_id.in_({o.section_id for o, _ in majors}), Enrollment.status == "active"
            )
        ):
            members[sid].add(student)
    users = load_users(db, students)
    items = student_work_items(
        db, list(users.values()), lo - timedelta(days=8), hi + timedelta(days=8), include_submitted=False
    )
    return DateCheck(
        a=a,
        students=students,
        others=[(o, code, members[o.section_id]) for o, code in majors],
        window_hours=window,
        tz_name=tz_name,
        users=users,
        items={k: [i for i in v if i.id != a.id] for k, v in items.items()},
        thresholds=get_setting(db, a.institution_id, "workload.thresholds"),
        spread_days=int(get_setting(db, a.institution_id, "workload.spread_days")),
    )


def clashes_at(check: DateCheck, due: datetime, is_major_item: bool) -> list[ClashHit]:
    if not is_major_item or not check.students:
        return []
    hits = []
    for other, code, members in check.others:
        if deadlines_clash(due, other.due_at, check.window_hours, check.tz_name):
            overlap = check.students & members
            if overlap:
                hits.append(ClashHit(other.id, other.title, code, other.due_at, len(overlap)))
    return hits


def overloaded_at(check: DateCheck, due: datetime) -> int:
    """How many students would be overloaded in the week `due` falls in, if the assessment were due then."""
    a, count = check.a, 0
    for sid, user in check.users.items():
        tz = zone(user.timezone)
        start = week_start(due.astimezone(tz).date())
        extra = WorkItem(
            "assessment", a.id, a.title, "", a.kind, float(a.weight), due, a.release_at, a.estimated_effort_hours, False
        )
        daily = daily_hours([*check.items.get(sid, []), extra], check.spread_days, tz)
        hours = sum(h for d, h in daily.items() if start <= d < start + timedelta(days=7))
        available = user.preferences.available_hours_per_week if user.preferences else 20.0
        if level_for(hours / available if available else 0.0, check.thresholds) == "overloaded":
            count += 1
    return count


def prepublish_warnings(
    db: Session, a: Assessment, due: datetime | None = None, check: DateCheck | None = None
) -> list[dict[str, Any]]:
    """Clash and overload warnings for publishing (or moving) `a` to `due`."""
    due = due or a.due_at
    check = check or date_check(db, a, due, due)
    min_weight, major_kinds, _, _ = clash_settings(db, a.institution_id)
    warnings = [
        {
            "code": "CLASH",
            "message": f"{h.affected_students} students also have {h.course_code} {h.title} due within a day.",
            "why": "A clash is two or more major assessments for the same students on one day or within the clash "
            "window.",
            "assessment_id": str(h.assessment_id),
            "due_at": h.due_at.isoformat(),
            "affected_students": h.affected_students,
        }
        for h in clashes_at(check, due, is_major(a.kind, float(a.weight), min_weight, major_kinds))
    ]
    overloaded = overloaded_at(check, due)
    if overloaded:
        warnings.append(
            {
                "code": "OVERLOAD",
                "message": f"{overloaded} students would be overloaded that week.",
                "why": "Overloaded means estimated work is more than the hours a student has available.",
                "affected_students": overloaded,
            }
        )
    return warnings


def suggest_dates(db: Session, a: Assessment, limit: int = 3) -> list[dict[str, Any]]:
    """Nearby dates (skipping weekends, holidays and the past) ranked by fewest clashing, then fewest
    overloaded students, then closeness to the original date."""
    institution = a.institution_id
    span = int(get_setting(db, institution, "clash.suggestion_range_days"))
    weekend = set(get_setting(db, institution, "calendar.weekend_days"))
    tz = zone(institution_timezone(db, institution))
    holidays = set(db.scalars(select(Holiday.day).where(Holiday.institution_id == institution)))
    check = date_check(db, a, a.due_at - timedelta(days=span), a.due_at + timedelta(days=span))
    min_weight, major_kinds, _, _ = clash_settings(db, institution)
    major_item = is_major(a.kind, float(a.weight), min_weight, major_kinds)
    now, local_due = utcnow(), a.due_at.astimezone(tz)
    candidates: list[dict[str, Any]] = []
    for offset in range(-span, span + 1):
        local = (local_due + timedelta(days=offset)).replace(tzinfo=None)
        due = local.replace(tzinfo=tz).astimezone(zone("UTC"))
        if offset == 0 or due <= now or (a.release_at and due <= a.release_at):
            continue
        if local.date().weekday() in weekend or local.date() in holidays:
            continue
        candidates.append(
            {
                "due_at": due,
                "clashing_students": sum(h.affected_students for h in clashes_at(check, due, major_item)),
                "overloaded_students": overloaded_at(check, due),
                "days_from_original": offset,
            }
        )
    candidates.sort(
        key=lambda c: (
            c["clashing_students"],
            c["overloaded_students"],
            abs(c["days_from_original"]),
            -c["days_from_original"],
        )
    )
    for c in candidates[:limit]:
        direction = "later" if c["days_from_original"] > 0 else "earlier"
        c["reason"] = (
            f"{c['clashing_students']} students with a clash, {c['overloaded_students']} overloaded that "
            f"week, {abs(c['days_from_original'])} days {direction}"
        )
    return candidates[:limit]


# ==================================================================================================
# Who may see one student (feature 2): the student, staff of their sections, their advisor and their
# guardians. What a guardian or advisor sees also depends on what the student allows.
# ==================================================================================================


def advisor_level(db: Session, p: Principal, student_id: uuid.UUID) -> str | None:
    """None unless `p` is the student's active advisor; else the student's chosen visibility
    ("aggregate" or "detail")."""
    if not p.holds("student.read_assigned"):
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
    if not p.holds("guardian.read_linked"):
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
    if p.holds("ml.read") or advisor_level(db, p, student_id) is not None:
        return True
    return any(can_on_section(p, "risk.read", section_ctx(db, s)) for s in _active_section_ids(db, student_id))


def can_export_student(db: Session, p: Principal, student_id: uuid.UUID) -> bool:
    """One student's progress report: the advisor (student allows "detail"), a linked guardian, or staff
    holding `report.export` with submission access on one of the student's sections."""
    if p.holds("report.export_student") and (
        advisor_level(db, p, student_id) == "detail" or guardian_fields(db, p, student_id)
    ):
        return True
    if p.holds("report.export"):
        sections = _active_section_ids(db, student_id)
        return any(can_on_section(p, "submission.read", section_ctx(db, s)) for s in sections)
    return False


def can_review_extension(db: Session, p: Principal, req: ExtensionRequest) -> bool:
    """Advisors (assigned student's open request) and the help desk (disputed request) may add a recorded
    review. Neither decides - that needs `extension.approve`."""
    if not p.holds("extension.review"):
        return False
    student = db.get(User, req.student_id)
    if student is None or student.institution_id != p.institution_id:
        return False
    if advisor_level(db, p, req.student_id) is not None:
        return req.status in ("pending", "pending_coordinator", "countered") or req.disputed
    return p.holds("support.read") and req.disputed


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


# ==================================================================================================
# Assessments (feature 5): drafts, publishing now or later, moving a due date, and what staff and
# students see.
# ==================================================================================================


ASSESSMENT_KINDS = ("assignment", "quiz", "exam", "project", "presentation", "lab")
# Backend kind -> the web UI's event/assignment type.
UI_KIND = {"lab": "assignment", "project": "project_milestone"}
UI_KIND_IN = {"project_milestone": "project", "study_session": "assignment"}


def active_students(db: Session, section_id: uuid.UUID) -> list[User]:
    return list(
        db.scalars(
            select(User)
            .join(Enrollment, Enrollment.student_id == User.id)
            .where(Enrollment.section_id == section_id, Enrollment.status == "active", User.status == "active")
        )
    )


def assessment_course(db: Session, a: Assessment) -> Course:
    course = db.scalar(select(Course).join(Section, Section.course_id == Course.id).where(Section.id == a.section_id))
    assert course is not None
    return course


def section_coordinators(db: Session, section_id: uuid.UUID) -> list[User]:
    """Coordinators whose program (or institution) scope covers the section."""
    ctx = section_ctx(db, section_id)
    scope = UserRole.scope_type == "institution"
    if ctx.program_id is not None:
        scope = scope | ((UserRole.scope_type == "program") & (UserRole.scope_id == ctx.program_id))
    return list(
        db.scalars(
            select(User)
            .join(UserRole, UserRole.user_id == User.id)
            .join(Role, Role.id == UserRole.role_id)
            .where(Role.key == "coordinator", User.institution_id == ctx.institution_id, scope)
            .distinct()
        )
    )


def assessment_detail(db: Session, a: Assessment) -> dict[str, Any]:
    course = assessment_course(db, a)
    return {
        "id": a.id,
        "section_id": a.section_id,
        "course_code": course.code,
        "course_title": course.title,
        "kind": a.kind,
        "title": a.title,
        "description": a.description,
        "release_at": a.release_at,
        "due_at": a.due_at,
        "weight": float(a.weight),
        "max_marks": float(a.max_marks),
        "estimated_effort_hours": float(a.estimated_effort_hours),
        "difficulty": a.difficulty,
        "state": a.state,
        "publish_at": a.publish_at,
        "version": a.version,
        "late_policy": late_policy_dict(a),
    }


def get_assessment(db: Session, p: Principal, assessment_id: uuid.UUID) -> dict[str, Any]:
    return assessment_detail(db, assessment_or_404(db, p, assessment_id))


def create_assessment(
    db: Session, p: Principal, fields: dict[str, Any], late_policy: dict[str, Any] | None
) -> Assessment:
    """A draft assessment in a section the caller may create assessments in."""
    require_section(db, p, "assessment.create", fields["section_id"])
    section = db.get(Section, fields["section_id"])
    assert section is not None
    ensure_writable(db, section)
    if fields.get("release_at") and fields["release_at"] >= fields["due_at"]:
        raise ValidationFailed("The release date must be before the due date.")
    a = Assessment(created_by=p.id, state="draft", **fields)
    db.add(a)
    apply_late_policy(a, late_policy, p.id)
    db.flush()
    db.add(WorkloadEstimate(assessment_id=a.id, source="instructor", hours=a.estimated_effort_hours, created_by=p.id))
    audit(
        db,
        p,
        "academic.assessment_created",
        "academic",
        f"Assessment '{a.title}' created",
        target_type="assessment",
        target_id=a.id,
    )
    return a


def update_assessment(
    db: Session,
    p: Principal,
    assessment_id: uuid.UUID,
    expected_version: int,
    changes: dict[str, Any],
    late_policy: dict[str, Any] | None,
    confirm_reschedule: bool,
    confirm_warnings: bool,
) -> dict[str, Any]:
    """Edit with optimistic concurrency (`expected_version`). Moving a published due date needs confirmation,
    re-checks clashes/overload and notifies every enrolled student."""
    a = assessment_or_404(db, p, assessment_id)
    require_section(db, p, "assessment.update", a.section_id)
    db.refresh(a, with_for_update={"of": Assessment})
    ensure_writable(db, db.get(Section, a.section_id))  # type: ignore[arg-type]
    if expected_version != a.version:
        raise Conflict(
            "Someone else changed this assessment. Reload it and apply your edits again.", code="VERSION_CONFLICT"
        )
    new_due = changes.get("due_at")
    rescheduling = new_due is not None and new_due != a.due_at and a.state in ("published", "scheduled")
    release = changes.get("release_at", a.release_at)
    if release and release >= changes.get("due_at", a.due_at):
        raise ValidationFailed("The release date must be before the due date.")
    if rescheduling:
        if not confirm_reschedule:
            raise AppError(
                "Students will be notified of the new due date. Confirm to reschedule.",
                code="RESCHEDULE_CONFIRMATION_REQUIRED",
                status_code=409,
                details={"old_due_at": iso(a.due_at), "new_due_at": iso(new_due)},
            )
        warnings = prepublish_warnings(db, a, new_due)
        if warnings and not confirm_warnings:
            raise AppError(
                "The new date clashes or overloads students. Review the warnings.",
                code="PUBLISH_WARNINGS",
                status_code=409,
                details={"warnings": warnings, "suggestions": suggest_dates(db, a)},
            )
    if "estimated_effort_hours" in changes and changes["estimated_effort_hours"] != a.estimated_effort_hours:
        db.add(
            WorkloadEstimate(
                assessment_id=a.id, source="instructor", hours=changes["estimated_effort_hours"], created_by=p.id
            )
        )
    due = changes.pop("due_at", None)
    for key, value in changes.items():
        setattr(a, key, value)
    apply_late_policy(a, late_policy, p.id)
    if due is not None and rescheduling:
        _reschedule(db, p, a, due)
    else:
        if due is not None:
            a.due_at = due
        a.version += 1
        audit(
            db,
            p,
            "academic.assessment_updated",
            "academic",
            f"Assessment '{a.title}' edited",
            target_type="assessment",
            target_id=a.id,
            meta={"fields": sorted([*changes, *(["due_at"] if due else [])])},
        )
    db.flush()
    return assessment_detail(db, a)


def _reschedule(db: Session, p: Principal, a: Assessment, new_due: datetime) -> None:
    """Move a published due date: bump the version, notify every enrolled student, audit before/after."""
    old_due, a.due_at = a.due_at, new_due
    a.version += 1
    course = assessment_course(db, a)
    for student in active_students(db, a.section_id):
        notify(
            db,
            student,
            "assessment_rescheduled",
            {
                "title": a.title,
                "course": course.code,
                "old_when": format_when(old_due, student.timezone),
                "when": format_when(new_due, student.timezone),
            },
            data={"assessment_id": str(a.id)},
            idempotency_key=f"resched:{a.id}:{a.version}:{student.id}",
        )
    audit(
        db,
        p,
        "academic.assessment_rescheduled",
        "academic",
        f"Due date changed for '{a.title}'",
        target_type="assessment",
        target_id=a.id,
        meta={"old_due_at": old_due.isoformat(), "new_due_at": iso(new_due)},
    )


def publish_assessment(
    db: Session, p: Principal, assessment_id: uuid.UUID, publish_at: datetime | None, confirm: bool
) -> tuple[Assessment, list[dict[str, Any]]]:
    """Publish now or schedule. Clash/overload warnings must be acknowledged (`confirm`)."""
    a = assessment_or_404(db, p, assessment_id)
    require_section(db, p, "assessment.publish", a.section_id)
    db.refresh(a, with_for_update={"of": Assessment})
    ensure_writable(db, db.get(Section, a.section_id))  # type: ignore[arg-type]
    if a.state in ("published", "canceled"):
        raise Conflict(f"This assessment is already {a.state}.", code="INVALID_STATE")
    warnings = prepublish_warnings(db, a)
    if warnings and not confirm:
        raise AppError(
            "Publishing this date clashes or overloads students. Review the warnings, pick another date, "
            "or publish anyway.",
            code="PUBLISH_WARNINGS",
            status_code=409,
            details={"warnings": warnings, "suggestions": suggest_dates(db, a)},
        )
    now = utcnow()
    if publish_at and publish_at > now:
        a.state, a.publish_at = "scheduled", publish_at
    else:
        _publish_now(db, a, now)
    action = "academic.assessment_published" if a.state == "published" else "academic.assessment_scheduled"
    audit(
        db,
        p,
        action,
        "academic",
        f"'{a.title}' {a.state}",
        target_type="assessment",
        target_id=a.id,
        meta={"warnings_acknowledged": [w["code"] for w in warnings]},
    )
    return a, warnings


def _publish_now(db: Session, a: Assessment, now: datetime) -> None:
    a.state, a.published_at = "published", now
    course = assessment_course(db, a)
    for student in active_students(db, a.section_id):
        notify(
            db,
            student,
            "assessment_published",
            {"title": a.title, "kind": a.kind, "course": course.code, "when": format_when(a.due_at, student.timezone)},
            data={"assessment_id": str(a.id)},
            idempotency_key=f"published:{a.id}:{student.id}",
        )


def publish_scheduled(db: Session, now: datetime | None = None) -> int:
    """Worker job: publish assessments whose publish_at has passed (rows locked, so two workers can't both)."""
    now = now or utcnow()
    due = db.scalars(
        select(Assessment)
        .where(Assessment.state == "scheduled", Assessment.publish_at <= now)
        .with_for_update(skip_locked=True, of=Assessment)
    ).all()
    for a in due:
        _publish_now(db, a, now)
    return len(due)


def cancel_assessment(db: Session, p: Principal, assessment_id: uuid.UUID, reason: str) -> dict[str, Any]:
    a = assessment_or_404(db, p, assessment_id)
    require_section(db, p, "assessment.update", a.section_id)
    if a.state != "canceled":
        a.state, a.canceled_at = "canceled", utcnow()
        a.version += 1
        audit(
            db,
            p,
            "academic.assessment_canceled",
            "academic",
            f"'{a.title}' canceled",
            target_type="assessment",
            target_id=a.id,
            meta={"reason": reason},
        )
    return assessment_detail(db, a)


def _assessment_card(a: Assessment, section: Section, submissions: int, students: int, now: datetime) -> dict[str, Any]:
    if a.state == "published":
        status = "closed" if a.due_at < now else "published"
    else:
        status = "scheduled" if a.state == "scheduled" else "draft"
    return {
        "id": str(a.id),
        "courseId": str(section.id),
        "courseCode": section.course.code,
        "title": a.title,
        "type": UI_KIND.get(a.kind, a.kind),
        "dueAt": iso(a.due_at),
        "estimatedHours": float(a.estimated_effort_hours),
        "maxMarks": float(a.max_marks),
        "weightage": float(a.weight),
        "submissionsCount": submissions,
        "totalStudents": students,
        "status": status,
        "latePolicy": late_policy_label(a),
    }


def staff_assessments(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Teaching staff's assessment table (drafts and scheduled included)."""
    sections = list(db.scalars(section_ids_stmt(p, "assessment.read")))
    if not sections:
        return []
    rows = db.execute(
        select(Assessment, Section)
        .join(Section, Section.id == Assessment.section_id)
        .where(Assessment.section_id.in_(sections), Assessment.canceled_at.is_(None))
        .options(selectinload(Section.course))
        .order_by(Assessment.due_at)
    ).all()
    ids = [a.id for a, _ in rows]
    submissions = (
        dict(
            db.execute(
                select(Submission.assessment_id, func.count())
                .where(Submission.assessment_id.in_(ids))
                .group_by(Submission.assessment_id)
            )
            .tuples()
            .all()
        )
        if ids
        else {}
    )
    students = dict(
        db.execute(
            select(Enrollment.section_id, func.count())
            .where(Enrollment.section_id.in_(sections), Enrollment.status == "active")
            .group_by(Enrollment.section_id)
        )
        .tuples()
        .all()
    )
    now = utcnow()
    return [_assessment_card(a, s, submissions.get(a.id, 0), students.get(s.id, 0), now) for a, s in rows]


def create_assessment_from_ui(db: Session, p: Principal, body: dict[str, Any]) -> dict[str, Any]:
    """The create-assessment dialog: create, attach the named late policy, publish (warnings acknowledged)."""
    if body["late_policy"] not in UI_LATE_POLICIES:
        raise ValidationFailed("Choose one of the listed late policies.", code="UNKNOWN_LATE_POLICY")
    fields = {
        "section_id": body["course_id"],
        "kind": UI_KIND_IN.get(body["type"], body["type"]),
        "title": body["title"],
        "description": body["description"],
        "due_at": body["due_at"],
        "weight": body["weightage"],
        "max_marks": body["max_marks"],
        "estimated_effort_hours": body["estimated_hours"],
    }
    a = create_assessment(db, p, fields, UI_LATE_POLICIES[body["late_policy"]])
    warnings: list[dict[str, Any]] = []
    if body["publish"]:
        a, warnings = publish_assessment(db, p, a.id, None, confirm=True)
    section = db.get(Section, a.section_id)
    assert section is not None
    students = len(students_in_sections(db, [section.id]))
    return {**_assessment_card(a, section, 0, students, utcnow()), "warnings": warnings}


def _visible_assessment_rows(db: Session, p: Principal) -> list[tuple[Assessment, Section]]:
    """Students see published work in their sections; staff also see drafts and scheduled items."""
    readable = list(db.scalars(readable_section_ids_stmt(p, "assessment.read")))
    if not readable:
        return []
    staff = set(db.scalars(section_ids_stmt(p, "assessment.read")))
    rows = db.execute(
        select(Assessment, Section)
        .join(Section, Section.id == Assessment.section_id)
        .where(Assessment.section_id.in_(readable), Assessment.canceled_at.is_(None))
        .options(selectinload(Section.course))
        .order_by(Assessment.due_at)
    ).all()
    return [(a, s) for a, s in rows if a.state == "published" or s.id in staff]


def _assignment_cards(db: Session, p: Principal, rows: list[tuple[Assessment, Section]]) -> list[dict[str, Any]]:
    """The web UI's `Assignment` shape for the caller: their effective due date, submission, grade, extension."""
    if not rows:
        return []
    ids = [a.id for a, _ in rows]
    overrides = {aid: due for (_, aid), due in overrides_for(db, [p.id], ids).items()}
    subs = {aid: s for (_, aid), s in submissions_for(db, [p.id], ids).items()}
    extended = dict(
        db.execute(
            select(ExtensionRequest.assessment_id, ExtensionRequest.approved_due_at).where(
                ExtensionRequest.student_id == p.id,
                ExtensionRequest.assessment_id.in_(ids),
                ExtensionRequest.status == "approved",
            )
        )
        .tuples()
        .all()
    )
    now, out = utcnow(), []
    for a, section in rows:
        course, sub = section.course, subs.get(a.id)
        due = max(a.due_at, overrides[a.id]) if a.id in overrides else a.due_at
        lines = [ln.strip(" -•*\t") for ln in (a.description or "").splitlines() if ln.strip()]
        status = (
            ("graded" if sub.grade is not None else "submitted") if sub else ("overdue" if due < now else "pending")
        )
        card: dict[str, Any] = {
            "id": str(a.id),
            "courseId": str(section.id),
            "courseCode": course.code,
            "courseName": course.title,
            "courseColor": course.color,
            "title": a.title,
            "type": UI_KIND.get(a.kind, a.kind),
            "kind": a.kind,
            "state": a.state,
            "description": lines[0] if lines else "",
            "instructions": lines[1:],
            "attachments": [],
            "maxMarks": float(a.max_marks),
            "weightage": float(a.weight),
            "estimatedHours": float(a.estimated_effort_hours),
            "publishedAt": iso(a.published_at or a.release_at or a.created_at),
            "dueAt": iso(due),
            "status": status,
            "priority": priority_of(float(a.weight), due, sub is not None, now),
            "difficulty": difficulty_of(a.difficulty, float(a.estimated_effort_hours)),
            "latePolicy": late_policy_label(a),
            "submissionType": a.submission_type,
        }
        if a.id in extended:
            card["extendedDeadline"] = iso(extended[a.id])
        if sub is not None:
            late_hours = (sub.submitted_at - sub.effective_due_at).total_seconds() / 3600
            card.update(
                submissionId=str(sub.id),
                submittedAt=iso(sub.submitted_at),
                lateByHours=max(0, round(late_hours, 1)) if sub.is_late else 0,
                penaltyApplied=0 if sub.waived else float(sub.penalty_percent),
            )
            if sub.grade is not None:
                card.update(
                    grade=float(sub.grade.raw_score),
                    adjustedMarks=float(sub.grade.adjusted_score),
                    feedback=sub.grade.feedback,
                )
        out.append(card)
    return out


def my_assignments(db: Session, p: Principal) -> list[dict[str, Any]]:
    return _assignment_cards(db, p, _visible_assessment_rows(db, p))


def my_assignment(db: Session, p: Principal, assessment_id: uuid.UUID) -> dict[str, Any]:
    a = assessment_or_404(db, p, assessment_id)
    section = db.get(Section, a.section_id)
    assert section is not None
    return _assignment_cards(db, p, [(a, section)])[0]


def section_instructors(db: Session, section_id: uuid.UUID) -> list[User]:
    section = db.get(Section, section_id)
    assert section is not None
    return list(db.scalars(select(User).where(User.id.in_(section_teachers(db, section, {"instructor"})))))


# ==================================================================================================
# Handing in work, marks and late penalties (feature 8), and the files that come with it.
# ==================================================================================================


def save_upload(db: Session, owner_id: uuid.UUID, purpose: str, filename: str, data: bytes) -> StoredFile:
    """Validate (allowlisted extension, size, magic bytes) and store an upload."""
    s = get_settings()
    name = filename.replace("\\", "/").rsplit("/", 1)[-1][:255] or "upload"
    ext = ("." + name.rsplit(".", 1)[-1].lower()) if "." in name else ""
    if ext not in ALLOWED_TYPES:
        message = "This file type isn't allowed. Upload PDF, Office, text, image or ZIP files."
        raise ValidationFailed(message, code="FILE_TYPE_NOT_ALLOWED")
    if not data:
        raise ValidationFailed("The file is empty.", code="FILE_EMPTY")
    if len(data) > s.max_upload_mb * 1024 * 1024:
        raise ValidationFailed(f"Files must be under {s.max_upload_mb} MB.", code="FILE_TOO_LARGE")
    magic = MAGIC_BYTES.get(ext)
    if magic and not data.startswith(magic):
        raise ValidationFailed("The file content doesn't match its extension.", code="FILE_CONTENT_MISMATCH")
    stored = StoredFile(
        owner_id=owner_id,
        purpose=purpose,
        original_name=name,
        content_type=ALLOWED_TYPES[ext],
        size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        storage_key=store_bytes(data),
    )
    db.add(stored)
    db.flush()
    return stored


def read_upload(stored: StoredFile) -> bytes:
    try:
        return load_bytes(stored.storage_key)
    except FileNotFoundError as exc:
        raise NotFound("The file is no longer available.") from exc


ALLOWED_TYPES: dict[str, str] = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".csv": "text/csv",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".zip": "application/zip",
}
MAGIC_BYTES = {
    ".pdf": b"%PDF",
    ".png": b"\x89PNG",
    ".jpg": b"\xff\xd8\xff",
    ".jpeg": b"\xff\xd8\xff",
    ".zip": b"PK\x03\x04",
    ".docx": b"PK\x03\x04",
    ".xlsx": b"PK\x03\x04",
    ".pptx": b"PK\x03\x04",
}


def _storage_root(folder: str) -> Path:
    path = Path(folder)
    path.mkdir(parents=True, exist_ok=True)
    return path


def store_bytes(data: bytes, folder: str | None = None) -> str:
    """Write `data` under a random key and return the key."""
    key = uuid.uuid4().hex
    (_storage_root(folder or get_settings().upload_dir) / key).write_bytes(data)
    return key


def load_bytes(key: str, folder: str | None = None) -> bytes:
    if not re.fullmatch(r"[0-9a-f]{32}", key):
        raise FileNotFoundError(key)
    return (_storage_root(folder or get_settings().upload_dir) / key).read_bytes()


def upload_file(db: Session, p: Principal, purpose: str, filename: str, data: bytes) -> StoredFile:
    return save_upload(db, p.id, purpose, filename, data)


def download_file(db: Session, p: Principal, file_id: uuid.UUID) -> tuple[StoredFile, bytes]:
    stored = db.get(StoredFile, file_id)
    if stored is None or not can_download(db, p, stored):
        raise NotFound()
    return stored, read_upload(stored)


def submit_assignment(
    db: Session, p: Principal, assessment_id: uuid.UUID, note: str, file_id: uuid.UUID | None
) -> dict[str, Any]:
    """Submit (or resubmit before the due date). The late policy decides acceptance and penalty."""
    a = assessment_or_404(db, p, assessment_id)
    if not (p.has_self("submission.create") and is_enrolled(db, p.id, a.section_id)):
        raise PermissionDenied()
    if file_id is not None:
        stored = db.get(StoredFile, file_id)
        if stored is None or stored.owner_id != p.id:
            raise ValidationFailed("Upload the file again, then submit.", code="FILE_NOT_FOUND")
    if a.state != "published" or a.canceled_at is not None:
        raise Conflict("This assessment isn't open for submissions.", code="NOT_OPEN")
    now = utcnow()
    if a.release_at and now < a.release_at:
        raise Conflict("This assessment hasn't been released yet.", code="NOT_RELEASED")
    if a.submission_type == "none":
        raise Conflict("This assessment doesn't take submissions here.", code="NO_SUBMISSION")
    due = effective_due(db, a, p.id)
    result = evaluate_late(policy_for(db, a), due, now)
    if not result.accepted:
        raise AppError(
            f"{result.reason} If you have a reason, request an extension.", code="LATE_NOT_ACCEPTED", status_code=409
        )
    sub = db.scalar(
        select(Submission)
        .where(Submission.assessment_id == a.id, Submission.student_id == p.id)
        .with_for_update(of=Submission)
    )
    if sub is not None:
        if sub.grade is not None or now > due:
            raise Conflict("You've already submitted, and resubmission is closed.", code="RESUBMISSION_CLOSED")
    else:
        sub = Submission(assessment_id=a.id, student_id=p.id)
        db.add(sub)
    sub.submitted_at, sub.body, sub.file_id, sub.effective_due_at = now, note, file_id, due
    sub.is_late, sub.late_days, sub.penalty_percent = result.is_late, result.late_days, result.penalty_percent
    db.flush()
    audit(
        db,
        p,
        "academic.submitted",
        "academic",
        "Late submission" if result.is_late else "Submission received",
        target_type="assessment",
        target_id=a.id,
        meta={"late_days": result.late_days, "penalty_percent": result.penalty_percent},
    )
    return _submission_cards(db, [sub])[0]


def _submission_cards(db: Session, subs: list[Submission]) -> list[dict[str, Any]]:
    names = user_names(db, {s.student_id for s in subs})
    file_ids = [s.file_id for s in subs if s.file_id]
    files = {f.id: f for f in db.scalars(select(StoredFile).where(StoredFile.id.in_(file_ids)))} if file_ids else {}
    out = []
    for s in subs:
        f = files.get(s.file_id) if s.file_id else None
        out.append(
            {
                "id": str(s.id),
                "assignmentId": str(s.assessment_id),
                "studentId": str(s.student_id),
                "studentName": names.get(s.student_id, ""),
                "submittedAt": iso(s.submitted_at),
                "fileName": f.original_name if f else "Text submission",
                "fileSize": file_size(f.size_bytes) if f else "",
                "fileId": str(f.id) if f else None,
                "note": s.body or None,
                "status": "graded" if s.grade is not None else "late" if s.is_late else "submitted",
                "grade": float(s.grade.adjusted_score) if s.grade is not None else None,
                "feedback": s.grade.feedback if s.grade is not None else None,
                "onTime": not s.is_late,
            }
        )
    return out


def list_submissions(db: Session, p: Principal) -> list[dict[str, Any]]:
    staff = list(db.scalars(section_ids_stmt(p, "submission.read")))
    condition = Submission.student_id == p.id
    if staff:
        condition = or_(condition, Assessment.section_id.in_(staff))
    subs = list(
        db.scalars(
            select(Submission)
            .join(Assessment, Assessment.id == Submission.assessment_id)
            .where(condition, Assessment.institution_id == p.institution_id)
            .order_by(Submission.submitted_at.desc())
            .limit(1000)
        )
    )
    return _submission_cards(db, subs)


def _queue_cards(
    db: Session, rows: list[tuple[Submission, Assessment, str]], gradable: set[uuid.UUID]
) -> list[dict[str, Any]]:
    names = user_names(db, {s.student_id for s, _, _ in rows})
    file_ids = [s.file_id for s, _, _ in rows if s.file_id]
    files = {f.id: f for f in db.scalars(select(StoredFile).where(StoredFile.id.in_(file_ids)))} if file_ids else {}
    out = []
    for s, a, code in rows:
        f, g = files.get(s.file_id) if s.file_id else None, s.grade
        late_hours = (s.submitted_at - s.effective_due_at).total_seconds() / 3600
        out.append(
            {
                "submissionId": str(s.id),
                "assignmentId": str(a.id),
                "assignmentTitle": a.title,
                "courseCode": code,
                "studentId": str(s.student_id),
                "studentName": names.get(s.student_id, ""),
                "submittedAt": iso(s.submitted_at),
                "dueAt": iso(s.effective_due_at),
                "late": s.is_late,
                "lateByHours": max(0, round(late_hours, 1)) if s.is_late else 0,
                "penalty": 0 if s.waived else float(s.penalty_percent),
                "waived": bool(s.waived),
                "waiverReason": s.waiver_reason if s.waived else None,
                "maxMarks": float(a.max_marks),
                "fileName": f.original_name if f else "Text submission",
                "fileId": str(f.id) if f else None,
                "note": s.body or None,
                "status": "graded" if g is not None else "ungraded",
                "marks": float(g.raw_score) if g else None,
                "adjustedMarks": float(g.adjusted_score) if g else None,
                "feedback": g.feedback if g else None,
                "gradedAt": iso(g.graded_at) if g else None,
                "canGrade": a.section_id in gradable,
            }
        )
    return out


def grading_queue(db: Session, p: Principal) -> list[dict[str, Any]]:
    sections = list(db.scalars(section_ids_stmt(p, "submission.read")))
    if not sections:
        return []
    gradable = set(db.scalars(section_ids_stmt(p, "submission.grade")))
    rows = db.execute(
        join_section_course(
            select(Submission, Assessment, Course.code).join(Assessment, Assessment.id == Submission.assessment_id)
        )
        .where(Assessment.section_id.in_(sections))
        .order_by(Submission.submitted_at)
        .limit(1000)
    ).all()
    return _queue_cards(db, [tuple(r) for r in rows], gradable)  # type: ignore[misc]


def grade_submission(db: Session, p: Principal, submission_id: uuid.UUID, raw: float, feedback: str) -> dict[str, Any]:
    """Record or update a grade; the late penalty applies unless waived. The first grade notifies the student
    (and guardians who may see grades)."""
    sub = db.scalar(select(Submission).where(Submission.id == submission_id).with_for_update(of=Submission))
    if sub is None:
        raise NotFound()
    a = db.get(Assessment, sub.assessment_id)
    assert a is not None
    require_section(db, p, "submission.grade", a.section_id)
    if raw > a.max_marks:
        raise ValidationFailed(f"The score can't be more than {a.max_marks:g}.")
    now, first = utcnow(), sub.grade is None
    adjusted = adjusted_score(raw, sub.penalty_percent, sub.waived)
    if sub.grade is None:
        sub.grade = Grade(
            submission_id=sub.id, raw_score=raw, adjusted_score=adjusted, feedback=feedback, graded_at=now
        )
    else:
        sub.grade.raw_score, sub.grade.adjusted_score, sub.grade.version = raw, adjusted, sub.grade.version + 1
        sub.grade.feedback = feedback or sub.grade.feedback
        sub.grade.graded_at = now
    sub.grade.graded_by = p.id
    course = assessment_course(db, a)
    if first:
        student = db.get(User, sub.student_id)
        assert student is not None
        ctx = {"title": a.title, "course": course.code}
        notify(db, student, "grade_posted", ctx, data={"assessment_id": str(a.id)}, idempotency_key=f"grade:{sub.id}")
        notify_guardians(db, student, "grade_posted", ctx, "grades", key=f"grade:{sub.id}")
    audit(
        db,
        p,
        "academic.graded",
        "academic",
        "Grade recorded" if first else "Grade updated",
        target_type="submission",
        target_id=sub.id,
        meta={"raw": raw, "adjusted": adjusted},
    )
    db.flush()
    return _queue_cards(db, [(sub, a, course.code)], {a.section_id})[0]


def waive_penalty(db: Session, p: Principal, submission_id: uuid.UUID, reason: str) -> dict[str, Any]:
    sub = db.get(Submission, submission_id)
    if sub is None:
        raise NotFound()
    a = db.get(Assessment, sub.assessment_id)
    assert a is not None
    require_section(db, p, "penalty.waive", a.section_id)
    if not sub.is_late:
        raise Conflict("This submission has no late penalty to waive.")
    sub.waived, sub.waiver_reason, sub.waived_by = True, reason.strip(), p.id
    if sub.grade is not None:
        sub.grade.adjusted_score = sub.grade.raw_score
    audit(
        db,
        p,
        "academic.penalty_waived",
        "academic",
        "Late penalty waived",
        target_type="submission",
        target_id=sub.id,
        meta={"reason": reason, "penalty_percent": sub.penalty_percent},
    )
    return {"id": str(sub.id), "waived": True}


def set_late_policy(db: Session, p: Principal, assessment_id: uuid.UUID, values: dict[str, Any]) -> dict[str, Any]:
    """Assessment editors and course coordinators configure the policy; before/after are audited."""
    a = assessment_or_404(db, p, assessment_id)
    if not can_manage_late_policy(db, p, a):
        raise PermissionDenied()
    ensure_writable(db, db.get(Section, a.section_id))  # type: ignore[arg-type]
    before = late_policy_dict(a)
    apply_late_policy(a, values, p.id)
    a.version += 1
    audit(
        db,
        p,
        "academic.late_policy_changed",
        "academic",
        "Late policy changed",
        target_type="assessment",
        target_id=a.id,
        meta={"before": before, "after": values},
    )
    db.flush()
    return assessment_detail(db, a)


def late_submissions(db: Session, p: Principal, assessment_id: uuid.UUID) -> list[dict[str, Any]]:
    a = assessment_or_404(db, p, assessment_id)
    require_section(db, p, "penalty.waive", a.section_id)
    rows = db.execute(
        select(Submission, User.full_name)
        .join(User, User.id == Submission.student_id)
        .where(Submission.assessment_id == a.id, Submission.is_late.is_(True))
        .order_by(Submission.submitted_at)
    )
    return [
        {
            "submissionId": str(s.id),
            "studentName": name,
            "submittedAt": iso(s.submitted_at),
            "penaltyPercent": float(s.penalty_percent or 0),
            "waived": bool(s.waived),
            "waiverReason": s.waiver_reason or "",
        }
        for s, name in rows
    ]


# ==================================================================================================
# Asking for a later due date (feature 7): the request, the decisions of the instructor and the
# coordinator, and the advice of an advisor or the help desk. Every step is kept.
# ==================================================================================================


OPEN_EXTENSION_STATES = ("pending", "pending_coordinator", "countered")
MAX_OPEN_EXTENSIONS_PER_USER = 10
EXTENSION_REVIEW_RECOMMENDATIONS = ("support", "oppose", "info")
UI_EXTENSION_STATUS = {"pending_coordinator": "pending", "countered": "counter_offered"}
EXTENSION_STATUS_LABEL = {
    "pending": "Extension requested",
    "pending_coordinator": "Waiting for coordinator",
    "countered": "New date offered",
    "approved": "Extension approved",
    "rejected": "Extension not approved",
    "withdrawn": "Request withdrawn",
}


def _extension_event(
    req: ExtensionRequest,
    actor: Principal | None,
    role: str,
    action: str,
    comment: str = "",
    due: datetime | None = None,
) -> None:
    req.events.append(
        ExtensionEvent(
            actor_id=actor.id if actor else None,
            actor_role=role,
            action=action,
            comment=comment,
            due_at=due,
            at=utcnow(),
        )
    )


def extension_cards(db: Session, rows: list[ExtensionRequest]) -> list[dict[str, Any]]:
    """The web UI's `ExtensionRequest` shape, batched (events are loaded with each request)."""
    if not rows:
        return []
    assessments = {
        a.id: a for a in db.scalars(select(Assessment).where(Assessment.id.in_({r.assessment_id for r in rows})))
    }
    sections = {
        s.id: s
        for s in db.scalars(
            select(Section)
            .where(Section.id.in_({a.section_id for a in assessments.values()}))
            .options(selectinload(Section.course))
        )
    }
    actor_ids = {e.actor_id for r in rows for e in r.events} | {r.student_id for r in rows}
    names = user_names(db, actor_ids)
    file_ids = [uuid.UUID(f) for r in rows for f in (r.file_ids or [])]
    files = {f.id: f for f in db.scalars(select(StoredFile).where(StoredFile.id.in_(file_ids)))} if file_ids else {}
    out = []
    for r in rows:
        a = assessments.get(r.assessment_id)
        section = sections.get(a.section_id) if a else None
        doc = next((files[uuid.UUID(f)] for f in (r.file_ids or []) if uuid.UUID(f) in files), None)
        decision = next((e for e in reversed(r.events) if e.action in ("approved", "rejected", "countered")), None)
        out.append(
            {
                "id": str(r.id),
                "assignmentId": str(r.assessment_id),
                "assignmentTitle": a.title if a else "",
                "courseId": str(section.id) if section else "",
                "courseCode": section.course.code if section else "",
                "studentId": str(r.student_id),
                "studentName": names.get(r.student_id, ""),
                "originalDeadline": iso(r.original_due_at),
                "requestedDeadline": iso(r.requested_due_at),
                "approvedDeadline": iso(r.approved_due_at or r.counter_due_at),
                "reason": r.reason,
                "supportingDocument": {"name": doc.original_name, "size": file_size(doc.size_bytes)} if doc else None,
                "status": UI_EXTENSION_STATUS.get(r.status, r.status),
                "stage": r.status,
                "submittedAt": iso(r.created_at),
                "reviewedBy": names.get(decision.actor_id) if decision and decision.actor_id else None,
                "reviewedAt": iso(r.reviewed_at),
                "comments": [
                    {
                        "author": names.get(e.actor_id, "System") if e.actor_id else "System",
                        "role": e.actor_role,
                        "text": e.comment,
                        "at": iso(e.at),
                    }
                    for e in r.events
                    if e.comment
                ],
                "penaltyWaived": r.status == "approved",
                "history": [
                    {
                        "event": e.action.replace("_", " "),
                        "at": iso(e.at),
                        "actor": names.get(e.actor_id, "System") if e.actor_id else "System",
                    }
                    for e in r.events
                ],
            }
        )
    return out


def list_extensions(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Own requests (students) plus requests in sections the caller reviews (staff)."""
    staff = list(db.scalars(section_ids_stmt(p, "extension.read")))
    if not staff and not p.has_self("extension.request"):
        raise PermissionDenied()
    condition = ExtensionRequest.student_id == p.id
    if staff:
        condition = or_(condition, Assessment.section_id.in_(staff))
    rows = list(
        db.scalars(
            select(ExtensionRequest)
            .join(Assessment, Assessment.id == ExtensionRequest.assessment_id)
            .where(condition, Assessment.institution_id == p.institution_id)
            .order_by(ExtensionRequest.created_at.desc())
            .limit(500)
        )
    )
    return extension_cards(db, rows)


def request_extension(
    db: Session, p: Principal, assessment_id: uuid.UUID, reason: str, requested_due: datetime, file_ids: list[uuid.UUID]
) -> dict[str, Any]:
    """A student asks for a later date. Long requests also need the course coordinator."""
    a = assessment_or_404(db, p, assessment_id)
    if not (p.has_self("extension.request") and is_enrolled(db, p.id, a.section_id)):
        raise PermissionDenied()
    if a.state != "published" or a.canceled_at is not None:
        raise Conflict("You can only request extensions for published assessments.")
    open_count = (
        db.scalar(
            select(func.count())
            .select_from(ExtensionRequest)
            .where(ExtensionRequest.student_id == p.id, ExtensionRequest.status.in_(OPEN_EXTENSION_STATES))
        )
        or 0
    )
    if open_count >= MAX_OPEN_EXTENSIONS_PER_USER:
        raise Conflict("You have too many open extension requests. Wait for decisions first.", code="TOO_MANY_OPEN")
    if db.scalar(
        select(ExtensionRequest.id).where(
            ExtensionRequest.assessment_id == a.id,
            ExtensionRequest.student_id == p.id,
            ExtensionRequest.status.in_(OPEN_EXTENSION_STATES),
        )
    ):
        raise Conflict("You already have an open extension request for this assessment.", code="EXTENSION_ALREADY_OPEN")
    for file_id in file_ids:
        stored = db.get(StoredFile, file_id)
        if stored is None or stored.owner_id != p.id:
            raise ValidationFailed("Upload the document again, then send the request.", code="FILE_NOT_FOUND")
    current = effective_due(db, a, p.id)
    if requested_due <= current:
        raise ValidationFailed("Choose a date after the current due date.", code="DATE_NOT_LATER")
    if requested_due - a.due_at > timedelta(days=60):
        raise ValidationFailed("Extensions can be at most 60 days.", code="DATE_TOO_FAR")
    return extension_cards(db, [open_request(db, p, a, current, requested_due, reason, file_ids)])[0]


def open_request(
    db: Session, p: Principal, a: Assessment, current: datetime, requested_due: datetime, reason: str,
    file_ids: list[uuid.UUID],
) -> ExtensionRequest:
    """Keep a request that was checked, and tell the instructors (and the advisor, unless that is switched off)."""
    threshold = int(get_setting(db, p.institution_id, "extensions.coordinator_threshold_days"))
    req = ExtensionRequest(
        assessment_id=a.id,
        student_id=p.id,
        reason=reason.strip(),
        original_due_at=current,
        requested_due_at=requested_due,
        status="pending",
        requires_coordinator=(requested_due - a.due_at) > timedelta(days=threshold),
        file_ids=[str(f) for f in file_ids],
    )
    db.add(req)
    _extension_event(req, p, "student", "requested", "", requested_due)
    db.flush()
    course = assessment_course(db, a)
    recipients = section_instructors(db, a.section_id)
    if get_setting(db, p.institution_id, "extensions.notify_advisor"):
        recipients += list(
            db.scalars(
                select(User)
                .join(AdvisorAssignment, AdvisorAssignment.advisor_id == User.id)
                .where(AdvisorAssignment.student_id == p.id, AdvisorAssignment.active.is_(True))
            )
        )
    for r in recipients:
        notify(
            db,
            r,
            "extension_requested",
            {
                "student": p.user.full_name,
                "title": a.title,
                "course": course.code,
                "when": format_when(requested_due, r.timezone),
            },
            data={"extension_id": str(req.id)},
            idempotency_key=f"extreq:{req.id}:{r.id}",
        )
    audit(
        db,
        p,
        "academic.extension_requested",
        "academic",
        "Extension requested",
        target_type="extension",
        target_id=req.id,
    )
    return req


def _finalize_extension(db: Session, actor: Principal, req: ExtensionRequest, due: datetime) -> None:
    """Approval writes the student's due-date override, which also moves the late-penalty calculation."""
    req.status, req.approved_due_at = "approved", due
    override = db.scalar(
        select(DueDateOverride).where(
            DueDateOverride.assessment_id == req.assessment_id, DueDateOverride.student_id == req.student_id
        )
    )
    if override is None:
        override = DueDateOverride(assessment_id=req.assessment_id, student_id=req.student_id)
        db.add(override)
    override.due_at, override.source, override.approved_by = due, "extension", actor.id
    override.extension_request_id = req.id


def _locked_extension(db: Session, request_id: uuid.UUID) -> ExtensionRequest:
    """Row lock: two reviewers deciding at once are serialised and the second sees the first decision."""
    req = db.scalar(
        select(ExtensionRequest).where(ExtensionRequest.id == request_id).with_for_update(of=ExtensionRequest)
    )
    if req is None:
        raise NotFound()
    db.refresh(req)
    return req


def review_extension(
    db: Session, p: Principal, request_id: uuid.UUID, decision: str, comment: str, counter_due: datetime | None
) -> dict[str, Any]:
    """Instructor (then, for long requests, coordinator) approves, rejects or offers another date."""
    req = _locked_extension(db, request_id)
    a = db.get(Assessment, req.assessment_id)
    assert a is not None
    ctx = section_ctx(db, a.section_id)
    if ctx.institution_id != p.institution_id:
        raise NotFound()
    if req.status == "pending":
        if not can_on_section(p, "extension.approve", ctx):
            raise PermissionDenied()
        role = "instructor"
    elif req.status == "pending_coordinator":
        if not can_on_section(p, "extension.coordinate", ctx):
            raise PermissionDenied("This request needs a course coordinator's decision.")
        role = "coordinator"
    else:
        raise Conflict(f"This request is already {EXTENSION_STATUS_LABEL[req.status].lower()}.", code="INVALID_STATE")
    if len(comment.strip()) < 5:
        raise ValidationFailed("Add a comment of at least 5 characters.", code="COMMENT_REQUIRED")
    if decision == "counter_offered" and (counter_due is None or counter_due <= req.original_due_at):
        raise ValidationFailed("The offered date must be after the current due date.")
    decide(db, p, req, a, role, decision, comment, counter_due)
    return extension_cards(db, [req])[0]


def decide(
    db: Session, p: Principal, req: ExtensionRequest, a: Assessment, role: str, decision: str, comment: str,
    counter_due: datetime | None = None,
) -> None:
    """Record a decision that was checked. A long request that the instructor approves goes on to the coordinator; any
    other decision is final and the student hears about it."""
    req.reviewed_by, req.reviewed_at, req.review_note = p.id, utcnow(), comment.strip()
    if decision == "counter_offered":
        req.status, req.counter_due_at = "countered", counter_due
        _extension_event(req, p, role, "countered", comment, counter_due)
    elif decision == "rejected":
        req.status = "rejected"
        _extension_event(req, p, role, "rejected", comment)
    elif role == "instructor" and req.requires_coordinator:
        req.status = "pending_coordinator"
        _extension_event(req, p, role, "approved_pending_coordinator", comment, req.requested_due_at)
    else:
        _finalize_extension(db, p, req, req.requested_due_at)
        _extension_event(req, p, role, "approved", comment, req.requested_due_at)
    if req.status in ("approved", "rejected", "countered"):
        student = db.get(User, req.student_id)
        label = {"approved": "approved", "rejected": "not approved", "countered": "answered with a new date"}[
            req.status
        ]
        if student is not None:
            notify(
                db,
                student,
                "extension_decision",
                {"title": a.title, "decision_label": label, "comment": comment},
                data={"extension_id": str(req.id)},
                idempotency_key=f"extdec:{req.id}:{len(req.events)}",
            )
    audit(
        db,
        p,
        f"academic.extension_{req.status}",
        "academic",
        f"Extension {req.status} by {role}",
        target_type="extension",
        target_id=req.id,
        meta={"comment": comment[:300]},
    )
    db.flush()


def withdraw_extension(db: Session, p: Principal, request_id: uuid.UUID) -> dict[str, Any]:
    req = _locked_extension(db, request_id)
    if req.student_id != p.id:
        raise PermissionDenied()
    if req.status not in OPEN_EXTENSION_STATES:
        raise Conflict("Only open requests can be withdrawn.", code="INVALID_STATE")
    req.status, req.reviewed_at = "withdrawn", utcnow()
    _extension_event(req, p, "student", "withdrawn")
    audit(
        db,
        p,
        "academic.extension_withdrawn",
        "academic",
        "Extension request withdrawn",
        target_type="extension",
        target_id=req.id,
    )
    db.flush()
    return extension_cards(db, [req])[0]


def advise_extension(
    db: Session, p: Principal, request_id: uuid.UUID, recommendation: str, comment: str
) -> dict[str, Any]:
    """An advisor (assigned student) or the help desk (disputed request) records a review; they never decide.
    The reviewing instructors and coordinators are notified."""
    req = db.get(ExtensionRequest, request_id)
    if req is None or not can_review_extension(db, p, req):
        raise NotFound()
    comment = comment.strip()
    if len(comment) < 5:
        raise ValidationFailed("Add a comment of at least 5 characters.", code="COMMENT_REQUIRED")
    role = "advisor" if advisor_level(db, p, req.student_id) is not None else "support"
    _extension_event(req, p, role, "reviewed", f"[{recommendation}] {comment[:2000]}")
    audit(
        db,
        p,
        "academic.extension_reviewed",
        "academic",
        f"Extension request reviewed by {role}",
        target_type="extension",
        target_id=req.id,
        meta={"recommendation": recommendation},
    )
    a = db.get(Assessment, req.assessment_id)
    student = db.get(User, req.student_id)
    if a is not None:
        reviewers = section_instructors(db, a.section_id)
        if req.requires_coordinator or req.status == "pending_coordinator":
            reviewers += section_coordinators(db, a.section_id)
        label = {"support": "supports the request", "oppose": "does not support the request", "info": "added context"}
        ctx = {
            "title": a.title,
            "course": assessment_course(db, a).code,
            "student": student.full_name if student else "A student",
            "reviewer": p.user.full_name,
            "role": "Academic advisor" if role == "advisor" else "Help desk",
            "recommendation": label[recommendation],
        }
        for r in {u.id: u for u in reviewers}.values():
            notify(
                db,
                r,
                "extension_reviewed",
                ctx,
                data={"extension_id": str(req.id)},
                idempotency_key=f"ext-review:{req.id}:{p.id}:{len(req.events)}",
            )
    db.flush()
    return extension_cards(db, [req])[0]


def advisee_extensions(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.need("student.read_assigned")
    ids = list(
        db.scalars(
            select(AdvisorAssignment.student_id).where(
                AdvisorAssignment.advisor_id == p.id, AdvisorAssignment.active.is_(True)
            )
        )
    )
    if not ids:
        return []
    rows = list(
        db.scalars(
            select(ExtensionRequest)
            .where(ExtensionRequest.student_id.in_(ids), ExtensionRequest.status.in_(OPEN_EXTENSION_STATES))
            .order_by(ExtensionRequest.created_at.desc())
        )
    )
    return extension_cards(db, rows)


def support_disputes(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Disputed extension decisions for the help desk. Viewing is audited."""
    p.need("extension.review")
    p.need("support.read")
    rows = list(
        db.scalars(
            select(ExtensionRequest)
            .join(User, User.id == ExtensionRequest.student_id)
            .where(User.institution_id == p.institution_id, ExtensionRequest.disputed.is_(True))
            .order_by(ExtensionRequest.created_at.desc())
            .limit(100)
        )
    )
    audit(db, p, "read.extension_disputes", "read", "Help desk viewed disputed extensions", meta={"count": len(rows)})
    return extension_cards(db, rows)


# ==================================================================================================
# Business logic for F7 (deadline extensions) and F8 (late policies & submissions).
# ==================================================================================================


NO_PENALTY = PolicyValues("per_day", 0, 0, 0, None)
EXTENSION_STAFF_ROLES = {"coordinator", "admin", "superadmin", "advisor"}  # besides the teachers of the section


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_tz(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _is_enrolled(db: Session, section_id: uuid.UUID, student_id: uuid.UUID) -> bool:
    return (
        db.query(Enrollment)
        .filter(
            Enrollment.section_id == section_id,
            Enrollment.student_id == student_id,
            Enrollment.status == "active",
        )
        .first()
        is not None
    )


def _get_own_assessment(db: Session, assessment_id: uuid.UUID, p: SignedInUser) -> Assessment:
    """The assessment, for a student of its section. A draft is hidden."""
    assessment = get_academic_assessment(db, assessment_id, p)
    if not _is_enrolled(db, assessment.section_id, p.id):
        raise PermissionDenied("You are not enrolled in this assessment's section.")
    if assessment.state in HIDDEN_STATES:
        raise NotFound("Assessment not found.")
    return assessment


def _role_keys(p: SignedInUser) -> set[str]:
    roles = getattr(p, "roles", None) or getattr(p, "role_keys", None) or []
    return {r.lower() if isinstance(r, str) else str(getattr(r, "key", r)).lower() for r in roles}


def _require_staff_for_assessment(db: Session, assessment: Assessment, p: SignedInUser) -> None:
    if not _role_keys(p) & EXTENSION_STAFF_ROLES and p.id not in section_teachers(db, assessment.section, {"instructor"}):
        raise PermissionDenied("Only assigned staff can manage this assessment.")


def effective_due_at(db: Session, assessment: Assessment, student_id: uuid.UUID) -> datetime:
    ov = (
        db.query(DueDateOverride)
        .filter(
            DueDateOverride.assessment_id == assessment.id,
            DueDateOverride.student_id == student_id,
        )
        .first()
    )
    return _ensure_tz(ov.due_at if ov else assessment.due_at)


# ---- F7: Extensions ----

def create_extension_request(
    db: Session, assessment_id: uuid.UUID, data: ExtensionRequestCreate, p: SignedInUser
) -> ExtensionRequest:
    assessment = _get_own_assessment(db, assessment_id, p)

    req_due = _ensure_tz(data.requested_due_at)
    current_due = effective_due_at(db, assessment, p.id)
    if req_due <= current_due:
        raise ValidationFailed("Requested due date must be after your current due date.")

    existing = (
        db.query(ExtensionRequest)
        .filter(
            ExtensionRequest.assessment_id == assessment_id,
            ExtensionRequest.student_id == p.id,
            ExtensionRequest.status.in_(OPEN_EXTENSION_STATES),
        )
        .first()
    )
    if existing:
        raise Conflict("You already have a pending extension request for this assessment.")

    req = open_request(db, academic_principal(db, p), assessment, current_due, req_due, data.reason, [])
    db.commit()
    db.refresh(req)
    return req


def list_my_extensions(db: Session, p: SignedInUser) -> list[ExtensionRequest]:
    return (
        db.query(ExtensionRequest)
        .filter(ExtensionRequest.student_id == p.id)
        .order_by(ExtensionRequest.created_at.desc())
        .all()
    )


def list_assessment_extensions(
    db: Session, assessment_id: uuid.UUID, p: SignedInUser
) -> list[ExtensionRequest]:
    assessment = get_academic_assessment(db, assessment_id, p)
    _require_staff_for_assessment(db, assessment, p)
    return (
        db.query(ExtensionRequest)
        .filter(ExtensionRequest.assessment_id == assessment_id)
        .order_by(ExtensionRequest.created_at.desc())
        .all()
    )


def review_extension_request(
    db: Session, request_id: uuid.UUID, data: ExtensionReview, p: SignedInUser
) -> ExtensionRequest:
    req = db.get(ExtensionRequest, request_id)
    if not req:
        raise NotFound("Extension request not found.")
    assessment = get_academic_assessment(db, req.assessment_id, p, "Extension request not found.")
    _require_staff_for_assessment(db, assessment, p)
    if req.status not in ("pending", "pending_coordinator"):
        raise Conflict(f"Extension request is already {req.status}.")

    # Here one decision is final, also for a long request.
    decide(db, academic_principal(db, p), req, assessment, "coordinator", data.decision, data.review_note)
    db.commit()
    db.refresh(req)
    return req


# ---- F8: Late Policy & Submissions ----

def upsert_late_policy(
    db: Session, assessment_id: uuid.UUID, data: LatePolicyUpsert, p: SignedInUser
) -> LatePolicy:
    assessment = get_academic_assessment(db, assessment_id, p)
    _require_staff_for_assessment(db, assessment, p)

    policy = db.query(LatePolicy).filter(LatePolicy.assessment_id == assessment_id).first()
    if policy:
        policy.mode = "per_day"
        policy.grace_minutes = data.grace_minutes
        policy.penalty_percent_per_day = data.penalty_percent_per_day
        policy.max_penalty_percent = data.max_penalty_percent
        policy.hard_cutoff_hours = data.hard_cutoff_hours
        policy.updated_by = p.id
    else:
        policy = LatePolicy(
            assessment_id=assessment_id,
            grace_minutes=data.grace_minutes,
            penalty_percent_per_day=data.penalty_percent_per_day,
            max_penalty_percent=data.max_penalty_percent,
            hard_cutoff_hours=data.hard_cutoff_hours,
            updated_by=p.id,
        )
        db.add(policy)
    db.commit()
    db.refresh(policy)
    return policy


def submit_work(
    db: Session, assessment_id: uuid.UUID, data: SubmissionCreate, p: SignedInUser
) -> Submission:
    assessment = _get_own_assessment(db, assessment_id, p)

    now = _now()
    due = effective_due_at(db, assessment, p.id)
    # Without a policy of its own, late work is accepted here without a penalty.
    late = evaluate_late(policy_for(db, assessment) if assessment.late_policy else NO_PENALTY, due, now)
    if not late.accepted:
        raise ValidationFailed(f"{late.reason} Submissions are closed.")
    penalty = late.penalty_percent
    sub = (
        db.query(Submission)
        .filter(Submission.assessment_id == assessment_id, Submission.student_id == p.id)
        .first()
    )
    if sub:
        sub.body = data.submission_text
        sub.submitted_at, sub.effective_due_at = now, due
        sub.is_late, sub.late_days = late.is_late, late.late_days
        if not sub.waived:
            sub.penalty_percent = penalty
            if sub.grade:
                sub.grade.adjusted_score = round(sub.grade.raw_score * (1.0 - penalty / 100.0), 2)
    else:
        sub = Submission(
            assessment_id=assessment_id,
            student_id=p.id,
            body=data.submission_text,
            submitted_at=now,
            effective_due_at=due,
            is_late=late.is_late,
            late_days=late.late_days,
            penalty_percent=penalty,
        )
        db.add(sub)
    db.commit()
    db.refresh(sub)
    return sub


def grade_academic_submission(
    db: Session, submission_id: uuid.UUID, data: SubmissionGrade, p: SignedInUser
) -> Submission:
    sub = db.get(Submission, submission_id)
    if not sub:
        raise NotFound("Submission not found.")
    assessment = get_academic_assessment(db, sub.assessment_id, p, "Submission not found.")
    _require_staff_for_assessment(db, assessment, p)

    effective_penalty = 0.0 if sub.waived else sub.penalty_percent
    sub.grade = sub.grade or Grade()
    sub.grade.raw_score = data.raw_score
    sub.grade.adjusted_score = round(data.raw_score * (1.0 - effective_penalty / 100.0), 2)
    sub.grade.feedback = data.feedback.strip()
    sub.grade.graded_by = p.id
    sub.grade.graded_at = _now()
    db.commit()
    db.refresh(sub)
    return sub


def waive_submission_penalty(
    db: Session, submission_id: uuid.UUID, data: PenaltyWaiver, p: SignedInUser
) -> Submission:
    sub = db.get(Submission, submission_id)
    if not sub:
        raise NotFound("Submission not found.")
    assessment = get_academic_assessment(db, sub.assessment_id, p, "Submission not found.")
    _require_staff_for_assessment(db, assessment, p)

    sub.waived, sub.waived_by = True, p.id
    sub.penalty_percent = 0.0
    sub.waiver_reason = data.reason.strip()
    if sub.grade:
        sub.grade.adjusted_score = sub.grade.raw_score
    db.commit()
    db.refresh(sub)
    return sub


# ==================================================================================================
# The exam timetable of the current term (feature 27).
# ==================================================================================================


def _current_term_or_404(db: Session, p: Principal) -> Term:
    term = current_term(db, p.institution_id)
    if term is None:
        raise NotFound("There's no current term. Create one first.")
    return term


def _exam_rows(db: Session, term: Term) -> list[dict[str, Any]]:
    """Exam-type assessments of the term with their session (if scheduled) and enrolled students."""
    rows = db.execute(
        join_section_course(select(Assessment, Course.code, Course.title, ExamSession))
        .outerjoin(ExamSession, ExamSession.assessment_id == Assessment.id)
        .where(Course.term_id == term.id, Assessment.kind == "exam", Assessment.canceled_at.is_(None))
        .order_by(Assessment.due_at)
    ).all()
    members: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    if rows:
        for sid, student in db.execute(
            select(Enrollment.section_id, Enrollment.student_id).where(
                Enrollment.section_id.in_({a.section_id for a, *_ in rows}), Enrollment.status == "active"
            )
        ):
            members[sid].add(student)
    return [
        {
            "assessment": a,
            "course_code": code,
            "course_title": title,
            "session": session,
            "students": members[a.section_id],
        }
        for a, code, title, session in rows
    ]


def _exam_clashes(rows: list[dict[str, Any]], tz_name: str) -> list[dict[str, Any]]:
    """Pairs of scheduled exams sharing students that overlap in time (or fall on the same local day)."""
    tz = zone(tz_name)
    scheduled = [r for r in rows if r["session"] is not None]
    out = []
    for i, a in enumerate(scheduled):
        for b in scheduled[i + 1 :]:
            shared = a["students"] & b["students"]
            if not shared:
                continue
            sa, sb = a["session"], b["session"]
            overlap = sa.starts_at < sb.starts_at + timedelta(
                minutes=sb.duration_minutes
            ) and sb.starts_at < sa.starts_at + timedelta(minutes=sa.duration_minutes)
            if overlap or sa.starts_at.astimezone(tz).date() == sb.starts_at.astimezone(tz).date():
                out.append({"severity": "overlap" if overlap else "same_day", "a": a, "b": b, "shared": len(shared)})
    return out


def exams(db: Session, p: Principal) -> list[dict[str, Any]]:
    """The current term's exam timetable, with clashes marked."""
    p.require("exam.read")
    term = _current_term_or_404(db, p)
    tz_name = institution_timezone(db, p.institution_id)
    tz = zone(tz_name)
    rows = _exam_rows(db, term)
    clash_with: dict[uuid.UUID, str] = {}
    for clash in _exam_clashes(rows, tz_name):
        clash_with.setdefault(clash["a"]["assessment"].id, clash["b"]["course_code"])
        clash_with.setdefault(clash["b"]["assessment"].id, clash["a"]["course_code"])
    invigilators = user_names(db, {uuid.UUID(i) for r in rows if r["session"] for i in r["session"].invigilator_ids})
    out = []
    for r in rows:
        a, session = r["assessment"], r["session"]
        start = (session.starts_at if session else a.due_at).astimezone(tz)
        status = (
            "draft"
            if session is None
            else "clash"
            if a.id in clash_with
            else "published"
            if term.timetable_published_at
            else "scheduled"
        )
        out.append(
            {
                "id": str(a.id),
                "assessmentId": str(a.id),
                "courseCode": r["course_code"],
                "courseName": r["course_title"],
                "title": a.title,
                "date": start.date().isoformat(),
                "startTime": f"{start:%H:%M}",
                "durationMinutes": session.duration_minutes if session else 120,
                "room": session.room if session else "",
                "seats": (session.seats if session and session.seats else len(r["students"])),
                "enrolled": len(r["students"]),
                "invigilators": [
                    invigilators[uuid.UUID(i)]
                    for i in (session.invigilator_ids if session else [])
                    if uuid.UUID(i) in invigilators
                ],
                "status": status,
                "clashWith": clash_with.get(a.id),
                "term": term.name,
            }
        )
    return out


def schedule_exam(db: Session, p: Principal, fields: dict[str, Any]) -> dict[str, Any]:
    """Schedule (or move) an exam sitting inside the term; invigilators are given by name."""
    p.require("exam.manage")
    term = _current_term_or_404(db, p)
    if term.status == "archived":
        raise Conflict("This term is archived and read-only.", code="TERM_ARCHIVED")
    rows = _exam_rows(db, term)
    if fields["assessment_id"]:
        row = next((r for r in rows if r["assessment"].id == fields["assessment_id"]), None)
    else:
        row = next((r for r in rows if r["course_code"] == fields["course_code"] and r["session"] is None), None)
    if row is None:
        raise ValidationFailed(
            "That course has no unscheduled exam this term. Ask the instructor to create one first.",
            code="NO_EXAM_ASSESSMENT",
        )
    tz = zone(institution_timezone(db, p.institution_id))
    try:
        starts = datetime.combine(
            date.fromisoformat(fields["date"]), time.fromisoformat(fields["start_time"]), tzinfo=tz
        )
    except ValueError as exc:
        raise ValidationFailed("Give a valid date and start time.") from exc
    if not term.start_date <= starts.date() <= term.end_date:
        raise ValidationFailed("The exam must be inside the term dates.", code="OUTSIDE_TERM")
    staff = []
    for name in fields["invigilators"]:
        person = db.scalar(
            select(User).where(
                User.institution_id == p.institution_id, func.lower(User.full_name) == name.strip().lower()
            )
        )
        if person is None:
            raise ValidationFailed(f"No staff member called {name!r}.", code="UNKNOWN_INVIGILATOR")
        staff.append(str(person.id))
    a = row["assessment"]
    session = db.scalar(select(ExamSession).where(ExamSession.assessment_id == a.id).with_for_update())
    before = session.starts_at.isoformat() if session else None
    if session is None:
        session = ExamSession(assessment_id=a.id, term_id=term.id)
        db.add(session)
    session.starts_at, session.duration_minutes, session.room = (
        starts,
        fields["duration_minutes"],
        fields["room"].strip(),
    )
    session.seats, session.invigilator_ids, session.scheduled_by = fields["seats"], staff, p.id
    db.flush()
    audit(
        db,
        p,
        "academic.exam_scheduled",
        "academic",
        f"Exam session scheduled for '{a.title}'",
        target_type="assessment",
        target_id=a.id,
        meta={"before": before, "after": starts.isoformat(), "room": session.room},
    )
    return next(x for x in exams(db, p) if x["id"] == str(a.id))


def publish_exam_timetable(db: Session, p: Principal, confirm: bool) -> dict[str, Any]:
    """Publish the term's timetable and notify every student with a scheduled exam. Overlapping clashes must be
    acknowledged (`confirm`)."""
    p.require("exam.manage")
    term = db.scalar(select(Term).where(Term.id == _current_term_or_404(db, p).id).with_for_update())
    assert term is not None
    rows = _exam_rows(db, term)
    if not any(r["session"] for r in rows):
        raise ValidationFailed("Schedule at least one exam before publishing.", code="NOTHING_TO_PUBLISH")
    overlaps = sum(
        1 for c in _exam_clashes(rows, institution_timezone(db, p.institution_id)) if c["severity"] == "overlap"
    )
    if overlaps and not confirm:
        raise AppError(
            f"{overlaps} exam clashes overlap in time for shared students. Resolve them or confirm.",
            code="EXAM_CLASHES",
            status_code=409,
            details={"overlap_clashes": overlaps},
        )
    now = utcnow()
    term.timetable_published_at, term.timetable_published_by = now, p.id
    students = load_users(db, set().union(*(r["students"] for r in rows if r["session"])))
    notified = notify_many(
        db,
        list(students.values()),
        "exam_timetable_published",
        {"term": term.name},
        f"exam-tt:{term.id}:{now.isoformat()}",
        data={"term_id": str(term.id)},
    )
    audit(
        db,
        p,
        "academic.exam_timetable_published",
        "academic",
        f"Exam timetable published for {term.code}",
        target_type="term",
        target_id=term.id,
        meta={"overlap_clashes": overlaps, "students": len(students)},
    )
    return {"ok": True, "publishedAt": iso(now), "notified": notified}
