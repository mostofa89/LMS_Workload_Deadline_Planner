"""The study planner (feature 14): study blocks before each deadline, around classes and quiet hours."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session, selectinload

from app.controllers.course_access import Principal
from app.controllers.exceptions import Conflict, NotFound, ValidationFailed
from app.controllers.formatting import parse_hhmm, priority_of, zone
from app.controllers.profile import get_preferences
from app.controllers.queries import institution_timezone, student_work_items
from app.controllers.settings import get_setting
from app.controllers.workload_math import PlanItem, PlanPrefs, plan_study_blocks
from app.database import utcnow
from app.models import Assessment, Enrollment, Section, StudyBlock, StudyPlan, TimeEntry, User


def class_meetings(db: Session, student: User, start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
    """Weekly section meetings (institution time zone) as busy intervals."""
    tz = zone(institution_timezone(db, student.institution_id))
    sections = db.scalars(
        select(Section)
        .join(Enrollment, Enrollment.section_id == Section.id)
        .where(Enrollment.student_id == student.id, Enrollment.status == "active")
    ).all()
    meetings = [m for s in sections for m in (s.schedule or [])]
    out = []
    day, last = start.astimezone(tz).date(), end.astimezone(tz).date()
    while day <= last:
        for m in meetings:
            begin, finish = parse_hhmm(str(m["start"])), parse_hhmm(str(m["end"]))
            if int(m["weekday"]) == day.weekday() and begin and finish:
                out.append((datetime.combine(day, begin, tzinfo=tz), datetime.combine(day, finish, tzinfo=tz)))
        day += timedelta(days=1)
    return out


def block_cards(db: Session, blocks: list[StudyBlock], tz: Any, now: datetime) -> list[dict[str, Any]]:
    """The web UI's `StudyBlock` shape, with assessments and courses loaded in two queries."""
    ids = {b.assessment_id for b in blocks if b.assessment_id}
    rows = (
        {
            a.id: (a, s)
            for a, s in db.execute(
                select(Assessment, Section)
                .join(Section, Section.id == Assessment.section_id)
                .where(Assessment.id.in_(ids))
                .options(selectinload(Section.course))
            )
        }
        if ids
        else {}
    )
    out = []
    for b in blocks:
        a, section = rows.get(b.assessment_id, (None, None)) if b.assessment_id else (None, None)
        start, end = b.start_at.astimezone(tz), b.end_at.astimezone(tz)
        out.append(
            {
                "id": str(b.id),
                "taskId": str(a.id) if a else "",
                "taskTitle": a.title if a else "Study block",
                "courseId": str(section.id) if section else "",
                "courseCode": section.course.code if section else "",
                "courseColor": section.course.color if section else "#64748b",
                "date": start.date().isoformat(),
                "startTime": f"{start:%H:%M}",
                "endTime": f"{end:%H:%M}",
                "type": "review" if a and a.kind in ("quiz", "exam") else "deep_work",
                "priority": priority_of(float(a.weight), a.due_at, False, now) if a else "medium",
                "aiGenerated": b.plan_id is not None,
                "accepted": b.status == "accepted",
                "completed": b.status == "accepted" and b.end_at < now,
            }
        )
    return out


def own_block(db: Session, p: Principal, block_id: uuid.UUID) -> StudyBlock:
    p.need("studyplan.manage")
    block = db.get(StudyBlock, block_id)
    if block is None or block.student_id != p.id:
        raise NotFound()
    return block


def study_blocks(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.need("studyplan.manage")
    now = utcnow()
    blocks = list(
        db.scalars(
            select(StudyBlock)
            .where(StudyBlock.student_id == p.id, StudyBlock.end_at >= now - timedelta(days=7))
            .order_by(StudyBlock.start_at)
        )
    )
    return block_cards(db, blocks, zone(p.user.timezone), now)


def regenerate_plan(db: Session, p: Principal, horizon_days: int = 28) -> dict[str, Any]:
    """Replace unaccepted future suggestions with a fresh plan around classes and kept blocks, for the remaining
    hours of each upcoming assessment (estimate minus time logged and time already planned)."""
    p.need("studyplan.manage")
    student, now = p.user, utcnow()
    prefs = get_preferences(db, p)
    db.execute(
        delete(StudyBlock).where(
            StudyBlock.student_id == student.id,
            StudyBlock.locked.is_(False),
            StudyBlock.status == "suggested",
            StudyBlock.start_at >= now,
        )
    )
    kept = db.scalars(select(StudyBlock).where(StudyBlock.student_id == student.id, StudyBlock.end_at > now)).all()
    planned: dict[uuid.UUID, float] = defaultdict(float)
    for b in kept:
        if b.assessment_id:
            planned[b.assessment_id] += (b.end_at - b.start_at).total_seconds() / 3600
    logged = dict(
        db.execute(
            select(TimeEntry.assessment_id, func.sum(TimeEntry.accumulated_seconds))
            .where(TimeEntry.student_id == student.id)
            .group_by(TimeEntry.assessment_id)
        )
        .tuples()
        .all()
    )
    upcoming = student_work_items(db, [student], now, now + timedelta(days=horizon_days), include_submitted=False)[
        student.id
    ]
    items = []
    for it in upcoming:
        remaining = (
            it.effort_hours - (logged.get(it.id) or 0) / 3600 - planned[it.id] if it.source == "assessment" else 0
        )
        if remaining > 0 and it.due_at > now:
            items.append(PlanItem(it.id, it.title, it.due_at, remaining))
    settings = PlanPrefs(
        block_minutes=prefs.study_block_minutes or 60,
        study_days=frozenset(prefs.study_days or range(7)),
        window_start=parse_hhmm(prefs.study_window_start) or time(8),
        window_end=parse_hhmm(prefs.study_window_end) or time(22),
        quiet_start=parse_hhmm(prefs.quiet_hours_start),
        quiet_end=parse_hhmm(prefs.quiet_hours_end),
        daily_max_hours=prefs.daily_available_hours or 4.0,
        buffer_hours=int(get_setting(db, student.institution_id, "studyplan.buffer_hours")),
    )
    busy = class_meetings(db, student, now, now + timedelta(days=horizon_days))
    result = plan_study_blocks(
        items, settings, zone(student.timezone), now, busy, [(b.start_at, b.end_at) for b in kept]
    )
    titles = {i.assessment_id: i.title for i in items}
    unscheduled = [
        {"assessment_id": str(k), "title": titles.get(k, ""), "hours": v} for k, v in result.unscheduled.items()
    ]
    db.execute(
        update(StudyPlan)
        .where(StudyPlan.student_id == student.id, StudyPlan.status == "active")
        .values(status="superseded")
    )
    plan = StudyPlan(
        student_id=student.id,
        status="active",
        horizon_start=now,
        horizon_end=now + timedelta(days=horizon_days),
        blocks_created=len(result.blocks),
        blocks_kept=len(kept),
        unscheduled=unscheduled,
        notes=list(result.notes),
    )
    db.add(plan)
    db.flush()
    db.add_all(
        StudyBlock(student_id=student.id, plan_id=plan.id, assessment_id=aid, start_at=s, end_at=e, status="suggested")
        for aid, s, e in result.blocks
    )
    db.flush()
    return {
        "plan_id": str(plan.id),
        "created": len(result.blocks),
        "kept": len(kept),
        "unscheduled": unscheduled,
        "notes": result.notes,
    }


def accept_block(db: Session, p: Principal, block_id: uuid.UUID) -> dict[str, Any]:
    block = own_block(db, p, block_id)
    block.status, block.locked = "accepted", True
    db.flush()
    return block_cards(db, [block], zone(p.user.timezone), utcnow())[0]


def move_block(db: Session, p: Principal, block_id: uuid.UUID, day: str, start: str, end: str) -> dict[str, Any]:
    """Move a block (local date and times); it may not overlap another block and becomes kept."""
    block = own_block(db, p, block_id)
    tz = zone(p.user.timezone)
    try:
        when = date.fromisoformat(day)
        start_at = datetime.combine(when, time.fromisoformat(start), tzinfo=tz)
        end_at = datetime.combine(when, time.fromisoformat(end), tzinfo=tz)
    except ValueError as exc:
        raise ValidationFailed("Give a valid date and times.") from exc
    if end_at <= start_at or end_at - start_at > timedelta(hours=6):
        raise ValidationFailed("A study block must end after it starts and be at most 6 hours.")
    overlap = db.scalar(
        select(StudyBlock.id).where(
            StudyBlock.student_id == p.id,
            StudyBlock.id != block.id,
            StudyBlock.start_at < end_at,
            StudyBlock.end_at > start_at,
        )
    )
    if overlap:
        raise Conflict("That time overlaps another study block. Choose a free time.", code="BLOCK_OVERLAP")
    block.start_at, block.end_at, block.locked = start_at, end_at, True
    db.flush()
    return block_cards(db, [block], tz, utcnow())[0]


def delete_block(db: Session, p: Principal, block_id: uuid.UUID) -> dict[str, Any]:
    db.delete(own_block(db, p, block_id))
    return {"deleted": True}
