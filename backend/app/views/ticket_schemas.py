"""Support tickets (feature 28): what comes in and what goes out."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from app.views.ui_schemas import UIModel


class TicketIn(UIModel):
    subject: str = Field(min_length=5, max_length=200)
    description: str = Field(min_length=10, max_length=5000)
    category: str = Field("general", max_length=30)
    priority: str = Field("medium", max_length=10)


class TicketReplyIn(UIModel):
    text: str = Field(min_length=1, max_length=5000)
    internal: bool = False


class TicketStatusIn(UIModel):
    status: Literal["open", "pending", "resolved", "escalated"]
