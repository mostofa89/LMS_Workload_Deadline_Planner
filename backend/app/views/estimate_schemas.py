import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class EstimateIn(BaseModel):
    hours: float = Field(gt=0, le=500)
    note: str = Field("", max_length=300)


class EstimateRow(BaseModel):
    hours: float
    note: str
    at: datetime


class MyEstimateOut(BaseModel):
    assessment_id: uuid.UUID
    current: EstimateRow | None
    history: list[EstimateRow]
    instructor_hours: float
    reported_actual_hours: float | None
    timer_hours: float


class EstimateSummaryOut(BaseModel):
    assessment_id: uuid.UUID
    instructor_hours: float
    students: int
    suppressed: bool
    min_cohort: int
    median_hours: float | None = None
    mean_hours: float | None = None
