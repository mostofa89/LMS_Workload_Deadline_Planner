"""Spreading work out: deadline clashes (feature 13), the study planner (feature 14), balancing between courses
(feature 15) and time tracking (feature 16).
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session, selectinload

from app.controllers.assessments import _reschedule, advisor_level, clash_settings
from app.controllers.dashboard import (
    PlanItem,
    PlanPrefs,
    coordinated_sections,
    deadlines_in,
    institution_timezone,
    join_section_course,
    local_midnight,
    plan_study_blocks,
    student_work_items,
    teaching,
    user_names,
    week_start,
    week_summary,
)
from app.controllers.security import (
    Conflict,
    NotFound,
    PermissionDenied,
    Principal,
    ValidationFailed,
    audit,
    deadlines_clash,
    get_preferences,
    get_setting,
    is_enrolled,
    is_major,
    iso,
    parse_hhmm,
    priority_of,
    require_section,
    section_ids_stmt,
    zone,
)
from app.database import utcnow
from app.models import (
    Assessment,
    ClashRecord,
    Course,
    DeadlineChangeRequest,
    Enrollment,
    Grade,
    Section,
    StudentEstimate,
    StudyBlock,
    StudyPlan,
    Submission,
    TimeEntry,
    User,
)


# ==================================================================================================
# Deadlines that clash, for one student and for the sections of the staff (feature 13).
# ==================================================================================================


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


# ==================================================================================================
# Balancing work between courses (feature 15): what instructors carry, requests to move a due date,
# and deadlines per week.
# ==================================================================================================


def instructor_workload(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Estimated weekly hours per instructor: timetabled contact hours, 1.5 h preparation per section and
    15 minutes per ungraded submission (a planning estimate, not a time record)."""
    sections = set(db.scalars(section_ids_stmt(p, "workload.read"))) | set(
        db.scalars(section_ids_stmt(p, "analytics.read"))
    )
    if not sections:
        raise PermissionDenied()
    teachers = teaching()
    assignments = db.execute(
        select(User, Section)
        .select_from(teachers)
        .join(User, User.id == teachers.c.user_id)
        .join(Section, Section.id == teachers.c.section_id)
        .where(teachers.c.section_id.in_(sections))
        .options(selectinload(Section.course).selectinload(Course.department))
    ).all()
    students = dict(
        db.execute(
            select(Enrollment.section_id, func.count())
            .where(Enrollment.section_id.in_(sections), Enrollment.status == "active")
            .group_by(Enrollment.section_id)
        )
        .tuples()
        .all()
    )
    pending = dict(
        db.execute(
            select(Assessment.section_id, func.count())
            .select_from(Submission)
            .join(Assessment, Assessment.id == Submission.assessment_id)
            .outerjoin(Grade, Grade.submission_id == Submission.id)
            .where(Assessment.section_id.in_(sections), Grade.id.is_(None))
            .group_by(Assessment.section_id)
        )
        .tuples()
        .all()
    )
    per: dict[uuid.UUID, dict[str, Any]] = {}
    for user, section in assignments:
        row = per.setdefault(
            user.id,
            {
                "instructor": user.full_name,
                "department": user.department or section.course.department.name,
                "courses": 0,
                "students": 0,
                "pendingGrading": 0,
                "weeklyHours": 0.0,
            },
        )
        contact = 0.0
        for meeting in section.schedule or []:
            begin, finish = parse_hhmm(str(meeting.get("start"))), parse_hhmm(str(meeting.get("end")))
            if begin and finish:
                contact += max(0, (finish.hour * 60 + finish.minute) - (begin.hour * 60 + begin.minute)) / 60
        waiting = pending.get(section.id, 0)
        row["courses"] += 1
        row["students"] += students.get(section.id, 0)
        row["pendingGrading"] += waiting
        row["weeklyHours"] += contact + 1.5 + waiting * 0.25
    out = []
    for row in per.values():
        row["weeklyHours"] = round(row["weeklyHours"], 1)
        row["loadPercent"] = round(100 * row["weeklyHours"] / 40)
        out.append(row)
    return sorted(out, key=lambda r: -r["loadPercent"])


def deadline_swaps(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Deadline-change requests in the caller's sections, with same-cohort deadlines near the proposed date."""
    sections = set(db.scalars(section_ids_stmt(p, "workload.read"))) | set(
        db.scalars(section_ids_stmt(p, "assessment.read"))
    )
    if not sections:
        return []
    return _swap_cards(
        db, p, DeadlineChangeRequest.assessment_id.in_(select(Assessment.id).where(Assessment.section_id.in_(sections)))
    )


def _swap_cards(db: Session, p: Principal, condition: Any) -> list[dict[str, Any]]:
    window = timedelta(hours=int(get_setting(db, p.institution_id, "clash.window_hours")))
    rows = db.execute(
        select(DeadlineChangeRequest, Assessment, Section)
        .join(Assessment, Assessment.id == DeadlineChangeRequest.assessment_id)
        .join(Section, Section.id == Assessment.section_id)
        .where(condition)
        .options(selectinload(Section.course))
        .order_by(DeadlineChangeRequest.created_at.desc())
    ).all()
    names = user_names(db, {r.requested_by for r, _, _ in rows})
    out = []
    for r, a, section in rows:
        near = (
            db.scalars(
                select(Course.code)
                .join(Section, Section.course_id == Course.id)
                .join(Assessment, Assessment.section_id == Section.id)
                .where(
                    Section.cohort_id == section.cohort_id,
                    Section.id != section.id,
                    Assessment.state == "published",
                    Assessment.due_at > r.proposed_due_at - window,
                    Assessment.due_at < r.proposed_due_at + window,
                )
            ).all()
            if section.cohort_id
            else []
        )
        out.append(
            {
                "id": str(r.id),
                "courseId": str(section.id),
                "courseCode": section.course.code,
                "assessmentTitle": a.title,
                "instructor": names.get(r.requested_by, ""),
                "currentDeadline": iso(a.due_at),
                "requestedDeadline": iso(r.proposed_due_at),
                "reason": r.reason,
                "status": {"open": "pending", "accepted": "approved"}.get(r.status, "rejected"),
                "conflictsWith": sorted(set(near)),
                "at": iso(r.created_at),
                "decisionComment": r.decision_comment,
            }
        )
    return out


def review_swap(db: Session, p: Principal, swap_id: uuid.UUID, decision: str, comment: str) -> dict[str, Any]:
    """Approving moves the assessment's due date (students are notified); either way the decision is recorded."""
    swap = db.scalar(select(DeadlineChangeRequest).where(DeadlineChangeRequest.id == swap_id).with_for_update())
    if swap is None:
        raise NotFound()
    a = db.get(Assessment, swap.assessment_id)
    assert a is not None
    require_section(db, p, "deadline_swap.decide", a.section_id)
    if swap.status != "open":
        raise Conflict("This request was already decided.", code="INVALID_STATE")
    if len(comment.strip()) < 5:
        raise ValidationFailed("Add a comment of at least 5 characters.", code="COMMENT_REQUIRED")
    if decision == "approved":
        _reschedule(db, p, a, swap.proposed_due_at)
    swap.status = "accepted" if decision == "approved" else "declined"
    swap.decided_by, swap.decision_comment = p.id, comment.strip()
    audit(
        db,
        p,
        f"academic.deadline_swap_{swap.status}",
        "academic",
        f"Deadline change {swap.status}",
        target_type="assessment",
        target_id=a.id,
    )
    db.flush()
    return _swap_cards(db, p, DeadlineChangeRequest.id == swap.id)[0]


def deadline_distribution(db: Session, p: Principal, weeks: int = 8) -> list[dict[str, Any]]:
    sections = coordinated_sections(db, p)
    tz = zone(p.user.timezone)
    first = week_start(utcnow().astimezone(tz).date())
    out: list[dict[str, Any]] = [
        {
            "week": f"W{i + 1}",
            "weekStart": (first + timedelta(weeks=i)).isoformat(),
            "assignments": 0,
            "quizzes": 0,
            "exams": 0,
            "projects": 0,
        }
        for i in range(weeks)
    ]
    bucket = {"quiz": "quizzes", "exam": "exams", "project": "projects", "presentation": "projects"}
    start = local_midnight(first, tz)
    for a, _ in deadlines_in(db, sections, start, start + timedelta(weeks=weeks)):
        out[(a.due_at.astimezone(tz).date() - first).days // 7][bucket.get(a.kind, "assignments")] += 1
    return out


# ==================================================================================================
# The study planner (feature 14): study blocks before each deadline, around classes and quiet hours.
# ==================================================================================================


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


# ==================================================================================================
# Time a student worked on each task (feature 16), and the comparison an advisor may see.
# ==================================================================================================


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
