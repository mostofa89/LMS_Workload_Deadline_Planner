"""Business logic for F7 (deadline extensions) and F8 (late policies & submissions)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.controllers.academics import HIDDEN_STATES, get_assessment, section_teachers
from app.controllers.course_access import academic_principal
from app.controllers.exceptions import Conflict, NotFound, PermissionDenied, ValidationFailed
from app.controllers.extension_requests import OPEN_EXTENSION_STATES, decide, open_request
from app.controllers.late_policy import PolicyValues, evaluate_late, policy_for
from app.models import (
    Assessment,
    DueDateOverride,
    Enrollment,
    ExtensionRequest,
    Grade,
    LatePolicy,
    Submission,
)
from app.views.extension_schemas import (
    ExtensionRequestCreate,
    ExtensionReview,
    LatePolicyUpsert,
    PenaltyWaiver,
    SubmissionCreate,
    SubmissionGrade,
)
from app.views.schemas import Principal

NO_PENALTY = PolicyValues("per_day", 0, 0, 0, None)
STAFF_ROLES = {"coordinator", "admin", "superadmin", "advisor"}  # besides the teachers of the section


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_tz(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _is_enrolled(db: Session, section_id: uuid.UUID, student_id: uuid.UUID) -> bool:
    return (
        db.query(Enrollment)
        .filter(
            Enrollment.section_id == section_id,
            Enrollment.student_id == student_id,
            Enrollment.status == "active",
        )
        .first()
        is not None
    )


def _get_own_assessment(db: Session, assessment_id: uuid.UUID, p: Principal) -> Assessment:
    """The assessment, for a student of its section. A draft is hidden."""
    assessment = get_assessment(db, assessment_id, p)
    if not _is_enrolled(db, assessment.section_id, p.id):
        raise PermissionDenied("You are not enrolled in this assessment's section.")
    if assessment.state in HIDDEN_STATES:
        raise NotFound("Assessment not found.")
    return assessment


def _role_keys(p: Principal) -> set[str]:
    roles = getattr(p, "roles", None) or getattr(p, "role_keys", None) or []
    return {r.lower() if isinstance(r, str) else str(getattr(r, "key", r)).lower() for r in roles}


def _require_staff_for_assessment(db: Session, assessment: Assessment, p: Principal) -> None:
    if not _role_keys(p) & STAFF_ROLES and p.id not in section_teachers(db, assessment.section, {"instructor"}):
        raise PermissionDenied("Only assigned staff can manage this assessment.")


def effective_due_at(db: Session, assessment: Assessment, student_id: uuid.UUID) -> datetime:
    ov = (
        db.query(DueDateOverride)
        .filter(
            DueDateOverride.assessment_id == assessment.id,
            DueDateOverride.student_id == student_id,
        )
        .first()
    )
    return _ensure_tz(ov.due_at if ov else assessment.due_at)


# ---- F7: Extensions ----

def create_extension_request(
    db: Session, assessment_id: uuid.UUID, data: ExtensionRequestCreate, p: Principal
) -> ExtensionRequest:
    assessment = _get_own_assessment(db, assessment_id, p)

    req_due = _ensure_tz(data.requested_due_at)
    current_due = effective_due_at(db, assessment, p.id)
    if req_due <= current_due:
        raise ValidationFailed("Requested due date must be after your current due date.")

    existing = (
        db.query(ExtensionRequest)
        .filter(
            ExtensionRequest.assessment_id == assessment_id,
            ExtensionRequest.student_id == p.id,
            ExtensionRequest.status.in_(OPEN_EXTENSION_STATES),
        )
        .first()
    )
    if existing:
        raise Conflict("You already have a pending extension request for this assessment.")

    req = open_request(db, academic_principal(db, p), assessment, current_due, req_due, data.reason, [])
    db.commit()
    db.refresh(req)
    return req


def list_my_extensions(db: Session, p: Principal) -> list[ExtensionRequest]:
    return (
        db.query(ExtensionRequest)
        .filter(ExtensionRequest.student_id == p.id)
        .order_by(ExtensionRequest.created_at.desc())
        .all()
    )


def list_assessment_extensions(
    db: Session, assessment_id: uuid.UUID, p: Principal
) -> list[ExtensionRequest]:
    assessment = get_assessment(db, assessment_id, p)
    _require_staff_for_assessment(db, assessment, p)
    return (
        db.query(ExtensionRequest)
        .filter(ExtensionRequest.assessment_id == assessment_id)
        .order_by(ExtensionRequest.created_at.desc())
        .all()
    )


def review_extension_request(
    db: Session, request_id: uuid.UUID, data: ExtensionReview, p: Principal
) -> ExtensionRequest:
    req = db.get(ExtensionRequest, request_id)
    if not req:
        raise NotFound("Extension request not found.")
    assessment = get_assessment(db, req.assessment_id, p, "Extension request not found.")
    _require_staff_for_assessment(db, assessment, p)
    if req.status not in ("pending", "pending_coordinator"):
        raise Conflict(f"Extension request is already {req.status}.")

    # Here one decision is final, also for a long request.
    decide(db, academic_principal(db, p), req, assessment, "coordinator", data.decision, data.review_note)
    db.commit()
    db.refresh(req)
    return req


# ---- F8: Late Policy & Submissions ----

def upsert_late_policy(
    db: Session, assessment_id: uuid.UUID, data: LatePolicyUpsert, p: Principal
) -> LatePolicy:
    assessment = get_assessment(db, assessment_id, p)
    _require_staff_for_assessment(db, assessment, p)

    policy = db.query(LatePolicy).filter(LatePolicy.assessment_id == assessment_id).first()
    if policy:
        policy.mode = "per_day"
        policy.grace_minutes = data.grace_minutes
        policy.penalty_percent_per_day = data.penalty_percent_per_day
        policy.max_penalty_percent = data.max_penalty_percent
        policy.hard_cutoff_hours = data.hard_cutoff_hours
        policy.updated_by = p.id
    else:
        policy = LatePolicy(
            assessment_id=assessment_id,
            grace_minutes=data.grace_minutes,
            penalty_percent_per_day=data.penalty_percent_per_day,
            max_penalty_percent=data.max_penalty_percent,
            hard_cutoff_hours=data.hard_cutoff_hours,
            updated_by=p.id,
        )
        db.add(policy)
    db.commit()
    db.refresh(policy)
    return policy


def submit_work(
    db: Session, assessment_id: uuid.UUID, data: SubmissionCreate, p: Principal
) -> Submission:
    assessment = _get_own_assessment(db, assessment_id, p)

    now = _now()
    due = effective_due_at(db, assessment, p.id)
    # Without a policy of its own, late work is accepted here without a penalty.
    late = evaluate_late(policy_for(db, assessment) if assessment.late_policy else NO_PENALTY, due, now)
    if not late.accepted:
        raise ValidationFailed(f"{late.reason} Submissions are closed.")
    penalty = late.penalty_percent
    sub = (
        db.query(Submission)
        .filter(Submission.assessment_id == assessment_id, Submission.student_id == p.id)
        .first()
    )
    if sub:
        sub.body = data.submission_text
        sub.submitted_at, sub.effective_due_at = now, due
        sub.is_late, sub.late_days = late.is_late, late.late_days
        if not sub.waived:
            sub.penalty_percent = penalty
            if sub.grade:
                sub.grade.adjusted_score = round(sub.grade.raw_score * (1.0 - penalty / 100.0), 2)
    else:
        sub = Submission(
            assessment_id=assessment_id,
            student_id=p.id,
            body=data.submission_text,
            submitted_at=now,
            effective_due_at=due,
            is_late=late.is_late,
            late_days=late.late_days,
            penalty_percent=penalty,
        )
        db.add(sub)
    db.commit()
    db.refresh(sub)
    return sub


def grade_submission(
    db: Session, submission_id: uuid.UUID, data: SubmissionGrade, p: Principal
) -> Submission:
    sub = db.get(Submission, submission_id)
    if not sub:
        raise NotFound("Submission not found.")
    assessment = get_assessment(db, sub.assessment_id, p, "Submission not found.")
    _require_staff_for_assessment(db, assessment, p)

    effective_penalty = 0.0 if sub.waived else sub.penalty_percent
    sub.grade = sub.grade or Grade()
    sub.grade.raw_score = data.raw_score
    sub.grade.adjusted_score = round(data.raw_score * (1.0 - effective_penalty / 100.0), 2)
    sub.grade.feedback = data.feedback.strip()
    sub.grade.graded_by = p.id
    sub.grade.graded_at = _now()
    db.commit()
    db.refresh(sub)
    return sub


def waive_submission_penalty(
    db: Session, submission_id: uuid.UUID, data: PenaltyWaiver, p: Principal
) -> Submission:
    sub = db.get(Submission, submission_id)
    if not sub:
        raise NotFound("Submission not found.")
    assessment = get_assessment(db, sub.assessment_id, p, "Submission not found.")
    _require_staff_for_assessment(db, assessment, p)

    sub.waived, sub.waived_by = True, p.id
    sub.penalty_percent = 0.0
    sub.waiver_reason = data.reason.strip()
    if sub.grade:
        sub.grade.adjusted_score = sub.grade.raw_score
    db.commit()
    db.refresh(sub)
    return sub
