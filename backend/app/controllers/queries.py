"""Reusable, performance-sensitive reads shared by several features. Every multi-row loader works in batches
(one query per table, never one per student) so screens stay free of N+1 queries.

This module sits below permissions.py in the import order: it never imports permissions or controllers.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import Any, TypeVar

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session, selectinload

from app.config import get_settings
from app.constants import SETTINGS_REGISTRY
from app.controllers.formatting import is_major
from app.controllers.workload_math import WorkItem
from app.database import Base
from app.exceptions import NotFound
from app.models.models import (
    Assessment,
    Board,
    BoardMember,
    Card,
    Course,
    DueDateOverride,
    Enrollment,
    Grade,
    GuardianLink,
    Institution,
    InstitutionSetting,
    MfaFactor,
    Role,
    Section,
    Submission,
    Term,
    User,
    UserRole,
)
from app.utils import utcnow

M = TypeVar("M", bound=Base)

# ============================================================
# COMMON
# ============================================================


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


def role_keys_by_user(db: Session, user_ids: list[uuid.UUID] | set[uuid.UUID]) -> dict[uuid.UUID, set[str]]:
    out: dict[uuid.UUID, set[str]] = defaultdict(set)
    if user_ids:
        rows = db.execute(
            select(UserRole.user_id, Role.key)
            .join(Role, Role.id == UserRole.role_id)
            .where(UserRole.user_id.in_(list(user_ids)))
        )
        for uid, key in rows:
            out[uid].add(key)
    return out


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


# ============================================================
# FEATURE 01: USER AUTHENTICATION
# ============================================================


def user_by_email(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == email.strip().lower()))


def confirmed_factors(db: Session, user_id: uuid.UUID) -> list[MfaFactor]:
    stmt = select(MfaFactor).where(MfaFactor.user_id == user_id, MfaFactor.confirmed_at.is_not(None))
    return list(db.scalars(stmt))


def mfa_required_for(db: Session, user: User) -> bool:
    required = set(get_settings().mfa_required_roles)
    if not required:
        return False
    return bool(role_keys_by_user(db, [user.id]).get(user.id, set()) & required)


# ============================================================
# FEATURE 04: COURSE AND SECTION MANAGEMENT
# ============================================================


def institution_timezone(db: Session, institution_id: uuid.UUID) -> str:
    return db.scalar(select(Institution.timezone).where(Institution.id == institution_id)) or "UTC"


def current_term(db: Session, institution_id: uuid.UUID) -> Term | None:
    """The active term containing today; else the next upcoming one; else the latest."""
    today = utcnow().date()
    terms = list(db.scalars(select(Term).where(Term.institution_id == institution_id, Term.status == "active")))
    inside = [t for t in terms if t.start_date <= today <= t.end_date]
    if inside:
        return min(inside, key=lambda t: t.end_date)
    upcoming = [t for t in terms if t.start_date > today]
    if upcoming:
        return min(upcoming, key=lambda t: t.start_date)
    return max(terms, key=lambda t: t.end_date) if terms else None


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


# ============================================================
# FEATURE 06: UNIFIED DEADLINE CALENDAR
# ============================================================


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


# ============================================================
# FEATURE 11: PERSONAL WORKLOAD DASHBOARD
# ============================================================


def student_work_items(
    db: Session, students: list[User], start: datetime, end: datetime, *, include_submitted: bool = True
) -> dict[uuid.UUID, list[WorkItem]]:
    """Every student's work in [start, end): published, non-canceled assessments of their active sections (with
    their effective due date) plus their assigned board cards. One set of queries per institution.

    The window is widened by `workload.spread_days`, because work due after `end` still loads days inside it."""
    out: dict[uuid.UUID, list[WorkItem]] = {s.id: [] for s in students}
    by_institution: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    for s in students:
        by_institution[s.institution_id].append(s.id)
    for institution_id, ids in by_institution.items():
        min_weight = float(get_setting(db, institution_id, "clash.major_weight_min"))
        major_kinds = list(get_setting(db, institution_id, "clash.major_types"))
        query_end = end + timedelta(days=int(get_setting(db, institution_id, "workload.spread_days")))
        rows = db.execute(
            join_section_course(select(Assessment, Course.code, Course.id, Enrollment.student_id))
            .join(
                Enrollment,
                (Enrollment.section_id == Section.id)
                & Enrollment.student_id.in_(ids)
                & (Enrollment.status == "active"),
            )
            .where(
                Assessment.state == "published",
                Assessment.canceled_at.is_(None),
                Assessment.due_at < query_end + timedelta(days=60),  # overrides only move dates later
            )
        ).all()
        assessment_ids = list({a.id for a, *_ in rows})
        overrides = overrides_for(db, ids, assessment_ids)
        submitted = set(submissions_for(db, ids, assessment_ids))
        for a, code, course_id, sid in rows:
            override = overrides.get((sid, a.id))
            due = max(a.due_at, override) if override is not None else a.due_at
            done = (sid, a.id) in submitted
            if not (start <= due < query_end) or (done and not include_submitted):
                continue
            major = is_major(a.kind, float(a.weight), min_weight, major_kinds)
            out[sid].append(
                WorkItem(
                    "assessment",
                    a.id,
                    a.title,
                    code,
                    a.kind,
                    float(a.weight),
                    due,
                    a.release_at,
                    a.estimated_effort_hours,
                    done,
                    major,
                    course_id,
                )
            )
        cards = db.execute(
            select(Card, Course.code, Course.id, BoardMember.user_id)
            .join(Board, Board.id == Card.board_id)
            .join(BoardMember, (BoardMember.board_id == Board.id) & BoardMember.user_id.in_(ids))
            .join(Section, Section.id == Board.section_id)
            .join(Course, Course.id == Section.course_id)
            .where(Card.due_at.is_not(None), Card.due_at >= start, Card.due_at < query_end)
        ).all()
        for card, code, course_id, uid in cards:
            if str(uid) in (card.assignee_ids or []) and card.due_at is not None:
                out[uid].append(
                    WorkItem(
                        "card",
                        card.id,
                        card.title,
                        code,
                        "task",
                        0.0,
                        card.due_at,
                        None,
                        card.effort_hours,
                        False,
                        False,
                        course_id,
                    )
                )
    return out


# ============================================================
# FEATURE 25: AUDIT LOGS AND SYSTEM CONFIGURATION
# ============================================================


def get_setting(db: Session, institution_id: uuid.UUID, key: str) -> Any:
    """An institution setting, or its registry default. Cached per session (one query per institution)."""
    if key not in SETTINGS_REGISTRY:
        raise NotFound(f"There's no setting called '{key}'.")
    cache: dict[uuid.UUID, dict[str, Any]] = db.info.setdefault("settings_cache", {})
    if institution_id not in cache:
        rows = db.scalars(select(InstitutionSetting).where(InstitutionSetting.institution_id == institution_id))
        cache[institution_id] = {r.key: r.value for r in rows}
    return cache[institution_id].get(key, SETTINGS_REGISTRY[key].default)
