"""A student's workload and the averages staff see (features 11 and 12)"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.controllers import workload as c
from app.controllers.course_access import Principal
from app.database import get_db
from app.views.academic_routes import AcademicRoute
from app.views.course_routes import course_caller

router = APIRouter(route_class=AcademicRoute)
Json = dict[str, Any]
P = Depends(course_caller)
DB = Depends(get_db)


@router.get("/app/workload/by-course", tags=["F11 workload"])
def workload_by_course(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.workload_by_course(db, p)


@router.get("/app/workload/cells", tags=["F12 heatmap"])
def workload_cells(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.workload_cells(db, p)


@router.get("/app/workload/calendar", tags=["F12 heatmap"])
def workload_calendar(month: str | None = Query(None, max_length=7), p: Principal = P, db: Session = DB) -> Json:
    return c.workload_calendar(db, p, month)


@router.get("/app/workload/week", tags=["F12 heatmap"])
def workload_week(week: str | None = Query(None, max_length=10), p: Principal = P, db: Session = DB) -> Json:
    return c.workload_week(db, p, week)


@router.get("/app/workload/monthly", tags=["F12 heatmap"])
def workload_monthly(p: Principal = P, db: Session = DB) -> Json:
    return c.workload_monthly(db, p)


@router.get("/app/coordinator/calendar", tags=["F12 heatmap"])
def coordinator_calendar(month: str | None = Query(None, max_length=7), p: Principal = P, db: Session = DB) -> Json:
    return c.coordinator_calendar(db, p, month)


@router.get("/app/coordinator/heatmap", tags=["F12 heatmap"])
def coordinator_heatmap(
    week: str | None = Query(None, max_length=10), p: Principal = P, db: Session = DB
) -> list[Json]:
    return c.coordinator_heatmap(db, p, week)
