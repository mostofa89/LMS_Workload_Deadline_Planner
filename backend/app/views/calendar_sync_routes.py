"""A person's own Google or Outlook calendar (feature 24)"""

from __future__ import annotations

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from app.controllers import calendar_providers as providers
from app.controllers import calendar_sync as c
from app.controllers.course_access import Principal
from app.database import get_db
from app.views import calendar_sync_schemas as schemas
from app.views.academic_routes import AcademicRoute
from app.views.course_routes import course_caller
from app.views.helpers import CALENDAR_COOKIE_PATH, OAUTH_CALENDAR_COOKIE, clear_oauth_cookie, set_oauth_cookie

router = APIRouter(route_class=AcademicRoute)
Json = dict[str, Any]
P = Depends(course_caller)
DB = Depends(get_db)


@router.get("/calendar-connections", response_model=list[schemas.CalendarConnectionOut], tags=["F24 calendar sync"])
def calendar_connections(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.calendar_connections(db, p)


@router.get("/calendar-providers", response_model=list[schemas.CalendarProviderOut], tags=["F24 calendar sync"])
def calendar_providers(p: Principal = P) -> list[dict[str, str]]:
    return providers.calendar_providers()


@router.post("/calendar-connections/{provider}/start", response_model=schemas.UrlOut, tags=["F24 calendar sync"])
def calendar_connect_start(
    provider: Literal["google", "microsoft"], response: Response, p: Principal = P
) -> schemas.UrlOut:
    url, binder = c.calendar_connect_start(p, provider)
    set_oauth_cookie(response, binder, OAUTH_CALENDAR_COOKIE, CALENDAR_COOKIE_PATH)
    return schemas.UrlOut(url=url)


@router.post(
    "/calendar-connections", response_model=schemas.CalendarConnectionOut, status_code=201, tags=["F24 calendar sync"]
)
def calendar_connect(
    body: schemas.CalendarConnectIn, request: Request, response: Response, p: Principal = P, db: Session = DB
) -> Json:
    out = c.calendar_connect(
        db, p, body.provider, body.authorization_code, body.state, request.cookies.get(OAUTH_CALENDAR_COOKIE)
    )
    db.commit()
    clear_oauth_cookie(response, OAUTH_CALENDAR_COOKIE, CALENDAR_COOKIE_PATH)
    return out


@router.post("/calendar-connections/{connection_id}/sync", tags=["F24 calendar sync"])
def sync_calendar(connection_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = c.sync_calendar(db, p, connection_id)
    db.commit()
    return out


@router.post(
    "/calendar-connections/{connection_id}/revoke",
    response_model=schemas.CalendarConnectionOut,
    tags=["F24 calendar sync"],
)
def revoke_calendar(connection_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = c.revoke_calendar(db, p, connection_id)
    db.commit()
    return out
