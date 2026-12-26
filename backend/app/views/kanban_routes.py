"""Task boards for the web pages (feature 19)"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import Depends
from sqlalchemy.orm import Session

from app.controllers import kanban as c
from app.controllers.course_access import Principal
from app.database import get_db
from app.views import kanban_schemas as schemas
from app.views.course_routes import course_caller

Json = dict[str, Any]
P = Depends(course_caller)
DB = Depends(get_db)


def kanban_projects(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.kanban_projects(db, p)


def update_project_roles(board_id: uuid.UUID, body: schemas.ProjectRolesIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.update_project_roles(db, p, board_id, body.role_requirements, body.member_roles)
    db.commit()
    return out


def kanban_tasks(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.kanban_tasks(db, p)


def kanban_activity(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.kanban_activity(db, p)


def create_card(body: schemas.CardIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.create_card(db, p, body.model_dump())
    db.commit()
    return out


def move_card(card_id: uuid.UUID, body: schemas.ColumnIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.move_card(db, p, card_id, body.column)
    db.commit()
    return out


def update_card(card_id: uuid.UUID, body: schemas.CardPatch, p: Principal = P, db: Session = DB) -> Json:
    out = c.update_card(db, p, card_id, body.model_dump(exclude_unset=True))
    db.commit()
    return out


def delete_card(card_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = c.delete_card(db, p, card_id)
    db.commit()
    return out
