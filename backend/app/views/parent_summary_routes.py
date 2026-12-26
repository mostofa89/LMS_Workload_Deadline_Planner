"""What a guardian sees of the linked student (feature 26)"""

from __future__ import annotations

from typing import Any

from fastapi import Depends
from sqlalchemy.orm import Session

from app.controllers import parent_summary as c
from app.controllers.course_access import Principal
from app.database import get_db
from app.views.course_routes import course_caller

Json = dict[str, Any]
P = Depends(course_caller)
DB = Depends(get_db)


def parent_summary(p: Principal = P, db: Session = DB) -> Json:
    return c.parent_summary(db, p)
