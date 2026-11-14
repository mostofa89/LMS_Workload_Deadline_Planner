"""Personal workload dashboard (F11) and weekly workload heatmaps (F12)."""

# Workload use cases: a student's work items, weekly summary, heatmap,

from __future__ import annotations

import re
import uuid
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.controllers import workload_math
from app.controllers.constants import (
    WEEKDAYS,
)
from app.controllers.controllers import get_setting, record
from app.controllers.domains.discussions import _announcement_ui, visible_announcements
from app.controllers.formatting import (
    _gpa,
    _iso,
    _letter,
    initials_of,
)
from app.controllers.permissions import (
    Principal,
    guardian_fields,
    load_principal,
    require_student,
)
from app.controllers.queries import (
    _avg_score_pct,
    _coordinator_sections,
    _deadlines_in,
    _score_pct,
    _workload_prefs,
    _workload_students,
    active_guardian_links,
    current_term,
    load_users,
    student_items,
    student_items_many,
)
from app.controllers.services import ai
from app.controllers.services import workload as workload_engine
from app.controllers.workload_math import WorkItem
from app.models.models import (
    Assessment,
    AttendanceRecord,
    Enrollment,
    Grade,
    Section,
    Submission,
    User,
)
from app.utils import (
    NotFound,
    ValidationFailed,
    utcnow,
    zone,
)


# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
def week_summary(
    db: Session,
    student: User,
    week_of: date | None = None,
    extra: list[WorkItem] | None = None,
    include_submitted: bool = False,
    exclude_ids: set[uuid.UUID] | None = None,
    items: list[WorkItem] | None = None,
) -> dict[str, Any]:
    """`items` may be preloaded for a wider range (heatmap); otherwise loaded here."""
    tz = zone(student.timezone)
    inst = student.institution_id
    today = utcnow().astimezone(tz).date()
    ws = workload_math.week_start(week_of or today)
    we = ws + timedelta(days=7)
    start = datetime.combine(ws, datetime.min.time(), tzinfo=tz).astimezone(workload_math.WORKLOAD_CALC_UTC)
    end = datetime.combine(we, datetime.min.time(), tzinfo=tz).astimezone(workload_math.WORKLOAD_CALC_UTC)
    spread = int(get_setting(db, inst, "workload.spread_days"))
    if items is None:
        items = student_items(
            db,
            student,
            start - timedelta(days=1),
            end,
            include_submitted=include_submitted,
            extra=extra,
            exclude_ids=exclude_ids,
        )
    daily = workload_engine.daily_hours(items, spread, tz)
    prefs = _workload_prefs(db, student.id)
    thresholds = get_setting(db, inst, "workload.thresholds")
    dthresholds = get_setting(db, inst, "workload.daily_thresholds")
    hours = sum(h for d, h in daily.items() if ws <= d < we)
    ratio = hours / prefs.available_hours_per_week if prefs.available_hours_per_week else 0.0
    days = []
    for i in range(7):
        d = ws + timedelta(days=i)
        h = daily.get(d, 0.0)
        r = h / prefs.daily_available_hours if prefs.daily_available_hours else 0.0
        days.append(
            {"date": d, "hours": round(h, 2), "ratio": round(r, 3), "level": workload_math.level_for(r, dthresholds)}
        )
    majors_due = [it for it in items if it.major and start <= it.due_at < end]
    return {
        "week_start": ws,
        "hours": round(hours, 2),
        "available_hours": prefs.available_hours_per_week,
        "ratio": round(ratio, 4),
        "level": workload_math.level_for(ratio, thresholds),
        "by_course": {k: round(v, 2) for k, v in workload_engine.daily_by_course(items, spread, tz, ws, we).items()},
        "days": days,
        "major_due_count": len(majors_due),
        "stacked": len(majors_due) >= 2,
        "timezone": student.timezone,
    }


# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
def dashboard(db: Session, student: User) -> dict[str, Any]:
    tz = zone(student.timezone)
    now = utcnow()
    inst = student.institution_id
    upcoming = student_items(db, student, now - timedelta(days=60), now + timedelta(days=7), include_submitted=True)
    next7 = sorted(
        [it for it in upcoming if now <= it.due_at < now + timedelta(days=7) and it.source == "assessment"],
        key=lambda it: it.due_at,
    )
    overdue = sorted(
        [it for it in upcoming if it.due_at < now and not it.submitted and it.source == "assessment"],
        key=lambda it: it.due_at,
    )
    week = week_summary(db, student)
    # Progress: assessments due so far this term window (last 120 days) submitted vs due.
    term_items = student_items(db, student, now - timedelta(days=120), now, include_submitted=True)
    due_so_far = [it for it in term_items if it.source == "assessment" and it.due_at < now]
    done = sum(1 for it in due_so_far if it.submitted)
    actions = suggested_actions(week, next7, overdue, tz)
    return {
        "greeting_name": student.full_name.split(" ")[0],
        "timezone": student.timezone,
        "week": week,
        "next_7_days": [_item_out(it) for it in next7],
        "overdue": [_item_out(it) for it in overdue],
        "progress": {"submitted": done, "due": len(due_so_far)},
        "suggested_actions": actions,
        "leaderboards_enabled": bool(get_setting(db, inst, "features.leaderboards")),
    }


def _item_out(it: WorkItem) -> dict[str, Any]:
    return {
        "source": it.source,
        "id": str(it.id),
        "title": it.title,
        "course_code": it.course_code,
        "kind": it.kind,
        "weight": it.weight,
        "due_at": it.due_at,
        "effort_hours": it.effort_hours,
        "submitted": it.submitted,
        "major": it.major,
    }


def suggested_actions(
    week: dict[str, Any], next7: list[WorkItem], overdue: list[WorkItem], tz: ZoneInfo
) -> list[dict[str, str]]:
    """Rule-based and explainable. Each action carries its 'why'."""
    out: list[dict[str, str]] = []
    for it in overdue[:2]:
        out.append(
            {
                "action": f"Submit {it.title} or request an extension",
                "why": "It's past its due date and nothing has been submitted.",
            }
        )
    if week["level"] in ("heavy", "overloaded"):
        pending = [it for it in next7 if not it.submitted]
        if pending:
            big = max(pending, key=lambda it: it.effort_hours)
            out.append(
                {
                    "action": f"Start {big.title} today",
                    "why": f"Your week is {week['level']} and this is your largest task due soon.",
                }
            )
    if week.get("stacked"):
        out.append(
            {"action": "Check your study plan for this week", "why": "Two or more major assessments are due this week."}
        )
    if not out and next7:
        out.append({"action": f"Plan time for {next7[0].title}", "why": "It's your next deadline."})
    return out


# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
def _month_range(month: str | None, today: date) -> tuple[date, date]:
    """First day of a "YYYY-MM" month and of the month after it (the current month when not given)."""
    if month is None:
        first = today.replace(day=1)
    else:
        m = re.fullmatch(r"(\d{4})-(0[1-9]|1[0-2])", month)
        if m is None or abs(int(m.group(1)) - today.year) > 5:
            raise ValidationFailed("Choose a month like 2026-11.", code="BAD_MONTH")
        first = date(int(m.group(1)), int(m.group(2)), 1)
    return first, (first.replace(day=28) + timedelta(days=4)).replace(day=1)


def ui_workload_cells(db: Session, p: Principal, weeks: int = 4) -> list[dict[str, Any]]:
    """Per day for `weeks` weeks from this Monday: estimated study hours (the caller's own, or the mean
    over students in the caller's sections) and the deadlines falling on that day."""
    ws = workload_math.week_start(utcnow().astimezone(zone(p.user.timezone)).date())
    days = [ws + timedelta(days=i) for i in range(7 * weeks)]
    return _workload_day_rows(db, p, _workload_students(db, p), days)


def _workload_day_rows(db: Session, p: Principal, students: list[User], days: list[date]) -> list[dict[str, Any]]:
    tz = zone(p.user.timezone)
    ws = days[0]
    start = datetime.combine(ws, time(0), tzinfo=tz)
    end = datetime.combine(days[-1] + timedelta(days=1), time(0), tzinfo=tz)
    inst = p.institution_id
    spread = int(get_setting(db, inst, "workload.spread_days"))
    dth = get_setting(db, inst, "workload.daily_thresholds")
    hours: dict[date, float] = defaultdict(float)
    ratio: dict[date, float] = defaultdict(float)
    due: dict[date, dict[uuid.UUID, tuple[str, str]]] = defaultdict(dict)
    items_by_student = student_items_many(db, students, start - timedelta(days=1), end, include_submitted=False)
    for s in students:
        items = items_by_student[s.id]
        daily = workload_engine.daily_hours(items, spread, tz)
        avail = _workload_prefs(db, s.id).daily_available_hours or 4.0
        for d in days:
            hours[d] += daily.get(d, 0.0)
            ratio[d] += daily.get(d, 0.0) / avail
        for it in items:
            dd = it.due_at.astimezone(tz).date()
            if ws <= dd <= days[-1]:
                due[dd][it.id] = (it.title, it.course_code)
    n = max(1, len(students))
    return [
        {
            "date": d.isoformat(),
            "day": WEEKDAYS[d.weekday()],
            "hours": round(hours[d] / n, 1),
            "assignments": len(due[d]),
            "courses": sorted({c for _, c in due[d].values()}),
            "deadlines": [t for t, _ in due[d].values()],
            "level": workload_math.level_for(ratio[d] / n, dth),
        }
        for d in days
    ]


def _period_scores(db: Session, student_id: uuid.UUID, periods: int, days: int) -> list[float]:
    """Average grade % per period (oldest first), carrying the previous value through empty periods."""
    now = utcnow()
    out: list[float] = []
    last = 0.0
    for i in range(periods, 0, -1):
        v = db.scalar(
            _avg_score_pct().where(
                Submission.student_id == student_id,
                Grade.graded_at >= now - timedelta(days=days * i),
                Grade.graded_at < now - timedelta(days=days * (i - 1)),
            )
        )
        last = round(float(v), 1) if v is not None else last
        out.append(last)
    return out


def _student_overall(db: Session, sid: uuid.UUID) -> tuple[float | None, float | None]:
    score = db.scalar(_avg_score_pct().where(Submission.student_id == sid))
    total, present = db.execute(
        select(func.count(), func.count().filter(AttendanceRecord.status.in_(("present", "late", "excused")))).where(
            AttendanceRecord.student_id == sid
        )
    ).one()
    return (round(float(score), 1) if score is not None else None, round(100.0 * present / total, 1) if total else None)


# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
def ui_parent_summary(db: Session, p: Principal) -> dict[str, Any]:
    p.require("guardian.read_linked")
    link = db.scalar(active_guardian_links(p.id))
    if link is None:
        raise NotFound("No active link to a student yet. Ask the student for an invite code.")
    fields = guardian_fields(db, p, link.student_id) or set()
    s = db.get(User, link.student_id)
    assert s is not None
    term = current_term(db, s.institution_id)
    wd = dashboard(db, s)
    out: dict[str, Any] = {
        "student": {
            "name": s.full_name,
            "studentId": s.external_id or "",
            "program": s.department or "",
            "semester": term.name if term else "",
            "year": f"{term.start_date.year} / {term.start_date.year + 1}" if term else "",
            "avatarInitials": s.avatar_initials or initials_of(s.full_name),
        },
        "permittedFields": sorted(fields),
        "privacyNote": "You see only what the student and the institution have authorized. Study logs and risk "
        "information are never shared with guardians.",
        "gpa": None,
        "gpaTrend": [],
        "attendance": None,
        "assignmentsCompleted": None,
        "assignmentsTotal": None,
        "courseProgress": [],
        "upcomingDeadlines": [],
        "announcements": [],
        "weeklyActivity": [],
        "workloadLevel": wd["week"]["level"] if "workload_level" in fields else None,
    }
    secs = list(
        db.scalars(
            select(Section)
            .join(Enrollment, Enrollment.section_id == Section.id)
            .where(Enrollment.student_id == s.id, Enrollment.status == "active")
        )
    )
    if "grades" in fields:
        overall, _ = _student_overall(db, s.id)
        out["gpa"] = _gpa(overall or 0)
        out["gpaTrend"] = [_gpa(x) for x in _period_scores(db, s.id, 6, 30)]
    if "submission_status" in fields:
        out["assignmentsCompleted"] = wd["progress"]["submitted"]
        out["assignmentsTotal"] = wd["progress"]["due"]
        for sec in secs:
            n = (
                db.scalar(
                    select(func.count()).where(
                        Assessment.section_id == sec.id,
                        Assessment.state == "published",
                        Assessment.canceled_at.is_(None),
                    )
                )
                or 0
            )
            done = (
                db.scalar(
                    select(func.count())
                    .select_from(Submission)
                    .join(Assessment, Assessment.id == Submission.assessment_id)
                    .where(Assessment.section_id == sec.id, Submission.student_id == s.id)
                )
                or 0
            )
            score = _score_pct(db, sec.id, s.id) if "grades" in fields else None
            out["courseProgress"].append(
                {
                    "code": sec.course.code,
                    "name": sec.course.title,
                    "color": sec.course.color,
                    "grade": _letter(score) or "—",
                    "progress": round(100 * done / n) if n else 0,
                }
            )
    if "deadlines" in fields:
        out["upcomingDeadlines"] = [
            {
                "title": i["title"],
                "course": i["course_code"],
                "dueAt": _iso(i["due_at"]),
                "submitted": bool(i["submitted"]),
            }
            for i in wd["next_7_days"]
        ]
        now = utcnow()
        sp = load_principal(db, s, None)
        out["announcements"] = [_announcement_ui(db, x, now) for x in visible_announcements(db, sp)[:5]]
    return out


# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
def guardian_view(db: Session, p: Principal, student_id: uuid.UUID) -> dict[str, Any]:
    """What a guardian may see about one linked student: only fields on the link that are also within the
    institution's policy ceiling. Audited."""
    fields = guardian_fields(db, p, student_id)
    if fields is None:
        raise NotFound()
    student = db.get(User, student_id)
    if student is None:
        raise NotFound()
    out: dict[str, Any] = {"student_id": student.id, "student_name": student.full_name, "fields": sorted(fields)}
    dash = dashboard(db, student)
    if "deadlines" in fields:
        out["deadlines"] = [
            {"title": it["title"], "course_code": it["course_code"], "due_at": it["due_at"]}
            for it in dash["next_7_days"]
        ]
    if "workload_level" in fields:
        out["workload_level"] = dash["week"]["level"]
    if "submission_status" in fields:
        out["submission_status"] = {
            "submitted": dash["progress"]["submitted"],
            "due": dash["progress"]["due"],
            "overdue": len(dash["overdue"]),
        }
    record(
        db,
        "read.guardian_view",
        category="read",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="user",
        target_id=student_id,
        ip=p.ip,
        summary="Guardian viewed linked student",
        meta={"fields": sorted(fields)},
    )
    return out


# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
def ui_parent_summary_audited(db: Session, p: Principal) -> dict[str, Any]:
    out = ui_parent_summary(db, p)
    record(
        db,
        "guardian.viewed_summary",
        category="read",
        actor_id=p.id,
        institution_id=p.institution_id,
        ip=p.ip,
        summary="Guardian viewed linked student",
        meta={"fields": out["permittedFields"]},
    )
    return out


# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
def heatmap(db: Session, student: User, weeks: int = 6, start: date | None = None) -> dict[str, Any]:
    tz = zone(student.timezone)
    today = utcnow().astimezone(tz).date()
    ws = workload_math.week_start(start or today)
    # One item load for the whole range; each week is then computed in memory.
    start_dt = datetime.combine(ws, datetime.min.time(), tzinfo=tz).astimezone(
        workload_math.WORKLOAD_CALC_UTC
    ) - timedelta(days=1)
    end_dt = datetime.combine(ws + timedelta(weeks=weeks), datetime.min.time(), tzinfo=tz).astimezone(
        workload_math.WORKLOAD_CALC_UTC
    )
    items = student_items(db, student, start_dt, end_dt, include_submitted=False)
    out = [week_summary(db, student, ws + timedelta(weeks=i), items=items) for i in range(weeks)]
    return {
        "weeks": out,
        "timezone": student.timezone,
        "thresholds": get_setting(db, student.institution_id, "workload.thresholds"),
    }


# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
def cohort_heatmap(
    db: Session, section_ids: list[uuid.UUID], weeks: int, start: date, tz_name: str, inst: uuid.UUID
) -> dict[str, Any]:
    """Aggregated per-day load across students of the given sections.
    Groups smaller than `analytics.min_cohort_size` are suppressed."""
    min_n = int(get_setting(db, inst, "analytics.min_cohort_size"))
    student_ids = list(
        db.scalars(
            select(Enrollment.student_id)
            .where(Enrollment.section_id.in_(section_ids), Enrollment.status == "active")
            .distinct()
        )
    )
    n = len(student_ids)
    ws = workload_math.week_start(start)
    if n < min_n:
        return {
            "suppressed": True,
            "cohort_size": n,
            "min_cohort_size": min_n,
            "weeks": [],
            "reason": f"Fewer than {min_n} students; details are hidden to protect privacy.",
        }
    thresholds = get_setting(db, inst, "workload.thresholds")
    weeks_out: list[dict[str, Any]] = []
    per_week_levels: dict[int, dict[str, int]] = defaultdict(lambda: dict.fromkeys(workload_math.LEVELS, 0))
    per_week_hours: dict[int, list[float]] = defaultdict(list)
    per_day_hours: dict[date, list[float]] = defaultdict(list)
    # One item load for every student and the whole range; weeks are then computed in memory.
    tz = zone(tz_name)
    range_start = datetime.combine(ws, datetime.min.time(), tzinfo=tz).astimezone(
        workload_math.WORKLOAD_CALC_UTC
    ) - timedelta(days=2)
    range_end = datetime.combine(ws + timedelta(weeks=weeks), datetime.min.time(), tzinfo=tz).astimezone(
        workload_math.WORKLOAD_CALC_UTC
    ) + timedelta(days=2)
    students = load_users(db, student_ids)
    items_by_student = student_items_many(db, students, range_start, range_end, include_submitted=True)
    for student in students:
        for i in range(weeks):
            s = week_summary(
                db, student, ws + timedelta(weeks=i), include_submitted=True, items=items_by_student[student.id]
            )
            per_week_levels[i][s["level"]] += 1
            per_week_hours[i].append(s["hours"])
            for d in s["days"]:
                per_day_hours[d["date"]].append(d["hours"])
    for i in range(weeks):
        w0 = ws + timedelta(weeks=i)
        hrs = per_week_hours[i]
        weeks_out.append(
            {
                "week_start": w0,
                "median_hours": workload_math.percentile(hrs, 50),
                "p90_hours": workload_math.percentile(hrs, 90),
                "levels": per_week_levels[i],
                "overloaded_share": round(per_week_levels[i]["overloaded"] / n, 4) if n else 0,
                "days": [
                    {
                        "date": w0 + timedelta(days=k),
                        "mean_hours": round(sum(per_day_hours[w0 + timedelta(days=k)]) / n, 2),
                    }
                    for k in range(7)
                ],
            }
        )
    return {
        "suppressed": False,
        "cohort_size": n,
        "min_cohort_size": min_n,
        "weeks": weeks_out,
        "thresholds": thresholds,
        "timezone": tz_name,
    }


# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
def ui_workload_calendar(db: Session, p: Principal, month: str | None = None) -> dict[str, Any]:
    """One calendar month, day by day: estimated study hours and the deadlines on each day."""
    tz = zone(p.user.timezone)
    first, nxt = _month_range(month, utcnow().astimezone(tz).date())
    days = [first + timedelta(days=i) for i in range((nxt - first).days)]
    students = _workload_students(db, p)
    return {"month": f"{first:%Y-%m}", "students": len(students), "days": _workload_day_rows(db, p, students, days)}


def _week_start_of(raw: str | None, today: date) -> date:
    """Monday of the week holding `raw` (YYYY-MM-DD), or of this week when not given or empty."""
    if not raw:
        return workload_math.week_start(today)
    try:
        d = date.fromisoformat(raw)
    except ValueError as exc:
        raise ValidationFailed("Choose a week like 2026-11-09.", code="BAD_WEEK") from exc
    if abs((d - today).days) > 5 * 366:
        raise ValidationFailed("Choose a week within five years of today.", code="BAD_WEEK")
    return workload_math.week_start(d)


# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
def ui_workload_week(db: Session, p: Principal, week: str | None = None) -> dict[str, Any]:
    """Course x weekday (Mon..Sun) for one week: estimated study hours spread over the days before each
    deadline (the caller's own, or the mean over students in the caller's sections), and the deadlines
    falling on each day."""
    students = _workload_students(db, p)
    tz = zone(p.user.timezone)
    ws = _week_start_of(week, utcnow().astimezone(tz).date())
    days = [ws + timedelta(days=i) for i in range(7)]
    spread = int(get_setting(db, p.institution_id, "workload.spread_days"))
    start = datetime.combine(ws, time(0), tzinfo=tz)
    # Work due up to `spread` days after the week can already need hours inside it.
    end = datetime.combine(ws + timedelta(days=7 + max(spread, 0)), time(0), tzinfo=tz)
    hours: dict[str, list[float]] = defaultdict(lambda: [0.0] * 7)
    due: dict[str, list[set[Any]]] = defaultdict(lambda: [set() for _ in range(7)])
    items_by_student = student_items_many(db, students, start, end, include_submitted=False)
    for s in students:
        for it in items_by_student[s.id]:
            for d, h in workload_engine.distribute(it.effort_hours, it.due_at, it.release_at, spread, tz).items():
                if ws <= d < ws + timedelta(days=7):
                    hours[it.course_code][(d - ws).days] += h
            dd = it.due_at.astimezone(tz).date()
            if ws <= dd < ws + timedelta(days=7):
                due[it.course_code][(dd - ws).days].add((it.id, it.title))
    n = max(1, len(students))
    codes = sorted(set(hours) | set(due))
    return {
        "weekStart": ws.isoformat(),
        "days": [d.isoformat() for d in days],
        "students": len(students),
        "rows": [
            {
                "course": c,
                "hours": [round(h / n, 1) for h in hours[c]],
                "deadlines": [sorted(t for _, t in x) for x in due[c]],
            }
            for c in codes
        ],
    }


# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
def ui_workload_monthly(db: Session, p: Principal) -> dict[str, Any]:
    """Course x month for the current calendar year: estimated study hours of the work due in each
    month (the caller's own, or the mean over students in the caller's sections) and how many
    deadlines fall in it."""
    students = _workload_students(db, p)
    tz = zone(p.user.timezone)
    year = utcnow().astimezone(tz).year
    start, end = datetime(year, 1, 1, tzinfo=tz), datetime(year + 1, 1, 1, tzinfo=tz)
    hours: dict[str, list[float]] = defaultdict(lambda: [0.0] * 12)
    due: dict[str, list[set[Any]]] = defaultdict(lambda: [set() for _ in range(12)])
    items_by_student = student_items_many(db, students, start, end, include_submitted=True)
    for s in students:
        for it in items_by_student[s.id]:
            local = it.due_at.astimezone(tz)
            if local.year != year:
                continue
            hours[it.course_code][local.month - 1] += float(it.effort_hours or 0)
            due[it.course_code][local.month - 1].add(it.id)
    n = max(1, len(students))
    return {
        "year": year,
        "students": len(students),
        "rows": [
            {
                "course": code,
                "hours": [round(h / n, 1) for h in hours[code]],
                "deadlines": [len(x) for x in due[code]],
            }
            for code in sorted(hours)
        ],
    }


# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
def ui_coordinator_heatmap(db: Session, p: Principal, week: str | None = None) -> list[dict[str, Any]]:
    """Per course: deadlines on each day of one week (`days`, Mon..Sun; this week unless `week` is given,
    reported as `weekStart`) and in each month of that week's calendar year (`months`)."""
    secs = _coordinator_sections(db, p)
    tz = zone(p.user.timezone)
    ws = _week_start_of(week, utcnow().astimezone(tz).date())
    start = datetime.combine(ws, time(0), tzinfo=tz)
    rows: dict[str, dict[str, Any]] = {}
    for sec in db.scalars(select(Section).where(Section.id.in_(secs))):
        rows.setdefault(sec.course.code, {"course": sec.course.code, "color": sec.course.color, "days": [0] * 7})
    for a, c in _deadlines_in(db, secs, start, start + timedelta(days=7)):
        rows[c.code]["days"][(a.due_at.astimezone(tz).date() - ws).days] += 1
    # Month-by-month view of the calendar year (Jan..Dec), for the course x month heatmap.
    year = ws.year
    for r in rows.values():
        r["months"], r["year"], r["weekStart"] = [0] * 12, year, ws.isoformat()
    y0 = datetime(year, 1, 1, tzinfo=tz)
    for a, c in _deadlines_in(db, secs, y0, datetime(year + 1, 1, 1, tzinfo=tz)):
        rows[c.code]["months"][a.due_at.astimezone(tz).month - 1] += 1
    return sorted(rows.values(), key=lambda r: r["course"])


def ui_coordinator_calendar(db: Session, p: Principal, month: str | None = None) -> dict[str, Any]:
    """One calendar month, day by day: the deadlines of the caller's coordinated courses."""
    secs = _coordinator_sections(db, p)
    tz = zone(p.user.timezone)
    first, nxt = _month_range(month, utcnow().astimezone(tz).date())
    by_day: dict[date, list[dict[str, str]]] = defaultdict(list)
    start, end = datetime.combine(first, time(0), tzinfo=tz), datetime.combine(nxt, time(0), tzinfo=tz)
    for a, c in _deadlines_in(db, secs, start, end):
        by_day[a.due_at.astimezone(tz).date()].append({"course": c.code, "title": a.title, "kind": a.kind})
    return {
        "month": f"{first:%Y-%m}",
        "days": [
            {
                "date": (d := first + timedelta(days=i)).isoformat(),
                "count": len(by_day[d]),
                "items": sorted(by_day[d], key=lambda x: (x["course"], x["title"]))[:12],
            }
            for i in range((nxt - first).days)
        ],
    }


# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
def student_workload_heatmap(db: Session, p: Principal, student_id: uuid.UUID, weeks: int) -> dict[str, Any]:
    """One student's cross-course workload: the student, or their assigned advisor if the student allows
    detail. Viewing someone else's workload is audited. Staff see aggregates instead."""

    require_student(db, p, student_id, None, detail=True)
    student = db.get(User, student_id)
    assert student is not None
    if student_id != p.id:
        record(
            db,
            "read.student_workload",
            category="read",
            actor_id=p.id,
            institution_id=p.institution_id,
            target_type="user",
            target_id=student_id,
            ip=p.ip,
            summary="Viewed a student's workload",
        )
    return heatmap(db, student, weeks)


# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
def workload_summary(db: Session, user: User) -> dict[str, Any]:
    """AI (or rule-based) summary of the student's current week and the next 7 days of work."""
    dash = dashboard(db, user)
    return ai.summarize_workload(db, user, dash["week"], dash["next_7_days"])
