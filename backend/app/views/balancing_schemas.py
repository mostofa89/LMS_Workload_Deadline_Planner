"""Balancing work between courses (feature 15): what comes in and what goes out."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from app.views.ui_schemas import UIModel


class SwapReviewIn(UIModel):
    decision: Literal["approved", "rejected"]
    comment: str = Field("", max_length=2000)
