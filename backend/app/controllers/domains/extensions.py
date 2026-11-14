"""Deadline extension workflow (F7): requests, review, counter-offers, advice and disputes."""

# Extension workflow.
#
# requested --instructor approve--> approved            (short requests)
# requested --instructor approve--> pending_coordinator (longer than
#           `extensions.coordinator_threshold_days`) --coordinator--> approved
# requested|pending_coordinator --reject--> rejected
# requested|pending_coordinator --counter--> countered --student accept--> approved
#                                                      --student decline--> rejected
# open states --student--> withdrawn
#
# Every decision needs a comment and is appended to the history. Approval
# writes a student-only DueDateOverride, which shifts reminders, workload and
# the late-penalty calculation for that student only.

from __future__ import annotations

import math
import uuid
from collections import defaultdict
from datetime import datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.controllers import ml as ml_mod
from app.controllers import workload_math
from app.controllers.constants import (
    EXTENSION_REVIEW_RECOMMENDATIONS,
    STATUS_LABEL,
    UI_EXT_STATUS,
)
from app.controllers.controllers import get_setting, notify, record
from app.controllers.data_types import Filters
from app.controllers.domains.deadline_calendar import major
from app.controllers.domains.workload import week_summary
from app.controllers.formatting import (
    _file_size,
    _iso,
    _rate,
    format_when,
)
from app.controllers.permissions import (
    Principal,
    advisor_level,
    can_on_section,
    can_review_extension,
    is_enrolled,
    section_ctx,
    section_ids_stmt,
)
from app.controllers.queries import (
    _extensions_course,
    _section_staff,
    _students_in,
    effective_due,
    get,
    institution_timezone,
    scoped_sections,
)
from app.controllers.workload_math import percentile
from app.models.constants import OPEN_STATES
from app.models.models import (
    AdvisorAssignment,
    Assessment,
    DueDateOverride,
    Enrollment,
    ExtensionEvent,
    ExtensionRequest,
    Section,
    StoredFile,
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


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
def extension_stats(db: Session, p: Principal, f: Filters) -> dict[str, Any]:
    tz = zone(institution_timezone(db, p.institution_id))
    sections = scoped_sections(db, p, f)
    min_n = int(get_setting(db, p.institution_id, "analytics.min_cohort_size"))
    if not sections:
        return {"suppressed": True, "cohort_size": 0}
    rows = db.scalars(
        select(ExtensionRequest)
        .join(Assessment, Assessment.id == ExtensionRequest.assessment_id)
        .where(
            Assessment.section_id.in_(sections),
            ExtensionRequest.created_at >= datetime.combine(f.date_from, time(0), tzinfo=tz),
            ExtensionRequest.created_at < datetime.combine(f.date_to, time(0), tzinfo=tz),
        )
    ).all()
    students = len({r.student_id for r in rows})
    by_status: dict[str, int] = defaultdict(int)
    for r in rows:
        by_status[r.status] += 1
    decided = [r for r in rows if r.status in ("approved", "rejected") and r.decided_at]
    turn = [(r.decided_at - r.created_at).total_seconds() / 3600 for r in decided if r.decided_at]
    sup = students < min_n
    approved = by_status.get("approved", 0)
    return {
        "suppressed": sup,
        "cohort_size": students,
        "total": None if sup else len(rows),
        "by_status": None if sup else dict(by_status),
        "approval_rate": None
        if sup
        else {"numerator": approved, "denominator": len(decided), "value": _rate(approved, len(decided))},
        "turnaround_hours": None
        if sup
        else {"median": percentile(turn, 50), "p90": percentile(turn, 90), "n": len(turn)},
    }


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
def _extensions_event(
    req: ExtensionRequest,
    actor: Principal | None,
    role: str,
    action: str,
    comment: str = "",
    due: datetime | None = None,
) -> None:
    req.events.append(
        ExtensionEvent(
            actor_id=actor.id if actor else None,
            actor_role=role,
            action=action,
            comment=comment,
            due_at=due,
            at=utcnow(),
        )
    )


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
def request(
    db: Session, p: Principal, a: Assessment, reason: str, requested_due: datetime, file_ids: list[uuid.UUID]
) -> ExtensionRequest:
    if not (p.has_self("extension.request") and is_enrolled(db, p.id, a.section_id)):
        raise PermissionDenied()
    if a.state != "published" or a.canceled_at is not None:
        raise Conflict("You can only request extensions for published assessments.")
    if db.scalar(
        select(ExtensionRequest.id).where(
            ExtensionRequest.assessment_id == a.id,
            ExtensionRequest.student_id == p.id,
            ExtensionRequest.status.in_(OPEN_STATES),
        )
    ):
        raise Conflict("You already have an open extension request for this assessment.", code="EXTENSION_ALREADY_OPEN")
    current = effective_due(db, a, p.id)
    if requested_due <= current:
        raise ValidationFailed("Choose a date after the current due date.", code="DATE_NOT_LATER")
    if requested_due - a.due_at > timedelta(days=60):
        raise ValidationFailed("Extensions can be at most 60 days.", code="DATE_TOO_FAR")
    threshold = int(get_setting(db, p.institution_id, "extensions.coordinator_threshold_days"))
    req = ExtensionRequest(
        assessment_id=a.id,
        student_id=p.id,
        reason=reason.strip(),
        original_due_at=current,
        requested_due_at=requested_due,
        status="requested",
        requires_coordinator=(requested_due - a.due_at) > timedelta(days=threshold),
        notify_advisor=bool(get_setting(db, p.institution_id, "extensions.notify_advisor")),
        file_ids=[str(f) for f in file_ids],
    )
    db.add(req)
    _extensions_event(req, p, "student", "requested", "", requested_due)
    db.flush()
    course = _extensions_course(db, a)
    recipients = _section_staff(db, a.section_id, "instructor")
    if req.notify_advisor:
        recipients += list(
            db.scalars(
                select(User)
                .join(AdvisorAssignment, AdvisorAssignment.advisor_id == User.id)
                .where(AdvisorAssignment.student_id == p.id, AdvisorAssignment.active.is_(True))
            )
        )
    for r in recipients:
        notify(
            db,
            r,
            "extension_requested",
            {
                "student": p.user.full_name,
                "title": a.title,
                "course": course.code,
                "when": format_when(requested_due, r.timezone),
            },
            data={"extension_id": str(req.id)},
            idempotency_key=f"extreq:{req.id}:{r.id}",
        )
    record(
        db,
        "academic.extension_requested",
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="extension",
        target_id=req.id,
        ip=p.ip,
        summary="Extension requested",
    )
    return req


def _finalize(db: Session, actor: Principal | None, req: ExtensionRequest, due: datetime) -> None:
    a = db.get(Assessment, req.assessment_id)
    assert a is not None
    req.status, req.approved_due_at, req.decided_at = "approved", due, utcnow()
    ov = db.scalar(
        select(DueDateOverride).where(
            DueDateOverride.assessment_id == a.id, DueDateOverride.student_id == req.student_id
        )
    )
    if ov is None:
        ov = DueDateOverride(assessment_id=a.id, student_id=req.student_id)
        db.add(ov)
    ov.due_at, ov.source, ov.extension_id = due, "extension", req.id
    ov.created_by = actor.id if actor else None


def _notify_student(db: Session, req: ExtensionRequest, comment: str) -> None:
    a = db.get(Assessment, req.assessment_id)
    student = db.get(User, req.student_id)
    assert a is not None and student is not None
    label = {"approved": "approved", "rejected": "not approved", "countered": "answered with a new date"}[req.status]
    notify(
        db,
        student,
        "extension_decision",
        {"title": a.title, "decision_label": label, "comment": comment},
        data={"extension_id": str(req.id)},
        idempotency_key=f"extdec:{req.id}:{len(req.events)}",
    )


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
def decide(
    db: Session, p: Principal, req: ExtensionRequest, action: str, comment: str, counter_due: datetime | None
) -> ExtensionRequest:
    # Row lock + re-read: two reviewers deciding at once are serialized and the
    # second sees the first decision (then gets INVALID_STATE), so conflicting
    # decisions can't both commit.
    db.refresh(req, with_for_update={"of": ExtensionRequest})
    a = db.get(Assessment, req.assessment_id)
    assert a is not None
    ctx = section_ctx(db, a.section_id)
    if req.status == "requested":
        if not can_on_section(p, "extension.approve", ctx):
            raise PermissionDenied()
        role = "instructor"
    elif req.status == "pending_coordinator":
        if not can_on_section(p, "extension.coordinate", ctx):
            raise PermissionDenied("This request needs a course coordinator's decision.")
        role = "coordinator"
    else:
        raise Conflict(f"This request is already {STATUS_LABEL[req.status].lower()}.", code="INVALID_STATE")
    if len(comment.strip()) < 5:
        raise ValidationFailed("Add a comment of at least 5 characters.", code="COMMENT_REQUIRED")
    if action == "counter":
        assert counter_due is not None
        if counter_due <= req.original_due_at:
            raise ValidationFailed("The offered date must be after the current due date.")
        req.status, req.counter_due_at = "countered", counter_due
        _extensions_event(req, p, role, "countered", comment, counter_due)
    elif action == "reject":
        req.status, req.decided_at = "rejected", utcnow()
        _extensions_event(req, p, role, "rejected", comment)
    elif action == "approve":
        if role == "instructor" and req.requires_coordinator:
            req.status = "pending_coordinator"
            _extensions_event(req, p, role, "approved_pending_coordinator", comment, req.requested_due_at)
        else:
            _finalize(db, p, req, req.requested_due_at)
            _extensions_event(req, p, role, "approved", comment, req.requested_due_at)
    if req.status in ("approved", "rejected", "countered"):
        _notify_student(db, req, comment)
    record(
        db,
        f"academic.extension_{action}",
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="extension",
        target_id=req.id,
        ip=p.ip,
        summary=f"Extension {req.status} by {role}",
        meta={"comment": comment[:300]},
    )
    db.flush()
    return req


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
def respond_counter(db: Session, p: Principal, req: ExtensionRequest, accept: bool, comment: str) -> ExtensionRequest:
    if req.student_id != p.id:
        raise PermissionDenied()
    db.refresh(req, with_for_update={"of": ExtensionRequest})
    if req.status != "countered":
        raise Conflict("There's no offered date to respond to.", code="INVALID_STATE")
    assert req.counter_due_at is not None
    if accept:
        _finalize(db, p, req, req.counter_due_at)
        _extensions_event(req, p, "student", "accepted_counter", comment, req.counter_due_at)
    else:
        req.status, req.decided_at = "rejected", utcnow()
        _extensions_event(req, p, "student", "declined_counter", comment)
    record(
        db,
        "academic.extension_counter_" + ("accepted" if accept else "declined"),
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="extension",
        target_id=req.id,
        ip=p.ip,
        summary="Student responded to offered date",
    )
    db.flush()
    return req


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
def withdraw(db: Session, p: Principal, req: ExtensionRequest) -> ExtensionRequest:
    if req.student_id != p.id:
        raise PermissionDenied()
    db.refresh(req, with_for_update={"of": ExtensionRequest})  # races with a reviewer's decision
    if req.status not in OPEN_STATES:
        raise Conflict("Only open requests can be withdrawn.", code="INVALID_STATE")
    req.status, req.decided_at = "withdrawn", utcnow()
    _extensions_event(req, p, "student", "withdrawn")
    record(
        db,
        "academic.extension_withdrawn",
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="extension",
        target_id=req.id,
        ip=p.ip,
        summary="Extension request withdrawn",
    )
    db.flush()
    return req


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
def dispute(db: Session, p: Principal, req: ExtensionRequest, comment: str) -> ExtensionRequest:
    if req.student_id != p.id:
        raise PermissionDenied()
    if req.status != "rejected":
        raise Conflict("You can only dispute a decision that wasn't approved.", code="INVALID_STATE")
    req.disputed = True
    _extensions_event(req, p, "student", "disputed", comment)
    record(
        db,
        "academic.extension_disputed",
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="extension",
        target_id=req.id,
        ip=p.ip,
        summary="Extension decision disputed",
    )
    db.flush()
    return req


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
def extension_demand_features(
    db: Session, a: Assessment, tz: ZoneInfo, cache: dict[Any, Any]
) -> tuple[dict[str, Any], int]:
    students = sorted(_students_in(db, [a.section_id]))
    base = ml_mod.effort_features(db, a)
    due_local = a.due_at.astimezone(tz)
    ws = workload_math.week_start(due_local.date())
    start = datetime.combine(ws, datetime.min.time(), tzinfo=tz)
    end = start + timedelta(days=7)
    majors_total = 0
    if students:
        others = db.execute(
            select(Assessment, Enrollment.student_id)
            .join(Enrollment, Enrollment.section_id == Assessment.section_id)
            .where(
                Enrollment.student_id.in_(students),
                Enrollment.status == "active",
                Assessment.id != a.id,
                Assessment.state == "published",
                Assessment.due_at >= start,
                Assessment.due_at < end,
            )
        ).all()
        majors_total = sum(1 for o, _ in others if major(db, o))
    ratios = []
    for sid in students[:8]:
        key = (sid, ws)
        if key not in cache:
            u = db.get(User, sid)
            cache[key] = week_summary(db, u, ws)["ratio"] if u else None
        if cache[key] is not None:
            ratios.append(cache[key])
    feats = {
        "weight": base["weight"],
        "effort_hours": base["instructor_estimate"],
        "days_open": base["days_open"],
        "majors_same_week": majors_total / len(students) if students else 0.0,
        "load_ratio": float(np.mean(ratios)) if ratios else float("nan"),
        "due_weekend": 1.0 if due_local.weekday() >= 5 else 0.0,
        "kind": a.kind,
    }
    return feats, len(students)


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
def extension_demand_rule(f: dict[str, Any]) -> float:
    load = 0.0 if math.isnan(f["load_ratio"]) else f["load_ratio"]
    return 3.0 + 4.0 * f["majors_same_week"] + 6.0 * max(load - 1.0, 0.0)


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
def _extension_out(db: Session, r: ExtensionRequest) -> dict[str, Any]:
    a = db.get(Assessment, r.assessment_id)
    sec = db.get(Section, a.section_id) if a else None
    st = db.get(User, r.student_id)
    events = db.scalars(
        select(ExtensionEvent).where(ExtensionEvent.request_id == r.id).order_by(ExtensionEvent.at)
    ).all()
    names = {
        u.id: u.full_name
        for u in db.scalars(select(User).where(User.id.in_({e.actor_id for e in events if e.actor_id})))
    }
    files = [db.get(StoredFile, uuid.UUID(f)) for f in (r.file_ids or [])]
    doc = next((f for f in files if f is not None), None)
    reviewer = next(
        (
            e
            for e in reversed(events)
            if e.action in ("approve", "reject", "counter", "approved", "rejected", "countered")
        ),
        None,
    )
    return {
        "id": str(r.id),
        "assignmentId": str(r.assessment_id),
        "assignmentTitle": a.title if a else "",
        "courseId": str(sec.id) if sec else "",
        "courseCode": sec.course.code if sec else "",
        "studentId": str(r.student_id),
        "studentName": st.full_name if st else "",
        "originalDeadline": _iso(r.original_due_at),
        "requestedDeadline": _iso(r.requested_due_at),
        "approvedDeadline": _iso(r.approved_due_at or r.counter_due_at),
        "reason": r.reason,
        "supportingDocument": {"name": doc.original_name, "size": _file_size(doc.size_bytes)} if doc else None,
        "status": UI_EXT_STATUS.get(r.status, r.status),
        "stage": r.status,
        "submittedAt": _iso(r.created_at),
        "reviewedBy": names.get(reviewer.actor_id) if reviewer and reviewer.actor_id else None,
        "reviewedAt": _iso(r.decided_at),
        "comments": [
            {
                "author": names.get(e.actor_id, "System") if e.actor_id else "System",
                "role": e.actor_role,
                "text": e.comment,
                "at": _iso(e.at),
            }
            for e in events
            if e.comment
        ],
        "penaltyWaived": r.status == "approved",
        "history": [
            {
                "event": e.action.replace("_", " "),
                "at": _iso(e.at),
                "actor": names.get(e.actor_id, "System") if e.actor_id else "System",
            }
            for e in events
        ],
    }


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
def ui_extensions(db: Session, p: Principal) -> list[dict[str, Any]]:
    staff = list(db.scalars(section_ids_stmt(p, "extension.read")))
    if not staff and not p.has_self("extension.request"):
        raise PermissionDenied()
    cond = ExtensionRequest.student_id == p.id
    if staff:
        cond = or_(cond, Assessment.section_id.in_(staff))
    rows = db.scalars(
        select(ExtensionRequest)
        .join(Assessment, Assessment.id == ExtensionRequest.assessment_id)
        .where(cond, Assessment.institution_id == p.institution_id)
        .order_by(ExtensionRequest.created_at.desc())
        .limit(500)
    ).all()
    return [_extension_out(db, r) for r in rows]


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
def ui_advisee_extensions(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require("student.read_assigned")
    ids = list(
        db.scalars(
            select(AdvisorAssignment.student_id).where(
                AdvisorAssignment.advisor_id == p.id, AdvisorAssignment.active.is_(True)
            )
        )
    )
    if not ids:
        return []
    rows = db.scalars(
        select(ExtensionRequest)
        .where(
            ExtensionRequest.student_id.in_(ids),
            ExtensionRequest.status.in_(("requested", "pending_coordinator", "countered")),
        )
        .order_by(ExtensionRequest.created_at.desc())
    ).all()
    return [_extension_out(db, r) for r in rows if advisor_level(db, p, r.student_id) is not None]


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
def ui_create_extension(
    db: Session, p: Principal, assessment_id: uuid.UUID, reason: str, requested: datetime, file_ids: list[uuid.UUID]
) -> dict[str, Any]:
    a = get(db, assessment_id)
    r = request(db, p, a, reason, requested, file_ids)
    db.commit()
    return _extension_out(db, r)


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
def ui_review_extension(
    db: Session, p: Principal, request_id: uuid.UUID, decision: str, comment: str, approved: datetime | None
) -> dict[str, Any]:
    r = db.get(ExtensionRequest, request_id)
    if r is None:
        raise NotFound()
    action = {"approved": "approve", "rejected": "reject", "counter_offered": "counter"}[decision]
    r = decide(db, p, r, action, comment, approved if action == "counter" else None)
    db.commit()
    return _extension_out(db, r)


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
def ui_withdraw_extension(db: Session, p: Principal, request_id: uuid.UUID) -> dict[str, Any]:
    r = db.get(ExtensionRequest, request_id)
    if r is None:
        raise NotFound()
    r = withdraw(db, p, r)
    db.commit()
    return _extension_out(db, r)


_REVIEW_LABEL = {"support": "supports the request", "oppose": "does not support the request", "info": "added context"}


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
def review_extension(
    db: Session, p: Principal, req: ExtensionRequest, recommendation: str, comment: str
) -> ExtensionRequest:
    """F7 — record an advisor/help-desk review on an extension request (event + audit) and tell the
    reviewing instructors and coordinators, who still make the decision."""
    if not can_review_extension(db, p, req):
        raise NotFound()
    if recommendation not in EXTENSION_REVIEW_RECOMMENDATIONS:
        raise ValidationFailed("Choose support, oppose or info.", code="INVALID_RECOMMENDATION")
    comment = comment.strip()
    if len(comment) < 5:
        raise ValidationFailed("Add a comment of at least 5 characters.", code="COMMENT_REQUIRED")
    role = "advisor" if advisor_level(db, p, req.student_id) is not None else "support"
    _extensions_event(req, p, role, "reviewed", f"[{recommendation}] {comment[:2000]}")
    record(
        db,
        "academic.extension_reviewed",
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="extension",
        target_id=req.id,
        ip=p.ip,
        summary=f"Extension request reviewed by {role}",
        meta={"recommendation": recommendation},
    )
    a = db.get(Assessment, req.assessment_id)
    if a is not None:
        sec = db.get(Section, a.section_id)
        student = db.get(User, req.student_id)
        reviewers = _section_staff(db, a.section_id, "instructor")
        if req.requires_coordinator or req.status == "pending_coordinator":
            reviewers += _section_staff(db, a.section_id, "coordinator")
        for r in {u.id: u for u in reviewers}.values():
            notify(
                db,
                r,
                "extension_reviewed",
                {
                    "title": a.title,
                    "course": sec.course.code if sec else "",
                    "student": student.full_name if student else "A student",
                    "reviewer": p.user.full_name,
                    "role": "Academic advisor" if role == "advisor" else "Help desk",
                    "recommendation": _REVIEW_LABEL[recommendation],
                },
                data={"extension_id": str(req.id)},
                idempotency_key=f"ext-review:{req.id}:{p.id}:{len(req.events)}",
            )
    db.flush()
    return req


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
def ui_advise_extension(db: Session, p: Principal, rid: uuid.UUID, recommendation: str, comment: str) -> dict[str, Any]:
    req = db.get(ExtensionRequest, rid)
    if req is None:
        raise NotFound()
    review_extension(db, p, req, recommendation, comment)
    db.commit()
    return _extension_out(db, req)


def ui_support_disputes(db: Session, p: Principal) -> list[dict[str, Any]]:
    """F7 — disputed extension decisions for the Help Desk workspace (institution only)."""
    p.require("extension.review")
    if not p.has("support.read"):
        raise PermissionDenied()
    rows = db.scalars(
        select(ExtensionRequest)
        .join(User, User.id == ExtensionRequest.student_id)
        .where(User.institution_id == p.institution_id, ExtensionRequest.disputed.is_(True))
        .order_by(ExtensionRequest.created_at.desc())
        .limit(100)
    ).all()
    return [_extension_out(db, r) for r in rows]
