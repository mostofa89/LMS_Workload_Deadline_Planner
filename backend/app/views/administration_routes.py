"""The audit log and the administrator's page (feature 25)"""

from __future__ import annotations

from typing import Any

from fastapi import Depends
from sqlalchemy.orm import Session

from app.controllers import administration as c
from app.controllers.course_access import Principal
from app.database import get_db
from app.views.course_routes import course_caller

Json = dict[str, Any]
P = Depends(course_caller)
DB = Depends(get_db)


def audit_logs(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.audit_logs(db, p)


def admin_overview(p: Principal = P, db: Session = DB) -> Json:
    return c.admin_overview(db, p)
