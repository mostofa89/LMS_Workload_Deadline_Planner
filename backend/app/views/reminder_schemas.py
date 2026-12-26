"""Notifications and their wording (feature 17): what comes in and what goes out."""

from __future__ import annotations

from pydantic import BaseModel, Field


class TemplateIn(BaseModel):
    title: str | None = Field(None, max_length=200)
    body: str | None = Field(None, max_length=2000)
    why: str | None = Field(None, max_length=300)
