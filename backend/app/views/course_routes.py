"""F04 HTTP input, responses and transaction boundaries."""

import uuid
from typing import Any, Literal

from fastapi import Depends, File, Query, Response, UploadFile
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.controllers import courses as c
from app.controllers.course_access import Principal, academic_principal
from app.controllers.exceptions import ValidationFailed
from app.database import get_db
from app.views import course_schemas as schemas
from app.views.helpers import get_principal
from app.views.schemas import Principal as Identity

DB = Depends(get_db)
Json = dict[str, Any]


def course_caller(identity: Identity = Depends(get_principal), db: Session = DB) -> Principal:
    return academic_principal(db, identity)


P = Depends(course_caller)


async def read_upload_limited(file: UploadFile, limit: int, message: str) -> bytes:
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise ValidationFailed(message, code="FILE_TOO_LARGE")
    return data


def departments(p: Principal = P, db: Session = DB) -> Any:
    return c.departments(db, p)


def cohorts(p: Principal = P, db: Session = DB) -> Any:
    return c.cohorts(db, p)


def terms(p: Principal = P, db: Session = DB) -> Any:
    return c.terms(db, p)


def create_term(body: schemas.TermIn, p: Principal = P, db: Session = DB) -> Any:
    term = c.create_term(db, p, body.model_dump())
    db.commit()
    return term


def update_term(term_id: uuid.UUID, body: schemas.TermPatch, p: Principal = P, db: Session = DB) -> Any:
    term = c.update_term(db, p, term_id, body.model_dump(exclude_unset=True, exclude_none=True))
    db.commit()
    return term


def archive_term(term_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Any:
    term = c.archive_term(db, p, term_id)
    db.commit()
    return term


def create_holiday(body: schemas.HolidayIn, p: Principal = P, db: Session = DB) -> Any:
    holiday = c.create_holiday(db, p, body.day, body.name)
    db.commit()
    return holiday


def delete_holiday(holiday_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Response:
    c.delete_holiday(db, p, holiday_id)
    db.commit()
    return Response(status_code=204)


def terms_overview(p: Principal = P, db: Session = DB) -> Json:
    return c.terms_overview(db, p)


def semester(p: Principal = P, db: Session = DB) -> Json:
    return c.semester(db, p)


def courses(p: Principal = P, db: Session = DB) -> Any:
    return c.managed_courses(db, p)


def create_course(body: schemas.CourseIn, p: Principal = P, db: Session = DB) -> Any:
    out = c.create_course(db, p, body.model_dump())
    db.commit()
    return out


def create_section(course_id: uuid.UUID, body: schemas.SectionIn, p: Principal = P, db: Session = DB) -> Any:
    out = c.create_section(db, p, course_id, body.code, body.cohort_id, [m.model_dump() for m in body.schedule])
    db.commit()
    return out


def roster(section_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Any:
    return c.section_roster(db, p, section_id)


def enroll(section_id: uuid.UUID, body: schemas.EnrollIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.enroll_by_email(db, p, section_id, str(body.email))
    db.commit()
    return out


def drop(section_id: uuid.UUID, student_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Response:
    c.drop_student(db, p, section_id, student_id)
    db.commit()
    return Response(status_code=204)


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


def staff(section_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Any:
    return c.section_staff(db, p, section_id)


def set_staff(section_id: uuid.UUID, body: schemas.StaffIn, p: Principal = P, db: Session = DB) -> Any:
    out = c.set_section_staff(db, p, section_id, str(body.email), body.role_key, body.granted_capabilities)
    db.commit()
    return out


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


def my_courses(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.my_courses(db, p)


def course_catalog(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.course_catalog(db, p)


def course_detail(section_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    return c.course_detail(db, p, section_id)


def self_enroll(section_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = c.self_enroll(db, p, section_id)
    db.commit()
    return out


def course_modules(section_id: uuid.UUID, p: Principal = P, db: Session = DB) -> list[Json]:
    return c.course_modules(db, p, section_id)


def complete_lesson(lesson_id: uuid.UUID, body: schemas.LessonIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.complete_lesson(db, p, lesson_id, body.done)
    db.commit()
    return out
