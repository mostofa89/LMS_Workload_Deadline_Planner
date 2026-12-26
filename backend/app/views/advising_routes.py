"""An advisor's students (feature 29)"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import Depends
from sqlalchemy.orm import Session

from app.controllers import advising as c
from app.controllers.course_access import Principal
from app.database import get_db
from app.views import advising_schemas as schemas
from app.views.course_routes import course_caller

Json = dict[str, Any]
P = Depends(course_caller)
DB = Depends(get_db)


def advisees(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.advisees(db, p)


def add_intervention(student_id: uuid.UUID, body: schemas.InterventionIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.add_intervention(db, p, student_id, body.model_dump())
    db.commit()
    return out
