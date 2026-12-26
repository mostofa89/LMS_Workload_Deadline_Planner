"""Business logic for F7 (deadline extensions) and F8 (late policies & submissions)."""

from __future__ import annotations

import math
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.controllers.academics import get_assessment, section_teachers
from app.controllers.exceptions import Conflict, NotFound, PermissionDenied, ValidationFailed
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
    if assessment.state == "draft":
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


def compute_penalty_percent(
    due_at: datetime, submitted_at: datetime, policy: LatePolicy | None
) -> float:
    due = _ensure_tz(due_at)
    sub = _ensure_tz(submitted_at)
    if sub <= due:
        return 0.0
    grace = timedelta(minutes=policy.grace_minutes if policy else 0)
    if sub <= due + grace:
        return 0.0
    if not policy or policy.penalty_percent_per_day <= 0:
        return 0.0
    late_seconds = (sub - (due + grace)).total_seconds()
    late_days = math.ceil(late_seconds / 86400.0)
    return float(min(late_days * policy.penalty_percent_per_day, policy.max_penalty_percent))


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
            ExtensionRequest.status == "pending",
        )
        .first()
    )
    if existing:
        raise Conflict("You already have a pending extension request for this assessment.")

    req = ExtensionRequest(
        assessment_id=assessment_id,
        student_id=p.id,
        requested_due_at=req_due,
        reason=data.reason.strip(),
        status="pending",
    )
    db.add(req)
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
    if req.status != "pending":
        raise Conflict(f"Extension request is already {req.status}.")

    req.status = data.decision
    req.reviewed_by = p.id
    req.reviewed_at = _now()
    req.review_note = data.review_note.strip()

    if data.decision == "approved":
        ov = (
            db.query(DueDateOverride)
            .filter(
                DueDateOverride.assessment_id == req.assessment_id,
                DueDateOverride.student_id == req.student_id,
            )
            .first()
        )
        if ov:
            ov.due_at = _ensure_tz(req.requested_due_at)
            ov.approved_by = p.id
            ov.extension_request_id = req.id
        else:
            db.add(
                DueDateOverride(
                    assessment_id=req.assessment_id,
                    student_id=req.student_id,
                    due_at=_ensure_tz(req.requested_due_at),
                    approved_by=p.id,
                    extension_request_id=req.id,
                )
            )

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
    policy = db.query(LatePolicy).filter(LatePolicy.assessment_id == assessment_id).first()

    if policy and policy.hard_cutoff_hours is not None:
        cutoff = due + timedelta(hours=policy.hard_cutoff_hours)
        if now > cutoff:
            raise ValidationFailed("Hard cutoff has passed; submissions are closed.")

    penalty = compute_penalty_percent(due, now, policy)
    sub = (
        db.query(Submission)
        .filter(Submission.assessment_id == assessment_id, Submission.student_id == p.id)
        .first()
    )
    if sub:
        sub.body = data.submission_text
        sub.submitted_at = now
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

    sub.waived = True
    sub.penalty_percent = 0.0
    sub.waiver_reason = data.reason.strip()
    if sub.grade:
        sub.grade.adjusted_score = sub.grade.raw_score
    db.commit()
    db.refresh(sub)
    return sub
