"""Submission and progress analytics (F21) and at-risk student early warning (F22)."""

# The analytics layer: one documented definition per metric (ADR-0003).
#
# Dashboards, exports and AI explanations all read these definitions; numbers
# are computed in `service.py` from the same filtered row set. Nothing here is
# causal, and AI is never the source of a statistic.
#
# Shared conventions
# - Unit of analysis for submission metrics: a *due item* = (published,
#   non-canceled assessment, actively enrolled student) whose effective due
#   date (extension-aware) falls in the period and has passed `as_of`.
# - Period: [date_from, date_to) in the institution time zone, by effective
#   due date. Comparison period: the immediately preceding window of equal length.
# - Cohort size: distinct students contributing due items.
# - Exclusions: canceled assessments; drafts/scheduled; dropped enrollments.
#   Archived terms are included (historical reporting is preserved).
# - Small cohorts: if cohort size < `analytics.min_cohort_size` (default 10),
#   values are suppressed (null) and `suppressed=true`.
# - Low volume: denominators under 5 are flagged `low_volume=true`.
# - Skewed measures (effort hours, turnaround) report median and p90.
#
# Rule-based early-warning indicator. Explainable: every level carries the
# reasons that produced it and suggested support actions. It supports human
# review and never triggers disciplinary, grading or eligibility decisions.
#
# Level (thresholds in `risk.rules`, window = last `window_days`):
#     high      missing >= missing_high
#     elevated  missing >= missing_elevated, or (missing >= missing_watch and
#               late_rate >= late_rate_watch)
#     watch     missing >= missing_watch, or late_rate >= late_rate_watch, or
#               overloaded weeks in the next 2 >= overloaded_weeks_watch
#     none      otherwise
#
# Analytics queries. Scope is applied in SQL via section_ids_stmt(p,
# 'analytics.read'); every figure comes from `due_items()` + the definitions
# in metrics.py so charts, tables and exports agree.

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.controllers.constants import (
    MAX_ROWS,
    RISK_RULE_SCORE,
    RISK_UI,
    SUPPORT_ACTIONS,
)
from app.controllers.controllers import get_setting, record
from app.controllers.data_types import Filters
from app.controllers.domains.clashes import _last_six_months, clash_count
from app.controllers.domains.extensions import extension_stats
from app.controllers.domains.workload import _period_scores, _student_overall, week_summary
from app.controllers.formatting import (
    _analytics_filters,
    _gpa,
    _iso,
    _rate,
)
from app.controllers.permissions import (
    Principal,
)
from app.controllers.queries import (
    _min_n,
    _score_pct,
    institution_timezone,
    join_section_course,
    load_users,
    scoped_sections,
    section_students,
    student_assessments,
    student_items_many,
)
from app.controllers.workload_math import WorkItem, percentile, week_start
from app.models.models import (
    AdvisorAssignment,
    AdvisorIntervention,
    Assessment,
    Cohort,
    Course,
    DueDateOverride,
    EffortLog,
    Enrollment,
    Program,
    Section,
    StudentRiskScore,
    Submission,
    TimeEntry,
    User,
)
from app.utils import (
    PermissionDenied,
    utcnow,
    zone,
)


# Feature F21 / FR-21 — Submission and Progress Analytics (Owner: Member 4)
def due_items(db: Session, p: Principal, f: Filters, now: datetime | None = None) -> list[dict[str, Any]]:
    now = now or utcnow()
    tz = zone(institution_timezone(db, p.institution_id))
    start = datetime.combine(f.date_from, time(0), tzinfo=tz)
    end = datetime.combine(f.date_to, time(0), tzinfo=tz)
    sections = scoped_sections(db, p, f)
    if not sections:
        return []
    stmt = (
        join_section_course(
            select(
                Assessment,
                Course.code,
                Section.code,
                Enrollment.student_id,
                DueDateOverride.due_at,
                Submission,
                EffortLog.hours,
            )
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
        .limit(MAX_ROWS)
    )
    if f.assessment_type:
        stmt = stmt.where(Assessment.kind == f.assessment_type)
    out = []
    for a, ccode, scode, sid, ov, sub, effort in db.execute(stmt).all():
        eff = max(a.due_at, ov) if ov else a.due_at
        if not (start <= eff < end) or eff > now:
            continue
        status = "missing" if sub is None else ("late" if sub.is_late else "on_time")
        if f.status and status != f.status:
            continue
        out.append(
            {
                "assessment_id": a.id,
                "assessment": a.title,
                "kind": a.kind,
                "course_code": ccode,
                "section_code": scode,
                "section_id": a.section_id,
                "student_id": sid,
                "effective_due_at": eff,
                "status": status,
                "submitted_at": sub.submitted_at if sub else None,
                "adjusted_score": sub.adjusted_score if sub else None,
                "max_marks": a.max_marks,
                "estimated_hours": a.estimated_effort_hours,
                "actual_hours": effort,
                "week": (eff.astimezone(tz).date() - timedelta(days=eff.astimezone(tz).weekday())),
            }
        )
    return out


# Feature F21 / FR-21 — Submission and Progress Analytics (Owner: Member 4)
def summarize(rows: list[dict[str, Any]], min_n: int) -> dict[str, Any]:
    cohort = len({r["student_id"] for r in rows})
    counts = {k: sum(1 for r in rows if r["status"] == k) for k in ("on_time", "late", "missing")}
    den = len(rows)
    suppressed = cohort < min_n
    rates: dict[str, Any] = {}
    for key, num in (
        ("on_time_rate", counts["on_time"]),
        ("late_rate", counts["late"]),
        ("missing_rate", counts["missing"]),
        ("submitted_rate", counts["on_time"] + counts["late"]),
    ):
        rates[key] = {
            "numerator": None if suppressed else num,
            "denominator": None if suppressed else den,
            "value": None if suppressed else _rate(num, den),
        }
    leads = [(r["effective_due_at"] - r["submitted_at"]).total_seconds() / 3600 for r in rows if r["submitted_at"]]
    return {
        "cohort_size": cohort,
        "due_items": None if suppressed else den,
        "suppressed": suppressed,
        "low_volume": den < 5,
        "counts": None if suppressed else counts,
        "rates": rates,
        "submission_lead_hours": None
        if suppressed
        else {"median": percentile(leads, 50), "p90": percentile(leads, 90), "n": len(leads)},
    }


def grade_distribution(rows: list[dict[str, Any]], min_n: int) -> dict[str, Any]:
    graded = [r for r in rows if r["adjusted_score"] is not None and r["max_marks"]]
    students = len({r["student_id"] for r in graded})
    bands = {f"{lo}-{lo + 9 if lo < 90 else 100}": 0 for lo in range(0, 100, 10)}
    for r in graded:
        pct = 100 * r["adjusted_score"] / r["max_marks"]
        lo = min(90, int(pct // 10) * 10)
        bands[f"{lo}-{lo + 9 if lo < 90 else 100}"] += 1
    sup = students < min_n
    return {
        "suppressed": sup,
        "cohort_size": students,
        "n": None if sup else len(graded),
        "bands": None if sup else bands,
    }


def effort(rows: list[dict[str, Any]], min_n: int) -> dict[str, Any]:
    reported = [r for r in rows if r["actual_hours"] is not None]
    students = len({r["student_id"] for r in reported})
    if students < min_n:
        return {"suppressed": True, "cohort_size": students, "by_assessment": None}
    by: dict[uuid.UUID, dict[str, Any]] = {}
    for r in reported:
        d = by.setdefault(
            r["assessment_id"],
            {
                "assessment": r["assessment"],
                "course_code": r["course_code"],
                "estimated_hours": r["estimated_hours"],
                "actual": [],
            },
        )
        d["actual"].append(r["actual_hours"])
    out = []
    for d in by.values():
        med = percentile(d["actual"], 50)
        out.append(
            {
                "assessment": d["assessment"],
                "course_code": d["course_code"],
                "estimated_hours": d["estimated_hours"],
                "actual_median": med,
                "actual_p90": percentile(d["actual"], 90),
                "n": len(d["actual"]),
                "ratio": round(med / d["estimated_hours"], 3) if med is not None and d["estimated_hours"] else None,
            }
        )
    return {"suppressed": False, "cohort_size": students, "by_assessment": out}


def breakdown(rows: list[dict[str, Any]], key: str, min_n: int) -> list[dict[str, Any]]:
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        groups[str(r[key])].append(r)
    return [{"group": g, **summarize(v, min_n)} for g, v in sorted(groups.items())]


def trend(rows: list[dict[str, Any]], min_n: int) -> list[dict[str, Any]]:
    groups: dict[date, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        groups[r["week"]].append(r)
    return [{"week_start": w, **summarize(v, min_n)} for w, v in sorted(groups.items())]


# Feature F21 / FR-21 — Submission and Progress Analytics (Owner: Member 4)
def analytics_overview(db: Session, p: Principal, f: Filters, now: datetime | None = None) -> dict[str, Any]:
    f.validate()
    now = now or utcnow()
    min_n = int(get_setting(db, p.institution_id, "analytics.min_cohort_size"))
    rows = due_items(db, p, f, now)
    prior_rows = due_items(db, p, f.prior(), now)
    cur, prev = summarize(rows, min_n), summarize(prior_rows, min_n)
    change = {}
    for k in cur["rates"]:
        a, b = cur["rates"][k]["value"], prev["rates"][k]["value"]
        change[k] = round(a - b, 4) if a is not None and b is not None else None
    sections = scoped_sections(db, p, f)
    return {
        "filters": f.as_dict(),
        "as_of": now,
        "freshness": "live",
        "timezone": institution_timezone(db, p.institution_id),
        "min_cohort_size": min_n,
        "current": cur,
        "prior": {"date_from": f.prior().date_from, "date_to": f.prior().date_to, **prev},
        "change_vs_prior": change,
        "by_course": breakdown(rows, "course_code", min_n),
        "by_section": breakdown(rows, "section_code", min_n),
        "trend": trend(rows, min_n),
        "grades": grade_distribution(rows, min_n),
        "effort": effort(rows, min_n),
        "extensions": extension_stats(db, p, f),
        "clashes": clash_count(db, sections),
        "sections_in_scope": len(sections),
    }


def ui_submission_analytics(db: Session, p: Principal) -> dict[str, Any]:
    if not (p.has("analytics.read") or p.has("risk.read")):
        raise PermissionDenied()
    f = _analytics_filters()
    min_n = int(get_setting(db, p.institution_id, "analytics.min_cohort_size"))
    rows = due_items(db, p, f)
    s = summarize(rows, min_n)
    g = grade_distribution(rows, min_n)
    e = effort(rows, min_n)

    def pct(k: str) -> float:
        v = s["rates"][k]["value"]
        return round(100 * v, 1) if v is not None else 0.0

    trend_rows = []
    for w in trend(rows, min_n):
        c = w["counts"] or {"on_time": 0, "late": 0, "missing": 0}
        trend_rows.append(
            {"week": f"{w['week_start']:%d %b}", "onTime": c["on_time"], "late": c["late"], "missing": c["missing"]}
        )
    lead = s["submission_lead_hours"]
    return {
        "suppressed": s["suppressed"],
        "cohortSize": s["cohort_size"],
        "onTimeRate": pct("on_time_rate"),
        "lateRate": pct("late_rate"),
        "missingRate": pct("missing_rate"),
        "avgCompletionHours": round(lead["median"], 1) if lead and lead["median"] is not None else 0.0,
        "gradeDistribution": [{"grade": k, "count": v} for k, v in (g["bands"] or {}).items()],
        "effortComparison": [
            {
                "week": x["course_code"] + " " + str(x["assessment"])[:18],
                "estimated": x["estimated_hours"],
                "actual": x["actual_median"] or 0,
            }
            for x in (e["by_assessment"] or [])
        ][:12],
        "submissionTrend": trend_rows,
    }


def ui_monthly_activity(db: Session, p: Principal) -> list[dict[str, Any]]:
    tz = zone(p.user.timezone)
    today = utcnow().astimezone(tz).date()
    out = []
    for _y, _m, start, end in _last_six_months(today, tz):
        secs = (
            db.scalar(
                select(func.coalesce(func.sum(TimeEntry.accumulated_seconds), 0)).where(
                    TimeEntry.student_id == p.id, TimeEntry.started_at >= start, TimeEntry.started_at < end
                )
            )
            or 0
        )
        tasks = (
            db.scalar(
                select(func.count()).where(
                    Submission.student_id == p.id, Submission.submitted_at >= start, Submission.submitted_at < end
                )
            )
            or 0
        )
        out.append({"month": f"{start:%b}", "hours": round(secs / 3600, 1), "tasks": tasks})
    return out


def ui_department_performance(db: Session, p: Principal) -> list[dict[str, Any]]:
    if not p.has("analytics.read"):
        raise PermissionDenied()
    secs = scoped_sections(db, p, _analytics_filters(120))
    if not secs:
        return []
    min_n = int(get_setting(db, p.institution_id, "analytics.min_cohort_size"))
    risk = risk_list(db, p, _analytics_filters(120), cap="analytics.read")
    at_risk_ids = {r["student_id"] for r in risk["students"] if r["level"] in ("elevated", "high")}
    out = []
    for sec in db.scalars(select(Section).where(Section.id.in_(secs))):
        enrolled = [str(i) for i in section_students(db, sec.id)]
        if len(enrolled) < min_n:
            continue
        published = (
            db.scalar(
                select(func.count()).where(
                    Assessment.section_id == sec.id, Assessment.state == "published", Assessment.due_at < utcnow()
                )
            )
            or 0
        )
        subs = (
            db.scalar(
                select(func.count())
                .select_from(Submission)
                .join(Assessment, Assessment.id == Submission.assessment_id)
                .where(Assessment.section_id == sec.id, Assessment.due_at < utcnow())
            )
            or 0
        )
        out.append(
            {
                "code": sec.course.code,
                "name": sec.course.title,
                "avgScore": _score_pct(db, sec.id, None) or 0.0,
                "completion": round(100 * subs / (published * len(enrolled)), 1) if published else 0.0,
                "atRisk": sum(1 for s in enrolled if s in at_risk_ids),
                "color": sec.course.color,
            }
        )
    return out


# Feature F22 / FR-22 — At-Risk Student Early Warning (Owner: Member 4)
def student_risk(
    db: Session, student: User, now: datetime | None = None, items: list[WorkItem] | None = None
) -> dict[str, Any]:
    """`items` may be preloaded for the next two weeks (cohort lists); otherwise loaded here."""
    now = now or utcnow()
    r = get_setting(db, student.institution_id, "risk.rules")
    since = now - timedelta(days=int(r["window_days"]))
    rows = db.execute(
        student_assessments(
            select(Assessment.id, Assessment.due_at, DueDateOverride.due_at, Submission.id, Submission.is_late),
            student.id,
        ).where(
            Assessment.due_at >= since - timedelta(days=60),
            Assessment.due_at < now + timedelta(days=60),
        )
    ).all()
    missing = late = submitted = 0
    for _aid, due, ov, sub_id, is_late in rows:
        eff = max(due, ov) if ov else due
        if not (since <= eff < now):
            continue
        if sub_id is None:
            missing += 1
        else:
            submitted += 1
            late += 1 if is_late else 0
    late_rate = late / submitted if submitted else 0.0
    tz = zone(student.timezone)
    ws = week_start(now.astimezone(tz).date())
    overloaded = sum(
        1 for i in range(2) if week_summary(db, student, ws + timedelta(weeks=i), items=items)["level"] == "overloaded"
    )
    reasons: list[dict[str, str]] = []
    if missing >= r["missing_watch"]:
        reasons.append({"code": "MISSING", "text": f"{missing} missed in the last {r['window_days']} days"})
    if submitted and late_rate >= r["late_rate_watch"]:
        reasons.append({"code": "LATE_RATE", "text": f"{late} of {submitted} submissions late"})
    if overloaded >= r["overloaded_weeks_watch"]:
        reasons.append({"code": "OVERLOAD", "text": f"{overloaded} of the next 2 weeks overloaded"})
    if missing >= r["missing_high"]:
        level = "high"
    elif missing >= r["missing_elevated"] or (
        missing >= r["missing_watch"] and submitted and late_rate >= r["late_rate_watch"]
    ):
        level = "elevated"
    elif reasons:
        level = "watch"
    else:
        level = "none"
    return {
        "student_id": str(student.id),
        "level": level,
        "reasons": reasons,
        "support_actions": [SUPPORT_ACTIONS[x["code"]] for x in reasons],
        "inputs": {"missing": missing, "late": late, "submitted": submitted, "overloaded_weeks": overloaded},
        "disclaimer": "Indicator for human review only. It doesn't decide grades, discipline or eligibility.",
    }


# Feature F22 / FR-22 — At-Risk Student Early Warning (Owner: Member 4)
def risk_list(
    db: Session, p: Principal, f: Filters, now: datetime | None = None, cap: str = "risk.read"
) -> dict[str, Any]:
    """Early-warning levels for students in scope. `cap` picks the scoping capability: named lists use
    `risk.read`; aggregate-only callers (department views) pass `analytics.read` and must not expose
    the per-student rows."""

    sections = scoped_sections(db, p, f, cap=cap)
    ids = (
        set(
            db.scalars(
                select(Enrollment.student_id).where(Enrollment.section_id.in_(sections), Enrollment.status == "active")
            )
        )
        if sections
        else set()
    )
    if cap == "risk.read" and p.has("student.read_assigned"):
        ids |= set(
            db.scalars(
                select(AdvisorAssignment.student_id).where(
                    AdvisorAssignment.advisor_id == p.id, AdvisorAssignment.active.is_(True)
                )
            )
        )
    out = []
    counts: dict[str, int] = defaultdict(int)
    reasons: dict[str, int] = defaultdict(int)
    now = now or utcnow()
    students = load_users(db, list(ids)[:2000])
    # Work items for the current and next week of every student in one load (week bounds vary by time zone).
    items_by_student = student_items_many(
        db, students, now - timedelta(days=9), now + timedelta(days=16), include_submitted=False
    )
    for u in students:
        r = student_risk(db, u, now, items=items_by_student[u.id])
        counts[r["level"]] += 1
        for x in r["reasons"]:
            reasons[x["code"]] += 1
        if r["level"] != "none":
            out.append({"student_id": str(u.id), "student_name": u.full_name, **r})
    order = {"high": 0, "elevated": 1, "watch": 2}
    out.sort(key=lambda r: (order.get(r["level"], 3), r["student_name"]))
    return {
        "students_in_scope": len(ids),
        "counts": dict(counts),
        "reason_counts": dict(reasons),
        "students": out,
        "disclaimer": "Rule-based indicators for human review only.",
    }


# Feature F22 / FR-22 — At-Risk Student Early Warning (Owner: Member 4)
def _risk_out(db: Session, u: User, r: dict[str, Any], detail: bool = True) -> dict[str, Any]:
    ml = db.scalar(
        select(StudentRiskScore)
        .where(StudentRiskScore.student_id == u.id)
        .order_by(StudentRiskScore.computed_at.desc())
    )
    score = round(100 * ml.probability_high) if ml and ml.probability_high is not None else RISK_RULE_SCORE[r["level"]]
    last = db.scalar(
        select(AdvisorIntervention)
        .where(AdvisorIntervention.student_id == u.id)
        .order_by(AdvisorIntervention.created_at.desc())
    )
    if last is None:
        status = "monitoring" if r["level"] != "none" else "none"
    elif last.follow_up_on and last.follow_up_on >= utcnow().date():
        status = "meeting_scheduled"
    else:
        status = "contacted"
    _, attendance = _student_overall(db, u.id)
    prog = db.scalar(
        select(Program.name)
        .join(Cohort, Cohort.program_id == Program.id)
        .join(Section, Section.cohort_id == Cohort.id)
        .join(Enrollment, Enrollment.section_id == Section.id)
        .where(Enrollment.student_id == u.id)
    )
    return {
        "id": str(u.id),
        "name": u.full_name,
        "studentId": u.external_id or "",
        "department": u.department,
        "program": prog,
        "riskScore": score,
        "riskSource": "ml" if ml and ml.probability_high is not None else "rules",
        "riskLevel": RISK_UI[r["level"]],
        "reasons": [x["text"] for x in r["reasons"]],
        "missedDeadlines": r["inputs"]["missing"],
        "lateSubmissions": r["inputs"]["late"],
        "gpaTrend": [_gpa(x) for x in _period_scores(db, u.id, 6, 30)] if detail else [],
        "attendance": attendance or 0.0,
        "workloadStatus": week_summary(db, u)["level"] if detail else "light",
        "performanceTrend": _period_scores(db, u.id, 8, 7) if detail else [],
        "lastIntervention": _iso(last.created_at) if last else None,
        "interventionStatus": status,
    }


# Feature F22 / FR-22 — At-Risk Student Early Warning (Owner: Member 4)
def ui_students_at_risk(db: Session, p: Principal) -> list[dict[str, Any]]:
    if not (p.has("risk.read") or p.has("student.read_assigned")):
        raise PermissionDenied(
            "Individual early-warning details aren't available at your scope; you can see aggregates only.",
            code="AGGREGATE_ONLY",
        )
    today = utcnow().date()
    data = risk_list(db, p, Filters(date_from=today - timedelta(days=120), date_to=today + timedelta(days=1)))
    out = []
    for r in data["students"]:
        u = db.get(User, uuid.UUID(r["student_id"]))
        if u is not None:
            out.append(_risk_out(db, u, r))
    return sorted(out, key=lambda x: -x["riskScore"])


# Feature F22 / FR-22 — At-Risk Student Early Warning (Owner: Member 4)
def ui_risk_distribution(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Counts per early-warning level. Holders of `analytics.read` without individual risk access
    (department heads) get the same counts over their analytics scope, suppressed below the minimum
    cohort size."""
    if p.has("risk.read") or p.has("student.read_assigned"):
        data = risk_list(db, p, _analytics_filters(120))
    elif p.has("analytics.read"):
        data = risk_list(db, p, _analytics_filters(120), cap="analytics.read")
        if sum(data["counts"].values()) < _min_n(db, p):
            return []
    else:
        raise PermissionDenied()
    counts = data["counts"]
    colors = {"low": "#10b981", "medium": "#f59e0b", "high": "#f97316", "critical": "#ef4444"}
    return [
        {"level": RISK_UI[k].title(), "count": counts.get(k, 0), "color": colors[RISK_UI[k]]}
        for k in ("none", "watch", "elevated", "high")
    ]


# Feature F22 / FR-22 — At-Risk Student Early Warning (Owner: Member 4)
def risk_list_audited(db: Session, p: Principal, f: Filters) -> dict[str, Any]:
    """The named early-warning list (risk.read or assigned advisees); every view is audited."""
    if not (p.has("risk.read") or p.has("student.read_assigned")):
        raise PermissionDenied()
    out = risk_list(db, p, f)
    record(
        db,
        "read.risk_list",
        category="read",
        actor_id=p.id,
        institution_id=p.institution_id,
        ip=p.ip,
        summary="Viewed early-warning list",
        meta={"students": len(out["students"])},
    )
    return out
