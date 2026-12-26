"""Asking for a later due date (feature 7): the request, the decisions of the instructor and the coordinator, and the
advice of an advisor or the help desk. Every step is kept."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.controllers.assessments import assessment_course, section_coordinators, section_instructors
from app.controllers.course_access import (
    Principal,
    assessment_or_404,
    can_on_section,
    is_enrolled,
    section_ctx,
    section_ids_stmt,
)
from app.controllers.course_queries import audit
from app.controllers.exceptions import Conflict, NotFound, PermissionDenied, ValidationFailed
from app.controllers.formatting import file_size, format_when, iso
from app.controllers.queries import effective_due, user_names
from app.controllers.reminders import notify
from app.controllers.settings import get_setting
from app.controllers.student_access import advisor_level, can_review_extension
from app.database import utcnow
from app.models import (
    AdvisorAssignment,
    Assessment,
    DueDateOverride,
    ExtensionEvent,
    ExtensionRequest,
    Section,
    StoredFile,
    User,
)

OPEN_EXTENSION_STATES = ("pending", "pending_coordinator", "countered")
MAX_OPEN_EXTENSIONS_PER_USER = 10
EXTENSION_REVIEW_RECOMMENDATIONS = ("support", "oppose", "info")
UI_EXTENSION_STATUS = {"pending_coordinator": "pending", "countered": "counter_offered"}
EXTENSION_STATUS_LABEL = {
    "pending": "Extension requested",
    "pending_coordinator": "Waiting for coordinator",
    "countered": "New date offered",
    "approved": "Extension approved",
    "rejected": "Extension not approved",
    "withdrawn": "Request withdrawn",
}


def _extension_event(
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


def extension_cards(db: Session, rows: list[ExtensionRequest]) -> list[dict[str, Any]]:
    """The web UI's `ExtensionRequest` shape, batched (events are loaded with each request)."""
    if not rows:
        return []
    assessments = {
        a.id: a for a in db.scalars(select(Assessment).where(Assessment.id.in_({r.assessment_id for r in rows})))
    }
    sections = {
        s.id: s
        for s in db.scalars(
            select(Section)
            .where(Section.id.in_({a.section_id for a in assessments.values()}))
            .options(selectinload(Section.course))
        )
    }
    actor_ids = {e.actor_id for r in rows for e in r.events} | {r.student_id for r in rows}
    names = user_names(db, actor_ids)
    file_ids = [uuid.UUID(f) for r in rows for f in (r.file_ids or [])]
    files = {f.id: f for f in db.scalars(select(StoredFile).where(StoredFile.id.in_(file_ids)))} if file_ids else {}
    out = []
    for r in rows:
        a = assessments.get(r.assessment_id)
        section = sections.get(a.section_id) if a else None
        doc = next((files[uuid.UUID(f)] for f in (r.file_ids or []) if uuid.UUID(f) in files), None)
        decision = next((e for e in reversed(r.events) if e.action in ("approved", "rejected", "countered")), None)
        out.append(
            {
                "id": str(r.id),
                "assignmentId": str(r.assessment_id),
                "assignmentTitle": a.title if a else "",
                "courseId": str(section.id) if section else "",
                "courseCode": section.course.code if section else "",
                "studentId": str(r.student_id),
                "studentName": names.get(r.student_id, ""),
                "originalDeadline": iso(r.original_due_at),
                "requestedDeadline": iso(r.requested_due_at),
                "approvedDeadline": iso(r.approved_due_at or r.counter_due_at),
                "reason": r.reason,
                "supportingDocument": {"name": doc.original_name, "size": file_size(doc.size_bytes)} if doc else None,
                "status": UI_EXTENSION_STATUS.get(r.status, r.status),
                "stage": r.status,
                "submittedAt": iso(r.created_at),
                "reviewedBy": names.get(decision.actor_id) if decision and decision.actor_id else None,
                "reviewedAt": iso(r.reviewed_at),
                "comments": [
                    {
                        "author": names.get(e.actor_id, "System") if e.actor_id else "System",
                        "role": e.actor_role,
                        "text": e.comment,
                        "at": iso(e.at),
                    }
                    for e in r.events
                    if e.comment
                ],
                "penaltyWaived": r.status == "approved",
                "history": [
                    {
                        "event": e.action.replace("_", " "),
                        "at": iso(e.at),
                        "actor": names.get(e.actor_id, "System") if e.actor_id else "System",
                    }
                    for e in r.events
                ],
            }
        )
    return out


def list_extensions(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Own requests (students) plus requests in sections the caller reviews (staff)."""
    staff = list(db.scalars(section_ids_stmt(p, "extension.read")))
    if not staff and not p.has_self("extension.request"):
        raise PermissionDenied()
    condition = ExtensionRequest.student_id == p.id
    if staff:
        condition = or_(condition, Assessment.section_id.in_(staff))
    rows = list(
        db.scalars(
            select(ExtensionRequest)
            .join(Assessment, Assessment.id == ExtensionRequest.assessment_id)
            .where(condition, Assessment.institution_id == p.institution_id)
            .order_by(ExtensionRequest.created_at.desc())
            .limit(500)
        )
    )
    return extension_cards(db, rows)


def request_extension(
    db: Session, p: Principal, assessment_id: uuid.UUID, reason: str, requested_due: datetime, file_ids: list[uuid.UUID]
) -> dict[str, Any]:
    """A student asks for a later date. Long requests also need the course coordinator."""
    a = assessment_or_404(db, p, assessment_id)
    if not (p.has_self("extension.request") and is_enrolled(db, p.id, a.section_id)):
        raise PermissionDenied()
    if a.state != "published" or a.canceled_at is not None:
        raise Conflict("You can only request extensions for published assessments.")
    open_count = (
        db.scalar(
            select(func.count())
            .select_from(ExtensionRequest)
            .where(ExtensionRequest.student_id == p.id, ExtensionRequest.status.in_(OPEN_EXTENSION_STATES))
        )
        or 0
    )
    if open_count >= MAX_OPEN_EXTENSIONS_PER_USER:
        raise Conflict("You have too many open extension requests. Wait for decisions first.", code="TOO_MANY_OPEN")
    if db.scalar(
        select(ExtensionRequest.id).where(
            ExtensionRequest.assessment_id == a.id,
            ExtensionRequest.student_id == p.id,
            ExtensionRequest.status.in_(OPEN_EXTENSION_STATES),
        )
    ):
        raise Conflict("You already have an open extension request for this assessment.", code="EXTENSION_ALREADY_OPEN")
    for file_id in file_ids:
        stored = db.get(StoredFile, file_id)
        if stored is None or stored.owner_id != p.id:
            raise ValidationFailed("Upload the document again, then send the request.", code="FILE_NOT_FOUND")
    current = effective_due(db, a, p.id)
    if requested_due <= current:
        raise ValidationFailed("Choose a date after the current due date.", code="DATE_NOT_LATER")
    if requested_due - a.due_at > timedelta(days=60):
        raise ValidationFailed("Extensions can be at most 60 days.", code="DATE_TOO_FAR")
    return extension_cards(db, [open_request(db, p, a, current, requested_due, reason, file_ids)])[0]


def open_request(
    db: Session, p: Principal, a: Assessment, current: datetime, requested_due: datetime, reason: str,
    file_ids: list[uuid.UUID],
) -> ExtensionRequest:
    """Keep a request that was checked, and tell the instructors (and the advisor, unless that is switched off)."""
    threshold = int(get_setting(db, p.institution_id, "extensions.coordinator_threshold_days"))
    req = ExtensionRequest(
        assessment_id=a.id,
        student_id=p.id,
        reason=reason.strip(),
        original_due_at=current,
        requested_due_at=requested_due,
        status="pending",
        requires_coordinator=(requested_due - a.due_at) > timedelta(days=threshold),
        file_ids=[str(f) for f in file_ids],
    )
    db.add(req)
    _extension_event(req, p, "student", "requested", "", requested_due)
    db.flush()
    course = assessment_course(db, a)
    recipients = section_instructors(db, a.section_id)
    if get_setting(db, p.institution_id, "extensions.notify_advisor"):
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
    audit(
        db,
        p,
        "academic.extension_requested",
        "academic",
        "Extension requested",
        target_type="extension",
        target_id=req.id,
    )
    return req


def _finalize_extension(db: Session, actor: Principal, req: ExtensionRequest, due: datetime) -> None:
    """Approval writes the student's due-date override, which also moves the late-penalty calculation."""
    req.status, req.approved_due_at = "approved", due
    override = db.scalar(
        select(DueDateOverride).where(
            DueDateOverride.assessment_id == req.assessment_id, DueDateOverride.student_id == req.student_id
        )
    )
    if override is None:
        override = DueDateOverride(assessment_id=req.assessment_id, student_id=req.student_id)
        db.add(override)
    override.due_at, override.source, override.approved_by = due, "extension", actor.id
    override.extension_request_id = req.id


def _locked_extension(db: Session, request_id: uuid.UUID) -> ExtensionRequest:
    """Row lock: two reviewers deciding at once are serialised and the second sees the first decision."""
    req = db.scalar(
        select(ExtensionRequest).where(ExtensionRequest.id == request_id).with_for_update(of=ExtensionRequest)
    )
    if req is None:
        raise NotFound()
    db.refresh(req)
    return req


def review_extension(
    db: Session, p: Principal, request_id: uuid.UUID, decision: str, comment: str, counter_due: datetime | None
) -> dict[str, Any]:
    """Instructor (then, for long requests, coordinator) approves, rejects or offers another date."""
    req = _locked_extension(db, request_id)
    a = db.get(Assessment, req.assessment_id)
    assert a is not None
    ctx = section_ctx(db, a.section_id)
    if ctx.institution_id != p.institution_id:
        raise NotFound()
    if req.status == "pending":
        if not can_on_section(p, "extension.approve", ctx):
            raise PermissionDenied()
        role = "instructor"
    elif req.status == "pending_coordinator":
        if not can_on_section(p, "extension.coordinate", ctx):
            raise PermissionDenied("This request needs a course coordinator's decision.")
        role = "coordinator"
    else:
        raise Conflict(f"This request is already {EXTENSION_STATUS_LABEL[req.status].lower()}.", code="INVALID_STATE")
    if len(comment.strip()) < 5:
        raise ValidationFailed("Add a comment of at least 5 characters.", code="COMMENT_REQUIRED")
    if decision == "counter_offered" and (counter_due is None or counter_due <= req.original_due_at):
        raise ValidationFailed("The offered date must be after the current due date.")
    decide(db, p, req, a, role, decision, comment, counter_due)
    return extension_cards(db, [req])[0]


def decide(
    db: Session, p: Principal, req: ExtensionRequest, a: Assessment, role: str, decision: str, comment: str,
    counter_due: datetime | None = None,
) -> None:
    """Record a decision that was checked. A long request that the instructor approves goes on to the coordinator; any
    other decision is final and the student hears about it."""
    req.reviewed_by, req.reviewed_at, req.review_note = p.id, utcnow(), comment.strip()
    if decision == "counter_offered":
        req.status, req.counter_due_at = "countered", counter_due
        _extension_event(req, p, role, "countered", comment, counter_due)
    elif decision == "rejected":
        req.status = "rejected"
        _extension_event(req, p, role, "rejected", comment)
    elif role == "instructor" and req.requires_coordinator:
        req.status = "pending_coordinator"
        _extension_event(req, p, role, "approved_pending_coordinator", comment, req.requested_due_at)
    else:
        _finalize_extension(db, p, req, req.requested_due_at)
        _extension_event(req, p, role, "approved", comment, req.requested_due_at)
    if req.status in ("approved", "rejected", "countered"):
        student = db.get(User, req.student_id)
        label = {"approved": "approved", "rejected": "not approved", "countered": "answered with a new date"}[
            req.status
        ]
        if student is not None:
            notify(
                db,
                student,
                "extension_decision",
                {"title": a.title, "decision_label": label, "comment": comment},
                data={"extension_id": str(req.id)},
                idempotency_key=f"extdec:{req.id}:{len(req.events)}",
            )
    audit(
        db,
        p,
        f"academic.extension_{req.status}",
        "academic",
        f"Extension {req.status} by {role}",
        target_type="extension",
        target_id=req.id,
        meta={"comment": comment[:300]},
    )
    db.flush()


def withdraw_extension(db: Session, p: Principal, request_id: uuid.UUID) -> dict[str, Any]:
    req = _locked_extension(db, request_id)
    if req.student_id != p.id:
        raise PermissionDenied()
    if req.status not in OPEN_EXTENSION_STATES:
        raise Conflict("Only open requests can be withdrawn.", code="INVALID_STATE")
    req.status, req.reviewed_at = "withdrawn", utcnow()
    _extension_event(req, p, "student", "withdrawn")
    audit(
        db,
        p,
        "academic.extension_withdrawn",
        "academic",
        "Extension request withdrawn",
        target_type="extension",
        target_id=req.id,
    )
    db.flush()
    return extension_cards(db, [req])[0]


def advise_extension(
    db: Session, p: Principal, request_id: uuid.UUID, recommendation: str, comment: str
) -> dict[str, Any]:
    """An advisor (assigned student) or the help desk (disputed request) records a review; they never decide.
    The reviewing instructors and coordinators are notified."""
    req = db.get(ExtensionRequest, request_id)
    if req is None or not can_review_extension(db, p, req):
        raise NotFound()
    comment = comment.strip()
    if len(comment) < 5:
        raise ValidationFailed("Add a comment of at least 5 characters.", code="COMMENT_REQUIRED")
    role = "advisor" if advisor_level(db, p, req.student_id) is not None else "support"
    _extension_event(req, p, role, "reviewed", f"[{recommendation}] {comment[:2000]}")
    audit(
        db,
        p,
        "academic.extension_reviewed",
        "academic",
        f"Extension request reviewed by {role}",
        target_type="extension",
        target_id=req.id,
        meta={"recommendation": recommendation},
    )
    a = db.get(Assessment, req.assessment_id)
    student = db.get(User, req.student_id)
    if a is not None:
        reviewers = section_instructors(db, a.section_id)
        if req.requires_coordinator or req.status == "pending_coordinator":
            reviewers += section_coordinators(db, a.section_id)
        label = {"support": "supports the request", "oppose": "does not support the request", "info": "added context"}
        ctx = {
            "title": a.title,
            "course": assessment_course(db, a).code,
            "student": student.full_name if student else "A student",
            "reviewer": p.user.full_name,
            "role": "Academic advisor" if role == "advisor" else "Help desk",
            "recommendation": label[recommendation],
        }
        for r in {u.id: u for u in reviewers}.values():
            notify(
                db,
                r,
                "extension_reviewed",
                ctx,
                data={"extension_id": str(req.id)},
                idempotency_key=f"ext-review:{req.id}:{p.id}:{len(req.events)}",
            )
    db.flush()
    return extension_cards(db, [req])[0]


def advisee_extensions(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.need("student.read_assigned")
    ids = list(
        db.scalars(
            select(AdvisorAssignment.student_id).where(
                AdvisorAssignment.advisor_id == p.id, AdvisorAssignment.active.is_(True)
            )
        )
    )
    if not ids:
        return []
    rows = list(
        db.scalars(
            select(ExtensionRequest)
            .where(ExtensionRequest.student_id.in_(ids), ExtensionRequest.status.in_(OPEN_EXTENSION_STATES))
            .order_by(ExtensionRequest.created_at.desc())
        )
    )
    return extension_cards(db, rows)


def support_disputes(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Disputed extension decisions for the help desk. Viewing is audited."""
    p.need("extension.review")
    p.need("support.read")
    rows = list(
        db.scalars(
            select(ExtensionRequest)
            .join(User, User.id == ExtensionRequest.student_id)
            .where(User.institution_id == p.institution_id, ExtensionRequest.disputed.is_(True))
            .order_by(ExtensionRequest.created_at.desc())
            .limit(100)
        )
    )
    audit(db, p, "read.extension_disputes", "read", "Help desk viewed disputed extensions", meta={"count": len(rows)})
    return extension_cards(db, rows)
