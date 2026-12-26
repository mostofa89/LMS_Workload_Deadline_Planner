"""Reads that several features share. They work in batches: one query for each table, never one for each student."""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import datetime
from typing import Any, TypeVar

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session, selectinload

from app.controllers.exceptions import NotFound
from app.controllers.roles import institution_settings
from app.database import Base
from app.models import (
    Assessment,
    Course,
    DueDateOverride,
    Enrollment,
    Grade,
    GuardianLink,
    Role,
    Section,
    Submission,
    User,
    UserRole,
)

M = TypeVar("M", bound=Base)


def get_or_404(db: Session, model: type[M], obj_id: Any) -> M:
    obj = db.get(model, obj_id)
    if obj is None:
        raise NotFound()
    return obj


def load_users(db: Session, ids: list[uuid.UUID] | set[uuid.UUID]) -> dict[uuid.UUID, User]:
    """Users by id, with preferences, in one round trip."""
    if not ids:
        return {}
    stmt = select(User).where(User.id.in_(list(ids))).options(selectinload(User.preferences))
    return {u.id: u for u in db.scalars(stmt)}


def user_names(db: Session, ids: Iterable[uuid.UUID | None]) -> dict[uuid.UUID, str]:
    clean = [i for i in ids if i is not None]
    if not clean:
        return {}
    return dict(db.execute(select(User.id, User.full_name).where(User.id.in_(clean))).tuples().all())


def role_holders(db: Session, institution_id: uuid.UUID, role_key: str) -> list[User]:
    stmt = (
        select(User)
        .join(UserRole, UserRole.user_id == User.id)
        .join(Role, Role.id == UserRole.role_id)
        .where(User.institution_id == institution_id, Role.key == role_key, User.status == "active")
        .distinct()
    )
    return list(db.scalars(stmt))


def join_section_course(stmt: Select[Any]) -> Select[Any]:
    """Join a select over Assessment to its section and course."""
    return stmt.join(Section, Section.id == Assessment.section_id).join(Course, Course.id == Section.course_id)


def students_in_sections(db: Session, section_ids: list[uuid.UUID] | set[uuid.UUID]) -> set[uuid.UUID]:
    if not section_ids:
        return set()
    stmt = select(Enrollment.student_id).where(
        Enrollment.section_id.in_(list(section_ids)), Enrollment.status == "active"
    )
    return set(db.scalars(stmt))


def linked_student(db: Session, guardian_id: uuid.UUID) -> User | None:
    sid = db.scalar(
        select(GuardianLink.student_id).where(GuardianLink.guardian_id == guardian_id, GuardianLink.status == "active")
    )
    return db.get(User, sid) if sid else None


def avg_score_pct_stmt() -> Select[Any]:
    """Average grade as a percentage of max marks (assessments with marks only)."""
    return (
        select(func.avg(Grade.adjusted_score * 100.0 / Assessment.max_marks))
        .select_from(Grade)
        .join(Submission, Submission.id == Grade.submission_id)
        .join(Assessment, Assessment.id == Submission.assessment_id)
        .where(Assessment.max_marks > 0)
    )


def effective_due(db: Session, a: Assessment, student_id: uuid.UUID) -> datetime:
    """The due date for one student: an approved extension (override) can only move it later."""
    override = db.scalar(
        select(DueDateOverride.due_at).where(
            DueDateOverride.assessment_id == a.id, DueDateOverride.student_id == student_id
        )
    )
    return max(a.due_at, override) if override is not None else a.due_at


def overrides_for(
    db: Session, student_ids: list[uuid.UUID], assessment_ids: list[uuid.UUID]
) -> dict[tuple[uuid.UUID, uuid.UUID], datetime]:
    """(student, assessment) -> override due date."""
    if not student_ids or not assessment_ids:
        return {}
    rows = db.execute(
        select(DueDateOverride.student_id, DueDateOverride.assessment_id, DueDateOverride.due_at).where(
            DueDateOverride.student_id.in_(student_ids), DueDateOverride.assessment_id.in_(assessment_ids)
        )
    )
    return {(sid, aid): due for sid, aid, due in rows}


def submissions_for(
    db: Session, student_ids: list[uuid.UUID], assessment_ids: list[uuid.UUID]
) -> dict[tuple[uuid.UUID, uuid.UUID], Submission]:
    """(student, assessment) -> submission."""
    if not student_ids or not assessment_ids:
        return {}
    stmt = select(Submission).where(
        Submission.student_id.in_(student_ids), Submission.assessment_id.in_(assessment_ids)
    )
    return {(s.student_id, s.assessment_id): s for s in db.scalars(stmt)}


def institution_timezone(db: Session, institution_id: uuid.UUID | None) -> str:
    return institution_settings(db, institution_id).get("timezone", "UTC")
