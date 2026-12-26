"""Extension requests for the web pages (feature 7): what comes in and what goes out."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.views.ui_schemas import UIAwareModel


class ExtensionAskIn(UIAwareModel):
    assignment_id: uuid.UUID
    requested_deadline: datetime
    reason: str = Field(min_length=1, max_length=5000)
    file_ids: list[uuid.UUID] = Field(default_factory=list, max_length=5)


class ExtensionReviewIn(UIAwareModel):
    decision: Literal["approved", "rejected", "counter_offered"]
    comment: str = Field("", max_length=2000)
    approved_deadline: datetime | None = None


class ExtensionAdviseIn(BaseModel):
    recommendation: Literal["support", "oppose", "info"]
    comment: str = Field(min_length=1, max_length=2000)
