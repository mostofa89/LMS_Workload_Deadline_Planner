"""Users, the permissions of each role and administrators (feature 2): what comes in and what goes out."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, EmailStr, Field

from app.views.ui_schemas import UIModel


class UserStatusIn(BaseModel):
    status: Literal["active", "disabled"]
    reason: str = Field(min_length=5, max_length=300)


class PermissionsIn(UIModel):
    overrides: dict[str, bool]
    reset: bool = False


class AdminGrantIn(UIModel):
    email: EmailStr
    role: Literal["admin", "superadmin"]
