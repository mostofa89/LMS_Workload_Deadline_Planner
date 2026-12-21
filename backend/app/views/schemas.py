"""Request and response schemas (Pydantic v2), one section per feature.

Two wire styles exist because the frontend uses both: core routes take snake_case bodies; screen routes under
/app take camelCase bodies (`UIModel` accepts either). Screen responses are plain dicts shaped like the frontend
types in frontend/src/types/index.ts.
"""

from __future__ import annotations

import re
import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator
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


class AwareModel(BaseModel):
    """Rejects naive datetimes: every deadline must carry a time-zone offset."""

    @field_validator("*", mode="after")
    @classmethod
    def _aware(cls, value: object) -> object:
        if isinstance(value, datetime) and value.tzinfo is None:
            raise ValueError("Include a time zone offset, for example 2026-11-20T23:59:00+06:00.")
        return value


class UIAwareModel(UIModel, AwareModel):
    pass


class ReasonIn(BaseModel):
    reason: str = Field(min_length=5, max_length=500)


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


class PasskeyOptionsOut(BaseModel):
    """WebAuthn options for navigator.credentials.create/get, plus the single-use challenge to send back."""

    challenge_id: uuid.UUID
    options: dict[str, Any]


class PasskeyRegisterOptionsIn(BaseModel):
    password: str | None = Field(None, max_length=256)


class PasskeyRegisterIn(BaseModel):
    challenge_id: uuid.UUID
    credential: dict[str, Any]
    name: str = Field("", max_length=80)


class PasskeyLoginIn(BaseModel):
    challenge_id: uuid.UUID
    credential: dict[str, Any]


class PasskeyOut(BaseModel):
    id: uuid.UUID
    name: str
    created_at: datetime
    last_used_at: datetime | None
    backed_up: bool
    transports: list[str]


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


# ============================================================
# FEATURE 04: COURSE AND SECTION MANAGEMENT SCHEMAS
# ============================================================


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


class LessonIn(UIModel):
    done: bool = True


# ============================================================
# FEATURE 05: ASSESSMENT AND DEADLINE CREATION SCHEMAS
# ============================================================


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
    weight: float
    max_marks: float
    estimated_effort_hours: float
    difficulty: int | None
    state: str
    publish_at: datetime | None
    version: int
    late_policy: LatePolicyIn | None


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


# ============================================================
# FEATURE 07: DEADLINE EXTENSION WORKFLOW SCHEMAS
# ============================================================


class ExtensionIn(UIAwareModel):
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


# ============================================================
# FEATURE 08: LATE SUBMISSION POLICIES SCHEMAS
# ============================================================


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


# ============================================================
# FEATURE 09: PROJECT MILESTONES SCHEMAS
# ============================================================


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


# ============================================================
# FEATURE 10: TASK EFFORT ESTIMATION SCHEMAS
# ============================================================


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


# ============================================================
# FEATURE 14: SMART STUDY PLANNER SCHEMAS
# ============================================================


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


# ============================================================
# FEATURE 15: CROSS-COURSE WORKLOAD BALANCING SCHEMAS
# ============================================================


class SwapReviewIn(UIModel):
    decision: Literal["approved", "rejected"]
    comment: str = Field("", max_length=2000)


# ============================================================
# FEATURE 16: TIME TRACKING PER TASK SCHEMAS
# ============================================================


class TimerIn(UIAwareModel):
    task_id: str = Field("", max_length=64)
    task_title: str = Field("", max_length=200)
    minutes: int = Field(ge=1, le=600)
    mode: Literal["focus", "break"] = "focus"
    date: datetime | None = None


# ============================================================
# FEATURE 17: MULTI-CHANNEL REMINDERS SCHEMAS
# ============================================================


class TemplateIn(BaseModel):
    title: str | None = Field(None, max_length=200)
    body: str | None = Field(None, max_length=2000)
    why: str | None = Field(None, max_length=300)


# ============================================================
# FEATURE 18: ESCALATION ALERTS SCHEMAS
# ============================================================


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


# ============================================================
# FEATURE 19: GROUP PROJECT TASK BOARD SCHEMAS
# ============================================================

KanbanColumn = Literal["todo", "in_progress", "under_review", "completed"]
Priority = Literal["critical", "high", "medium", "low"]


class ChecklistItem(UIModel):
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
    checklist: list[ChecklistItem] = Field(default_factory=list, max_length=50)


class CardPatch(UIAwareModel):
    title: str | None = Field(None, min_length=1, max_length=200)
    description: str | None = Field(None, max_length=10000)
    assignee_id: uuid.UUID | None = None
    due_date: datetime | None = None
    estimated_hours: float | None = Field(None, ge=0, le=200)
    priority: Priority | None = None
    labels: list[str] | None = Field(None, max_length=10)
    checklist: list[ChecklistItem] | None = Field(None, max_length=50)
    column: KanbanColumn | None = None
    comment: str | None = Field(None, max_length=5000)


class ColumnIn(UIModel):
    column: KanbanColumn


class ProjectRolesIn(UIModel):
    role_requirements: list[str] = Field(default_factory=list, max_length=20)
    member_roles: dict[uuid.UUID, str] = Field(default_factory=dict)


class GroupAssignIn(UIModel):
    group_size: int = Field(ge=2, le=10)


class GroupMoveIn(UIModel):
    student_id: uuid.UUID
    board_id: uuid.UUID


# ============================================================
# FEATURE 20: ANNOUNCEMENTS AND DISCUSSION THREADS SCHEMAS
# ============================================================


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


class ConversationIn(UIModel):
    recipient_ids: list[uuid.UUID] = Field(min_length=1, max_length=20)
    subject: str = Field("", max_length=200)
    body: str = Field(min_length=1, max_length=5000)


class MessageIn(UIModel):
    body: str = Field(min_length=1, max_length=5000)


# ============================================================
# FEATURE 23: REPORT EXPORT SCHEMAS
# ============================================================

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


# ============================================================
# FEATURE 24: CALENDAR SYNCHRONIZATION SCHEMAS
# ============================================================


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


# ============================================================
# FEATURE 25: AUDIT LOGS AND SYSTEM CONFIGURATION SCHEMAS
# ============================================================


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


# ============================================================
# FEATURE 27: EXAM TIMETABLE SCHEMAS
# ============================================================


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


# ============================================================
# FEATURE 28: SUPPORT TICKETS SCHEMAS
# ============================================================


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


# ============================================================
# FEATURE 29: ADVISING AND INTERVENTIONS SCHEMAS
# ============================================================


class InterventionIn(UIModel):
    kind: Literal["meeting", "email", "call", "referral", "study_plan", "other"]
    summary: str = Field(min_length=5, max_length=300)
    notes: str = Field("", max_length=5000)
    follow_up_on: date | None = None


# ============================================================
# FEATURE 32: MACHINE-LEARNING MODELS SCHEMAS
# ============================================================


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
