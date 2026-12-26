"""Balancing work between courses (feature 15)"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.controllers import balancing as c
from app.controllers.course_access import Principal
from app.database import get_db
from app.views import balancing_schemas as schemas
from app.views.academic_routes import AcademicRoute
from app.views.course_routes import course_caller

router = APIRouter(route_class=AcademicRoute)
Json = dict[str, Any]
P = Depends(course_caller)
DB = Depends(get_db)


@router.get("/app/instructor-workload", tags=["F15 balancing"])
def instructor_workload(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.instructor_workload(db, p)


@router.get("/app/deadline-swaps", tags=["F15 balancing"])
def deadline_swaps(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.deadline_swaps(db, p)


@router.post("/app/deadline-swaps/{swap_id}/review", tags=["F15 balancing"])
def review_swap(swap_id: uuid.UUID, body: schemas.SwapReviewIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.review_swap(db, p, swap_id, body.decision, body.comment)
    db.commit()
    return out


@router.get("/app/coordinator/deadline-distribution", tags=["F15 balancing"])
def deadline_distribution(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.deadline_distribution(db, p)
