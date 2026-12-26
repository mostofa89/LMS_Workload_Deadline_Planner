"""Sign-up keys and family codes on the web pages (feature 31): what comes in and what goes out."""

from __future__ import annotations

from pydantic import Field

from app.views.ui_schemas import UIModel


class RegistrationKeyIn(UIModel):
    role: str = Field(min_length=2, max_length=40)
    note: str = Field("", max_length=120)
    max_uses: int = Field(1, ge=1, le=500)
    expires_in_days: int = Field(14, ge=1, le=90)


class FamilyInviteIn(UIModel):
    guardian_email: str = Field("", max_length=320)
    relation: str = Field("", max_length=40)
    permitted_fields: list[str] | None = None
