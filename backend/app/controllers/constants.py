"""Constant tables used by the controllers: limits, labels, UI status/category maps, metric and setting
registries, ML scoring constants and similar fixed values.

Split out of app/controllers/controllers.py so the controllers keep only the main business logic.
"""

from __future__ import annotations

import re
from datetime import timedelta
from typing import Any

from pydantic import TypeAdapter

from app.controllers import ml as ml_mod
from app.controllers.data_types import (
    EscalationRules,
    LatePolicyDefault,
    MetricDef,
    RiskRules,
    SettingDef,
    WorkloadThresholds,
)
from app.views.schemas import (
    LatePolicyIn,
)

VERIFY_CODE_MAX_ATTEMPTS = 5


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


DEMO_INSTITUTION_SLUG = "demo-university"


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
OAUTH_STATE_MINUTES = 10


SSO_SIGNUP_MINUTES = 20


ADMIN_ROLES = frozenset({"admin", "superadmin"})


PROTECTED_CAPS = {"self.read"}


MAX_IMPORT_ROWS = 5000


UI_KIND = {"lab": "assignment", "project": "project_milestone"}


UI_LATE_POLICIES: dict[str, LatePolicyIn | None] = {
    "default": None,
    "no_late": LatePolicyIn(mode="no_late"),
    "grace_24h": LatePolicyIn(mode="grace_only", grace_minutes=1440),
    "per_day_10": LatePolicyIn(mode="per_day", percent_per_day=10, max_deduction_percent=50),
    "per_day_5": LatePolicyIn(mode="per_day", percent_per_day=5, max_deduction_percent=30),
}


STATUS_LABEL = {
    "requested": "Extension requested",
    "pending_coordinator": "Waiting for coordinator",
    "countered": "New date offered",
    "approved": "Extension approved",
    "rejected": "Extension not approved",
    "withdrawn": "Request withdrawn",
}


UI_EXT_STATUS = {"requested": "pending", "pending_coordinator": "pending", "countered": "counter_offered"}


EXTENSION_REVIEW_RECOMMENDATIONS = ("support", "oppose", "info")


WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


MANDATORY_KINDS = {"security"}


TERMINAL = {"sent", "delivered", "failed", "simulated", "skipped"}


UI_NOTIFICATION_CATEGORY = {
    "reminder": "assignment_reminder",
    "assessment_published": "assignment_reminder",
    "assessment_rescheduled": "deadline_change",
    "extension_requested": "extension_decision",
    "extension_decision": "extension_decision",
    "grade_posted": "grade_published",
    "announcement": "announcement",
    "group_assigned": "announcement",
    "escalation": "escalation",
    "risk_review": "escalation",
    "staff_reminder": "assignment_reminder",  # F17
    "extension_reviewed": "extension_decision",  # F7
}


# Target response time (hours) per ticket priority used for Help Desk reminders.
TICKET_TARGET_HOURS = {"urgent": 4, "high": 24, "normal": 72, "low": 120}


MENTION = re.compile(r"@([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})")


GROUP_PROJECT_KINDS = ("project", "presentation")


AVATAR_COLORS = ["#6366f1", "#0ea5e9", "#10b981", "#f59e0b", "#ef4444", "#8b5cf6", "#14b8a6", "#ec4899"]


DUE_ITEMS = "Due items: enrolled student x published assessment, effective due date in period and passed"


STD_EXCL = "Canceled, draft and scheduled assessments; dropped enrollments; items not yet due"


PERIOD = "Effective due date in [from, to)"


METRICS: dict[str, MetricDef] = {
    m.key: m
    for m in [
        MetricDef(
            "on_time_rate",
            "On time",
            "on_time / due_items",
            "Submissions at or before the effective due date (including grace)",
            DUE_ITEMS,
            PERIOD,
            "Distinct students with due items",
            STD_EXCL,
        ),
        MetricDef(
            "late_rate",
            "Late",
            "late / due_items",
            "Submissions after the effective due date and grace",
            DUE_ITEMS,
            PERIOD,
            "Distinct students with due items",
            STD_EXCL,
        ),
        MetricDef(
            "missing_rate",
            "Missing",
            "missing / due_items",
            "Due items with no submission",
            DUE_ITEMS,
            PERIOD,
            "Distinct students with due items",
            STD_EXCL,
        ),
        MetricDef(
            "submitted_rate",
            "Submitted",
            "(on_time + late) / due_items",
            "Any submission",
            DUE_ITEMS,
            PERIOD,
            "Distinct students with due items",
            STD_EXCL,
        ),
        MetricDef(
            "submission_lead_hours",
            "Submission timing",
            "median and p90 of (effective_due - submitted_at) in hours; negative means late",
            "n/a",
            "Submitted due items",
            PERIOD,
            "Submitting students",
            STD_EXCL,
        ),
        MetricDef(
            "grade_distribution",
            "Grade distribution",
            "count of adjusted_score / max_marks in 10-point bands",
            "Graded submissions per band",
            "Graded submissions",
            PERIOD,
            "Graded students",
            STD_EXCL,
        ),
        MetricDef(
            "effort_estimate_vs_actual",
            "Estimated vs actual effort",
            "median and p90 of actual hours; ratio = median(actual) / estimate",
            "Student-reported actual hours",
            "Submissions with reported effort",
            PERIOD,
            "Reporting students",
            STD_EXCL + "; submissions without reported effort",
        ),
        MetricDef(
            "extension_volume",
            "Extension requests",
            "count by outcome; approval_rate = approved / decided",
            "Approved requests",
            "Decided requests (approved + rejected)",
            "Request created in period",
            "Requesting students",
            "Withdrawn requests are counted but excluded from approval rate",
        ),
        MetricDef(
            "extension_turnaround_hours",
            "Decision turnaround",
            "median and p90 of (decided_at - created_at)",
            "n/a",
            "Decided requests",
            "Request created in period",
            "Requesting students",
            "Open and withdrawn requests",
        ),
        MetricDef(
            "early_warning",
            "Early-warning levels",
            "count of students by rule-based level and reason",
            "Students at each level",
            "Students in scope",
            "Rolling window (risk.rules.window_days)",
            "Enrolled students in scope",
            "Students with no due items",
        ),
        MetricDef(
            "clash_frequency",
            "Clashes",
            "clash pairs in the latest term-wide pass for sections in scope",
            "Clash pairs",
            "n/a",
            "Latest scheduled clash pass",
            "Students in both sections",
            "Canceled items",
        ),
    ]
}


MAX_ROWS = 200_000


SUPPORT_ACTIONS = {
    "MISSING": "Check in with the student about missed work.",
    "LATE_RATE": "Talk through planning and time management resources.",
    "OVERLOAD": "Look at upcoming deadlines together; consider whether an extension discussion helps.",
}


RISK_UI = {"none": "low", "watch": "medium", "elevated": "high", "high": "critical"}


RISK_RULE_SCORE = {"none": 10, "watch": 40, "elevated": 65, "high": 85}


# Student-level reports need a student-level capability in scope.
REQUIRED_CAP = {
    "workload": "analytics.read",
    "deadlines": "analytics.read",
    "extension_history": "extension.read",
    "late_submissions": "submission.read",
    "risk_list": "risk.read",
    "department_workload": "analytics.read",
    "student_progress": "report.export_student",  # F23 (staff with report.export also qualify per student)
}


REGISTRY: dict[str, SettingDef] = {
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
        [5, 6],
        TypeAdapter(list[int]),
        "Weekend days (Mon=0..Sun=6); excluded from alternative-date suggestions.",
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
    "analytics.stale_after_hours": SettingDef(26, TypeAdapter(int), "Data older than this is flagged as stale."),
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
    "features.leaderboards": SettingDef(
        False, TypeAdapter(bool), "Competitive features. Off by default; students also opt in."
    ),
    "ai.enabled": SettingDef(False, TypeAdapter(bool), "Allow optional AI suggestions (users must also opt in)."),
    "notifications.templates": SettingDef(
        {},
        TypeAdapter(dict[str, dict[str, str]]),
        "Institution wording for notification templates (title, body, why), keyed by kind. "
        "Only the placeholders of the built-in template may be used; security templates can't be changed.",
    ),
}


GUARDIAN_FIELD_CATALOG = {"deadlines", "workload_level", "submission_status", "grades"}


CATEGORIES = {"security", "access", "academic", "config", "export", "read"}


UI_THRESHOLDS: list[tuple[str, str, str | None, str, str, str]] = [
    # (id, setting key, sub-key, name, unit, category)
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


OPEN_EXT = ("requested", "pending_coordinator", "countered")


MAX_OPEN_PER_USER = 10


OPEN = ("open", "in_progress", "waiting")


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


UI_TICKET_STATUS = {
    "open": "open",
    "in_progress": "pending",
    "waiting": "pending",
    "resolved": "resolved",
    "closed": "resolved",
}


PER_TYPE = 6


STAFF_SIGNUP_ROLES = (
    "instructor",
    "teaching_assistant",
    "coordinator",
    "department_head",
    "advisor",
    "registrar",  # ← correct
    "admin",
    "superadmin",
    "support",
)


SIGNUP_KEY_ROLES = ("student", *STAFF_SIGNUP_ROLES)


GUARDIAN_INVITE_DAYS = 7


MAX_OPEN_INVITES = 5


SYNTHETIC_FRAMES = {
    "risk": ml_mod.risk_frame,
    "effort": ml_mod.effort_frame,
    "forecast": ml_mod.forecast_frame,
    "estimation": ml_mod.estimation_frame,
    "triage": ml_mod.triage_frame,
    "grading": ml_mod.grading_frame,
    "extension_demand": ml_mod.extension_demand_frame,
    "week_pressure": ml_mod.week_pressure_frame,
    "exam_slot": ml_mod.exam_slot_frame,
    "deadline_miss": ml_mod.deadline_miss_frame,
    "clash_day": ml_mod.clash_day_frame,
    "course_performance": ml_mod.course_performance_frame,
    "ticket_load": ml_mod.ticket_load_frame,
    "resolution_time": ml_mod.resolution_time_frame,
    "login_anomaly": ml_mod.login_anomaly_frame,
}


SCORING: dict[str, Any] = {
    "risk": "f1_macro",
    "effort": "neg_mean_absolute_error",
    "estimation": "neg_mean_absolute_error",
    "grading": "neg_mean_absolute_error",
    "extension_demand": "neg_mean_absolute_error",
    "week_pressure": "roc_auc",
    "exam_slot": "roc_auc",
    "login_anomaly": ml_mod.anomaly_auc_scorer,
    "deadline_miss": "roc_auc",
    "clash_day": "roc_auc",
    "course_performance": "neg_mean_absolute_error",
    "ticket_load": "neg_mean_absolute_error",
    "resolution_time": "neg_mean_absolute_error",
}


LABELS = {
    **ml_mod.RISK_FEATURES,
    **ml_mod.EFFORT_NUMERIC,
    **ml_mod.EFFORT_CATEGORICAL,
    **ml_mod.FORECAST_FEATURES,
    **ml_mod.ROLE_LABELS,
}


RULE_TO_LEVEL = {"none": "low", "watch": "medium", "elevated": "high", "high": "high"}


DISCLAIMER = (
    "Advisory only. Trained on synthetic development data; accuracy on real students has not been evaluated. "
    "It never decides grades, deadlines, discipline or eligibility."
)


RULE_DISCLAIMER = "Rule-based fallback (no validated model is active). Advisory only."


HIGH_PRESSURE_PROB = 0.5


# Errors a malformed artifact or unexpected input can raise inside sklearn.
PREDICT_ERRORS = (ValueError, KeyError, TypeError, AttributeError, IndexError)


TRIAGE_RULES: dict[str, tuple[str, ...]] = {
    "account": ("password", "sign in", "login", "two-step", "authenticator", "email"),
    "access": ("can't see", "missing", "enrol", "permission", "access", "roster"),
    "extension_dispute": ("extension", "appeal", "rejected", "unfair"),
    "deadline": ("deadline", "due", "clash", "exam", "overlap", "reschedul"),
    "technical": ("error", "upload", "crash", "slow", "page", "browser", "file"),
}


URGENT_RULES = ("urgent", "tonight", "in an hour", "tomorrow", "locked out", "can't submit", "right now")


PERSONAL_TAU = 3.0  # pseudo-observations pulling a person towards the population


PERSONAL_MIN_N = 3  # below this the answer is the population's, labelled as such


PERSONAL_MAX_AGE = timedelta(hours=6)


PERSONAL_FOR_ROLE = {"student": "student_effort", "instructor": "instructor_estimate"}


RECORD_DEDUP = timedelta(hours=6)


ANOMALY_ACTIONS = ("auth.login_failed", "auth.login_succeeded", "auth.mfa_failed", "auth.password_reset_requested")


UI_ROLE_TASK = {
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


UI_TASK_TITLES = {
    "deadline_miss": "Deadline-miss risk",
    "grading": "Grading-time estimator",
    "clash_day": "Clash-day forecaster",
    "course_performance": "Course performance forecaster",
    "risk": "Student success model",
    "week_pressure": "Workload stress index",
    "exam_slot": "Exam-slot conflict risk",
    "ticket_load": "Support-load forecaster",
    "resolution_time": "Ticket resolution-time estimator",
    "forecast": "Weekly workload forecaster",
    "effort": "Assessment effort estimator",
    "estimation": "Estimate calibration",
    "triage": "Ticket triage",
    "extension_demand": "Extension-demand forecaster",
    "login_anomaly": "Unusual sign-in detector",
}
