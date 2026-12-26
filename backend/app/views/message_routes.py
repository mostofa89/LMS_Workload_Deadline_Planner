"""Messages between people (feature 20)"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.controllers import messages as c
from app.controllers.course_access import Principal
from app.database import get_db
from app.views import message_schemas as schemas
from app.views.academic_routes import AcademicRoute
from app.views.course_routes import course_caller

router = APIRouter(route_class=AcademicRoute)
Json = dict[str, Any]
P = Depends(course_caller)
DB = Depends(get_db)


@router.get("/app/directory", tags=["F20 announcements and discussions"])
def directory(q: str = Query("", max_length=100), p: Principal = P, db: Session = DB) -> list[Json]:
    return c.directory(db, p, q)


@router.get("/app/conversations", tags=["F20 announcements and discussions"])
def conversations(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.conversations(db, p)


@router.post("/app/conversations", tags=["F20 announcements and discussions"])
def start_conversation(body: schemas.ConversationIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.start_conversation(db, p, body.recipient_ids, body.subject, body.body)
    db.commit()
    return out


@router.get("/app/conversations/{conversation_id}/messages", tags=["F20 announcements and discussions"])
def messages(conversation_id: uuid.UUID, p: Principal = P, db: Session = DB) -> list[Json]:
    out = c.messages(db, p, conversation_id)
    db.commit()  # marks the conversation read
    return out


@router.post("/app/conversations/{conversation_id}/messages", tags=["F20 announcements and discussions"])
def send_message(conversation_id: uuid.UUID, body: schemas.MessageIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.send_message(db, p, conversation_id, body.body)
    db.commit()
    return out
