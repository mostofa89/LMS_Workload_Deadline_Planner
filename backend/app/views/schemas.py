"""The shapes of requests and answers (Pydantic). Sections follow the features."""

from __future__ import annotations

import re
import uuid
from datetime import date, datetime
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    AliasPath,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)
from pydantic.alias_generators import to_camel


# ==================================================================================================
# Request and response bodies of the HTTP API.
# ==================================================================================================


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


# ==================================================================================================
# F03 profile and preference input and output contracts.
# ==================================================================================================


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


# ==================================================================================================
# F09 input and output contracts.
# ==================================================================================================


class AwareModel(BaseModel):
    """Rejects naive datetimes: every deadline must carry a time-zone offset."""

    @field_validator("*", mode="after")
    @classmethod
    def _aware(cls, value: object) -> object:
        if isinstance(value, datetime) and value.tzinfo is None:
            raise ValueError("Include a time zone offset, for example 2026-11-20T23:59:00+06:00.")
        return value


class MilestoneIn(AwareModel):
    title: str = Field(min_length=1, max_length=200)
    deliverable: str = Field("", max_length=300)
    due_at: datetime
    weight: float = Field(0, ge=0, le=100)
    progress: int = Field(0, ge=0, le=100)
    depends_on: list[uuid.UUID] = []


class MilestoneOut(BaseModel):
    id: uuid.UUID
    title: str
    deliverable: str
    due_at: datetime
    weight: float
    progress: int
    position: int
    depends_on: list[uuid.UUID]
    warnings: list[str]


# ==================================================================================================
# What the bodies of the web pages' addresses share: camelCase names, and dates that carry a time
# zone.
# ==================================================================================================


class UIModel(BaseModel):
    """Screen-route body: camelCase on the wire, snake_case in Python."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="ignore")


class UIAwareModel(UIModel, AwareModel):
    pass


class LongReasonIn(BaseModel):
    reason: str = Field(min_length=5, max_length=500)


# ==================================================================================================
# Pydantic request and response schemas for courses, sections and assessments.
# ==================================================================================================


class CourseCreate(BaseModel):
    course_code: str = Field(min_length=2, max_length=30)
    title: str = Field(min_length=2, max_length=200)
    description: str = Field(default="", max_length=2000)
    department: str = Field(default="", max_length=120)
    term: str = Field(default="", max_length=40)


class AcademicCourseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    institution_id: uuid.UUID | None
    course_code: str = Field(validation_alias="code")
    title: str
    description: str
    department: str = Field(validation_alias=AliasPath("department", "code"))
    term: str = Field(validation_alias=AliasPath("term", "code"))
    created_by: uuid.UUID | None
    is_active: bool
    created_at: datetime


class SectionCreate(BaseModel):
    section_code: str = Field(min_length=1, max_length=30)
    instructor_id: uuid.UUID | None = None
    schedule_info: str = Field(default="", max_length=500)


class AcademicSectionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    course_id: uuid.UUID
    section_code: str = Field(validation_alias="code")
    instructor_id: uuid.UUID | None
    schedule_info: str
    is_active: bool


class EnrollmentCreate(BaseModel):
    student_id: uuid.UUID


class AssessmentCreate(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    description: str = Field(default="", max_length=4000)
    assessment_type: Literal["assignment", "quiz", "exam"] = "assignment"
    available_from: datetime | None = None
    available_until: datetime | None = None
    due_at: datetime
    submission_instructions: str = Field(default="", max_length=4000)
    max_score: float = Field(default=100.0, gt=0, le=100000)
    estimated_effort_hours: float = Field(default=0.0, ge=0, le=1000)
    status: Literal["draft", "published"] = "draft"

    @model_validator(mode="after")
    def validate_window(self):
        if self.available_from and self.available_until and self.available_until < self.available_from:
            raise ValueError("available_until must be after available_from")
        if self.available_until and self.due_at < self.available_until:
            raise ValueError("due_at must be on or after available_until")
        return self


class AssessmentUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    assessment_type: Literal["assignment", "quiz", "exam"] | None = None
    available_from: datetime | None = None
    available_until: datetime | None = None
    due_at: datetime | None = None
    submission_instructions: str | None = Field(default=None, max_length=4000)
    max_score: float | None = Field(default=None, gt=0, le=100000)
    estimated_effort_hours: float | None = Field(default=None, ge=0, le=1000)
    status: Literal["draft", "published", "archived"] | None = None


class AssessmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    section_id: uuid.UUID
    created_by: uuid.UUID | None
    title: str
    description: str
    assessment_type: str = Field(validation_alias="kind")
    available_from: datetime | None = Field(validation_alias="release_at")
    available_until: datetime | None
    due_at: datetime
    submission_instructions: str
    max_score: float = Field(validation_alias="max_marks")
    estimated_effort_hours: float
    status: str = Field(validation_alias="state")
    created_at: datetime
    updated_at: datetime


# ==================================================================================================
# An advisor's students (feature 29): what comes in and what goes out.
# ==================================================================================================


class InterventionIn(UIModel):
    kind: Literal["meeting", "email", "call", "referral", "study_plan", "other"]
    summary: str = Field(min_length=5, max_length=300)
    notes: str = Field("", max_length=5000)
    follow_up_on: date | None = None


# ==================================================================================================
# Assessments for the web pages (feature 5): what comes in and what goes out.
# ==================================================================================================


class LatePolicyValues(BaseModel):
    mode: Literal["no_late", "grace_only", "per_day"] = "per_day"
    grace_minutes: int = Field(0, ge=0, le=1440)
    percent_per_day: float = Field(10, ge=0, le=100)
    max_deduction_percent: float = Field(50, ge=0, le=100)
    hard_cutoff_hours: int | None = Field(None, ge=0, le=24 * 60)


class LatePolicyShown(BaseModel):
    mode: str
    grace_minutes: int
    percent_per_day: float
    max_deduction_percent: float
    hard_cutoff_hours: float | None


class AssessmentDetailOut(BaseModel):
    id: uuid.UUID
    section_id: uuid.UUID
    course_code: str
    course_title: str
    kind: str
    title: str
    description: str
    release_at: datetime | None
    due_at: datetime
    weight: float
    max_marks: float
    estimated_effort_hours: float
    difficulty: int | None
    state: str
    publish_at: datetime | None
    version: int
    late_policy: LatePolicyShown | None


class AssessmentPatch(AwareModel):
    expected_version: int
    title: str | None = Field(None, min_length=1, max_length=200)
    description: str | None = Field(None, max_length=20000)
    release_at: datetime | None = None
    due_at: datetime | None = None
    weight: float | None = Field(None, ge=0, le=100)
    max_marks: float | None = Field(None, gt=0, le=10000)
    estimated_effort_hours: float | None = Field(None, ge=0, le=500)
    difficulty: int | None = Field(None, ge=1, le=5)
    late_policy: LatePolicyValues | None = None
    confirm_reschedule: bool = False
    confirm_warnings: bool = False


class PublishIn(AwareModel):
    publish_at: datetime | None = None
    confirm_warnings: bool = False


class UIAssessmentIn(UIAwareModel):
    course_id: uuid.UUID
    title: str = Field(min_length=1, max_length=200)
    type: Literal["assignment", "quiz", "exam", "project_milestone", "presentation"] = "assignment"
    description: str = Field("", max_length=20000)
    due_at: datetime
    estimated_hours: float = Field(0, ge=0, le=500)
    max_marks: float = Field(100, gt=0, le=10000)
    weightage: float = Field(0, ge=0, le=100)
    late_policy: str = Field("default", max_length=40)
    publish: bool = True


# ==================================================================================================
# Balancing work between courses (feature 15): what comes in and what goes out.
# ==================================================================================================


class SwapReviewIn(UIModel):
    decision: Literal["approved", "rejected"]
    comment: str = Field("", max_length=2000)


# ==================================================================================================
# A person's own Google or Outlook calendar (feature 24): what comes in and what goes out.
# ==================================================================================================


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


# ==================================================================================================
# Announcements and discussions for the web pages (feature 20): what comes in and what goes out.
# ==================================================================================================


class AnnouncementIn(UIAwareModel):
    course_id: uuid.UUID
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=20000)
    pinned: bool = False
    publish_at: datetime | None = None


class DiscussionIn(UIModel):
    assignment_id: uuid.UUID
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=20000)
    tags: list[str] = Field(default_factory=list, max_length=10)


class ReplyIn(UIModel):
    text: str = Field(min_length=1, max_length=20000)


class AcceptReplyIn(UIModel):
    reply_id: uuid.UUID


# ==================================================================================================
# F04 course and section validation.
# ==================================================================================================


class TermIn(BaseModel):
    code: str = Field(min_length=1, max_length=20)
    name: str = Field(min_length=1, max_length=100)
    start_date: date
    end_date: date

    @model_validator(mode="after")
    def _order(self) -> TermIn:
        if self.end_date <= self.start_date:
            raise ValueError("The term must end after it starts.")
        return self


class TermPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=100)
    start_date: date | None = None
    end_date: date | None = None


class TermOut(TermIn):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    status: str
    timetable_published_at: datetime | None = None


class HolidayIn(BaseModel):
    day: date
    name: str = Field(min_length=1, max_length=100)


class HolidayOut(HolidayIn):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID


class DepartmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    code: str
    name: str


class CohortOut(DepartmentOut):
    program_id: uuid.UUID


class Meeting(BaseModel):
    weekday: int = Field(ge=0, le=6)
    start: str = Field(pattern=HHMM.pattern)
    end: str = Field(pattern=HHMM.pattern)
    room: str = Field("", max_length=60)

    @model_validator(mode="after")
    def _validate_time_order(self) -> Meeting:
        if self.end <= self.start:
            raise ValueError("End time must be after start time.")
        return self


class CourseIn(BaseModel):
    department_id: uuid.UUID
    term_id: uuid.UUID
    code: str = Field(min_length=1, max_length=20)
    title: str = Field(min_length=1, max_length=200)
    credits: float = Field(3, ge=0, le=30)


class SectionIn(BaseModel):
    code: str = Field(min_length=1, max_length=20)
    cohort_id: uuid.UUID | None = None
    schedule: list[Meeting] = []


class SectionOut(BaseModel):
    id: uuid.UUID
    course_id: uuid.UUID
    course_code: str
    course_title: str
    code: str
    cohort_id: uuid.UUID | None
    schedule: list[Meeting]
    term_status: str
    my_role: str | None = None


class CourseOut(BaseModel):
    id: uuid.UUID
    code: str
    title: str
    credits: float
    department_id: uuid.UUID
    term_id: uuid.UUID
    status: str
    sections: list[SectionOut]


class RosterRow(BaseModel):
    student_id: uuid.UUID
    full_name: str
    email: str
    status: str


class EnrollIn(BaseModel):
    email: EmailStr


class StaffIn(BaseModel):
    email: EmailStr
    role_key: Literal["instructor", "teaching_assistant"]
    granted_capabilities: list[str] | None = None


class StaffRow(BaseModel):
    user_id: uuid.UUID
    full_name: str
    role_key: str
    granted_capabilities: list[str] | None


class ImportRowError(BaseModel):
    row: int
    value: str
    error: str


class ImportReport(BaseModel):
    applied: bool
    total_rows: int
    enrolled: int
    already_enrolled: int
    errors: list[ImportRowError]


class LessonIn(BaseModel):
    done: bool = True


# ==================================================================================================
# Pydantic schemas for F11 (Personal Workload Dashboard).
# ==================================================================================================


class DashboardDeadlineItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    assessment_id: uuid.UUID
    section_id: uuid.UUID
    course_code: str
    title: str
    assessment_type: str
    effective_due_at: datetime
    class_due_at: datetime
    has_override: bool
    estimated_effort_hours: float
    submitted: bool
    is_overdue: bool


class CourseWorkloadBreakdown(BaseModel):
    course_id: uuid.UUID
    course_code: str
    course_title: str
    total_assessments: int
    completed_assessments: int
    estimated_hours_next_7_days: float


class PersonalDashboardOut(BaseModel):
    student_id: uuid.UUID
    as_of: datetime
    available_hours_per_week: float
    estimated_hours_next_7_days: float
    workload_level: Literal["Light", "Moderate", "Heavy", "Overloaded"]
    completion_percent: float
    upcoming_7_days_count: int
    overdue_count: int
    upcoming_deadlines: list[DashboardDeadlineItem]
    overdue_deadlines: list[DashboardDeadlineItem]
    by_course: list[CourseWorkloadBreakdown]


# ==================================================================================================
# Pydantic schemas for F20 (Announcements & Discussion Threads)
# ==================================================================================================


class AnnouncementCreate(BaseModel):
    scope_type: Literal["course", "section", "program", "institution"] = "course"
    scope_id: uuid.UUID | None = None
    title: str = Field(min_length=3, max_length=200)
    body: str = Field(min_length=1, max_length=8000)
    is_pinned: bool = False
    publish_at: datetime | None = None


class AnnouncementUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=200)
    body: str | None = Field(default=None, min_length=1, max_length=8000)
    is_pinned: bool | None = None
    publish_at: datetime | None = None
    is_archived: bool | None = None


class AnnouncementOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    institution_id: uuid.UUID | None
    scope_type: str
    scope_id: uuid.UUID | None
    author_id: uuid.UUID
    title: str
    body: str
    is_pinned: bool
    publish_at: datetime
    is_archived: bool
    created_at: datetime


class ThreadCreate(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    body: str = Field(min_length=1, max_length=6000)


class ThreadOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    assessment_id: uuid.UUID
    author_id: uuid.UUID
    title: str
    body: str
    is_locked: bool
    is_pinned: bool
    created_at: datetime


class ReplyCreate(BaseModel):
    body: str = Field(min_length=1, max_length=6000)
    parent_reply_id: uuid.UUID | None = None


class ReplyModerate(BaseModel):
    is_moderated: bool


class ReplyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    thread_id: uuid.UUID
    author_id: uuid.UUID
    parent_reply_id: uuid.UUID | None
    body: str
    is_accepted_answer: bool
    is_moderated: bool
    created_at: datetime


# ==================================================================================================
# Alerts about students who may need support (feature 18): what comes in and what goes out.
# ==================================================================================================


class AlertOut(BaseModel):
    id: uuid.UUID
    student_id: uuid.UUID
    student_name: str
    rule_key: str
    level: str
    reasons: list[dict[str, Any]]
    status: str
    created_at: datetime
    why: str


# ==================================================================================================
# app.views.estimate_schemas
# ==================================================================================================


class EstimateIn(BaseModel):
    hours: float = Field(gt=0, le=500)
    note: str = Field("", max_length=300)


class EstimateRow(BaseModel):
    hours: float
    note: str
    at: datetime


class MyEstimateOut(BaseModel):
    assessment_id: uuid.UUID
    current: EstimateRow | None
    history: list[EstimateRow]
    instructor_hours: float
    reported_actual_hours: float | None
    timer_hours: float


class EstimateSummaryOut(BaseModel):
    assessment_id: uuid.UUID
    instructor_hours: float
    students: int
    suppressed: bool
    min_cohort: int
    median_hours: float | None = None
    mean_hours: float | None = None


# ==================================================================================================
# The exam timetable (feature 27): what comes in and what goes out.
# ==================================================================================================


class ExamIn(UIModel):
    assessment_id: uuid.UUID | None = None
    course_code: str = Field("", max_length=20)
    date: str = Field(max_length=10)
    start_time: str = Field(pattern=HHMM.pattern)
    duration_minutes: int = Field(120, ge=15, le=480)
    room: str = Field(min_length=1, max_length=60)
    seats: int | None = Field(None, ge=1, le=5000)
    invigilators: list[str] = Field(default_factory=list, max_length=10)


class ConfirmIn(UIModel):
    confirm: bool = False


# ==================================================================================================
# Extension requests for the web pages (feature 7): what comes in and what goes out.
# ==================================================================================================


class ExtensionAskIn(UIAwareModel):
    assignment_id: uuid.UUID
    requested_deadline: datetime
    reason: str = Field(min_length=1, max_length=5000)
    file_ids: list[uuid.UUID] = Field(default_factory=list, max_length=5)


class ExtensionReviewIn(UIAwareModel):
    decision: Literal["approved", "rejected", "counter_offered"]
    comment: str = Field("", max_length=2000)
    approved_deadline: datetime | None = None


class ExtensionAdviseIn(BaseModel):
    recommendation: Literal["support", "oppose", "info"]
    comment: str = Field(min_length=1, max_length=2000)


# ==================================================================================================
# Pydantic schemas for F7 (extensions) and F8 (late policies & submissions).
# ==================================================================================================


class ExtensionRequestCreate(BaseModel):
    requested_due_at: datetime
    reason: str = Field(min_length=10, max_length=2000)


class ExtensionReview(BaseModel):
    decision: Literal["approved", "rejected"]
    review_note: str = Field(default="", max_length=2000)


class ExtensionRequestOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    assessment_id: uuid.UUID
    student_id: uuid.UUID
    requested_due_at: datetime
    reason: str
    status: str
    reviewed_by: uuid.UUID | None
    reviewed_at: datetime | None
    review_note: str
    created_at: datetime


class LatePolicyUpsert(BaseModel):
    grace_minutes: int = Field(default=0, ge=0, le=10080)
    penalty_percent_per_day: float = Field(default=0.0, ge=0, le=100)
    max_penalty_percent: float = Field(default=100.0, ge=0, le=100)
    hard_cutoff_hours: float | None = Field(default=None, ge=0, le=8760)


class LatePolicyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    assessment_id: uuid.UUID
    grace_minutes: int
    penalty_percent_per_day: float
    max_penalty_percent: float
    hard_cutoff_hours: float | None
    updated_by: uuid.UUID
    updated_at: datetime


class SubmissionCreate(BaseModel):
    submission_text: str = Field(default="", max_length=10000)


class SubmissionGrade(BaseModel):
    raw_score: float = Field(ge=0, le=100000)
    feedback: str = Field(default="", max_length=4000)


class PenaltyWaiver(BaseModel):
    reason: str = Field(min_length=5, max_length=1000)


class SubmissionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    assessment_id: uuid.UUID
    student_id: uuid.UUID
    submission_text: str = Field(validation_alias="body")
    submitted_at: datetime
    raw_score: float | None
    penalty_percent: float
    final_score: float | None = Field(validation_alias="adjusted_score")
    penalty_waived: bool = Field(validation_alias="waived")
    graded_by: uuid.UUID | None
    graded_at: datetime | None
    grading_feedback: str = Field(validation_alias="feedback")
    penalty_waiver_reason: str = Field(validation_alias="waiver_reason")
    created_at: datetime


# ==================================================================================================
# Task boards for the web pages (feature 19): what comes in and what goes out.
# ==================================================================================================


KanbanColumn = Literal["todo", "in_progress", "under_review", "completed"]
Priority = Literal["critical", "high", "medium", "low"]


class KanbanChecklistItem(UIModel):
    text: str = Field(min_length=1, max_length=200)
    done: bool = False


class CardIn(UIAwareModel):
    project_id: uuid.UUID
    column: KanbanColumn = "todo"
    title: str = Field(min_length=1, max_length=200)
    description: str = Field("", max_length=10000)
    assignee_id: uuid.UUID | None = None
    due_date: datetime | None = None
    estimated_hours: float = Field(0, ge=0, le=200)
    priority: Priority = "medium"
    labels: list[str] = Field(default_factory=list, max_length=10)
    checklist: list[KanbanChecklistItem] = Field(default_factory=list, max_length=50)


class CardPatch(UIAwareModel):
    title: str | None = Field(None, min_length=1, max_length=200)
    description: str | None = Field(None, max_length=10000)
    assignee_id: uuid.UUID | None = None
    due_date: datetime | None = None
    estimated_hours: float | None = Field(None, ge=0, le=200)
    priority: Priority | None = None
    labels: list[str] | None = Field(None, max_length=10)
    checklist: list[KanbanChecklistItem] | None = Field(None, max_length=50)
    column: KanbanColumn | None = None
    comment: str | None = Field(None, max_length=5000)


class ColumnIn(UIModel):
    column: KanbanColumn


class ProjectRolesIn(UIModel):
    role_requirements: list[str] = Field(default_factory=list, max_length=20)
    member_roles: dict[uuid.UUID, str] = Field(default_factory=dict)


# ==================================================================================================
# Messages between people (feature 20): what comes in and what goes out.
# ==================================================================================================


class ConversationIn(UIModel):
    recipient_ids: list[uuid.UUID] = Field(min_length=1, max_length=20)
    subject: str = Field("", max_length=200)
    body: str = Field(min_length=1, max_length=5000)


class MessageIn(UIModel):
    body: str = Field(min_length=1, max_length=5000)


# ==================================================================================================
# The study planner (feature 14): what comes in and what goes out.
# ==================================================================================================


class BlockMoveIn(UIModel):
    date: str = Field(max_length=10)
    start_time: str = Field(pattern=HHMM.pattern)
    end_time: str = Field(pattern=HHMM.pattern)


class UnscheduledRow(BaseModel):
    assessment_id: str
    title: str
    hours: float


class PlanRegenerateOut(BaseModel):
    plan_id: str | None
    created: int
    kept: int
    unscheduled: list[UnscheduledRow]
    notes: list[str]


# ==================================================================================================
# Questions about a prediction card (feature 32): what comes in.
# ==================================================================================================


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=2000)


class ChatIn(BaseModel):
    messages: list[ChatTurn] = Field(min_length=1, max_length=40)

    @field_validator("messages")
    @classmethod
    def _ends_with_question(cls, value: list[ChatTurn]) -> list[ChatTurn]:
        if value[-1].role != "user":
            raise ValueError("The last message must be the user's question.")
        return value


# ==================================================================================================
# Groups for a group project (feature 19): what comes in and what goes out.
# ==================================================================================================


class GroupAssignIn(UIModel):
    group_size: int = Field(ge=2, le=10)


class GroupMoveIn(UIModel):
    student_id: uuid.UUID
    board_id: uuid.UUID


# ==================================================================================================
# Notifications and their wording (feature 17): what comes in and what goes out.
# ==================================================================================================


class TemplateIn(BaseModel):
    title: str | None = Field(None, max_length=200)
    body: str | None = Field(None, max_length=2000)
    why: str | None = Field(None, max_length=300)


# ==================================================================================================
# Reports as files (feature 23): what comes in and what goes out.
# ==================================================================================================


ReportKind = Literal[
    "workload",
    "deadlines",
    "extension_history",
    "late_submissions",
    "risk_list",
    "department_workload",
    "student_progress",
]


class ReportIn(BaseModel):
    kind: ReportKind
    file_format: Literal["xlsx", "pdf"]
    date_from: date
    date_to: date
    section_id: uuid.UUID | None = None
    student_id: uuid.UUID | None = None


class ReportOut(BaseModel):
    id: uuid.UUID
    kind: str
    file_format: str
    status: str
    row_count: int | None
    error: str | None
    created_at: datetime
    finished_at: datetime | None


# ==================================================================================================
# Users, the permissions of each role and administrators (feature 2): what comes in and what goes
# out.
# ==================================================================================================


class UserStatusChangeIn(BaseModel):
    status: Literal["active", "disabled"]
    reason: str = Field(min_length=5, max_length=300)


class PermissionsIn(UIModel):
    overrides: dict[str, bool]
    reset: bool = False


class AdminGrantIn(UIModel):
    email: EmailStr
    role: Literal["admin", "superadmin"]


# ==================================================================================================
# Settings and the numbers for administrators (feature 25): what comes in and what goes out.
# ==================================================================================================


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


# ==================================================================================================
# Sign-up keys and family codes on the web pages (feature 31): what comes in and what goes out.
# ==================================================================================================


class SignupKeyIn(UIModel):
    role: str = Field(min_length=2, max_length=40)
    note: str = Field("", max_length=120)
    max_uses: int = Field(1, ge=1, le=500)
    expires_in_days: int = Field(14, ge=1, le=90)


class FamilyInviteIn(UIModel):
    guardian_email: str = Field("", max_length=320)
    relation: str = Field("", max_length=40)
    permitted_fields: list[str] | None = None


# ==================================================================================================
# Submissions, marks and uploaded files (feature 8): what comes in and what goes out.
# ==================================================================================================


class FileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    original_name: str
    size_bytes: int


class SubmitIn(UIModel):
    note: str = Field("", max_length=20000)
    file_id: uuid.UUID | None = None


class GradeIn(UIModel):
    marks: float = Field(ge=0)
    feedback: str = Field("", max_length=20000)


# ==================================================================================================
# Support tickets (feature 28): what comes in and what goes out.
# ==================================================================================================


class TicketIn(UIModel):
    subject: str = Field(min_length=5, max_length=200)
    description: str = Field(min_length=10, max_length=5000)
    category: str = Field("general", max_length=30)
    priority: str = Field("medium", max_length=10)


class TicketReplyIn(UIModel):
    text: str = Field(min_length=1, max_length=5000)
    internal: bool = False


class TicketStatusIn(UIModel):
    status: Literal["open", "pending", "resolved", "escalated"]


# ==================================================================================================
# Time tracking (feature 16): what comes in and what goes out.
# ==================================================================================================


class TimerIn(UIAwareModel):
    task_id: str = Field("", max_length=64)
    task_title: str = Field("", max_length=200)
    minutes: int = Field(ge=1, le=600)
    mode: Literal["focus", "break"] = "focus"
    date: datetime | None = None
