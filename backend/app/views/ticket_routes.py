"""Support tickets (feature 28)"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.controllers import tickets as c
from app.controllers.course_access import Principal
from app.database import get_db
from app.views import ticket_schemas as schemas
from app.views.academic_routes import AcademicRoute
from app.views.course_routes import course_caller

router = APIRouter(route_class=AcademicRoute)
Json = dict[str, Any]
P = Depends(course_caller)
DB = Depends(get_db)


@router.get("/app/tickets", tags=["F28 support tickets"])
def tickets(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.tickets(db, p)


@router.post("/app/tickets", tags=["F28 support tickets"])
def create_ticket(body: schemas.TicketIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.create_ticket(db, p, body.subject, body.description, body.category, body.priority)
    db.commit()
    return out


@router.post("/app/tickets/{ticket_id}/reply", tags=["F28 support tickets"])
def reply_ticket(ticket_id: uuid.UUID, body: schemas.TicketReplyIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.reply_ticket(db, p, ticket_id, body.text, body.internal)
    db.commit()
    return out


@router.post("/app/tickets/{ticket_id}/status", tags=["F28 support tickets"])
def set_ticket_status(ticket_id: uuid.UUID, body: schemas.TicketStatusIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.set_ticket_status(db, p, ticket_id, body.status)
    db.commit()
    return out


@router.get("/app/support/users", tags=["F28 support tickets"])
def support_user_lookup(q: str = Query("", max_length=80), p: Principal = P, db: Session = DB) -> list[Json]:
    out = c.support_user_lookup(db, p, q)
    db.commit()  # the lookup is audited
    return out
