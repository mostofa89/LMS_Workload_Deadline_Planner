"""Early warning for the web pages (feature 22)"""

from __future__ import annotations

from typing import Any

from fastapi import Depends
from sqlalchemy.orm import Session

from app.controllers import risk as c
from app.controllers.course_access import Principal
from app.database import get_db
from app.views.course_routes import course_caller

Json = dict[str, Any]
P = Depends(course_caller)
DB = Depends(get_db)


def students_at_risk(p: Principal = P, db: Session = DB) -> list[Json]:
    out = c.students_at_risk(db, p)
    db.commit()  # the view is audited
    return out


def risk_distribution(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.risk_distribution(db, p)
