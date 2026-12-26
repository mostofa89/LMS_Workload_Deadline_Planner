"""Submissions, marks and uploaded files (feature 8): what comes in and what goes out."""

from __future__ import annotations

import uuid

from pydantic import BaseModel, ConfigDict, Field

from app.views.ui_schemas import UIModel


class FileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    original_name: str
    size_bytes: int


class SubmitIn(UIModel):
    note: str = Field("", max_length=20000)
    file_id: uuid.UUID | None = None


class GradeIn(UIModel):
    marks: float = Field(ge=0)
    feedback: str = Field("", max_length=20000)
