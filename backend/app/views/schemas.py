"""Request and response schemas (Pydantic v2), one section per feature.

Two wire styles exist because the frontend uses both: core routes take snake_case bodies; screen routes under
/app take camelCase bodies (`UIModel` accepts either). Screen responses are plain dicts shaped like the frontend
types in frontend/src/types/index.ts.
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from pydantic.alias_generators import to_camel

from app.utils import is_valid_zone

HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")

# ============================================================
# COMMON SCHEMAS
# ============================================================


class UIModel(BaseModel):
    """Screen-route body: camelCase on the wire, snake_case in Python."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="ignore")


class MessageOut(BaseModel):
    message: str


def _check_zone(value: str) -> str:
    if not is_valid_zone(value):
        raise ValueError("Choose a valid time zone, for example Asia/Dhaka.")
    return value


# ============================================================
# FEATURE 01: USER AUTHENTICATION SCHEMAS
# ============================================================


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class LoginOut(BaseModel):
    status: Literal["authenticated", "mfa_required", "mfa_enrollment_required", "signup_required"]
    access_token: str | None = None
    expires_in: int | None = None
    mfa_token: str | None = None
    methods: list[str] | None = None
    signup_token: str | None = None
    email: str | None = None
    full_name: str | None = None


class TokenOut(BaseModel):
    access_token: str
    expires_in: int


class MfaTokenIn(BaseModel):
    mfa_token: str = Field(max_length=2000)


class MfaVerifyIn(MfaTokenIn):
    method: Literal["totp", "email", "recovery_code"]
    code: str = Field(min_length=4, max_length=32)


class SendCodeIn(MfaTokenIn):
    channel: Literal["email"] = "email"


class EnrollConfirmIn(MfaTokenIn):
    code: str = Field(min_length=6, max_length=12)


class CodeIn(BaseModel):
    code: str = Field(min_length=6, max_length=32)


class TotpStartOut(BaseModel):
    secret: str
    otpauth_uri: str


class RecoveryCodesOut(BaseModel):
    recovery_codes: list[str]
    note: str = "Store these somewhere safe. Each code works once. They won't be shown again."


class EnrollConfirmOut(RecoveryCodesOut):
    access_token: str
    expires_in: int


class RefreshIn(BaseModel):
    refresh_token: str | None = Field(default=None, max_length=200)


class SessionOut(BaseModel):
    id: uuid.UUID
    created_at: datetime
    last_seen_at: datetime | None
    ip: str | None
    user_agent: str | None
    auth_method: str
    mfa_verified: bool
    current: bool


class MfaStatusOut(BaseModel):
    totp_enabled: bool
    required_for_role: bool
    recovery_codes_remaining: int
    email_otp_available: bool


class VerifyEmailIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    new_password: str | None = Field(None, max_length=256)


class VerifyEmailCodeIn(BaseModel):
    email: EmailStr
    code: str = Field(pattern=r"^\s*\d{6}\s*$")
    new_password: str | None = Field(None, max_length=256)


class EmailIn(BaseModel):
    email: EmailStr


class ResetConfirmIn(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    new_password: str = Field(max_length=256)


class ChangePasswordIn(BaseModel):
    current_password: str = Field(max_length=256)
    new_password: str = Field(max_length=256)


class SsoProviderOut(BaseModel):
    key: str
    label: str
    status: str


class UrlOut(BaseModel):
    url: str


class DemoModeOut(BaseModel):
    enabled: bool
    roles: list[str]


class DemoTokenIn(BaseModel):
    role: str = Field(min_length=2, max_length=40)


# ============================================================
# FEATURE 02: ROLE-BASED ACCESS CONTROL SCHEMAS
# ============================================================


class UserStatusIn(BaseModel):
    status: Literal["active", "disabled"]
    reason: str = Field(min_length=5, max_length=300)


class PermissionsIn(UIModel):
    overrides: dict[str, bool]
    reset: bool = False


class AdminGrantIn(UIModel):
    email: EmailStr
    role: Literal["admin", "superadmin"]


# ============================================================
# FEATURE 03: PROFILE AND NOTIFICATION PREFERENCES SCHEMAS
# ============================================================


class ProfileIn(BaseModel):
    full_name: str | None = Field(None, min_length=1, max_length=200)
    phone: str | None = Field(None, max_length=32, pattern=r"^\+?[0-9 ()-]{6,32}$")
    timezone: str | None = Field(None, max_length=64)

    @field_validator("timezone")
    @classmethod
    def _zone(cls, value: str | None) -> str | None:
        return _check_zone(value) if value is not None else None


class PreferencesModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    channels: dict[Literal["in_app", "email", "sms", "push"], bool] = {
        "in_app": True, "email": True, "sms": False, "push": False,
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

    @field_validator("quiet_hours_start", "quiet_hours_end", "study_window_start", "study_window_end")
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


# ============================================================
# FEATURE 31: SELF SIGN-UP SCHEMAS
# ============================================================


class _SignupProfileIn(BaseModel):
    account_type: Literal["student", "parent", "staff"]
    full_name: str = Field(min_length=2, max_length=200)
    timezone: str = Field(default="UTC", max_length=64)
    institution_id: uuid.UUID | None = None
    registration_key: str | None = Field(default=None, max_length=64)
    role_key: str | None = Field(default=None, max_length=60)
    guardian_code: str | None = Field(default=None, max_length=32)

    @field_validator("timezone")
    @classmethod
    def _zone(cls, value: str) -> str:
        return _check_zone(value)


class SignupIn(_SignupProfileIn):
    email: EmailStr
    password: str = Field(min_length=12, max_length=256)


class SsoSignupIn(_SignupProfileIn):
    signup_token: str = Field(min_length=20, max_length=4000)


class SignupInstitutionOut(BaseModel):
    id: uuid.UUID
    name: str
    students_open: bool
    guardians_open: bool
    email_domains: list[str]


class SignupOptionsOut(BaseModel):
    institutions: list[SignupInstitutionOut]
    staff_roles: list[str]


class RegistrationKeyIn(UIModel):
    role: str = Field(min_length=2, max_length=40)
    note: str = Field("", max_length=120)
    max_uses: int = Field(1, ge=1, le=500)
    expires_in_days: int = Field(14, ge=1, le=90)


class FamilyInviteIn(UIModel):
    guardian_email: str = Field("", max_length=320)
    relation: str = Field("", max_length=40)
    permitted_fields: list[str] | None = None

