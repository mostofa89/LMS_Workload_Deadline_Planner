"""Workload engine: spreads effort over days, daily/course hour totals and the study-block planner
(pure, no database)."""

# Study-plan scheduler (pure function).
#
# Rules (documented in-product):
# 1. Items are processed earliest-deadline-first.
# 2. Each item's remaining hours are placed *backward* from (due - buffer):
#    the latest free slot that fits is used first, so work lands close to,
#    but safely before, the deadline. If the buffer leaves no room, the
#    deadline itself is the limit and the plan says so.
# 3. A slot is free when it is: on a chosen study day, inside the study
#    window, outside quiet hours, not overlapping a class meeting or another
#    kept block, and in the future.
# 4. No day exceeds the student's daily available hours (kept blocks count).
# 5. Blocks are `block_minutes` long (the last one may be shorter, in 15-minute
#    steps). Hours that can't be placed are reported as unscheduled.

from __future__ import annotations

import math
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.controllers.workload_math import (
    STUDY_SCHEDULER_UTC,
    TICK,
    WORKLOAD_CALC_UTC,
    PlanItem,
    PlanPrefs,
    PlanResult,
    WorkItem,
    local_day_bounds,
)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def daily_by_course(items: list[WorkItem], spread_days: int, tz: ZoneInfo, start: date, end: date) -> dict[str, float]:
    acc: dict[str, float] = defaultdict(float)
    for it in items:
        for d, h in distribute(it.effort_hours, it.due_at, it.release_at, spread_days, tz).items():
            if start <= d < end:
                acc[it.course_code] += h
    return dict(acc)


# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
def distribute(
    effort_hours: float, due_at: datetime, release_at: datetime | None, spread_days: int, tz: ZoneInfo
) -> dict[date, float]:
    if effort_hours <= 0:
        return {}
    due_at = due_at.astimezone(WORKLOAD_CALC_UTC)
    window_start = due_at - timedelta(days=spread_days)
    if release_at is not None and release_at.astimezone(WORKLOAD_CALC_UTC) > window_start:
        window_start = release_at.astimezone(WORKLOAD_CALC_UTC)
    if window_start >= due_at:
        return {due_at.astimezone(tz).date(): effort_hours}
    total = (due_at - window_start).total_seconds()
    out: dict[date, float] = {}
    d = window_start.astimezone(tz).date()
    last = due_at.astimezone(tz).date()
    while d <= last:
        ds, de = local_day_bounds(d, tz)
        overlap = (min(de, due_at) - max(ds, window_start)).total_seconds()
        if overlap > 0:
            out[d] = out.get(d, 0.0) + effort_hours * overlap / total
        d += timedelta(days=1)
    return out


# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
def daily_hours(items: list[WorkItem], spread_days: int, tz: ZoneInfo) -> dict[date, float]:
    acc: dict[date, float] = defaultdict(float)
    for it in items:
        for d, h in distribute(it.effort_hours, it.due_at, it.release_at, spread_days, tz).items():
            acc[d] += h
    return dict(acc)


def _in_quiet(t: time, qs: time | None, qe: time | None) -> bool:
    if qs is None or qe is None or qs == qe:
        return False
    return qs <= t < qe if qs < qe else (t >= qs or t < qe)


def _day_ticks(d: date, tz: ZoneInfo) -> list[datetime]:
    start = datetime.combine(d, time(0), tzinfo=tz).astimezone(STUDY_SCHEDULER_UTC)
    end = datetime.combine(d + timedelta(days=1), time(0), tzinfo=tz).astimezone(STUDY_SCHEDULER_UTC)
    out, t = [], start
    while t < end:
        out.append(t)
        t += TICK
    return out


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
def plan(
    items: list[PlanItem],
    prefs: PlanPrefs,
    tz: ZoneInfo,
    now: datetime,
    busy: list[tuple[datetime, datetime]],
    kept: list[tuple[datetime, datetime]] | None = None,
) -> PlanResult:
    kept = kept or []
    res = PlanResult()
    now_tick = datetime.fromtimestamp(math.ceil(now.timestamp() / 900) * 900, STUDY_SCHEDULER_UTC)
    occupied: set[datetime] = set()
    day_used: dict[date, int] = {}

    def mark(s: datetime, e: datetime, count_day: bool) -> None:
        t = datetime.fromtimestamp(math.floor(s.timestamp() / 900) * 900, STUDY_SCHEDULER_UTC)
        while t < e:
            occupied.add(t)
            if count_day:
                d = t.astimezone(tz).date()
                day_used[d] = day_used.get(d, 0) + 1
            t += TICK

    for s, e in busy:
        mark(s, e, False)
    for s, e in kept:
        mark(s, e, True)
    max_ticks_day = int(prefs.daily_max_hours * 4)
    block_ticks = max(1, prefs.block_minutes // 15)

    ws_min = prefs.window_start.hour * 60 + prefs.window_start.minute
    we_min = (prefs.window_end.hour * 60 + prefs.window_end.minute) or 1440

    def free(t: datetime) -> bool:
        if t < now_tick or t in occupied:
            return False
        lt = t.astimezone(tz)
        if lt.weekday() not in prefs.study_days:
            return False
        start_min = lt.hour * 60 + lt.minute
        if start_min < ws_min or start_min + 15 > we_min:
            return False
        return not _in_quiet(lt.time(), prefs.quiet_start, prefs.quiet_end)

    for it in sorted(items, key=lambda i: i.due_at):
        need = math.ceil(max(0.0, it.remaining_hours) * 4)
        if need == 0:
            continue
        limit = it.due_at - timedelta(hours=prefs.buffer_hours)
        if limit <= now_tick:
            limit = it.due_at
            res.notes.append(f"Not enough time left for a buffer before {it.title}.")
        d = limit.astimezone(tz).date()
        first_day = now_tick.astimezone(tz).date()
        while need > 0 and d >= first_day:
            ticks = [t for t in _day_ticks(d, tz) if t + TICK <= limit]
            i = len(ticks) - 1
            while need > 0 and i >= 0 and day_used.get(d, 0) < max_ticks_day:
                want = min(block_ticks, need, max_ticks_day - day_used.get(d, 0))
                j = i - want + 1
                if j >= 0 and ticks[i] - ticks[j] == TICK * (want - 1) and all(free(ticks[k]) for k in range(j, i + 1)):
                    s, e = ticks[j], ticks[i] + TICK
                    res.blocks.append((it.assessment_id, s, e))
                    mark(s, e, True)
                    need -= want
                    i = j - 2  # leave a 15-minute gap between blocks
                else:
                    i -= 1
            d -= timedelta(days=1)
        if need > 0:
            res.unscheduled[it.assessment_id] = need / 4
    res.blocks.sort(key=lambda b: b[1])
    return res
