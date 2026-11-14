"""Cross-course workload balancing (F15): deadline swap requests and coordinator workload views."""

from __future__ import annotations

import uuid
from datetime import datetime, time, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.controllers import workload_math
from app.controllers.controllers import get_setting, record
from app.controllers.data_types import Filters
from app.controllers.domains.assessments import assessments_update
from app.controllers.formatting import (
    _iso,
)
from app.controllers.permissions import (
    Principal,
    can_on_section,
    is_enrolled,
    section_ctx,
    section_ids_stmt,
)
from app.controllers.queries import (
    _coordinator_sections,
    _deadlines_in,
    institution_timezone,
    scoped_sections,
)
from app.models.models import (
    Assessment,
    Course,
    DeadlineChangeRequest,
    Enrollment,
    Grade,
    InstructorAssignment,
    Section,
    Submission,
    User,
)
from app.utils import (
    Conflict,
    NotFound,
    PermissionDenied,
    ValidationFailed,
    utcnow,
    zone,
)
from app.views.schemas import AssessmentPatch


# Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)
def request_swap(db: Session, p: Principal, a: Assessment, proposed: datetime, reason: str) -> DeadlineChangeRequest:
    ctx = section_ctx(db, a.section_id)
    student_ok = p.has_self("deadline_swap.request") and is_enrolled(db, p.id, a.section_id)
    if not (student_ok or can_on_section(p, "assessment.read", ctx)):
        raise PermissionDenied()
    if proposed.tzinfo is None:
        raise ValidationFailed("Include a time zone offset.")
    r = DeadlineChangeRequest(assessment_id=a.id, requested_by=p.id, proposed_due_at=proposed, reason=reason)
    db.add(r)
    db.flush()
    record(
        db,
        "academic.deadline_change_requested",
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="assessment",
        target_id=a.id,
        ip=p.ip,
        summary="Deadline change requested",
    )
    return r


# Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)
def decide_swap(
    db: Session, p: Principal, r: DeadlineChangeRequest, accept: bool, comment: str
) -> DeadlineChangeRequest:
    a = db.get(Assessment, r.assessment_id)
    assert a is not None
    if not can_on_section(p, "deadline_swap.decide", section_ctx(db, a.section_id)):
        raise PermissionDenied()
    if r.status != "open":
        raise Conflict("This request was already decided.")
    if len(comment.strip()) < 5:
        raise ValidationFailed("Add a comment of at least 5 characters.", code="COMMENT_REQUIRED")
    if accept:
        assessments_update(
            db,
            p,
            a,
            AssessmentPatch(
                expected_version=a.version, due_at=r.proposed_due_at, confirm_reschedule=True, confirm_warnings=True
            ),
        )
    r.status, r.decided_by, r.decision_comment = ("accepted" if accept else "declined"), p.id, comment
    db.flush()
    return r


# Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)
def department_workload(db: Session, p: Principal, f: Filters) -> list[dict[str, Any]]:
    tz = zone(institution_timezone(db, p.institution_id))
    sections = scoped_sections(db, p, f, cap="workload.read") or scoped_sections(db, p, f)
    if not sections:
        return []
    w_min = float(get_setting(db, p.institution_id, "clash.major_weight_min"))
    types = list(get_setting(db, p.institution_id, "clash.major_types"))
    rows = db.execute(
        select(Course.code, Course.title, Assessment.kind, Assessment.weight, Assessment.estimated_effort_hours)
        .join(Section, Section.course_id == Course.id)
        .join(Assessment, Assessment.section_id == Section.id)
        .where(
            Section.id.in_(sections),
            Assessment.state == "published",
            Assessment.canceled_at.is_(None),
            Assessment.due_at >= datetime.combine(f.date_from, time(0), tzinfo=tz),
            Assessment.due_at < datetime.combine(f.date_to, time(0), tzinfo=tz),
        )
    ).all()
    agg: dict[str, dict[str, Any]] = {}
    for code, title, kind, weight, hours in rows:
        d = agg.setdefault(
            code, {"course_code": code, "course_title": title, "assessments": 0, "major": 0, "estimated_hours": 0.0}
        )
        d["assessments"] += 1
        d["estimated_hours"] = round(d["estimated_hours"] + hours, 2)
        if float(weight) >= w_min or kind in types:
            d["major"] += 1
    return sorted(agg.values(), key=lambda d: -d["estimated_hours"])


def ui_instructor_workload(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Estimated weekly hours per instructor: timetabled contact hours, 1.5 h preparation per section,
    and 15 minutes per ungraded submission. An estimate for planning, not a time record."""
    secs = set(db.scalars(section_ids_stmt(p, "workload.read"))) | set(
        db.scalars(section_ids_stmt(p, "analytics.read"))
    )
    if not secs:
        raise PermissionDenied()
    per: dict[uuid.UUID, dict[str, Any]] = {}
    for ia in db.scalars(select(InstructorAssignment).where(InstructorAssignment.section_id.in_(secs))):
        u = db.get(User, ia.instructor_id)
        sec = db.get(Section, ia.section_id)
        if u is None or sec is None:
            continue
        d = per.setdefault(
            u.id,
            {
                "instructor": u.full_name,
                "department": u.department or sec.course.department.name,
                "courses": 0,
                "students": 0,
                "pendingGrading": 0,
                "weeklyHours": 0.0,
            },
        )
        d["courses"] += 1
        d["students"] += (
            db.scalar(select(func.count()).where(Enrollment.section_id == sec.id, Enrollment.status == "active")) or 0
        )
        pending = (
            db.scalar(
                select(func.count())
                .select_from(Submission)
                .join(Assessment, Assessment.id == Submission.assessment_id)
                .outerjoin(Grade, Grade.submission_id == Submission.id)
                .where(Assessment.section_id == sec.id, Grade.id.is_(None))
            )
            or 0
        )
        d["pendingGrading"] += pending
        contact = 0.0
        for m in sec.schedule or []:
            try:
                h1, m1 = map(int, str(m["start"]).split(":"))
                h2, m2 = map(int, str(m["end"]).split(":"))
                contact += max(0, (h2 * 60 + m2) - (h1 * 60 + m1)) / 60
            except (KeyError, ValueError):
                continue
        d["weeklyHours"] += contact + 1.5 + pending * 0.25
    out = []
    for d in per.values():
        d["weeklyHours"] = round(d["weeklyHours"], 1)
        d["loadPercent"] = round(100 * d["weeklyHours"] / 40)
        out.append(d)
    return sorted(out, key=lambda d: -d["loadPercent"])


# Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)
def ui_swaps(db: Session, p: Principal) -> list[dict[str, Any]]:
    secs = set(db.scalars(section_ids_stmt(p, "workload.read"))) | set(
        db.scalars(section_ids_stmt(p, "assessment.read"))
    )
    if not secs:
        return []
    window = int(get_setting(db, p.institution_id, "clash.window_hours"))
    out = []
    for r, a, sec in db.execute(
        select(DeadlineChangeRequest, Assessment, Section)
        .join(Assessment, Assessment.id == DeadlineChangeRequest.assessment_id)
        .join(Section, Section.id == Assessment.section_id)
        .where(Assessment.section_id.in_(secs))
        .order_by(DeadlineChangeRequest.created_at.desc())
    ).all():
        who = db.get(User, r.requested_by)
        near = (
            db.execute(
                select(Course.code)
                .join(Section, Section.course_id == Course.id)
                .join(Assessment, Assessment.section_id == Section.id)
                .where(
                    Section.cohort_id == sec.cohort_id,
                    Section.id != sec.id,
                    Assessment.state == "published",
                    Assessment.due_at > r.proposed_due_at - timedelta(hours=window),
                    Assessment.due_at < r.proposed_due_at + timedelta(hours=window),
                )
            )
            .scalars()
            .all()
            if sec.cohort_id
            else []
        )
        out.append(
            {
                "id": str(r.id),
                "courseId": str(sec.id),
                "courseCode": sec.course.code,
                "assessmentTitle": a.title,
                "instructor": who.full_name if who else "",
                "currentDeadline": _iso(a.due_at),
                "requestedDeadline": _iso(r.proposed_due_at),
                "reason": r.reason,
                "status": {"open": "pending", "accepted": "approved"}.get(r.status, "rejected"),
                "conflictsWith": sorted(set(near)),
                "at": _iso(r.created_at),
                "decisionComment": r.decision_comment,
            }
        )
    return out


# Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)
def ui_review_swap(db: Session, p: Principal, swap_id: uuid.UUID, decision: str, comment: str) -> dict[str, Any]:
    r = db.get(DeadlineChangeRequest, swap_id)
    if r is None:
        raise NotFound()
    decide_swap(db, p, r, decision == "approved", comment)
    db.commit()
    return next(x for x in ui_swaps(db, p) if x["id"] == str(swap_id))


def ui_deadline_distribution(db: Session, p: Principal, weeks: int = 8) -> list[dict[str, Any]]:
    secs = _coordinator_sections(db, p)
    tz = zone(p.user.timezone)
    ws = workload_math.week_start(utcnow().astimezone(tz).date())
    start = datetime.combine(ws, time(0), tzinfo=tz)
    out = [
        {
            "week": f"W{i + 1}",
            "weekStart": (ws + timedelta(weeks=i)).isoformat(),
            "assignments": 0,
            "quizzes": 0,
            "exams": 0,
            "projects": 0,
        }
        for i in range(weeks)
    ]
    bucket = {
        "assignment": "assignments",
        "lab": "assignments",
        "quiz": "quizzes",
        "exam": "exams",
        "project": "projects",
        "presentation": "projects",
    }
    for a, _c in _deadlines_in(db, secs, start, start + timedelta(weeks=weeks)):
        i = (a.due_at.astimezone(tz).date() - ws).days // 7
        out[i][bucket.get(a.kind, "assignments")] += 1
    return out
