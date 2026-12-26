"""The study planner (feature 14): what comes in and what goes out."""

from __future__ import annotations

import re

from pydantic import BaseModel, Field

from app.views.ui_schemas import UIModel

HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class BlockMoveIn(UIModel):
    date: str = Field(max_length=10)
    start_time: str = Field(pattern=HHMM.pattern)
    end_time: str = Field(pattern=HHMM.pattern)


class UnscheduledRow(BaseModel):
    assessment_id: str
    title: str
    hours: float


class PlanRegenerateOut(BaseModel):
    plan_id: str | None
    created: int
    kept: int
    unscheduled: list[UnscheduledRow]
    notes: list[str]
