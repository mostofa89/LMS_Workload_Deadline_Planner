"""F03 profile and preference input and output contracts."""

import re
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator

HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def _check_zone(value: str) -> str:
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError("Choose a valid time zone, for example Asia/Dhaka.") from exc
    return value


class ProfileIn(BaseModel):
    full_name: str | None = Field(None, min_length=1, max_length=200)
    phone: str | None = Field(None, max_length=32, pattern=r"^\+?[0-9 ()-]{6,32}$")
    timezone: str | None = Field(None, max_length=64)

    @field_validator("full_name", "timezone")
    @classmethod
    def _reject_null(cls, value: str | None) -> str:
        if value is None:
            raise ValueError("This field cannot be null.")
        return value

    @field_validator("timezone")
    @classmethod
    def _zone(cls, value: str | None) -> str | None:
        return _check_zone(value) if value is not None else None


class PreferencesModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    channels: dict[Literal["in_app", "email", "sms", "push"], bool] = {
        "in_app": True,
        "email": True,
        "sms": False,
        "push": False,
    }
    events: dict[str, bool] = {}
    quiet_hours_start: str | None = None
    quiet_hours_end: str | None = None
    digest: Literal["none", "daily", "weekly"] = "none"
    available_hours_per_week: float = Field(20, gt=0, le=100)
    daily_available_hours: float = Field(4, gt=0, le=24)
    study_block_minutes: int = Field(60, ge=15, le=240)
    study_days: list[int] = Field(default_factory=lambda: [0, 1, 2, 3, 4, 5, 6])
    study_window_start: str = "08:00"
    study_window_end: str = "22:00"
    advisor_visibility: Literal["aggregate", "detail"] = "aggregate"
    leaderboard_opt_in: bool = False
    ai_opt_in: bool = False

    @field_validator(
        "quiet_hours_start", "quiet_hours_end", "study_window_start", "study_window_end"
    )
    @classmethod
    def _hhmm(cls, value: str | None) -> str | None:
        if value is not None and not HHMM.match(value):
            raise ValueError("Use 24-hour time like 22:00.")
        return value

    @field_validator("study_days")
    @classmethod
    def _days(cls, value: list[int]) -> list[int]:
        if not value or any(d < 0 or d > 6 for d in value):
            raise ValueError("Pick at least one study day (Monday=0 to Sunday=6).")
        return sorted(set(value))
