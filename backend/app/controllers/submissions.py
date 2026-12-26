"""Handing in work, marks and late penalties (feature 8), and the files that come with it."""

from __future__ import annotations

import hashlib
import re
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.controllers.assessments import assessment_course, assessment_detail
from app.controllers.course_access import (
    Principal,
    assessment_or_404,
    can_manage_late_policy,
    ensure_writable,
    is_enrolled,
    require_section,
    section_ids_stmt,
)
from app.controllers.course_queries import audit
from app.controllers.exceptions import AppError, Conflict, NotFound, PermissionDenied, ValidationFailed
from app.controllers.formatting import file_size, iso
from app.controllers.late_policy import adjusted_score, apply_late_policy, evaluate_late, late_policy_dict, policy_for
from app.controllers.queries import effective_due, join_section_course, user_names
from app.controllers.reminders import notify, notify_guardians
from app.controllers.student_access import can_download
from app.database import utcnow
from app.models import Assessment, Course, Grade, Section, StoredFile, Submission, User


def save_upload(db: Session, owner_id: uuid.UUID, purpose: str, filename: str, data: bytes) -> StoredFile:
    """Validate (allowlisted extension, size, magic bytes) and store an upload."""
    s = get_settings()
    name = filename.replace("\\", "/").rsplit("/", 1)[-1][:255] or "upload"
    ext = ("." + name.rsplit(".", 1)[-1].lower()) if "." in name else ""
    if ext not in ALLOWED_TYPES:
        message = "This file type isn't allowed. Upload PDF, Office, text, image or ZIP files."
        raise ValidationFailed(message, code="FILE_TYPE_NOT_ALLOWED")
    if not data:
        raise ValidationFailed("The file is empty.", code="FILE_EMPTY")
    if len(data) > s.max_upload_mb * 1024 * 1024:
        raise ValidationFailed(f"Files must be under {s.max_upload_mb} MB.", code="FILE_TOO_LARGE")
    magic = MAGIC_BYTES.get(ext)
    if magic and not data.startswith(magic):
        raise ValidationFailed("The file content doesn't match its extension.", code="FILE_CONTENT_MISMATCH")
    stored = StoredFile(
        owner_id=owner_id,
        purpose=purpose,
        original_name=name,
        content_type=ALLOWED_TYPES[ext],
        size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        storage_key=store_bytes(data),
    )
    db.add(stored)
    db.flush()
    return stored


def read_upload(stored: StoredFile) -> bytes:
    try:
        return load_bytes(stored.storage_key)
    except FileNotFoundError as exc:
        raise NotFound("The file is no longer available.") from exc


ALLOWED_TYPES: dict[str, str] = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".csv": "text/csv",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".zip": "application/zip",
}
MAGIC_BYTES = {
    ".pdf": b"%PDF",
    ".png": b"\x89PNG",
    ".jpg": b"\xff\xd8\xff",
    ".jpeg": b"\xff\xd8\xff",
    ".zip": b"PK\x03\x04",
    ".docx": b"PK\x03\x04",
    ".xlsx": b"PK\x03\x04",
    ".pptx": b"PK\x03\x04",
}


def _storage_root(folder: str) -> Path:
    path = Path(folder)
    path.mkdir(parents=True, exist_ok=True)
    return path


def store_bytes(data: bytes, folder: str | None = None) -> str:
    """Write `data` under a random key and return the key."""
    key = uuid.uuid4().hex
    (_storage_root(folder or get_settings().upload_dir) / key).write_bytes(data)
    return key


def load_bytes(key: str, folder: str | None = None) -> bytes:
    if not re.fullmatch(r"[0-9a-f]{32}", key):
        raise FileNotFoundError(key)
    return (_storage_root(folder or get_settings().upload_dir) / key).read_bytes()


def upload_file(db: Session, p: Principal, purpose: str, filename: str, data: bytes) -> StoredFile:
    return save_upload(db, p.id, purpose, filename, data)


def download_file(db: Session, p: Principal, file_id: uuid.UUID) -> tuple[StoredFile, bytes]:
    stored = db.get(StoredFile, file_id)
    if stored is None or not can_download(db, p, stored):
        raise NotFound()
    return stored, read_upload(stored)


def submit_assignment(
    db: Session, p: Principal, assessment_id: uuid.UUID, note: str, file_id: uuid.UUID | None
) -> dict[str, Any]:
    """Submit (or resubmit before the due date). The late policy decides acceptance and penalty."""
    a = assessment_or_404(db, p, assessment_id)
    if not (p.has_self("submission.create") and is_enrolled(db, p.id, a.section_id)):
        raise PermissionDenied()
    if file_id is not None:
        stored = db.get(StoredFile, file_id)
        if stored is None or stored.owner_id != p.id:
            raise ValidationFailed("Upload the file again, then submit.", code="FILE_NOT_FOUND")
    if a.state != "published" or a.canceled_at is not None:
        raise Conflict("This assessment isn't open for submissions.", code="NOT_OPEN")
    now = utcnow()
    if a.release_at and now < a.release_at:
        raise Conflict("This assessment hasn't been released yet.", code="NOT_RELEASED")
    if a.submission_type == "none":
        raise Conflict("This assessment doesn't take submissions here.", code="NO_SUBMISSION")
    due = effective_due(db, a, p.id)
    result = evaluate_late(policy_for(db, a), due, now)
    if not result.accepted:
        raise AppError(
            f"{result.reason} If you have a reason, request an extension.", code="LATE_NOT_ACCEPTED", status_code=409
        )
    sub = db.scalar(
        select(Submission)
        .where(Submission.assessment_id == a.id, Submission.student_id == p.id)
        .with_for_update(of=Submission)
    )
    if sub is not None:
        if sub.grade is not None or now > due:
            raise Conflict("You've already submitted, and resubmission is closed.", code="RESUBMISSION_CLOSED")
    else:
        sub = Submission(assessment_id=a.id, student_id=p.id)
        db.add(sub)
    sub.submitted_at, sub.body, sub.file_id, sub.effective_due_at = now, note, file_id, due
    sub.is_late, sub.late_days, sub.penalty_percent = result.is_late, result.late_days, result.penalty_percent
    db.flush()
    audit(
        db,
        p,
        "academic.submitted",
        "academic",
        "Late submission" if result.is_late else "Submission received",
        target_type="assessment",
        target_id=a.id,
        meta={"late_days": result.late_days, "penalty_percent": result.penalty_percent},
    )
    return _submission_cards(db, [sub])[0]


def _submission_cards(db: Session, subs: list[Submission]) -> list[dict[str, Any]]:
    names = user_names(db, {s.student_id for s in subs})
    file_ids = [s.file_id for s in subs if s.file_id]
    files = {f.id: f for f in db.scalars(select(StoredFile).where(StoredFile.id.in_(file_ids)))} if file_ids else {}
    out = []
    for s in subs:
        f = files.get(s.file_id) if s.file_id else None
        out.append(
            {
                "id": str(s.id),
                "assignmentId": str(s.assessment_id),
                "studentId": str(s.student_id),
                "studentName": names.get(s.student_id, ""),
                "submittedAt": iso(s.submitted_at),
                "fileName": f.original_name if f else "Text submission",
                "fileSize": file_size(f.size_bytes) if f else "",
                "fileId": str(f.id) if f else None,
                "note": s.body or None,
                "status": "graded" if s.grade is not None else "late" if s.is_late else "submitted",
                "grade": float(s.grade.adjusted_score) if s.grade is not None else None,
                "feedback": s.grade.feedback if s.grade is not None else None,
                "onTime": not s.is_late,
            }
        )
    return out


def list_submissions(db: Session, p: Principal) -> list[dict[str, Any]]:
    staff = list(db.scalars(section_ids_stmt(p, "submission.read")))
    condition = Submission.student_id == p.id
    if staff:
        condition = or_(condition, Assessment.section_id.in_(staff))
    subs = list(
        db.scalars(
            select(Submission)
            .join(Assessment, Assessment.id == Submission.assessment_id)
            .where(condition, Assessment.institution_id == p.institution_id)
            .order_by(Submission.submitted_at.desc())
            .limit(1000)
        )
    )
    return _submission_cards(db, subs)


def _queue_cards(
    db: Session, rows: list[tuple[Submission, Assessment, str]], gradable: set[uuid.UUID]
) -> list[dict[str, Any]]:
    names = user_names(db, {s.student_id for s, _, _ in rows})
    file_ids = [s.file_id for s, _, _ in rows if s.file_id]
    files = {f.id: f for f in db.scalars(select(StoredFile).where(StoredFile.id.in_(file_ids)))} if file_ids else {}
    out = []
    for s, a, code in rows:
        f, g = files.get(s.file_id) if s.file_id else None, s.grade
        late_hours = (s.submitted_at - s.effective_due_at).total_seconds() / 3600
        out.append(
            {
                "submissionId": str(s.id),
                "assignmentId": str(a.id),
                "assignmentTitle": a.title,
                "courseCode": code,
                "studentId": str(s.student_id),
                "studentName": names.get(s.student_id, ""),
                "submittedAt": iso(s.submitted_at),
                "dueAt": iso(s.effective_due_at),
                "late": s.is_late,
                "lateByHours": max(0, round(late_hours, 1)) if s.is_late else 0,
                "penalty": 0 if s.waived else float(s.penalty_percent),
                "waived": bool(s.waived),
                "waiverReason": s.waiver_reason if s.waived else None,
                "maxMarks": float(a.max_marks),
                "fileName": f.original_name if f else "Text submission",
                "fileId": str(f.id) if f else None,
                "note": s.body or None,
                "status": "graded" if g is not None else "ungraded",
                "marks": float(g.raw_score) if g else None,
                "adjustedMarks": float(g.adjusted_score) if g else None,
                "feedback": g.feedback if g else None,
                "gradedAt": iso(g.graded_at) if g else None,
                "canGrade": a.section_id in gradable,
            }
        )
    return out


def grading_queue(db: Session, p: Principal) -> list[dict[str, Any]]:
    sections = list(db.scalars(section_ids_stmt(p, "submission.read")))
    if not sections:
        return []
    gradable = set(db.scalars(section_ids_stmt(p, "submission.grade")))
    rows = db.execute(
        join_section_course(
            select(Submission, Assessment, Course.code).join(Assessment, Assessment.id == Submission.assessment_id)
        )
        .where(Assessment.section_id.in_(sections))
        .order_by(Submission.submitted_at)
        .limit(1000)
    ).all()
    return _queue_cards(db, [tuple(r) for r in rows], gradable)  # type: ignore[misc]


def grade_submission(db: Session, p: Principal, submission_id: uuid.UUID, raw: float, feedback: str) -> dict[str, Any]:
    """Record or update a grade; the late penalty applies unless waived. The first grade notifies the student
    (and guardians who may see grades)."""
    sub = db.scalar(select(Submission).where(Submission.id == submission_id).with_for_update(of=Submission))
    if sub is None:
        raise NotFound()
    a = db.get(Assessment, sub.assessment_id)
    assert a is not None
    require_section(db, p, "submission.grade", a.section_id)
    if raw > a.max_marks:
        raise ValidationFailed(f"The score can't be more than {a.max_marks:g}.")
    now, first = utcnow(), sub.grade is None
    adjusted = adjusted_score(raw, sub.penalty_percent, sub.waived)
    if sub.grade is None:
        sub.grade = Grade(
            submission_id=sub.id, raw_score=raw, adjusted_score=adjusted, feedback=feedback, graded_at=now
        )
    else:
        sub.grade.raw_score, sub.grade.adjusted_score, sub.grade.version = raw, adjusted, sub.grade.version + 1
        sub.grade.feedback = feedback or sub.grade.feedback
        sub.grade.graded_at = now
    sub.grade.graded_by = p.id
    course = assessment_course(db, a)
    if first:
        student = db.get(User, sub.student_id)
        assert student is not None
        ctx = {"title": a.title, "course": course.code}
        notify(db, student, "grade_posted", ctx, data={"assessment_id": str(a.id)}, idempotency_key=f"grade:{sub.id}")
        notify_guardians(db, student, "grade_posted", ctx, "grades", key=f"grade:{sub.id}")
    audit(
        db,
        p,
        "academic.graded",
        "academic",
        "Grade recorded" if first else "Grade updated",
        target_type="submission",
        target_id=sub.id,
        meta={"raw": raw, "adjusted": adjusted},
    )
    db.flush()
    return _queue_cards(db, [(sub, a, course.code)], {a.section_id})[0]


def waive_penalty(db: Session, p: Principal, submission_id: uuid.UUID, reason: str) -> dict[str, Any]:
    sub = db.get(Submission, submission_id)
    if sub is None:
        raise NotFound()
    a = db.get(Assessment, sub.assessment_id)
    assert a is not None
    require_section(db, p, "penalty.waive", a.section_id)
    if not sub.is_late:
        raise Conflict("This submission has no late penalty to waive.")
    sub.waived, sub.waiver_reason, sub.waived_by = True, reason.strip(), p.id
    if sub.grade is not None:
        sub.grade.adjusted_score = sub.grade.raw_score
    audit(
        db,
        p,
        "academic.penalty_waived",
        "academic",
        "Late penalty waived",
        target_type="submission",
        target_id=sub.id,
        meta={"reason": reason, "penalty_percent": sub.penalty_percent},
    )
    return {"id": str(sub.id), "waived": True}


def set_late_policy(db: Session, p: Principal, assessment_id: uuid.UUID, values: dict[str, Any]) -> dict[str, Any]:
    """Assessment editors and course coordinators configure the policy; before/after are audited."""
    a = assessment_or_404(db, p, assessment_id)
    if not can_manage_late_policy(db, p, a):
        raise PermissionDenied()
    ensure_writable(db, db.get(Section, a.section_id))  # type: ignore[arg-type]
    before = late_policy_dict(a)
    apply_late_policy(a, values, p.id)
    a.version += 1
    audit(
        db,
        p,
        "academic.late_policy_changed",
        "academic",
        "Late policy changed",
        target_type="assessment",
        target_id=a.id,
        meta={"before": before, "after": values},
    )
    db.flush()
    return assessment_detail(db, a)


def late_submissions(db: Session, p: Principal, assessment_id: uuid.UUID) -> list[dict[str, Any]]:
    a = assessment_or_404(db, p, assessment_id)
    require_section(db, p, "penalty.waive", a.section_id)
    rows = db.execute(
        select(Submission, User.full_name)
        .join(User, User.id == Submission.student_id)
        .where(Submission.assessment_id == a.id, Submission.is_late.is_(True))
        .order_by(Submission.submitted_at)
    )
    return [
        {
            "submissionId": str(s.id),
            "studentName": name,
            "submittedAt": iso(s.submitted_at),
            "penaltyPercent": float(s.penalty_percent or 0),
            "waived": bool(s.waived),
            "waiverReason": s.waiver_reason or "",
        }
        for s, name in rows
    ]
