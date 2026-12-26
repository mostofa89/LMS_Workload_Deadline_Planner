"""Late work (feature 8): which policy counts, and what it does to a submission."""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from app.controllers.formatting import late_policy_text
from app.controllers.settings import get_setting
from app.models import Assessment, LatePolicy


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


# The web UI's named policies (create-assessment form) -> values. "default" = institution default.
UI_LATE_POLICIES: dict[str, dict[str, Any] | None] = {
    "default": None,
    "no_late": {
        "mode": "no_late",
        "grace_minutes": 0,
        "percent_per_day": 0,
        "max_deduction_percent": 0,
        "hard_cutoff_hours": None,
    },
    "grace_24h": {
        "mode": "grace_only",
        "grace_minutes": 1440,
        "percent_per_day": 0,
        "max_deduction_percent": 0,
        "hard_cutoff_hours": None,
    },
    "per_day_10": {
        "mode": "per_day",
        "grace_minutes": 0,
        "percent_per_day": 10,
        "max_deduction_percent": 50,
        "hard_cutoff_hours": None,
    },
    "per_day_5": {
        "mode": "per_day",
        "grace_minutes": 0,
        "percent_per_day": 5,
        "max_deduction_percent": 30,
        "hard_cutoff_hours": None,
    },
}
LATE_POLICY_FIELDS = ("mode", "grace_minutes", "percent_per_day", "max_deduction_percent", "hard_cutoff_hours")


def evaluate_late(policy: PolicyValues, effective_due: datetime, submitted_at: datetime) -> LateResult:
    """Grace first; then refuse (no_late / grace_only / past the hard cutoff) or deduct per started day."""
    delta = submitted_at - effective_due
    if delta <= timedelta(0):
        return LateResult(True, False, 0, 0.0, False)
    grace = timedelta(minutes=policy.grace_minutes)
    if delta <= grace:
        return LateResult(True, False, 0, 0.0, True)
    if policy.mode in ("no_late", "grace_only"):
        return LateResult(False, True, 0, 0.0, False, "Late work isn't accepted for this assessment.")
    if policy.hard_cutoff_hours is not None and delta > timedelta(hours=policy.hard_cutoff_hours):
        return LateResult(False, True, 0, 0.0, False, "The late-submission cutoff has passed.")
    days = max(1, math.ceil((delta - grace).total_seconds() / 86400))
    penalty = min(days * policy.percent_per_day, policy.max_deduction_percent)
    return LateResult(True, True, days, round(penalty, 4), False)


def adjusted_score(raw: float, penalty_percent: float, waived: bool) -> float:
    return raw if waived else round(raw * (1 - penalty_percent / 100.0), 4)


def policy_for(db: Session, a: Assessment) -> PolicyValues:
    """The assessment's own policy, or the institution's default."""
    if a.late_policy is not None:
        return PolicyValues(*(getattr(a.late_policy, f) for f in LATE_POLICY_FIELDS))
    default = get_setting(db, a.institution_id, "late.default_policy")
    return PolicyValues(*(default[f] for f in LATE_POLICY_FIELDS))


def late_policy_dict(a: Assessment) -> dict[str, Any] | None:
    return {f: getattr(a.late_policy, f) for f in LATE_POLICY_FIELDS} if a.late_policy is not None else None


def late_policy_label(a: Assessment) -> str:
    lp = a.late_policy
    if lp is None:
        return late_policy_text(None)
    return late_policy_text(
        lp.mode, lp.grace_minutes, lp.percent_per_day, lp.max_deduction_percent, lp.hard_cutoff_hours
    )


def apply_late_policy(a: Assessment, values: dict[str, Any] | None, user_id: uuid.UUID) -> None:
    if values is None:
        return
    if a.late_policy is None:
        a.late_policy = LatePolicy()
    for key in LATE_POLICY_FIELDS:
        setattr(a.late_policy, key, values[key])
    a.late_policy.updated_by = user_id
