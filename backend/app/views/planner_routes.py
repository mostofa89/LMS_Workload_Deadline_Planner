"""The study planner (feature 14)"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.controllers import planner as c
from app.controllers.course_access import Principal
from app.database import get_db
from app.views import planner_schemas as schemas
from app.views.academic_routes import AcademicRoute
from app.views.course_routes import course_caller

router = APIRouter(route_class=AcademicRoute)
Json = dict[str, Any]
P = Depends(course_caller)
DB = Depends(get_db)


@router.get("/app/study-blocks", tags=["F14 planner"])
def study_blocks(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.study_blocks(db, p)


@router.post("/app/study-blocks/generate", tags=["F14 planner"])
def generate_plan(p: Principal = P, db: Session = DB) -> list[Json]:
    c.regenerate_plan(db, p)
    db.commit()
    return c.study_blocks(db, p)


@router.post("/study-plan/regenerate", response_model=schemas.PlanRegenerateOut, tags=["F14 planner"])
def regenerate_plan(p: Principal = P, db: Session = DB) -> Json:
    out = c.regenerate_plan(db, p)
    db.commit()
    return out


@router.post("/app/study-blocks/{block_id}/accept", tags=["F14 planner"])
def accept_block(block_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = c.accept_block(db, p, block_id)
    db.commit()
    return out


@router.patch("/app/study-blocks/{block_id}", tags=["F14 planner"])
def move_block(block_id: uuid.UUID, body: schemas.BlockMoveIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.move_block(db, p, block_id, body.date, body.start_time, body.end_time)
    db.commit()
    return out


@router.delete("/app/study-blocks/{block_id}", tags=["F14 planner"])
def delete_block(block_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = c.delete_block(db, p, block_id)
    db.commit()
    return out
