"""A student's workload week and personal dashboard (feature 11), the workload numbers behind the heatmap (feature 12)
and the notifications and reminders shown there (feature 17).
"""

from __future__ import annotations

import math
import re
import uuid
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta, timezone
from typing import Any, TypeVar
from zoneinfo import ZoneInfo

from sqlalchemy import Select, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.config import get_settings
from app.controllers.courses import HIDDEN_STATES
from app.controllers.security import (
    LOCKED_TEMPLATE_KINDS,
    NOTIFICATION_TEMPLATES,
    TEMPLATE_FIELDS,
    TEMPLATE_MAX_LEN,
    NotFound,
    PermissionDenied,
    Principal,
    ValidationFailed,
    deliver_email,
    enrolled_section_ids_stmt,
    format_when,
    get_setting,
    html_wrapper,
    institution_settings,
    is_major,
    iso,
    parse_hhmm,
    relative_offset,
    render_template,
    reset_setting,
    section_ids_stmt,
    set_setting,
    template_placeholders,
    validate_template_overrides,
    zone,
)
from app.database import Base, utcnow
from app.models import (
    AdvisorAssignment,
    Assessment,
    BoardMember,
    Course,
    DueDateOverride,
    EffortLog,
    Enrollment,
    Grade,
    GuardianLink,
    Institution,
    Notification,
    NotificationDelivery,
    ProjectBoard,
    ProjectCard,
    Role,
    Section,
    Submission,
    TimeEntry,
    User,
    UserPreferences,
    UserRole,
)
from app.views.schemas import (
    CourseWorkloadBreakdown,
    DashboardDeadlineItem,
    PersonalDashboardOut,
    Principal as SignedInUser,
)


# ==================================================================================================
# Workload and study-planner calculations, without the database (features 11, 12 and 14). Effort is
# spread evenly from the later of the release date and `spread_days` before the due date, up to the
# due date, and counted for each local calendar day it overlaps. An empty window puts all of it on
# the due day. The planner works in ticks of 15 minutes. It takes the earliest deadline first and
# fills free ticks backwards from a safe time before the deadline.
# ==================================================================================================


LEVELS = ("light", "moderate", "heavy", "overloaded")
TICK = timedelta(minutes=15)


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


# ==================================================================================================
# Reads that several features share. They work in batches: one query for each table, never one for
# each student.
# ==================================================================================================


M = TypeVar("M", bound=Base)


def get_or_404(db: Session, model: type[M], obj_id: Any) -> M:
    obj = db.get(model, obj_id)
    if obj is None:
        raise NotFound()
    return obj


def load_users(db: Session, ids: list[uuid.UUID] | set[uuid.UUID]) -> dict[uuid.UUID, User]:
    """Users by id, with preferences, in one round trip."""
    if not ids:
        return {}
    stmt = select(User).where(User.id.in_(list(ids))).options(selectinload(User.preferences))
    return {u.id: u for u in db.scalars(stmt)}


def user_names(db: Session, ids: Iterable[uuid.UUID | None]) -> dict[uuid.UUID, str]:
    clean = [i for i in ids if i is not None]
    if not clean:
        return {}
    return dict(db.execute(select(User.id, User.full_name).where(User.id.in_(clean))).tuples().all())


def role_holders(db: Session, institution_id: uuid.UUID, role_key: str) -> list[User]:
    stmt = (
        select(User)
        .join(UserRole, UserRole.user_id == User.id)
        .join(Role, Role.id == UserRole.role_id)
        .where(User.institution_id == institution_id, Role.key == role_key, User.status == "active")
        .distinct()
    )
    return list(db.scalars(stmt))


def join_section_course(stmt: Select[Any]) -> Select[Any]:
    """Join a select over Assessment to its section and course."""
    return stmt.join(Section, Section.id == Assessment.section_id).join(Course, Course.id == Section.course_id)


def students_in_sections(db: Session, section_ids: list[uuid.UUID] | set[uuid.UUID]) -> set[uuid.UUID]:
    if not section_ids:
        return set()
    stmt = select(Enrollment.student_id).where(
        Enrollment.section_id.in_(list(section_ids)), Enrollment.status == "active"
    )
    return set(db.scalars(stmt))


def linked_student(db: Session, guardian_id: uuid.UUID) -> User | None:
    sid = db.scalar(
        select(GuardianLink.student_id).where(GuardianLink.guardian_id == guardian_id, GuardianLink.status == "active")
    )
    return db.get(User, sid) if sid else None


def avg_score_pct_stmt() -> Select[Any]:
    """Average grade as a percentage of max marks (assessments with marks only)."""
    return (
        select(func.avg(Grade.adjusted_score * 100.0 / Assessment.max_marks))
        .select_from(Grade)
        .join(Submission, Submission.id == Grade.submission_id)
        .join(Assessment, Assessment.id == Submission.assessment_id)
        .where(Assessment.max_marks > 0)
    )


def effective_due(db: Session, a: Assessment, student_id: uuid.UUID) -> datetime:
    """The due date for one student: an approved extension (override) can only move it later."""
    override = db.scalar(
        select(DueDateOverride.due_at).where(
            DueDateOverride.assessment_id == a.id, DueDateOverride.student_id == student_id
        )
    )
    return max(a.due_at, override) if override is not None else a.due_at


def overrides_for(
    db: Session, student_ids: list[uuid.UUID], assessment_ids: list[uuid.UUID]
) -> dict[tuple[uuid.UUID, uuid.UUID], datetime]:
    """(student, assessment) -> override due date."""
    if not student_ids or not assessment_ids:
        return {}
    rows = db.execute(
        select(DueDateOverride.student_id, DueDateOverride.assessment_id, DueDateOverride.due_at).where(
            DueDateOverride.student_id.in_(student_ids), DueDateOverride.assessment_id.in_(assessment_ids)
        )
    )
    return {(sid, aid): due for sid, aid, due in rows}


def submissions_for(
    db: Session, student_ids: list[uuid.UUID], assessment_ids: list[uuid.UUID]
) -> dict[tuple[uuid.UUID, uuid.UUID], Submission]:
    """(student, assessment) -> submission."""
    if not student_ids or not assessment_ids:
        return {}
    stmt = select(Submission).where(
        Submission.student_id.in_(student_ids), Submission.assessment_id.in_(assessment_ids)
    )
    return {(s.student_id, s.assessment_id): s for s in db.scalars(stmt)}


def institution_timezone(db: Session, institution_id: uuid.UUID | None) -> str:
    return institution_settings(db, institution_id).get("timezone", "UTC")


def student_work_items(
    db: Session, students: list[User], start: datetime, end: datetime, *, include_submitted: bool = True
) -> dict[uuid.UUID, list[WorkItem]]:
    """Every student's work in [start, end): published, non-canceled assessments of their active sections (with
    their effective due date) plus their assigned board cards. One set of queries per institution.

    The window is widened by `workload.spread_days`, because work due after `end` still loads days inside it."""
    out: dict[uuid.UUID, list[WorkItem]] = {s.id: [] for s in students}
    by_institution: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    for s in students:
        by_institution[s.institution_id].append(s.id)
    for institution_id, ids in by_institution.items():
        min_weight = float(get_setting(db, institution_id, "clash.major_weight_min"))
        major_kinds = list(get_setting(db, institution_id, "clash.major_types"))
        query_end = end + timedelta(days=int(get_setting(db, institution_id, "workload.spread_days")))
        rows = db.execute(
            join_section_course(select(Assessment, Course.code, Course.id, Enrollment.student_id))
            .join(
                Enrollment,
                (Enrollment.section_id == Section.id)
                & Enrollment.student_id.in_(ids)
                & (Enrollment.status == "active"),
            )
            .where(
                Assessment.state == "published",
                Assessment.canceled_at.is_(None),
                Assessment.due_at < query_end + timedelta(days=60),  # overrides only move dates later
            )
        ).all()
        assessment_ids = list({a.id for a, *_ in rows})
        overrides = overrides_for(db, ids, assessment_ids)
        submitted = set(submissions_for(db, ids, assessment_ids))
        for a, code, course_id, sid in rows:
            override = overrides.get((sid, a.id))
            due = max(a.due_at, override) if override is not None else a.due_at
            done = (sid, a.id) in submitted
            if not (start <= due < query_end) or (done and not include_submitted):
                continue
            major = is_major(a.kind, float(a.weight), min_weight, major_kinds)
            out[sid].append(
                WorkItem(
                    "assessment",
                    a.id,
                    a.title,
                    code,
                    a.kind,
                    float(a.weight),
                    due,
                    a.release_at,
                    a.estimated_effort_hours,
                    done,
                    major,
                    course_id,
                )
            )
        cards = db.execute(
            select(ProjectCard, Course.code, Course.id, BoardMember.user_id)
            .join(ProjectBoard, ProjectBoard.id == ProjectCard.board_id)
            .join(BoardMember, (BoardMember.board_id == ProjectBoard.id) & BoardMember.user_id.in_(ids))
            .join(Section, Section.id == ProjectBoard.section_id)
            .join(Course, Course.id == Section.course_id)
            .where(ProjectCard.due_at.is_not(None), ProjectCard.due_at >= start, ProjectCard.due_at < query_end)
        ).all()
        for card, code, course_id, uid in cards:
            if card.assignee_id == uid:
                out[uid].append(
                    WorkItem(
                        "card",
                        card.id,
                        card.title,
                        code,
                        "task",
                        0.0,
                        card.due_at,
                        None,
                        card.estimated_hours,
                        False,
                        False,
                        course_id,
                    )
                )
    return out


def teaching(role_key: str = "instructor") -> Any:
    """(section_id, user_id) of everyone with this role in a section; for instructors also the section's main one."""
    rows: Any = (
        select(UserRole.scope_id.label("section_id"), UserRole.user_id)
        .join(Role, Role.id == UserRole.role_id)
        .where(Role.key == role_key, UserRole.scope_type == "section", UserRole.scope_id.is_not(None))
    )
    if role_key == "instructor":
        rows = rows.union(select(Section.id, Section.instructor_id).where(Section.instructor_id.is_not(None)))
    return rows.subquery()


# ==================================================================================================
# A student's workload, and the average of the students of a teacher or coordinator (features 11 and
# 12).
# ==================================================================================================


WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
WORKLOAD_STAFF_SAMPLE = 200  # staff views average over at most this many students


def workload_students(db: Session, p: Principal) -> list[User]:
    """A student sees their own workload; staff see students of the sections they read workload for."""
    if p.has_self("self.read") and "student" in p.role_keys:
        return [p.user]
    sections = list(db.scalars(section_ids_stmt(p, "workload.read")))
    if not sections:
        raise PermissionDenied()
    ids = list(
        db.scalars(
            select(Enrollment.student_id)
            .where(Enrollment.section_id.in_(sections), Enrollment.status == "active")
            .distinct()
            .limit(WORKLOAD_STAFF_SAMPLE)
        )
    )
    return list(load_users(db, ids).values())


def week_start_of(raw: str | None, today: date) -> date:
    """Monday of the week holding `raw` (YYYY-MM-DD), or of this week when not given."""
    if not raw:
        return week_start(today)
    try:
        day = date.fromisoformat(raw)
    except ValueError as exc:
        raise ValidationFailed("Choose a week like 2026-11-09.", code="BAD_WEEK") from exc
    if abs((day - today).days) > 5 * 366:
        raise ValidationFailed("Choose a week within five years of today.", code="BAD_WEEK")
    return week_start(day)


def month_range(raw: str | None, today: date) -> tuple[date, date]:
    """First day of a "YYYY-MM" month (this month when not given) and of the month after it."""
    if not raw:
        first = today.replace(day=1)
    else:
        match = re.fullmatch(r"(\d{4})-(0[1-9]|1[0-2])", raw)
        if match is None or abs(int(match.group(1)) - today.year) > 5:
            raise ValidationFailed("Choose a month like 2026-11.", code="BAD_MONTH")
        first = date(int(match.group(1)), int(match.group(2)), 1)
    return first, (first.replace(day=28) + timedelta(days=4)).replace(day=1)


def local_midnight(day: date, tz: Any) -> datetime:
    return datetime.combine(day, datetime.min.time(), tzinfo=tz)


def workload_day_rows(db: Session, p: Principal, students: list[User], days: list[date]) -> list[dict[str, Any]]:
    """Per day: estimated study hours (mean over `students`), deadlines due, and the daily load level."""
    tz = zone(p.user.timezone)
    spread = int(get_setting(db, p.institution_id, "workload.spread_days"))
    thresholds = get_setting(db, p.institution_id, "workload.daily_thresholds")
    start, end = local_midnight(days[0], tz), local_midnight(days[-1] + timedelta(days=1), tz)
    hours: dict[date, float] = defaultdict(float)
    ratio: dict[date, float] = defaultdict(float)
    due: dict[date, dict[Any, tuple[str, str]]] = defaultdict(dict)
    items_by_student = student_work_items(db, students, start - timedelta(days=1), end, include_submitted=False)
    for s in students:
        items = items_by_student[s.id]
        daily = daily_hours(items, spread, tz)
        available = (s.preferences.daily_available_hours if s.preferences else 0) or 4.0
        for d in days:
            hours[d] += daily.get(d, 0.0)
            ratio[d] += daily.get(d, 0.0) / available
        for it in items:
            due_day = it.due_at.astimezone(tz).date()
            if days[0] <= due_day <= days[-1]:
                due[due_day][it.id] = (it.title, it.course_code)
    n = max(1, len(students))
    return [
        {
            "date": d.isoformat(),
            "day": WEEKDAYS[d.weekday()],
            "hours": round(hours[d] / n, 1),
            "assignments": len(due[d]),
            "courses": sorted({code for _, code in due[d].values()}),
            "deadlines": [t for t, _ in due[d].values()],
            "level": level_for(ratio[d] / n, thresholds),
        }
        for d in days
    ]


def week_summary(db: Session, student: User, week_of: date, items: list[WorkItem]) -> dict[str, Any]:
    """One student's week: hours, ratio to available hours, level, and whether major deadlines stack up."""
    tz = zone(student.timezone)
    start_day = week_start(week_of)
    spread = int(get_setting(db, student.institution_id, "workload.spread_days"))
    daily = daily_hours(items, spread, tz)
    hours = sum(h for d, h in daily.items() if start_day <= d < start_day + timedelta(days=7))
    available = (student.preferences.available_hours_per_week if student.preferences else 0) or 20.0
    start = local_midnight(start_day, tz)
    majors = [it for it in items if it.major and start <= it.due_at < start + timedelta(days=7)]
    ratio = hours / available
    return {
        "week_start": start_day,
        "hours": round(hours, 2),
        "ratio": round(ratio, 4),
        "level": level_for(ratio, get_setting(db, student.institution_id, "workload.thresholds")),
        "major_due_count": len(majors),
        "stacked": len(majors) >= 2,
    }


def deadlines_in(
    db: Session, sections: list[uuid.UUID], start: datetime, end: datetime
) -> list[tuple[Assessment, Course]]:
    return [
        tuple(r)
        for r in db.execute(  # type: ignore[misc]
            join_section_course(select(Assessment, Course)).where(
                Assessment.section_id.in_(sections),
                Assessment.state == "published",
                Assessment.canceled_at.is_(None),
                Assessment.due_at >= start,
                Assessment.due_at < end,
            )
        )
    ]


def coordinated_sections(db: Session, p: Principal) -> list[uuid.UUID]:
    sections = list(db.scalars(section_ids_stmt(p, "workload.read")))
    if not sections:
        raise PermissionDenied()
    return sections


def workload_by_course(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Estimated hours of work due within four weeks either side of today, per course, against hours actually
    logged (timer entries plus reported effort). Staff see the mean per student in their sections."""
    students = workload_students(db, p)
    own = len(students) == 1 and students[0].id == p.id
    sections = (
        list(db.scalars(enrolled_section_ids_stmt(p.id)))
        if own
        else list(db.scalars(section_ids_stmt(p, "workload.read")))
    )
    if not sections:
        return []
    now, ids = utcnow(), [s.id for s in students]
    window = (Assessment.due_at >= now - timedelta(days=28)) & (Assessment.due_at < now + timedelta(days=28))
    estimated = dict(
        db.execute(
            select(Assessment.section_id, func.sum(Assessment.estimated_effort_hours))
            .where(
                Assessment.section_id.in_(sections),
                Assessment.state == "published",
                Assessment.canceled_at.is_(None),
                window,
            )
            .group_by(Assessment.section_id)
        )
        .tuples()
        .all()
    )
    timed = dict(
        db.execute(
            select(Assessment.section_id, func.sum(TimeEntry.accumulated_seconds))
            .join(Assessment, Assessment.id == TimeEntry.assessment_id)
            .where(Assessment.section_id.in_(sections), TimeEntry.student_id.in_(ids))
            .group_by(Assessment.section_id)
        )
        .tuples()
        .all()
    )
    reported = dict(
        db.execute(
            select(Assessment.section_id, func.sum(EffortLog.hours))
            .join(Assessment, Assessment.id == EffortLog.assessment_id)
            .where(Assessment.section_id.in_(sections), EffortLog.student_id.in_(ids))
            .group_by(Assessment.section_id)
        )
        .tuples()
        .all()
    )
    rows: list[dict[str, Any]] = []
    for section in db.scalars(select(Section).where(Section.id.in_(sections)).options(selectinload(Section.course))):
        actual = (timed.get(section.id) or 0) / 3600 + float(reported.get(section.id) or 0)
        rows.append(
            {
                "courseId": str(section.id),
                "courseCode": section.course.code,
                "courseName": section.course.title,
                "courseColor": section.course.color,
                "estimatedHours": round(float(estimated.get(section.id) or 0), 1),
                "actualHours": round(actual / max(1, len(ids)), 1),
                "percentage": 0.0,
            }
        )
    total = sum(r["estimatedHours"] for r in rows) or 1.0
    for r in rows:
        r["percentage"] = round(100 * r["estimatedHours"] / total, 1)
    return sorted(rows, key=lambda r: -r["estimatedHours"])


def workload_cells(db: Session, p: Principal, weeks: int = 4) -> list[dict[str, Any]]:
    """Per day for four weeks from this Monday: estimated hours, deadlines and load level."""
    start = week_start(utcnow().astimezone(zone(p.user.timezone)).date())
    return workload_day_rows(db, p, workload_students(db, p), [start + timedelta(days=i) for i in range(7 * weeks)])


def workload_calendar(db: Session, p: Principal, month: str | None) -> dict[str, Any]:
    first, after = month_range(month, utcnow().astimezone(zone(p.user.timezone)).date())
    students = workload_students(db, p)
    days = [first + timedelta(days=i) for i in range((after - first).days)]
    return {"month": f"{first:%Y-%m}", "students": len(students), "days": workload_day_rows(db, p, students, days)}


def workload_week(db: Session, p: Principal, week: str | None) -> dict[str, Any]:
    """Course x weekday for one week: study hours spread over the days before each deadline, and deadlines."""
    students = workload_students(db, p)
    tz = zone(p.user.timezone)
    first = week_start_of(week, utcnow().astimezone(tz).date())
    spread = int(get_setting(db, p.institution_id, "workload.spread_days"))
    start, end = local_midnight(first, tz), local_midnight(first + timedelta(days=7 + max(spread, 0)), tz)
    hours: dict[str, list[float]] = defaultdict(lambda: [0.0] * 7)
    due: dict[str, list[set[str]]] = defaultdict(lambda: [set() for _ in range(7)])
    for items in student_work_items(db, students, start, end, include_submitted=False).values():
        for it in items:
            for day, value in distribute(it.effort_hours, it.due_at, it.release_at, spread, tz).items():
                if 0 <= (day - first).days < 7:
                    hours[it.course_code][(day - first).days] += value
            offset = (it.due_at.astimezone(tz).date() - first).days
            if 0 <= offset < 7:
                due[it.course_code][offset].add(it.title)
    n = max(1, len(students))
    return {
        "weekStart": first.isoformat(),
        "days": [(first + timedelta(days=i)).isoformat() for i in range(7)],
        "students": len(students),
        "rows": [
            {
                "course": code,
                "hours": [round(x / n, 1) for x in hours[code]],
                "deadlines": [sorted(d) for d in due[code]],
            }
            for code in sorted(set(hours) | set(due))
        ],
    }


def workload_monthly(db: Session, p: Principal) -> dict[str, Any]:
    """Course x month of the calendar year: estimated hours and deadline counts of work due each month."""
    students = workload_students(db, p)
    tz = zone(p.user.timezone)
    year = utcnow().astimezone(tz).year
    hours: dict[str, list[float]] = defaultdict(lambda: [0.0] * 12)
    due: dict[str, list[set[Any]]] = defaultdict(lambda: [set() for _ in range(12)])
    items_by_student = student_work_items(
        db, students, datetime(year, 1, 1, tzinfo=tz), datetime(year + 1, 1, 1, tzinfo=tz)
    )
    for items in items_by_student.values():
        for it in items:
            local = it.due_at.astimezone(tz)
            if local.year == year:
                hours[it.course_code][local.month - 1] += float(it.effort_hours or 0)
                due[it.course_code][local.month - 1].add(it.id)
    n = max(1, len(students))
    return {
        "year": year,
        "students": len(students),
        "rows": [
            {"course": code, "hours": [round(x / n, 1) for x in hours[code]], "deadlines": [len(d) for d in due[code]]}
            for code in sorted(hours)
        ],
    }


def coordinator_calendar(db: Session, p: Principal, month: str | None) -> dict[str, Any]:
    sections = coordinated_sections(db, p)
    tz = zone(p.user.timezone)
    first, after = month_range(month, utcnow().astimezone(tz).date())
    by_day: dict[date, list[dict[str, str]]] = defaultdict(list)
    for a, course in deadlines_in(db, sections, local_midnight(first, tz), local_midnight(after, tz)):
        by_day[a.due_at.astimezone(tz).date()].append({"course": course.code, "title": a.title, "kind": a.kind})
    days = [first + timedelta(days=i) for i in range((after - first).days)]
    return {
        "month": f"{first:%Y-%m}",
        "days": [
            {
                "date": d.isoformat(),
                "count": len(by_day[d]),
                "items": sorted(by_day[d], key=lambda x: (x["course"], x["title"]))[:12],
            }
            for d in days
        ],
    }


def coordinator_heatmap(db: Session, p: Principal, week: str | None) -> list[dict[str, Any]]:
    """Per course: deadlines on each day of one week and in each month of that week's year."""
    sections = coordinated_sections(db, p)
    tz = zone(p.user.timezone)
    first = week_start_of(week, utcnow().astimezone(tz).date())
    rows: dict[str, dict[str, Any]] = {}
    for section in db.scalars(select(Section).where(Section.id.in_(sections)).options(selectinload(Section.course))):
        rows.setdefault(
            section.course.code,
            {
                "course": section.course.code,
                "color": section.course.color,
                "days": [0] * 7,
                "months": [0] * 12,
                "year": first.year,
                "weekStart": first.isoformat(),
            },
        )
    year_start = datetime(first.year, 1, 1, tzinfo=tz)
    for a, course in deadlines_in(db, sections, year_start, datetime(first.year + 1, 1, 1, tzinfo=tz)):
        local = a.due_at.astimezone(tz)
        rows[course.code]["months"][local.month - 1] += 1
        if 0 <= (local.date() - first).days < 7:
            rows[course.code]["days"][(local.date() - first).days] += 1
    return sorted(rows.values(), key=lambda r: r["course"])


# ==================================================================================================
# Business logic for F11 (Personal Workload Dashboard).
# ==================================================================================================


DASHBOARD_STAFF_ROLES = {"instructor", "coordinator", "admin", "superadmin", "department_head"}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_tz(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _role_keys(p: SignedInUser) -> set[str]:
    roles = getattr(p, "roles", None) or getattr(p, "role_keys", None) or []
    return {r.lower() if isinstance(r, str) else str(getattr(r, "key", r)).lower() for r in roles}


def _can_view_student_dashboard(db: Session, student_id: uuid.UUID, p: SignedInUser) -> None:
    if p.id == student_id:
        return
    keys = _role_keys(p)
    if keys & DASHBOARD_STAFF_ROLES:
        return
    if "advisor" in keys:
        link = (
            db.query(AdvisorAssignment)
            .filter(
                AdvisorAssignment.advisor_id == p.id,
                AdvisorAssignment.student_id == student_id,
                AdvisorAssignment.active.is_(True),
            )
            .first()
        )
        if link:
            return
    if "parent" in keys or "guardian" in keys:
        link = (
            db.query(GuardianLink)
            .filter(
                GuardianLink.guardian_id == p.id,
                GuardianLink.student_id == student_id,
                GuardianLink.status == "active",
                GuardianLink.revoked_at.is_(None),
            )
            .first()
        )
        if link:
            return
    raise PermissionDenied("You do not have permission to view this student's dashboard.")


def _workload_level(hours: float, available: float) -> str:
    if available <= 0:
        return "Overloaded" if hours > 0 else "Light"
    ratio = hours / available
    if ratio < 0.5:
        return "Light"
    if ratio <= 0.85:
        return "Moderate"
    if ratio <= 1.0:
        return "Heavy"
    return "Overloaded"


def get_personal_dashboard(
    db: Session, student_id: uuid.UUID | None, p: SignedInUser
) -> PersonalDashboardOut:
    target_id = student_id or p.id
    student = db.get(User, target_id)
    if not student or student.institution_id != p.institution_id:
        raise NotFound("Student not found.")
    _can_view_student_dashboard(db, target_id, p)

    now = _now()
    horizon = now + timedelta(days=7)

    prefs = db.get(UserPreferences, target_id)
    available_hours = float(prefs.available_hours_per_week) if prefs else 20.0

    enrollments = (
        db.query(Enrollment)
        .filter(Enrollment.student_id == target_id, Enrollment.status == "active")
        .all()
    )
    section_ids = [e.section_id for e in enrollments]

    if not section_ids:
        return PersonalDashboardOut(
            student_id=target_id,
            as_of=now,
            available_hours_per_week=available_hours,
            estimated_hours_next_7_days=0.0,
            workload_level=_workload_level(0.0, available_hours),
            completion_percent=100.0,
            upcoming_7_days_count=0,
            overdue_count=0,
            upcoming_deadlines=[],
            overdue_deadlines=[],
            by_course=[],
        )

    sections = {s.id: s for s in db.query(Section).filter(Section.id.in_(section_ids)).all()}
    course_ids = list({s.course_id for s in sections.values()})
    courses = {c.id: c for c in db.query(Course).filter(Course.id.in_(course_ids)).all()}

    assessments = (
        db.query(Assessment)
        .filter(Assessment.section_id.in_(section_ids), Assessment.state.not_in(HIDDEN_STATES))
        .all()
    )
    assessment_ids = [a.id for a in assessments]

    overrides = {
        o.assessment_id: o
        for o in db.query(DueDateOverride)
        .filter(
            DueDateOverride.student_id == target_id,
            DueDateOverride.assessment_id.in_(assessment_ids),
        )
        .all()
    } if assessment_ids else {}

    submitted_ids = {
        s.assessment_id
        for s in db.query(Submission)
        .filter(
            Submission.student_id == target_id,
            Submission.assessment_id.in_(assessment_ids),
        )
        .all()
    } if assessment_ids else set()

    upcoming: list[DashboardDeadlineItem] = []
    overdue: list[DashboardDeadlineItem] = []
    course_stats: dict[uuid.UUID, CourseWorkloadBreakdown] = {}

    for cid, course in courses.items():
        course_stats[cid] = CourseWorkloadBreakdown(
            course_id=cid,
            course_code=course.code,
            course_title=course.title,
            total_assessments=0,
            completed_assessments=0,
            estimated_hours_next_7_days=0.0,
        )

    completed_count = 0
    hours_7d = 0.0

    for a in assessments:
        sec = sections.get(a.section_id)
        course = courses.get(sec.course_id) if sec else None
        class_due = _ensure_tz(a.due_at)
        ov = overrides.get(a.id)
        eff_due = _ensure_tz(ov.due_at) if ov else class_due
        is_submitted = a.id in submitted_ids
        is_overdue = (not is_submitted) and (eff_due < now)
        is_upcoming_7d = (not is_submitted) and (now <= eff_due <= horizon)

        if is_submitted:
            completed_count += 1
        if is_upcoming_7d:
            hours_7d += float(a.estimated_effort_hours or 0.0)

        if course and course.id in course_stats:
            stat = course_stats[course.id]
            stat.total_assessments += 1
            if is_submitted:
                stat.completed_assessments += 1
            if is_upcoming_7d:
                stat.estimated_hours_next_7_days += float(a.estimated_effort_hours or 0.0)

        item = DashboardDeadlineItem(
            assessment_id=a.id,
            section_id=a.section_id,
            course_code=course.code if course else "",
            title=a.title,
            assessment_type=a.kind,
            effective_due_at=eff_due,
            class_due_at=class_due,
            has_override=ov is not None,
            estimated_effort_hours=float(a.estimated_effort_hours or 0.0),
            submitted=is_submitted,
            is_overdue=is_overdue,
        )
        if is_upcoming_7d:
            upcoming.append(item)
        elif is_overdue:
            overdue.append(item)

    upcoming.sort(key=lambda x: x.effective_due_at)
    overdue.sort(key=lambda x: x.effective_due_at)

    total_count = len(assessments)
    completion_pct = round((completed_count / total_count) * 100.0, 1) if total_count else 100.0

    return PersonalDashboardOut(
        student_id=target_id,
        as_of=now,
        available_hours_per_week=available_hours,
        estimated_hours_next_7_days=round(hours_7d, 2),
        workload_level=_workload_level(hours_7d, available_hours),
        completion_percent=completion_pct,
        upcoming_7_days_count=len(upcoming),
        overdue_count=len(overdue),
        upcoming_deadlines=upcoming,
        overdue_deadlines=overdue,
        by_course=list(course_stats.values()),
    )


# ==================================================================================================
# Notifications and reminders (feature 17): one message inside the app and, unless switched off, one
# by email.
# ==================================================================================================


MANDATORY_NOTIFICATION_KINDS = frozenset({"security"})
TERMINAL_DELIVERY_STATES = frozenset({"sent", "delivered", "failed", "simulated", "skipped"})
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


def template_overrides(db: Session, institution_id: uuid.UUID | None) -> dict[str, dict[str, str]]:
    return dict(get_setting(db, institution_id, "notifications.templates") or {}) if institution_id else {}


def quiet_hours_end(prefs: UserPreferences | None, tz_name: str, now: datetime) -> datetime | None:
    """When `now` is inside the user's quiet hours, the UTC instant they end; else None.
    Handles windows crossing midnight; the end is a local wall-clock time converted through UTC (DST-safe)."""
    if prefs is None:
        return None
    start, end = parse_hhmm(prefs.quiet_hours_start), parse_hhmm(prefs.quiet_hours_end)
    if start is None or end is None or start == end:
        return None
    tz = zone(tz_name)
    local = now.astimezone(tz)
    t = local.time()
    if start < end:
        inside, end_day = start <= t < end, local.date()
    else:
        inside = t >= start or t < end
        end_day = local.date() if t < end else local.date() + timedelta(days=1)
    if not inside:
        return None
    return datetime.combine(end_day, end, tzinfo=tz).astimezone(zone("UTC"))


def notify(
    db: Session,
    user: User,
    kind: str,
    ctx: dict[str, Any],
    *,
    data: dict[str, Any] | None = None,
    idempotency_key: str | None = None,
    now: datetime | None = None,
) -> Notification | None:
    """In-app notification plus an email delivery (queued, or deferred to the end of quiet hours).
    Returns None when the user opted out of this kind or the idempotency key was already used."""
    now = now or utcnow()
    if idempotency_key and db.scalar(select(Notification.id).where(Notification.idempotency_key == idempotency_key)):
        return None
    prefs = db.get(UserPreferences, user.id)
    if kind not in MANDATORY_NOTIFICATION_KINDS and prefs and prefs.events.get(kind) is False:
        return None
    text = render_template(kind, ctx, template_overrides(db, user.institution_id))
    note = Notification(
        user_id=user.id,
        kind=kind,
        title=text["title"][:200],
        body=text["body"],
        why=text["why"][:300],
        data=data or {},
        idempotency_key=idempotency_key,
    )
    try:
        with db.begin_nested():
            db.add(note)
    except IntegrityError:
        return None  # a concurrent request created the same notification
    channels = (prefs.channels if prefs else None) or {"email": True}
    if channels.get("email"):
        settings = get_settings()
        simulated = not settings.smtp_host
        delivery = NotificationDelivery(
            notification_id=note.id,
            user_id=user.id,
            channel="email",
            provider="simulated" if simulated else "smtp",
            simulated=simulated,
            to_address=user.email,
            subject=text["title"][:200],
            body=text["body"] if simulated and settings.env != "production" else None,
            idempotency_key=f"{idempotency_key or note.id}:email",
        )
        deferred_until = quiet_hours_end(prefs, user.timezone, now)
        delivery.status = "deferred" if deferred_until else "queued"
        delivery.next_attempt_at = deferred_until or now
        db.add(delivery)
    db.flush()
    return note


def notify_many(db: Session, users: list[User], kind: str, ctx: dict[str, Any], key: str, **kwargs: Any) -> int:
    """Notify each user once for the logical event `key`. Returns how many were created."""
    return sum(1 for u in users if notify(db, u, kind, ctx, idempotency_key=f"{key}:{u.id}", **kwargs))


def notify_guardians(db: Session, student: User, kind: str, ctx: dict[str, Any], field: str, key: str) -> int:
    """Tell linked guardians who may see `field` and asked for notifications."""
    if field not in set(get_setting(db, student.institution_id, "guardian.allowed_fields")):
        return 0
    links = db.scalars(
        select(GuardianLink).where(
            GuardianLink.student_id == student.id,
            GuardianLink.status == "active",
            GuardianLink.verified_at.is_not(None),
            GuardianLink.notify.is_(True),
        )
    ).all()
    guardian_ids = [link.guardian_id for link in links if field in link.permitted_fields]
    guardians = list(db.scalars(select(User).where(User.id.in_(guardian_ids)))) if guardian_ids else []
    return notify_many(db, guardians, kind, ctx, f"{key}:g")


def deliver(db: Session, d: NotificationDelivery, now: datetime | None = None) -> None:
    """One delivery attempt with exponential backoff on transient failure. Terminal deliveries are never re-sent."""
    if d.status in TERMINAL_DELIVERY_STATES:
        return
    now = now or utcnow()
    text = d.body
    if text is None and d.notification_id:
        note = db.get(Notification, d.notification_id)
        text = note.body if note else None
    if text is None:
        d.status, d.next_attempt_at = "failed", None
        d.last_error = "The text of this message is gone."
        return
    if d.channel != "email":
        d.status, d.last_error, d.next_attempt_at = "skipped", "No provider configured for this channel", None
        return
    user = db.get(User, d.user_id) if d.user_id else None
    institution_id = user.institution_id if user else None
    max_attempts = int(get_setting(db, institution_id, "notifications.retry_max_attempts")) if institution_id else 5
    base = int(get_setting(db, institution_id, "notifications.retry_base_seconds")) if institution_id else 60
    d.attempts += 1
    if deliver_email(d.to_address, d.subject, text, html=html_wrapper(d.subject, text)):
        d.status, d.last_error, d.next_attempt_at = "simulated" if d.simulated else "sent", None, None
        return
    d.last_error = "The mail server didn't accept the message."
    if d.attempts >= max_attempts:
        d.status, d.next_attempt_at = "failed", None
    else:
        d.status, d.next_attempt_at = "queued", now + timedelta(seconds=base * 2 ** (d.attempts - 1))


def _notification_card(n: Notification) -> dict[str, Any]:
    data = n.data or {}
    link = (
        f"/assignments/{data['assessment_id']}"
        if data.get("assessment_id")
        else "/extensions"
        if data.get("extension_id")
        else "/support"
        if data.get("ticket_id")
        else None
    )
    return {
        "id": str(n.id),
        "category": UI_NOTIFICATION_CATEGORY.get(n.kind, "system"),
        "kind": n.kind,
        "title": n.title,
        "body": n.body,
        "why": n.why,
        "at": iso(n.created_at),
        "read": n.read_at is not None,
        "link": link,
        "courseCode": data.get("course_code"),
    }


def notifications(db: Session, p: Principal) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(Notification).where(Notification.user_id == p.id).order_by(Notification.created_at.desc()).limit(200)
    )
    return [_notification_card(n) for n in rows]


def _own_notification(db: Session, p: Principal, notification_id: uuid.UUID) -> Notification:
    note = db.get(Notification, notification_id)
    if note is None or note.user_id != p.id:
        raise NotFound()
    return note


def mark_notification_read(db: Session, p: Principal, notification_id: uuid.UUID) -> dict[str, Any]:
    note = _own_notification(db, p, notification_id)
    note.read_at = note.read_at or utcnow()
    return {"ok": True}


def mark_all_notifications_read(db: Session, p: Principal) -> dict[str, Any]:
    db.execute(
        update(Notification)
        .where(Notification.user_id == p.id, Notification.read_at.is_(None))
        .values(read_at=utcnow())
    )
    return {"ok": True}


def delete_notification(db: Session, p: Principal, notification_id: uuid.UUID) -> dict[str, Any]:
    db.delete(_own_notification(db, p, notification_id))
    return {"deleted": True}


def _template_row(kind: str, overrides: dict[str, dict[str, str]]) -> dict[str, Any]:
    base, own = NOTIFICATION_TEMPLATES[kind], overrides.get(kind) or {}
    placeholders = set().union(*(template_placeholders(base[f]) for f in TEMPLATE_FIELDS))
    return {
        "kind": kind,
        **{f: own.get(f, base[f]) for f in TEMPLATE_FIELDS},
        "default": dict(base),
        "placeholders": sorted(placeholders),
        "customized": bool(own),
        "locked": kind in LOCKED_TEMPLATE_KINDS,
        "maxLength": dict(TEMPLATE_MAX_LEN),
    }


def notification_templates(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.need("config.manage")
    overrides = template_overrides(db, p.institution_id)
    return [_template_row(kind, overrides) for kind in NOTIFICATION_TEMPLATES]


def update_notification_template(db: Session, p: Principal, kind: str, fields: dict[str, str]) -> dict[str, Any]:
    """Store only the wording that differs from the built-in template (validated: placeholders, length, lock)."""
    p.need("config.manage")
    if kind not in NOTIFICATION_TEMPLATES:
        raise NotFound()
    base, current = NOTIFICATION_TEMPLATES[kind], template_overrides(db, p.institution_id)
    merged = {**base, **(current.get(kind) or {}), **fields}
    validate_template_overrides({kind: {f: merged[f] for f in TEMPLATE_FIELDS}})  # refuses locked kinds too
    changed = {f: merged[f].strip() for f in TEMPLATE_FIELDS if merged[f].strip() != base[f]}
    new_all = {k: v for k, v in current.items() if k != kind} | ({kind: changed} if changed else {})
    if new_all:
        set_setting(db, p, "notifications.templates", new_all)
    else:
        reset_setting(db, p, "notifications.templates")
    return _template_row(kind, new_all)


def reset_notification_template(db: Session, p: Principal, kind: str) -> dict[str, Any]:
    p.need("config.manage")
    if kind not in NOTIFICATION_TEMPLATES:
        raise NotFound()
    current = template_overrides(db, p.institution_id)
    if kind in current:
        new_all = {k: v for k, v in current.items() if k != kind}
        if new_all:
            set_setting(db, p, "notifications.templates", new_all)
        else:
            reset_setting(db, p, "notifications.templates")
        current = new_all
    return _template_row(kind, current)


def send_deadline_reminders(db: Session, now: datetime | None = None) -> int:
    """Worker job: remind students (and guardians who may see deadlines) at the configured offsets before each
    unsubmitted assessment's effective due date. One reminder per assessment, student, due date and offset."""
    now = now or utcnow()
    sent = 0
    for institution in db.scalars(select(Institution)):
        offsets = sorted(int(o) for o in get_setting(db, institution.id, "reminders.offsets_minutes"))
        if not offsets:
            continue
        horizon = now + timedelta(minutes=max(offsets))
        rows = db.execute(
            join_section_course(select(Assessment, Course.code, Enrollment.student_id))
            .join(Enrollment, (Enrollment.section_id == Section.id) & (Enrollment.status == "active"))
            .where(
                Assessment.institution_id == institution.id,
                Assessment.state == "published",
                Assessment.canceled_at.is_(None),
                Assessment.due_at > now - timedelta(days=60),
                Assessment.due_at <= horizon,
            )
        ).all()
        if not rows:
            continue
        student_ids = list({sid for _, _, sid in rows})
        assessment_ids = list({a.id for a, _, _ in rows})
        overrides = overrides_for(db, student_ids, assessment_ids)
        submitted = set(submissions_for(db, student_ids, assessment_ids))
        users = load_users(db, student_ids)
        for a, code, sid in rows:
            due = max(a.due_at, overrides.get((sid, a.id), a.due_at))
            applicable = [o for o in offsets if due - timedelta(minutes=o) <= now]
            if (sid, a.id) in submitted or not (now < due <= horizon) or not applicable or sid not in users:
                continue
            offset, student = min(applicable), users[sid]
            key = f"reminder:{a.id}:{sid}:{int(due.timestamp())}:{offset}"
            ctx = {
                "title": a.title,
                "course": code,
                "when": format_when(due, student.timezone),
                "relative": relative_offset(offset),
            }
            if notify(
                db,
                student,
                "reminder",
                ctx,
                data={"assessment_id": str(a.id), "course_code": code},
                idempotency_key=key,
                now=now,
            ):
                sent += 1
                notify_guardians(db, student, "reminder", ctx, "deadlines", key)
    db.flush()
    return sent


def process_deliveries(db: Session, now: datetime | None = None, limit: int = 200) -> int:
    """Worker job: attempt queued email deliveries (and deferred ones whose quiet hours ended)."""
    now = now or utcnow()
    due = db.scalars(
        select(NotificationDelivery)
        .where(NotificationDelivery.status.in_(("queued", "deferred")), NotificationDelivery.next_attempt_at <= now)
        .order_by(NotificationDelivery.next_attempt_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    ).all()
    for delivery in due:
        delivery.status = "queued"
        deliver(db, delivery, now)
    db.flush()
    return len(due)


def send_digests(db: Session, now: datetime | None = None) -> int:
    """Worker job: a daily (or Monday-weekly) summary of the coming week for users who asked for one."""
    now = now or utcnow()
    rows = db.execute(
        select(User, UserPreferences)
        .join(UserPreferences, UserPreferences.user_id == User.id)
        .where(UserPreferences.digest.in_(("daily", "weekly")), User.status == "active")
    ).all()
    users = [u for u, pref in rows if pref.digest == "daily" or now.weekday() == 0]
    if not users:
        return 0
    items = student_work_items(db, users, now - timedelta(days=8), now + timedelta(days=8), include_submitted=False)
    sent = 0
    for user in users:
        week = week_summary(db, user, now.astimezone(zone(user.timezone)).date(), items[user.id])
        summary = (
            f"This week: about {week['hours']:.1f} hours of estimated work, {week['major_due_count']} major deadlines. "
            f"Your week looks {week['level']}."
        )
        period = user.preferences.digest if user.preferences else "daily"
        if notify(
            db, user, "digest", {"period": period, "summary": summary}, idempotency_key=f"digest:{user.id}:{now.date()}"
        ):
            sent += 1
    return sent
