"""Notifications and their wording (feature 17)"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.controllers import reminders as c
from app.controllers.course_access import Principal
from app.database import get_db
from app.views import reminder_schemas as schemas
from app.views.academic_routes import AcademicRoute
from app.views.course_routes import course_caller

router = APIRouter(route_class=AcademicRoute)
Json = dict[str, Any]
P = Depends(course_caller)
DB = Depends(get_db)


@router.get("/app/notifications", tags=["F17 reminders"])
def notifications(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.notifications(db, p)


@router.post("/app/notifications/read-all", tags=["F17 reminders"])
def read_all_notifications(p: Principal = P, db: Session = DB) -> Json:
    out = c.mark_all_notifications_read(db, p)
    db.commit()
    return out


@router.post("/app/notifications/{notification_id}/read", tags=["F17 reminders"])
def read_notification(notification_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = c.mark_notification_read(db, p, notification_id)
    db.commit()
    return out


@router.delete("/app/notifications/{notification_id}", tags=["F17 reminders"])
def delete_notification(notification_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = c.delete_notification(db, p, notification_id)
    db.commit()
    return out


@router.get("/app/notification-templates", tags=["F17 reminders"])
def notification_templates(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.notification_templates(db, p)


@router.put("/app/notification-templates/{kind}", tags=["F17 reminders"])
def update_notification_template(kind: str, body: schemas.TemplateIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.update_notification_template(db, p, kind, body.model_dump(exclude_none=True))
    db.commit()
    return out


@router.delete("/app/notification-templates/{kind}", tags=["F17 reminders"])
def reset_notification_template(kind: str, p: Principal = P, db: Session = DB) -> Json:
    out = c.reset_notification_template(db, p, kind)
    db.commit()
    return out
