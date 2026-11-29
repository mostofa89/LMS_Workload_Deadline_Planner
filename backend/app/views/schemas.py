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


class MFAResetIn(BaseModel):
    reason : str = Field(min_length = 5, max_length = 300)


class UIDemoTokenIN(BaseModel):
    reason : str = Field(min_length = 5, max_length = 40)


class UILessonIn(BaseModel):
    done : bool = True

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


class ResendVerificationIn(BaseModel):
    email : EmailStr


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


#==================================================================================================
# Role based access control (RBAC) & Admin Management                                              ||
#==================================================================================================

class GrantIn(BaseModel):
    role_key: str
    scope_type: Literal["institution", "department", "program", "section", "self"]
    scope_id: uuid.UUID | None = None
    granted_capabilities: list[str] | None = None


class GrantOut(BaseModel):
    id: uuid.UUID
    role_key: str
    role_name: str
    scope_type: str
    scope_id: uuid.UUID | None
    granted_capabilities: list[str] | None


class UserCreateIn(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=200)
    timezone: str = Field(default="UTC", max_length=64)
    role_key: str | None = None


class AdminUserOut(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    status: str
    timezone: str
    last_login_at: datetime | None = None
    roles: list[str]


class UserStatusIn(BaseModel):
    status: Literal["active", "disabled"]
    reason: str = Field(min_length=5, max_length=300)


class RoleIn(BaseModel):
    key: str = Field(pattern=r"^[a-zA-Z0-9_-]+$", max_length=60)
    name: str = Field(min_length=2, max_length=100)
    description: str | None = Field(default=None, max_length=500)
    default_scope: Literal["institution", "department", "program", "section", "self"] = "institution"
    capabilities: list[str] = Field(min_length=1)


class RoleOut(BaseModel):
    id: uuid.UUID
    key: str
    name: str
    description: str | None = None
    is_system: bool
    default_scope: str
    capabilities: list[str]


class RoleCapsIn(BaseModel):
    capabilities: list[str] = Field(min_length=1)


class CapabilityOut(BaseModel):
    key: str
    name: str


class UIPermissionsIn(BaseModel):
    overrides: dict[str, bool]
    reset: bool = False


class RegistrationKeyIn(BaseModel):
    role_key: str = Field(max_length=60)
    scope_type: Literal["institution", "department", "program", "section"] = "institution"
    scope_id: uuid.UUID | None = None
    label: str = Field(default="", max_length=200)
    max_uses: int = Field(default=1, ge=1, le=500)
    expires_in_days: int = Field(default=30, ge=1, le=90)


class RegistrationKeyOut(BaseModel):
    id: uuid.UUID
    role_key: str
    scope_type: str
    scope_id: uuid.UUID | None
    label: str
    key_hint: str
    max_uses: int
    uses: int
    expires_at: datetime
    revoked_at: datetime | None = None


class RegistrationKeyIssuedOut(RegistrationKeyOut):
    raw_key: str


class GuardianInviteIn(BaseModel):
    guardian_email: str = Field(default="", max_length=320)
    relation: str = Field(default="", max_length=40)
    permitted_fields: list[str] = Field(default_factory=list)
    notify: bool = False
    expires_in_days: int = Field(default=7, ge=1, le=30)


class GuardianInviteOut(BaseModel):
    id: uuid.UUID
    code: str
    code_hint: str
    expires_at: datetime


class GuardianLinkOut(BaseModel):
    id: uuid.UUID
    guardian_id: uuid.UUID
    student_id: uuid.UUID
    status: str
    permitted_fields: list[str]
    notify: bool
    created_at: datetime


class InstitutionSettingsIn(BaseModel):
    settings: dict[str, object]