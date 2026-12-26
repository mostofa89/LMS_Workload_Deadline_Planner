"""F09 milestone endpoints. Keep error translation local to these routes."""

import uuid
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.controllers import milestones as c
from app.controllers.course_access import Principal
from app.database import get_db
from app.views import milestone_schemas as schemas
from app.views.academic_routes import AcademicRoute
from app.views.course_routes import course_caller

router = APIRouter(route_class=AcademicRoute)
Json = dict[str, Any]
P = Depends(course_caller)
DB = Depends(get_db)


@router.get(
    "/assessments/{assessment_id}/milestones", response_model=list[schemas.MilestoneOut], tags=["F09 milestones"]
)
def milestones(assessment_id: uuid.UUID, p: Principal = P, db: Session = DB) -> list[Json]:
    return c.milestones(db, p, assessment_id)


@router.post(
    "/assessments/{assessment_id}/milestones",
    response_model=list[schemas.MilestoneOut],
    status_code=201,
    tags=["F09 milestones"],
)
def add_milestone(
    assessment_id: uuid.UUID, body: schemas.MilestoneIn, p: Principal = P, db: Session = DB
) -> list[Json]:
    out = c.save_milestone(db, p, body.model_dump(), assessment_id=assessment_id)
    db.commit()
    return out


@router.put("/milestones/{milestone_id}", response_model=list[schemas.MilestoneOut], tags=["F09 milestones"])
def edit_milestone(
    milestone_id: uuid.UUID, body: schemas.MilestoneIn, p: Principal = P, db: Session = DB
) -> list[Json]:
    out = c.save_milestone(db, p, body.model_dump(), milestone_id=milestone_id)
    db.commit()
    return out
