"""Assessments for the web pages (feature 5)"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.controllers import assessments as c
from app.controllers.course_access import Principal
from app.database import get_db
from app.views import assignment_schemas as schemas
from app.views.academic_routes import AcademicRoute
from app.views.course_routes import course_caller
from app.views.ui_schemas import LongReasonIn

router = APIRouter(route_class=AcademicRoute)
Json = dict[str, Any]
P = Depends(course_caller)
DB = Depends(get_db)


@router.get("/assessments/{assessment_id}", response_model=schemas.AssessmentDetailOut, tags=["F05 assessments"])
def get_assessment(assessment_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    return c.get_assessment(db, p, assessment_id)


@router.patch("/assessments/{assessment_id}", response_model=schemas.AssessmentDetailOut, tags=["F05 assessments"])
def update_assessment(
    assessment_id: uuid.UUID, body: schemas.AssessmentPatch, p: Principal = P, db: Session = DB
) -> Json:
    changes = body.model_dump(
        exclude_unset=True, exclude={"expected_version", "confirm_reschedule", "confirm_warnings", "late_policy"}
    )
    out = c.update_assessment(
        db,
        p,
        assessment_id,
        body.expected_version,
        changes,
        body.late_policy.model_dump() if body.late_policy else None,
        body.confirm_reschedule,
        body.confirm_warnings,
    )
    db.commit()
    return out


@router.post(
    "/assessments/{assessment_id}/publish", response_model=schemas.AssessmentDetailOut, tags=["F05 assessments"]
)
def publish_assessment(assessment_id: uuid.UUID, body: schemas.PublishIn, p: Principal = P, db: Session = DB) -> Json:
    a, _ = c.publish_assessment(db, p, assessment_id, body.publish_at, body.confirm_warnings)
    db.commit()
    return c.assessment_detail(db, a)


@router.post(
    "/assessments/{assessment_id}/cancel", response_model=schemas.AssessmentDetailOut, tags=["F05 assessments"]
)
def cancel_assessment(assessment_id: uuid.UUID, body: LongReasonIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.cancel_assessment(db, p, assessment_id, body.reason)
    db.commit()
    return out


@router.get("/app/assessments", tags=["F05 assessments"])
def staff_assessments(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.staff_assessments(db, p)


@router.post("/app/assessments", status_code=201, tags=["F05 assessments"])
def create_assessment(body: schemas.UIAssessmentIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.create_assessment_from_ui(db, p, body.model_dump())
    db.commit()
    return out


@router.get("/app/assignments", tags=["F05 assessments"])
def my_assignments(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.my_assignments(db, p)


@router.get("/app/assignments/{assessment_id}", tags=["F05 assessments"])
def my_assignment(assessment_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    return c.my_assignment(db, p, assessment_id)
