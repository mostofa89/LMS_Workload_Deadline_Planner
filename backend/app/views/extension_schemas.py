"""Pydantic schemas for F7 (extensions) and F8 (late policies & submissions)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ExtensionRequestCreate(BaseModel):
    requested_due_at: datetime
    reason: str = Field(min_length=10, max_length=2000)


class ExtensionReview(BaseModel):
    decision: Literal["approved", "rejected"]
    review_note: str = Field(default="", max_length=2000)


class ExtensionRequestOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    assessment_id: uuid.UUID
    student_id: uuid.UUID
    requested_due_at: datetime
    reason: str
    status: str
    reviewed_by: uuid.UUID | None
    reviewed_at: datetime | None
    review_note: str
    created_at: datetime


class LatePolicyUpsert(BaseModel):
    grace_minutes: int = Field(default=0, ge=0, le=10080)
    penalty_percent_per_day: float = Field(default=0.0, ge=0, le=100)
    max_penalty_percent: float = Field(default=100.0, ge=0, le=100)
    hard_cutoff_hours: float | None = Field(default=None, ge=0, le=8760)


class LatePolicyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    assessment_id: uuid.UUID
    grace_minutes: int
    penalty_percent_per_day: float
    max_penalty_percent: float
    hard_cutoff_hours: float | None
    updated_by: uuid.UUID
    updated_at: datetime


class SubmissionCreate(BaseModel):
    submission_text: str = Field(default="", max_length=10000)


class SubmissionGrade(BaseModel):
    raw_score: float = Field(ge=0, le=100000)
    feedback: str = Field(default="", max_length=4000)


class PenaltyWaiver(BaseModel):
    reason: str = Field(min_length=5, max_length=1000)


class SubmissionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    assessment_id: uuid.UUID
    student_id: uuid.UUID
    submission_text: str = Field(validation_alias="body")
    submitted_at: datetime
    raw_score: float | None
    penalty_percent: float
    final_score: float | None = Field(validation_alias="adjusted_score")
    penalty_waived: bool = Field(validation_alias="waived")
    graded_by: uuid.UUID | None
    graded_at: datetime | None
    grading_feedback: str = Field(validation_alias="feedback")
    penalty_waiver_reason: str = Field(validation_alias="waiver_reason")
    created_at: datetime
