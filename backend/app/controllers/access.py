"""Permission checks and guards (who may see or change what).

Split out of app/controllers/controllers.py so the controllers keep only the main business logic.
"""

from __future__ import annotations

import uuid

from sqlalchemy import cast, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from app.controllers.permissions import (
    CAPABILITIES,
    SYSTEM_ROLES,
    Principal,
    advisor_level,
    can_on_section,
    guardian_fields,
    is_enrolled,
    section_ctx,
)
from app.models.models import (
    Assessment,
    Board,
    BoardMember,
    Course,
    Enrollment,
    ExtensionRequest,
    InstructorAssignment,
    Section,
    StoredFile,
    Submission,
    TAAssignment,
    Term,
    User,
)
from app.utils import Conflict, NotFound, PermissionDenied, ValidationFailed

# ==================================================================================================
# SHARED — used by several features (routers, helpers, settings and base classes)
# ==================================================================================================


def ensure_writable(db: Session, section: Section) -> None:
    course = db.get(Course, section.course_id)
    term = db.get(Term, course.term_id) if course else None
    if course is None or course.status == "archived" or (term and term.status == "archived"):
        raise Conflict("This course's term is archived. Archived terms are read-only.", code="TERM_ARCHIVED")


def require_staff(db: Session, p: Principal, a: Assessment, cap: str) -> None:
    ctx = section_ctx(db, a.section_id)
    if ctx.institution_id != p.institution_id or not can_on_section(p, cap, ctx):
        raise PermissionDenied()


def can_view(db: Session, p: Principal, a: Assessment) -> bool:
    ctx = section_ctx(db, a.section_id)
    if ctx.institution_id != p.institution_id:
        return False
    if can_on_section(p, "assessment.read", ctx):
        return True
    return (
        p.has_self("self.read")
        and a.state == "published"
        and a.canceled_at is None
        and is_enrolled(db, p.id, a.section_id)
    )


def is_agent(p: Principal) -> bool:
    return p.has("support.read")


# ==================================================================================================
# F2 / FR-02 — Role-Based Access Control
# ==================================================================================================


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
def _check_caps_known(caps: list[str]) -> None:
    unknown = sorted(set(caps) - set(CAPABILITIES))
    if unknown:
        raise ValidationFailed("Unknown capabilities: " + ", ".join(unknown), code="UNKNOWN_CAPABILITY")


# Capabilities only administrators hold. Whoever grants a role or issues a registration key must hold every
# one of these that the role carries, so access delegated to a "user manager" can never mint an administrator.
GOVERNANCE_CAPS: frozenset[str] = frozenset(
    set(SYSTEM_ROLES["superadmin"]["caps"])  # type: ignore[call-overload]
    - {c for k, v in SYSTEM_ROLES.items() if k not in ("admin", "superadmin") for c in v["caps"]}  # type: ignore[attr-defined]
)


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
def ensure_no_escalation(actor: Principal, caps: set[str], role_key: str | None = None) -> None:
    """Nobody can hand out administrator-only capabilities they don't hold, and only holders of
    `admin.manage` (super administrators) can grant the administrator roles themselves."""
    from app.controllers.constants import ADMIN_ROLES

    held = {c for g in actor.grants for c in g.caps}
    if (role_key in ADMIN_ROLES or "admin.manage" in caps) and "admin.manage" not in held:
        raise PermissionDenied("Only a super administrator can give administrator access.", code="ESCALATION_DENIED")
    missing = (caps & GOVERNANCE_CAPS) - held
    if missing:
        raise PermissionDenied(
            "You can't give administrative access you don't hold yourself.", code="ESCALATION_DENIED"
        )


# ==================================================================================================
# F4 / FR-04 — Course and Section Management
# ==================================================================================================


def _manages_institution(p: Principal) -> bool:
    return p.institution_id in p.scopes("course.manage").get("institution", set())


# ==================================================================================================
# F7 / FR-07 — Deadline Extension Workflow
# ==================================================================================================


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
def can_review_extension(db: Session, p: Principal, req: ExtensionRequest) -> bool:
    """F7 — an Academic Advisor may review an assigned student's open request; the Help Desk may review a
    disputed request in its institution. Neither can approve or reject (that needs `extension.approve`)."""
    if not p.has("extension.review"):
        return False
    student = db.get(User, req.student_id)
    if student is None or student.institution_id != p.institution_id:
        return False
    if advisor_level(db, p, req.student_id) is not None:
        return req.status in ("requested", "pending_coordinator", "countered") or req.disputed
    return p.has("support.read") and req.disputed


# ==================================================================================================
# F8 / FR-08 — Late Submission Policies
# ==================================================================================================


def can_download(db: Session, p: Principal, f: StoredFile) -> bool:
    """Owner, or staff who can read the submission / extension the file belongs to."""
    if f.owner_id == p.id:
        return True
    sub = db.scalar(select(Submission).where(Submission.file_id == f.id))
    if sub is not None:
        a = db.get(Assessment, sub.assessment_id)
        return a is not None and can_on_section(p, "submission.read", section_ctx(db, a.section_id))
    ext = db.scalar(select(ExtensionRequest).where(cast(ExtensionRequest.file_ids, JSONB).contains([str(f.id)])))
    if ext is not None:
        a = db.get(Assessment, ext.assessment_id)
        return a is not None and can_on_section(p, "extension.read", section_ctx(db, a.section_id))
    return False


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
def can_manage_late_policy(db: Session, p: Principal, a: Assessment) -> bool:
    ctx = section_ctx(db, a.section_id)
    if ctx.institution_id != p.institution_id:
        return False
    return can_on_section(p, "latepolicy.manage", ctx) or can_on_section(p, "assessment.update", ctx)


# ==================================================================================================
# F19 / FR-19 — Group Project Task Board
# ==================================================================================================


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def is_member(db: Session, board_id: uuid.UUID, user_id: uuid.UUID) -> bool:
    return db.get(BoardMember, (board_id, user_id)) is not None


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def can_manage(db: Session, p: Principal, b: Board) -> bool:
    return is_member(db, b.id, p.id) or can_on_section(p, "board.manage", section_ctx(db, b.section_id))


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def can_read(db: Session, p: Principal, b: Board) -> bool:
    return can_manage(db, p, b) or can_on_section(p, "course.read", section_ctx(db, b.section_id))


# ==================================================================================================
# F20 / FR-20 — Announcements and Discussion Threads
# ==================================================================================================


def _staff_on(db: Session, p_user_id: uuid.UUID, section_id: uuid.UUID) -> bool:
    return bool(
        db.scalar(
            select(InstructorAssignment.id).where(
                InstructorAssignment.section_id == section_id, InstructorAssignment.instructor_id == p_user_id
            )
        )
        or db.scalar(
            select(TAAssignment.id).where(TAAssignment.section_id == section_id, TAAssignment.ta_id == p_user_id)
        )
    )


# ==================================================================================================
# F22 / FR-22 — At-Risk Student Early Warning
# ==================================================================================================


# Feature F22 / FR-22 — At-Risk Student Early Warning (Owner: Member 4)
def can_view_student_risk(db: Session, p: Principal, student_id: uuid.UUID) -> bool:
    from app.controllers.permissions import advisor_level

    if p.has("ml.read") or advisor_level(db, p, student_id) is not None:
        return True
    sections = db.scalars(
        select(Enrollment.section_id).where(Enrollment.student_id == student_id, Enrollment.status == "active")
    )
    return any(can_on_section(p, "risk.read", section_ctx(db, s)) for s in sections)


# ==================================================================================================
# F23 / FR-23 — Report Export
# ==================================================================================================


# Feature F23 / FR-23 — Report Export (Owner: Member 4)
def can_export_student(db: Session, p: Principal, student_id: uuid.UUID) -> bool:
    """F23 — who may export one student's progress report: an assigned advisor (student allows
    "detail"), a linked guardian, or staff holding `report.export` on one of the student's sections."""
    if p.has("report.export_student"):
        if advisor_level(db, p, student_id) == "detail":
            return True
        if guardian_fields(db, p, student_id):
            return True
    if p.has("report.export"):
        secs = db.scalars(
            select(Enrollment.section_id).where(Enrollment.student_id == student_id, Enrollment.status == "active")
        ).all()
        return any(can_on_section(p, "submission.read", section_ctx(db, s)) for s in secs)
    return False


# ==================================================================================================
# EXTRA FEATURES — implemented in the code but outside the agreed F1–F25 list
# ==================================================================================================


# ==================================================================================================
# F29 / FR-29 — Advising and Interventions   [extra feature, outside F1–F25]
# ==================================================================================================


def require_assigned(db: Session, p: Principal, student_id: uuid.UUID) -> tuple[User, str]:
    level = advisor_level(db, p, student_id)
    if level is None:
        raise NotFound()  # don't reveal whether the student exists
    u = db.get(User, student_id)
    if u is None or u.institution_id != p.institution_id:
        raise NotFound()
    return u, level
