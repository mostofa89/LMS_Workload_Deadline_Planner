"""Early warning: which students may need support, by clear rules (feature 22)."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.controllers.analytics_data import period_scores, scoped_sections
from app.controllers.course_access import Principal
from app.controllers.course_queries import audit
from app.controllers.exceptions import PermissionDenied
from app.controllers.formatting import iso, zone
from app.controllers.queries import load_users, student_work_items, students_in_sections
from app.controllers.reminders import notify
from app.controllers.settings import get_setting
from app.controllers.workload import week_summary
from app.controllers.workload_math import week_start
from app.database import utcnow
from app.models import (
    AdvisorAssignment,
    AdvisorIntervention,
    Assessment,
    AttendanceRecord,
    Cohort,
    DueDateOverride,
    Enrollment,
    Program,
    Section,
    StudentRiskScore,
    Submission,
    User,
)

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
