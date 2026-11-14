"""Routes for terms, departments, programs, cohorts, courses, sections, enrollment and rosters."""

from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile
from sqlalchemy.orm import Session

from app.controllers import (
    queries,
)
from app.controllers.domains import (
    courses,
)
from app.controllers.permissions import (
    Principal,
    can_read_section,
    require_section,
    section_ctx,
)
from app.database import get_db
from app.models.models import (
    Holiday,
    Section,
    User,
)
from app.security import get_principal, require
from app.utils import (
    NotFound,
    PermissionDenied,
    ValidationFailed,
)
from app.views import schemas
from app.views.dependencies import (
    _staff_section,
)
from app.views.serializers import (
    _course_out,
    _section_out,
)

# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
# Controllers: institution structure, terms, holidays, courses, sections,
# rosters, enrollment and staff assignment.
router = APIRouter(tags=["courses"])


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@router.get("/departments", response_model=list[schemas.DepartmentOut])
def departments(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[schemas.DepartmentOut]:
    return [
        schemas.DepartmentOut.model_validate(r, from_attributes=True) for r in queries.institution_departments(db, p)
    ]


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@router.post("/departments", response_model=schemas.DepartmentOut, status_code=201)
def create_department(
    body: schemas.DepartmentIn, p: Principal = Depends(require("course.manage")), db: Session = Depends(get_db)
) -> schemas.DepartmentOut:
    d = courses.create_department(db, p, body.model_dump())
    db.commit()
    return schemas.DepartmentOut.model_validate(d, from_attributes=True)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@router.get("/programs", response_model=list[schemas.ProgramOut])
def programs(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[schemas.ProgramOut]:
    return [schemas.ProgramOut.model_validate(r, from_attributes=True) for r in queries.institution_programs(db, p)]


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@router.post("/programs", response_model=schemas.ProgramOut, status_code=201)
def create_program(
    body: schemas.ProgramIn, p: Principal = Depends(require("course.manage")), db: Session = Depends(get_db)
) -> schemas.ProgramOut:
    pr = courses.create_program(db, p, body.model_dump())
    db.commit()
    return schemas.ProgramOut.model_validate(pr, from_attributes=True)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@router.get("/cohorts", response_model=list[schemas.CohortOut])
def cohorts(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[schemas.CohortOut]:
    return [schemas.CohortOut.model_validate(r, from_attributes=True) for r in queries.institution_cohorts(db, p)]


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@router.post("/cohorts", response_model=schemas.CohortOut, status_code=201)
def create_cohort(
    body: schemas.CohortIn, p: Principal = Depends(require("course.manage")), db: Session = Depends(get_db)
) -> schemas.CohortOut:
    c = courses.create_cohort(db, p, body.model_dump())
    db.commit()
    return schemas.CohortOut.model_validate(c, from_attributes=True)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@router.get("/terms", response_model=list[schemas.TermOut])
def terms(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[schemas.TermOut]:
    return [schemas.TermOut.model_validate(r, from_attributes=True) for r in queries.institution_terms(db, p)]


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@router.get("/terms/current", response_model=schemas.TermOut | None)
def current_term(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> schemas.TermOut | None:
    t = queries.current_term(db, p.institution_id)
    return schemas.TermOut.model_validate(t, from_attributes=True) if t else None


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
@router.post("/terms", response_model=schemas.TermOut, status_code=201)
def create_term(
    body: schemas.TermIn, p: Principal = Depends(require("term.manage")), db: Session = Depends(get_db)
) -> schemas.TermOut:
    t = courses.create_term(db, p, body)
    db.commit()
    return schemas.TermOut.model_validate(t, from_attributes=True)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
@router.patch("/terms/{term_id}", response_model=schemas.TermOut)
def patch_term(
    term_id: uuid.UUID,
    body: schemas.TermPatch,
    p: Principal = Depends(require("term.manage")),
    db: Session = Depends(get_db),
) -> schemas.TermOut:
    t = queries.get_term(db, p, term_id)
    courses.update_term(db, p, t, body)
    db.commit()
    return schemas.TermOut.model_validate(t, from_attributes=True)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@router.post("/terms/{term_id}/archive", response_model=schemas.TermOut)
def archive_term(
    term_id: uuid.UUID, p: Principal = Depends(require("term.archive")), db: Session = Depends(get_db)
) -> schemas.TermOut:
    t = queries.get_term(db, p, term_id)
    courses.archive_term(db, p, t)
    db.commit()
    return schemas.TermOut.model_validate(t, from_attributes=True)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@router.get("/holidays", response_model=list[schemas.HolidayOut])
def holidays(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[schemas.HolidayOut]:
    return [schemas.HolidayOut.model_validate(r, from_attributes=True) for r in queries.institution_holidays(db, p)]


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
@router.post("/holidays", response_model=schemas.HolidayOut, status_code=201)
def create_holiday(
    body: schemas.HolidayIn, p: Principal = Depends(require("term.manage")), db: Session = Depends(get_db)
) -> schemas.HolidayOut:
    h = courses.create_holiday(db, p, body)
    db.commit()
    return schemas.HolidayOut.model_validate(h, from_attributes=True)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@router.delete("/holidays/{holiday_id}", status_code=204)
def delete_holiday(
    holiday_id: uuid.UUID, p: Principal = Depends(require("term.manage")), db: Session = Depends(get_db)
) -> Response:
    h = db.get(Holiday, holiday_id)
    if h is None or h.institution_id != p.institution_id:
        raise NotFound()
    courses.delete_holiday(db, p, h)
    db.commit()
    return Response(status_code=204)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@router.get("/sections", response_model=list[schemas.SectionOut])
def my_sections(
    include_archived: bool = False, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> list[schemas.SectionOut]:
    """Sections the caller can read: enrolled (student) or in staff scope."""
    return [_section_out(db, s, p) for s in queries.readable_sections(db, p, include_archived)]


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@router.get("/courses", response_model=list[schemas.CourseOut])
def list_courses(
    include_archived: bool = False, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> list[schemas.CourseOut]:
    """Courses the caller manages or teaches, with the sections they may see. Students use /sections."""
    return [
        _course_out(c, [_section_out(db, s, p) for s in secs])
        for c, secs in courses.courses_in_scope(db, p, include_archived)
    ]


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@router.post("/courses", response_model=schemas.CourseOut, status_code=201)
def create_course(
    body: schemas.CourseIn, p: Principal = Depends(require("course.manage")), db: Session = Depends(get_db)
) -> schemas.CourseOut:
    c = courses.create_course(db, p, body.model_dump())
    db.commit()
    return _course_out(c, [])


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@router.post("/courses/{course_id}/sections", response_model=schemas.SectionOut, status_code=201)
def create_section(
    course_id: uuid.UUID,
    body: schemas.SectionIn,
    p: Principal = Depends(require("course.manage")),
    db: Session = Depends(get_db),
) -> schemas.SectionOut:
    s = courses.create_section(db, p, course_id, body.code, body.cohort_id, [m.model_dump() for m in body.schedule])
    db.commit()
    return _section_out(db, s)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@router.get("/sections/{section_id}", response_model=schemas.SectionOut)
def get_section(
    section_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.SectionOut:
    ctx = section_ctx(db, section_id)
    if ctx.institution_id != p.institution_id or not can_read_section(db, p, ctx, "course.read"):
        raise PermissionDenied()
    s = db.get(Section, section_id)
    assert s is not None
    return _section_out(db, s, p)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@router.get("/sections/{section_id}/roster", response_model=list[schemas.RosterEntry])
def roster(
    section_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> list[schemas.RosterEntry]:
    """Student-level: teaching staff (submission.read) or enrollment managers only.
    Department heads see aggregates, not rosters."""
    return [
        schemas.RosterEntry(student_id=u.id, full_name=u.full_name, email=u.email, status=e.status)
        for e, u in queries.section_roster(db, p, section_id)
    ]


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@router.get("/sections/{section_id}/staff", response_model=list[schemas.StaffEntry])
def staff(
    section_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> list[schemas.StaffEntry]:
    return [
        schemas.StaffEntry(
            user_id=u.id, full_name=u.full_name, role_key=r.key, granted_capabilities=ur.granted_capabilities
        )
        for ur, u, r in queries.section_staff(db, p, section_id)
    ]


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@router.put("/sections/{section_id}/staff", response_model=schemas.StaffEntry)
def put_staff(
    section_id: uuid.UUID, body: schemas.StaffIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.StaffEntry:
    s, admin = _staff_section(db, p, section_id)
    user_id = body.user_id or queries.user_in_institution_by_email(db, p, str(body.email)).id
    ur = courses.set_staff(db, p, s, user_id, body.role_key, body.granted_capabilities, admin)
    db.commit()
    u = db.get(User, user_id)
    return schemas.StaffEntry(
        user_id=user_id,
        full_name=u.full_name if u else "",
        role_key=body.role_key,
        granted_capabilities=ur.granted_capabilities,
    )


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@router.delete("/sections/{section_id}/staff/{user_id}", status_code=204)
def delete_staff(
    section_id: uuid.UUID,
    user_id: uuid.UUID,
    role_key: Literal["instructor", "teaching_assistant"] = Query(...),
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> Response:
    s, admin = _staff_section(db, p, section_id)
    courses.remove_staff(db, p, s, user_id, role_key, admin)
    db.commit()
    return Response(status_code=204)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@router.post("/sections/{section_id}/enrollments", status_code=201)
def enroll(
    section_id: uuid.UUID,
    body: schemas.EnrollIn,
    p: Principal = Depends(require("enrollment.manage")),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    require_section(db, p, "enrollment.manage", section_id)
    s = db.get(Section, section_id)
    assert s is not None
    student_id = body.student_id or queries.user_in_institution_by_email(db, p, str(body.email)).id
    e = courses.enroll(db, p, s, student_id)
    db.commit()
    return {"id": str(e.id), "status": e.status}


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@router.delete("/sections/{section_id}/enrollments/{student_id}", status_code=204)
def drop(
    section_id: uuid.UUID,
    student_id: uuid.UUID,
    p: Principal = Depends(require("enrollment.manage")),
    db: Session = Depends(get_db),
) -> Response:
    require_section(db, p, "enrollment.manage", section_id)
    s = db.get(Section, section_id)
    assert s is not None
    courses.drop(db, p, s, student_id)
    db.commit()
    return Response(status_code=204)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
@router.post("/sections/{section_id}/enrollments/import", response_model=schemas.ImportReport)
async def import_roster(
    section_id: uuid.UUID,
    file: UploadFile = File(...),
    dry_run: bool = Query(False),
    p: Principal = Depends(require("enrollment.manage")),
    db: Session = Depends(get_db),
) -> schemas.ImportReport:
    require_section(db, p, "enrollment.manage", section_id)
    content = await file.read(1024 * 1024 + 1)
    if len(content) > 1024 * 1024:
        raise ValidationFailed("Keep roster files under 1 MB.", code="CSV_TOO_LARGE")
    s = db.get(Section, section_id)
    assert s is not None
    report = courses.import_csv(db, p, s, content, dry_run)
    if report.applied:  # validation errors => nothing was written
        db.commit()
    return report
