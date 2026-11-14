"""Data classes and settings models used by the controllers (token pairs, login outcomes, late-policy
values, analytics filters, metric and setting definitions, rule settings).

Split out of app/controllers/controllers.py so the controllers keep only the main business logic.
"""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.utils import (
    ValidationFailed,
)


@dataclass
class TokenPair:
    access_token: str
    refresh_token: str
    session_id: uuid.UUID
    expires_in: int


@dataclass
class LoginOutcome:
    tokens: TokenPair | None = None
    mfa_token: str | None = None
    mfa_methods: list[str] | None = None
    enrollment_required: bool = False
    # SSO only: the identity is genuine but has no account yet; this token lets it finish signing up.
    signup_token: str | None = None
    signup_email: str | None = None
    signup_name: str | None = None


@dataclass(frozen=True)
class PolicyValues:
    mode: str
    grace_minutes: int
    percent_per_day: float
    max_deduction_percent: float
    hard_cutoff_hours: int | None


@dataclass(frozen=True)
class LateResult:
    accepted: bool
    is_late: bool
    late_days: int
    penalty_percent: float
    within_grace: bool
    reason: str | None = None


@dataclass
class ClashHit:
    assessment_id: uuid.UUID
    title: str
    course_code: str
    due_at: datetime
    affected_students: int


# Feature F18 / FR-18 — Escalation Alerts (Owner: Member 4)
class EscalationRules(BaseModel):
    missed_enabled: bool = True
    repeated_missed_threshold: int = Field(3, ge=2)
    repeated_missed_window_days: int = Field(30, ge=1)
    at_risk_min_level: Literal["watch", "elevated", "high"] = "elevated"
    notify_advisor: bool = True
    notify_instructor: bool = True
    notify_ta: bool = True  # F18: the section's teaching assistants are told too
    notify_guardian: bool = True  # F18: linked guardians who may see submission status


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


# Feature F21 / FR-21 — Submission and Progress Analytics (Owner: Member 4)
@dataclass
class Filters:
    date_from: date
    date_to: date
    term_id: uuid.UUID | None = None
    department_id: uuid.UUID | None = None
    course_id: uuid.UUID | None = None
    section_id: uuid.UUID | None = None
    cohort_id: uuid.UUID | None = None
    assessment_type: str | None = None
    status: str | None = None  # on_time | late | missing
    student_id: uuid.UUID | None = None  # F23: single-student progress report

    def validate(self) -> None:
        if self.date_to <= self.date_from:
            raise ValidationFailed("The end date must be after the start date.")
        if (self.date_to - self.date_from).days > 400:
            raise ValidationFailed("Choose a range of up to 400 days.")

    def prior(self) -> Filters:
        span = self.date_to - self.date_from
        d = asdict(self)
        d["date_from"], d["date_to"] = self.date_from - span, self.date_from
        return Filters(**d)

    def as_dict(self) -> dict[str, Any]:
        return {k: (str(v) if v is not None else None) for k, v in asdict(self).items()}


# Feature F22 / FR-22 — At-Risk Student Early Warning (Owner: Member 4)
class RiskRules(BaseModel):
    window_days: int = Field(14, ge=1, le=120)
    missing_watch: int = Field(1, ge=1)
    missing_elevated: int = Field(2, ge=1)
    missing_high: int = Field(3, ge=1)
    late_rate_watch: float = Field(0.3, ge=0, le=1)
    overloaded_weeks_watch: int = Field(1, ge=1)


class WorkloadThresholds(BaseModel):
    light_max: float = Field(0.5, gt=0)  # ratio < light_max => Light
    moderate_max: float = Field(0.8, gt=0)  # light_max <= r < moderate_max => Moderate
    heavy_max: float = Field(1.0, gt=0)  # moderate_max <= r <= heavy_max => Heavy; > => Overloaded


class LatePolicyDefault(BaseModel):
    mode: Literal["no_late", "grace_only", "per_day"] = "per_day"
    grace_minutes: int = Field(15, ge=0, le=1440)
    percent_per_day: float = Field(10, ge=0, le=100)
    max_deduction_percent: float = Field(50, ge=0, le=100)
    hard_cutoff_hours: int | None = Field(120, ge=0)


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
@dataclass(frozen=True)
class SettingDef:
    default: Any
    type_: Any
    description: str
