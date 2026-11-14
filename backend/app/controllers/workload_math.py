"""Pure workload and planner math (no database): week bounds, work items, percentiles,
workload levels, day bounds and the study-planner value types.

Split out of app/controllers/services.py so services keeps only the main services.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo


def week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())  # Monday


@dataclass
class WorkItem:
    source: str  # assessment | card
    id: Any
    title: str
    course_code: str
    kind: str
    weight: float
    due_at: datetime
    release_at: datetime | None
    effort_hours: float
    submitted: bool
    major: bool = False


def percentile(values: list[float], p: float) -> float | None:
    """Linear interpolation (same as numpy 'linear'). p in [0, 100]."""
    if not values:
        return None
    xs = sorted(values)
    if len(xs) == 1:
        return xs[0]
    k = (len(xs) - 1) * p / 100.0
    lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


# Pure workload math (no database).
#
# Effort distribution
#     An item's estimated effort is spread uniformly over its work window
#     [max(release_at, due_at - spread_days), due_at]. Hours are attributed to
#     each local calendar day by time overlap, so DST days and partial days are
#     exact. If the window is empty (released at/after due), all effort falls on
#     the due day.
#
# Workload level (ratio r = hours / available hours), thresholds configurable:
#     r <  light_max                 -> light
#     light_max <= r < moderate_max  -> moderate
#     moderate_max <= r <= heavy_max -> heavy
#     r >  heavy_max                 -> overloaded
#     (Defaults 0.5 / 0.8 / 1.0 => Light <50%, Moderate 50-80%, Heavy 80-100%,
#     Overloaded >100%.)
LEVELS = ("light", "moderate", "heavy", "overloaded")


LEVEL_LABEL = {
    "light": "Light",
    "moderate": "Moderate",
    "heavy": "Heavy",
    "overloaded": "Overloaded",
}


# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
def level_for(ratio: float, t: dict[str, float]) -> str:
    if ratio < t["light_max"]:
        return "light"
    if ratio < t["moderate_max"]:
        return "moderate"
    if ratio <= t["heavy_max"]:
        return "heavy"
    return "overloaded"


WORKLOAD_CALC_UTC = ZoneInfo("UTC")


def local_day_bounds(d: date, tz: ZoneInfo) -> tuple[datetime, datetime]:
    """UTC instants of local midnight..next midnight. Converting to UTC matters:
    Python subtracts datetimes sharing a ZoneInfo by wall clock, which would
    make a 23-hour DST day look like 24 hours."""
    start = datetime.combine(d, time(0), tzinfo=tz).astimezone(WORKLOAD_CALC_UTC)
    end = datetime.combine(d + timedelta(days=1), time(0), tzinfo=tz).astimezone(WORKLOAD_CALC_UTC)
    return start, end


# Time is handled in 15-minute ticks of real (UTC) time, so DST days are exact.
TICK = timedelta(minutes=15)


STUDY_SCHEDULER_UTC = ZoneInfo("UTC")


@dataclass(frozen=True)
class PlanItem:
    assessment_id: uuid.UUID
    title: str
    due_at: datetime
    remaining_hours: float


@dataclass(frozen=True)
class PlanPrefs:
    block_minutes: int = 60
    study_days: frozenset[int] = frozenset(range(7))
    window_start: time = time(8, 0)
    window_end: time = time(22, 0)
    quiet_start: time | None = None
    quiet_end: time | None = None
    daily_max_hours: float = 4.0
    buffer_hours: int = 24


@dataclass
class PlanResult:
    blocks: list[tuple[uuid.UUID, datetime, datetime]] = field(default_factory=list)
    unscheduled: dict[uuid.UUID, float] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
