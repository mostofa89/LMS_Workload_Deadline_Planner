"""Progress and hand-in numbers for the web pages (feature 21)."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.controllers.analytics_data import AnalyticsScope, due_items, scoped_sections
from app.controllers.community import announcements
from app.controllers.course_access import Principal
from app.controllers.exceptions import PermissionDenied
from app.controllers.formatting import iso, zone
from app.controllers.queries import join_section_course, load_users
from app.controllers.risk import risk_for_students
from app.controllers.settings import get_setting
from app.controllers.workload import WEEKDAYS, local_midnight
from app.controllers.workload_math import percentile, week_start
from app.database import utcnow
from app.models import Assessment, Course, Enrollment, Grade, Section, Submission, TimeEntry


def submission_analytics(db: Session, p: Principal) -> dict[str, Any]:
    """On-time / late / missing rates, grade bands, estimated vs actual effort and the weekly trend over the last
    eight weeks, for the caller's analytics scope. Suppressed below the minimum cohort size."""
    if not (p.holds("analytics.read") or p.holds("risk.read")):
        raise PermissionDenied()
    sections = scoped_sections(db, p, "analytics.read") or scoped_sections(db, p, "risk.read")
    rows = due_items(db, p, AnalyticsScope.recent(), sections)
    min_n = int(get_setting(db, p.institution_id, "analytics.min_cohort_size"))
    cohort = len({r["student_id"] for r in rows})
    suppressed = cohort < min_n
    total = len(rows) or 1
    counts = {k: sum(1 for r in rows if r["status"] == k) for k in ("on_time", "late", "missing")}
    leads = [(r["effective_due_at"] - r["submitted_at"]).total_seconds() / 3600 for r in rows if r["submitted_at"]]
    bands = {f"{lo}-{lo + 9 if lo < 90 else 100}": 0 for lo in range(0, 100, 10)}
    for r in rows:
        if r["adjusted_score"] is not None and r["max_marks"]:
            lo = min(90, int(100 * r["adjusted_score"] / r["max_marks"] // 10) * 10)
            bands[f"{lo}-{lo + 9 if lo < 90 else 100}"] += 1
    effort: dict[uuid.UUID, dict[str, Any]] = {}
    for r in rows:
        if r["actual_hours"] is not None:
            e = effort.setdefault(
                r["assessment_id"],
                {
                    "label": f"{r['course_code']} {r['assessment'][:18]}",
                    "estimated": r["estimated_hours"],
                    "actual": [],
                },
            )
            e["actual"].append(r["actual_hours"])
    weeks: dict[date, dict[str, int]] = defaultdict(lambda: {"on_time": 0, "late": 0, "missing": 0})
    for r in rows:
        weeks[r["week"]][r["status"]] += 1
    if suppressed:
        return {
            "suppressed": True,
            "cohortSize": cohort,
            "onTimeRate": 0.0,
            "lateRate": 0.0,
            "missingRate": 0.0,
            "avgCompletionHours": 0.0,
            "gradeDistribution": [],
            "effortComparison": [],
            "submissionTrend": [],
        }
    return {
        "suppressed": False,
        "cohortSize": cohort,
        **{
            key: round(100 * counts[k] / total, 1) if rows else 0.0
            for key, k in (("onTimeRate", "on_time"), ("lateRate", "late"), ("missingRate", "missing"))
        },
        "avgCompletionHours": round(percentile(leads, 50) or 0.0, 1),
        "gradeDistribution": [{"grade": k, "count": v} for k, v in bands.items()],
        "effortComparison": [
            {"week": e["label"], "estimated": e["estimated"], "actual": percentile(e["actual"], 50) or 0}
            for e in effort.values()
        ][:12],
        "submissionTrend": [
            {"week": f"{w:%d %b}", "onTime": c["on_time"], "late": c["late"], "missing": c["missing"]}
            for w, c in sorted(weeks.items())
        ],
    }


def study_hours(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Hours the caller logged per weekday, this week and last week."""
    tz = zone(p.user.timezone)
    first = week_start(utcnow().astimezone(tz).date())
    current: dict[int, float] = defaultdict(float)
    previous: dict[int, float] = defaultdict(float)
    for started, seconds in db.execute(
        select(TimeEntry.started_at, TimeEntry.accumulated_seconds).where(
            TimeEntry.student_id == p.id, TimeEntry.started_at >= local_midnight(first - timedelta(days=7), tz)
        )
    ):
        day = started.astimezone(tz).date()
        (current if day >= first else previous)[day.weekday()] += seconds / 3600
    return [{"day": WEEKDAYS[i][:3], "hours": round(current[i], 1), "prev": round(previous[i], 1)} for i in range(7)]


def monthly_activity(db: Session, p: Principal) -> list[dict[str, Any]]:
    """The caller's logged hours and submissions per month, for the last six months."""
    tz = zone(p.user.timezone)
    today = utcnow().astimezone(tz).date()
    months = []
    for back in range(5, -1, -1):
        year, month = today.year, today.month - back
        while month <= 0:
            year, month = year - 1, month + 12
        months.append(date(year, month, 1))
    start = local_midnight(months[0], tz)
    hours: dict[tuple[int, int], float] = defaultdict(float)
    tasks: dict[tuple[int, int], int] = defaultdict(int)
    for started, seconds in db.execute(
        select(TimeEntry.started_at, TimeEntry.accumulated_seconds).where(
            TimeEntry.student_id == p.id, TimeEntry.started_at >= start
        )
    ):
        local = started.astimezone(tz)
        hours[(local.year, local.month)] += seconds / 3600
    for (submitted,) in db.execute(
        select(Submission.submitted_at).where(Submission.student_id == p.id, Submission.submitted_at >= start)
    ):
        local = submitted.astimezone(tz)
        tasks[(local.year, local.month)] += 1
    return [
        {"month": f"{m:%b}", "hours": round(hours[(m.year, m.month)], 1), "tasks": tasks[(m.year, m.month)]}
        for m in months
    ]


def recent_activity(db: Session, p: Principal) -> list[dict[str, Any]]:
    """The caller's latest submissions, grades and announcements."""
    items: list[dict[str, Any]] = []
    rows = db.execute(
        join_section_course(
            select(Submission, Assessment, Course.code).join(Assessment, Assessment.id == Submission.assessment_id)
        )
        .where(Submission.student_id == p.id)
        .order_by(Submission.submitted_at.desc())
        .limit(10)
    )
    for sub, a, code in rows:
        items.append(
            {
                "id": f"s-{sub.id}",
                "type": "submission",
                "title": f"Submitted {a.title}",
                "course": code,
                "at": iso(sub.submitted_at),
            }
        )
        if sub.grade is not None:
            items.append(
                {
                    "id": f"g-{sub.id}",
                    "type": "grade",
                    "title": f"Graded: {a.title}",
                    "course": code,
                    "at": iso(sub.grade.graded_at),
                }
            )
    for card in announcements(db, p)[:5]:
        items.append(
            {
                "id": f"n-{card['id']}",
                "type": "announcement",
                "title": card["title"],
                "course": card["courseCode"] or "",
                "at": card["at"],
            }
        )
    return sorted(items, key=lambda i: i["at"] or "", reverse=True)[:12]


def department_performance(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Per section in the analytics scope: average score, completion and number of students at elevated or high
    risk. Sections smaller than the minimum cohort are left out."""
    p.need("analytics.read")
    sections = scoped_sections(db, p, "analytics.read")
    if not sections:
        return []
    min_n = int(get_setting(db, p.institution_id, "analytics.min_cohort_size"))
    members: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    for sid, student in db.execute(
        select(Enrollment.section_id, Enrollment.student_id).where(
            Enrollment.section_id.in_(sections), Enrollment.status == "active"
        )
    ):
        members[sid].add(student)
    large = [s for s in sections if len(members[s]) >= min_n]
    if not large:
        return []
    now = utcnow()
    published = dict(
        db.execute(
            select(Assessment.section_id, func.count())
            .where(Assessment.section_id.in_(large), Assessment.state == "published", Assessment.due_at < now)
            .group_by(Assessment.section_id)
        )
        .tuples()
        .all()
    )
    submitted = dict(
        db.execute(
            select(Assessment.section_id, func.count())
            .select_from(Submission)
            .join(Assessment, Assessment.id == Submission.assessment_id)
            .where(Assessment.section_id.in_(large), Assessment.due_at < now)
            .group_by(Assessment.section_id)
        )
        .tuples()
        .all()
    )
    scores = dict(
        db.execute(
            select(Assessment.section_id, func.avg(Grade.adjusted_score * 100.0 / Assessment.max_marks))
            .select_from(Grade)
            .join(Submission, Submission.id == Grade.submission_id)
            .join(Assessment, Assessment.id == Submission.assessment_id)
            .where(Assessment.section_id.in_(large), Assessment.max_marks > 0)
            .group_by(Assessment.section_id)
        )
        .tuples()
        .all()
    )
    students = load_users(db, {u for s in large for u in members[s]})
    risky = {
        sid
        for sid, r in risk_for_students(db, list(students.values()), now).items()
        if r["level"] in ("elevated", "high")
    }
    out = []
    for section in db.scalars(select(Section).where(Section.id.in_(large)).options(selectinload(Section.course))):
        n = len(members[section.id])
        due = published.get(section.id, 0)
        out.append(
            {
                "code": section.course.code,
                "name": section.course.title,
                "avgScore": round(float(scores[section.id]), 1) if scores.get(section.id) is not None else 0.0,
                "completion": round(100 * submitted.get(section.id, 0) / (due * n), 1) if due else 0.0,
                "atRisk": len(members[section.id] & risky),
                "color": section.course.color,
            }
        )
    return out
