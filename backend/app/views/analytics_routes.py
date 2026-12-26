"""Progress and hand-in numbers for the web pages (feature 21)"""

from __future__ import annotations

from typing import Any

from fastapi import Depends
from sqlalchemy.orm import Session

from app.controllers import analytics as c
from app.controllers.course_access import Principal
from app.database import get_db
from app.views.course_routes import course_caller

Json = dict[str, Any]
P = Depends(course_caller)
DB = Depends(get_db)


def submission_analytics(p: Principal = P, db: Session = DB) -> Json:
    return c.submission_analytics(db, p)


def study_hours(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.study_hours(db, p)


def monthly_activity(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.monthly_activity(db, p)


def recent_activity(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.recent_activity(db, p)


def department_performance(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.department_performance(db, p)
