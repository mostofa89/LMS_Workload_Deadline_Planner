"""Deadlines that clash, for one student and for the sections of the staff (feature 13)."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.controllers.course_access import Principal, section_ids_stmt
from app.controllers.deadline_checks import clash_settings
from app.controllers.exceptions import PermissionDenied
from app.controllers.formatting import deadlines_clash, is_major, iso, zone
from app.controllers.queries import join_section_course, student_work_items
from app.controllers.settings import get_setting
from app.controllers.workload import local_midnight, week_summary
from app.controllers.workload_math import week_start
from app.database import utcnow
from app.models import Assessment, ClashRecord, Course, Enrollment


def _clash_card(
    card_id: str,
    severity: str,
    title: str,
    kind: str,
    courses: list[str],
    deadlines: list[tuple[str, datetime]],
    hours: float,
    recommendation: str,
) -> dict[str, Any]:
    return {
        "id": card_id,
        "severity": severity,
        "title": title,
        "type": kind,
        "affectedCourses": courses,
        "conflictingDeadlines": [{"title": t, "dueAt": iso(d)} for t, d in deadlines],
        "combinedWorkloadHours": round(hours, 1),
        "recommendation": recommendation,
        "suggestedAlternativeDates": [],
    }


def clash_alerts(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Students: their own deadline pairs within the clash window and overloaded/stacked weeks (next 6 weeks).
    Staff: the latest term-wide clash records touching their sections."""
    window = int(get_setting(db, p.institution_id, "clash.window_hours"))
    if p.has_self("self.read") and "student" in p.role_keys:
        return _student_clashes(db, p, window)
    sections = set(db.scalars(section_ids_stmt(p, "workload.read")))
    if not sections:
        raise PermissionDenied()
    records = list(
        db.scalars(
            select(ClashRecord)
            .where(ClashRecord.institution_id == p.institution_id)
            .order_by(ClashRecord.detected_at.desc())
            .limit(200)
        )
    )
    ids = {r.assessment_a_id for r in records} | {r.assessment_b_id for r in records}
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
    for r in records:
        if r.assessment_a_id not in rows or r.assessment_b_id not in rows:
            continue
        (a, code_a), (b, code_b) = rows[r.assessment_a_id], rows[r.assessment_b_id]
        if not {a.section_id, b.section_id} & sections:
            continue
        exam = "exam" in (a.kind, b.kind)
        severity = "critical" if exam or r.affected_students >= 20 else "high" if r.affected_students >= 5 else "medium"
        out.append(
            _clash_card(
                str(r.id),
                severity,
                f"{code_a} {a.title} / {code_b} {b.title}: {r.affected_students} students affected",
                "exam_clash" if exam else "deadline_24h",
                sorted({code_a, code_b}),
                [(a.title, a.due_at), (b.title, b.due_at)],
                float(a.estimated_effort_hours + b.estimated_effort_hours),
                r.note or "Ask one instructor to move a deadline (deadline swap).",
            )
        )
    return out


def _student_clashes(db: Session, p: Principal, window: int) -> list[dict[str, Any]]:
    now, tz = utcnow(), zone(p.user.timezone)
    first = week_start(now.astimezone(tz).date())
    all_items = student_work_items(
        db, [p.user], now - timedelta(days=7), now + timedelta(days=42), include_submitted=False
    )[p.id]
    items = sorted((i for i in all_items if i.kind != "task" and i.due_at >= now), key=lambda i: i.due_at)
    out = []
    for n, a in enumerate(items):
        for b in items[n + 1 :]:
            if (b.due_at - a.due_at).total_seconds() > window * 3600:
                break
            if a.course_code == b.course_code:
                continue
            exam = "exam" in (a.kind, b.kind)
            out.append(
                _clash_card(
                    f"c-{a.id}-{b.id}",
                    "critical" if exam or (a.major and b.major) else "high",
                    f"{a.course_code} and {b.course_code} due within {window} h",
                    "exam_clash" if exam else "deadline_24h",
                    [a.course_code, b.course_code],
                    [(a.title, a.due_at), (b.title, b.due_at)],
                    a.effort_hours + b.effort_hours,
                    f"Start {a.title} early, or request an extension if both can't fit.",
                )
            )
    for k in range(4):
        week = week_summary(db, p.user, first + timedelta(weeks=k), all_items)
        if week["level"] == "overloaded" or week["stacked"]:
            start = local_midnight(week["week_start"], tz)
            in_week = [i for i in items if start <= i.due_at < start + timedelta(days=7)]
            overloaded = week["level"] == "overloaded"
            out.append(
                _clash_card(
                    f"w-{week['week_start']}",
                    "high" if overloaded else "medium",
                    f"Week of {week['week_start']:%d %b}: {week['hours']:.0f} h estimated "
                    f"({week['major_due_count']} major deadlines)",
                    "excessive_workload" if overloaded else "major_assessments_week",
                    sorted({i.course_code for i in in_week}),
                    [(i.title, i.due_at) for i in in_week],
                    week["hours"],
                    "Spread the work across the week; your planner can schedule study blocks.",
                )
            )
    return out


def term_clash_pass(db: Session, institution_id: uuid.UUID, run_key: str, now: datetime | None = None) -> int:
    """Worker job: record every clashing pair of major published assessments due in the next 120 days."""
    now = now or utcnow()
    if db.scalar(
        select(ClashRecord.id).where(ClashRecord.run_key == run_key, ClashRecord.institution_id == institution_id)
    ):
        return 0
    min_weight, major_kinds, window, tz_name = clash_settings(db, institution_id)
    majors = [
        a
        for a in db.scalars(
            select(Assessment)
            .where(
                Assessment.institution_id == institution_id,
                Assessment.state == "published",
                Assessment.canceled_at.is_(None),
                Assessment.due_at >= now - timedelta(days=1),
                Assessment.due_at < now + timedelta(days=120),
            )
            .order_by(Assessment.due_at)
        )
        if is_major(a.kind, float(a.weight), min_weight, major_kinds)
    ]
    members: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    if majors:
        for sid, student in db.execute(
            select(Enrollment.section_id, Enrollment.student_id).where(
                Enrollment.section_id.in_({a.section_id for a in majors}), Enrollment.status == "active"
            )
        ):
            members[sid].add(student)
    count = 0
    for n, a in enumerate(majors):
        for b in majors[n + 1 :]:
            if b.due_at - a.due_at > timedelta(hours=max(window, 48)):
                break  # sorted by due date: nothing later can clash with `a`
            if a.section_id == b.section_id or not deadlines_clash(a.due_at, b.due_at, window, tz_name):
                continue
            overlap = len(members[a.section_id] & members[b.section_id])
            if overlap:
                db.add(
                    ClashRecord(
                        institution_id=institution_id,
                        run_key=run_key,
                        assessment_a_id=a.id,
                        assessment_b_id=b.id,
                        affected_students=overlap,
                        detected_at=now,
                    )
                )
                count += 1
    db.flush()
    return count
