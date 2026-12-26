"""HTTP endpoints for F7 (extensions) and F8 (late policies & submissions)."""

from __future__ import annotations

import uuid
from fastapi import Depends
from sqlalchemy.orm import Session

from app.controllers import extensions
from app.database import get_db
from app.views.extension_schemas import (
    ExtensionRequestCreate,
    ExtensionReview,
    LatePolicyUpsert,
    PenaltyWaiver,
    SubmissionCreate,
    SubmissionGrade,
)
from app.views.helpers import get_principal
from app.views.schemas import Principal


def post_extension(
    assessment_id: uuid.UUID,
    data: ExtensionRequestCreate,
    db: Session = Depends(get_db),
    p: Principal = Depends(get_principal),
):
    return extensions.create_extension_request(db, assessment_id, data, p)


def get_my_extensions(db: Session = Depends(get_db), p: Principal = Depends(get_principal)):
    return extensions.list_my_extensions(db, p)


def get_assessment_extensions(
    assessment_id: uuid.UUID,
    db: Session = Depends(get_db),
    p: Principal = Depends(get_principal),
):
    return extensions.list_assessment_extensions(db, assessment_id, p)


def patch_extension_review(
    request_id: uuid.UUID,
    data: ExtensionReview,
    db: Session = Depends(get_db),
    p: Principal = Depends(get_principal),
):
    return extensions.review_extension_request(db, request_id, data, p)


def put_late_policy(
    assessment_id: uuid.UUID,
    data: LatePolicyUpsert,
    db: Session = Depends(get_db),
    p: Principal = Depends(get_principal),
):
    return extensions.upsert_late_policy(db, assessment_id, data, p)


def post_submission(
    assessment_id: uuid.UUID,
    data: SubmissionCreate,
    db: Session = Depends(get_db),
    p: Principal = Depends(get_principal),
):
    return extensions.submit_work(db, assessment_id, data, p)


def patch_grade(
    submission_id: uuid.UUID,
    data: SubmissionGrade,
    db: Session = Depends(get_db),
    p: Principal = Depends(get_principal),
):
    return extensions.grade_submission(db, submission_id, data, p)


def patch_waive_penalty(
    submission_id: uuid.UUID,
    data: PenaltyWaiver,
    db: Session = Depends(get_db),
    p: Principal = Depends(get_principal),
):
    return extensions.waive_submission_penalty(db, submission_id, data, p)
