"""F09 input and output contracts."""

import uuid
from datetime import datetime

from pydantic import BaseModel, Field, field_validator


class AwareModel(BaseModel):
    """Rejects naive datetimes: every deadline must carry a time-zone offset."""

    @field_validator("*", mode="after")
    @classmethod
    def _aware(cls, value: object) -> object:
        if isinstance(value, datetime) and value.tzinfo is None:
            raise ValueError("Include a time zone offset, for example 2026-11-20T23:59:00+06:00.")
        return value


class MilestoneIn(AwareModel):
    title: str = Field(min_length=1, max_length=200)
    deliverable: str = Field("", max_length=300)
    due_at: datetime
    weight: float = Field(0, ge=0, le=100)
    progress: int = Field(0, ge=0, le=100)
    depends_on: list[uuid.UUID] = []


class MilestoneOut(BaseModel):
    id: uuid.UUID
    title: str
    deliverable: str
    due_at: datetime
    weight: float
    progress: int
    position: int
    depends_on: list[uuid.UUID]
    warnings: list[str]
