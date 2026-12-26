"""Assessments for the web pages (feature 5): what comes in and what goes out."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.views.milestone_schemas import AwareModel
from app.views.ui_schemas import UIAwareModel


class LatePolicyValues(BaseModel):
    mode: Literal["no_late", "grace_only", "per_day"] = "per_day"
    grace_minutes: int = Field(0, ge=0, le=1440)
    percent_per_day: float = Field(10, ge=0, le=100)
    max_deduction_percent: float = Field(50, ge=0, le=100)
    hard_cutoff_hours: int | None = Field(None, ge=0, le=24 * 60)


class LatePolicyShown(BaseModel):
    mode: str
    grace_minutes: int
    percent_per_day: float
    max_deduction_percent: float
    hard_cutoff_hours: float | None


class AssessmentDetailOut(BaseModel):
    id: uuid.UUID
    section_id: uuid.UUID
    course_code: str
    course_title: str
    kind: str
    title: str
    description: str
    release_at: datetime | None
    due_at: datetime
    weight: float
    max_marks: float
    estimated_effort_hours: float
    difficulty: int | None
    state: str
    publish_at: datetime | None
    version: int
    late_policy: LatePolicyShown | None


class AssessmentPatch(AwareModel):
    expected_version: int
    title: str | None = Field(None, min_length=1, max_length=200)
    description: str | None = Field(None, max_length=20000)
    release_at: datetime | None = None
    due_at: datetime | None = None
    weight: float | None = Field(None, ge=0, le=100)
    max_marks: float | None = Field(None, gt=0, le=10000)
    estimated_effort_hours: float | None = Field(None, ge=0, le=500)
    difficulty: int | None = Field(None, ge=1, le=5)
    late_policy: LatePolicyValues | None = None
    confirm_reschedule: bool = False
    confirm_warnings: bool = False


class PublishIn(AwareModel):
    publish_at: datetime | None = None
    confirm_warnings: bool = False


class UIAssessmentIn(UIAwareModel):
    course_id: uuid.UUID
    title: str = Field(min_length=1, max_length=200)
    type: Literal["assignment", "quiz", "exam", "project_milestone", "presentation"] = "assignment"
    description: str = Field("", max_length=20000)
    due_at: datetime
    estimated_hours: float = Field(0, ge=0, le=500)
    max_marks: float = Field(100, gt=0, le=10000)
    weightage: float = Field(0, ge=0, le=100)
    late_policy: str = Field("default", max_length=40)
    publish: bool = True
