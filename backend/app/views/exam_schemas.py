"""The exam timetable (feature 27): what comes in and what goes out."""

from __future__ import annotations

import re
import uuid

from pydantic import Field

from app.views.ui_schemas import UIModel

HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class ExamIn(UIModel):
    assessment_id: uuid.UUID | None = None
    course_code: str = Field("", max_length=20)
    date: str = Field(max_length=10)
    start_time: str = Field(pattern=HHMM.pattern)
    duration_minutes: int = Field(120, ge=15, le=480)
    room: str = Field(min_length=1, max_length=60)
    seats: int | None = Field(None, ge=1, le=5000)
    invigilators: list[str] = Field(default_factory=list, max_length=10)


class ConfirmIn(UIModel):
    confirm: bool = False
