"""Submissions, marks and late penalties for the web pages, and uploaded files (feature 8)"""

from __future__ import annotations

import uuid
from typing import Any, Literal

from fastapi import Depends, File, Form, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.config import get_settings
from app.controllers import submissions as c
from app.controllers.course_access import Principal
from app.database import get_db
from app.views import submission_schemas as schemas
from app.views.assignment_schemas import LatePolicyValues
from app.views.course_routes import course_caller
from app.views.helpers import attachment, read_upload_limited
from app.views.ui_schemas import LongReasonIn

Json = dict[str, Any]
P = Depends(course_caller)
DB = Depends(get_db)


async def upload_file(
    purpose: Literal["submission", "extension", "card", "post", "assessment"] = Form(...),
    file: UploadFile = File(...),
    p: Principal = P,
    db: Session = DB,
) -> Any:
    limit = get_settings().max_upload_mb * 1024 * 1024
    data = await read_upload_limited(file, limit, f"Files must be under {get_settings().max_upload_mb} MB.")
    stored = await run_in_threadpool(c.upload_file, db, p, purpose, file.filename or "upload", data)
    await run_in_threadpool(db.commit)
    return stored


def download_file(file_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Response:
    stored, data = c.download_file(db, p, file_id)
    return attachment(data, stored.original_name, stored.content_type)


def submit(assessment_id: uuid.UUID, body: schemas.SubmitIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.submit_assignment(db, p, assessment_id, body.note, body.file_id)
    db.commit()
    return out


def submissions(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.list_submissions(db, p)


def grading_queue(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.grading_queue(db, p)


def grade(submission_id: uuid.UUID, body: schemas.GradeIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.grade_submission(db, p, submission_id, body.marks, body.feedback)
    db.commit()
    return out


def waive_penalty(submission_id: uuid.UUID, body: LongReasonIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.waive_penalty(db, p, submission_id, body.reason)
    db.commit()
    return out


def set_late_policy(assessment_id: uuid.UUID, body: LatePolicyValues, p: Principal = P, db: Session = DB) -> Json:
    out = c.set_late_policy(db, p, assessment_id, body.model_dump())
    db.commit()
    return out


def late_submissions(assessment_id: uuid.UUID, p: Principal = P, db: Session = DB) -> list[Json]:
    return c.late_submissions(db, p, assessment_id)
