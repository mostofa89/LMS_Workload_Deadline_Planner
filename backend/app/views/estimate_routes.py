import uuid
from typing import Any

from fastapi import Depends
from sqlalchemy.orm import Session

from app.controllers import estimates as c
from app.controllers.course_access import Principal
from app.database import get_db
from app.views import estimate_schemas as schemas
from app.views.course_routes import course_caller

Json = dict[str, Any]
P = Depends(course_caller)
DB = Depends(get_db)


def my_estimate(assessment_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    return c.my_estimate(db, p, assessment_id)


def set_my_estimate(
    assessment_id: uuid.UUID, body: schemas.EstimateIn, p: Principal = P, db: Session = DB
) -> Json:
    out = c.set_my_estimate(db, p, assessment_id, body.hours, body.note)
    db.commit()
    return out


def estimate_summary(assessment_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    return c.estimate_summary(db, p, assessment_id)
