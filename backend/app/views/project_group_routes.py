"""Groups for a group project (feature 19)"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.controllers import project_groups as c
from app.controllers.course_access import Principal
from app.database import get_db
from app.views import project_group_schemas as schemas
from app.views.academic_routes import AcademicRoute
from app.views.course_routes import course_caller

router = APIRouter(route_class=AcademicRoute)
Json = dict[str, Any]
P = Depends(course_caller)
DB = Depends(get_db)


@router.get("/app/kanban/projects/{board_id}/chat", tags=["F19 task boards"])
def project_chat(board_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = c.project_chat(db, p, board_id)
    db.commit()  # the chat is created on first open
    return out


@router.get("/app/project-groups", tags=["F19 task boards"])
def project_groups(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.project_groups(db, p)


@router.post("/app/project-groups/{assessment_id}/assign", tags=["F19 task boards"])
def assign_project_groups(
    assessment_id: uuid.UUID, body: schemas.GroupAssignIn, p: Principal = P, db: Session = DB
) -> Json:
    out = c.assign_project_groups(db, p, assessment_id, body.group_size)
    db.commit()
    return out


@router.post("/app/project-groups/{assessment_id}/move", tags=["F19 task boards"])
def move_group_member(assessment_id: uuid.UUID, body: schemas.GroupMoveIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.move_group_member(db, p, assessment_id, body.student_id, body.board_id)
    db.commit()
    return out
