"""F04 course and section validation."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator

from app.views.profile_schemas import HHMM


class TermIn(BaseModel):
    code: str = Field(min_length=1, max_length=20)
    name: str = Field(min_length=1, max_length=100)
    start_date: date
    end_date: date

    @model_validator(mode="after")
    def _order(self) -> TermIn:
        if self.end_date <= self.start_date:
            raise ValueError("The term must end after it starts.")
        return self


class TermPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=100)
    start_date: date | None = None
    end_date: date | None = None


class TermOut(TermIn):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    status: str
    timetable_published_at: datetime | None = None


class HolidayIn(BaseModel):
    day: date
    name: str = Field(min_length=1, max_length=100)


class HolidayOut(HolidayIn):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID


class DepartmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    code: str
    name: str


class CohortOut(DepartmentOut):
    program_id: uuid.UUID


class Meeting(BaseModel):
    weekday: int = Field(ge=0, le=6)
    start: str = Field(pattern=HHMM.pattern)
    end: str = Field(pattern=HHMM.pattern)
    room: str = Field("", max_length=60)

    @model_validator(mode="after")
    def _validate_time_order(self) -> Meeting:
        if self.end <= self.start:
            raise ValueError("End time must be after start time.")
        return self


class CourseIn(BaseModel):
    department_id: uuid.UUID
    term_id: uuid.UUID
    code: str = Field(min_length=1, max_length=20)
    title: str = Field(min_length=1, max_length=200)
    credits: float = Field(3, ge=0, le=30)


class SectionIn(BaseModel):
    code: str = Field(min_length=1, max_length=20)
    cohort_id: uuid.UUID | None = None
    schedule: list[Meeting] = []


class SectionOut(BaseModel):
    id: uuid.UUID
    course_id: uuid.UUID
    course_code: str
    course_title: str
    code: str
    cohort_id: uuid.UUID | None
    schedule: list[Meeting]
    term_status: str
    my_role: str | None = None


class CourseOut(BaseModel):
    id: uuid.UUID
    code: str
    title: str
    credits: float
    department_id: uuid.UUID
    term_id: uuid.UUID
    status: str
    sections: list[SectionOut]


class RosterRow(BaseModel):
    student_id: uuid.UUID
    full_name: str
    email: str
    status: str


class EnrollIn(BaseModel):
    email: EmailStr


class StaffIn(BaseModel):
    email: EmailStr
    role_key: Literal["instructor", "teaching_assistant"]
    granted_capabilities: list[str] | None = None


class StaffRow(BaseModel):
    user_id: uuid.UUID
    full_name: str
    role_key: str
    granted_capabilities: list[str] | None


class ImportRowError(BaseModel):
    row: int
    value: str
    error: str


class ImportReport(BaseModel):
    applied: bool
    total_rows: int
    enrolled: int
    already_enrolled: int
    errors: list[ImportRowError]


class LessonIn(BaseModel):
    done: bool = True
