"""Request and response bodies of the HTTP API."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, EmailStr, Field, StringConstraints, model_validator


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
    exempt: bool = False  # sent only when true: this user is never asked for a second factor


#=============================================================================================
# Passkeys and demo mode                                                                    ||
#=============================================================================================


class PasskeyOptionsOut(BaseModel):
    """What the browser needs to create or use a passkey, and the single-use challenge to send back."""

    challenge_id: uuid.UUID
    options: dict[str, Any]


class PasskeyStartIn(BaseModel):
    password: str | None = Field(default=None, max_length=128)


class PasskeyAnswerIn(BaseModel):
    challenge_id: uuid.UUID
    credential: dict[str, Any]


class PasskeyIn(PasskeyAnswerIn):
    name: str = Field(default="", max_length=80)


class PasskeyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    created_at: datetime
    last_used_at: datetime | None
    backed_up: bool
    transports: list[str]


class DemoModeOut(BaseModel):
    enabled: bool
    roles: list[str]


class DemoTokenIn(BaseModel):
    role: str = Field(min_length=2, max_length=40)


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
# Account and Sessions                                                                      ||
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
    capabilities: list[str] = Field(default_factory=list)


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


class ScopeOut(BaseModel):
    id: uuid.UUID
    name: str


class ScopesOut(BaseModel):
    departments: list[ScopeOut]
    programs: list[ScopeOut]
    sections: list[ScopeOut]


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


class FamilyLinkOut(BaseModel):
    id: uuid.UUID
    name: str
    person_is: Literal["guardian", "student"]
    relation: str
    permitted_fields: list[str]
    created_at: datetime


class InstitutionSettingsIn(BaseModel):
    settings: dict[str, object]


class WorkloadTermImportIn(BaseModel):
    code: str = Field(min_length=1, max_length=30)
    name: str = Field(min_length=1, max_length=120)
    start_date: date
    end_date: date

    @model_validator(mode="after")
    def valid_range(self) -> "WorkloadTermImportIn":
        if self.end_date < self.start_date:
            raise ValueError("The term end date must be on or after its start date.")
        return self


class WorkloadSectionImportIn(BaseModel):
    code: str = Field(min_length=1, max_length=30)
    cohort_code: str = Field(default="", max_length=60)
    student_emails: list[EmailStr] = Field(default_factory=list, max_length=500)


class WorkloadAssessmentImportIn(BaseModel):
    external_id: str = Field(min_length=1, max_length=100)
    title: str = Field(min_length=1, max_length=200)
    type: Literal["assignment", "quiz", "exam", "project", "presentation", "lab"] = "assignment"
    due_at: datetime
    release_at: datetime | None = None
    estimated_hours: float = Field(ge=0, le=500)
    section_codes: list[str] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def valid_times(self) -> "WorkloadAssessmentImportIn":
        if self.due_at.tzinfo is None or self.due_at.utcoffset() is None:
            raise ValueError("Assessment due dates must include a timezone.")
        if self.release_at and (
            self.release_at.tzinfo is None or self.release_at.utcoffset() is None or self.release_at >= self.due_at
        ):
            raise ValueError("Release dates must include a timezone and be before the due date.")
        return self


class WorkloadCourseImportIn(BaseModel):
    code: str = Field(min_length=1, max_length=30)
    title: str = Field(min_length=1, max_length=200)
    color: str = Field(default="#6366f1", pattern=r"^#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?$")
    sections: list[WorkloadSectionImportIn] = Field(min_length=1, max_length=100)
    assessments: list[WorkloadAssessmentImportIn] = Field(default_factory=list, max_length=1000)


class WorkloadImportIn(BaseModel):
    """One LMS sync batch for a program and term. External assessment IDs make repeats idempotent."""

    term: WorkloadTermImportIn
    department_code: str = Field(min_length=1, max_length=30)
    department_name: str = Field(min_length=1, max_length=200)
    program_code: str = Field(min_length=1, max_length=30)
    program_name: str = Field(min_length=1, max_length=200)
    courses: list[WorkloadCourseImportIn] = Field(min_length=1, max_length=200)


class WorkloadImportOut(BaseModel):
    term_id: uuid.UUID
    courses: int
    sections: int
    enrollments: int
    assessments: int
    deadline_checks: list[dict[str, object]] = Field(default_factory=list)


# Feature 19
class BoardInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class BoardCreate(BoardInput):
    section_id: uuid.UUID
    title: str = Field(min_length=1, max_length=160)
    member_emails: list[EmailStr] = Field(default_factory=list, max_length=99)


class BoardColumn(BoardInput):
    id: uuid.UUID | None = None
    name: str = Field(min_length=1, max_length=60)
    done: bool = False


class BoardLayout(BoardInput):
    columns: list[BoardColumn] = Field(min_length=1, max_length=30)


class ChecklistItem(BoardInput):
    text: str = Field(min_length=1, max_length=300)
    done: bool = False


Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]


class CardCreate(BoardInput):
    title: str = Field(min_length=1, max_length=200)
    column_id: uuid.UUID | None = None
    assignee_id: uuid.UUID | None = None
    due_at: AwareDatetime | None = None
    estimated_hours: float = Field(default=0, ge=0, le=500)
    labels: list[Label] = Field(default_factory=list, max_length=30)
    checklist: list[ChecklistItem] = Field(default_factory=list, max_length=100)


class CardUpdate(CardCreate):
    title: str | None = Field(default=None, min_length=1, max_length=200)

    @model_validator(mode="after")
    def check_patch(self) -> "CardUpdate":
        if not self.model_fields_set:
            raise ValueError("Provide at least one card field.")
        for key in ("title", "column_id"):
            if key in self.model_fields_set and getattr(self, key) is None:
                raise ValueError(f"{key} cannot be cleared.")
        return self


class CardComment(BoardInput):
    text: str = Field(min_length=1, max_length=4000)


# Feature 22
class ProgressObservation(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    student_email: EmailStr
    course_code: str = Field(min_length=1, max_length=30)
    external_id: str = Field(min_length=1, max_length=100)
    observed_at: AwareDatetime
    submission_status: Literal["unknown", "submitted", "not_submitted"] = "unknown"
    submitted_at: AwareDatetime | None = None
    extended_due_at: AwareDatetime | None = None
    tracked_hours: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    grade_percent: float | None = Field(default=None, ge=0, le=100)
    extension_requests: int | None = Field(default=None, ge=0, le=1000)

    @model_validator(mode="after")
    def valid_submission(self) -> "ProgressObservation":
        if (self.submission_status == "submitted") != (self.submitted_at is not None):
            raise ValueError("Provide submitted_at exactly when the status is submitted.")
        if self.submitted_at and self.submitted_at > self.observed_at:
            raise ValueError("Submission must precede or match the observation time.")
        return self


class ProgressImport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    term_id: uuid.UUID
    observations: list[ProgressObservation] = Field(min_length=1, max_length=1000)


class AdvisorLink(BaseModel):
    model_config = ConfigDict(extra="forbid")
    advisor_id: uuid.UUID
    student_id: uuid.UUID
    active: bool


class RiskReason(BaseModel):
    signal: str
    points: int
    explanation: str


class StudentWarning(BaseModel):
    student_id: uuid.UUID
    scoring_method: Literal["xgboost_policy", "xgboost_outcomes", "rules", "unscored"]
    name: str
    score: int | None
    level: Literal["Low", "Medium", "High"] | None
    reasons: list[RiskReason]
    suggested_actions: list[str]
    available_signals: list[str]
    last_observed_at: datetime | None


class WarningList(BaseModel):
    as_of: datetime
    since: datetime
    total: int
    students: list[StudentWarning]


class WeeklyWorkload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    overdue: int = Field(ge=0, le=100000)
    completed: int = Field(ge=0, le=100000)
    completed_late: int = Field(ge=0, le=100000)
    planned_hours: float = Field(ge=0, le=10000)
    available_hours: float = Field(ge=0, le=168)
    blocked: int = Field(ge=0, le=100000)
    due_in_48h: int = Field(ge=0, le=100000)

    @model_validator(mode="after")
    def valid_counts(self) -> "WeeklyWorkload":
        if self.completed_late > self.completed:
            raise ValueError("Late completions cannot exceed all completed tasks.")
        return self


class PersonalWarning(BaseModel):
    role: str
    work_type: str
    updated_at: datetime | None
    snapshot: WeeklyWorkload | None
    score: int | None
    level: Literal["Low", "Medium", "High"] | None
    scoring_method: Literal["xgboost_policy", "rules", "unscored"]
    reasons: list[RiskReason]
    suggested_actions: list[str]


class ShareWarning(BaseModel):
    model_config = ConfigDict(extra="forbid")
    viewer_email: EmailStr
    role: Literal["exam_controller", "registrar", "support", "admin", "superadmin"]
    days: int = Field(default=30, ge=1, le=90)
