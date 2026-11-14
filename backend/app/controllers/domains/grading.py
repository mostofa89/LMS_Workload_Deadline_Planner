"""Submissions, grading and late-submission policies (F8)."""

# Academic rules: effective due date and late-penalty evaluation.
#
# Effective due date (per student)
#     effective_due = max(assessment.due_at, override.due_at) if an override
#     (approved extension or accommodation) exists, else assessment.due_at.
#     Taking the max means a later class-wide reschedule never makes an
#     extended student worse off.
#
# Late evaluation (delta = submitted_at - effective_due)
#     delta <= 0                      -> on time
#     0 < delta <= grace              -> on time (within grace), no penalty
#     mode no_late | grace_only       -> refused after grace
#     mode per_day:
#         hard_cutoff_hours set and delta > cutoff  -> refused
#         late_days = ceil((delta - grace) / 24h)
#         penalty   = min(late_days * percent_per_day, max_deduction_percent)
#     Hard cutoff is measured from the effective due date.

from __future__ import annotations

import math
import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.controllers.controllers import get_setting, notify, notify_guardians, record
from app.controllers.data_types import LateResult, PolicyValues
from app.controllers.formatting import (
    _file_size,
    _iso,
)
from app.controllers.permissions import (
    Principal,
    can_manage_late_policy,
    ensure_writable,
    is_enrolled,
    require_staff,
    section_ids_stmt,
)
from app.controllers.queries import (
    _assessments_course,
    effective_due,
    get,
    join_section_course,
)
from app.models.models import (
    Assessment,
    Course,
    Grade,
    LatePolicy,
    Section,
    StoredFile,
    Submission,
    User,
)
from app.utils import (
    AppError,
    Conflict,
    NotFound,
    PermissionDenied,
    ValidationFailed,
    utcnow,
)
from app.views.schemas import (
    LatePolicyIn,
)


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
def evaluate_late(policy: PolicyValues, effective_due: datetime, submitted_at: datetime) -> LateResult:
    delta = submitted_at - effective_due
    if delta <= timedelta(0):
        return LateResult(True, False, 0, 0.0, False)
    grace = timedelta(minutes=policy.grace_minutes)
    if delta <= grace:
        return LateResult(True, False, 0, 0.0, True)
    if policy.mode in ("no_late", "grace_only"):
        return LateResult(False, True, 0, 0.0, False, "Late work isn't accepted for this assessment.")
    if policy.hard_cutoff_hours is not None and delta > timedelta(hours=policy.hard_cutoff_hours):
        return LateResult(False, True, 0, 0.0, False, "The late-submission cutoff has passed.")
    late_seconds = (delta - grace).total_seconds()
    days = max(1, math.ceil(late_seconds / 86400))
    penalty = min(days * policy.percent_per_day, policy.max_deduction_percent)
    return LateResult(True, True, days, round(penalty, 4), False)


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
def adjusted_score(raw: float | None, penalty_percent: float, waived: bool) -> float | None:
    if raw is None:
        return None
    if waived:
        return raw
    return round(raw * (1 - penalty_percent / 100.0), 4)


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
def policy_for(db: Session, a: Assessment) -> PolicyValues:
    if a.late_policy is not None:
        lp = a.late_policy
        return PolicyValues(
            lp.mode, lp.grace_minutes, lp.percent_per_day, lp.max_deduction_percent, lp.hard_cutoff_hours
        )

    section = db.get(Section, a.section_id)
    if section is not None:
        cache: dict[uuid.UUID, Any] = db.info.setdefault("course_policy_cache", {})
        if section.course_id not in cache:
            cache[section.course_id] = db.scalar(select(LatePolicy).where(LatePolicy.course_id == section.course_id))
        course_policy = cache[section.course_id]
        if course_policy is not None:
            return PolicyValues(
                course_policy.mode,
                course_policy.grace_minutes,
                course_policy.percent_per_day,
                course_policy.max_deduction_percent,
                course_policy.hard_cutoff_hours,
            )
    d: dict[str, Any] = get_setting(db, a.institution_id, "late.default_policy")
    return PolicyValues(
        d["mode"], d["grace_minutes"], d["percent_per_day"], d["max_deduction_percent"], d["hard_cutoff_hours"]
    )


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
def _apply_policy(db: Session, a: Assessment, lp: LatePolicyIn | None) -> None:
    if lp is None:
        return
    if a.late_policy is None:
        a.late_policy = LatePolicy(institution_id=a.institution_id, name=f"Policy for {a.title}"[:100])
    for k, v in lp.model_dump().items():
        setattr(a.late_policy, k, v)


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
def submit(db: Session, p: Principal, a: Assessment, body: str, file_id: uuid.UUID | None) -> Submission:
    if not (p.has_self("submission.create") and is_enrolled(db, p.id, a.section_id)):
        raise PermissionDenied()
    if a.state != "published" or a.canceled_at is not None:
        raise Conflict("This assessment isn't open for submissions.", code="NOT_OPEN")
    now = utcnow()
    if a.release_at and now < a.release_at:
        raise Conflict("This assessment hasn't been released yet.", code="NOT_RELEASED")
    if a.submission_type == "none":
        raise Conflict("This assessment doesn't take submissions here.", code="NO_SUBMISSION")
    due = effective_due(db, a, p.id)
    res = evaluate_late(policy_for(db, a), due, now)
    if not res.accepted:
        raise AppError(
            f"{res.reason} If you have a reason, request an extension.", code="LATE_NOT_ACCEPTED", status_code=409
        )
    sub = db.scalar(select(Submission).where(Submission.assessment_id == a.id, Submission.student_id == p.id))
    if sub is not None:
        if sub.graded_at is not None or now > due:
            raise Conflict("You've already submitted, and resubmission is closed.", code="RESUBMISSION_CLOSED")
    else:
        sub = Submission(assessment_id=a.id, student_id=p.id)
        db.add(sub)
    sub.submitted_at, sub.body, sub.file_id, sub.effective_due_at = now, body, file_id, due
    sub.is_late, sub.late_days, sub.penalty_percent = res.is_late, res.late_days, res.penalty_percent
    db.flush()
    record(
        db,
        "academic.submitted",
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="assessment",
        target_id=a.id,
        ip=p.ip,
        summary="Late submission" if res.is_late else "Submission received",
        meta={"late_days": res.late_days, "penalty_percent": res.penalty_percent},
    )
    return sub


def grade(db: Session, p: Principal, sub: Submission, raw: float, feedback: str = "") -> Submission:
    a = get(db, sub.assessment_id)
    require_staff(db, p, a, "submission.grade")
    if raw > a.max_marks:
        raise ValidationFailed(f"The score can't be more than {a.max_marks:g}.")
    # Serialize concurrent graders on the submission row; the unique
    # grades.submission_id constraint is the backstop.
    db.refresh(sub, with_for_update={"of": Submission})
    g = sub.grade
    first = g is None
    now = utcnow()
    adjusted = adjusted_score(raw, sub.penalty_percent, sub.waived)
    assert adjusted is not None
    if g is None:
        g = Grade(submission_id=sub.id, raw_score=raw, adjusted_score=adjusted, feedback=feedback, graded_at=now)
        sub.grade = g
    else:
        g.raw_score, g.adjusted_score, g.version = raw, adjusted, g.version + 1
        if feedback:
            g.feedback = feedback
        g.graded_at = now
    g.graded_by = p.id
    student = db.get(User, sub.student_id)
    assert student is not None
    if first:
        course = _assessments_course(db, a)
        notify(
            db,
            student,
            "grade_posted",
            {"title": a.title, "course": course.code},
            data={"assessment_id": str(a.id)},
            idempotency_key=f"grade:{sub.id}",
        )
        notify_guardians(
            db, student, "grade_posted", {"title": a.title, "course": course.code}, "grades", key=f"grade:{sub.id}"
        )
    record(
        db,
        "academic.graded",
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="submission",
        target_id=sub.id,
        ip=p.ip,
        summary="Grade recorded" if first else "Grade updated",
        meta={"raw": raw, "adjusted": adjusted},
    )
    db.flush()
    return sub


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
def waive(db: Session, p: Principal, sub: Submission, reason: str) -> Submission:
    a = get(db, sub.assessment_id)
    require_staff(db, p, a, "penalty.waive")
    if not sub.is_late:
        raise Conflict("This submission has no late penalty to waive.")
    if len(reason.strip()) < 5:
        raise ValidationFailed("Add a reason of at least 5 characters.", code="REASON_REQUIRED")
    sub.waived, sub.waiver_reason, sub.waived_by = True, reason.strip(), p.id
    if sub.grade is not None:
        new = adjusted_score(sub.grade.raw_score, sub.penalty_percent, True)
        assert new is not None
        sub.grade.adjusted_score = new
    record(
        db,
        "academic.penalty_waived",
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="submission",
        target_id=sub.id,
        ip=p.ip,
        summary="Late penalty waived",
        meta={"reason": reason, "penalty_percent": sub.penalty_percent},
    )
    db.flush()
    return sub


def _submission_out(db: Session, sub: Submission) -> dict[str, Any]:
    f = db.get(StoredFile, sub.file_id) if sub.file_id else None
    st = db.get(User, sub.student_id)
    status = "graded" if sub.grade is not None else "late" if sub.is_late else "submitted"
    return {
        "id": str(sub.id),
        "assignmentId": str(sub.assessment_id),
        "studentId": str(sub.student_id),
        "studentName": st.full_name if st else "",
        "submittedAt": _iso(sub.submitted_at),
        "fileName": f.original_name if f else "Text submission",
        "fileSize": _file_size(f.size_bytes) if f else "",
        "fileId": str(f.id) if f else None,
        "note": sub.body or None,
        "status": status,
        "grade": float(sub.grade.adjusted_score) if sub.grade is not None else None,
        "feedback": sub.grade.feedback if sub.grade is not None else None,
        "onTime": not sub.is_late,
    }


def ui_submissions(db: Session, p: Principal) -> list[dict[str, Any]]:
    staff = list(db.scalars(section_ids_stmt(p, "submission.read")))
    cond = Submission.student_id == p.id
    if staff:
        cond = or_(cond, Assessment.section_id.in_(staff))
    subs = db.scalars(
        select(Submission)
        .join(Assessment, Assessment.id == Submission.assessment_id)
        .where(cond, Assessment.institution_id == p.institution_id)
        .order_by(Submission.submitted_at.desc())
        .limit(1000)
    ).all()
    return [_submission_out(db, s) for s in subs]


def ui_submit(
    db: Session, p: Principal, assessment_id: uuid.UUID, note: str, file_id: uuid.UUID | None
) -> dict[str, Any]:
    a = get(db, assessment_id)
    if file_id is not None:
        f = db.get(StoredFile, file_id)
        if f is None or f.owner_id != p.id:
            raise ValidationFailed("Upload the file again, then submit.", code="FILE_NOT_FOUND")
    sub = submit(db, p, a, note, file_id)
    db.commit()
    return _submission_out(db, sub)


def _queue_out(db: Session, sub: Submission, a: Assessment, code: str, can_grade: bool) -> dict[str, Any]:
    st = db.get(User, sub.student_id)
    f = db.get(StoredFile, sub.file_id) if sub.file_id else None
    return {
        "submissionId": str(sub.id),
        "assignmentId": str(a.id),
        "assignmentTitle": a.title,
        "courseCode": code,
        "studentId": str(sub.student_id),
        "studentName": st.full_name if st else "",
        "submittedAt": _iso(sub.submitted_at),
        "dueAt": _iso(sub.effective_due_at),
        "late": sub.is_late,
        "lateByHours": max(0, round((sub.submitted_at - sub.effective_due_at).total_seconds() / 3600, 1))
        if sub.is_late
        else 0,
        "penalty": 0 if sub.waived else float(sub.penalty_percent),
        "waived": bool(sub.waived),
        "waiverReason": sub.waiver_reason if sub.waived else None,
        "maxMarks": float(a.max_marks),
        "fileName": f.original_name if f else "Text submission",
        "fileId": str(f.id) if f else None,
        "note": sub.body or None,
        "status": "graded" if sub.grade is not None else "ungraded",
        "marks": float(sub.grade.raw_score) if sub.grade is not None else None,
        "adjustedMarks": float(sub.grade.adjusted_score) if sub.grade is not None else None,
        "feedback": sub.grade.feedback if sub.grade is not None else None,
        "gradedAt": _iso(sub.grade.graded_at) if sub.grade is not None else None,
        "canGrade": can_grade,
    }


def ui_grading_queue(db: Session, p: Principal) -> list[dict[str, Any]]:
    secs = list(db.scalars(section_ids_stmt(p, "submission.read")))
    if not secs:
        return []
    gradable = set(db.scalars(section_ids_stmt(p, "submission.grade")))
    rows = db.execute(
        join_section_course(
            select(Submission, Assessment, Course.code).join(Assessment, Assessment.id == Submission.assessment_id)
        )
        .where(Assessment.section_id.in_(secs))
        .order_by(Submission.submitted_at)
        .limit(1000)
    ).all()
    return [_queue_out(db, s, a, c, a.section_id in gradable) for s, a, c in rows]


def ui_grade(db: Session, p: Principal, submission_id: uuid.UUID, marks: float, feedback: str) -> dict[str, Any]:
    sub = db.get(Submission, submission_id)
    if sub is None:
        raise NotFound()
    grade(db, p, sub, marks, feedback)
    db.commit()
    db.refresh(sub)
    a = get(db, sub.assessment_id)
    return _queue_out(db, sub, a, db.get(Section, a.section_id).course.code, True)  # type: ignore[union-attr]


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
def set_late_policy(db: Session, p: Principal, a: Assessment, lp: LatePolicyIn) -> Assessment:
    """F8 — configure the late-submission policy attached to an assessment. Instructors/TAs (assessment
    editors) and Course Coordinators (`latepolicy.manage`) may do this; before/after values are audited.
    Penalties of existing late submissions are recalculated by the normal grading path."""
    if not can_manage_late_policy(db, p, a):
        raise PermissionDenied()
    section = db.get(Section, a.section_id)
    assert section is not None
    ensure_writable(db, section)
    before = {k: getattr(a.late_policy, k) for k in LatePolicyIn.model_fields} if a.late_policy is not None else None
    _apply_policy(db, a, lp)
    a.version += 1
    record(
        db,
        "academic.late_policy_changed",
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="assessment",
        target_id=a.id,
        ip=p.ip,
        summary="Late policy changed",
        meta={"before": before, "after": lp.model_dump()},
    )
    db.flush()
    return a


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
def ui_late_submissions(db: Session, p: Principal, assessment_id: uuid.UUID) -> list[dict[str, Any]]:
    """F8 — late submissions of one assessment for staff who may waive (instructor, coordinator)."""
    a = get(db, assessment_id)
    require_staff(db, p, a, "penalty.waive")
    rows = db.execute(
        select(Submission, User.full_name)
        .join(User, User.id == Submission.student_id)
        .where(Submission.assessment_id == a.id, Submission.is_late.is_(True))
        .order_by(Submission.submitted_at)
    ).all()
    return [
        {
            "submissionId": str(s.id),
            "studentName": name,
            "submittedAt": _iso(s.submitted_at),
            "penaltyPercent": float(s.penalty_percent or 0),
            "waived": bool(s.waived),
            "waiverReason": s.waiver_reason or "",
        }
        for s, name in rows
    ]
