import statistics
import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.controllers.course_access import (
    Principal,
    assessment_or_404,
    ensure_writable,
    is_enrolled,
    require_section,
)
from app.controllers.exceptions import Conflict, NotFound, PermissionDenied
from app.controllers.roles import institution_setting
from app.database import utcnow
from app.models import (
    Assessment,
    EffortLog,
    Enrollment,
    Section,
    StudentEstimate,
    TimeEntry,
    User,
)


def _enrolled_assessment(db: Session, p: Principal, assessment_id: uuid.UUID) -> Assessment:
    a = assessment_or_404(db, p, assessment_id)
    if not (p.has_self("self.read") and is_enrolled(db, p.id, a.section_id)):
        raise PermissionDenied("Only students enrolled in this course have their own estimate.")
    return a


def my_estimate(db: Session, p: Principal, assessment_id: uuid.UUID) -> dict[str, Any]:
    """The student's own estimate (with history) beside the instructor's, their reported and timed hours."""
    a = _enrolled_assessment(db, p, assessment_id)
    rows = db.scalars(
        select(StudentEstimate)
        .where(StudentEstimate.student_id == p.id, StudentEstimate.assessment_id == a.id)
        .order_by(StudentEstimate.created_at.desc(), StudentEstimate.id.desc())
    )
    history = [{"hours": r.hours, "note": r.note, "at": r.created_at} for r in rows]
    reported = db.scalar(
        select(EffortLog.hours).where(EffortLog.student_id == p.id, EffortLog.assessment_id == a.id)
    )
    timed = (
        db.scalar(
            select(func.coalesce(func.sum(TimeEntry.accumulated_seconds), 0)).where(
                TimeEntry.student_id == p.id, TimeEntry.assessment_id == a.id
            )
        )
        or 0
    )
    return {
        "assessment_id": a.id,
        "current": history[0] if history else None,
        "history": history,
        "instructor_hours": float(a.estimated_effort_hours or 0),
        "reported_actual_hours": reported,
        "timer_hours": round(timed / 3600, 2),
    }


def set_my_estimate(
    db: Session, p: Principal, assessment_id: uuid.UUID, hours: float, note: str
) -> dict[str, Any]:
    """Every revision is kept; the instructor's estimate and the workload engine are unchanged."""
    a = _enrolled_assessment(db, p, assessment_id)
    if a.state != "published" or a.canceled_at is not None:
        raise Conflict("You can estimate published assessments only.", code="NOT_PUBLISHED")

    section = db.get(Section, a.section_id)

    if section is None:
        raise NotFound()

    ensure_writable(db, section)

    # Serialize revisions for this enrollment before checking for a duplicate.
    if (
        db.scalar(
            select(Enrollment)
            .where(
                Enrollment.student_id == p.id, Enrollment.section_id == a.section_id, Enrollment.status == "active"
            )
            .with_for_update()
        )
        is None
    ):
        raise NotFound()
    latest = db.scalar(
        select(StudentEstimate)
        .where(StudentEstimate.student_id == p.id, StudentEstimate.assessment_id == a.id)
        .order_by(StudentEstimate.created_at.desc(), StudentEstimate.id.desc())
        .limit(1)
    )
    if latest is None or latest.hours != hours or latest.note != note.strip():
        db.add(
            StudentEstimate(
                assessment_id=a.id,
                student_id=p.id,
                hours=hours,
                note=note.strip()[:300],
                created_at=max(utcnow(), latest.created_at + timedelta(microseconds=1)) if latest else utcnow(),
            )
        )
        db.flush()
    return my_estimate(db, p, assessment_id)


def _latest_active_estimate_hours(db: Session, assessment: Assessment) -> list[float]:
    active_student_ids = (
        select(Enrollment.student_id)
        .join(User, User.id == Enrollment.student_id)
        .where(
            User.status == "active",
            User.institution_id == assessment.section.institution_id,
            Enrollment.section_id == assessment.section_id,
            Enrollment.status == "active",
        )
    )

    latest = (
        select(
            StudentEstimate.hours,
            func.row_number()
            .over(
                partition_by=StudentEstimate.student_id,
                order_by=(StudentEstimate.created_at.desc(), StudentEstimate.id.desc()),
            )
            .label("rn"),
        )
        .where(
            StudentEstimate.assessment_id == assessment.id,
            StudentEstimate.student_id.in_(active_student_ids),
        )
        .subquery()
    )
    return [float(x) for x in db.scalars(select(latest.c.hours).where(latest.c.rn == 1))]


def _build_estimate_summary(assessment: Assessment, hours: list[float], min_n: int) -> dict[str, Any]:
    out: dict[str, Any] = {
        "assessment_id": assessment.id,
        "instructor_hours": float(assessment.estimated_effort_hours or 0),
        "students": len(hours),
        "suppressed": len(hours) < min_n,
        "min_cohort": min_n,
    }
    if hours and not out["suppressed"]:
        out["median_hours"] = round(statistics.median(hours), 1)
        out["mean_hours"] = round(statistics.fmean(hours), 1)
    return out


def estimate_summary(db: Session, p: Principal, assessment_id: uuid.UUID) -> dict[str, Any]:
    """Staff view of students' current estimates: aggregates only, suppressed for small groups."""
    a = assessment_or_404(db, p, assessment_id)
    require_section(db, p, "assessment.read", a.section_id)
    hours = _latest_active_estimate_hours(db, a)
    configured = institution_setting(db, p.institution_id, "analytics.min_cohort_size")
    # Invalid or single-person thresholds must not expose an individual estimate.
    try:
        min_n = int(str(configured))
    except ValueError:
        min_n = 10
    return _build_estimate_summary(a, hours, min_n if min_n >= 2 else 10)
