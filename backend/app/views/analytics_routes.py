"""Progress and hand-in numbers for the web pages (feature 21)"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.controllers import analytics as c
from app.controllers.course_access import Principal
from app.database import get_db
from app.views.academic_routes import AcademicRoute
from app.views.course_routes import course_caller

router = APIRouter(route_class=AcademicRoute)
Json = dict[str, Any]
P = Depends(course_caller)
DB = Depends(get_db)


@router.get("/app/analytics/submissions", tags=["F21 analytics"])
def submission_analytics(p: Principal = P, db: Session = DB) -> Json:
    return c.submission_analytics(db, p)


@router.get("/app/analytics/study-hours", tags=["F21 analytics"])
def study_hours(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.study_hours(db, p)


@router.get("/app/analytics/monthly-activity", tags=["F21 analytics"])
def monthly_activity(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.monthly_activity(db, p)


@router.get("/app/activity/recent", tags=["F21 analytics"])
def recent_activity(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.recent_activity(db, p)


@router.get("/app/analytics/department", tags=["F21 analytics"])
def department_performance(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.department_performance(db, p)
