"""Alerts about students who may need support (feature 18)"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import Depends
from sqlalchemy.orm import Session

from app.controllers import escalations as c
from app.controllers.course_access import Principal
from app.database import get_db
from app.views.course_routes import course_caller

Json = dict[str, Any]
P = Depends(course_caller)
DB = Depends(get_db)


def alerts(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.alerts(db, p)


def acknowledge_alert(alert_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = c.acknowledge_alert(db, p, alert_id)
    db.commit()
    return out
