"""Time tracking (feature 16)"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.controllers import time_tracking as c
from app.controllers.course_access import Principal
from app.database import get_db
from app.views import time_tracking_schemas as schemas
from app.views.academic_routes import AcademicRoute
from app.views.course_routes import course_caller

router = APIRouter(route_class=AcademicRoute)
Json = dict[str, Any]
P = Depends(course_caller)
DB = Depends(get_db)


@router.get("/app/timer-sessions", tags=["F16 time tracking"])
def timer_sessions(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.timer_sessions(db, p)


@router.post("/app/timer-sessions", status_code=201, tags=["F16 time tracking"])
def log_timer_session(body: schemas.TimerIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.log_timer_session(db, p, body.task_id, body.minutes, body.mode, body.task_title, body.date)
    db.commit()
    return out


@router.get("/app/advisees/{student_id}/time-tracking", tags=["F16 time tracking"])
def advisee_time_tracking(
    student_id: uuid.UUID, days: int = Query(28, ge=7, le=120), p: Principal = P, db: Session = DB
) -> Json:
    out = c.advisee_time_tracking(db, p, student_id, days)
    db.commit()  # the read is audited
    return out
