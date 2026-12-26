"""Pydantic schemas for F20 (Announcements & Discussion Threads)"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class AnnouncementCreate(BaseModel):
    scope_type: Literal["course", "section", "program", "institution"] = "course"
    scope_id: uuid.UUID | None = None
    title: str = Field(min_length=3, max_length=200)
    body: str = Field(min_length=1, max_length=8000)
    is_pinned: bool = False
    publish_at: datetime | None = None


class AnnouncementUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=200)
    body: str | None = Field(default=None, min_length=1, max_length=8000)
    is_pinned: bool | None = None
    publish_at: datetime | None = None
    is_archived: bool | None = None


class AnnouncementOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    institution_id: uuid.UUID | None
    scope_type: str
    scope_id: uuid.UUID | None
    author_id: uuid.UUID
    title: str
    body: str
    is_pinned: bool
    publish_at: datetime
    is_archived: bool
    created_at: datetime


class ThreadCreate(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    body: str = Field(min_length=1, max_length=6000)


class ThreadOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    assessment_id: uuid.UUID
    author_id: uuid.UUID
    title: str
    body: str
    is_locked: bool
    is_pinned: bool
    created_at: datetime


class ReplyCreate(BaseModel):
    body: str = Field(min_length=1, max_length=6000)
    parent_reply_id: uuid.UUID | None = None


class ReplyModerate(BaseModel):
    is_moderated: bool


class ReplyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    thread_id: uuid.UUID
    author_id: uuid.UUID
    parent_reply_id: uuid.UUID | None
    body: str
    is_accepted_answer: bool
    is_moderated: bool
    created_at: datetime
