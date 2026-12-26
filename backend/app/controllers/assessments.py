"""Assessments (feature 5): drafts, publishing now or later, moving a due date, and what staff and students see."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.controllers.academics import section_teachers
from app.controllers.course_access import (
    Principal,
    assessment_or_404,
    ensure_writable,
    readable_section_ids_stmt,
    require_section,
    section_ctx,
    section_ids_stmt,
)
from app.controllers.course_queries import audit
from app.controllers.deadline_checks import prepublish_warnings, suggest_dates
from app.controllers.exceptions import AppError, Conflict, ValidationFailed
from app.controllers.formatting import difficulty_of, format_when, iso, priority_of
from app.controllers.late_policy import UI_LATE_POLICIES, apply_late_policy, late_policy_dict, late_policy_label
from app.controllers.queries import overrides_for, students_in_sections, submissions_for
from app.controllers.reminders import notify
from app.database import utcnow
from app.models import (
    Assessment,
    Course,
    Enrollment,
    ExtensionRequest,
    Role,
    Section,
    Submission,
    User,
    UserRole,
    WorkloadEstimate,
)

ASSESSMENT_KINDS = ("assignment", "quiz", "exam", "project", "presentation", "lab")
# Backend kind -> the web UI's event/assignment type.
UI_KIND = {"lab": "assignment", "project": "project_milestone"}
UI_KIND_IN = {"project_milestone": "project", "study_session": "assignment"}


def active_students(db: Session, section_id: uuid.UUID) -> list[User]:
    return list(
        db.scalars(
            select(User)
            .join(Enrollment, Enrollment.student_id == User.id)
            .where(Enrollment.section_id == section_id, Enrollment.status == "active", User.status == "active")
        )
    )


def assessment_course(db: Session, a: Assessment) -> Course:
    course = db.scalar(select(Course).join(Section, Section.course_id == Course.id).where(Section.id == a.section_id))
    assert course is not None
    return course


def section_coordinators(db: Session, section_id: uuid.UUID) -> list[User]:
    """Coordinators whose program (or institution) scope covers the section."""
    ctx = section_ctx(db, section_id)
    scope = UserRole.scope_type == "institution"
    if ctx.program_id is not None:
        scope = scope | ((UserRole.scope_type == "program") & (UserRole.scope_id == ctx.program_id))
    return list(
        db.scalars(
            select(User)
            .join(UserRole, UserRole.user_id == User.id)
            .join(Role, Role.id == UserRole.role_id)
            .where(Role.key == "coordinator", User.institution_id == ctx.institution_id, scope)
            .distinct()
        )
    )


def assessment_detail(db: Session, a: Assessment) -> dict[str, Any]:
    course = assessment_course(db, a)
    return {
        "id": a.id,
        "section_id": a.section_id,
        "course_code": course.code,
        "course_title": course.title,
        "kind": a.kind,
        "title": a.title,
        "description": a.description,
        "release_at": a.release_at,
        "due_at": a.due_at,
        "weight": float(a.weight),
        "max_marks": float(a.max_marks),
        "estimated_effort_hours": float(a.estimated_effort_hours),
        "difficulty": a.difficulty,
        "state": a.state,
        "publish_at": a.publish_at,
        "version": a.version,
        "late_policy": late_policy_dict(a),
    }


def get_assessment(db: Session, p: Principal, assessment_id: uuid.UUID) -> dict[str, Any]:
    return assessment_detail(db, assessment_or_404(db, p, assessment_id))


def create_assessment(
    db: Session, p: Principal, fields: dict[str, Any], late_policy: dict[str, Any] | None
) -> Assessment:
    """A draft assessment in a section the caller may create assessments in."""
    require_section(db, p, "assessment.create", fields["section_id"])
    section = db.get(Section, fields["section_id"])
    assert section is not None
    ensure_writable(db, section)
    if fields.get("release_at") and fields["release_at"] >= fields["due_at"]:
        raise ValidationFailed("The release date must be before the due date.")
    a = Assessment(created_by=p.id, state="draft", **fields)
    db.add(a)
    apply_late_policy(a, late_policy, p.id)
    db.flush()
    db.add(WorkloadEstimate(assessment_id=a.id, source="instructor", hours=a.estimated_effort_hours, created_by=p.id))
    audit(
        db,
        p,
        "academic.assessment_created",
        "academic",
        f"Assessment '{a.title}' created",
        target_type="assessment",
        target_id=a.id,
    )
    return a


def update_assessment(
    db: Session,
    p: Principal,
    assessment_id: uuid.UUID,
    expected_version: int,
    changes: dict[str, Any],
    late_policy: dict[str, Any] | None,
    confirm_reschedule: bool,
    confirm_warnings: bool,
) -> dict[str, Any]:
    """Edit with optimistic concurrency (`expected_version`). Moving a published due date needs confirmation,
    re-checks clashes/overload and notifies every enrolled student."""
    a = assessment_or_404(db, p, assessment_id)
    require_section(db, p, "assessment.update", a.section_id)
    db.refresh(a, with_for_update={"of": Assessment})
    ensure_writable(db, db.get(Section, a.section_id))  # type: ignore[arg-type]
    if expected_version != a.version:
        raise Conflict(
            "Someone else changed this assessment. Reload it and apply your edits again.", code="VERSION_CONFLICT"
        )
    new_due = changes.get("due_at")
    rescheduling = new_due is not None and new_due != a.due_at and a.state in ("published", "scheduled")
    release = changes.get("release_at", a.release_at)
    if release and release >= changes.get("due_at", a.due_at):
        raise ValidationFailed("The release date must be before the due date.")
    if rescheduling:
        if not confirm_reschedule:
            raise AppError(
                "Students will be notified of the new due date. Confirm to reschedule.",
                code="RESCHEDULE_CONFIRMATION_REQUIRED",
                status_code=409,
                details={"old_due_at": iso(a.due_at), "new_due_at": iso(new_due)},
            )
        warnings = prepublish_warnings(db, a, new_due)
        if warnings and not confirm_warnings:
            raise AppError(
                "The new date clashes or overloads students. Review the warnings.",
                code="PUBLISH_WARNINGS",
                status_code=409,
                details={"warnings": warnings, "suggestions": suggest_dates(db, a)},
            )
    if "estimated_effort_hours" in changes and changes["estimated_effort_hours"] != a.estimated_effort_hours:
        db.add(
            WorkloadEstimate(
                assessment_id=a.id, source="instructor", hours=changes["estimated_effort_hours"], created_by=p.id
            )
        )
    due = changes.pop("due_at", None)
    for key, value in changes.items():
        setattr(a, key, value)
    apply_late_policy(a, late_policy, p.id)
    if due is not None and rescheduling:
        _reschedule(db, p, a, due)
    else:
        if due is not None:
            a.due_at = due
        a.version += 1
        audit(
            db,
            p,
            "academic.assessment_updated",
            "academic",
            f"Assessment '{a.title}' edited",
            target_type="assessment",
            target_id=a.id,
            meta={"fields": sorted([*changes, *(["due_at"] if due else [])])},
        )
    db.flush()
    return assessment_detail(db, a)


def _reschedule(db: Session, p: Principal, a: Assessment, new_due: datetime) -> None:
    """Move a published due date: bump the version, notify every enrolled student, audit before/after."""
    old_due, a.due_at = a.due_at, new_due
    a.version += 1
    course = assessment_course(db, a)
    for student in active_students(db, a.section_id):
        notify(
            db,
            student,
            "assessment_rescheduled",
            {
                "title": a.title,
                "course": course.code,
                "old_when": format_when(old_due, student.timezone),
                "when": format_when(new_due, student.timezone),
            },
            data={"assessment_id": str(a.id)},
            idempotency_key=f"resched:{a.id}:{a.version}:{student.id}",
        )
    audit(
        db,
        p,
        "academic.assessment_rescheduled",
        "academic",
        f"Due date changed for '{a.title}'",
        target_type="assessment",
        target_id=a.id,
        meta={"old_due_at": old_due.isoformat(), "new_due_at": iso(new_due)},
    )


def publish_assessment(
    db: Session, p: Principal, assessment_id: uuid.UUID, publish_at: datetime | None, confirm: bool
) -> tuple[Assessment, list[dict[str, Any]]]:
    """Publish now or schedule. Clash/overload warnings must be acknowledged (`confirm`)."""
    a = assessment_or_404(db, p, assessment_id)
    require_section(db, p, "assessment.publish", a.section_id)
    db.refresh(a, with_for_update={"of": Assessment})
    ensure_writable(db, db.get(Section, a.section_id))  # type: ignore[arg-type]
    if a.state in ("published", "canceled"):
        raise Conflict(f"This assessment is already {a.state}.", code="INVALID_STATE")
    warnings = prepublish_warnings(db, a)
    if warnings and not confirm:
        raise AppError(
            "Publishing this date clashes or overloads students. Review the warnings, pick another date, "
            "or publish anyway.",
            code="PUBLISH_WARNINGS",
            status_code=409,
            details={"warnings": warnings, "suggestions": suggest_dates(db, a)},
        )
    now = utcnow()
    if publish_at and publish_at > now:
        a.state, a.publish_at = "scheduled", publish_at
    else:
        _publish_now(db, a, now)
    action = "academic.assessment_published" if a.state == "published" else "academic.assessment_scheduled"
    audit(
        db,
        p,
        action,
        "academic",
        f"'{a.title}' {a.state}",
        target_type="assessment",
        target_id=a.id,
        meta={"warnings_acknowledged": [w["code"] for w in warnings]},
    )
    return a, warnings


def _publish_now(db: Session, a: Assessment, now: datetime) -> None:
    a.state, a.published_at = "published", now
    course = assessment_course(db, a)
    for student in active_students(db, a.section_id):
        notify(
            db,
            student,
            "assessment_published",
            {"title": a.title, "kind": a.kind, "course": course.code, "when": format_when(a.due_at, student.timezone)},
            data={"assessment_id": str(a.id)},
            idempotency_key=f"published:{a.id}:{student.id}",
        )


def publish_scheduled(db: Session, now: datetime | None = None) -> int:
    """Worker job: publish assessments whose publish_at has passed (rows locked, so two workers can't both)."""
    now = now or utcnow()
    due = db.scalars(
        select(Assessment)
        .where(Assessment.state == "scheduled", Assessment.publish_at <= now)
        .with_for_update(skip_locked=True, of=Assessment)
    ).all()
    for a in due:
        _publish_now(db, a, now)
    return len(due)


def cancel_assessment(db: Session, p: Principal, assessment_id: uuid.UUID, reason: str) -> dict[str, Any]:
    a = assessment_or_404(db, p, assessment_id)
    require_section(db, p, "assessment.update", a.section_id)
    if a.state != "canceled":
        a.state, a.canceled_at = "canceled", utcnow()
        a.version += 1
        audit(
            db,
            p,
            "academic.assessment_canceled",
            "academic",
            f"'{a.title}' canceled",
            target_type="assessment",
            target_id=a.id,
            meta={"reason": reason},
        )
    return assessment_detail(db, a)


def _assessment_card(a: Assessment, section: Section, submissions: int, students: int, now: datetime) -> dict[str, Any]:
    if a.state == "published":
        status = "closed" if a.due_at < now else "published"
    else:
        status = "scheduled" if a.state == "scheduled" else "draft"
    return {
        "id": str(a.id),
        "courseId": str(section.id),
        "courseCode": section.course.code,
        "title": a.title,
        "type": UI_KIND.get(a.kind, a.kind),
        "dueAt": iso(a.due_at),
        "estimatedHours": float(a.estimated_effort_hours),
        "maxMarks": float(a.max_marks),
        "weightage": float(a.weight),
        "submissionsCount": submissions,
        "totalStudents": students,
        "status": status,
        "latePolicy": late_policy_label(a),
    }


def staff_assessments(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Teaching staff's assessment table (drafts and scheduled included)."""
    sections = list(db.scalars(section_ids_stmt(p, "assessment.read")))
    if not sections:
        return []
    rows = db.execute(
        select(Assessment, Section)
        .join(Section, Section.id == Assessment.section_id)
        .where(Assessment.section_id.in_(sections), Assessment.canceled_at.is_(None))
        .options(selectinload(Section.course))
        .order_by(Assessment.due_at)
    ).all()
    ids = [a.id for a, _ in rows]
    submissions = (
        dict(
            db.execute(
                select(Submission.assessment_id, func.count())
                .where(Submission.assessment_id.in_(ids))
                .group_by(Submission.assessment_id)
            )
            .tuples()
            .all()
        )
        if ids
        else {}
    )
    students = dict(
        db.execute(
            select(Enrollment.section_id, func.count())
            .where(Enrollment.section_id.in_(sections), Enrollment.status == "active")
            .group_by(Enrollment.section_id)
        )
        .tuples()
        .all()
    )
    now = utcnow()
    return [_assessment_card(a, s, submissions.get(a.id, 0), students.get(s.id, 0), now) for a, s in rows]


def create_assessment_from_ui(db: Session, p: Principal, body: dict[str, Any]) -> dict[str, Any]:
    """The create-assessment dialog: create, attach the named late policy, publish (warnings acknowledged)."""
    if body["late_policy"] not in UI_LATE_POLICIES:
        raise ValidationFailed("Choose one of the listed late policies.", code="UNKNOWN_LATE_POLICY")
    fields = {
        "section_id": body["course_id"],
        "kind": UI_KIND_IN.get(body["type"], body["type"]),
        "title": body["title"],
        "description": body["description"],
        "due_at": body["due_at"],
        "weight": body["weightage"],
        "max_marks": body["max_marks"],
        "estimated_effort_hours": body["estimated_hours"],
    }
    a = create_assessment(db, p, fields, UI_LATE_POLICIES[body["late_policy"]])
    warnings: list[dict[str, Any]] = []
    if body["publish"]:
        a, warnings = publish_assessment(db, p, a.id, None, confirm=True)
    section = db.get(Section, a.section_id)
    assert section is not None
    students = len(students_in_sections(db, [section.id]))
    return {**_assessment_card(a, section, 0, students, utcnow()), "warnings": warnings}


def _visible_assessment_rows(db: Session, p: Principal) -> list[tuple[Assessment, Section]]:
    """Students see published work in their sections; staff also see drafts and scheduled items."""
    readable = list(db.scalars(readable_section_ids_stmt(p, "assessment.read")))
    if not readable:
        return []
    staff = set(db.scalars(section_ids_stmt(p, "assessment.read")))
    rows = db.execute(
        select(Assessment, Section)
        .join(Section, Section.id == Assessment.section_id)
        .where(Assessment.section_id.in_(readable), Assessment.canceled_at.is_(None))
        .options(selectinload(Section.course))
        .order_by(Assessment.due_at)
    ).all()
    return [(a, s) for a, s in rows if a.state == "published" or s.id in staff]


def _assignment_cards(db: Session, p: Principal, rows: list[tuple[Assessment, Section]]) -> list[dict[str, Any]]:
    """The web UI's `Assignment` shape for the caller: their effective due date, submission, grade, extension."""
    if not rows:
        return []
    ids = [a.id for a, _ in rows]
    overrides = {aid: due for (_, aid), due in overrides_for(db, [p.id], ids).items()}
    subs = {aid: s for (_, aid), s in submissions_for(db, [p.id], ids).items()}
    extended = dict(
        db.execute(
            select(ExtensionRequest.assessment_id, ExtensionRequest.approved_due_at).where(
                ExtensionRequest.student_id == p.id,
                ExtensionRequest.assessment_id.in_(ids),
                ExtensionRequest.status == "approved",
            )
        )
        .tuples()
        .all()
    )
    now, out = utcnow(), []
    for a, section in rows:
        course, sub = section.course, subs.get(a.id)
        due = max(a.due_at, overrides[a.id]) if a.id in overrides else a.due_at
        lines = [ln.strip(" -•*\t") for ln in (a.description or "").splitlines() if ln.strip()]
        status = (
            ("graded" if sub.grade is not None else "submitted") if sub else ("overdue" if due < now else "pending")
        )
        card: dict[str, Any] = {
            "id": str(a.id),
            "courseId": str(section.id),
            "courseCode": course.code,
            "courseName": course.title,
            "courseColor": course.color,
            "title": a.title,
            "type": UI_KIND.get(a.kind, a.kind),
            "kind": a.kind,
            "state": a.state,
            "description": lines[0] if lines else "",
            "instructions": lines[1:],
            "attachments": [],
            "maxMarks": float(a.max_marks),
            "weightage": float(a.weight),
            "estimatedHours": float(a.estimated_effort_hours),
            "publishedAt": iso(a.published_at or a.release_at or a.created_at),
            "dueAt": iso(due),
            "status": status,
            "priority": priority_of(float(a.weight), due, sub is not None, now),
            "difficulty": difficulty_of(a.difficulty, float(a.estimated_effort_hours)),
            "latePolicy": late_policy_label(a),
            "submissionType": a.submission_type,
        }
        if a.id in extended:
            card["extendedDeadline"] = iso(extended[a.id])
        if sub is not None:
            late_hours = (sub.submitted_at - sub.effective_due_at).total_seconds() / 3600
            card.update(
                submissionId=str(sub.id),
                submittedAt=iso(sub.submitted_at),
                lateByHours=max(0, round(late_hours, 1)) if sub.is_late else 0,
                penaltyApplied=0 if sub.waived else float(sub.penalty_percent),
            )
            if sub.grade is not None:
                card.update(
                    grade=float(sub.grade.raw_score),
                    adjustedMarks=float(sub.grade.adjusted_score),
                    feedback=sub.grade.feedback,
                )
        out.append(card)
    return out


def my_assignments(db: Session, p: Principal) -> list[dict[str, Any]]:
    return _assignment_cards(db, p, _visible_assessment_rows(db, p))


def my_assignment(db: Session, p: Principal, assessment_id: uuid.UUID) -> dict[str, Any]:
    a = assessment_or_404(db, p, assessment_id)
    section = db.get(Section, a.section_id)
    assert section is not None
    return _assignment_cards(db, p, [(a, section)])[0]


def section_instructors(db: Session, section_id: uuid.UUID) -> list[User]:
    section = db.get(Section, section_id)
    assert section is not None
    return list(db.scalars(select(User).where(User.id.in_(section_teachers(db, section, {"instructor"})))))
