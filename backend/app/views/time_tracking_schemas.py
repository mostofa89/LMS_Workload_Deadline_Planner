"""Time tracking (feature 16): what comes in and what goes out."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from app.views.ui_schemas import UIAwareModel


class TimerIn(UIAwareModel):
    task_id: str = Field("", max_length=64)
    task_title: str = Field("", max_length=200)
    minutes: int = Field(ge=1, le=600)
    mode: Literal["focus", "break"] = "focus"
    date: datetime | None = None
