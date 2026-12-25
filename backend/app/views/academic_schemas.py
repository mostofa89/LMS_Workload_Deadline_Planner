"""Pydantic request and response schemas for courses, sections and assessments."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class CourseCreate(BaseModel):
    course_code: str = Field(min_length=2, max_length=30)
    title: str = Field(min_length=2, max_length=200)
    description: str = Field(default="", max_length=2000)
    department: str = Field(default="", max_length=120)
    term: str = Field(default="", max_length=40)


class CourseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    institution_id: uuid.UUID | None
    course_code: str
    title: str
    description: str
    department: str
    term: str
    created_by: uuid.UUID
    is_active: bool
    created_at: datetime


class SectionCreate(BaseModel):
    section_code: str = Field(min_length=1, max_length=30)
    instructor_id: uuid.UUID | None = None
    schedule_info: str = Field(default="", max_length=500)


class SectionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    course_id: uuid.UUID
    section_code: str
    instructor_id: uuid.UUID | None
    schedule_info: str
    is_active: bool


class EnrollmentCreate(BaseModel):
    student_id: uuid.UUID


class AssessmentCreate(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    description: str = Field(default="", max_length=4000)
    assessment_type: Literal["assignment", "quiz", "exam"] = "assignment"
    available_from: datetime | None = None
    available_until: datetime | None = None
    due_at: datetime
    submission_instructions: str = Field(default="", max_length=4000)
    max_score: float = Field(default=100.0, gt=0, le=100000)
    estimated_effort_hours: float = Field(default=0.0, ge=0, le=1000)
    status: Literal["draft", "published"] = "draft"

    @model_validator(mode="after")
    def validate_window(self):
        if self.available_from and self.available_until and self.available_until < self.available_from:
            raise ValueError("available_until must be after available_from")
        if self.available_until and self.due_at < self.available_until:
            raise ValueError("due_at must be on or after available_until")
        return self


class AssessmentUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    assessment_type: Literal["assignment", "quiz", "exam"] | None = None
    available_from: datetime | None = None
    available_until: datetime | None = None
    due_at: datetime | None = None
    submission_instructions: str | None = Field(default=None, max_length=4000)
    max_score: float | None = Field(default=None, gt=0, le=100000)
    estimated_effort_hours: float | None = Field(default=None, ge=0, le=1000)
    status: Literal["draft", "published", "archived"] | None = None


class AssessmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    section_id: uuid.UUID
    created_by: uuid.UUID
    title: str
    description: str
    assessment_type: str
    available_from: datetime | None
    available_until: datetime | None
    due_at: datetime
    submission_instructions: str
    max_score: float
    estimated_effort_hours: float
    status: str
    created_at: datetime
    updated_at: datetime
