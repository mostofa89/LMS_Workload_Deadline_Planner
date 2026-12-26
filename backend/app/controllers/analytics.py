"""Numbers about progress: early warning lists (feature 22), escalation alerts (feature 18), analytics (feature 21),
reports as PDF and Excel (feature 23), a guardian's summary (feature 26) and advising (feature 29).
"""

from __future__ import annotations

import io
import logging
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any
from xml.sax.saxutils import escape

from openpyxl import Workbook
from openpyxl.styles import Font
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape, letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import cast, func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session, selectinload

from app import database
from app.controllers import dashboard
from app.controllers.assessments import (
    advisor_level,
    can_export_student,
    clash_settings,
    guardian_fields,
    load_bytes,
    require_assigned,
    section_instructors,
    store_bytes,
)
from app.controllers.community import announcements
from app.controllers.courses import section_teachers
from app.controllers.dashboard import (
    WEEKDAYS,
    institution_timezone,
    join_section_course,
    load_users,
    local_midnight,
    notify,
    overrides_for,
    percentile,
    student_work_items,
    students_in_sections,
    submissions_for,
    teaching,
    user_names,
    week_start,
    week_summary,
)
from app.controllers.security import (
    NotFound,
    PermissionDenied,
    Principal,
    ValidationFailed,
    audit,
    course_cards,
    current_term,
    get_setting,
    initials_of,
    is_major,
    iso,
    principal_of,
    readable_sections,
    section_ids_stmt,
    zone,
)
from app.database import utcnow
from app.models import (
    AdvisorAssignment,
    AdvisorIntervention,
    Assessment,
    AttendanceRecord,
    Cohort,
    Course,
    DueDateOverride,
    EffortLog,
    Enrollment,
    EscalationAlert,
    ExtensionRequest,
    Grade,
    GuardianLink,
    Institution,
    Program,
    ReportExport,
    Section,
    StudentRiskScore,
    Submission,
    TimeEntry,
    User,
)
from app.views.schemas import Principal as SignedInUser


# ==================================================================================================
# What the analytics, early warning and reports count: due work, and scores over time (features 21
# to 23).
# ==================================================================================================


REPORT_MAX_ROWS = 200_000


@dataclass
class AnalyticsScope:
    """Which due items an analytics or report query covers: [date_from, date_to) by effective due date."""

    date_from: date
    date_to: date
    section_id: uuid.UUID | None = None
    student_id: uuid.UUID | None = None
    kind: str | None = None

    @classmethod
    def recent(cls, days_back: int = 56) -> AnalyticsScope:
        today = utcnow().date()
        return cls(today - timedelta(days=days_back), today + timedelta(days=1))

    def check(self) -> None:
        if self.date_to <= self.date_from:
            raise ValidationFailed("The end date must be after the start date.")
        if (self.date_to - self.date_from).days > 400:
            raise ValidationFailed("Choose a range of up to 400 days.")


def scoped_sections(db: Session, p: Principal, cap: str, section_id: uuid.UUID | None = None) -> list[uuid.UUID]:
    stmt = section_ids_stmt(p, cap).where(Course.institution_id == p.institution_id)
    if section_id is not None:
        stmt = stmt.where(Section.id == section_id)
    return list(db.scalars(stmt))


def due_items(
    db: Session, p: Principal, scope: AnalyticsScope, sections: list[uuid.UUID], now: datetime | None = None
) -> list[dict[str, Any]]:
    """One row per (enrolled student, published assessment) whose effective due date is inside the scope and has
    passed: on_time, late or missing, with grade and reported effort. One query."""
    if not sections:
        return []
    now = now or utcnow()
    tz = zone(institution_timezone(db, p.institution_id))
    start, end = local_midnight(scope.date_from, tz), local_midnight(scope.date_to, tz)
    stmt = (
        join_section_course(
            select(Assessment, Course.code, Enrollment.student_id, DueDateOverride.due_at, Submission, EffortLog.hours)
        )
        .join(Enrollment, (Enrollment.section_id == Section.id) & (Enrollment.status == "active"))
        .outerjoin(
            DueDateOverride,
            (DueDateOverride.assessment_id == Assessment.id) & (DueDateOverride.student_id == Enrollment.student_id),
        )
        .outerjoin(
            Submission, (Submission.assessment_id == Assessment.id) & (Submission.student_id == Enrollment.student_id)
        )
        .outerjoin(
            EffortLog, (EffortLog.assessment_id == Assessment.id) & (EffortLog.student_id == Enrollment.student_id)
        )
        .where(
            Section.id.in_(sections),
            Assessment.state == "published",
            Assessment.canceled_at.is_(None),
            Assessment.due_at >= start - timedelta(days=60),
            Assessment.due_at < end,
        )
        .limit(REPORT_MAX_ROWS)
    )
    if scope.kind:
        stmt = stmt.where(Assessment.kind == scope.kind)
    if scope.student_id:
        stmt = stmt.where(Enrollment.student_id == scope.student_id)
    out = []
    for a, code, sid, override, sub, hours in db.execute(stmt):
        due = max(a.due_at, override) if override else a.due_at
        if not (start <= due < end) or due > now:
            continue
        local = due.astimezone(tz).date()
        out.append(
            {
                "assessment_id": a.id,
                "assessment": a.title,
                "kind": a.kind,
                "course_code": code,
                "section_id": a.section_id,
                "student_id": sid,
                "effective_due_at": due,
                "status": "missing" if sub is None else "late" if sub.is_late else "on_time",
                "submitted_at": sub.submitted_at if sub else None,
                "adjusted_score": sub.adjusted_score if sub else None,
                "max_marks": a.max_marks,
                "estimated_hours": a.estimated_effort_hours,
                "actual_hours": hours,
                "week": local - timedelta(days=local.weekday()),
            }
        )
    return out


def period_scores(db: Session, student_ids: list[uuid.UUID], periods: int, days: int) -> dict[uuid.UUID, list[float]]:
    """Average grade % per period (oldest first) for each student, carrying the last value through empty periods."""
    now = utcnow()
    rows: Any = (
        db.execute(
            select(Submission.student_id, Grade.graded_at, Grade.adjusted_score * 100.0 / Assessment.max_marks)
            .join(Submission, Submission.id == Grade.submission_id)
            .join(Assessment, Assessment.id == Submission.assessment_id)
            .where(
                Submission.student_id.in_(student_ids),
                Assessment.max_marks > 0,
                Grade.graded_at >= now - timedelta(days=periods * days),
            )
        )
        if student_ids
        else []
    )
    buckets: dict[uuid.UUID, dict[int, list[float]]] = defaultdict(lambda: defaultdict(list))
    for sid, graded_at, value in rows:
        index = periods - 1 - int((now - graded_at).total_seconds() // (days * 86400))
        if 0 <= index < periods:
            buckets[sid][index].append(float(value))
    out = {}
    for sid in student_ids:
        last, series = 0.0, []
        for i in range(periods):
            values = buckets[sid].get(i)
            last = round(sum(values) / len(values), 1) if values else last
            series.append(last)
        out[sid] = series
    return out


# ==================================================================================================
# Early warning: which students may need support, by clear rules (feature 22).
# ==================================================================================================


RISK_LEVEL_UI = {"none": "low", "watch": "medium", "elevated": "high", "high": "critical"}
RISK_LEVEL_SCORE = {"none": 10, "watch": 40, "elevated": 65, "high": 85}
RISK_LEVEL_ORDER = ("none", "watch", "elevated", "high")
RISK_COLORS = {"low": "#10b981", "medium": "#f59e0b", "high": "#f97316", "critical": "#ef4444"}


def gpa_from_percent(percent: float) -> float:
    return round(max(0.0, min(4.0, (percent - 50) / 10)), 2) if percent else 0.0


SUPPORT_ACTIONS = {
    "MISSING": "Check in with the student about missed work.",
    "LATE_RATE": "Talk through planning and time management resources.",
    "OVERLOAD": "Look at upcoming deadlines together; consider whether an extension discussion helps.",
}


def risk_for_students(
    db: Session, students: list[User], now: datetime | None = None
) -> dict[uuid.UUID, dict[str, Any]]:
    """Rule-based early-warning level for each student: missed and late work in the window, and overloaded weeks
    ahead. A fixed number of queries for any number of students."""
    now = now or utcnow()
    if not students:
        return {}
    ids = [s.id for s in students]
    institution = students[0].institution_id
    rules = get_setting(db, institution, "risk.rules")
    since = now - timedelta(days=int(rules["window_days"]))
    rows = db.execute(
        select(Enrollment.student_id, Assessment.due_at, DueDateOverride.due_at, Submission.id, Submission.is_late)
        .join(Assessment, Assessment.section_id == Enrollment.section_id)
        .outerjoin(
            DueDateOverride,
            (DueDateOverride.assessment_id == Assessment.id) & (DueDateOverride.student_id == Enrollment.student_id),
        )
        .outerjoin(
            Submission, (Submission.assessment_id == Assessment.id) & (Submission.student_id == Enrollment.student_id)
        )
        .where(
            Enrollment.student_id.in_(ids),
            Enrollment.status == "active",
            Assessment.state == "published",
            Assessment.canceled_at.is_(None),
            Assessment.due_at >= since - timedelta(days=60),
            Assessment.due_at < now,
        )
    )
    counts: dict[uuid.UUID, list[int]] = defaultdict(lambda: [0, 0, 0])  # missing, late, submitted
    for sid, due, override, sub_id, is_late in rows:
        effective = max(due, override) if override else due
        if since <= effective < now:
            c = counts[sid]
            if sub_id is None:
                c[0] += 1
            else:
                c[2] += 1
                c[1] += 1 if is_late else 0
    items = student_work_items(db, students, now - timedelta(days=9), now + timedelta(days=16), include_submitted=False)
    out = {}
    for student in students:
        missing, late, submitted = counts[student.id]
        late_rate = late / submitted if submitted else 0.0
        first = week_start(now.astimezone(zone(student.timezone)).date())
        overloaded = sum(
            1
            for k in range(2)
            if week_summary(db, student, first + timedelta(weeks=k), items[student.id])["level"] == "overloaded"
        )
        reasons = []
        if missing >= rules["missing_watch"]:
            reasons.append({"code": "MISSING", "text": f"{missing} missed in the last {rules['window_days']} days"})
        if submitted and late_rate >= rules["late_rate_watch"]:
            reasons.append({"code": "LATE_RATE", "text": f"{late} of {submitted} submissions late"})
        if overloaded >= rules["overloaded_weeks_watch"]:
            reasons.append({"code": "OVERLOAD", "text": f"{overloaded} of the next 2 weeks overloaded"})
        if missing >= rules["missing_high"]:
            level = "high"
        elif missing >= rules["missing_elevated"] or (
            missing >= rules["missing_watch"] and submitted and late_rate >= rules["late_rate_watch"]
        ):
            level = "elevated"
        else:
            level = "watch" if reasons else "none"
        out[student.id] = {
            "student_id": str(student.id),
            "level": level,
            "reasons": reasons,
            "support_actions": [SUPPORT_ACTIONS[r["code"]] for r in reasons],
            "inputs": {"missing": missing, "late": late, "submitted": submitted, "overloaded_weeks": overloaded},
            "current_week_level": week_summary(db, student, first, items[student.id])["level"],
        }
    return out


def risk_population(db: Session, p: Principal, cap: str = "risk.read") -> list[User]:
    """Students in sections where the caller holds `cap`, plus (for named lists) their assigned advisees."""
    sections = scoped_sections(db, p, cap)
    ids = students_in_sections(db, sections)
    if cap == "risk.read" and p.holds("student.read_assigned"):
        ids |= set(
            db.scalars(
                select(AdvisorAssignment.student_id).where(
                    AdvisorAssignment.advisor_id == p.id, AdvisorAssignment.active.is_(True)
                )
            )
        )
    return list(load_users(db, list(ids)[:2000]).values())


def student_risk(db: Session, student: User, now: datetime | None = None) -> dict[str, Any]:
    return risk_for_students(db, [student], now)[student.id]


def advisor_risk_review(db: Session, now: datetime | None = None) -> int:
    """Worker job (weekly): tell each advisor how many advisees are at high risk. Names stay on the dashboard."""
    now = now or utcnow()
    by_advisor: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    for advisor_id, student_id in db.execute(
        select(AdvisorAssignment.advisor_id, AdvisorAssignment.student_id).where(AdvisorAssignment.active.is_(True))
    ):
        by_advisor[advisor_id].append(student_id)
    people = load_users(db, set(by_advisor) | {s for ids in by_advisor.values() for s in ids})
    sent = 0
    for advisor_id, student_ids in by_advisor.items():
        students = [people[s] for s in student_ids if s in people]
        risks = risk_for_students(db, students, now) if students else {}
        high = sum(1 for r in risks.values() if r["level"] == "high")
        advisor = people.get(advisor_id)
        if (
            high
            and advisor
            and notify(
                db, advisor, "risk_review", {"count": high}, idempotency_key=f"risk-review:{advisor_id}:{now:%G-W%V}"
            )
        ):
            sent += 1
    return sent


def students_at_risk(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Named early-warning list (risk.read in scope, or assigned advisees). Viewing is audited."""
    if not (p.holds("risk.read") or p.holds("student.read_assigned")):
        raise PermissionDenied(
            "Individual early-warning details aren't available at your scope; you can see aggregates only.",
            code="AGGREGATE_ONLY",
        )
    students = risk_population(db, p)
    risks = risk_for_students(db, students)
    flagged = [s for s in students if risks[s.id]["level"] != "none"]
    cards = _risk_cards(db, flagged, risks)
    audit(db, p, "read.risk_list", "read", "Viewed early-warning list", meta={"students": len(cards)})
    return sorted(cards, key=lambda c: -c["riskScore"])


def _risk_cards(db: Session, students: list[User], risks: dict[uuid.UUID, dict[str, Any]]) -> list[dict[str, Any]]:
    """The web UI's `StudentRisk` shape: rules (or the latest ML probability), attendance, trends, interventions."""
    if not students:
        return []
    ids = [s.id for s in students]
    latest = (
        select(
            StudentRiskScore.student_id,
            StudentRiskScore.probability_high,
            func.row_number()
            .over(partition_by=StudentRiskScore.student_id, order_by=StudentRiskScore.computed_at.desc())
            .label("rn"),
        )
        .where(StudentRiskScore.student_id.in_(ids))
        .subquery()
    )
    ml = dict(db.execute(select(latest.c.student_id, latest.c.probability_high).where(latest.c.rn == 1)).tuples().all())
    last_iv = (
        select(
            AdvisorIntervention.student_id,
            AdvisorIntervention.created_at,
            AdvisorIntervention.follow_up_on,
            func.row_number()
            .over(partition_by=AdvisorIntervention.student_id, order_by=AdvisorIntervention.created_at.desc())
            .label("rn"),
        )
        .where(AdvisorIntervention.student_id.in_(ids))
        .subquery()
    )
    interventions = {
        sid: (at, follow)
        for sid, at, follow in db.execute(
            select(last_iv.c.student_id, last_iv.c.created_at, last_iv.c.follow_up_on).where(last_iv.c.rn == 1)
        )
    }
    present = func.count().filter(AttendanceRecord.status.in_(("present", "late", "excused")))
    attendance = {
        sid: round(100.0 * ok / total, 1)
        for sid, total, ok in db.execute(
            select(AttendanceRecord.student_id, func.count(), present)
            .where(AttendanceRecord.student_id.in_(ids))
            .group_by(AttendanceRecord.student_id)
        )
        if total
    }
    programs = dict(
        db.execute(
            select(Enrollment.student_id, Program.name)
            .join(Section, Section.id == Enrollment.section_id)
            .join(Cohort, Cohort.id == Section.cohort_id)
            .join(Program, Program.id == Cohort.program_id)
            .where(Enrollment.student_id.in_(ids))
            .distinct()
        )
        .tuples()
        .all()
    )
    gpa = period_scores(db, ids, 6, 30)
    weekly = period_scores(db, ids, 8, 7)
    today, out = utcnow().date(), []
    for s in students:
        risk, probability = risks[s.id], ml.get(s.id)
        iv = interventions.get(s.id)
        status = (
            ("monitoring" if risk["level"] != "none" else "none")
            if iv is None
            else ("meeting_scheduled" if iv[1] and iv[1] >= today else "contacted")
        )
        out.append(
            {
                "id": str(s.id),
                "name": s.full_name,
                "studentId": s.external_id or "",
                "department": s.department,
                "program": programs.get(s.id),
                "riskScore": round(100 * probability) if probability is not None else RISK_LEVEL_SCORE[risk["level"]],
                "riskSource": "ml" if probability is not None else "rules",
                "riskLevel": RISK_LEVEL_UI[risk["level"]],
                "reasons": [r["text"] for r in risk["reasons"]],
                "missedDeadlines": risk["inputs"]["missing"],
                "lateSubmissions": risk["inputs"]["late"],
                "gpaTrend": [gpa_from_percent(x) for x in gpa[s.id]],
                "attendance": attendance.get(s.id, 0.0),
                "workloadStatus": risk["current_week_level"],
                "performanceTrend": weekly[s.id],
                "lastIntervention": iso(iv[0]) if iv else None,
                "interventionStatus": status,
            }
        )
    return out


def risk_distribution(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Counts per early-warning level. Analytics-only holders (department heads) get counts over their analytics
    scope, suppressed below the minimum cohort size."""
    if p.holds("risk.read") or p.holds("student.read_assigned"):
        students = risk_population(db, p)
    elif p.holds("analytics.read"):
        students = risk_population(db, p, "analytics.read")
        if len(students) < int(get_setting(db, p.institution_id, "analytics.min_cohort_size")):
            return []
    else:
        raise PermissionDenied()
    counts: dict[str, int] = defaultdict(int)
    for risk in risk_for_students(db, students).values():
        counts[risk["level"]] += 1
    return [
        {"level": RISK_LEVEL_UI[k].title(), "count": counts[k], "color": RISK_COLORS[RISK_LEVEL_UI[k]]}
        for k in RISK_LEVEL_ORDER
    ]


# ==================================================================================================
# Progress and hand-in numbers for the web pages (feature 21).
# ==================================================================================================


def submission_analytics(db: Session, p: Principal) -> dict[str, Any]:
    """On-time / late / missing rates, grade bands, estimated vs actual effort and the weekly trend over the last
    eight weeks, for the caller's analytics scope. Suppressed below the minimum cohort size."""
    if not (p.holds("analytics.read") or p.holds("risk.read")):
        raise PermissionDenied()
    sections = scoped_sections(db, p, "analytics.read") or scoped_sections(db, p, "risk.read")
    rows = due_items(db, p, AnalyticsScope.recent(), sections)
    min_n = int(get_setting(db, p.institution_id, "analytics.min_cohort_size"))
    cohort = len({r["student_id"] for r in rows})
    suppressed = cohort < min_n
    total = len(rows) or 1
    counts = {k: sum(1 for r in rows if r["status"] == k) for k in ("on_time", "late", "missing")}
    leads = [(r["effective_due_at"] - r["submitted_at"]).total_seconds() / 3600 for r in rows if r["submitted_at"]]
    bands = {f"{lo}-{lo + 9 if lo < 90 else 100}": 0 for lo in range(0, 100, 10)}
    for r in rows:
        if r["adjusted_score"] is not None and r["max_marks"]:
            lo = min(90, int(100 * r["adjusted_score"] / r["max_marks"] // 10) * 10)
            bands[f"{lo}-{lo + 9 if lo < 90 else 100}"] += 1
    effort: dict[uuid.UUID, dict[str, Any]] = {}
    for r in rows:
        if r["actual_hours"] is not None:
            e = effort.setdefault(
                r["assessment_id"],
                {
                    "label": f"{r['course_code']} {r['assessment'][:18]}",
                    "estimated": r["estimated_hours"],
                    "actual": [],
                },
            )
            e["actual"].append(r["actual_hours"])
    weeks: dict[date, dict[str, int]] = defaultdict(lambda: {"on_time": 0, "late": 0, "missing": 0})
    for r in rows:
        weeks[r["week"]][r["status"]] += 1
    if suppressed:
        return {
            "suppressed": True,
            "cohortSize": cohort,
            "onTimeRate": 0.0,
            "lateRate": 0.0,
            "missingRate": 0.0,
            "avgCompletionHours": 0.0,
            "gradeDistribution": [],
            "effortComparison": [],
            "submissionTrend": [],
        }
    return {
        "suppressed": False,
        "cohortSize": cohort,
        **{
            key: round(100 * counts[k] / total, 1) if rows else 0.0
            for key, k in (("onTimeRate", "on_time"), ("lateRate", "late"), ("missingRate", "missing"))
        },
        "avgCompletionHours": round(percentile(leads, 50) or 0.0, 1),
        "gradeDistribution": [{"grade": k, "count": v} for k, v in bands.items()],
        "effortComparison": [
            {"week": e["label"], "estimated": e["estimated"], "actual": percentile(e["actual"], 50) or 0}
            for e in effort.values()
        ][:12],
        "submissionTrend": [
            {"week": f"{w:%d %b}", "onTime": c["on_time"], "late": c["late"], "missing": c["missing"]}
            for w, c in sorted(weeks.items())
        ],
    }


def study_hours(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Hours the caller logged per weekday, this week and last week."""
    tz = zone(p.user.timezone)
    first = week_start(utcnow().astimezone(tz).date())
    current: dict[int, float] = defaultdict(float)
    previous: dict[int, float] = defaultdict(float)
    for started, seconds in db.execute(
        select(TimeEntry.started_at, TimeEntry.accumulated_seconds).where(
            TimeEntry.student_id == p.id, TimeEntry.started_at >= local_midnight(first - timedelta(days=7), tz)
        )
    ):
        day = started.astimezone(tz).date()
        (current if day >= first else previous)[day.weekday()] += seconds / 3600
    return [{"day": WEEKDAYS[i][:3], "hours": round(current[i], 1), "prev": round(previous[i], 1)} for i in range(7)]


def monthly_activity(db: Session, p: Principal) -> list[dict[str, Any]]:
    """The caller's logged hours and submissions per month, for the last six months."""
    tz = zone(p.user.timezone)
    today = utcnow().astimezone(tz).date()
    months = []
    for back in range(5, -1, -1):
        year, month = today.year, today.month - back
        while month <= 0:
            year, month = year - 1, month + 12
        months.append(date(year, month, 1))
    start = local_midnight(months[0], tz)
    hours: dict[tuple[int, int], float] = defaultdict(float)
    tasks: dict[tuple[int, int], int] = defaultdict(int)
    for started, seconds in db.execute(
        select(TimeEntry.started_at, TimeEntry.accumulated_seconds).where(
            TimeEntry.student_id == p.id, TimeEntry.started_at >= start
        )
    ):
        local = started.astimezone(tz)
        hours[(local.year, local.month)] += seconds / 3600
    for (submitted,) in db.execute(
        select(Submission.submitted_at).where(Submission.student_id == p.id, Submission.submitted_at >= start)
    ):
        local = submitted.astimezone(tz)
        tasks[(local.year, local.month)] += 1
    return [
        {"month": f"{m:%b}", "hours": round(hours[(m.year, m.month)], 1), "tasks": tasks[(m.year, m.month)]}
        for m in months
    ]


def recent_activity(db: Session, p: Principal) -> list[dict[str, Any]]:
    """The caller's latest submissions, grades and announcements."""
    items: list[dict[str, Any]] = []
    rows = db.execute(
        join_section_course(
            select(Submission, Assessment, Course.code).join(Assessment, Assessment.id == Submission.assessment_id)
        )
        .where(Submission.student_id == p.id)
        .order_by(Submission.submitted_at.desc())
        .limit(10)
    )
    for sub, a, code in rows:
        items.append(
            {
                "id": f"s-{sub.id}",
                "type": "submission",
                "title": f"Submitted {a.title}",
                "course": code,
                "at": iso(sub.submitted_at),
            }
        )
        if sub.grade is not None:
            items.append(
                {
                    "id": f"g-{sub.id}",
                    "type": "grade",
                    "title": f"Graded: {a.title}",
                    "course": code,
                    "at": iso(sub.grade.graded_at),
                }
            )
    for card in announcements(db, p)[:5]:
        items.append(
            {
                "id": f"n-{card['id']}",
                "type": "announcement",
                "title": card["title"],
                "course": card["courseCode"] or "",
                "at": card["at"],
            }
        )
    return sorted(items, key=lambda i: i["at"] or "", reverse=True)[:12]


def department_performance(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Per section in the analytics scope: average score, completion and number of students at elevated or high
    risk. Sections smaller than the minimum cohort are left out."""
    p.need("analytics.read")
    sections = scoped_sections(db, p, "analytics.read")
    if not sections:
        return []
    min_n = int(get_setting(db, p.institution_id, "analytics.min_cohort_size"))
    members: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    for sid, student in db.execute(
        select(Enrollment.section_id, Enrollment.student_id).where(
            Enrollment.section_id.in_(sections), Enrollment.status == "active"
        )
    ):
        members[sid].add(student)
    large = [s for s in sections if len(members[s]) >= min_n]
    if not large:
        return []
    now = utcnow()
    published = dict(
        db.execute(
            select(Assessment.section_id, func.count())
            .where(Assessment.section_id.in_(large), Assessment.state == "published", Assessment.due_at < now)
            .group_by(Assessment.section_id)
        )
        .tuples()
        .all()
    )
    submitted = dict(
        db.execute(
            select(Assessment.section_id, func.count())
            .select_from(Submission)
            .join(Assessment, Assessment.id == Submission.assessment_id)
            .where(Assessment.section_id.in_(large), Assessment.due_at < now)
            .group_by(Assessment.section_id)
        )
        .tuples()
        .all()
    )
    scores = dict(
        db.execute(
            select(Assessment.section_id, func.avg(Grade.adjusted_score * 100.0 / Assessment.max_marks))
            .select_from(Grade)
            .join(Submission, Submission.id == Grade.submission_id)
            .join(Assessment, Assessment.id == Submission.assessment_id)
            .where(Assessment.section_id.in_(large), Assessment.max_marks > 0)
            .group_by(Assessment.section_id)
        )
        .tuples()
        .all()
    )
    students = load_users(db, {u for s in large for u in members[s]})
    risky = {
        sid
        for sid, r in risk_for_students(db, list(students.values()), now).items()
        if r["level"] in ("elevated", "high")
    }
    out = []
    for section in db.scalars(select(Section).where(Section.id.in_(large)).options(selectinload(Section.course))):
        n = len(members[section.id])
        due = published.get(section.id, 0)
        out.append(
            {
                "code": section.course.code,
                "name": section.course.title,
                "avgScore": round(float(scores[section.id]), 1) if scores.get(section.id) is not None else 0.0,
                "completion": round(100 * submitted.get(section.id, 0) / (due * n), 1) if due else 0.0,
                "atRisk": len(members[section.id] & risky),
                "color": section.course.color,
            }
        )
    return out


# ==================================================================================================
# An advisor's students, and the support they were given (feature 29).
# ==================================================================================================


def advisees(db: Session, p: Principal) -> list[dict[str, Any]]:
    """The advisor's students with early-warning detail (trends only where the student allows "detail")."""
    p.need("student.read_assigned")
    ids = list(
        db.scalars(
            select(AdvisorAssignment.student_id).where(
                AdvisorAssignment.advisor_id == p.id, AdvisorAssignment.active.is_(True)
            )
        )
    )
    students = list(load_users(db, ids).values())
    risks = risk_for_students(db, students)
    out = []
    for card, student in zip(_risk_cards(db, students, risks), students, strict=True):
        visibility = student.preferences.advisor_visibility if student.preferences else "aggregate"
        if visibility != "detail":
            card.update(gpaTrend=[], performanceTrend=[], workloadStatus="light")
        card["visibility"] = visibility
        card["successProbability"] = round(1 - card["riskScore"] / 100, 2)
        card["priorityScore"] = card["riskScore"] + (10 if card["interventionStatus"] in ("none", "monitoring") else 0)
        out.append(card)
    return sorted(out, key=lambda c: -c["priorityScore"])


def add_intervention(db: Session, p: Principal, student_id: uuid.UUID, fields: dict[str, Any]) -> dict[str, Any]:
    p.need("intervention.manage")
    student, _ = require_assigned(db, p, student_id)
    intervention = AdvisorIntervention(
        advisor_id=p.id,
        student_id=student.id,
        kind=fields["kind"],
        summary=fields["summary"].strip(),
        notes=fields["notes"].strip(),
        follow_up_on=fields["follow_up_on"],
        risk_level_at_time=student_risk(db, student)["level"],
    )
    db.add(intervention)
    db.flush()
    audit(
        db,
        p,
        "academic.intervention_recorded",
        "academic",
        f"Advisor intervention recorded ({fields['kind']})",
        target_type="user",
        target_id=student.id,
    )
    return {
        "id": str(intervention.id),
        "kind": intervention.kind,
        "summary": intervention.summary,
        "followUpOn": iso(intervention.follow_up_on),
    }


# ==================================================================================================
# Alerts to the people who support a student after missed work (feature 18).
# ==================================================================================================


def guardian_recipients(db: Session, student: User, field: str) -> list[User]:
    """Linked guardians who opted into notifications and may see `field` for this student."""
    if field not in set(get_setting(db, student.institution_id, "guardian.allowed_fields")):
        return []
    links = db.scalars(
        select(GuardianLink).where(
            GuardianLink.student_id == student.id,
            GuardianLink.status == "active",
            GuardianLink.verified_at.is_not(None),
            GuardianLink.revoked_at.is_(None),
            GuardianLink.notify.is_(True),
        )
    )
    ids = [link.guardian_id for link in links if field in (link.permitted_fields or [])]
    return list(load_users(db, ids).values())


def _alert_row(alert: EscalationAlert, name: str) -> dict[str, Any]:
    return {
        "id": alert.id,
        "student_id": alert.student_id,
        "student_name": name,
        "rule_key": alert.rule_key,
        "level": alert.level,
        "reasons": alert.reasons,
        "status": alert.status,
        "created_at": alert.created_at,
        "why": "Rule-based alert for human review. It doesn't make any decision about the student.",
    }


def alerts(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Escalation alerts addressed to the caller (and only those), newest first."""
    rows = list(
        db.scalars(
            select(EscalationAlert)
            .where(cast(EscalationAlert.recipient_ids, JSONB).contains([str(p.id)]))
            .order_by(EscalationAlert.created_at.desc())
            .limit(200)
        )
    )
    names = user_names(db, {a.student_id for a in rows})
    return [_alert_row(a, names.get(a.student_id, "")) for a in rows]


def acknowledge_alert(db: Session, p: Principal, alert_id: uuid.UUID) -> dict[str, Any]:
    """Mark an alert as reviewed (audited once). It changes nothing about the student."""
    alert = db.get(EscalationAlert, alert_id)
    if alert is None or str(p.id) not in alert.recipient_ids:
        raise NotFound()
    if alert.status != "acknowledged":
        alert.status = "acknowledged"
        audit(
            db,
            p,
            "academic.alert_acknowledged",
            "academic",
            f"Escalation alert ({alert.rule_key}) acknowledged",
            target_type="escalation_alert",
            target_id=alert.id,
        )
    return _alert_row(alert, user_names(db, {alert.student_id}).get(alert.student_id, ""))


def _raise_alert(
    db: Session,
    student: User,
    rule: str,
    level: str,
    reasons: list[dict[str, Any]],
    recipients: list[User],
    run_key: str,
    summary: str,
    why: str,
) -> bool:
    if not recipients or db.scalar(select(EscalationAlert.id).where(EscalationAlert.run_key == run_key)):
        return False
    db.add(
        EscalationAlert(
            student_id=student.id,
            rule_key=rule,
            level=level,
            reasons=reasons,
            recipient_ids=[str(r.id) for r in recipients],
            run_key=run_key,
        )
    )
    for r in recipients:
        notify(
            db,
            r,
            "escalation",
            {"student_name": "You" if r.id == student.id else student.full_name, "summary": summary, "why": why},
            data={"student_id": str(student.id), "rule": rule},
            idempotency_key=f"{run_key}:{r.id}",
        )
    db.flush()
    return True


def run_escalations(db: Session, now: datetime | None = None) -> int:
    """Worker job. Missed: tell the student. Repeated missed (threshold in the window): tell advisor, instructors,
    TAs and guardians who may see submission status. At-risk advisees: tell the advisor (weekly per level)."""
    now = now or utcnow()
    tas = teaching("teaching_assistant")
    created = 0
    for institution in db.scalars(select(Institution)):
        rules = get_setting(db, institution.id, "escalation.rules")
        window = timedelta(days=int(rules["repeated_missed_window_days"]))
        rows = db.execute(
            join_section_course(select(Assessment, Course.code, Enrollment.student_id))
            .join(Enrollment, (Enrollment.section_id == Section.id) & (Enrollment.status == "active"))
            .where(
                Assessment.institution_id == institution.id,
                Assessment.state == "published",
                Assessment.canceled_at.is_(None),
                Assessment.due_at < now,
                Assessment.due_at >= now - window,
            )
        ).all()
        student_ids = list({sid for _, _, sid in rows})
        assessment_ids = list({a.id for a, _, _ in rows})
        overrides = overrides_for(db, student_ids, assessment_ids)
        submitted = set(submissions_for(db, student_ids, assessment_ids))
        misses: dict[uuid.UUID, list[tuple[Assessment, str]]] = defaultdict(list)
        for a, code, sid in rows:
            if max(a.due_at, overrides.get((sid, a.id), a.due_at)) < now and (sid, a.id) not in submitted:
                misses[sid].append((a, code))
        users = load_users(db, list(misses))
        for sid, items in misses.items():
            student = users.get(sid)
            if student is None:
                continue
            if rules["missed_enabled"]:
                for a, code in items:
                    created += _raise_alert(
                        db,
                        student,
                        "missed",
                        "watch",
                        [{"code": "MISSED", "text": f"No submission for {code} {a.title}."}],
                        [student],
                        f"esc:missed:{a.id}:{sid}",
                        f"You missed {code} {a.title}.",
                        "Nothing was submitted by the due date. You can contact your instructor.",
                    )
            if len(items) >= int(rules["repeated_missed_threshold"]):
                sections = {a.section_id for a, _ in items}
                recipients: list[User] = []
                if rules["notify_advisor"]:
                    recipients += list(
                        db.scalars(
                            select(User)
                            .join(AdvisorAssignment, AdvisorAssignment.advisor_id == User.id)
                            .where(AdvisorAssignment.student_id == sid, AdvisorAssignment.active.is_(True))
                        )
                    )
                for section_id in sections:
                    if rules["notify_instructor"]:
                        recipients += section_instructors(db, section_id)
                    if rules.get("notify_ta", True):
                        assistants = select(User).join(tas, tas.c.user_id == User.id)
                        recipients += db.scalars(assistants.where(tas.c.section_id == section_id))
                if rules.get("notify_guardian", True):
                    recipients += guardian_recipients(db, student, "submission_status")
                text = f"{len(items)} missed assessments in the last {window.days} days."
                created += _raise_alert(
                    db,
                    student,
                    "repeated_missed",
                    "elevated",
                    [{"code": "REPEATED_MISSED", "text": text}],
                    list({r.id: r for r in recipients}.values()),
                    f"esc:repeat:{sid}:{now.date().isoformat()}",
                    text,
                    "You support this student, and the repeated-missed rule fired. Review before acting.",
                )
        minimum = RISK_LEVEL_ORDER.index(rules["at_risk_min_level"])
        advised = db.execute(
            select(AdvisorAssignment.student_id, AdvisorAssignment.advisor_id)
            .join(User, User.id == AdvisorAssignment.student_id)
            .where(AdvisorAssignment.active.is_(True), User.institution_id == institution.id)
        ).all()
        people = load_users(db, {i for row in advised for i in row})
        for student_id, advisor_id in advised:
            student, advisor = people.get(student_id), people.get(advisor_id)
            if student is None or advisor is None:
                continue
            risk = student_risk(db, student, now)
            if RISK_LEVEL_ORDER.index(risk["level"]) >= minimum:
                created += _raise_alert(
                    db,
                    student,
                    "at_risk",
                    risk["level"],
                    risk["reasons"],
                    [advisor],
                    f"esc:risk:{student.id}:{now:%G-W%V}:{risk['level']}:{advisor_id}",
                    f"Early-warning level: {risk['level']}.",
                    "You're this student's advisor and the early-warning rule fired.",
                )
    return created


# ==================================================================================================
# Reports as Excel or PDF files, built in the background (feature 23).
# ==================================================================================================


log = logging.getLogger("app.reports")
# What the numbers mean, for the second sheet of the Excel file: metric, formula, denominator, what is left out.
NOT_COUNTED = "Canceled, draft and scheduled assessments; dropped enrollments; items not yet due"
DUE_ITEMS = "Due items: enrolled student x published assessment, effective due date in period and passed"
METRICS = [
    ("On time", "on_time / due_items", DUE_ITEMS, NOT_COUNTED),
    ("Late", "late / due_items", DUE_ITEMS, NOT_COUNTED),
    ("Missing", "missing / due_items", DUE_ITEMS, NOT_COUNTED),
    ("Grade distribution", "count of adjusted_score / max_marks in letter bands", "Graded submissions", NOT_COUNTED),
    ("Estimated vs actual effort", "sum of logged hours vs estimates per week", "Estimated hours", NOT_COUNTED),
]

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


def to_xlsx(title: str, columns: list[str], rows: list[list[Any]], meta: dict[str, Any]) -> bytes:
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Report"
    ws.append(columns)
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for row in rows:
        ws.append(row)
        for cell in ws[ws.max_row]:
            if cell.data_type == "f":  # a title that starts with "=" stays text
                cell.data_type = "s"
    ws.freeze_panes = "A2"
    about = wb.create_sheet("About")
    about.append(["Report", title])
    for key, value in meta.items():
        about.append([key, str(value)])
    about.append([])
    about.append(["Metric", "Formula", "Denominator", "Exclusions"])
    for metric in METRICS:
        about.append(metric)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def to_pdf(title: str, columns: list[str], rows: list[list[Any]], meta: dict[str, Any]) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), title=title)
    styles = getSampleStyleSheet()
    story: list[Any] = [Paragraph(title, styles["Title"])]
    story += [Paragraph(f"<b>{k}</b>: {escape(str(v))}", styles["Normal"]) for k, v in meta.items()]
    story.append(Spacer(1, 12))
    table = Table([columns] + [[str(c) for c in r] for r in rows[:2000]], repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8ECEA")),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#C9CFCB")),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
            ]
        )
    )
    story.append(table)
    if len(rows) > 2000:
        story.append(
            Paragraph("Only the first 2,000 rows are shown. Use the Excel export for all rows.", styles["Italic"])
        )
    doc.build(story)
    return buf.getvalue()


REPORT_MEDIA = {"xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "pdf": "application/pdf"}


def _report_row(r: ReportExport) -> dict[str, Any]:
    return {
        "id": r.id,
        "kind": r.kind,
        "file_format": r.file_format,
        "status": r.status,
        "row_count": r.row_count,
        "error": r.error,
        "created_at": r.created_at,
        "finished_at": r.finished_at,
    }


def _require_report_access(db: Session, p: Principal, kind: str, student_id: uuid.UUID | None) -> None:
    if kind == "student_progress":
        if student_id is None:
            raise ValidationFailed("Choose a student for this report.", code="STUDENT_REQUIRED")
        if not can_export_student(db, p, student_id):
            raise PermissionDenied("You don't have access to this student's report.")
    elif not (p.holds(REPORT_REQUIRED_CAP[kind]) or (kind == "risk_list" and p.holds("student.read_assigned"))):
        raise PermissionDenied("You don't have access to this report.")


def my_reports(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.need("report.export", "report.export_student")
    rows = db.scalars(
        select(ReportExport).where(ReportExport.requested_by == p.id).order_by(ReportExport.created_at.desc()).limit(50)
    )
    return [_report_row(r) for r in rows]


def request_report(db: Session, p: Principal, kind: str, file_format: str, scope: AnalyticsScope) -> dict[str, Any]:
    """Record an export request (audited). The file is built right after the request commits (`build_report`)."""
    p.need("report.export", "report.export_student")
    _require_report_access(db, p, kind, scope.student_id)
    scope.check()
    filters = {
        "date_from": scope.date_from.isoformat(),
        "date_to": scope.date_to.isoformat(),
        "section_id": str(scope.section_id) if scope.section_id else None,
        "student_id": str(scope.student_id) if scope.student_id else None,
    }
    export = ReportExport(requested_by=p.id, kind=kind, file_format=file_format, filters=filters)
    db.add(export)
    db.flush()
    audit(
        db,
        p,
        "export.report_requested",
        "export",
        f"{kind} report requested",
        target_type="report",
        target_id=export.id,
        meta={"format": file_format, "filters": filters},
    )
    return _report_row(export)


def build_report(db: Session, export_id: uuid.UUID) -> None:
    """Build the file for a queued export. Access is re-checked as the requester; failures are recorded on the row."""
    export = db.scalar(select(ReportExport).where(ReportExport.id == export_id).with_for_update(skip_locked=True))
    if export is None or export.status != "queued":
        return
    user = db.get(User, export.requested_by)
    assert user is not None
    p = principal_of(db, user)
    try:
        f = export.filters
        scope = AnalyticsScope(
            date.fromisoformat(f["date_from"]),
            date.fromisoformat(f["date_to"]),
            uuid.UUID(f["section_id"]) if f.get("section_id") else None,
            uuid.UUID(f["student_id"]) if f.get("student_id") else None,
        )
        _require_report_access(db, p, export.kind, scope.student_id)
        columns, rows, meta = _report_rows(db, p, export.kind, scope)
        meta = {
            "Generated (UTC)": utcnow().strftime("%Y-%m-%d %H:%M"),
            "Period": f"{scope.date_from} to {scope.date_to}",
            **meta,
        }
        title = export.kind.replace("_", " ").capitalize() + " report"
        data = (
            to_xlsx(title, columns, rows, meta) if export.file_format == "xlsx" else to_pdf(title, columns, rows, meta)
        )
        export.status, export.storage_key, export.row_count = "ready", store_bytes(data), len(rows)
    except PermissionDenied:
        export.status, export.error = "failed", "Access no longer permitted"
    except Exception as exc:  # noqa: BLE001 - recorded on the export; the requester sees it in the list
        log.exception("report_generation_failed", extra={"export_id": str(export_id), "kind": export.kind})
        export.status, export.error = "failed", f"{type(exc).__name__}: {exc}"[:300]
    export.finished_at = utcnow()
    db.flush()


def _fmt(value: datetime | None) -> str:
    return value.strftime("%Y-%m-%d %H:%M") if value else ""


def _report_rows(
    db: Session, p: Principal, kind: str, scope: AnalyticsScope
) -> tuple[list[str], list[list[Any]], dict[str, Any]]:
    if kind == "student_progress":
        return _progress_rows(db, p, scope)
    if kind in ("workload", "department_workload"):
        sections = scoped_sections(db, p, "workload.read", scope.section_id) or scoped_sections(
            db, p, "analytics.read", scope.section_id
        )
        tz = zone(institution_timezone(db, p.institution_id))
        min_weight, major_kinds, _, _ = clash_settings(db, p.institution_id)
        totals: dict[str, list[Any]] = {}
        for code, title, kind_, weight, hours in db.execute(
            select(Course.code, Course.title, Assessment.kind, Assessment.weight, Assessment.estimated_effort_hours)
            .join(Section, Section.course_id == Course.id)
            .join(Assessment, Assessment.section_id == Section.id)
            .where(
                Section.id.in_(sections),
                Assessment.state == "published",
                Assessment.canceled_at.is_(None),
                Assessment.due_at >= local_midnight(scope.date_from, tz),
                Assessment.due_at < local_midnight(scope.date_to, tz),
            )
        ):
            row = totals.setdefault(code, [code, title, 0, 0, 0.0])
            row[2] += 1
            row[3] += 1 if is_major(kind_, float(weight), min_weight, major_kinds) else 0
            row[4] = round(row[4] + hours, 2)
        rows = sorted(totals.values(), key=lambda r: -r[4])
        return ["Course", "Title", "Assessments", "Major", "Estimated hours"], rows, {"Rows": len(rows)}
    if kind == "deadlines":
        sections = scoped_sections(db, p, "analytics.read", scope.section_id)
        found = db.execute(
            join_section_course(
                select(
                    Course.code,
                    Assessment.title,
                    Assessment.kind,
                    Assessment.due_at,
                    Assessment.weight,
                    Assessment.estimated_effort_hours,
                    Assessment.state,
                )
            )
            .where(Section.id.in_(sections), Assessment.canceled_at.is_(None))
            .order_by(Assessment.due_at)
        ).all()
        return (
            ["Course", "Assessment", "Type", "Due (UTC)", "Weight %", "Estimated hours", "State"],
            [[c, t, k, _fmt(d), float(w), e, s] for c, t, k, d, w, e, s in found],
            {"Rows": len(found)},
        )
    if kind == "extension_history":  # reasons are excluded on purpose (data minimisation)
        sections = scoped_sections(db, p, "extension.read", scope.section_id)
        found = db.execute(
            join_section_course(
                select(
                    Course.code,
                    Assessment.title,
                    User.full_name,
                    ExtensionRequest.status,
                    ExtensionRequest.original_due_at,
                    ExtensionRequest.requested_due_at,
                    ExtensionRequest.approved_due_at,
                    ExtensionRequest.created_at,
                    ExtensionRequest.reviewed_at,
                ).join(Assessment, Assessment.id == ExtensionRequest.assessment_id)
            )
            .join(User, User.id == ExtensionRequest.student_id)
            .where(Section.id.in_(sections))
            .order_by(ExtensionRequest.created_at)
        ).all()
        return (
            [
                "Course",
                "Assessment",
                "Student",
                "Status",
                "Original due",
                "Requested",
                "Approved",
                "Requested at",
                "Decided at",
            ],
            [[c, t, n, s, _fmt(o), _fmt(r), _fmt(a), _fmt(cr), _fmt(de)] for c, t, n, s, o, r, a, cr, de in found],
            {"Rows": len(found)},
        )
    if kind == "late_submissions":
        items = [
            r
            for r in due_items(db, p, scope, scoped_sections(db, p, "submission.read", scope.section_id))
            if r["status"] == "late"
        ]
        names = user_names(db, {r["student_id"] for r in items})
        return (
            ["Course", "Assessment", "Student", "Effective due", "Submitted"],
            [
                [
                    r["course_code"],
                    r["assessment"],
                    names.get(r["student_id"], ""),
                    _fmt(r["effective_due_at"]),
                    _fmt(r["submitted_at"]),
                ]
                for r in items
            ],
            {"Rows": len(items)},
        )
    # risk_list
    students = risk_population(db, p)
    risks = risk_for_students(db, students)
    rows = [
        [
            s.full_name,
            risks[s.id]["level"],
            "; ".join(x["text"] for x in risks[s.id]["reasons"]),
            " ".join(risks[s.id]["support_actions"]),
        ]
        for s in sorted(students, key=lambda u: u.full_name)
        if risks[s.id]["level"] != "none"
    ]
    return (
        ["Student", "Level", "Reasons", "Suggested support"],
        rows,
        {"Rows": len(rows), "Note": "Rule-based indicators for human review only."},
    )


def _progress_rows(
    db: Session, p: Principal, scope: AnalyticsScope
) -> tuple[list[str], list[list[Any]], dict[str, Any]]:
    """One student's progress. Guardians see only the fields their link permits and never study logs."""
    assert scope.student_id is not None
    student = db.get(User, scope.student_id)
    assert student is not None
    shared = guardian_fields(db, p, student.id)
    is_guardian = bool(shared) and advisor_level(db, p, student.id) is None and not p.holds("report.export")
    if is_guardian and "deadlines" not in (shared or set()):
        raise PermissionDenied("The student hasn't shared deadlines with you.")
    tz = zone(student.timezone)
    start, end, now = local_midnight(scope.date_from, tz), local_midnight(scope.date_to, tz), utcnow()
    items = [
        i
        for i in student_work_items(db, [student], start, end)[student.id]
        if i.source == "assessment" and i.due_at < end
    ]
    logged: dict[Any, float] = {}
    if not is_guardian:
        logged = {
            aid: (secs or 0) / 3600
            for aid, secs in db.execute(
                select(TimeEntry.assessment_id, func.sum(TimeEntry.accumulated_seconds))
                .where(TimeEntry.student_id == student.id, TimeEntry.state == "stopped")
                .group_by(TimeEntry.assessment_id)
            )
        }
    show_status = not is_guardian or "submission_status" in (shared or set())
    columns = (
        ["Course", "Assessment", "Type", "Due"]
        + (["Status"] if show_status else [])
        + ([] if is_guardian else ["Estimated hours", "Logged hours"])
    )
    rows = []
    for it in sorted(items, key=lambda i: i.due_at):
        row: list[Any] = [it.course_code, it.title, it.kind, it.due_at.astimezone(tz).strftime("%Y-%m-%d %H:%M")]
        if show_status:
            row.append("Submitted" if it.submitted else "Missing" if it.due_at < now else "Upcoming")
        if not is_guardian:
            row += [round(float(it.effort_hours or 0), 1), round(logged.get(it.id, 0.0), 1)]
        rows.append(row)
    audit(
        db,
        p,
        "read.student_progress_report",
        "read",
        "Student progress report built",
        target_type="user",
        target_id=student.id,
    )
    return columns, rows, {"Rows": len(rows), "Student": student.full_name}


def report_students(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Advisees and linked students the caller may export a progress report for."""
    p.need("report.export", "report.export_student")
    ids: set[uuid.UUID] = set()
    if p.holds("report.export_student"):
        ids |= set(
            db.scalars(
                select(AdvisorAssignment.student_id).where(
                    AdvisorAssignment.advisor_id == p.id, AdvisorAssignment.active.is_(True)
                )
            )
        )
        ids |= set(
            db.scalars(
                select(GuardianLink.student_id).where(GuardianLink.guardian_id == p.id, GuardianLink.status == "active")
            )
        )
    users = load_users(db, [i for i in ids if can_export_student(db, p, i)])
    return sorted(
        ({"id": str(u.id), "name": u.full_name, "studentId": u.external_id or ""} for u in users.values()),
        key=lambda x: x["name"],
    )


def download_report(db: Session, p: Principal, report_id: uuid.UUID) -> tuple[str, str, bytes]:
    """The caller's own finished report (download audited): (filename, media type, bytes)."""
    p.need("report.export", "report.export_student")
    export = db.get(ReportExport, report_id)
    if export is None or export.requested_by != p.id or export.status != "ready" or not export.storage_key:
        raise NotFound()
    try:
        data = load_bytes(export.storage_key)
    except FileNotFoundError as exc:
        raise NotFound("The report file has expired. Generate it again.") from exc
    audit(
        db,
        p,
        "export.report_downloaded",
        "export",
        f"{export.kind} report downloaded",
        target_type="report",
        target_id=export.id,
    )
    return f"{export.kind}.{export.file_format}", REPORT_MEDIA[export.file_format], data


def build_report_in_background(export_id: uuid.UUID) -> None:
    """Runs after the request that asked for the report was saved. The worker builds any that were left behind."""
    with database.SessionLocal() as db:
        build_report(db, export_id)
        db.commit()


# ==================================================================================================
# Report exporters (F23)
# ==================================================================================================


REPORT_STAFF_ROLES = {"coordinator", "admin", "superadmin", "department_head"}  # besides the teachers of the section


def _role_keys(p: SignedInUser) -> set[str]:
    roles = getattr(p, "roles", None) or getattr(p, "role_keys", None) or []
    return {r.lower() if isinstance(r, str) else str(getattr(r, "key", r)).lower() for r in roles}


def _require_section_staff(db: Session, section: Section, p: SignedInUser) -> None:
    if not _role_keys(p) & REPORT_STAFF_ROLES and p.id not in section_teachers(db, section, {"instructor"}):
        raise PermissionDenied("Only assigned staff can export section reports.")


def build_student_workload_xlsx(
    db: Session, student_id: uuid.UUID | None, p: SignedInUser
) -> tuple[bytes, str]:
    dash = dashboard.get_personal_dashboard(db, student_id, p)

    wb = Workbook()
    ws_summary = wb.active
    ws_summary.title = "Summary"
    ws_summary.append(["Metric", "Value"])
    ws_summary.append(["Student ID", str(dash.student_id)])
    ws_summary.append(["Generated At (UTC)", datetime.now(timezone.utc).isoformat()])
    ws_summary.append(["Available Hours / Week", dash.available_hours_per_week])
    ws_summary.append(["Estimated Hours (Next 7d)", dash.estimated_hours_next_7_days])
    ws_summary.append(["Workload Level", dash.workload_level])
    ws_summary.append(["Completion %", dash.completion_percent])
    ws_summary.append(["Upcoming (7d)", dash.upcoming_7_days_count])
    ws_summary.append(["Overdue", dash.overdue_count])

    ws_deadlines = wb.create_sheet("Deadlines")
    ws_deadlines.append([
        "Bucket",
        "Course",
        "Title",
        "Type",
        "Effective Due (UTC)",
        "Class Due (UTC)",
        "Override",
        "Est. Hours",
        "Submitted",
    ])
    for item in dash.upcoming_deadlines:
        ws_deadlines.append([
            "upcoming_7d",
            item.course_code,
            item.title,
            item.assessment_type,
            item.effective_due_at.isoformat(),
            item.class_due_at.isoformat(),
            "yes" if item.has_override else "no",
            item.estimated_effort_hours,
            "yes" if item.submitted else "no",
        ])
    for item in dash.overdue_deadlines:
        ws_deadlines.append([
            "overdue",
            item.course_code,
            item.title,
            item.assessment_type,
            item.effective_due_at.isoformat(),
            item.class_due_at.isoformat(),
            "yes" if item.has_override else "no",
            item.estimated_effort_hours,
            "yes" if item.submitted else "no",
        ])

    ws_courses = wb.create_sheet("By Course")
    ws_courses.append([
        "Course Code",
        "Course Title",
        "Total Assessments",
        "Completed",
        "Est. Hours (7d)",
    ])
    for c in dash.by_course:
        ws_courses.append([
            c.course_code,
            c.course_title,
            c.total_assessments,
            c.completed_assessments,
            c.estimated_hours_next_7_days,
        ])

    buf = io.BytesIO()
    wb.save(buf)
    filename = f"workload-report-{dash.student_id}.xlsx"
    return buf.getvalue(), filename


def build_student_workload_pdf(
    db: Session, student_id: uuid.UUID | None, p: SignedInUser
) -> tuple[bytes, str]:
    dash = dashboard.get_personal_dashboard(db, student_id, p)

    buf = io.BytesIO()
    pdf = canvas.Canvas(buf, pagesize=letter)
    _, height = letter
    y = height - 54

    def write_line(text: str, step: int = 16) -> None:
        nonlocal y
        if y < 54:
            pdf.showPage()
            y = height - 54
        pdf.drawString(54, y, text[:110])
        y -= step

    pdf.setFont("Helvetica-Bold", 14)
    write_line("Workload & Deadlines Report (F23)", step=24)

    pdf.setFont("Helvetica", 10)
    write_line(f"Student ID: {dash.student_id}")
    write_line(f"As Of (UTC): {dash.as_of.isoformat()}")
    write_line(
        f"Workload: {dash.workload_level} "
        f"({dash.estimated_hours_next_7_days}h / {dash.available_hours_per_week}h per week)"
    )
    write_line(
        f"Completion: {dash.completion_percent}% | "
        f"Upcoming (7d): {dash.upcoming_7_days_count} | Overdue: {dash.overdue_count}",
        step=22,
    )

    pdf.setFont("Helvetica-Bold", 11)
    write_line("Upcoming Deadlines (Next 7 Days)", step=18)
    pdf.setFont("Helvetica", 9)
    for item in dash.upcoming_deadlines:
        ov = " [OVERRIDE]" if item.has_override else ""
        write_line(
            f"- [{item.course_code}] {item.title} | Due: {item.effective_due_at:%Y-%m-%d %H:%M UTC}{ov} | {item.estimated_effort_hours}h"
        )

    pdf.setFont("Helvetica-Bold", 11)
    write_line("Overdue Deadlines", step=18)
    pdf.setFont("Helvetica", 9)
    for item in dash.overdue_deadlines:
        write_line(
            f"- [{item.course_code}] {item.title} | Due: {item.effective_due_at:%Y-%m-%d %H:%M UTC} | {item.estimated_effort_hours}h"
        )

    pdf.showPage()
    pdf.save()
    filename = f"workload-report-{dash.student_id}.pdf"
    return buf.getvalue(), filename


def build_section_submissions_xlsx(
    db: Session, section_id: uuid.UUID, p: SignedInUser
) -> tuple[bytes, str]:
    section = db.get(Section, section_id)
    if not section or section.institution_id != p.institution_id:
        raise NotFound("Section not found.")
    _require_section_staff(db, section, p)

    assessments = db.query(Assessment).filter(Assessment.section_id == section_id).all()
    assessment_map = {a.id: a for a in assessments}
    assessment_ids = list(assessment_map.keys())

    enrollments = (
        db.query(Enrollment)
        .filter(Enrollment.section_id == section_id, Enrollment.status == "active")
        .all()
    )
    student_ids = [e.student_id for e in enrollments]
    users = {u.id: u for u in db.query(User).filter(User.id.in_(student_ids)).all()} if student_ids else {}

    submissions = (
        db.query(Submission)
        .filter(Submission.assessment_id.in_(assessment_ids))
        .all()
        if assessment_ids
        else []
    )
    sub_map = {(s.assessment_id, s.student_id): s for s in submissions}

    wb = Workbook()
    ws = wb.active
    ws.title = "Submissions"
    ws.append([
        "Student Email",
        "Student Name",
        "Assessment",
        "Submitted At (UTC)",
        "Raw Score",
        "Penalty %",
        "Waived",
        "Final Score",
    ])

    for e in enrollments:
        user = users.get(e.student_id)
        for a in assessments:
            sub = sub_map.get((a.id, e.student_id))
            ws.append([
                user.email if user else str(e.student_id),
                user.full_name if user else "",
                a.title,
                sub.submitted_at.isoformat() if sub else "",
                sub.raw_score if sub else None,
                sub.penalty_percent if sub else None,
                "yes" if (sub and sub.waived) else "no",
                sub.adjusted_score if sub else None,
            ])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue(), f"section-{section_id}-submissions.xlsx"


# ==================================================================================================
# What a guardian sees of the linked student (feature 26).
# ==================================================================================================


def parent_summary(db: Session, p: Principal) -> dict[str, Any]:
    """The guardian dashboard for the linked student, limited to the fields the link (and institution) permit.
    Study logs and risk information are never shared with guardians."""
    p.need("guardian.read_linked")
    student_id = db.scalar(
        select(GuardianLink.student_id).where(GuardianLink.guardian_id == p.id, GuardianLink.status == "active")
    )
    student = db.get(User, student_id) if student_id else None
    if student is None:
        raise NotFound("No active link to a student yet. Ask the student for an invite code.")
    fields = guardian_fields(db, p, student.id) or set()
    term = current_term(db, student.institution_id)
    now = utcnow()
    items = [
        i
        for i in student_work_items(db, [student], now - timedelta(days=120), now + timedelta(days=7))[student.id]
        if i.source == "assessment"
    ]
    out: dict[str, Any] = {
        "student": {
            "name": student.full_name,
            "studentId": student.external_id or "",
            "program": student.department or "",
            "semester": term.name if term else "",
            "year": f"{term.start_date.year} / {term.start_date.year + 1}" if term else "",
            "avatarInitials": student.avatar_initials or initials_of(student.full_name),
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
        "workloadLevel": None,
    }
    if "workload_level" in fields:
        first = week_start(now.astimezone(zone(student.timezone)).date())
        out["workloadLevel"] = week_summary(db, student, first, items)["level"]
    if "grades" in fields:
        overall = db.scalar(
            select(func.avg(Grade.adjusted_score * 100.0 / Assessment.max_marks))
            .select_from(Grade)
            .join(Submission, Submission.id == Grade.submission_id)
            .join(Assessment, Assessment.id == Submission.assessment_id)
            .where(Submission.student_id == student.id, Assessment.max_marks > 0)
        )
        out["gpa"] = gpa_from_percent(float(overall or 0))
        out["gpaTrend"] = [gpa_from_percent(x) for x in period_scores(db, [student.id], 6, 30)[student.id]]
    if "submission_status" in fields:
        due = [i for i in items if i.due_at < now]
        out["assignmentsCompleted"], out["assignmentsTotal"] = sum(1 for i in due if i.submitted), len(due)
        sections = readable_sections(db, principal_of(db, student), active_only=True)
        totals = dict(
            db.execute(
                select(Assessment.section_id, func.count())
                .where(
                    Assessment.section_id.in_([s.id for s in sections]),
                    Assessment.state == "published",
                    Assessment.canceled_at.is_(None),
                )
                .group_by(Assessment.section_id)
            )
            .tuples()
            .all()
        )
        done = dict(
            db.execute(
                select(Assessment.section_id, func.count())
                .select_from(Submission)
                .join(Assessment, Assessment.id == Submission.assessment_id)
                .where(Submission.student_id == student.id)
                .group_by(Assessment.section_id)
            )
            .tuples()
            .all()
        )
        cards = (
            {c["id"]: c for c in course_cards(db, principal_of(db, student), sections, now)}
            if "grades" in fields
            else {}
        )
        out["courseProgress"] = [
            {
                "code": s.course.code,
                "name": s.course.title,
                "color": s.course.color,
                "grade": (cards.get(str(s.id)) or {}).get("grade") or "—",
                "progress": round(100 * done.get(s.id, 0) / totals[s.id]) if totals.get(s.id) else 0,
            }
            for s in sections
        ]
    if "deadlines" in fields:
        out["upcomingDeadlines"] = [
            {"title": i.title, "course": i.course_code, "dueAt": iso(i.due_at), "submitted": i.submitted}
            for i in sorted(items, key=lambda i: i.due_at)
            if now <= i.due_at < now + timedelta(days=7)
        ]
        out["announcements"] = announcements(db, principal_of(db, student))[:5]
    return out
