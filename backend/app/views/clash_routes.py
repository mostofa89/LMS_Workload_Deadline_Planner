"""Deadlines that clash (feature 13)"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.controllers import clashes as c
from app.controllers.course_access import Principal
from app.database import get_db
from app.views.academic_routes import AcademicRoute
from app.views.course_routes import course_caller

router = APIRouter(route_class=AcademicRoute)
Json = dict[str, Any]
P = Depends(course_caller)
DB = Depends(get_db)


@router.get("/app/workload/clashes", tags=["F13 clashes"])
def clash_alerts(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.clash_alerts(db, p)
