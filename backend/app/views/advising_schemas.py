"""An advisor's students (feature 29): what comes in and what goes out."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import Field

from app.views.ui_schemas import UIModel


class InterventionIn(UIModel):
    kind: Literal["meeting", "email", "call", "referral", "study_plan", "other"]
    summary: str = Field(min_length=5, max_length=300)
    notes: str = Field("", max_length=5000)
    follow_up_on: date | None = None
