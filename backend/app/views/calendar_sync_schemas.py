"""A person's own Google or Outlook calendar (feature 24): what comes in and what goes out."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class UrlOut(BaseModel):
    url: str


class CalendarConnectIn(BaseModel):
    provider: Literal["google", "microsoft"]
    authorization_code: str = Field(min_length=1, max_length=2000)
    state: str | None = Field(None, max_length=4000)


class CalendarConnectionOut(BaseModel):
    id: uuid.UUID
    provider: str
    status: str
    simulated: bool
    last_sync_at: datetime | None
    last_error: str | None


class CalendarProviderOut(BaseModel):
    id: str
    name: str
    mode: str
