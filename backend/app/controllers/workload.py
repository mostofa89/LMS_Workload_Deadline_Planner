"""A student's workload, and the average of the students of a teacher or coordinator (features 11 and 12)."""

from __future__ import annotations

import re
import uuid
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.controllers.course_access import Principal, enrolled_section_ids_stmt, section_ids_stmt
from app.controllers.exceptions import PermissionDenied, ValidationFailed
from app.controllers.formatting import zone
from app.controllers.queries import join_section_course, load_users, student_work_items
from app.controllers.settings import get_setting
from app.controllers.workload_math import WorkItem, daily_hours, distribute, level_for, week_start
from app.database import utcnow
from app.models import Assessment, Course, EffortLog, Enrollment, Section, TimeEntry, User

WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
WORKLOAD_STAFF_SAMPLE = 200  # staff views average over at most this many students


def workload_students(db: Session, p: Principal) -> list[User]:
    """A student sees their own workload; staff see students of the sections they read workload for."""
    if p.has_self("self.read") and "student" in p.role_keys:
        return [p.user]
    sections = list(db.scalars(section_ids_stmt(p, "workload.read")))
    if not sections:
        raise PermissionDenied()
    ids = list(
        db.scalars(
            select(Enrollment.student_id)
            .where(Enrollment.section_id.in_(sections), Enrollment.status == "active")
            .distinct()
            .limit(WORKLOAD_STAFF_SAMPLE)
        )
    )
    return list(load_users(db, ids).values())


def week_start_of(raw: str | None, today: date) -> date:
    """Monday of the week holding `raw` (YYYY-MM-DD), or of this week when not given."""
    if not raw:
        return week_start(today)
    try:
        day = date.fromisoformat(raw)
    except ValueError as exc:
        raise ValidationFailed("Choose a week like 2026-11-09.", code="BAD_WEEK") from exc
    if abs((day - today).days) > 5 * 366:
        raise ValidationFailed("Choose a week within five years of today.", code="BAD_WEEK")
    return week_start(day)


def month_range(raw: str | None, today: date) -> tuple[date, date]:
    """First day of a "YYYY-MM" month (this month when not given) and of the month after it."""
    if not raw:
        first = today.replace(day=1)
    else:
        match = re.fullmatch(r"(\d{4})-(0[1-9]|1[0-2])", raw)
        if match is None or abs(int(match.group(1)) - today.year) > 5:
            raise ValidationFailed("Choose a month like 2026-11.", code="BAD_MONTH")
        first = date(int(match.group(1)), int(match.group(2)), 1)
    return first, (first.replace(day=28) + timedelta(days=4)).replace(day=1)


def local_midnight(day: date, tz: Any) -> datetime:
    return datetime.combine(day, datetime.min.time(), tzinfo=tz)


def workload_day_rows(db: Session, p: Principal, students: list[User], days: list[date]) -> list[dict[str, Any]]:
    """Per day: estimated study hours (mean over `students`), deadlines due, and the daily load level."""
    tz = zone(p.user.timezone)
    spread = int(get_setting(db, p.institution_id, "workload.spread_days"))
    thresholds = get_setting(db, p.institution_id, "workload.daily_thresholds")
    start, end = local_midnight(days[0], tz), local_midnight(days[-1] + timedelta(days=1), tz)
    hours: dict[date, float] = defaultdict(float)
    ratio: dict[date, float] = defaultdict(float)
    due: dict[date, dict[Any, tuple[str, str]]] = defaultdict(dict)
    items_by_student = student_work_items(db, students, start - timedelta(days=1), end, include_submitted=False)
    for s in students:
        items = items_by_student[s.id]
        daily = daily_hours(items, spread, tz)
        available = (s.preferences.daily_available_hours if s.preferences else 0) or 4.0
        for d in days:
            hours[d] += daily.get(d, 0.0)
            ratio[d] += daily.get(d, 0.0) / available
        for it in items:
            due_day = it.due_at.astimezone(tz).date()
            if days[0] <= due_day <= days[-1]:
                due[due_day][it.id] = (it.title, it.course_code)
    n = max(1, len(students))
    return [
        {
            "date": d.isoformat(),
            "day": WEEKDAYS[d.weekday()],
            "hours": round(hours[d] / n, 1),
            "assignments": len(due[d]),
            "courses": sorted({code for _, code in due[d].values()}),
            "deadlines": [t for t, _ in due[d].values()],
            "level": level_for(ratio[d] / n, thresholds),
        }
        for d in days
    ]


def week_summary(db: Session, student: User, week_of: date, items: list[WorkItem]) -> dict[str, Any]:
    """One student's week: hours, ratio to available hours, level, and whether major deadlines stack up."""
    tz = zone(student.timezone)
    start_day = week_start(week_of)
    spread = int(get_setting(db, student.institution_id, "workload.spread_days"))
    daily = daily_hours(items, spread, tz)
    hours = sum(h for d, h in daily.items() if start_day <= d < start_day + timedelta(days=7))
    available = (student.preferences.available_hours_per_week if student.preferences else 0) or 20.0
    start = local_midnight(start_day, tz)
    majors = [it for it in items if it.major and start <= it.due_at < start + timedelta(days=7)]
    ratio = hours / available
    return {
        "week_start": start_day,
        "hours": round(hours, 2),
        "ratio": round(ratio, 4),
        "level": level_for(ratio, get_setting(db, student.institution_id, "workload.thresholds")),
        "major_due_count": len(majors),
        "stacked": len(majors) >= 2,
    }


def deadlines_in(
    db: Session, sections: list[uuid.UUID], start: datetime, end: datetime
) -> list[tuple[Assessment, Course]]:
    return [
        tuple(r)
        for r in db.execute(  # type: ignore[misc]
            join_section_course(select(Assessment, Course)).where(
                Assessment.section_id.in_(sections),
                Assessment.state == "published",
                Assessment.canceled_at.is_(None),
                Assessment.due_at >= start,
                Assessment.due_at < end,
            )
        )
    ]


def coordinated_sections(db: Session, p: Principal) -> list[uuid.UUID]:
    sections = list(db.scalars(section_ids_stmt(p, "workload.read")))
    if not sections:
        raise PermissionDenied()
    return sections


def workload_by_course(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Estimated hours of work due within four weeks either side of today, per course, against hours actually
    logged (timer entries plus reported effort). Staff see the mean per student in their sections."""
    students = workload_students(db, p)
    own = len(students) == 1 and students[0].id == p.id
    sections = (
        list(db.scalars(enrolled_section_ids_stmt(p.id)))
        if own
        else list(db.scalars(section_ids_stmt(p, "workload.read")))
    )
    if not sections:
        return []
    now, ids = utcnow(), [s.id for s in students]
    window = (Assessment.due_at >= now - timedelta(days=28)) & (Assessment.due_at < now + timedelta(days=28))
    estimated = dict(
        db.execute(
            select(Assessment.section_id, func.sum(Assessment.estimated_effort_hours))
            .where(
                Assessment.section_id.in_(sections),
                Assessment.state == "published",
                Assessment.canceled_at.is_(None),
                window,
            )
            .group_by(Assessment.section_id)
        )
        .tuples()
        .all()
    )
    timed = dict(
        db.execute(
            select(Assessment.section_id, func.sum(TimeEntry.accumulated_seconds))
            .join(Assessment, Assessment.id == TimeEntry.assessment_id)
            .where(Assessment.section_id.in_(sections), TimeEntry.student_id.in_(ids))
            .group_by(Assessment.section_id)
        )
        .tuples()
        .all()
    )
    reported = dict(
        db.execute(
            select(Assessment.section_id, func.sum(EffortLog.hours))
            .join(Assessment, Assessment.id == EffortLog.assessment_id)
            .where(Assessment.section_id.in_(sections), EffortLog.student_id.in_(ids))
            .group_by(Assessment.section_id)
        )
        .tuples()
        .all()
    )
    rows: list[dict[str, Any]] = []
    for section in db.scalars(select(Section).where(Section.id.in_(sections)).options(selectinload(Section.course))):
        actual = (timed.get(section.id) or 0) / 3600 + float(reported.get(section.id) or 0)
        rows.append(
            {
                "courseId": str(section.id),
                "courseCode": section.course.code,
                "courseName": section.course.title,
                "courseColor": section.course.color,
                "estimatedHours": round(float(estimated.get(section.id) or 0), 1),
                "actualHours": round(actual / max(1, len(ids)), 1),
                "percentage": 0.0,
            }
        )
    total = sum(r["estimatedHours"] for r in rows) or 1.0
    for r in rows:
        r["percentage"] = round(100 * r["estimatedHours"] / total, 1)
    return sorted(rows, key=lambda r: -r["estimatedHours"])


def workload_cells(db: Session, p: Principal, weeks: int = 4) -> list[dict[str, Any]]:
    """Per day for four weeks from this Monday: estimated hours, deadlines and load level."""
    start = week_start(utcnow().astimezone(zone(p.user.timezone)).date())
    return workload_day_rows(db, p, workload_students(db, p), [start + timedelta(days=i) for i in range(7 * weeks)])


def workload_calendar(db: Session, p: Principal, month: str | None) -> dict[str, Any]:
    first, after = month_range(month, utcnow().astimezone(zone(p.user.timezone)).date())
    students = workload_students(db, p)
    days = [first + timedelta(days=i) for i in range((after - first).days)]
    return {"month": f"{first:%Y-%m}", "students": len(students), "days": workload_day_rows(db, p, students, days)}


def workload_week(db: Session, p: Principal, week: str | None) -> dict[str, Any]:
    """Course x weekday for one week: study hours spread over the days before each deadline, and deadlines."""
    students = workload_students(db, p)
    tz = zone(p.user.timezone)
    first = week_start_of(week, utcnow().astimezone(tz).date())
    spread = int(get_setting(db, p.institution_id, "workload.spread_days"))
    start, end = local_midnight(first, tz), local_midnight(first + timedelta(days=7 + max(spread, 0)), tz)
    hours: dict[str, list[float]] = defaultdict(lambda: [0.0] * 7)
    due: dict[str, list[set[str]]] = defaultdict(lambda: [set() for _ in range(7)])
    for items in student_work_items(db, students, start, end, include_submitted=False).values():
        for it in items:
            for day, value in distribute(it.effort_hours, it.due_at, it.release_at, spread, tz).items():
                if 0 <= (day - first).days < 7:
                    hours[it.course_code][(day - first).days] += value
            offset = (it.due_at.astimezone(tz).date() - first).days
            if 0 <= offset < 7:
                due[it.course_code][offset].add(it.title)
    n = max(1, len(students))
    return {
        "weekStart": first.isoformat(),
        "days": [(first + timedelta(days=i)).isoformat() for i in range(7)],
        "students": len(students),
        "rows": [
            {
                "course": code,
                "hours": [round(x / n, 1) for x in hours[code]],
                "deadlines": [sorted(d) for d in due[code]],
            }
            for code in sorted(set(hours) | set(due))
        ],
    }


def workload_monthly(db: Session, p: Principal) -> dict[str, Any]:
    """Course x month of the calendar year: estimated hours and deadline counts of work due each month."""
    students = workload_students(db, p)
    tz = zone(p.user.timezone)
    year = utcnow().astimezone(tz).year
    hours: dict[str, list[float]] = defaultdict(lambda: [0.0] * 12)
    due: dict[str, list[set[Any]]] = defaultdict(lambda: [set() for _ in range(12)])
    items_by_student = student_work_items(
        db, students, datetime(year, 1, 1, tzinfo=tz), datetime(year + 1, 1, 1, tzinfo=tz)
    )
    for items in items_by_student.values():
        for it in items:
            local = it.due_at.astimezone(tz)
            if local.year == year:
                hours[it.course_code][local.month - 1] += float(it.effort_hours or 0)
                due[it.course_code][local.month - 1].add(it.id)
    n = max(1, len(students))
    return {
        "year": year,
        "students": len(students),
        "rows": [
            {"course": code, "hours": [round(x / n, 1) for x in hours[code]], "deadlines": [len(d) for d in due[code]]}
            for code in sorted(hours)
        ],
    }


def coordinator_calendar(db: Session, p: Principal, month: str | None) -> dict[str, Any]:
    sections = coordinated_sections(db, p)
    tz = zone(p.user.timezone)
    first, after = month_range(month, utcnow().astimezone(tz).date())
    by_day: dict[date, list[dict[str, str]]] = defaultdict(list)
    for a, course in deadlines_in(db, sections, local_midnight(first, tz), local_midnight(after, tz)):
        by_day[a.due_at.astimezone(tz).date()].append({"course": course.code, "title": a.title, "kind": a.kind})
    days = [first + timedelta(days=i) for i in range((after - first).days)]
    return {
        "month": f"{first:%Y-%m}",
        "days": [
            {
                "date": d.isoformat(),
                "count": len(by_day[d]),
                "items": sorted(by_day[d], key=lambda x: (x["course"], x["title"]))[:12],
            }
            for d in days
        ],
    }


def coordinator_heatmap(db: Session, p: Principal, week: str | None) -> list[dict[str, Any]]:
    """Per course: deadlines on each day of one week and in each month of that week's year."""
    sections = coordinated_sections(db, p)
    tz = zone(p.user.timezone)
    first = week_start_of(week, utcnow().astimezone(tz).date())
    rows: dict[str, dict[str, Any]] = {}
    for section in db.scalars(select(Section).where(Section.id.in_(sections)).options(selectinload(Section.course))):
        rows.setdefault(
            section.course.code,
            {
                "course": section.course.code,
                "color": section.course.color,
                "days": [0] * 7,
                "months": [0] * 12,
                "year": first.year,
                "weekStart": first.isoformat(),
            },
        )
    year_start = datetime(first.year, 1, 1, tzinfo=tz)
    for a, course in deadlines_in(db, sections, year_start, datetime(first.year + 1, 1, 1, tzinfo=tz)):
        local = a.due_at.astimezone(tz)
        rows[course.code]["months"][local.month - 1] += 1
        if 0 <= (local.date() - first).days < 7:
            rows[course.code]["days"][(local.date() - first).days] += 1
    return sorted(rows.values(), key=lambda r: r["course"])
