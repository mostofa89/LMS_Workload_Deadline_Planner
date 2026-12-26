"""Extension requests for the web pages (feature 7)"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.controllers import extension_requests as c
from app.controllers.course_access import Principal
from app.database import get_db
from app.views import extension_request_schemas as schemas
from app.views.academic_routes import AcademicRoute
from app.views.course_routes import course_caller

router = APIRouter(route_class=AcademicRoute)
Json = dict[str, Any]
P = Depends(course_caller)
DB = Depends(get_db)


@router.get("/app/extensions", tags=["F07 extensions"])
def extensions(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.list_extensions(db, p)


@router.post("/app/extensions", status_code=201, tags=["F07 extensions"])
def request_extension(body: schemas.ExtensionAskIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.request_extension(db, p, body.assignment_id, body.reason, body.requested_deadline, body.file_ids)
    db.commit()
    return out


@router.post("/app/extensions/{request_id}/review", tags=["F07 extensions"])
def review_extension(
    request_id: uuid.UUID, body: schemas.ExtensionReviewIn, p: Principal = P, db: Session = DB
) -> Json:
    out = c.review_extension(db, p, request_id, body.decision, body.comment, body.approved_deadline)
    db.commit()
    return out


@router.post("/app/extensions/{request_id}/withdraw", tags=["F07 extensions"])
def withdraw_extension(request_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = c.withdraw_extension(db, p, request_id)
    db.commit()
    return out


@router.post("/app/extensions/{request_id}/advise", tags=["F07 extensions"])
def advise_extension(
    request_id: uuid.UUID, body: schemas.ExtensionAdviseIn, p: Principal = P, db: Session = DB
) -> Json:
    out = c.advise_extension(db, p, request_id, body.recommendation, body.comment)
    db.commit()
    return out


@router.get("/app/advisees/extensions", tags=["F07 extensions"])
def advisee_extensions(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.advisee_extensions(db, p)


@router.get("/app/support/disputes", tags=["F07 extensions"])
def support_disputes(p: Principal = P, db: Session = DB) -> list[Json]:
    out = c.support_disputes(db, p)
    db.commit()  # the view is audited
    return out
