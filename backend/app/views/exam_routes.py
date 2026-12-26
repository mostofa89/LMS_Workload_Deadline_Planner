"""The exam timetable (feature 27)"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.controllers import exams as c
from app.controllers.course_access import Principal
from app.database import get_db
from app.views import exam_schemas as schemas
from app.views.academic_routes import AcademicRoute
from app.views.course_routes import course_caller

router = APIRouter(route_class=AcademicRoute)
Json = dict[str, Any]
P = Depends(course_caller)
DB = Depends(get_db)


@router.get("/app/exams", tags=["F27 exam timetable"])
def exams(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.exams(db, p)


@router.post("/app/exams", status_code=201, tags=["F27 exam timetable"])
def schedule_exam(body: schemas.ExamIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.schedule_exam(db, p, body.model_dump())
    db.commit()
    return out


@router.post("/app/exams/publish", tags=["F27 exam timetable"])
def publish_exam_timetable(body: schemas.ConfirmIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.publish_exam_timetable(db, p, body.confirm)
    db.commit()
    return out
