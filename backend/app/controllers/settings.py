"""Institution settings (feature 25): what can be set, its default and its check. Stored in `Institution.settings`."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, Field, TypeAdapter, ValidationError
from sqlalchemy.orm import Session

from app.controllers.course_access import Principal
from app.controllers.course_queries import audit
from app.controllers.exceptions import NotFound, ValidationFailed
from app.controllers.notification_templates import validate_template_overrides
from app.controllers.roles import institution_settings
from app.models import Institution


class LatePolicyDefault(BaseModel):
    mode: Literal["no_late", "grace_only", "per_day"] = "per_day"
    grace_minutes: int = Field(15, ge=0, le=1440)
    percent_per_day: float = Field(10, ge=0, le=100)
    max_deduction_percent: float = Field(50, ge=0, le=100)
    hard_cutoff_hours: int | None = Field(120, ge=0)


class WorkloadThresholds(BaseModel):
    light_max: float = Field(0.5, gt=0)  # ratio < light_max => light
    moderate_max: float = Field(0.8, gt=0)  # < moderate_max => moderate
    heavy_max: float = Field(1.0, gt=0)  # <= heavy_max => heavy; above => overloaded


class EscalationRules(BaseModel):
    missed_enabled: bool = True
    repeated_missed_threshold: int = Field(3, ge=2)
    repeated_missed_window_days: int = Field(30, ge=1)
    at_risk_min_level: Literal["watch", "elevated", "high"] = "elevated"
    notify_advisor: bool = True
    notify_instructor: bool = True
    notify_ta: bool = True
    notify_guardian: bool = True


class RiskRules(BaseModel):
    window_days: int = Field(14, ge=1, le=120)
    missing_watch: int = Field(1, ge=1)
    missing_elevated: int = Field(2, ge=1)
    missing_high: int = Field(3, ge=1)
    late_rate_watch: float = Field(0.3, ge=0, le=1)
    overloaded_weeks_watch: int = Field(1, ge=1)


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


# Settings that the older settings page has under another name. Both pages change the same stored value.
STORED_AS = {
    "signup.students_open": "signup.student_open",
    "signup.guardians_open": "signup.parent_open",
    "signup.allowed_email_domains": "signup.student_email_domains",
    "clash.suggestion_range_days": "clash.suggestion_days",
}


def get_setting(db: Session, institution_id: uuid.UUID | None, key: str) -> Any:
    """The institution's value, or else the default."""
    if key not in SETTINGS_REGISTRY:
        raise NotFound(f"There's no setting called '{key}'.")
    return institution_settings(db, institution_id).get(STORED_AS.get(key, key), SETTINGS_REGISTRY[key].default)


def _validate_setting(key: str, value: Any) -> Any:
    definition = SETTINGS_REGISTRY[key]
    try:
        if isinstance(definition.type_, type) and issubclass(definition.type_, BaseModel):
            return definition.type_.model_validate(value).model_dump()
        return definition.type_.validate_python(value)
    except ValidationError as exc:
        raise ValidationFailed(
            f"That value isn't valid for '{key}'. {definition.description}",
            code="INVALID_SETTING",
            details={"errors": [e["msg"] for e in exc.errors()]},
        ) from exc


def set_setting(db: Session, p: Principal, key: str, value: Any) -> Any:
    """Validate, store and audit (before/after) an institution setting. Returns the new value."""
    if key not in SETTINGS_REGISTRY:
        raise NotFound(f"There's no setting called '{key}'.")
    new = _validate_setting(key, value)
    if key in ("workload.thresholds", "workload.daily_thresholds") and not (
        new["light_max"] < new["moderate_max"] <= new["heavy_max"]
    ):
        raise ValidationFailed("Thresholds must increase: light < moderate <= heavy.", code="INVALID_SETTING")
    if key == "guardian.allowed_fields" and not set(new) <= GUARDIAN_FIELD_CATALOG:
        message = "Allowed guardian fields must come from: " + ", ".join(sorted(GUARDIAN_FIELD_CATALOG))
        raise ValidationFailed(message, code="INVALID_SETTING")
    if key == "notifications.templates":
        new = validate_template_overrides(new)
    old = get_setting(db, p.institution_id, key)
    _store(db, p, key, new)
    _audit_change(db, p, "config.setting_changed", key, f"Setting '{key}' changed", {"before": old, "after": new})
    return new


def clear_setting(db: Session, p: Principal, key: str) -> None:
    """Back to the default."""
    old = get_setting(db, p.institution_id, key)
    _store(db, p, key)
    _audit_change(db, p, "config.setting_reset", key, f"Setting '{key}' reset to default", {"before": old})


def _store(db: Session, p: Principal, key: str, *value: Any) -> None:
    """Keep the value, or without one forget it."""
    institution = db.get_one(Institution, p.institution_id)
    stored = STORED_AS.get(key, key)
    kept = {k: v for k, v in (institution.settings or {}).items() if k != stored}
    institution.settings = kept | ({stored: value[0]} if value else {})
    db.flush()


def _audit_change(db: Session, p: Principal, action: str, key: str, summary: str, meta: dict[str, Any]) -> None:
    audit(db, p, action, "config", summary, target_type="setting", meta={"key": key, **meta})


def settings_rows(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require("config.manage")
    stored = institution_settings(db, p.institution_id)
    return [
        {
            "key": key,
            "value": get_setting(db, p.institution_id, key),
            "default": d.default,
            "description": d.description,
            "overridden": STORED_AS.get(key, key) in stored,
        }
        for key, d in SETTINGS_REGISTRY.items()
    ]


def update_setting(db: Session, p: Principal, key: str, value: Any) -> dict[str, Any]:
    p.require("config.manage")
    new = set_setting(db, p, key, value)
    d = SETTINGS_REGISTRY[key]
    return {"key": key, "value": new, "default": d.default, "description": d.description, "overridden": True}


def system_thresholds(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require("config.manage")
    out = []
    for tid, key, sub, name, unit, category in UI_THRESHOLDS:
        value = get_setting(db, p.institution_id, key)
        if sub is not None:
            value = value.get(sub) if isinstance(value, dict) else None
        out.append(
            {
                "id": tid,
                "name": name,
                "description": SETTINGS_REGISTRY[key].description,
                "value": "" if value is None else str(value),
                "unit": unit,
                "category": category,
            }
        )
    return out


def update_threshold(db: Session, p: Principal, threshold_id: str, raw: str) -> dict[str, Any]:
    p.require("config.manage")
    spec = next((t for t in UI_THRESHOLDS if t[0] == threshold_id), None)
    if spec is None:
        raise NotFound()
    _, key, sub, *_ = spec
    text = raw.strip()
    try:
        parsed: Any = None if text == "" else float(text) if "." in text else int(text)
    except ValueError as exc:
        raise ValidationFailed("Enter a number.") from exc
    if sub is not None:
        parsed = {**get_setting(db, p.institution_id, key), sub: parsed}
    set_setting(db, p, key, parsed)
    return next(t for t in system_thresholds(db, p) if t["id"] == threshold_id)


def reset_setting(db: Session, p: Principal, key: str) -> dict[str, Any]:
    p.require("config.manage")
    clear_setting(db, p, key)
    d = SETTINGS_REGISTRY[key]
    return {"key": key, "value": d.default, "default": d.default, "description": d.description, "overridden": False}
