"""What a due date does to the students (feature 13): clashes with other major work, overloaded weeks, better dates."""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.controllers.formatting import deadlines_clash, is_major, zone
from app.controllers.queries import (
    institution_timezone,
    join_section_course,
    load_users,
    student_work_items,
    students_in_sections,
)
from app.controllers.settings import get_setting
from app.controllers.workload_math import WorkItem, daily_hours, level_for, week_start
from app.database import utcnow
from app.models import Assessment, Course, Enrollment, Holiday, User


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
