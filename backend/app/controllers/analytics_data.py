"""What the analytics, early warning and reports count: due work, and scores over time (features 21 to 23)."""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.controllers.course_access import Principal, section_ids_stmt
from app.controllers.exceptions import ValidationFailed
from app.controllers.formatting import zone
from app.controllers.queries import institution_timezone, join_section_course
from app.controllers.workload import local_midnight
from app.database import utcnow
from app.models import Assessment, Course, DueDateOverride, EffortLog, Enrollment, Grade, Section, Submission

REPORT_MAX_ROWS = 200_000


@dataclass
class AnalyticsScope:
    """Which due items an analytics or report query covers: [date_from, date_to) by effective due date."""

    date_from: date
    date_to: date
    section_id: uuid.UUID | None = None
    student_id: uuid.UUID | None = None
    kind: str | None = None

    @classmethod
    def recent(cls, days_back: int = 56) -> AnalyticsScope:
        today = utcnow().date()
        return cls(today - timedelta(days=days_back), today + timedelta(days=1))

    def check(self) -> None:
        if self.date_to <= self.date_from:
            raise ValidationFailed("The end date must be after the start date.")
        if (self.date_to - self.date_from).days > 400:
            raise ValidationFailed("Choose a range of up to 400 days.")


def scoped_sections(db: Session, p: Principal, cap: str, section_id: uuid.UUID | None = None) -> list[uuid.UUID]:
    stmt = section_ids_stmt(p, cap).where(Course.institution_id == p.institution_id)
    if section_id is not None:
        stmt = stmt.where(Section.id == section_id)
    return list(db.scalars(stmt))


def due_items(
    db: Session, p: Principal, scope: AnalyticsScope, sections: list[uuid.UUID], now: datetime | None = None
) -> list[dict[str, Any]]:
    """One row per (enrolled student, published assessment) whose effective due date is inside the scope and has
    passed: on_time, late or missing, with grade and reported effort. One query."""
    if not sections:
        return []
    now = now or utcnow()
    tz = zone(institution_timezone(db, p.institution_id))
    start, end = local_midnight(scope.date_from, tz), local_midnight(scope.date_to, tz)
    stmt = (
        join_section_course(
            select(Assessment, Course.code, Enrollment.student_id, DueDateOverride.due_at, Submission, EffortLog.hours)
        )
        .join(Enrollment, (Enrollment.section_id == Section.id) & (Enrollment.status == "active"))
        .outerjoin(
            DueDateOverride,
            (DueDateOverride.assessment_id == Assessment.id) & (DueDateOverride.student_id == Enrollment.student_id),
        )
        .outerjoin(
            Submission, (Submission.assessment_id == Assessment.id) & (Submission.student_id == Enrollment.student_id)
        )
        .outerjoin(
            EffortLog, (EffortLog.assessment_id == Assessment.id) & (EffortLog.student_id == Enrollment.student_id)
        )
        .where(
            Section.id.in_(sections),
            Assessment.state == "published",
            Assessment.canceled_at.is_(None),
            Assessment.due_at >= start - timedelta(days=60),
            Assessment.due_at < end,
        )
        .limit(REPORT_MAX_ROWS)
    )
    if scope.kind:
        stmt = stmt.where(Assessment.kind == scope.kind)
    if scope.student_id:
        stmt = stmt.where(Enrollment.student_id == scope.student_id)
    out = []
    for a, code, sid, override, sub, hours in db.execute(stmt):
        due = max(a.due_at, override) if override else a.due_at
        if not (start <= due < end) or due > now:
            continue
        local = due.astimezone(tz).date()
        out.append(
            {
                "assessment_id": a.id,
                "assessment": a.title,
                "kind": a.kind,
                "course_code": code,
                "section_id": a.section_id,
                "student_id": sid,
                "effective_due_at": due,
                "status": "missing" if sub is None else "late" if sub.is_late else "on_time",
                "submitted_at": sub.submitted_at if sub else None,
                "adjusted_score": sub.adjusted_score if sub else None,
                "max_marks": a.max_marks,
                "estimated_hours": a.estimated_effort_hours,
                "actual_hours": hours,
                "week": local - timedelta(days=local.weekday()),
            }
        )
    return out


def period_scores(db: Session, student_ids: list[uuid.UUID], periods: int, days: int) -> dict[uuid.UUID, list[float]]:
    """Average grade % per period (oldest first) for each student, carrying the last value through empty periods."""
    now = utcnow()
    rows: Any = (
        db.execute(
            select(Submission.student_id, Grade.graded_at, Grade.adjusted_score * 100.0 / Assessment.max_marks)
            .join(Submission, Submission.id == Grade.submission_id)
            .join(Assessment, Assessment.id == Submission.assessment_id)
            .where(
                Submission.student_id.in_(student_ids),
                Assessment.max_marks > 0,
                Grade.graded_at >= now - timedelta(days=periods * days),
            )
        )
        if student_ids
        else []
    )
    buckets: dict[uuid.UUID, dict[int, list[float]]] = defaultdict(lambda: defaultdict(list))
    for sid, graded_at, value in rows:
        index = periods - 1 - int((now - graded_at).total_seconds() // (days * 86400))
        if 0 <= index < periods:
            buckets[sid][index].append(float(value))
    out = {}
    for sid in student_ids:
        last, series = 0.0, []
        for i in range(periods):
            values = buckets[sid].get(i)
            last = round(sum(values) / len(values), 1) if values else last
            series.append(last)
        out[sid] = series
    return out
