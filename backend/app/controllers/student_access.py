"""Who may see one student (feature 2): the student, staff of their sections, their advisor and their guardians.
What a guardian or advisor sees also depends on what the student allows."""

from __future__ import annotations

import uuid

from sqlalchemy import cast, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from app.controllers.course_access import (
    Principal,
    can_on_section,
    enrolled_section_ids_stmt,
    section_ctx,
    section_ids_stmt,
)
from app.controllers.exceptions import NotFound, PermissionDenied
from app.controllers.settings import get_setting
from app.models import (
    AdvisorAssignment,
    Assessment,
    Enrollment,
    ExtensionRequest,
    GuardianLink,
    StoredFile,
    Submission,
    User,
    UserPreferences,
)


def advisor_level(db: Session, p: Principal, student_id: uuid.UUID) -> str | None:
    """None unless `p` is the student's active advisor; else the student's chosen visibility
    ("aggregate" or "detail")."""
    if not p.holds("student.read_assigned"):
        return None
    assigned = db.scalar(
        select(AdvisorAssignment.id).where(
            AdvisorAssignment.advisor_id == p.id,
            AdvisorAssignment.student_id == student_id,
            AdvisorAssignment.active.is_(True),
        )
    )
    if assigned is None:
        return None
    pref = db.get(UserPreferences, student_id)
    return pref.advisor_visibility if pref else "aggregate"


def guardian_fields(db: Session, p: Principal, student_id: uuid.UUID) -> set[str] | None:
    """Fields a guardian may see for this student, or None (no access). Requires an active, verified link,
    the student's consent when policy requires it, and stays within the institution's field ceiling."""
    if not p.holds("guardian.read_linked"):
        return None
    link = db.scalar(
        select(GuardianLink).where(
            GuardianLink.guardian_id == p.id,
            GuardianLink.student_id == student_id,
            GuardianLink.status == "active",
            GuardianLink.verified_at.is_not(None),
            GuardianLink.revoked_at.is_(None),
        )
    )
    if link is None:
        return None
    if get_setting(db, p.institution_id, "guardian.require_student_consent") and link.student_consented_at is None:
        return None
    return set(link.permitted_fields) & set(get_setting(db, p.institution_id, "guardian.allowed_fields"))


def can_access_student(
    db: Session, p: Principal, student_id: uuid.UUID, staff_cap: str | None, *, detail: bool = True
) -> bool:
    """The student themself; staff holding `staff_cap` on one of the student's sections; or the assigned
    advisor (for detail, only when the student allows it)."""
    if p.id == student_id and p.has_self("self.read"):
        return True
    student = db.get(User, student_id)
    if student is None or student.institution_id != p.institution_id:
        return False
    if staff_cap is not None:
        in_scope = db.scalar(
            select(Enrollment.id)
            .where(
                Enrollment.student_id == student_id,
                Enrollment.status == "active",
                Enrollment.section_id.in_(section_ids_stmt(p, staff_cap)),
            )
            .limit(1)
        )
        if in_scope is not None:
            return True
    level = advisor_level(db, p, student_id)
    return level is not None and (level == "detail" or not detail)


def require_student(
    db: Session, p: Principal, student_id: uuid.UUID, staff_cap: str | None, *, detail: bool = True
) -> None:
    if not can_access_student(db, p, student_id, staff_cap, detail=detail):
        raise PermissionDenied()


def require_assigned(db: Session, p: Principal, student_id: uuid.UUID) -> tuple[User, str]:
    """The advisee and the advisor's visibility level. 404 (not 403) so existence isn't revealed."""
    level = advisor_level(db, p, student_id)
    student = db.get(User, student_id) if level else None
    if level is None or student is None or student.institution_id != p.institution_id:
        raise NotFound()
    return student, level


def _active_section_ids(db: Session, student_id: uuid.UUID) -> list[uuid.UUID]:
    return list(db.scalars(enrolled_section_ids_stmt(student_id)))


def can_view_student_risk(db: Session, p: Principal, student_id: uuid.UUID) -> bool:
    if p.holds("ml.read") or advisor_level(db, p, student_id) is not None:
        return True
    return any(can_on_section(p, "risk.read", section_ctx(db, s)) for s in _active_section_ids(db, student_id))


def can_export_student(db: Session, p: Principal, student_id: uuid.UUID) -> bool:
    """One student's progress report: the advisor (student allows "detail"), a linked guardian, or staff
    holding `report.export` with submission access on one of the student's sections."""
    if p.holds("report.export_student") and (
        advisor_level(db, p, student_id) == "detail" or guardian_fields(db, p, student_id)
    ):
        return True
    if p.holds("report.export"):
        sections = _active_section_ids(db, student_id)
        return any(can_on_section(p, "submission.read", section_ctx(db, s)) for s in sections)
    return False


def can_review_extension(db: Session, p: Principal, req: ExtensionRequest) -> bool:
    """Advisors (assigned student's open request) and the help desk (disputed request) may add a recorded
    review. Neither decides - that needs `extension.approve`."""
    if not p.holds("extension.review"):
        return False
    student = db.get(User, req.student_id)
    if student is None or student.institution_id != p.institution_id:
        return False
    if advisor_level(db, p, req.student_id) is not None:
        return req.status in ("pending", "pending_coordinator", "countered") or req.disputed
    return p.holds("support.read") and req.disputed


def can_download(db: Session, p: Principal, f: StoredFile) -> bool:
    """The owner, or staff who can read the submission or extension request the file belongs to."""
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
