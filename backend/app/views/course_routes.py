"""F04 HTTP input, responses and transaction boundaries."""

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.controllers import courses as c
from app.controllers.course_access import Principal, academic_principal
from app.controllers.exceptions import ValidationFailed
from app.database import get_db
from app.views import course_schemas as schemas
from app.views.helpers import get_principal
from app.views.schemas import Principal as Identity

router = APIRouter()
DB = Depends(get_db)
Json = dict[str, Any]


def course_caller(identity: Identity = Depends(get_principal), db: Session = DB) -> Principal:
    return academic_principal(db, identity)


P = Depends(course_caller)


async def read_upload_limited(file: UploadFile, limit: int, message: str) -> bytes:
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise ValidationFailed(message, code="FILE_TOO_LARGE", status_code=422)
    return data


@router.get("/departments", response_model=list[schemas.DepartmentOut], tags=["F04 courses"])
def departments(p: Principal = P, db: Session = DB) -> Any:
    return c.departments(db, p)


@router.get("/cohorts", response_model=list[schemas.CohortOut], tags=["F04 courses"])
def cohorts(p: Principal = P, db: Session = DB) -> Any:
    return c.cohorts(db, p)


@router.get("/terms", response_model=list[schemas.TermOut], tags=["F04 courses"])
def terms(p: Principal = P, db: Session = DB) -> Any:
    return c.terms(db, p)


@router.post("/terms", response_model=schemas.TermOut, status_code=201, tags=["F04 courses"])
def create_term(body: schemas.TermIn, p: Principal = P, db: Session = DB) -> Any:
    term = c.create_term(db, p, body.model_dump())
    db.commit()
    return term


@router.patch("/terms/{term_id}", response_model=schemas.TermOut, tags=["F04 courses"])
def update_term(term_id: uuid.UUID, body: schemas.TermPatch, p: Principal = P, db: Session = DB) -> Any:
    term = c.update_term(db, p, term_id, body.model_dump(exclude_unset=True, exclude_none=True))
    db.commit()
    return term


@router.post("/terms/{term_id}/archive", response_model=schemas.TermOut, tags=["F04 courses"])
def archive_term(term_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Any:
    term = c.archive_term(db, p, term_id)
    db.commit()
    return term


@router.post("/holidays", response_model=schemas.HolidayOut, status_code=201, tags=["F04 courses"])
def create_holiday(body: schemas.HolidayIn, p: Principal = P, db: Session = DB) -> Any:
    holiday = c.create_holiday(db, p, body.day, body.name)
    db.commit()
    return holiday


@router.delete("/holidays/{holiday_id}", status_code=204, tags=["F04 courses"])
def delete_holiday(holiday_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Response:
    c.delete_holiday(db, p, holiday_id)
    db.commit()
    return Response(status_code=204)


@router.get("/app/terms", tags=["F04 courses"])
def terms_overview(p: Principal = P, db: Session = DB) -> Json:
    return c.terms_overview(db, p)


@router.get("/app/semester", tags=["F04 courses"])
def semester(p: Principal = P, db: Session = DB) -> Json:
    return c.semester(db, p)


@router.get("/courses", response_model=list[schemas.CourseOut], tags=["F04 courses"])
def courses(p: Principal = P, db: Session = DB) -> Any:
    return c.managed_courses(db, p)


@router.post("/courses", response_model=schemas.CourseOut, status_code=201, tags=["F04 courses"])
def create_course(body: schemas.CourseIn, p: Principal = P, db: Session = DB) -> Any:
    out = c.create_course(db, p, body.model_dump())
    db.commit()
    return out


@router.post(
    "/courses/{course_id}/sections", response_model=schemas.SectionOut, status_code=201, tags=["F04 courses"]
)
def create_section(course_id: uuid.UUID, body: schemas.SectionIn, p: Principal = P, db: Session = DB) -> Any:
    out = c.create_section(db, p, course_id, body.code, body.cohort_id, [m.model_dump() for m in body.schedule])
    db.commit()
    return out


@router.get("/sections/{section_id}/roster", response_model=list[schemas.RosterRow], tags=["F04 courses"])
def roster(section_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Any:
    return c.section_roster(db, p, section_id)


@router.post("/sections/{section_id}/enrollments", status_code=201, tags=["F04 courses"])
def enroll(section_id: uuid.UUID, body: schemas.EnrollIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.enroll_by_email(db, p, section_id, str(body.email))
    db.commit()
    return out


@router.delete("/sections/{section_id}/enrollments/{student_id}", status_code=204, tags=["F04 courses"])
def drop(section_id: uuid.UUID, student_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Response:
    c.drop_student(db, p, section_id, student_id)
    db.commit()
    return Response(status_code=204)


@router.post(
    "/sections/{section_id}/enrollments/import", response_model=schemas.ImportReport, tags=["F04 courses"]
)
async def import_roster(
    section_id: uuid.UUID,
    file: UploadFile = File(...),
    dry_run: bool = Query(False),
    p: Principal = P,
    db: Session = DB,
) -> Any:
    content = await read_upload_limited(file, 1024 * 1024, "Keep roster files under 1 MB.")
    report = await run_in_threadpool(c.import_roster, db, p, section_id, content, dry_run)
    if report["applied"]:  # validation errors mean nothing was written
        await run_in_threadpool(db.commit)
    return report


@router.get("/sections/{section_id}/staff", response_model=list[schemas.StaffRow], tags=["F04 courses"])
def staff(section_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Any:
    return c.section_staff(db, p, section_id)


@router.put("/sections/{section_id}/staff", response_model=schemas.StaffRow, tags=["F04 courses"])
def set_staff(section_id: uuid.UUID, body: schemas.StaffIn, p: Principal = P, db: Session = DB) -> Any:
    out = c.set_section_staff(db, p, section_id, str(body.email), body.role_key, body.granted_capabilities)
    db.commit()
    return out


@router.delete("/sections/{section_id}/staff/{user_id}", status_code=204, tags=["F04 courses"])
def remove_staff(
    section_id: uuid.UUID,
    user_id: uuid.UUID,
    role_key: Literal["instructor", "teaching_assistant"] = Query(...),
    p: Principal = P,
    db: Session = DB,
) -> Response:
    c.remove_section_staff(db, p, section_id, user_id, role_key)
    db.commit()
    return Response(status_code=204)


@router.get("/app/courses", tags=["F04 courses"])
def my_courses(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.my_courses(db, p)


@router.get("/app/course-catalog", tags=["F04 courses"])
def course_catalog(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.course_catalog(db, p)


@router.get("/app/courses/{section_id}", tags=["F04 courses"])
def course_detail(section_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    return c.course_detail(db, p, section_id)


@router.post("/app/courses/{section_id}/enroll", tags=["F04 courses"])
def self_enroll(section_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = c.self_enroll(db, p, section_id)
    db.commit()
    return out


@router.get("/app/courses/{section_id}/modules", tags=["F04 courses"])
def course_modules(section_id: uuid.UUID, p: Principal = P, db: Session = DB) -> list[Json]:
    return c.course_modules(db, p, section_id)


@router.post("/app/lessons/{lesson_id}/complete", tags=["F04 courses"])
def complete_lesson(lesson_id: uuid.UUID, body: schemas.LessonIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.complete_lesson(db, p, lesson_id, body.done)
    db.commit()
    return out
