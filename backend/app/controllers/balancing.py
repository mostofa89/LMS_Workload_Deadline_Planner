"""Balancing work between courses (feature 15): what instructors carry, requests to move a due date, and deadlines per
week."""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.controllers.assessments import _reschedule
from app.controllers.course_access import Principal, require_section, section_ids_stmt
from app.controllers.course_queries import audit
from app.controllers.exceptions import Conflict, NotFound, PermissionDenied, ValidationFailed
from app.controllers.formatting import iso, parse_hhmm, zone
from app.controllers.queries import teaching, user_names
from app.controllers.settings import get_setting
from app.controllers.workload import coordinated_sections, deadlines_in, local_midnight
from app.controllers.workload_math import week_start
from app.database import utcnow
from app.models import Assessment, Course, DeadlineChangeRequest, Enrollment, Grade, Section, Submission, User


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
