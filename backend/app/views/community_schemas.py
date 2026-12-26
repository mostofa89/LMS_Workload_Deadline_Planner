"""Announcements and discussions for the web pages (feature 20): what comes in and what goes out."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import Field

from app.views.ui_schemas import UIAwareModel, UIModel


class AnnouncementIn(UIAwareModel):
    course_id: uuid.UUID
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=20000)
    pinned: bool = False
    publish_at: datetime | None = None


class DiscussionIn(UIModel):
    assignment_id: uuid.UUID
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=20000)
    tags: list[str] = Field(default_factory=list, max_length=10)


class ReplyIn(UIModel):
    text: str = Field(min_length=1, max_length=20000)


class AcceptReplyIn(UIModel):
    reply_id: uuid.UUID
