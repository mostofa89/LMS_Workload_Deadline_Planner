import uuid
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.controllers import estimates as c
from app.controllers.course_access import Principal
from app.database import get_db
from app.views import estimate_schemas as schemas
from app.views.academic_routes import AcademicRoute
from app.views.course_routes import course_caller

router = APIRouter(route_class=AcademicRoute)
Json = dict[str, Any]
P = Depends(course_caller)
DB = Depends(get_db)


@router.get(
    "/assessments/{assessment_id}/my-estimate", response_model=schemas.MyEstimateOut, tags=["F10 estimation"]
)
def my_estimate(assessment_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    return c.my_estimate(db, p, assessment_id)


@router.put(
    "/assessments/{assessment_id}/my-estimate", response_model=schemas.MyEstimateOut, tags=["F10 estimation"]
)
def set_my_estimate(
    assessment_id: uuid.UUID, body: schemas.EstimateIn, p: Principal = P, db: Session = DB
) -> Json:
    out = c.set_my_estimate(db, p, assessment_id, body.hours, body.note)
    db.commit()
    return out


@router.get(
    "/assessments/{assessment_id}/estimates/summary",
    response_model=schemas.EstimateSummaryOut,
    tags=["F10 estimation"],
)
def estimate_summary(assessment_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    return c.estimate_summary(db, p, assessment_id)
