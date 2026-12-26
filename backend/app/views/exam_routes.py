"""The exam timetable (feature 27)"""

from __future__ import annotations

from typing import Any

from fastapi import Depends
from sqlalchemy.orm import Session

from app.controllers import exams as c
from app.controllers.course_access import Principal
from app.database import get_db
from app.views import exam_schemas as schemas
from app.views.course_routes import course_caller

Json = dict[str, Any]
P = Depends(course_caller)
DB = Depends(get_db)


def exams(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.exams(db, p)


def schedule_exam(body: schemas.ExamIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.schedule_exam(db, p, body.model_dump())
    db.commit()
    return out


def publish_exam_timetable(body: schemas.ConfirmIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.publish_exam_timetable(db, p, body.confirm)
    db.commit()
    return out
