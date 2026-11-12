"""Request and response bodies of the HTTP API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class Principal(BaseModel):
    """The signed-in caller, loaded fresh from the database on every request."""

    id: uuid.UUID
    email: str
    roles: list[str] = Field(default_factory=list)
    capabilities: set[str] = Field(default_factory=set)
    institution_id: uuid.UUID | None = None
    session_id: uuid.UUID
    ip: str | None = None


class MessageOut(BaseModel):
    message: str


#=============================================================================================
# signup & sign-in                                                                          ||
#=============================================================================================


class SignupIn(BaseModel):
    account_type: Literal["student", "staff", "parent"] = "student"
    full_name: str = Field(min_length=1, max_length=200)
    email: EmailStr
    password: str = Field(max_length=128)
    institution_id: uuid.UUID | None = None
    registration_key: str | None = Field(default=None, max_length=100)
    role_key: str | None = Field(default=None, max_length=60)
    guardian_code: str | None = Field(default=None, max_length=40)
    timezone: str = Field(default="UTC", max_length=64)


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(max_length=128)


class LoginOut(BaseModel):
    status: Literal["authenticated", "mfa_required", "mfa_enrollment_required", "signup_required"]
    access_token: str | None = None
    expires_in: int | None = None
    mfa_token: str | None = None
    methods: list[str] | None = None
    signup_token: str | None = None
    email: str | None = None
    full_name: str | None = None


class SsoSignupIn(BaseModel):
    signup_token: str
    account_type: Literal["student", "staff", "parent"] = "student"
    full_name: str = Field(min_length=1, max_length=200)
    institution_id: uuid.UUID | None = None
    registration_key: str | None = Field(default=None, max_length=100)
    role_key: str | None = Field(default=None, max_length=60)
    guardian_code: str | None = Field(default=None, max_length=40)
    timezone: str = Field(default="UTC", max_length=64)


class SsoProviderOut(BaseModel):
    key: str
    label: str
    status: Literal["configured", "not_configured"]


class OAuthStartOut(BaseModel):
    url: str


class LinkedIdentityOut(BaseModel):
    id: uuid.UUID
    provider: str
    email: str
    created_at: datetime


class TokenOut(BaseModel):
    access_token: str
    expires_in: int
    token_type: str = "bearer"
    refresh_token: str | None = None  # only for clients that sent theirs in the body (not browsers)


class RefreshIn(BaseModel):
    """Non-browser clients send the refresh token here; browsers use the HttpOnly cookie."""

    refresh_token: str | None = Field(default=None, max_length=200)


#=============================================================================================
# Two-step verification                                                                     ||
#=============================================================================================


class MfaVerifyIn(BaseModel):
    mfa_token: str
    method: Literal["totp", "email", "recovery_code"]
    code: str = Field(min_length=6, max_length=20)


class SendCodeIn(BaseModel):
    mfa_token: str
    channel: Literal["email"] = "email"


class MfaTokenIn(BaseModel):
    mfa_token: str


class CodeIn(BaseModel):
    code: str = Field(min_length=6, max_length=20)


class EnrollConfirmIn(BaseModel):
    mfa_token: str
    code: str = Field(min_length=6, max_length=10)


class TotpStartOut(BaseModel):
    secret: str
    otpauth_uri: str


class RecoveryCodesOut(BaseModel):
    recovery_codes: list[str]


class EnrollConfirmOut(BaseModel):
    recovery_codes: list[str]
    access_token: str
    expires_in: int


class RemoveFactorIn(BaseModel):
    password: str = Field(max_length=128)
    code: str = Field(min_length=6, max_length=20)


class MfaStatusOut(BaseModel):
    enrolled: bool
    methods: list[str]
    required_for_role: bool
    recovery_codes_left: int


#=============================================================================================
# Email & Password                                                                          ||
#=============================================================================================


class VerifyEmailIn(BaseModel):
    token: str = Field(max_length=200)


class VerifyEmailCodeIn(BaseModel):
    email: EmailStr
    code: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")


class EmailIn(BaseModel):
    email: EmailStr


class ResetConfirmIn(BaseModel):
    token: str = Field(max_length=200)
    new_password: str = Field(max_length=128)


class ChangePasswordIn(BaseModel):
    current_password: str = Field(max_length=128)
    new_password: str = Field(max_length=128)


#=============================================================================================
# Account andd Sessions                                                                     ||
#=============================================================================================


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    full_name: str
    status: str
    institution_id: uuid.UUID | None = None
    timezone: str = "UTC"
    email_verified: bool = False
    roles: list[str] = Field(default_factory=list)


class SessionOut(BaseModel):
    id: uuid.UUID
    created_at: datetime
    last_seen_at: datetime | None
    ip: str | None
    user_agent: str | None
    auth_method: str
    mfa_verified: bool
    current: bool


#=============================================================================================
# account recovery (administrators)                                                         ||
#=============================================================================================
class ReasonIn(BaseModel):
    reason: str = Field(min_length=5, max_length=300)


class AccountStatusOut(BaseModel):
    user_id: uuid.UUID
    email: str
    full_name: str
    status: str
    roles: list[str]
    email_verified: bool
    has_password: bool
    mfa_enrolled: bool
    linked_providers: list[str]
    active_sessions: int
    locked: bool
    last_login_at: datetime | None
