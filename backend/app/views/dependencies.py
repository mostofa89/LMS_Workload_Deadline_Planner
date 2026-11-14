"""Request dependencies shared by the routes: principal and session injection, response type aliases,
fetch-and-authorize guards (a resource outside the caller's scope is a 404) and analytics filter parameters."""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from typing import Any, Literal

from fastapi import Depends, Query
from sqlalchemy.orm import Session

from app.controllers import data_types, permissions
from app.controllers.permissions import Principal, can_on_section, section_ctx
from app.database import get_db
from app.models.models import (
    Assessment,
    CalendarConnection,
    Course,
    Department,
    ExtensionRequest,
    GuardianLink,
    Program,
    Section,
    Submission,
    User,
)
from app.security import get_principal
from app.utils import (
    NotFound,
    PermissionDenied,
    utcnow,
)


def _visible(db: Session, p: Principal, assessment_id: uuid.UUID) -> Assessment:
    a = db.get(Assessment, assessment_id)
    if a is None or not permissions.can_view(db, p, a):
        raise NotFound()  # don't reveal existence across scopes
    return a


P = Depends(get_principal)


DB = Depends(get_db)


J = dict[str, Any]


L = list[dict[str, Any]]


def _target(db: Session, p: Principal, user_id: uuid.UUID) -> User:
    u = db.get(User, user_id)
    if u is None or u.institution_id != p.institution_id:
        raise NotFound()
    return u


def _get(db: Session, p: Principal, rid: uuid.UUID) -> ExtensionRequest:
    r = db.get(ExtensionRequest, rid)
    if r is None:
        raise NotFound()
    if r.student_id == p.id:
        return r
    a = db.get(Assessment, r.assessment_id)
    if a is None or not can_on_section(p, "extension.read", section_ctx(db, a.section_id)):
        raise NotFound()
    return r


def _sub(db: Session, submission_id: uuid.UUID) -> Submission:
    s = db.get(Submission, submission_id)
    if s is None:
        raise NotFound()
    return s


def _student_self(p: Principal) -> None:
    if not p.has_self("self.read"):
        raise PermissionDenied("This view is for students.")


def _moderator(db: Session, p: Principal, assessment_id: uuid.UUID) -> bool:
    a = db.get(Assessment, assessment_id)
    return a is not None and can_on_section(p, "discussion.moderate", section_ctx(db, a.section_id))


# Feature F21 / FR-21 — Submission and Progress Analytics (Owner: Member 4)
def filter_params(
    date_from: date | None = None,
    date_to: date | None = None,
    term_id: uuid.UUID | None = None,
    department_id: uuid.UUID | None = None,
    course_id: uuid.UUID | None = None,
    section_id: uuid.UUID | None = None,
    cohort_id: uuid.UUID | None = None,
    assessment_type: str | None = Query(None, max_length=20),
    status: Literal["on_time", "late", "missing"] | None = None,
) -> data_types.Filters:
    """Shared filters for charts, tables and exports (default: last 28 days)."""
    today = utcnow().date()
    return data_types.Filters(
        date_from or today - timedelta(days=28),
        date_to or today + timedelta(days=1),
        term_id,
        department_id,
        course_id,
        section_id,
        cohort_id,
        assessment_type,
        status,
    )


def _conn(db: Session, p: Principal, cid: uuid.UUID) -> CalendarConnection:
    c = db.get(CalendarConnection, cid)
    if c is None or c.user_id != p.id:
        raise NotFound()
    return c


def _link(db: Session, link_id: uuid.UUID) -> GuardianLink:
    link = db.get(GuardianLink, link_id)
    if link is None:
        raise NotFound()
    return link


def _scope_in_institution(db: Session, scope_type: str, scope_id: uuid.UUID, institution_id: uuid.UUID) -> bool:
    if scope_type == "department":
        d = db.get(Department, scope_id)
        return d is not None and d.institution_id == institution_id
    if scope_type == "program":
        pr = db.get(Program, scope_id)
        d = db.get(Department, pr.department_id) if pr else None
        return d is not None and d.institution_id == institution_id
    if scope_type == "section":
        s = db.get(Section, scope_id)
        c = db.get(Course, s.course_id) if s else None
        d = db.get(Department, c.department_id) if c else None
        return d is not None and d.institution_id == institution_id
    return scope_type == "institution"


def _staff_section(db: Session, p: Principal, section_id: uuid.UUID) -> tuple[Section, bool]:
    """The section whose teaching staff the caller may change, and whether they manage the course (admin)."""
    ctx = section_ctx(db, section_id)
    admin = can_on_section(p, "course.manage", ctx)
    if not (admin or can_on_section(p, "enrollment.manage", ctx)):
        raise PermissionDenied()
    s = db.get(Section, section_id)
    assert s is not None
    return s, admin
