"""SCHEMAS - every Pydantic request/response model (the API contract). One section per domain.

Sections are ordered by feature: SHARED first, then F1 … F25, then the extra features (F26–F31, ML).
"""

from __future__ import annotations

import re
import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator
from pydantic.alias_generators import to_camel

from app.utils import is_valid_zone


def _check_zone(v: str) -> str:
    if not is_valid_zone(v):
        raise ValueError("Choose a valid time zone, for example Asia/Dhaka.")
    return v


# ==================================================================================================
# SHARED — used by several features (routers, helpers, settings and base classes)
# ==================================================================================================


class AwareModel(BaseModel):
    """Rejects naive datetimes: every deadline must carry a time zone offset."""

    @field_validator("*", mode="after")
    @classmethod
    def _aware(cls, v: Any) -> Any:
        if isinstance(v, datetime) and v.tzinfo is None:
            raise ValueError("Include a time zone offset, for example 2026-11-20T23:59:00+06:00.")
        return v


class LatePolicyIn(BaseModel):
    mode: Literal["no_late", "grace_only", "per_day"] = "per_day"
    grace_minutes: int = Field(0, ge=0, le=1440)
    percent_per_day: float = Field(10, ge=0, le=100)
    max_deduction_percent: float = Field(50, ge=0, le=100)
    hard_cutoff_hours: int | None = Field(None, ge=0, le=24 * 60)


class AssessmentOut(BaseModel):
    id: uuid.UUID
    section_id: uuid.UUID
    course_code: str
    course_title: str
    kind: str
    title: str
    description: str
    release_at: datetime | None
    due_at: datetime
    effective_due_at: datetime | None = None
    has_extension: bool = False
    weight: float
    max_marks: float
    submission_type: str
    estimated_effort_hours: float
    difficulty: int | None
    state: str
    publish_at: datetime | None
    version: int
    major: bool
    late_policy: LatePolicyIn | None
    my_status: str | None = None  # student: submitted | late | pending | overdue | missing


class UIModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="ignore")


# ==================================================================================================
# F1 / FR-01 — User Authentication
# ==================================================================================================


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
# API schemas (views) for authentication.
class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class LoginOut(BaseModel):
    status: Literal["authenticated", "mfa_required", "mfa_enrollment_required", "signup_required"]
    access_token: str | None = None
    expires_in: int | None = None
    mfa_token: str | None = None
    methods: list[str] | None = None
    # signup_required (provider sign-in with no account yet): finish at POST /auth/signup/sso
    signup_token: str | None = None
    email: str | None = None
    full_name: str | None = None


class MfaVerifyIn(BaseModel):
    mfa_token: str = Field(max_length=2000)
    method: Literal["totp", "email", "sms", "recovery_code"]
    code: str = Field(min_length=4, max_length=32)


class MfaTokenIn(BaseModel):
    mfa_token: str = Field(max_length=2000)


class SendCodeIn(MfaTokenIn):
    channel: Literal["email", "sms"]


class EnrollConfirmIn(MfaTokenIn):
    code: str = Field(min_length=6, max_length=12)


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
class TotpStartOut(BaseModel):
    secret: str
    otpauth_uri: str


class CodeIn(BaseModel):
    code: str = Field(min_length=6, max_length=32)


class RemoveFactorIn(BaseModel):
    password: str = Field(max_length=256)
    code: str = Field(min_length=6, max_length=32)


class RecoveryCodesOut(BaseModel):
    recovery_codes: list[str]
    note: str = "Store these somewhere safe. Each code works once. They won't be shown again."


class EnrollConfirmOut(RecoveryCodesOut):
    access_token: str
    expires_in: int


class TokenOut(BaseModel):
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
    sms_otp_available: bool


class ResetRequestIn(BaseModel):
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


class MessageOut(BaseModel):
    message: str


class VerifyEmailIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    new_password: str | None = Field(None, max_length=256)


class ResendVerificationIn(BaseModel):
    email: EmailStr


class VerifyEmailCodeIn(BaseModel):
    email: EmailStr
    code: str = Field(pattern=r"^\s*\d{6}\s*$")
    new_password: str | None = Field(None, max_length=256)


class OAuthStartOut(BaseModel):
    url: str


class MfaResetIn(BaseModel):
    reason: str = Field(min_length=5, max_length=300)


class UIDemoTokenIn(UIModel):
    role: str = Field(min_length=2, max_length=40)


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
class UILessonIn(UIModel):
    done: bool = True


# ==================================================================================================
# F2 / FR-02 — Role-Based Access Control
# ==================================================================================================


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
# Feature F3 / FR-03 — Profile and Notification Preferences (Owner: Member 1)
# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
# API schemas (views) for users, roles, grants, preferences, links.
USERS_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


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
    timezone: str = "UTC"
    role_key: str | None = None


class UserOut(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    status: str
    timezone: str
    last_login_at: datetime | None
    roles: list[str]


class UserStatusIn(BaseModel):
    status: Literal["active", "disabled"]
    reason: str = Field(min_length=5, max_length=300)


class RoleOut(BaseModel):
    id: uuid.UUID
    key: str
    name: str
    description: str
    is_system: bool
    default_scope: str
    capabilities: list[str]


class RoleIn(BaseModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{2,40}$")
    name: str = Field(min_length=2, max_length=100)
    description: str = Field("", max_length=500)
    default_scope: Literal["institution", "department", "program", "section", "self"] = "institution"
    capabilities: list[str] = Field(min_length=1)


class RoleCapsIn(BaseModel):
    capabilities: list[str] = Field(min_length=1)


class GrantIn(BaseModel):
    role_key: str
    scope_type: Literal["institution", "department", "program", "section", "self"]
    scope_id: uuid.UUID | None = None
    granted_capabilities: list[str] | None = None


class CapabilityOut(BaseModel):
    key: str
    description: str


class UIAdminGrantIn(UIModel):
    email: EmailStr
    role: Literal["admin", "superadmin"]


class UIPermissionsIn(UIModel):
    overrides: dict[str, bool]
    reset: bool = False


# ==================================================================================================
# F3 / FR-03 — Profile and Notification Preferences
# ==================================================================================================


# Feature F3 / FR-03 — Profile and Notification Preferences (Owner: Member 1)
# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
# Feature F18 / FR-18 — Escalation Alerts (Owner: Member 4)
# API schemas (views) for the notifications domain.
class DeliveryOut(BaseModel):
    channel: str
    provider: str
    simulated: bool
    status: str
    attempts: int
    provider_message_id: str | None
    last_error: str | None
    next_attempt_at: datetime | None


class MeOut(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    photo_url: str | None
    phone: str | None
    timezone: str
    locale: str
    roles: list[str]
    capabilities: list[str]
    grants: list[GrantOut]
    institution_id: uuid.UUID


class ProfileIn(BaseModel):
    full_name: str | None = Field(None, min_length=1, max_length=200)
    photo_url: str | None = Field(None, max_length=500, pattern=r"^https://")
    phone: str | None = Field(None, max_length=32, pattern=r"^\+?[0-9 ()-]{6,32}$")
    timezone: str | None = Field(None, max_length=64)
    locale: Literal["en"] | None = None

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v: str | None) -> str | None:
        if v is not None and not is_valid_zone(v):
            raise ValueError("Choose a valid time zone, for example Asia/Dhaka.")
        return v


class PreferencesModel(BaseModel):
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

    @field_validator("quiet_hours_start", "quiet_hours_end", "study_window_start", "study_window_end")
    @classmethod
    def _hhmm(cls, v: str | None) -> str | None:
        if v is not None and not USERS_HHMM.match(v):
            raise ValueError("Use 24-hour time like 22:00.")
        return v

    @field_validator("study_days")
    @classmethod
    def _days(cls, v: list[int]) -> list[int]:
        if not v or any(d < 0 or d > 6 for d in v):
            raise ValueError("Pick at least one study day (Monday=0 to Sunday=6).")
        return sorted(set(v))


# ==================================================================================================
# F4 / FR-04 — Course and Section Management
# ==================================================================================================


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
# API schemas (views) for institution structure, courses, sections, enrollment.
COURSES_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class DepartmentIn(BaseModel):
    code: str = Field(min_length=1, max_length=20)
    name: str = Field(min_length=1, max_length=200)


class DepartmentOut(DepartmentIn):
    id: uuid.UUID


class ProgramIn(BaseModel):
    department_id: uuid.UUID
    code: str = Field(min_length=1, max_length=20)
    name: str = Field(min_length=1, max_length=200)


class ProgramOut(ProgramIn):
    id: uuid.UUID


class CohortIn(BaseModel):
    program_id: uuid.UUID
    code: str = Field(min_length=1, max_length=30)
    name: str = Field(min_length=1, max_length=200)


class CohortOut(CohortIn):
    id: uuid.UUID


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


class TermOut(TermIn):
    id: uuid.UUID
    status: str
    timetable_published_at: datetime | None = None


class TermPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=100)
    start_date: date | None = None
    end_date: date | None = None


class HolidayIn(BaseModel):
    day: date
    name: str = Field(min_length=1, max_length=100)


class HolidayOut(HolidayIn):
    id: uuid.UUID


class Meeting(BaseModel):
    weekday: int = Field(ge=0, le=6)
    start: str
    end: str
    room: str = Field("", max_length=60)

    @field_validator("start", "end")
    @classmethod
    def _hhmm(cls, v: str) -> str:
        if not COURSES_HHMM.match(v):
            raise ValueError("Use 24-hour time like 09:30.")
        return v

    @model_validator(mode="after")
    def _order(self) -> Meeting:
        if self.end <= self.start:
            raise ValueError("A class must end after it starts.")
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


class RosterEntry(BaseModel):
    student_id: uuid.UUID
    full_name: str
    email: str
    status: str


class StaffEntry(BaseModel):
    user_id: uuid.UUID
    full_name: str
    role_key: str
    granted_capabilities: list[str] | None


class EnrollIn(BaseModel):
    """Give the student's id, or their account email in this institution."""

    student_id: uuid.UUID | None = None
    email: EmailStr | None = None

    @model_validator(mode="after")
    def _one(self) -> EnrollIn:
        if (self.student_id is None) == (self.email is None):
            raise ValueError("Give either the student's id or their email address.")
        return self


class StaffIn(BaseModel):
    """Give the staff member's id, or their account email in this institution."""

    user_id: uuid.UUID | None = None
    email: EmailStr | None = None
    role_key: Literal["instructor", "teaching_assistant"]
    granted_capabilities: list[str] | None = None

    @model_validator(mode="after")
    def _one(self) -> StaffIn:
        if (self.user_id is None) == (self.email is None):
            raise ValueError("Give either the user's id or their email address.")
        return self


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


class CohortHeatmap(BaseModel):
    suppressed: bool
    cohort_size: int
    min_cohort_size: int
    weeks: list[dict[str, Any]]
    reason: str | None = None
    thresholds: dict[str, float] | None = None
    timezone: str | None = None


# ==================================================================================================
# F5 / FR-05 — Assessment and Deadline Creation
# ==================================================================================================


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
# Feature F9 / FR-09 — Project Milestones (Owner: Member 2)
# Feature F10 / FR-10 — Task Effort Estimation (Owner: Member 3)
# API schemas (views) for assessments, late policies, submissions, milestones.
AssessmentsKind = Literal["assignment", "quiz", "lab", "project", "presentation", "exam"]


class AssessmentIn(AwareModel):
    section_id: uuid.UUID
    kind: AssessmentsKind
    title: str = Field(min_length=1, max_length=200)
    description: str = Field("", max_length=20000)
    release_at: datetime | None = None
    due_at: datetime
    weight: float = Field(0, ge=0, le=100)
    max_marks: float = Field(100, gt=0, le=10000)
    submission_type: Literal["file", "text", "in_person", "none"] = "file"
    estimated_effort_hours: float = Field(0, ge=0, le=500)
    difficulty: int | None = Field(None, ge=1, le=5)
    audience: Literal["section", "group"] = "section"
    late_policy: LatePolicyIn | None = None

    @model_validator(mode="after")
    def _order(self) -> AssessmentIn:
        if self.release_at and self.release_at >= self.due_at:
            raise ValueError("The release date must be before the due date.")
        return self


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
    late_policy: LatePolicyIn | None = None
    confirm_reschedule: bool = False
    confirm_warnings: bool = False


class AssessmentsPublishIn(AwareModel):
    publish_at: datetime | None = None
    confirm_warnings: bool = False


class WarningsOut(BaseModel):
    warnings: list[dict[str, Any]]
    suggestions: list[dict[str, Any]]


class WaiveIn(BaseModel):
    reason: str = Field(min_length=5, max_length=500)


class UIAssessmentIn(UIModel):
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
# F6 / FR-06 — Unified Deadline Calendar
# ==================================================================================================


class CalendarEvent(BaseModel):
    id: str
    source: Literal["assessment", "milestone", "study_block", "card", "class"]
    title: str
    course_code: str | None
    kind: str
    start: datetime
    end: datetime | None
    status: str | None
    priority: Literal["high", "normal"]
    section_id: uuid.UUID | None = None


# ==================================================================================================
# F7 / FR-07 — Deadline Extension Workflow
# ==================================================================================================


class ExtensionReviewIn(BaseModel):
    """F7 — an advisor / help-desk review on an extension request."""

    recommendation: Literal["support", "oppose", "info"]
    comment: str = Field(min_length=5, max_length=2000)


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
# API schemas (views) for extension requests.
class ExtensionRequestIn(AwareModel):
    assessment_id: uuid.UUID
    reason: str = Field(min_length=10, max_length=4000)
    requested_due_at: datetime
    file_ids: list[uuid.UUID] = Field(default_factory=list, max_length=5)


class DecisionIn(AwareModel):
    action: Literal["approve", "reject", "counter"]
    comment: str = Field(min_length=5, max_length=2000)
    counter_due_at: datetime | None = None

    @model_validator(mode="after")
    def _counter(self) -> DecisionIn:
        if self.action == "counter" and self.counter_due_at is None:
            raise ValueError("Choose the date you're offering instead.")
        return self


class CounterResponseIn(AwareModel):
    accept: bool
    comment: str = Field("", max_length=2000)


class ExtensionsCommentIn(AwareModel):
    comment: str = Field(min_length=5, max_length=2000)


class EventOut(AwareModel):
    actor_role: str
    action: str
    comment: str
    due_at: datetime | None
    at: datetime


class ExtensionOut(AwareModel):
    id: uuid.UUID
    assessment_id: uuid.UUID
    assessment_title: str
    course_code: str
    student_id: uuid.UUID
    student_name: str
    reason: str
    original_due_at: datetime
    requested_due_at: datetime
    counter_due_at: datetime | None
    approved_due_at: datetime | None
    status: str
    status_label: str
    requires_coordinator: bool
    disputed: bool
    file_ids: list[str]
    created_at: datetime
    decided_at: datetime | None
    events: list[EventOut]


class UIExtensionIn(UIModel):
    assignment_id: uuid.UUID
    requested_deadline: datetime
    reason: str = Field(min_length=1, max_length=5000)
    file_ids: list[uuid.UUID] = Field(default_factory=list, max_length=5)


class UIExtensionReviewIn(UIModel):
    decision: Literal["approved", "rejected", "counter_offered"]
    comment: str = Field("", max_length=5000)
    approved_deadline: datetime | None = None


# ==================================================================================================
# F8 / FR-08 — Late Submission Policies
# ==================================================================================================


class SubmissionIn(BaseModel):
    body: str = Field("", max_length=50000)
    file_id: uuid.UUID | None = None


class SubmissionOut(BaseModel):
    id: uuid.UUID
    assessment_id: uuid.UUID
    student_id: uuid.UUID
    student_name: str | None = None
    submitted_at: datetime
    effective_due_at: datetime
    is_late: bool
    late_days: int
    penalty_percent: float
    raw_score: float | None
    adjusted_score: float | None
    waived: bool
    waiver_reason: str | None
    actual_effort_hours: float | None
    graded_at: datetime | None
    feedback: str = ""


class GradeIn(BaseModel):
    raw_score: float = Field(ge=0)
    feedback: str = Field("", max_length=5000)


class UISubmitIn(UIModel):
    note: str = Field("", max_length=20000)
    file_id: uuid.UUID | None = None


class UIGradeIn(UIModel):
    marks: float = Field(ge=0)
    feedback: str = Field("", max_length=20000)


# ==================================================================================================
# F9 / FR-09 — Project Milestones
# ==================================================================================================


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
    warnings: list[str] = []


# ==================================================================================================
# F10 / FR-10 — Task Effort Estimation
# ==================================================================================================


class EffortIn(BaseModel):
    actual_effort_hours: float = Field(ge=0, le=500)


class StudentEstimateIn(BaseModel):
    hours: float = Field(gt=0, le=500)
    note: str = Field("", max_length=300)


class StudentEstimateRow(BaseModel):
    hours: float
    note: str
    at: datetime


class MyEstimateOut(BaseModel):
    """The student's own estimate and its history, next to the instructor's estimate and the time actually
    recorded. Each source is kept separately; nothing here changes the instructor's estimate."""

    assessment_id: uuid.UUID
    current: StudentEstimateRow | None
    history: list[StudentEstimateRow]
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


# Feature F10 / FR-10 — Task Effort Estimation (Owner: Member 3)
# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
# Feature F13 / FR-13 — Deadline Clash and Overload Detection (Owner: Member 3)
# Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)
# API schemas for workload, heatmaps, clashes, deadline swaps and guardian summaries.
class DayLoad(BaseModel):
    date: date
    hours: float
    ratio: float
    level: str


# ==================================================================================================
# F11 / FR-11 — Personal Workload Dashboard
# ==================================================================================================


class AISuggestionOut(BaseModel):
    source: Literal["ai", "rule_based"]
    label: str
    summary: str
    tips: list[str]
    fallback_reason: str | None


class WeekSummary(BaseModel):
    week_start: date
    hours: float
    available_hours: float
    ratio: float
    level: str
    by_course: dict[str, float]
    days: list[DayLoad]
    major_due_count: int
    stacked: bool
    timezone: str


class DashboardItem(BaseModel):
    source: str
    id: str
    title: str
    course_code: str
    kind: str
    weight: float
    due_at: datetime
    effort_hours: float
    submitted: bool
    major: bool


class Action(BaseModel):
    action: str
    why: str


class Dashboard(BaseModel):
    greeting_name: str
    timezone: str
    week: WeekSummary
    next_7_days: list[DashboardItem]
    overdue: list[DashboardItem]
    progress: dict[str, int]
    suggested_actions: list[Action]
    leaderboards_enabled: bool


class GuardianSummary(BaseModel):
    student_id: uuid.UUID
    student_name: str
    fields: list[str]
    deadlines: list[dict[str, Any]] | None = None
    workload_level: str | None = None
    submission_status: dict[str, int] | None = None
    read_only: bool = True


# ==================================================================================================
# F12 / FR-12 — Weekly Workload Heatmap
# ==================================================================================================


class Heatmap(BaseModel):
    weeks: list[WeekSummary]
    timezone: str
    thresholds: dict[str, float]


# ==================================================================================================
# F14 / FR-14 — Smart Study Planner
# ==================================================================================================


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
# API schemas for the study plan and time tracking.
class StudyBlockOut(BaseModel):
    id: uuid.UUID
    assessment_id: uuid.UUID | None
    assessment_title: str | None = None
    start_at: datetime
    end_at: datetime
    status: str
    locked: bool


class MoveBlockIn(AwareModel):
    start_at: datetime
    end_at: datetime


class RegenerateOut(BaseModel):
    plan_id: uuid.UUID | None = None
    created: int
    kept: int
    unscheduled: list[dict[str, Any]]
    notes: list[str]


class StudyPlanOut(BaseModel):
    id: uuid.UUID
    status: str
    horizon_start: datetime
    horizon_end: datetime
    blocks_created: int
    blocks_kept: int
    unscheduled: list[dict[str, Any]]
    notes: list[str]
    created_at: datetime


class UIBlockMoveIn(UIModel):
    date: str = Field(max_length=10)
    start_time: str = Field(max_length=5)
    end_time: str = Field(max_length=5)


# ==================================================================================================
# F15 / FR-15 — Cross-Course Workload Balancing
# ==================================================================================================


class SwapIn(AwareModel):
    assessment_id: uuid.UUID
    proposed_due_at: datetime
    reason: str = Field(min_length=10, max_length=2000)


class SwapDecisionIn(BaseModel):
    accept: bool
    comment: str = Field(min_length=5, max_length=2000)


class SwapOut(BaseModel):
    id: uuid.UUID
    assessment_id: uuid.UUID
    requested_by: uuid.UUID
    proposed_due_at: datetime
    reason: str
    status: str
    decision_comment: str | None


class UISwapReviewIn(UIModel):
    decision: Literal["approved", "rejected"]
    comment: str = Field("", max_length=2000)


# ==================================================================================================
# F16 / FR-16 — Time Tracking per Task
# ==================================================================================================


class TimerStartIn(BaseModel):
    assessment_id: uuid.UUID | None = None
    note: str = Field("", max_length=300)


class ManualEntryIn(AwareModel):
    assessment_id: uuid.UUID | None = None
    started_at: datetime
    ended_at: datetime
    note: str = Field("", max_length=300)


class TimeEntryOut(BaseModel):
    id: uuid.UUID
    assessment_id: uuid.UUID | None
    started_at: datetime
    ended_at: datetime | None
    accumulated_seconds: int
    state: str
    source: str
    note: str
    last_resumed_at: datetime | None


class TimeSummary(BaseModel):
    week_start: date
    total_hours: float
    by_course: dict[str, float]
    by_day: dict[str, float]
    timezone: str


class UITimerIn(UIModel):
    task_id: str = Field("", max_length=64)
    task_title: str = Field("", max_length=200)
    minutes: int = Field(ge=1, le=600)
    mode: Literal["focus", "break"] = "focus"
    date: datetime | None = None  # when it happened (manual entries); defaults to now


# ==================================================================================================
# F17 / FR-17 — Multi-Channel Reminders
# ==================================================================================================


class NotificationOut(BaseModel):
    id: uuid.UUID
    kind: str
    title: str
    body: str
    why: str
    data: dict[str, Any]
    created_at: datetime
    read_at: datetime | None
    deliveries: list[DeliveryOut]


class UnreadOut(BaseModel):
    unread: int


class OutboxItem(BaseModel):
    id: uuid.UUID
    channel: str
    to_address: str
    subject: str
    body: str | None
    status: str
    created_at: datetime
    simulated: bool = True


# ==================================================================================================
# F18 / FR-18 — Escalation Alerts
# ==================================================================================================


class AlertOut(BaseModel):
    id: uuid.UUID
    student_id: uuid.UUID
    student_name: str = ""
    rule_key: str
    level: str
    reasons: list[dict[str, Any]]
    status: str
    created_at: datetime
    why: str = "Rule-based alert for human review. It doesn't make any decision about the student."


# ==================================================================================================
# F19 / FR-19 — Group Project Task Board
# ==================================================================================================


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
# API schemas (views) for boards, cards, announcements, discussions.
# All user text is plain text; clients render it as text, never as HTML.
class BoardIn(BaseModel):
    section_id: uuid.UUID
    assessment_id: uuid.UUID | None = None
    name: str = Field(min_length=1, max_length=120)
    member_ids: list[uuid.UUID] = Field(default_factory=list, max_length=20)
    member_roles: dict[uuid.UUID, str] = Field(default_factory=dict)
    role_requirements: list[str] = Field(default_factory=list, max_length=20)
    columns: list[str] = Field(
        default_factory=lambda: ["To do", "In progress", "Review", "Done"], min_length=1, max_length=10
    )


class ColumnIn(BaseModel):
    id: uuid.UUID | None = None
    name: str = Field(min_length=1, max_length=60)


class ColumnsIn(BaseModel):
    columns: list[ColumnIn] = Field(min_length=1, max_length=10)
    move_cards_to: uuid.UUID | None = None


class ChecklistItem(BaseModel):
    text: str = Field(min_length=1, max_length=200)
    done: bool = False


class CardIn(AwareModel):
    column_id: uuid.UUID
    title: str = Field(min_length=1, max_length=200)
    description: str = Field("", max_length=10000)
    due_at: datetime | None = None
    effort_hours: float = Field(0, ge=0, le=200)
    labels: list[str] = Field(default_factory=list, max_length=10)
    assignee_ids: list[uuid.UUID] = Field(default_factory=list, max_length=20)
    checklist: list[ChecklistItem] = Field(default_factory=list, max_length=50)


class CardPatch(AwareModel):
    title: str | None = Field(None, min_length=1, max_length=200)
    description: str | None = Field(None, max_length=10000)
    due_at: datetime | None = None
    effort_hours: float | None = Field(None, ge=0, le=200)
    labels: list[str] | None = Field(None, max_length=10)
    assignee_ids: list[uuid.UUID] | None = Field(None, max_length=20)
    checklist: list[ChecklistItem] | None = Field(None, max_length=50)
    file_ids: list[uuid.UUID] | None = Field(None, max_length=10)


class MoveIn(BaseModel):
    column_id: uuid.UUID
    position: int = Field(ge=0, le=10000)


class CollaborationCommentIn(BaseModel):
    body: str = Field(min_length=1, max_length=5000)


class CardOut(BaseModel):
    id: uuid.UUID
    column_id: uuid.UUID
    title: str
    description: str
    due_at: datetime | None
    effort_hours: float
    labels: list[str]
    assignee_ids: list[str]
    checklist: list[dict[str, Any]]
    file_ids: list[str]
    position: int


class ColumnOut(BaseModel):
    id: uuid.UUID
    name: str
    position: int
    cards: list[CardOut]


class MemberOut(BaseModel):
    id: uuid.UUID
    full_name: str
    role: str = "Member"


class BoardOut(BaseModel):
    id: uuid.UUID
    section_id: uuid.UUID
    assessment_id: uuid.UUID | None
    name: str
    role_requirements: list[str]
    members: list[MemberOut]
    columns: list[ColumnOut]
    can_manage: bool


class ActivityOut(BaseModel):
    actor_id: uuid.UUID
    action: str
    detail: dict[str, Any]
    at: datetime


class CommentOut(BaseModel):
    id: uuid.UUID
    author_id: uuid.UUID
    body: str
    created_at: datetime


class UIGroupAssignIn(UIModel):
    """How many students per project group (camelCase `groupSize` from the web app)."""

    group_size: int = Field(ge=2, le=10)


class UIGroupMoveIn(UIModel):
    student_id: uuid.UUID
    board_id: uuid.UUID


class UIColumnIn(UIModel):
    column: Literal["todo", "in_progress", "under_review", "completed"]


class UIChecklistItem(UIModel):
    text: str = Field(min_length=1, max_length=200)
    done: bool = False


class UIKanbanIn(UIModel):
    project_id: uuid.UUID
    column: Literal["todo", "in_progress", "under_review", "completed"] = "todo"
    title: str = Field(min_length=1, max_length=200)
    description: str = Field("", max_length=10000)
    assignee_id: uuid.UUID | None = None
    due_date: datetime | None = None
    estimated_hours: float = Field(0, ge=0, le=200)
    priority: Literal["critical", "high", "medium", "low"] = "medium"
    labels: list[str] = Field(default_factory=list, max_length=10)
    checklist: list[UIChecklistItem] = Field(default_factory=list, max_length=50)


class UIKanbanPatch(UIModel):
    title: str | None = Field(None, min_length=1, max_length=200)
    description: str | None = Field(None, max_length=10000)
    assignee_id: uuid.UUID | None = None
    due_date: datetime | None = None
    estimated_hours: float | None = Field(None, ge=0, le=200)
    priority: Literal["critical", "high", "medium", "low"] | None = None
    labels: list[str] | None = Field(None, max_length=10)
    checklist: list[UIChecklistItem] | None = Field(None, max_length=50)
    column: Literal["todo", "in_progress", "under_review", "completed"] | None = None
    comment: str | None = Field(None, max_length=5000)


class UIProjectRolesIn(UIModel):
    role_requirements: list[str] = Field(default_factory=list, max_length=20)
    member_roles: dict[uuid.UUID, str] = Field(default_factory=dict)


# ==================================================================================================
# F20 / FR-20 — Announcements and Discussion Threads
# ==================================================================================================


class AnnouncementIn(AwareModel):
    scope_type: Literal["section", "course", "program"]
    scope_id: uuid.UUID
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=20000)
    pinned: bool = False
    publish_at: datetime | None = None


class AnnouncementOut(BaseModel):
    id: uuid.UUID
    scope_type: str
    scope_id: uuid.UUID
    title: str
    body: str
    pinned: bool
    publish_at: datetime
    author_id: uuid.UUID
    scheduled: bool


class ThreadIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=20000)


class PostIn(BaseModel):
    body: str = Field(min_length=1, max_length=20000)
    parent_id: uuid.UUID | None = None
    file_ids: list[uuid.UUID] = Field(default_factory=list, max_length=5)


class PostOut(BaseModel):
    id: uuid.UUID
    parent_id: uuid.UUID | None
    author_id: uuid.UUID
    author_name: str
    body: str
    hidden: bool
    hidden_reason: str | None
    accepted: bool
    created_at: datetime


class ThreadOut(BaseModel):
    id: uuid.UUID
    assessment_id: uuid.UUID
    author_id: uuid.UUID
    title: str
    body: str
    accepted_post_id: uuid.UUID | None
    created_at: datetime
    posts: list[PostOut] = []


class HideIn(BaseModel):
    reason: str = Field(min_length=5, max_length=300)


class AcceptIn(BaseModel):
    post_id: uuid.UUID


class UIDiscussionIn(UIModel):
    assignment_id: uuid.UUID
    title: str = Field(min_length=3, max_length=200)
    body: str = Field(min_length=1, max_length=20000)
    tags: list[str] = Field(default_factory=list, max_length=5)


class UITextIn(UIModel):
    text: str = Field(min_length=1, max_length=20000)


class UIAcceptIn(UIModel):
    reply_id: uuid.UUID


class UIAnnouncementIn(UIModel):
    course_id: uuid.UUID
    title: str = Field(min_length=3, max_length=200)
    body: str = Field(min_length=1, max_length=20000)
    pinned: bool = False
    publish_at: datetime | None = None


class UIConversationIn(UIModel):
    recipient_ids: list[uuid.UUID] = Field(min_length=1, max_length=20)
    subject: str = Field("", max_length=200)
    body: str = Field(min_length=1, max_length=5000)


class UIMessageIn(UIModel):
    body: str = Field(min_length=1, max_length=5000)


# ==================================================================================================
# F21 / FR-21 — Submission and Progress Analytics
# ==================================================================================================


# Feature F21 / FR-21 — Submission and Progress Analytics (Owner: Member 4)
# Feature F22 / FR-22 — At-Risk Student Early Warning (Owner: Member 4)
# Feature F23 / FR-23 — Report Export (Owner: Member 4)
# API schemas (views) for the analytics domain.
ReportKind = Literal[
    "workload",
    "deadlines",
    "extension_history",
    "late_submissions",
    "risk_list",
    "department_workload",
    "student_progress",  # F23: one student's progress (advisor / guardian / staff in scope)
]


# ==================================================================================================
# F23 / FR-23 — Report Export
# ==================================================================================================


class ReportIn(BaseModel):
    kind: ReportKind
    file_format: Literal["xlsx", "pdf"]
    date_from: date
    date_to: date
    term_id: uuid.UUID | None = None
    department_id: uuid.UUID | None = None
    course_id: uuid.UUID | None = None
    section_id: uuid.UUID | None = None
    cohort_id: uuid.UUID | None = None
    assessment_type: str | None = None
    student_id: uuid.UUID | None = None  # F23: required for kind "student_progress"


class ReportOut(BaseModel):
    id: uuid.UUID
    kind: str
    file_format: str
    status: str
    row_count: int | None
    error: str | None
    created_at: datetime
    finished_at: datetime | None
    filters: dict[str, Any]


class ScheduleIn(BaseModel):
    kind: ReportKind
    file_format: Literal["xlsx", "pdf"]
    frequency: Literal["daily", "weekly"]
    days: int = 28
    department_id: uuid.UUID | None = None
    course_id: uuid.UUID | None = None
    section_id: uuid.UUID | None = None


class ScheduleOut(BaseModel):
    id: uuid.UUID
    kind: str
    file_format: str
    frequency: str
    active: bool
    filters: dict[str, Any]


# ==================================================================================================
# F24 / FR-24 — Calendar Synchronization
# ==================================================================================================


class IntegrationStatus(BaseModel):
    key: str
    label: str
    status: str  # simulated | not_configured | unverified | disabled
    note: str


# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
# API schemas (views) for the integrations domain.
class FileOut(BaseModel):
    id: uuid.UUID
    original_name: str
    content_type: str
    size_bytes: int
    sha256: str


class ConnectIn(BaseModel):
    provider: Literal["google", "microsoft"]
    authorization_code: str = Field(min_length=1, max_length=2000)
    state: str | None = Field(default=None, max_length=4000)  # live providers: returned by the consent screen


class CalendarProviderOut(BaseModel):
    id: str
    name: str
    mode: Literal["live", "simulated"]


class ConnectionOut(BaseModel):
    id: uuid.UUID
    provider: str
    status: str
    simulated: bool
    last_sync_at: datetime | None
    last_error: str | None


# ==================================================================================================
# F25 / FR-25 — Audit Logs and System Configuration
# ==================================================================================================


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
# API schemas (views) for the admin domain.
class SettingOut(BaseModel):
    key: str
    value: Any
    default: Any
    description: str
    overridden: bool


class SettingIn(BaseModel):
    value: Any


class JobRunOut(BaseModel):
    id: uuid.UUID
    job_name: str
    run_key: str
    status: str
    started_at: datetime
    finished_at: datetime | None
    detail: dict[str, Any]
    error: str | None


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
# API schemas (views) for the audit domain.
class AuditOut(BaseModel):
    id: uuid.UUID
    at: datetime
    action: str
    category: str
    target_type: str | None
    target_id: str | None
    summary: str
    actor_id: uuid.UUID | None = None
    ip: str | None = None
    request_id: str | None = None
    meta: dict[str, Any] | None = None


class UIValueIn(UIModel):
    value: str = Field(max_length=40)


class UITemplateIn(UIModel):
    """Institution wording for one notification template; omitted fields keep their current text."""

    title: str | None = Field(None, max_length=200)
    body: str | None = Field(None, max_length=2000)
    why: str | None = Field(None, max_length=300)


# ==================================================================================================
# EXTRA FEATURES — implemented in the code but outside the agreed F1–F25 list
# ==================================================================================================


# ==================================================================================================
# F26 / FR-26 — Role Dashboards   [extra feature, outside F1–F25]
# ==================================================================================================


# Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
# API schemas for role dashboards.
#
# Dashboard payloads are composed panels (KPIs, chart series, tables). Each
# panel's fields are documented in docs/api.md; the envelope is typed here.
DashboardKey = Literal[
    "student",
    "instructor",
    "teaching_assistant",
    "coordinator",
    "department_head",
    "advisor",
    "parent",
    "registrar",
    "admin",
    "support",
]


class DashboardOut(BaseModel):
    role: DashboardKey
    generated_at: str
    data: dict[str, Any]


class AvailableOut(BaseModel):
    roles: list[DashboardKey]
    default: DashboardKey | None


# ==================================================================================================
# F27 / FR-27 — Exam Timetable   [extra feature, outside F1–F25]
# ==================================================================================================


# Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]
# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
# API schemas for exam scheduling, clash detection and timetable publication.
class ExamSessionIn(AwareModel):
    starts_at: datetime
    duration_minutes: int = Field(120, ge=15, le=600)
    room: str = Field("", max_length=60)


class ExamRow(BaseModel):
    assessment_id: uuid.UUID
    title: str
    course_code: str
    section_code: str
    students: int
    due_at: datetime
    session_id: uuid.UUID | None
    starts_at: datetime | None
    ends_at: datetime | None
    room: str | None
    clash_count: int = 0


class ExamClash(BaseModel):
    severity: Literal["overlap", "same_day"]
    a_assessment_id: uuid.UUID
    a_title: str
    a_course: str
    b_assessment_id: uuid.UUID
    b_title: str
    b_course: str
    shared_students: int
    a_starts_at: datetime
    b_starts_at: datetime


class ExamOverview(BaseModel):
    term_id: uuid.UUID
    term_name: str
    timezone: str
    published_at: datetime | None
    exams: list[ExamRow]
    scheduled: int
    unscheduled: int
    clashes: list[ExamClash]
    overlap_clashes: int
    same_day_clashes: int


class ExamsPublishIn(BaseModel):
    confirm_clashes: bool = False


class PublishOut(BaseModel):
    published_at: datetime
    notified_students: int


class MyExam(BaseModel):
    assessment_id: uuid.UUID
    title: str
    course_code: str
    starts_at: datetime
    ends_at: datetime
    room: str


class UIExamIn(UIModel):
    assessment_id: uuid.UUID | None = None
    course_code: str = Field("", max_length=20)
    date: str = Field(max_length=10)
    start_time: str = Field(max_length=5)
    duration_minutes: int = Field(120, ge=15, le=480)
    room: str = Field(min_length=1, max_length=60)
    seats: int | None = Field(None, ge=1, le=5000)
    invigilators: list[str] = Field(default_factory=list, max_length=10)


class UIConfirmIn(UIModel):
    confirm: bool = False


# ==================================================================================================
# F28 / FR-28 — Support Tickets   [extra feature, outside F1–F25]
# ==================================================================================================


class TriageOut(BaseModel):
    category: str
    category_confidence: float | None
    priority: str
    priority_confidence: float | None
    method: Literal["ml", "rule_fallback"]
    disclaimer: str


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
# API schemas for support tickets.
Category = Literal["account", "access", "extension_dispute", "deadline", "technical", "other"]


Priority = Literal["low", "normal", "high", "urgent"]


Status = Literal["open", "in_progress", "waiting", "resolved", "closed"]


class TicketIn(BaseModel):
    subject: str = Field(min_length=5, max_length=200)
    description: str = Field(min_length=10, max_length=5000)
    category: Category = "other"
    priority: Priority = "normal"
    extension_id: uuid.UUID | None = None


class TicketPatch(BaseModel):
    expected_version: int
    status: Status | None = None
    priority: Priority | None = None
    assignee_id: uuid.UUID | None = None
    unassign: bool = False


class SupportCommentIn(BaseModel):
    body: str = Field(min_length=2, max_length=5000)
    internal: bool = False


class TicketEventOut(BaseModel):
    id: uuid.UUID
    kind: str
    body: str
    from_value: str | None
    to_value: str | None
    internal: bool
    actor_id: uuid.UUID | None
    actor_name: str | None = None
    created_at: datetime


class TicketOut(BaseModel):
    id: uuid.UUID
    subject: str
    description: str
    category: str
    priority: str
    status: str
    requester_id: uuid.UUID
    requester_name: str | None = None
    assignee_id: uuid.UUID | None
    assignee_name: str | None = None
    extension_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime
    resolved_at: datetime | None
    version: int
    events: list[TicketEventOut] = []


class TicketStats(BaseModel):
    open: int
    in_progress: int
    waiting: int
    resolved_7d: int
    unassigned: int
    by_category: dict[str, int]
    median_resolution_hours: float | None


class UITicketIn(UIModel):
    subject: str = Field(min_length=5, max_length=200)
    description: str = Field(min_length=10, max_length=5000)
    category: str = Field("general", max_length=30)
    priority: str = Field("medium", max_length=10)


class UITicketReplyIn(UIModel):
    text: str = Field(min_length=1, max_length=5000)
    internal: bool = False


class UITicketStatusIn(UIModel):
    status: Literal["open", "pending", "resolved", "escalated"]


# ==================================================================================================
# F29 / FR-29 — Advising and Interventions   [extra feature, outside F1–F25]
# ==================================================================================================


# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
# Feature F22 / FR-22 — At-Risk Student Early Warning (Owner: Member 4)
# API schemas for advising: assigned-student detail and interventions.
AdvisingKind = Literal["meeting", "email", "call", "referral", "study_plan", "other"]


Outcome = Literal["pending", "improved", "no_change", "referred", "closed"]


class InterventionIn(BaseModel):
    kind: AdvisingKind
    summary: str = Field(min_length=5, max_length=300)
    notes: str = Field("", max_length=5000)
    follow_up_on: date | None = None


class InterventionPatch(BaseModel):
    outcome: Outcome | None = None
    notes: str | None = Field(None, max_length=5000)
    follow_up_on: date | None = None


class InterventionOut(BaseModel):
    id: uuid.UUID
    student_id: uuid.UUID
    student_name: str | None = None
    advisor_id: uuid.UUID | None
    advisor_name: str | None = None
    kind: str
    summary: str
    notes: str
    outcome: str
    follow_up_on: date | None
    risk_level_at_time: str | None
    created_at: datetime


class MissedItem(BaseModel):
    assessment_id: uuid.UUID
    title: str
    course_code: str
    effective_due_at: datetime


class WeekPoint(BaseModel):
    week_start: date
    hours: float | None
    level: str


class StudentDetail(BaseModel):
    student_id: uuid.UUID
    full_name: str
    email: str
    visibility: Literal["aggregate", "detail"]
    rule_risk: dict[str, Any]
    ml_risk: dict[str, Any] | None
    missed_count: int
    missed: list[MissedItem]
    workload_trend: list[WeekPoint]
    courses: list[dict[str, Any]]
    interventions: list[InterventionOut]
    note: str


class AdvisorAssignIn(BaseModel):
    advisor_id: uuid.UUID
    student_id: uuid.UUID


class UIInterventionIn(UIModel):
    kind: str = Field(max_length=20)
    summary: str = Field(min_length=5, max_length=300)
    notes: str = Field("", max_length=5000)
    follow_up_on: date | None = None


# ==================================================================================================
# F30 / FR-30 — Global Search   [extra feature, outside F1–F25]
# ==================================================================================================


# Feature F30 / FR-30 — Global Search [extra feature, no owner in the team table]
# API schemas for global search.
class SearchHit(BaseModel):
    type: str  # course | assessment | user | ticket
    id: uuid.UUID
    title: str
    subtitle: str = ""
    at: datetime | None = None


class SearchOut(BaseModel):
    query: str
    hits: list[SearchHit]


# ==================================================================================================
# F31 / FR-31 — Self Sign-up   [extra feature, outside F1–F25]
# ==================================================================================================


class _SignupProfileIn(BaseModel):
    """Fields shared by password sign-up and Google/Apple sign-up."""

    account_type: Literal["student", "parent", "staff"]
    full_name: str = Field(min_length=2, max_length=200)
    timezone: str = Field(default="UTC", max_length=64)
    institution_id: uuid.UUID | None = None  # students
    registration_key: str | None = Field(default=None, max_length=64)  # staff
    role_key: str | None = Field(default=None, max_length=60)  # staff role encoded by the registration key
    guardian_code: str | None = Field(default=None, max_length=32)  # parents/guardians

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v: str) -> str:
        return _check_zone(v)


class SignupIn(_SignupProfileIn):
    email: EmailStr
    password: str = Field(min_length=12, max_length=256)


class SsoSignupIn(_SignupProfileIn):
    """Finish signing up after Google or Apple verified the identity. No email or password: the email
    comes from the provider (inside `signup_token`)."""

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


class GuardianLinkIn(BaseModel):
    guardian_id: uuid.UUID
    student_id: uuid.UUID
    permitted_fields: list[str] = ["deadlines", "workload_level"]
    notify: bool = False


class GuardianLinkOut(BaseModel):
    id: uuid.UUID
    guardian_id: uuid.UUID
    guardian_name: str
    student_id: uuid.UUID
    student_name: str
    status: str
    student_consented_at: datetime | None
    verified_at: datetime | None
    permitted_fields: list[str]
    notify: bool


class RegistrationKeyIn(BaseModel):
    role_key: str = Field(max_length=60)
    scope_type: Literal["institution", "department", "program", "section"] = "institution"
    scope_id: uuid.UUID | None = None
    label: str = Field(default="", max_length=200)
    max_uses: int = Field(default=1, ge=1, le=500)
    expires_in_days: int = Field(default=7, ge=1, le=90)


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
    revoked_at: datetime | None
    created_at: datetime
    status: str


class RegistrationKeyCreatedOut(RegistrationKeyOut):
    key: str  # shown once


class GuardianInviteIn(BaseModel):
    permitted_fields: list[str] = Field(min_length=1, max_length=10)
    notify: bool = False


class GuardianInviteOut(BaseModel):
    id: uuid.UUID
    code_hint: str
    permitted_fields: list[str]
    notify: bool
    expires_at: datetime
    used_at: datetime | None
    revoked_at: datetime | None
    status: str


class GuardianInviteCreatedOut(GuardianInviteOut):
    code: str  # shown once


class RedeemCodeIn(BaseModel):
    code: str = Field(min_length=6, max_length=32)


class UIRegKeyIn(UIModel):
    role: str = Field(min_length=2, max_length=40)
    note: str = Field("", max_length=120)
    max_uses: int = Field(1, ge=1, le=500)
    expires_in_days: int = Field(14, ge=1, le=90)


class UIFamilyInviteIn(UIModel):
    guardian_email: str = Field("", max_length=320)
    relation: str = Field("", max_length=40)
    permitted_fields: list[str] | None = None


# ==================================================================================================
# ML — Machine-Learning Models ML01–ML09   [extra feature, outside F1–F25]
# ==================================================================================================


class ChatMessageIn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=2000)


class ModelChatIn(BaseModel):
    """A conversation with one role's prediction model; the last message is the new question."""

    messages: list[ChatMessageIn] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def _ends_with_question(self) -> ModelChatIn:
        if self.messages[-1].role != "user":
            raise ValueError("The last message must be the user's question.")
        if not self.messages[-1].content.strip():
            raise ValueError("Ask a question first.")
        return self


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
# API schemas for the ML subsystem.
Task = Literal[
    "risk",
    "effort",
    "forecast",
    "estimation",
    "triage",
    "grading",
    "extension_demand",
    "week_pressure",
    "exam_slot",
    "login_anomaly",
]


class ModelVersionOut(BaseModel):
    id: uuid.UUID
    task: str
    version: int
    algorithm: str
    status: str
    data_label: str
    metrics: dict[str, Any]
    cv: dict[str, Any]
    params: dict[str, Any]
    importances: dict[str, float]
    feature_names: list[str]
    training_rows: int
    test_rows: int
    artifact_sha256: str
    created_at: datetime
    activated_at: datetime | None
    notes: str


class TrainIn(BaseModel):
    task: Task
    rows: int = Field(3000, ge=300, le=50_000)
    seed: int = Field(7, ge=0, le=2**31 - 1)
    fast: bool = False


class TrainOut(BaseModel):
    job_id: str
    status: Literal["queued", "completed"]
    version_id: uuid.UUID | None = None


class ActivateIn(BaseModel):
    acknowledge_synthetic: bool = False


class MonitoringRow(BaseModel):
    task: str
    active: ModelVersionOut | None
    predictions_7d: int
    fallback_share_7d: float | None
    drift: dict[str, Any] | None
    candidates: int


class PredictionOut(BaseModel):
    id: uuid.UUID
    task: str
    method: str
    model_version_id: uuid.UUID | None
    subject_type: str
    subject_id: uuid.UUID
    output: dict[str, Any]
    explanation: list[dict[str, Any]]
    created_at: datetime


class RiskOut(BaseModel):
    level: Literal["low", "medium", "high"]
    probabilities: dict[str, float] | None
    method: str
    model: dict[str, Any] | None
    explanation: list[dict[str, Any]]
    features: dict[str, Any]
    rule_based: dict[str, Any]
    disclaimer: str


class EffortOut(BaseModel):
    hours: float
    range: list[float] | None
    instructor_estimate: float
    method: str
    model: dict[str, Any] | None
    basis: str
    explanation: list[dict[str, Any]]
    disclaimer: str


class ForecastDay(BaseModel):
    date: date
    hours: float


class ForecastWeek(BaseModel):
    week_start: date
    predicted_hours: float
    scheduled_hours: float
    available_hours: float
    overload_probability: float | None
    level: str
    high_pressure: bool
    daily: list[ForecastDay]


class ForecastOut(BaseModel):
    student_id: uuid.UUID
    method: str
    model: dict[str, Any] | None
    weeks: list[ForecastWeek]
    high_pressure_weeks: list[date]
    disclaimer: str


class EstimationOut(BaseModel):
    groups: list[dict[str, Any]]
    overall: dict[str, Any] | None
    min_group_size: int
    calibration: dict[str, Any] | None


class InsightItem(BaseModel):
    label: str
    value: str
    detail: str | None = None
    level: str | None = None
    probability: float | None = None
    link: str | None = None


class PersonalModelOut(BaseModel):
    kind: str
    version: int
    status: str
    n_obs: int
    params: dict[str, Any]
    metrics: dict[str, Any]
    trained_at: datetime
    note: str


class InsightOut(BaseModel):
    role: str
    title: str
    summary: str
    method: Literal["ml", "rule_fallback", "personal", "mixed"]
    model: dict[str, Any] | None
    personal: PersonalModelOut | None
    items: list[InsightItem]
    disclaimer: str
    generated_at: datetime
