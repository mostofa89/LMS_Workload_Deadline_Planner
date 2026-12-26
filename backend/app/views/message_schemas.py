"""Messages between people (feature 20): what comes in and what goes out."""

from __future__ import annotations

import uuid

from pydantic import Field

from app.views.ui_schemas import UIModel


class ConversationIn(UIModel):
    recipient_ids: list[uuid.UUID] = Field(min_length=1, max_length=20)
    subject: str = Field("", max_length=200)
    body: str = Field(min_length=1, max_length=5000)


class MessageIn(UIModel):
    body: str = Field(min_length=1, max_length=5000)
