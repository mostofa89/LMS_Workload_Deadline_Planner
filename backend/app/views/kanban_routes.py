"""Task boards for the web pages (feature 19)"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.controllers import kanban as c
from app.controllers.course_access import Principal
from app.database import get_db
from app.views import kanban_schemas as schemas
from app.views.academic_routes import AcademicRoute
from app.views.course_routes import course_caller

router = APIRouter(route_class=AcademicRoute)
Json = dict[str, Any]
P = Depends(course_caller)
DB = Depends(get_db)


@router.get("/app/kanban/projects", tags=["F19 task boards"])
def kanban_projects(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.kanban_projects(db, p)


@router.patch("/app/kanban/projects/{board_id}/roles", tags=["F19 task boards"])
def update_project_roles(board_id: uuid.UUID, body: schemas.ProjectRolesIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.update_project_roles(db, p, board_id, body.role_requirements, body.member_roles)
    db.commit()
    return out


@router.get("/app/kanban/tasks", tags=["F19 task boards"])
def kanban_tasks(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.kanban_tasks(db, p)


@router.get("/app/kanban/activity", tags=["F19 task boards"])
def kanban_activity(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.kanban_activity(db, p)


@router.post("/app/kanban/tasks", tags=["F19 task boards"])
def create_card(body: schemas.CardIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.create_card(db, p, body.model_dump())
    db.commit()
    return out


@router.post("/app/kanban/tasks/{card_id}/move", tags=["F19 task boards"])
def move_card(card_id: uuid.UUID, body: schemas.ColumnIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.move_card(db, p, card_id, body.column)
    db.commit()
    return out


@router.patch("/app/kanban/tasks/{card_id}", tags=["F19 task boards"])
def update_card(card_id: uuid.UUID, body: schemas.CardPatch, p: Principal = P, db: Session = DB) -> Json:
    out = c.update_card(db, p, card_id, body.model_dump(exclude_unset=True))
    db.commit()
    return out


@router.delete("/app/kanban/tasks/{card_id}", tags=["F19 task boards"])
def delete_card(card_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = c.delete_card(db, p, card_id)
    db.commit()
    return out
