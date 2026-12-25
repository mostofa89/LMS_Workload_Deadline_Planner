"""Business logic for F11 (Personal Workload Dashboard)."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.controllers.exceptions import NotFound, PermissionDenied
from app.models import (
    AdvisorAssignment,
    Assessment,
    Course,
    DueDateOverride,
    Enrollment,
    GuardianLink,
    Section,
    Submission,
    User,
    UserPreferences,
)
from app.views.dashboard_schemas import (
    CourseWorkloadBreakdown,
    DashboardDeadlineItem,
    PersonalDashboardOut,
)
from app.views.schemas import Principal

STAFF_ROLES = {"instructor", "coordinator", "admin", "super_admin", "department_head"}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_tz(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _role_keys(p: Principal) -> set[str]:
    roles = getattr(p, "roles", None) or getattr(p, "role_keys", None) or []
    return {r.lower() if isinstance(r, str) else str(getattr(r, "key", r)).lower() for r in roles}


def _can_view_student_dashboard(db: Session, student_id: uuid.UUID, p: Principal) -> None:
    if p.id == student_id:
        return
    keys = _role_keys(p)
    if keys & STAFF_ROLES:
        student = db.get(User, student_id)
        requester = db.get(User, p.id)
        if student and requester and student.institution_id == requester.institution_id:
            return
        raise PermissionDenied("Cross-institution access is not allowed.")
    if "advisor" in keys:
        link = (
            db.query(AdvisorAssignment)
            .filter(
                AdvisorAssignment.advisor_id == p.id,
                AdvisorAssignment.student_id == student_id,
                AdvisorAssignment.active.is_(True),
            )
            .first()
        )
        if link:
            return
    if "parent" in keys or "guardian" in keys:
        link = (
            db.query(GuardianLink)
            .filter(
                GuardianLink.guardian_id == p.id,
                GuardianLink.student_id == student_id,
                GuardianLink.revoked_at.is_(None),
            )
            .first()
        )
        if link:
            return
    raise PermissionDenied("You do not have permission to view this student's dashboard.")


def _workload_level(hours: float, available: float) -> str:
    if available <= 0:
        return "Overloaded" if hours > 0 else "Light"
    ratio = hours / available
    if ratio < 0.5:
        return "Light"
    if ratio <= 0.85:
        return "Moderate"
    if ratio <= 1.0:
        return "Heavy"
    return "Overloaded"


def get_personal_dashboard(
    db: Session, student_id: uuid.UUID | None, p: Principal
) -> PersonalDashboardOut:
    target_id = student_id or p.id
    if not db.get(User, target_id):
        raise NotFound("Student not found.")
    _can_view_student_dashboard(db, target_id, p)

    now = _now()
    horizon = now + timedelta(days=7)

    prefs = db.get(UserPreferences, target_id)
    available_hours = float(prefs.available_hours_per_week) if prefs else 20.0

    enrollments = (
        db.query(Enrollment)
        .filter(Enrollment.student_id == target_id, Enrollment.status == "active")
        .all()
    )
    section_ids = [e.section_id for e in enrollments]

    if not section_ids:
        return PersonalDashboardOut(
            student_id=target_id,
            as_of=now,
            available_hours_per_week=available_hours,
            estimated_hours_next_7_days=0.0,
            workload_level=_workload_level(0.0, available_hours),
            completion_percent=100.0,
            upcoming_7_days_count=0,
            overdue_count=0,
            upcoming_deadlines=[],
            overdue_deadlines=[],
            by_course=[],
        )

    sections = {s.id: s for s in db.query(Section).filter(Section.id.in_(section_ids)).all()}
    course_ids = list({s.course_id for s in sections.values()})
    courses = {c.id: c for c in db.query(Course).filter(Course.id.in_(course_ids)).all()}

    assessments = (
        db.query(Assessment)
        .filter(Assessment.section_id.in_(section_ids), Assessment.status != "draft")
        .all()
    )
    assessment_ids = [a.id for a in assessments]

    overrides = {
        o.assessment_id: o
        for o in db.query(DueDateOverride)
        .filter(
            DueDateOverride.student_id == target_id,
            DueDateOverride.assessment_id.in_(assessment_ids),
        )
        .all()
    } if assessment_ids else {}

    submitted_ids = {
        s.assessment_id
        for s in db.query(Submission)
        .filter(
            Submission.student_id == target_id,
            Submission.assessment_id.in_(assessment_ids),
        )
        .all()
    } if assessment_ids else set()

    upcoming: list[DashboardDeadlineItem] = []
    overdue: list[DashboardDeadlineItem] = []
    course_stats: dict[uuid.UUID, CourseWorkloadBreakdown] = {}

    for cid, course in courses.items():
        course_stats[cid] = CourseWorkloadBreakdown(
            course_id=cid,
            course_code=course.course_code,
            course_title=course.title,
            total_assessments=0,
            completed_assessments=0,
            estimated_hours_next_7_days=0.0,
        )

    completed_count = 0
    hours_7d = 0.0

    for a in assessments:
        sec = sections.get(a.section_id)
        course = courses.get(sec.course_id) if sec else None
        class_due = _ensure_tz(a.due_at)
        ov = overrides.get(a.id)
        eff_due = _ensure_tz(ov.due_at) if ov else class_due
        is_submitted = a.id in submitted_ids
        is_overdue = (not is_submitted) and (eff_due < now)
        is_upcoming_7d = (not is_submitted) and (now <= eff_due <= horizon)

        if is_submitted:
            completed_count += 1
        if is_upcoming_7d:
            hours_7d += float(a.estimated_effort_hours or 0.0)

        if course and course.id in course_stats:
            stat = course_stats[course.id]
            stat.total_assessments += 1
            if is_submitted:
                stat.completed_assessments += 1
            if is_upcoming_7d:
                stat.estimated_hours_next_7_days += float(a.estimated_effort_hours or 0.0)

        item = DashboardDeadlineItem(
            assessment_id=a.id,
            section_id=a.section_id,
            course_code=course.course_code if course else "",
            title=a.title,
            assessment_type=a.assessment_type,
            effective_due_at=eff_due,
            class_due_at=class_due,
            has_override=ov is not None,
            estimated_effort_hours=float(a.estimated_effort_hours or 0.0),
            submitted=is_submitted,
            is_overdue=is_overdue,
        )
        if is_upcoming_7d:
            upcoming.append(item)
        elif is_overdue:
            overdue.append(item)

    upcoming.sort(key=lambda x: x.effective_due_at)
    overdue.sort(key=lambda x: x.effective_due_at)

    total_count = len(assessments)
    completion_pct = round((completed_count / total_count) * 100.0, 1) if total_count else 100.0

    return PersonalDashboardOut(
        student_id=target_id,
        as_of=now,
        available_hours_per_week=available_hours,
        estimated_hours_next_7_days=round(hours_7d, 2),
        workload_level=_workload_level(hours_7d, available_hours),
        completion_percent=completion_pct,
        upcoming_7_days_count=len(upcoming),
        overdue_count=len(overdue),
        upcoming_deadlines=upcoming,
        overdue_deadlines=overdue,
        by_course=list(course_stats.values()),
    )