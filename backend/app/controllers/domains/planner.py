"""Smart study planner (F14) and time tracking per task (F16)."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.controllers import workload_math
from app.controllers.constants import (
    WEEKDAYS,
)
from app.controllers.controllers import get_setting, record
from app.controllers.formatting import (
    _iso,
    _priority,
    _t,
)
from app.controllers.permissions import (
    Principal,
    advisor_level,
    is_enrolled,
)
from app.controllers.queries import (
    _block,
    _timer,
    logged_hours,
    student_items,
)
from app.controllers.services import workload as workload_engine
from app.controllers.workload_math import week_start
from app.models.models import (
    Assessment,
    Course,
    Enrollment,
    Institution,
    Section,
    StudentEstimate,
    StudyBlock,
    StudyPlan,
    TimeEntry,
    User,
    UserPreferences,
)
from app.utils import (
    Conflict,
    NotFound,
    ValidationFailed,
    utcnow,
    zone,
)


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
# Planner business logic: study plan persistence (generate / regenerate /
# accept / move / delete), task timer and manual time entries, weekly time
# summaries. Scheduling itself lives in app/controllers/services.py (STUDY SCHEDULER section).
def class_meetings(db: Session, student: User, start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
    """Timetable: weekly section meetings (institution time zone) as busy intervals."""

    inst = db.get(Institution, student.institution_id)
    tz = zone(inst.timezone if inst else "UTC")
    sections = db.scalars(
        select(Section)
        .join(Enrollment, Enrollment.section_id == Section.id)
        .where(Enrollment.student_id == student.id, Enrollment.status == "active")
    ).all()
    out = []
    d = start.astimezone(tz).date()
    last = end.astimezone(tz).date()
    while d <= last:
        for s in sections:
            for m in s.schedule or []:
                if int(m["weekday"]) == d.weekday():
                    st, en = _t(str(m["start"])), _t(str(m["end"]))
                    assert st and en
                    out.append((datetime.combine(d, st, tzinfo=tz), datetime.combine(d, en, tzinfo=tz)))
        d += timedelta(days=1)
    return out


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
def regenerate(db: Session, student: User, horizon_days: int = 28) -> dict[str, Any]:
    now = utcnow()
    tz = zone(student.timezone)
    prefs = db.get(UserPreferences, student.id) or UserPreferences(user_id=student.id)
    # Remove future suggestions that the student hasn't kept.
    db.execute(
        delete(StudyBlock).where(
            StudyBlock.student_id == student.id,
            StudyBlock.locked.is_(False),
            StudyBlock.status == "suggested",
            StudyBlock.start_at >= now,
        )
    )
    kept = db.scalars(select(StudyBlock).where(StudyBlock.student_id == student.id, StudyBlock.end_at > now)).all()
    kept_hours: dict[uuid.UUID, float] = defaultdict(float)
    for b in kept:
        if b.assessment_id:
            kept_hours[b.assessment_id] += (b.end_at - b.start_at).total_seconds() / 3600
    items = []
    for it in student_items(db, student, now, now + timedelta(days=horizon_days), include_submitted=False):
        if it.source != "assessment" or it.due_at <= now:
            continue
        remaining = it.effort_hours - logged_hours(db, student.id, it.id) - kept_hours.get(it.id, 0.0)
        if remaining > 0:
            items.append(workload_math.PlanItem(it.id, it.title, it.due_at, remaining))
    p = workload_math.PlanPrefs(
        block_minutes=prefs.study_block_minutes or 60,
        study_days=frozenset(prefs.study_days or range(7)),
        window_start=_t(prefs.study_window_start) or time(8),
        window_end=_t(prefs.study_window_end) or time(22),
        quiet_start=_t(prefs.quiet_hours_start),
        quiet_end=_t(prefs.quiet_hours_end),
        daily_max_hours=prefs.daily_available_hours or 4.0,
        buffer_hours=int(get_setting(db, student.institution_id, "studyplan.buffer_hours")),
    )
    busy = class_meetings(db, student, now, now + timedelta(days=horizon_days))
    res = workload_engine.plan(items, p, tz, now, busy, [(b.start_at, b.end_at) for b in kept])
    titles = {i.assessment_id: i.title for i in items}
    unscheduled = [
        {"assessment_id": str(k), "title": titles.get(k, ""), "hours": v} for k, v in res.unscheduled.items()
    ]
    # Each run is recorded as a study plan; the previous active plan is superseded.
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
        blocks_created=len(res.blocks),
        blocks_kept=len(kept),
        unscheduled=unscheduled,
        notes=list(res.notes),
    )
    db.add(plan)
    db.flush()
    for aid, s, e in res.blocks:
        db.add(
            StudyBlock(
                student_id=student.id, plan_id=plan.id, assessment_id=aid, start_at=s, end_at=e, status="suggested"
            )
        )
    db.flush()
    return {
        "plan_id": str(plan.id),
        "created": len(res.blocks),
        "kept": len(kept),
        "unscheduled": unscheduled,
        "notes": res.notes,
    }


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
def accept_block(db: Session, p: Principal, block_id: uuid.UUID) -> StudyBlock:
    b = _block(db, p, block_id)
    b.status, b.locked = "accepted", True
    return b


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
def move_block(db: Session, p: Principal, block_id: uuid.UUID, start: datetime, end: datetime) -> StudyBlock:
    b = _block(db, p, block_id)
    if end <= start or end - start > timedelta(hours=6):
        raise ValidationFailed("A study block must end after it starts and be at most 6 hours.")
    clash = db.scalar(
        select(StudyBlock.id).where(
            StudyBlock.student_id == p.id, StudyBlock.id != b.id, StudyBlock.start_at < end, StudyBlock.end_at > start
        )
    )
    if clash:
        raise Conflict("That time overlaps another study block. Choose a free time.", code="BLOCK_OVERLAP")
    b.start_at, b.end_at, b.locked = start, end, True
    return b


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
def delete_block(db: Session, p: Principal, block_id: uuid.UUID) -> None:
    db.delete(_block(db, p, block_id))


def _ui_block_out(db: Session, b: StudyBlock, tz: ZoneInfo, now: datetime) -> dict[str, Any]:
    a = db.get(Assessment, b.assessment_id) if b.assessment_id else None
    sec = db.get(Section, a.section_id) if a else None
    s, e = b.start_at.astimezone(tz), b.end_at.astimezone(tz)
    return {
        "id": str(b.id),
        "taskId": str(a.id) if a else "",
        "taskTitle": a.title if a else "Study block",
        "courseId": str(sec.id) if sec else "",
        "courseCode": sec.course.code if sec else "",
        "courseColor": sec.course.color if sec else "#64748b",
        "date": s.date().isoformat(),
        "startTime": f"{s:%H:%M}",
        "endTime": f"{e:%H:%M}",
        "type": "review" if a and a.kind in ("quiz", "exam") else "deep_work",
        "priority": _priority(float(a.weight), a.due_at, False, now) if a else "medium",
        "aiGenerated": b.plan_id is not None,
        "accepted": b.status == "accepted",
        "completed": b.status == "accepted" and b.end_at < now,
    }


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
def ui_study_blocks(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require("studyplan.manage")
    now, tz = utcnow(), zone(p.user.timezone)
    rows = db.scalars(
        select(StudyBlock)
        .where(StudyBlock.student_id == p.id, StudyBlock.end_at >= now - timedelta(days=7))
        .order_by(StudyBlock.start_at)
    )
    return [_ui_block_out(db, b, tz, now) for b in rows]


def ui_generate_plan(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require("studyplan.manage")
    regenerate(db, p.user)
    db.commit()
    return ui_study_blocks(db, p)


def ui_accept_block(db: Session, p: Principal, block_id: uuid.UUID) -> dict[str, Any]:
    b = accept_block(db, p, block_id)
    db.commit()
    return _ui_block_out(db, b, zone(p.user.timezone), utcnow())


def ui_move_block(db: Session, p: Principal, block_id: uuid.UUID, day: str, start: str, end: str) -> dict[str, Any]:
    tz = zone(p.user.timezone)
    try:
        d = date.fromisoformat(day)
        s_at = datetime.combine(d, time.fromisoformat(start), tzinfo=tz)
        e_at = datetime.combine(d, time.fromisoformat(end), tzinfo=tz)
    except ValueError as exc:
        raise ValidationFailed("Give a valid date and times.") from exc
    b = move_block(db, p, block_id, s_at, e_at)
    db.commit()
    return _ui_block_out(db, b, tz, utcnow())


def ui_delete_block(db: Session, p: Principal, block_id: uuid.UUID) -> dict[str, Any]:
    delete_block(db, p, block_id)
    db.commit()
    return {"deleted": True}


def _assessment_for_student(db: Session, p: Principal, assessment_id: uuid.UUID | None) -> None:
    if assessment_id is None:
        return
    a = db.get(Assessment, assessment_id)
    if a is None or not is_enrolled(db, p.id, a.section_id):
        raise NotFound("We couldn't find that assessment in your courses.")


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
def start_timer(db: Session, p: Principal, assessment_id: uuid.UUID | None, note: str) -> TimeEntry:
    _assessment_for_student(db, p, assessment_id)
    now = utcnow()
    e = TimeEntry(
        student_id=p.id,
        assessment_id=assessment_id,
        started_at=now,
        last_resumed_at=now,
        state="running",
        source="timer",
        note=note,
    )
    try:
        with db.begin_nested():
            db.add(e)
            db.flush()
    except IntegrityError as exc:
        raise Conflict("A timer is already running. Stop it before starting another.", code="TIMER_RUNNING") from exc
    return e


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
def pause_timer(db: Session, p: Principal, entry_id: uuid.UUID) -> TimeEntry:
    e = _timer(db, p, entry_id)
    if e.state != "running":
        raise Conflict("This timer isn't running.", code="TIMER_STATE")
    now = utcnow()
    assert e.last_resumed_at is not None
    e.accumulated_seconds += int((now - e.last_resumed_at).total_seconds())
    e.state, e.last_resumed_at = "paused", None
    return e


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
def resume_timer(db: Session, p: Principal, entry_id: uuid.UUID) -> TimeEntry:
    e = _timer(db, p, entry_id)
    if e.state != "paused":
        raise Conflict("This timer isn't paused.", code="TIMER_STATE")
    e.state, e.last_resumed_at = "running", utcnow()
    return e


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
def stop_timer(db: Session, p: Principal, entry_id: uuid.UUID) -> TimeEntry:
    e = _timer(db, p, entry_id)
    if e.state == "stopped":
        raise Conflict("This timer is already stopped.", code="TIMER_STATE")
    now = utcnow()
    if e.state == "running" and e.last_resumed_at:
        e.accumulated_seconds += int((now - e.last_resumed_at).total_seconds())
    e.state, e.ended_at, e.last_resumed_at = "stopped", now, None
    return e


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
def manual_entry(
    db: Session, p: Principal, assessment_id: uuid.UUID | None, start: datetime, end: datetime, note: str
) -> TimeEntry:
    _assessment_for_student(db, p, assessment_id)
    if end <= start:
        raise ValidationFailed("The end time must be after the start time.")
    if end - start > timedelta(hours=16):
        raise ValidationFailed("Log at most 16 hours in one entry.")
    if end > utcnow() + timedelta(minutes=5):
        raise ValidationFailed("You can't log time in the future.")
    e = TimeEntry(
        student_id=p.id,
        assessment_id=assessment_id,
        started_at=start,
        ended_at=end,
        accumulated_seconds=int((end - start).total_seconds()),
        state="stopped",
        source="manual",
        note=note,
    )
    db.add(e)
    db.flush()
    return e


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
def weekly_time_summary(db: Session, student: User, week_of: date | None = None) -> dict[str, Any]:
    tz = zone(student.timezone)

    ws = week_start(week_of or utcnow().astimezone(tz).date())
    s = datetime.combine(ws, time(0), tzinfo=tz)
    e = s + timedelta(days=7)
    rows = db.execute(
        select(TimeEntry, Course.code)
        .outerjoin(Assessment, Assessment.id == TimeEntry.assessment_id)
        .outerjoin(Section, Section.id == Assessment.section_id)
        .outerjoin(Course, Course.id == Section.course_id)
        .where(
            TimeEntry.student_id == student.id,
            TimeEntry.state == "stopped",
            TimeEntry.started_at >= s,
            TimeEntry.started_at < e,
        )
    ).all()
    by_course: dict[str, float] = defaultdict(float)
    by_day: dict[str, float] = defaultdict(float)
    for te, code in rows:
        h = te.accumulated_seconds / 3600
        by_course[code or "Unassigned"] += h
        by_day[te.started_at.astimezone(tz).date().isoformat()] += h
    return {
        "week_start": ws,
        "total_hours": round(sum(by_course.values()), 2),
        "by_course": {k: round(v, 2) for k, v in by_course.items()},
        "by_day": {k: round(v, 2) for k, v in sorted(by_day.items())},
        "timezone": student.timezone,
    }


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
def _timer_out(db: Session, t: TimeEntry, tz: ZoneInfo) -> dict[str, Any]:
    a = db.get(Assessment, t.assessment_id) if t.assessment_id else None
    sec = db.get(Section, a.section_id) if a else None
    return {
        "id": str(t.id),
        "taskId": str(a.id) if a else "",
        "taskTitle": a.title if a else (t.note or "General study"),
        "courseCode": sec.course.code if sec else "",
        "date": t.started_at.astimezone(tz).date().isoformat(),
        "minutes": round(t.accumulated_seconds / 60),
        "mode": "focus",
        "completed": t.state == "stopped",
    }


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
def ui_timer_sessions(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require("studyplan.manage")
    tz = zone(p.user.timezone)
    rows = db.scalars(
        select(TimeEntry).where(TimeEntry.student_id == p.id).order_by(TimeEntry.started_at.desc()).limit(200)
    )
    return [_timer_out(db, t, tz) for t in rows]


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
def ui_log_timer(
    db: Session, p: Principal, task_id: str, minutes: int, mode: str, note: str, when: datetime | None = None
) -> dict[str, Any]:
    """Records a finished focus session as a time entry. Break periods aren't study time and aren't stored."""
    p.require("studyplan.manage")
    if mode != "focus":
        return {"stored": False}
    try:
        aid: uuid.UUID | None = uuid.UUID(task_id)
    except (TypeError, ValueError):
        aid = None
    end = min(when, utcnow()) if when is not None else utcnow()
    t = manual_entry(db, p, aid, end - timedelta(minutes=max(1, minutes)), end, note or "Focus session")
    db.commit()
    return _timer_out(db, t, zone(p.user.timezone))


def ui_study_hours(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Hours logged per weekday this week and last week (own time entries and reported effort)."""
    tz = zone(p.user.timezone)
    ws = workload_math.week_start(utcnow().astimezone(tz).date())
    cur: dict[int, float] = defaultdict(float)
    prev: dict[int, float] = defaultdict(float)
    since = datetime.combine(ws - timedelta(days=7), time(0), tzinfo=tz)
    for t in db.scalars(select(TimeEntry).where(TimeEntry.student_id == p.id, TimeEntry.started_at >= since)):
        d = t.started_at.astimezone(tz).date()
        (cur if d >= ws else prev)[d.weekday()] += t.accumulated_seconds / 3600
    return [{"day": WEEKDAYS[i][:3], "hours": round(cur[i], 1), "prev": round(prev[i], 1)} for i in range(7)]


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
def advisee_time_tracking(db: Session, p: Principal, student_id: uuid.UUID, days: int = 28) -> dict[str, Any]:
    """F16 — an Academic Advisor compares an advisee's logged time with the student's own estimates.
    Needs `timelog.read_assigned` and the student's "detail" advisor visibility; every read is audited."""
    p.require("timelog.read_assigned")
    if advisor_level(db, p, student_id) != "detail":
        raise NotFound("This student shares only aggregate information with advisors.")
    student = db.get(User, student_id)
    if student is None:
        raise NotFound()
    now = utcnow()
    since = now - timedelta(days=days)
    logged: dict[uuid.UUID | None, float] = defaultdict(float)
    for e in db.scalars(
        select(TimeEntry).where(
            TimeEntry.student_id == student_id, TimeEntry.state == "stopped", TimeEntry.started_at >= since
        )
    ):
        logged[e.assessment_id] += (e.accumulated_seconds or 0) / 3600
    items = student_items(db, student, since, now + timedelta(days=28))
    rows = []
    seen: set[uuid.UUID] = set()
    for it in items:
        if it.source != "assessment":
            continue
        seen.add(it.id)
        est = db.scalar(
            select(StudentEstimate.hours)
            .where(StudentEstimate.student_id == student_id, StudentEstimate.assessment_id == it.id)
            .order_by(StudentEstimate.created_at.desc())
            .limit(1)
        )
        estimated = float(est) if est is not None else float(it.effort_hours or 0)
        actual = round(logged.get(it.id, 0.0), 2)
        rows.append(
            {
                "assessmentId": str(it.id),
                "title": it.title,
                "courseCode": it.course_code,
                "dueAt": _iso(it.due_at),
                "estimatedHours": round(estimated, 2),
                "estimateSource": "student" if est is not None else "instructor",
                "loggedHours": actual,
                "varianceHours": round(actual - estimated, 2),
                "submitted": it.submitted,
            }
        )
    other = round(sum(v for k, v in logged.items() if k is None or k not in seen), 2)
    record(
        db,
        "read.advisee_time_logs",
        category="read",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="user",
        target_id=student_id,
        ip=p.ip,
        summary="Advisor viewed a student's time logs",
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
