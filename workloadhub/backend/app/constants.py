"""Shared constants, grouped by feature: limits, role and status vocabularies, the institution-settings
registry, metric definitions and notification templates. Data only - no behaviour."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any, Literal

from pydantic import BaseModel, Field, TypeAdapter

# ============================================================
# COMMON
# ============================================================

WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
AVATAR_COLORS = ["#6366f1", "#0ea5e9", "#10b981", "#f59e0b", "#ef4444", "#8b5cf6", "#14b8a6", "#ec4899"]
AUDIT_CATEGORIES = frozenset({"security", "access", "academic", "config", "export", "read"})
MAX_IMPORT_ROWS = 5000

# ============================================================
# FEATURE 01: USER AUTHENTICATION
# ============================================================

OAUTH_STATE_MINUTES = 10
SSO_SIGNUP_MINUTES = 20
OTP_EXPIRY_MINUTES = 10
OTP_MAX_ATTEMPTS = 5
VERIFY_CODE_MAX_ATTEMPTS = 5
RECOVERY_CODE_COUNT = 10
RECOVERY_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

REFRESH_COOKIE = "lms_refresh"
CSRF_COOKIE = "lms_csrf"
OAUTH_SSO_COOKIE = "lms_oauth_sso"
OAUTH_CALENDAR_COOKIE = "lms_oauth_cal"

DEMO_INSTITUTION_SLUG = "demo-university"
DEMO_PERSONAS = {
    "student": "amara.chen@demo.example.edu",
    "instructor": "e.whitfield@demo.example.edu",
    "teaching_assistant": "priya.nair@demo.example.edu",
    "coordinator": "m.oyelaran@demo.example.edu",
    "department_head": "i.halvorsen@demo.example.edu",
    "advisor": "s.delgado@demo.example.edu",
    "parent": "wei.chen@demo.example.edu",
    "registrar": "h.kimani@demo.example.edu",
    "admin": "n.rahman@demo.example.edu",
    "superadmin": "super@demo.example.edu",
    "support": "t.lindqvist@demo.example.edu",
}
# Older seeds used these addresses; demo sign-in falls back to them.
DEMO_PERSONA_FALLBACKS = {
    "student": "student1@demo.example.edu",
    "instructor": "instructor1@demo.example.edu",
    "teaching_assistant": "ta@demo.example.edu",
    "coordinator": "coordinator@demo.example.edu",
    "department_head": "head@demo.example.edu",
    "advisor": "advisor@demo.example.edu",
    "parent": "guardian@demo.example.edu",
    "registrar": "registrar@demo.example.edu",
    "admin": "admin@demo.example.edu",
    "support": "helpdesk@demo.example.edu",
}

# ============================================================
# FEATURE 02: ROLE-BASED ACCESS CONTROL
# ============================================================

ADMIN_ROLES = frozenset({"admin", "superadmin"})
PROTECTED_CAPS = frozenset({"self.read"})  # never removable from a built-in role

# ============================================================
# FEATURE 05: ASSESSMENT AND DEADLINE CREATION
# ============================================================

ASSESSMENT_KINDS = ("assignment", "quiz", "exam", "project", "presentation", "lab")
# Backend kind -> the web UI's event/assignment type.
UI_KIND = {"lab": "assignment", "project": "project_milestone"}
UI_KIND_IN = {"project_milestone": "project", "study_session": "assignment"}

# ============================================================
# FEATURE 07: DEADLINE EXTENSION WORKFLOW
# ============================================================
# requested -> (instructor) approved | rejected | countered | pending_coordinator
# pending_coordinator -> (coordinator) approved | rejected | countered
# countered -> (student) approved (accept) | rejected (decline)
# requested | countered | pending_coordinator -> (student) withdrawn

OPEN_EXTENSION_STATES = ("requested", "pending_coordinator", "countered")
MAX_OPEN_EXTENSIONS_PER_USER = 10
EXTENSION_REVIEW_RECOMMENDATIONS = ("support", "oppose", "info")
UI_EXTENSION_STATUS = {"requested": "pending", "pending_coordinator": "pending", "countered": "counter_offered"}
EXTENSION_STATUS_LABEL = {
    "requested": "Extension requested",
    "pending_coordinator": "Waiting for coordinator",
    "countered": "New date offered",
    "approved": "Extension approved",
    "rejected": "Extension not approved",
    "withdrawn": "Request withdrawn",
}

# ============================================================
# FEATURE 08: LATE SUBMISSION POLICIES
# ============================================================


class LatePolicyDefault(BaseModel):
    mode: Literal["no_late", "grace_only", "per_day"] = "per_day"
    grace_minutes: int = Field(15, ge=0, le=1440)
    percent_per_day: float = Field(10, ge=0, le=100)
    max_deduction_percent: float = Field(50, ge=0, le=100)
    hard_cutoff_hours: int | None = Field(120, ge=0)


# ============================================================
# FEATURE 11: PERSONAL WORKLOAD DASHBOARD
# ============================================================


class WorkloadThresholds(BaseModel):
    light_max: float = Field(0.5, gt=0)  # ratio < light_max => light
    moderate_max: float = Field(0.8, gt=0)  # < moderate_max => moderate
    heavy_max: float = Field(1.0, gt=0)  # <= heavy_max => heavy; above => overloaded


# ============================================================
# FEATURE 13: DEADLINE CLASH AND OVERLOAD DETECTION
# ============================================================

GROUP_PROJECT_KINDS = ("project", "presentation")

# ============================================================
# FEATURE 17: MULTI-CHANNEL REMINDERS
# ============================================================

MANDATORY_NOTIFICATION_KINDS = frozenset({"security"})
TERMINAL_DELIVERY_STATES = frozenset({"sent", "delivered", "failed", "simulated", "skipped"})
TEMPLATE_FIELDS = ("title", "body", "why")
TEMPLATE_MAX_LEN = {"title": 200, "body": 2000, "why": 300}
# Security and recovery messages carry codes and links; institutions can't reword them.
LOCKED_TEMPLATE_KINDS = frozenset(
    {"otp_email", "password_reset", "email_verification", "signup_existing_account", "passkey_added"}
)
PASSKEY_MAX_PER_USER = 10
WEBAUTHN_CHALLENGE_MINUTES = 5
WEBAUTHN_TIMEOUT_MS = 120_000
PASSKEY_REAUTH_MINUTES = 15  # accounts without a password re-prove control by a recent sign-in instead
UI_NOTIFICATION_CATEGORY = {
    "reminder": "assignment_reminder",
    "staff_reminder": "assignment_reminder",
    "assessment_published": "assignment_reminder",
    "assessment_rescheduled": "deadline_change",
    "extension_requested": "extension_decision",
    "extension_decision": "extension_decision",
    "extension_reviewed": "extension_decision",
    "grade_posted": "grade_published",
    "announcement": "announcement",
    "group_assigned": "announcement",
    "escalation": "escalation",
    "risk_review": "escalation",
}

TEMPLATES: dict[str, dict[str, str]] = {
    "reminder": {
        "title": "{title} is due {relative}",
        "body": "{course}: {title} is due {when}.",
        "why": "You're enrolled in {course} and reminders are on for deadlines.",
    },
    "group_assigned": {
        "title": "You're in {group}",
        "body": "{course}: you've been placed in {group} for {title}. Open Project boards to meet your team.",
        "why": "You're enrolled in {course}, and its staff assigned project groups.",
    },
    "assessment_published": {
        "title": "New {kind}: {title}",
        "body": "{course} published {title}, due {when}.",
        "why": "You're enrolled in {course}.",
    },
    "assessment_rescheduled": {
        "title": "{title} has a new due date",
        "body": "{course} moved {title} from {old_when} to {when}.",
        "why": "You're enrolled in {course} and this deadline changed.",
    },
    "extension_requested": {
        "title": "Extension requested for {title}",
        "body": "{student} requested an extension for {title} to {when}.",
        "why": "You review extension requests for {course}.",
    },
    "extension_decision": {
        "title": "Extension {decision_label} for {title}",
        "body": "Your extension request for {title} was {decision_label}. {comment}",
        "why": "You requested an extension for {title}.",
    },
    "extension_reviewed": {
        "title": "{role} reviewed {student}'s extension for {title}",
        "body": "{reviewer} ({role}) {recommendation} for {title} in {course}.",
        "why": "You review extension requests for {course}.",
    },
    "grade_posted": {
        "title": "Grade posted for {title}",
        "body": "Your grade for {title} in {course} is available.",
        "why": "You submitted {title}.",
    },
    "announcement": {"title": "{title}", "body": "{body}", "why": "You're a member of {scope_name}."},
    "escalation": {"title": "{student_name} may need support", "body": "{summary}", "why": "{why}"},
    "staff_reminder": {"title": "{title} {relative}", "body": "{context}: {title} — {when}.", "why": "{why}"},
    "mention": {
        "title": "{author} mentioned you",
        "body": "{author} mentioned you in a discussion on {title}.",
        "why": "Someone mentioned you in a discussion you can see.",
    },
    "digest": {"title": "Your {period} summary", "body": "{summary}", "why": "You chose to receive a {period} digest."},
    "report_ready": {
        "title": "Your report is ready",
        "body": "The {kind} report you requested is ready to download.",
        "why": "You requested this report.",
    },
    "exam_timetable_published": {
        "title": "Exam timetable published for {term}",
        "body": "The exam timetable for {term} is now available in your calendar.",
        "why": "You're enrolled in a course with an exam this term.",
    },
    "ticket_update": {
        "title": "Support ticket updated: {subject}",
        "body": "Your ticket is now {status}.",
        "why": "You opened this support ticket.",
    },
    "risk_review": {
        "title": "{count} students need a check-in",
        "body": "{count} of your assigned students are currently at high risk. Review them on your dashboard.",
        "why": "You're the academic advisor for these students.",
    },
    "guardian_linked": {
        "title": "{guardian} can now see your selected information",
        "body": "{guardian} used your code and is now linked to your account. You can end the link in Settings.",
        "why": "You created a guardian invite code.",
    },
    "otp_email": {
        "title": "Your sign-in code",
        "body": "Your sign-in code is {code}. It expires in 10 minutes. If you didn't try to sign in, change your password.",
        "why": "Someone is signing in to your account.",
    },
    "email_verification": {
        "title": "Confirm your email address",
        "body": "Your confirmation code for {app} is {code}. Enter it on the confirmation page, or open this link: "
        "{link} (valid for {hours} hours). If you didn't expect this, ignore it.",
        "why": "An account was created or its email was changed.",
    },
    "signup_existing_account": {
        "title": "Someone tried to create an account with your email",
        "body": "Someone tried to sign up for {app} with this email address, which already has an account. If it was "
        "you, sign in or reset your password: {link}. If not, you can ignore this email.",
        "why": "Sign-up was attempted with your email address.",
    },
    "passkey_added": {
        "title": "A passkey was added to your account",
        "body": 'A passkey named "{name}" was added to your {app} account. If this wasn\'t you, remove it in '
        "Settings > Security and change your password.",
        "why": "Passkeys can sign in to your account, so every new one is announced.",
    },
    "password_reset": {
        "title": "Reset your password",
        "body": "Use this link to reset your password. It expires in {minutes} minutes and works once: {link}\n"
        "If you didn't ask for this, ignore this email.",
        "why": "A password reset was requested for your account.",
    },
}

# ============================================================
# FEATURE 18: ESCALATION ALERTS
# ============================================================


class EscalationRules(BaseModel):
    missed_enabled: bool = True
    repeated_missed_threshold: int = Field(3, ge=2)
    repeated_missed_window_days: int = Field(30, ge=1)
    at_risk_min_level: Literal["watch", "elevated", "high"] = "elevated"
    notify_advisor: bool = True
    notify_instructor: bool = True
    notify_ta: bool = True
    notify_guardian: bool = True


# ============================================================
# FEATURE 20: ANNOUNCEMENTS AND DISCUSSION THREADS
# ============================================================

MENTION = re.compile(r"@([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})")

# ============================================================
# FEATURE 21: SUBMISSION AND PROGRESS ANALYTICS
# ============================================================


@dataclass(frozen=True)
class MetricDef:
    key: str
    label: str
    formula: str
    numerator: str
    denominator: str
    period: str
    cohort: str
    exclusions: str
    timezone: str = "Institution time zone"
    comparison: str = "Preceding period of equal length"

    def as_dict(self) -> dict[str, str]:
        return asdict(self)


_DUE_ITEMS = "Due items: enrolled student x published assessment, effective due date in period and passed"
_STD_EXCL = "Canceled, draft and scheduled assessments; dropped enrollments; items not yet due"
_PERIOD = "Effective due date in [from, to)"
_STUDENTS = "Distinct students with due items"

METRICS: dict[str, MetricDef] = {
    m.key: m
    for m in (
        MetricDef(
            "on_time_rate",
            "On time",
            "on_time / due_items",
            "Submissions at or before the effective due date (including grace)",
            _DUE_ITEMS,
            _PERIOD,
            _STUDENTS,
            _STD_EXCL,
        ),
        MetricDef(
            "late_rate",
            "Late",
            "late / due_items",
            "Submissions after the effective due date and grace",
            _DUE_ITEMS,
            _PERIOD,
            _STUDENTS,
            _STD_EXCL,
        ),
        MetricDef(
            "missing_rate",
            "Missing",
            "missing / due_items",
            "Due items with no submission",
            _DUE_ITEMS,
            _PERIOD,
            _STUDENTS,
            _STD_EXCL,
        ),
        MetricDef(
            "grade_distribution",
            "Grade distribution",
            "count of adjusted_score / max_marks in letter bands",
            "Graded submissions per band",
            "Graded submissions",
            _PERIOD,
            "Graded students",
            _STD_EXCL,
        ),
        MetricDef(
            "effort_estimate_vs_actual",
            "Estimated vs actual effort",
            "sum of logged hours vs estimates per week",
            "Logged hours",
            "Estimated hours",
            _PERIOD,
            "Reporting students",
            _STD_EXCL,
        ),
    )
}

# ============================================================
# FEATURE 22: AT-RISK STUDENT EARLY WARNING
# ============================================================


class RiskRules(BaseModel):
    window_days: int = Field(14, ge=1, le=120)
    missing_watch: int = Field(1, ge=1)
    missing_elevated: int = Field(2, ge=1)
    missing_high: int = Field(3, ge=1)
    late_rate_watch: float = Field(0.3, ge=0, le=1)
    overloaded_weeks_watch: int = Field(1, ge=1)


RISK_LEVEL_UI = {"none": "low", "watch": "medium", "elevated": "high", "high": "critical"}
RISK_LEVEL_SCORE = {"none": 10, "watch": 40, "elevated": 65, "high": 85}
RISK_LEVEL_ORDER = ("none", "watch", "elevated", "high")
RISK_COLORS = {"low": "#10b981", "medium": "#f59e0b", "high": "#f97316", "critical": "#ef4444"}

# ============================================================
# FEATURE 23: REPORT EXPORT
# ============================================================

REPORT_MAX_ROWS = 200_000
# Report kind -> capability the requester needs in scope.
REPORT_REQUIRED_CAP = {
    "workload": "analytics.read",
    "deadlines": "analytics.read",
    "extension_history": "extension.read",
    "late_submissions": "submission.read",
    "risk_list": "risk.read",
    "department_workload": "analytics.read",
    "student_progress": "report.export_student",
}

# ============================================================
# FEATURE 25: AUDIT LOGS AND SYSTEM CONFIGURATION
# ============================================================


@dataclass(frozen=True)
class SettingDef:
    default: Any
    type_: Any  # a pydantic model class or a TypeAdapter
    description: str


GUARDIAN_FIELD_CATALOG = frozenset({"deadlines", "workload_level", "submission_status", "grades"})

SETTINGS_REGISTRY: dict[str, SettingDef] = {
    "workload.thresholds": SettingDef(
        WorkloadThresholds().model_dump(),
        WorkloadThresholds,
        "Weekly workload level boundaries as a ratio of estimated hours to available hours.",
    ),
    "workload.daily_thresholds": SettingDef(
        WorkloadThresholds().model_dump(),
        WorkloadThresholds,
        "Daily workload level boundaries (ratio of the day's hours to daily available hours).",
    ),
    "workload.spread_days": SettingDef(
        7,
        TypeAdapter(int),
        "An assessment's estimated effort is spread evenly over this many days before it is due "
        "(or from its release date, if later).",
    ),
    "clash.major_weight_min": SettingDef(15.0, TypeAdapter(float), "Assessments with weight >= this % count as major."),
    "clash.major_types": SettingDef(
        ["exam", "project"], TypeAdapter(list[str]), "Assessment types that always count as major."
    ),
    "clash.window_hours": SettingDef(
        24,
        TypeAdapter(int),
        "Two major assessments for the same students due within this many hours (or on the same local day) clash.",
    ),
    "clash.suggestion_range_days": SettingDef(
        7, TypeAdapter(int), "Alternative dates are searched within +/- this many days."
    ),
    "calendar.weekend_days": SettingDef(
        [5, 6], TypeAdapter(list[int]), "Weekend days (Mon=0..Sun=6); excluded from alternative-date suggestions."
    ),
    "extensions.coordinator_threshold_days": SettingDef(
        7, TypeAdapter(int), "Requests longer than this also need Course Coordinator approval."
    ),
    "extensions.notify_advisor": SettingDef(
        True, TypeAdapter(bool), "Notify the student's assigned advisor of extension requests."
    ),
    "late.default_policy": SettingDef(
        LatePolicyDefault().model_dump(),
        LatePolicyDefault,
        "Late policy used when neither the assessment nor the course defines one.",
    ),
    "reminders.offsets_minutes": SettingDef(
        [10080, 4320, 1440, 120],
        TypeAdapter(list[int]),
        "Reminder offsets before the effective due date (7d, 3d, 24h, 2h).",
    ),
    "notifications.retry_max_attempts": SettingDef(5, TypeAdapter(int), "Delivery retry limit."),
    "notifications.retry_base_seconds": SettingDef(
        60, TypeAdapter(int), "Exponential backoff base: delay = base * 2^(attempt-1)."
    ),
    "escalation.rules": SettingDef(
        EscalationRules().model_dump(), EscalationRules, "Escalation rules for missed work."
    ),
    "risk.rules": SettingDef(RiskRules().model_dump(), RiskRules, "Early-warning thresholds."),
    "analytics.min_cohort_size": SettingDef(
        10, TypeAdapter(int), "Groups smaller than this are suppressed in aggregate views."
    ),
    "studyplan.buffer_hours": SettingDef(
        24, TypeAdapter(int), "Study blocks finish at least this long before the due time."
    ),
    "guardian.allowed_fields": SettingDef(
        ["deadlines", "workload_level", "submission_status"],
        TypeAdapter(list[str]),
        "Fields a guardian link may ever expose (policy ceiling).",
    ),
    "guardian.require_student_consent": SettingDef(
        True, TypeAdapter(bool), "Guardian links need the student's consent before activation."
    ),
    "signup.students_open": SettingDef(
        True, TypeAdapter(bool), "Students can create their own accounts (email confirmation required)."
    ),
    "signup.guardians_open": SettingDef(
        True, TypeAdapter(bool), "Parents/guardians can sign up with a code issued by a student."
    ),
    "signup.allowed_email_domains": SettingDef(
        [], TypeAdapter(list[str]), "If set, self sign-up is limited to these email domains (e.g. uni.edu)."
    ),
    "notifications.templates": SettingDef(
        {},
        TypeAdapter(dict[str, dict[str, str]]),
        "Institution wording for notification templates (title, body, why), keyed by kind. Only the placeholders of "
        "the built-in template may be used; security templates can't be changed.",
    ),
}

# The admin "System thresholds" screen: (id, setting key, sub-key, name, unit, category).
UI_THRESHOLDS: list[tuple[str, str, str | None, str, str, str]] = [
    ("weekly-light", "workload.thresholds", "light_max", "Light week below", "× available hours", "workload"),
    ("weekly-moderate", "workload.thresholds", "moderate_max", "Moderate week below", "× available hours", "workload"),
    ("weekly-heavy", "workload.thresholds", "heavy_max", "Overloaded week above", "× available hours", "workload"),
    ("spread-days", "workload.spread_days", None, "Spread effort over", "days", "workload"),
    ("clash-window", "clash.window_hours", None, "Deadline clash window", "hours", "workload"),
    ("major-weight", "clash.major_weight_min", None, "Major assessment weight from", "%", "workload"),
    ("late-grace", "late.default_policy", "grace_minutes", "Default grace period", "minutes", "late_policy"),
    ("late-per-day", "late.default_policy", "percent_per_day", "Default late penalty", "% per day", "late_policy"),
    ("late-max", "late.default_policy", "max_deduction_percent", "Maximum late penalty", "%", "late_policy"),
    ("late-cutoff", "late.default_policy", "hard_cutoff_hours", "Late submissions close after", "hours", "late_policy"),
    (
        "esc-repeat",
        "escalation.rules",
        "repeated_missed_threshold",
        "Escalate after missed deadlines",
        "missed",
        "escalation",
    ),
    ("esc-window", "escalation.rules", "repeated_missed_window_days", "Missed-deadline window", "days", "escalation"),
    (
        "ext-coordinator",
        "extensions.coordinator_threshold_days",
        None,
        "Coordinator approval for extensions over",
        "days",
        "escalation",
    ),
    ("retry-max", "notifications.retry_max_attempts", None, "Notification delivery retries", "attempts", "reminders"),
    ("min-cohort", "analytics.min_cohort_size", None, "Hide analytics for groups smaller than", "students", "workload"),
]

# ============================================================
# FEATURE 28: SUPPORT TICKETS
# ============================================================

OPEN_TICKET_STATES = ("open", "in_progress", "waiting")
TICKET_TARGET_HOURS = {"urgent": 4, "high": 24, "normal": 72, "low": 120}
UI_TICKET_CATEGORY = {
    "account": "login_problem",
    "access": "access_problem",
    "extension_dispute": "extension_dispute",
    "deadline": "grade_issue",
    "technical": "general",
    "other": "general",
}
UI_TICKET_CATEGORY_IN = {
    "login_problem": "account",
    "access_problem": "access",
    "extension_dispute": "extension_dispute",
    "grade_issue": "deadline",
    "general": "other",
}
UI_TICKET_PRIORITY = {"urgent": "critical", "high": "high", "normal": "medium", "low": "low"}
UI_TICKET_PRIORITY_IN = {v: k for k, v in UI_TICKET_PRIORITY.items()}
UI_TICKET_STATUS = {
    "open": "open",
    "in_progress": "pending",
    "waiting": "pending",
    "resolved": "resolved",
    "closed": "resolved",
}
UI_TICKET_STATUS_IN = {"open": "open", "pending": "in_progress", "resolved": "resolved", "escalated": "in_progress"}

# ============================================================
# FEATURE 31: SELF SIGN-UP
# ============================================================

STAFF_SIGNUP_ROLES = (
    "instructor",
    "teaching_assistant",
    "coordinator",
    "department_head",
    "advisor",
    "registrar",
    "admin",
    "superadmin",
    "support",
)
SIGNUP_KEY_ROLES = ("student", *STAFF_SIGNUP_ROLES)
REGISTRATION_KEY_DAYS = 30
GUARDIAN_INVITE_DAYS = 7
MAX_OPEN_GUARDIAN_INVITES = 5

# ============================================================
# FEATURE 32: MACHINE-LEARNING MODELS
# ============================================================

# Role -> the model behind its prediction card (super administrators use the admin card).
ROLE_MODEL_TASK = {
    "student": "deadline_miss",
    "instructor": "grading",
    "teaching_assistant": "grading",
    "coordinator": "clash_day",
    "department_head": "course_performance",
    "advisor": "risk",
    "parent": "week_pressure",
    "registrar": "exam_slot",
    "admin": "ticket_load",
    "support": "resolution_time",
}
MODEL_TITLES = {
    "deadline_miss": "Deadline-miss risk",
    "grading": "Grading-time estimator",
    "clash_day": "Clash-day forecaster",
    "course_performance": "Course performance forecaster",
    "risk": "Student success model",
    "week_pressure": "Workload stress index",
    "exam_slot": "Exam-slot conflict risk",
    "ticket_load": "Support-load forecaster",
    "resolution_time": "Ticket resolution-time estimator",
    "triage": "Ticket triage",
}
ML_DISCLAIMER = (
    "Advisory only. Trained on synthetic development data; accuracy on real students has not been evaluated. "
    "It never decides grades, deadlines, discipline or eligibility."
)
RULE_DISCLAIMER = "Rule-based fallback (no validated model is active). Advisory only."
TRIAGE_RULES: dict[str, tuple[str, ...]] = {
    "account": ("password", "sign in", "login", "two-step", "authenticator", "email"),
    "access": ("can't see", "missing", "enrol", "permission", "access", "roster"),
    "extension_dispute": ("extension", "appeal", "rejected", "unfair"),
    "deadline": ("deadline", "due", "clash", "exam", "overlap", "reschedul"),
    "technical": ("error", "upload", "crash", "slow", "page", "browser", "file"),
}
URGENT_WORDS = ("urgent", "tonight", "in an hour", "tomorrow", "locked out", "can't submit", "right now")
