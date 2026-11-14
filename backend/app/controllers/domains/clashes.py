"""Deadline clash and overload detection (F13)."""

# Clash detection, overload preview and alternative-date suggestions.
#
# Clash (configurable): two or more *major* assessments (weight >= 15% or type
# exam/project by default) for the same students that are due on the same
# local calendar day (institution time zone) OR within `clash.window_hours`
# (default 24; inclusive) of each other.
#
# Alternative-date rule (transparent, documented in-product):
#     candidates = same time of day, each day within +/- suggestion_range_days,
#     after now and after the release date, excluding weekends (configurable)
#     and institution holidays. Rank by: students with a clash (asc), students
#     who would be overloaded that week (asc), distance from the original date
#     (asc), then later-is-better (student-friendly) on ties. Top 3 returned with
#     the numbers behind each.

from __future__ import annotations

import uuid
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.controllers import workload_math
from app.controllers.controllers import get_setting
from app.controllers.data_types import ClashHit
from app.controllers.domains.workload import week_summary
from app.controllers.formatting import (
    _iso,
    clashes,
    is_major,
)
from app.controllers.permissions import (
    Principal,
    section_ids_stmt,
)
from app.controllers.queries import (
    institution_timezone,
    join_section_course,
    section_students,
    student_items,
)
from app.controllers.workload_math import WorkItem
from app.models.models import (
    Assessment,
    ClashRecord,
    Course,
    DueDateOverride,
    Holiday,
    Section,
    Submission,
    User,
)
from app.utils import (
    PermissionDenied,
    utcnow,
    zone,
)


def _clash_settings(db: Session, inst: uuid.UUID) -> tuple[float, list[str], int, str]:
    """The institution's clash rules: minimum weight and types that count as major, window, time zone."""
    return (
        float(get_setting(db, inst, "clash.major_weight_min")),
        list(get_setting(db, inst, "clash.major_types")),
        int(get_setting(db, inst, "clash.window_hours")),
        institution_timezone(db, inst),
    )


def _overrides_and_submissions(
    db: Session, assessment_ids: set[uuid.UUID]
) -> tuple[dict[tuple[uuid.UUID, uuid.UUID], datetime], set[tuple[uuid.UUID, uuid.UUID]]]:
    """Per-student due-date overrides and (assessment, student) pairs that have a submission."""
    ids: set[uuid.UUID | None] = set(assessment_ids) or {None}  # IN () is invalid SQL
    overrides = {
        (o.assessment_id, o.student_id): o.due_at
        for o in db.scalars(select(DueDateOverride).where(DueDateOverride.assessment_id.in_(ids)))
    }
    submitted = {
        (aid, sid)
        for aid, sid in db.execute(
            select(Submission.assessment_id, Submission.student_id).where(Submission.assessment_id.in_(ids))
        ).all()
    }
    return overrides, submitted


def _last_six_months(today: date, tz: ZoneInfo) -> list[tuple[int, int, datetime, datetime]]:
    """(year, month, first instant, first instant of the next month) for this month and the five before it."""
    out = []
    for back in range(5, -1, -1):
        y, m = today.year, today.month - back
        while m <= 0:
            y, m = y - 1, m + 12
        out.append((y, m, datetime(y, m, 1, tzinfo=tz), datetime(y + (m == 12), m % 12 + 1, 1, tzinfo=tz)))
    return out


# Feature F13 / FR-13 — Deadline Clash and Overload Detection (Owner: Member 3)
def workload_find_clashes(
    db: Session, a: Assessment, due_at: datetime | None = None, students: set[uuid.UUID] | None = None
) -> list[ClashHit]:
    inst = a.institution_id
    w_min, types, window, tz_name = _clash_settings(db, inst)
    due = due_at or a.due_at
    if not is_major(a.kind, float(a.weight), w_min, types):
        return []
    students = students if students is not None else section_students(db, a.section_id)
    if not students:
        return []
    lo, hi = due - timedelta(hours=max(window, 48)), due + timedelta(hours=max(window, 48))
    rows = db.execute(
        join_section_course(select(Assessment, Course.code)).where(
            Assessment.id != a.id,
            Assessment.institution_id == inst,
            Assessment.state.in_(("published", "scheduled")),
            Assessment.canceled_at.is_(None),
            Assessment.due_at >= lo,
            Assessment.due_at <= hi,
        )
    ).all()
    hits = []
    for other, code in rows:
        if not is_major(other.kind, float(other.weight), w_min, types):
            continue
        if not clashes(due, other.due_at, window, tz_name):
            continue
        overlap = students & section_students(db, other.section_id)
        if overlap:
            hits.append(ClashHit(other.id, other.title, code, other.due_at, len(overlap)))
    return hits


# Feature F13 / FR-13 — Deadline Clash and Overload Detection (Owner: Member 3)
def overload_preview(
    db: Session, a: Assessment, due_at: datetime | None = None, students: set[uuid.UUID] | None = None
) -> dict[str, int]:
    """How many enrolled students would be heavy/overloaded in the due week
    if this assessment were due at `due_at`."""
    due = due_at or a.due_at
    students = students if students is not None else section_students(db, a.section_id)
    counts = {"heavy": 0, "overloaded": 0, "students": len(students)}
    for sid in students:
        u = db.get(User, sid)
        if u is None:
            continue
        extra = [
            WorkItem(
                "assessment",
                a.id,
                a.title,
                "",
                a.kind,
                float(a.weight),
                due,
                a.release_at,
                a.estimated_effort_hours,
                False,
            )
        ]
        tz = zone(u.timezone)
        s = _week_with_extra(db, u, due.astimezone(tz).date(), extra, a.id)
        if s["level"] in counts:
            counts[s["level"]] += 1
    return counts


def _week_with_extra(db: Session, u: User, d: Any, extra: list[WorkItem], exclude_id: uuid.UUID) -> dict[str, Any]:
    # Exclude the stored version of this assessment so it isn't double counted.
    return week_summary(db, u, d, extra=extra, include_submitted=True, exclude_ids={exclude_id})


# Feature F13 / FR-13 — Deadline Clash and Overload Detection (Owner: Member 3)
def suggest_dates(db: Session, a: Assessment, limit: int = 3) -> list[dict[str, Any]]:
    inst = a.institution_id
    rng = int(get_setting(db, inst, "clash.suggestion_range_days"))
    weekend = set(get_setting(db, inst, "calendar.weekend_days"))
    tz = zone(institution_timezone(db, inst))
    holidays = set(db.scalars(select(Holiday.day).where(Holiday.institution_id == inst)))
    students = section_students(db, a.section_id)
    now = utcnow()
    local_due = a.due_at.astimezone(tz)
    cands: list[dict[str, Any]] = []
    for offset in range(-rng, rng + 1):
        if offset == 0:
            continue
        local = (local_due + timedelta(days=offset)).replace(tzinfo=None)
        cand = local.replace(tzinfo=tz).astimezone(zone("UTC"))
        d = local.date()
        if cand <= now or (a.release_at and cand <= a.release_at):
            continue
        if d.weekday() in weekend or d in holidays:
            continue
        hits = workload_find_clashes(db, a, cand, students)
        clash_students = sum(h.affected_students for h in hits)
        over = overload_preview(db, a, cand, students)["overloaded"]
        cands.append(
            {
                "due_at": cand,
                "clashing_students": clash_students,
                "overloaded_students": over,
                "days_from_original": offset,
            }
        )
    cands.sort(
        key=lambda c: (
            c["clashing_students"],
            c["overloaded_students"],
            abs(c["days_from_original"]),
            -c["days_from_original"],
        )
    )
    for c in cands[:limit]:
        c["reason"] = (
            f"{c['clashing_students']} students with a clash, {c['overloaded_students']} "
            f"overloaded that week, {abs(c['days_from_original'])} days "
            f"{'later' if c['days_from_original'] > 0 else 'earlier'}"
        )
    return cands[:limit]


# Feature F13 / FR-13 — Deadline Clash and Overload Detection (Owner: Member 3)
def term_pass(db: Session, inst: uuid.UUID, run_key: str, now: datetime | None = None) -> int:
    """Scheduled term-wide pass: records every clashing pair of major,
    published assessments due in the next 120 days. Idempotent per run_key."""

    now = now or utcnow()
    if db.scalar(select(ClashRecord.id).where(ClashRecord.run_key == run_key, ClashRecord.institution_id == inst)):
        return 0
    w_min, types, window, tz_name = _clash_settings(db, inst)
    majors = [
        a
        for a in db.scalars(
            select(Assessment)
            .where(
                Assessment.institution_id == inst,
                Assessment.state == "published",
                Assessment.canceled_at.is_(None),
                Assessment.due_at >= now - timedelta(days=1),
                Assessment.due_at < now + timedelta(days=120),
            )
            .order_by(Assessment.due_at)
        )
        if is_major(a.kind, float(a.weight), w_min, types)
    ]
    students = {a.section_id: section_students(db, a.section_id) for a in majors}
    n = 0
    for i, a in enumerate(majors):
        for b in majors[i + 1 :]:
            if b.due_at - a.due_at > timedelta(hours=max(window, 48)):
                break  # sorted by due: nothing later can clash with `a`
            if a.section_id == b.section_id or not clashes(a.due_at, b.due_at, window, tz_name):
                continue
            overlap = len(students[a.section_id] & students[b.section_id])
            if overlap:
                db.add(
                    ClashRecord(
                        institution_id=inst,
                        run_key=run_key,
                        assessment_a_id=a.id,
                        assessment_b_id=b.id,
                        affected_students=overlap,
                        detected_at=now,
                    )
                )
                n += 1
    db.flush()
    return n


# Feature F13 / FR-13 — Deadline Clash and Overload Detection (Owner: Member 3)
def clash_count(db: Session, sections: list[uuid.UUID]) -> dict[str, Any]:
    latest = db.scalar(select(func.max(ClashRecord.run_key)))
    if latest is None or not sections:
        return {"run_key": latest, "pairs": 0}
    n = (
        db.scalar(
            select(func.count())
            .select_from(ClashRecord)
            .join(Assessment, Assessment.id == ClashRecord.assessment_a_id)
            .where(ClashRecord.run_key == latest, Assessment.section_id.in_(sections))
        )
        or 0
    )
    return {"run_key": latest, "pairs": n}


# Feature F13 / FR-13 — Deadline Clash and Overload Detection (Owner: Member 3)
def ui_clashes(db: Session, p: Principal) -> list[dict[str, Any]]:
    tz = zone(p.user.timezone)
    window = int(get_setting(db, p.institution_id, "clash.window_hours"))
    if p.has_self("self.read") and "student" in p.role_keys:
        now = utcnow()
        items = sorted(
            (
                i
                for i in student_items(db, p.user, now, now + timedelta(days=42), include_submitted=False)
                if i.kind != "task"
            ),
            key=lambda i: i.due_at,
        )
        out: list[dict[str, Any]] = []
        for i, a in enumerate(items):
            for b in items[i + 1 :]:
                if (b.due_at - a.due_at).total_seconds() > window * 3600:
                    break
                if a.course_code == b.course_code:
                    continue
                exam = "exam" in (a.kind, b.kind)
                out.append(
                    {
                        "id": f"c-{a.id}-{b.id}",
                        "severity": "critical" if exam or (a.major and b.major) else "high",
                        "title": f"{a.course_code} and {b.course_code} due within {window} h",
                        "type": "exam_clash" if exam else "deadline_24h",
                        "affectedCourses": [a.course_code, b.course_code],
                        "conflictingDeadlines": [
                            {"title": a.title, "dueAt": _iso(a.due_at)},
                            {"title": b.title, "dueAt": _iso(b.due_at)},
                        ],
                        "combinedWorkloadHours": round(a.effort_hours + b.effort_hours, 1),
                        "recommendation": f"Start {a.title} early, or request an extension if both can't fit.",
                        "suggestedAlternativeDates": [],
                    }
                )
        ws = workload_math.week_start(now.astimezone(tz).date())
        for k in range(4):
            wk = week_summary(db, p.user, ws + timedelta(weeks=k))
            if wk["level"] == "overloaded" or wk["stacked"]:
                start = datetime.combine(wk["week_start"], time(0), tzinfo=tz)
                inweek = [i for i in items if start <= i.due_at < start + timedelta(days=7)]
                out.append(
                    {
                        "id": f"w-{wk['week_start']}",
                        "severity": "high" if wk["level"] == "overloaded" else "medium",
                        "title": f"Week of {wk['week_start']:%d %b}: {wk['hours']:.0f} h estimated "
                        f"({wk['major_due_count']} major deadlines)",
                        "type": "excessive_workload" if wk["level"] == "overloaded" else "major_assessments_week",
                        "affectedCourses": sorted({i.course_code for i in inweek}),
                        "conflictingDeadlines": [{"title": i.title, "dueAt": _iso(i.due_at)} for i in inweek],
                        "combinedWorkloadHours": wk["hours"],
                        "recommendation": "Spread the work across the week; your planner can schedule study blocks.",
                        "suggestedAlternativeDates": [],
                    }
                )
        return out
    secs = list(db.scalars(section_ids_stmt(p, "workload.read")))
    if not secs:
        raise PermissionDenied()
    out = []
    for r in db.scalars(
        select(ClashRecord)
        .where(ClashRecord.institution_id == p.institution_id)
        .order_by(ClashRecord.detected_at.desc())
        .limit(200)
    ):
        a, b = db.get(Assessment, r.assessment_a_id), db.get(Assessment, r.assessment_b_id)
        if a is None or b is None or not ({a.section_id, b.section_id} & set(secs)):
            continue
        ca, cb = db.get(Section, a.section_id).course, db.get(Section, b.section_id).course  # type: ignore[union-attr]
        exam = "exam" in (a.kind, b.kind)
        out.append(
            {
                "id": str(r.id),
                "severity": "critical"
                if exam or r.affected_students >= 20
                else "high"
                if r.affected_students >= 5
                else "medium",
                "title": f"{ca.code} {a.title} / {cb.code} {b.title}: {r.affected_students} students affected",
                "type": "exam_clash" if exam else "deadline_24h",
                "affectedCourses": sorted({ca.code, cb.code}),
                "conflictingDeadlines": [
                    {"title": a.title, "dueAt": _iso(a.due_at)},
                    {"title": b.title, "dueAt": _iso(b.due_at)},
                ],
                "combinedWorkloadHours": float(a.estimated_effort_hours + b.estimated_effort_hours),
                "recommendation": r.note or "Ask one instructor to move a deadline (deadline swap).",
                "suggestedAlternativeDates": [],
            }
        )
    return out
