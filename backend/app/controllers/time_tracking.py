"""Time a student worked on each task (feature 16), and the comparison an advisor may see."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.controllers.course_access import Principal, is_enrolled
from app.controllers.course_queries import audit
from app.controllers.exceptions import NotFound, ValidationFailed
from app.controllers.formatting import iso, zone
from app.controllers.queries import join_section_course, student_work_items
from app.controllers.student_access import advisor_level
from app.database import utcnow
from app.models import Assessment, Course, StudentEstimate, TimeEntry, User


def timer_cards(db: Session, entries: list[TimeEntry], tz: Any) -> list[dict[str, Any]]:
    ids = {e.assessment_id for e in entries if e.assessment_id}
    rows = (
        {
            a.id: (a, code)
            for a, code in db.execute(
                join_section_course(select(Assessment, Course.code)).where(Assessment.id.in_(ids))
            )
        }
        if ids
        else {}
    )
    out = []
    for e in entries:
        a, code = rows.get(e.assessment_id, (None, "")) if e.assessment_id else (None, "")
        out.append(
            {
                "id": str(e.id),
                "taskId": str(a.id) if a else "",
                "taskTitle": a.title if a else (e.note or "General study"),
                "courseCode": code,
                "date": e.started_at.astimezone(tz).date().isoformat(),
                "minutes": round(e.accumulated_seconds / 60),
                "mode": "focus",
                "completed": e.state == "stopped",
            }
        )
    return out


def timer_sessions(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.need("studyplan.manage")
    entries = list(
        db.scalars(
            select(TimeEntry).where(TimeEntry.student_id == p.id).order_by(TimeEntry.started_at.desc()).limit(200)
        )
    )
    return timer_cards(db, entries, zone(p.user.timezone))


def log_timer_session(
    db: Session, p: Principal, task_id: str, minutes: int, mode: str, title: str, when: datetime | None
) -> dict[str, Any]:
    """Store a finished focus session as a time entry (breaks aren't study time and aren't stored)."""
    p.need("timelog.manage")
    if mode != "focus":
        return {"stored": False}
    try:
        assessment_id: uuid.UUID | None = uuid.UUID(task_id)
    except (TypeError, ValueError):
        assessment_id = None
    if assessment_id is not None:
        a = db.get(Assessment, assessment_id)
        if a is None or not is_enrolled(db, p.id, a.section_id):
            raise NotFound("We couldn't find that assessment in your courses.")
    now = utcnow()
    end = min(when, now) if when is not None else now
    if end < now - timedelta(days=30):
        raise ValidationFailed("You can log sessions from the last 30 days.")
    entry = TimeEntry(
        student_id=p.id,
        assessment_id=assessment_id,
        started_at=end - timedelta(minutes=minutes),
        ended_at=end,
        accumulated_seconds=minutes * 60,
        state="stopped",
        source="manual",
        note=title or "Focus session",
    )
    db.add(entry)
    db.flush()
    return timer_cards(db, [entry], zone(p.user.timezone))[0]


def advisee_time_tracking(db: Session, p: Principal, student_id: uuid.UUID, days: int) -> dict[str, Any]:
    """An advisor compares an advisee's logged time with their estimates. Needs the student's "detail"
    visibility; every read is audited."""
    p.need("timelog.read_assigned")
    if advisor_level(db, p, student_id) != "detail":
        raise NotFound("This student shares only aggregate information with advisors.")
    student = db.get(User, student_id)
    if student is None:
        raise NotFound()
    now = utcnow()
    since = now - timedelta(days=days)
    logged: dict[uuid.UUID | None, float] = defaultdict(float)
    for assessment_id, seconds in db.execute(
        select(TimeEntry.assessment_id, func.sum(TimeEntry.accumulated_seconds))
        .where(TimeEntry.student_id == student_id, TimeEntry.state == "stopped", TimeEntry.started_at >= since)
        .group_by(TimeEntry.assessment_id)
    ):
        logged[assessment_id] = (seconds or 0) / 3600
    items = [
        i
        for i in student_work_items(db, [student], since, now + timedelta(days=28))[student.id]
        if i.source == "assessment"
    ]
    latest = (
        select(
            StudentEstimate.assessment_id,
            StudentEstimate.hours,
            func.row_number()
            .over(partition_by=StudentEstimate.assessment_id, order_by=StudentEstimate.created_at.desc())
            .label("rn"),
        )
        .where(StudentEstimate.student_id == student_id)
        .subquery()
    )
    estimates = dict(db.execute(select(latest.c.assessment_id, latest.c.hours).where(latest.c.rn == 1)).tuples().all())
    rows: list[dict[str, Any]] = []
    for it in items:
        own = estimates.get(it.id)
        estimated = float(own) if own is not None else float(it.effort_hours or 0)
        actual = round(logged.get(it.id, 0.0), 2)
        rows.append(
            {
                "assessmentId": str(it.id),
                "title": it.title,
                "courseCode": it.course_code,
                "dueAt": iso(it.due_at),
                "estimatedHours": round(estimated, 2),
                "estimateSource": "student" if own is not None else "instructor",
                "loggedHours": actual,
                "varianceHours": round(actual - estimated, 2),
                "submitted": it.submitted,
            }
        )
    seen = {it.id for it in items}
    other = round(sum(v for k, v in logged.items() if k is None or k not in seen), 2)
    audit(
        db,
        p,
        "read.advisee_time_logs",
        "read",
        "Advisor viewed a student's time logs",
        target_type="user",
        target_id=student_id,
    )
    return {
        "studentId": str(student_id),
        "studentName": student.full_name,
        "periodDays": days,
        "rows": sorted(rows, key=lambda r: r["dueAt"] or ""),
        "totalEstimatedHours": round(sum(r["estimatedHours"] for r in rows), 2),
        "totalLoggedHours": round(sum(r["loggedHours"] for r in rows) + other, 2),
        "otherLoggedHours": other,
    }
