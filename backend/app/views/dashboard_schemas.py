"""Pydantic schemas for F11 (Personal Workload Dashboard)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict


class DashboardDeadlineItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    assessment_id: uuid.UUID
    section_id: uuid.UUID
    course_code: str
    title: str
    assessment_type: str
    effective_due_at: datetime
    class_due_at: datetime
    has_override: bool
    estimated_effort_hours: float
    submitted: bool
    is_overdue: bool


class CourseWorkloadBreakdown(BaseModel):
    course_id: uuid.UUID
    course_code: str
    course_title: str
    total_assessments: int
    completed_assessments: int
    estimated_hours_next_7_days: float


class PersonalDashboardOut(BaseModel):
    student_id: uuid.UUID
    as_of: datetime
    available_hours_per_week: float
    estimated_hours_next_7_days: float
    workload_level: Literal["Light", "Moderate", "Heavy", "Overloaded"]
    completion_percent: float
    upcoming_7_days_count: int
    overdue_count: int
    upcoming_deadlines: list[DashboardDeadlineItem]
    overdue_deadlines: list[DashboardDeadlineItem]
    by_course: list[CourseWorkloadBreakdown]
