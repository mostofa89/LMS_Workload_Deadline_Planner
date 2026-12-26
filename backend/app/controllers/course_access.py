"""F04 scoped grants. Never use the flattened capability union to authorize a section."""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass

from sqlalchemy import Select, false, or_, select
from sqlalchemy.orm import Session

from app.controllers.exceptions import Conflict, NotFound, PermissionDenied
from app.models import (
    Assessment,
    Cohort,
    Course,
    Enrollment,
    PermissionOverride,
    Section,
    Term,
    User,
)
from app.views.schemas import Principal as Identity

ADMIN = {"course.read", "course.manage", "enrollment.manage", "term.manage", "term.archive", "submission.read"}
TA_CAPS = {
    "course.read",
    "assessment.read",
    "submission.read",
    "extension.read",
    "submission.grade",
    "workload.read",
    "discussion.moderate",
    "assessment.create",
    "assessment.update",
    "analytics.read",
    "board.manage",
    "announcement.manage",
}
DEFAULTS = {
    "admin": ADMIN,
    "superadmin": ADMIN,
    "registrar": {"course.read", "term.manage", "term.archive", "exam.read"},
    "department_head": {"assessment.read", "course.read"},
    "coordinator": {"assessment.read", "course.read", "submission.read"},
    "instructor": {"assessment.read", "assessment.update", "course.read", "submission.read", "enrollment.manage"},
    "teaching_assistant": TA_CAPS,
    "student": {"self.read", "studyplan.manage"},
    "parent": {"guardian.read_linked"},
}


@dataclass(frozen=True)
class Grant:
    role_key: str
    caps: set[str]
    scope_type: str
    scope_id: uuid.UUID | None


@dataclass
class Principal:
    user: User
    ip: str | None
    grants: list[Grant]

    @property
    def id(self):
        return self.user.id

    @property
    def institution_id(self):
        return self.user.institution_id

    def scopes(self, cap: str) -> dict[str, set[uuid.UUID]]:
        scopes = defaultdict(set)
        for grant in self.grants:
            if cap in grant.caps and grant.scope_id is not None:
                scopes[grant.scope_type].add(grant.scope_id)
        return scopes

    def has_self(self, cap: str) -> bool:
        return any(g.scope_type == "self" and cap in g.caps for g in self.grants)

    def has(self, cap: str) -> bool:
        return self.institution_id in self.scopes(cap).get("institution", set())

    def require(self, cap: str) -> None:
        if not self.has(cap):
            raise PermissionDenied()


def academic_principal(db: Session, identity: Identity) -> Principal:
    user = db.get(User, identity.id)
    if not user or not user.institution_id or user.institution_id != identity.institution_id:
        raise PermissionDenied()
    overrides = {
        r.role_key: r.overrides
        for r in db.scalars(
            select(PermissionOverride).where(PermissionOverride.institution_id == user.institution_id)
        )
    }
    grants = []
    for assignment in user.roles:
        role = assignment.role
        if role.institution_id not in (None, user.institution_id):
            continue
        scope, scope_id = assignment.scope_type, assignment.scope_id
        if scope == "institution":
            if scope_id not in (None, user.institution_id):
                continue
            scope_id = user.institution_id
        caps = {c.capability for c in role.capabilities} | DEFAULTS.get(role.key, set())
        for key, allowed in overrides.get(role.key, {}).items():
            if allowed:
                caps.add(key)
            else:
                caps.discard(key)
        if role.key == "teaching_assistant":
            caps &= TA_CAPS
        if assignment.granted_capabilities is not None:
            caps.intersection_update(assignment.granted_capabilities)
        grants.append(Grant(role.key, caps, scope, scope_id))
    return Principal(user, identity.ip, grants)


@dataclass(frozen=True)
class SectionCtx:
    section_id: uuid.UUID
    course_id: uuid.UUID
    department_id: uuid.UUID
    program_id: uuid.UUID | None
    institution_id: uuid.UUID


def section_ctx(db: Session, section_id: uuid.UUID) -> SectionCtx:
    row = db.execute(
        select(Section.id, Course.id, Course.department_id, Cohort.program_id, Course.institution_id)
        .join(Course, Section.course_id == Course.id)
        .outerjoin(Cohort, Section.cohort_id == Cohort.id)
        .where(Section.id == section_id)
    ).first()
    if row is None:
        raise NotFound()
    return SectionCtx(*row)


def can_on_section(p: Principal, cap: str, ctx: SectionCtx) -> bool:
    s = p.scopes(cap)
    return (
        ctx.institution_id in s.get("institution", set())
        or ctx.department_id in s.get("department", set())
        or (ctx.program_id is not None and ctx.program_id in s.get("program", set()))
        or ctx.section_id in s.get("section", set())
    )


def require_section(db: Session, p: Principal, cap: str, section_id: uuid.UUID) -> SectionCtx:
    ctx = section_ctx(db, section_id)
    if ctx.institution_id != p.institution_id or not can_on_section(p, cap, ctx):
        raise PermissionDenied()
    return ctx


def can_on_department(p: Principal, cap: str, department_id: uuid.UUID) -> bool:
    s = p.scopes(cap)
    return p.institution_id in s.get("institution", set()) or department_id in s.get("department", set())


def section_ids_stmt(p: Principal, cap: str) -> Select[tuple[uuid.UUID]]:
    """Section ids where `p` holds `cap`, as a subquery."""
    s = p.scopes(cap)
    conds = []
    if s.get("institution"):
        conds.append(Course.institution_id.in_(s["institution"]))
    if s.get("department"):
        conds.append(Course.department_id.in_(s["department"]))
    if s.get("program"):
        conds.append(Cohort.program_id.in_(s["program"]))
    if s.get("section"):
        conds.append(Section.id.in_(s["section"]))
    stmt = (
        select(Section.id)
        .join(Course, Section.course_id == Course.id)
        .outerjoin(Cohort, Section.cohort_id == Cohort.id)
    )
    return stmt.where(or_(*conds)) if conds else stmt.where(false())


def enrolled_section_ids_stmt(student_id: uuid.UUID) -> Select[tuple[uuid.UUID]]:
    return select(Enrollment.section_id).where(Enrollment.student_id == student_id, Enrollment.status == "active")


def readable_section_ids_stmt(p: Principal, staff_cap: str) -> Select[tuple[uuid.UUID]]:
    """Sections readable as staff (`staff_cap`) or as an enrolled student."""
    staff = section_ids_stmt(p, staff_cap)
    if p.has_self("self.read"):
        return staff.union(enrolled_section_ids_stmt(p.id))  # type: ignore[return-value]
    return staff


def is_enrolled(db: Session, student_id: uuid.UUID, section_id: uuid.UUID) -> bool:
    stmt = select(Enrollment.id).where(
        Enrollment.student_id == student_id, Enrollment.section_id == section_id, Enrollment.status == "active"
    )
    return db.scalar(stmt) is not None


def can_read_section(db: Session, p: Principal, ctx: SectionCtx, staff_cap: str) -> bool:
    if ctx.institution_id != p.institution_id:
        return False
    if can_on_section(p, staff_cap, ctx):
        return True
    return p.has_self("self.read") and is_enrolled(db, p.id, ctx.section_id)


def ensure_writable(db: Session, section: Section) -> None:
    """Archived terms and courses are read-only."""
    course = db.get(Course, section.course_id)
    term = db.get(Term, course.term_id) if course else None
    if course is None or course.status == "archived" or (term is not None and term.status == "archived"):
        raise Conflict("This course's term is archived. Archived terms are read-only.", code="TERM_ARCHIVED")


def assessment_or_404(db: Session, p: Principal, assessment_id: uuid.UUID) -> Assessment:
    assessment = db.get(Assessment, assessment_id)
    if assessment is None:
        raise NotFound()
    ctx = section_ctx(db, assessment.section_id)
    if ctx.institution_id != p.institution_id:
        raise NotFound()
    if can_on_section(p, "assessment.read", ctx):
        return assessment
    if (
        p.has_self("self.read")
        and assessment.state == "published"
        and assessment.canceled_at is None
        and is_enrolled(db, p.id, assessment.section_id)
    ):
        return assessment
    raise NotFound()
