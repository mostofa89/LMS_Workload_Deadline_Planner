"""HTTP endpoints for F7 (extensions) and F8 (late policies & submissions)."""

from __future__ import annotations

import uuid
from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.controllers import extensions
from app.database import get_db
from app.views.extension_schemas import (
    ExtensionRequestCreate,
    ExtensionRequestOut,
    ExtensionReview,
    LatePolicyOut,
    LatePolicyUpsert,
    PenaltyWaiver,
    SubmissionCreate,
    SubmissionGrade,
    SubmissionOut,
)
from app.views.helpers import get_principal
from app.views.schemas import Principal

extension_router = APIRouter(prefix="/academics", tags=["F7 extensions", "F8 late policy"])


@extension_router.post(
    "/assessments/{assessment_id}/extensions",
    response_model=ExtensionRequestOut,
    status_code=status.HTTP_201_CREATED,
)
def post_extension(
    assessment_id: uuid.UUID,
    data: ExtensionRequestCreate,
    db: Session = Depends(get_db),
    p: Principal = Depends(get_principal),
):
    return extensions.create_extension_request(db, assessment_id, data, p)


@extension_router.get("/extensions/me", response_model=list[ExtensionRequestOut])
def get_my_extensions(db: Session = Depends(get_db), p: Principal = Depends(get_principal)):
    return extensions.list_my_extensions(db, p)


@extension_router.get(
    "/assessments/{assessment_id}/extensions", response_model=list[ExtensionRequestOut]
)
def get_assessment_extensions(
    assessment_id: uuid.UUID,
    db: Session = Depends(get_db),
    p: Principal = Depends(get_principal),
):
    return extensions.list_assessment_extensions(db, assessment_id, p)


@extension_router.patch(
    "/extensions/{request_id}/review", response_model=ExtensionRequestOut
)
def patch_extension_review(
    request_id: uuid.UUID,
    data: ExtensionReview,
    db: Session = Depends(get_db),
    p: Principal = Depends(get_principal),
):
    return extensions.review_extension_request(db, request_id, data, p)


@extension_router.put(
    "/assessments/{assessment_id}/late-policy", response_model=LatePolicyOut
)
def put_late_policy(
    assessment_id: uuid.UUID,
    data: LatePolicyUpsert,
    db: Session = Depends(get_db),
    p: Principal = Depends(get_principal),
):
    return extensions.upsert_late_policy(db, assessment_id, data, p)


@extension_router.post(
    "/assessments/{assessment_id}/submissions",
    response_model=SubmissionOut,
    status_code=status.HTTP_201_CREATED,
)
def post_submission(
    assessment_id: uuid.UUID,
    data: SubmissionCreate,
    db: Session = Depends(get_db),
    p: Principal = Depends(get_principal),
):
    return extensions.submit_work(db, assessment_id, data, p)


@extension_router.patch("/submissions/{submission_id}/grade", response_model=SubmissionOut)
def patch_grade(
    submission_id: uuid.UUID,
    data: SubmissionGrade,
    db: Session = Depends(get_db),
    p: Principal = Depends(get_principal),
):
    return extensions.grade_submission(db, submission_id, data, p)


@extension_router.patch(
    "/submissions/{submission_id}/waive-penalty", response_model=SubmissionOut
)
def patch_waive_penalty(
    submission_id: uuid.UUID,
    data: PenaltyWaiver,
    db: Session = Depends(get_db),
    p: Principal = Depends(get_principal),
):
    return extensions.waive_submission_penalty(db, submission_id, data, p)
