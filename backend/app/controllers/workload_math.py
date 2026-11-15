"""Pure workload and planner math (no database).

Effort distribution
    An item's estimated effort is spread uniformly over its work window
    [max(release_at, due_at - spread_days), due_at]. Hours are attributed to each local calendar day by
    time overlap, so DST days and partial days are exact. An empty window puts all effort on the due day.

Workload level (ratio r = hours / available hours; thresholds configurable)
    r < light_max -> light; r < moderate_max -> moderate; r <= heavy_max -> heavy; else overloaded.

Study planner
    Time is handled in 15-minute ticks of real (UTC) time. Items are planned earliest-due first, filling
    free ticks backwards from (due - buffer) so work lands close to, but safely before, each deadline.
"""

from __future__ import annotations

import math
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

LEVELS = ("light", "moderate", "heavy", "overloaded")
TICK = timedelta(minutes=15)

# ============================================================
# FEATURE 11/12: WORKLOAD DASHBOARD AND HEATMAP
# ============================================================


@dataclass
class WorkItem:
    """One unit of work for one student: an assessment (or a board card) with its effort estimate."""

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
    course_id: Any = None


def week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())  # Monday


def local_day_bounds(d: date, tz: ZoneInfo) -> tuple[datetime, datetime]:
    """UTC instants of local midnight .. next midnight (a 23-hour DST day stays 23 hours)."""
    start = datetime.combine(d, time(0), tzinfo=tz).astimezone(UTC)
    end = datetime.combine(d + timedelta(days=1), time(0), tzinfo=tz).astimezone(UTC)
    return start, end


def level_for(ratio: float, thresholds: dict[str, float]) -> str:
    if ratio < thresholds["light_max"]:
        return "light"
    if ratio < thresholds["moderate_max"]:
        return "moderate"
    if ratio <= thresholds["heavy_max"]:
        return "heavy"
    return "overloaded"


def distribute(
    effort_hours: float, due_at: datetime, release_at: datetime | None, spread_days: int, tz: ZoneInfo
) -> dict[date, float]:
    """Hours of `effort_hours` falling on each local day of the work window."""
    if effort_hours <= 0:
        return {}
    due = due_at.astimezone(UTC)
    window_start = due - timedelta(days=spread_days)
    if release_at is not None and release_at.astimezone(UTC) > window_start:
        window_start = release_at.astimezone(UTC)
    if window_start >= due:
        return {due.astimezone(tz).date(): effort_hours}
    total = (due - window_start).total_seconds()
    out: dict[date, float] = {}
    day, last = window_start.astimezone(tz).date(), due.astimezone(tz).date()
    while day <= last:
        start, end = local_day_bounds(day, tz)
        overlap = (min(end, due) - max(start, window_start)).total_seconds()
        if overlap > 0:
            out[day] = out.get(day, 0.0) + effort_hours * overlap / total
        day += timedelta(days=1)
    return out


def daily_hours(items: list[WorkItem], spread_days: int, tz: ZoneInfo) -> dict[date, float]:
    acc: dict[date, float] = defaultdict(float)
    for it in items:
        for d, h in distribute(it.effort_hours, it.due_at, it.release_at, spread_days, tz).items():
            acc[d] += h
    return dict(acc)


def hours_by_course(items: list[WorkItem], spread_days: int, tz: ZoneInfo, start: date, end: date) -> dict[str, float]:
    """Hours per course code that fall in [start, end)."""
    acc: dict[str, float] = defaultdict(float)
    for it in items:
        for d, h in distribute(it.effort_hours, it.due_at, it.release_at, spread_days, tz).items():
            if start <= d < end:
                acc[it.course_code] += h
    return dict(acc)


def percentile(values: list[float], p: float) -> float | None:
    """Linear interpolation (numpy 'linear'); p in [0, 100]."""
    if not values:
        return None
    xs = sorted(values)
    k = (len(xs) - 1) * p / 100.0
    lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


# ============================================================
# FEATURE 14: SMART STUDY PLANNER
# ============================================================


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


def parse_hhmm(value: str | None) -> time | None:
    if not value:
        return None
    hours, minutes = value.split(":")
    return time(int(hours), int(minutes))


def in_quiet_hours(t: time, quiet_start: time | None, quiet_end: time | None) -> bool:
    """Whether a local time falls in a quiet window (which may cross midnight)."""
    if quiet_start is None or quiet_end is None or quiet_start == quiet_end:
        return False
    if quiet_start < quiet_end:
        return quiet_start <= t < quiet_end
    return t >= quiet_start or t < quiet_end


def _floor_tick(t: datetime) -> datetime:
    return datetime.fromtimestamp(math.floor(t.timestamp() / 900) * 900, UTC)


def _day_ticks(d: date, tz: ZoneInfo) -> list[datetime]:
    start, end = local_day_bounds(d, tz)
    return [start + TICK * i for i in range(int((end - start) / TICK))]


def plan_study_blocks(
    items: list[PlanItem],
    prefs: PlanPrefs,
    tz: ZoneInfo,
    now: datetime,
    busy: list[tuple[datetime, datetime]],
    kept: list[tuple[datetime, datetime]] | None = None,
) -> PlanResult:
    """Place study blocks for `items` around `busy` time (classes, exams) and `kept` blocks (accepted earlier)."""
    res = PlanResult()
    now_tick = datetime.fromtimestamp(math.ceil(now.timestamp() / 900) * 900, UTC)
    occupied: set[datetime] = set()
    day_used: dict[date, int] = defaultdict(int)

    def mark(start: datetime, end: datetime, count_day: bool) -> None:
        t = _floor_tick(start)
        while t < end:
            occupied.add(t)
            if count_day:
                day_used[t.astimezone(tz).date()] += 1
            t += TICK

    for s, e in busy:
        mark(s, e, False)
    for s, e in kept or []:
        mark(s, e, True)

    max_ticks_day = int(prefs.daily_max_hours * 4)
    block_ticks = max(1, prefs.block_minutes // 15)
    window_start_min = prefs.window_start.hour * 60 + prefs.window_start.minute
    window_end_min = (prefs.window_end.hour * 60 + prefs.window_end.minute) or 1440

    def free(t: datetime) -> bool:
        if t < now_tick or t in occupied:
            return False
        local = t.astimezone(tz)
        minute = local.hour * 60 + local.minute
        if local.weekday() not in prefs.study_days or minute < window_start_min or minute + 15 > window_end_min:
            return False
        return not in_quiet_hours(local.time(), prefs.quiet_start, prefs.quiet_end)

    first_day = now_tick.astimezone(tz).date()
    for it in sorted(items, key=lambda i: i.due_at):
        need = math.ceil(max(0.0, it.remaining_hours) * 4)
        if need == 0:
            continue
        limit = it.due_at - timedelta(hours=prefs.buffer_hours)
        if limit <= now_tick:
            limit = it.due_at
            res.notes.append(f"Not enough time left for a buffer before {it.title}.")
        day = limit.astimezone(tz).date()
        while need > 0 and day >= first_day:
            ticks = [t for t in _day_ticks(day, tz) if t + TICK <= limit]
            i = len(ticks) - 1
            while need > 0 and i >= 0 and day_used[day] < max_ticks_day:
                want = min(block_ticks, need, max_ticks_day - day_used[day])
                j = i - want + 1
                contiguous = j >= 0 and ticks[i] - ticks[j] == TICK * (want - 1)
                if contiguous and all(free(ticks[k]) for k in range(j, i + 1)):
                    start, end = ticks[j], ticks[i] + TICK
                    res.blocks.append((it.assessment_id, start, end))
                    mark(start, end, True)
                    need -= want
                    i = j - 2  # leave a 15-minute gap between blocks
                else:
                    i -= 1
            day -= timedelta(days=1)
        if need > 0:
            res.unscheduled[it.assessment_id] = need / 4
    res.blocks.sort(key=lambda b: b[1])
    return res
