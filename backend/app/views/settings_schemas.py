"""Settings and the numbers for administrators (feature 25): what comes in and what goes out."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from app.views.ui_schemas import UIModel


class SettingIn(BaseModel):
    value: Any


class SettingOut(BaseModel):
    key: str
    value: Any
    default: Any
    description: str
    overridden: bool


class ThresholdIn(UIModel):
    value: str = Field(max_length=40)
