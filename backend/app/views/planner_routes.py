"""The study planner (feature 14)"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import Depends
from sqlalchemy.orm import Session

from app.controllers import planner as c
from app.controllers.course_access import Principal
from app.database import get_db
from app.views import planner_schemas as schemas
from app.views.course_routes import course_caller

Json = dict[str, Any]
P = Depends(course_caller)
DB = Depends(get_db)


def study_blocks(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.study_blocks(db, p)


def generate_plan(p: Principal = P, db: Session = DB) -> list[Json]:
    c.regenerate_plan(db, p)
    db.commit()
    return c.study_blocks(db, p)


def regenerate_plan(p: Principal = P, db: Session = DB) -> Json:
    out = c.regenerate_plan(db, p)
    db.commit()
    return out


def accept_block(block_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = c.accept_block(db, p, block_id)
    db.commit()
    return out


def move_block(block_id: uuid.UUID, body: schemas.BlockMoveIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.move_block(db, p, block_id, body.date, body.start_time, body.end_time)
    db.commit()
    return out


def delete_block(block_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = c.delete_block(db, p, block_id)
    db.commit()
    return out
