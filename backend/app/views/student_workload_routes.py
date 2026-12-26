"""A student's workload and the averages staff see (features 11 and 12)"""

from __future__ import annotations

from typing import Any

from fastapi import Depends, Query
from sqlalchemy.orm import Session

from app.controllers import workload as c
from app.controllers.course_access import Principal
from app.database import get_db
from app.views.course_routes import course_caller

Json = dict[str, Any]
P = Depends(course_caller)
DB = Depends(get_db)


def workload_by_course(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.workload_by_course(db, p)


def workload_cells(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.workload_cells(db, p)


def workload_calendar(month: str | None = Query(None, max_length=7), p: Principal = P, db: Session = DB) -> Json:
    return c.workload_calendar(db, p, month)


def workload_week(week: str | None = Query(None, max_length=10), p: Principal = P, db: Session = DB) -> Json:
    return c.workload_week(db, p, week)


def workload_monthly(p: Principal = P, db: Session = DB) -> Json:
    return c.workload_monthly(db, p)


def coordinator_calendar(month: str | None = Query(None, max_length=7), p: Principal = P, db: Session = DB) -> Json:
    return c.coordinator_calendar(db, p, month)


def coordinator_heatmap(
    week: str | None = Query(None, max_length=10), p: Principal = P, db: Session = DB
) -> list[Json]:
    return c.coordinator_heatmap(db, p, week)
