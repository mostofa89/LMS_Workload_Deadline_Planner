"""The prediction card of each role (feature 32). Every card has rules to fall back on while no model is active."""

from __future__ import annotations

import math
import statistics
import uuid
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.controllers import ml
from app.controllers.advising import advisees
from app.controllers.analytics import department_performance
from app.controllers.analytics_data import scoped_sections
from app.controllers.assessments import my_assignments
from app.controllers.course_access import Principal
from app.controllers.course_queries import current_term
from app.controllers.exceptions import NotFound, PermissionDenied
from app.controllers.formatting import iso, zone
from app.controllers.ml_models import model_scores, provenance, triage_suggestion
from app.controllers.queries import institution_timezone, join_section_course, student_work_items, students_in_sections
from app.controllers.risk import students_at_risk
from app.controllers.settings import get_setting
from app.controllers.student_access import guardian_fields
from app.controllers.submissions import grading_queue
from app.controllers.tickets import OPEN_TICKET_STATES
from app.controllers.workload import coordinated_sections, deadlines_in, local_midnight, week_summary
from app.controllers.workload_math import week_start
from app.database import utcnow
from app.models import (
    Assessment,
    AttendanceRecord,
    Course,
    Enrollment,
    ExamSession,
    GuardianLink,
    Section,
    Submission,
    SupportTicket,
    TimeEntry,
    User,
)

# Role -> the model behind its prediction card (super administrators use the admin card).
ROLE_MODEL_TASK = {
    "student": "deadline_miss",
    "instructor": "grading",
    "teaching_assistant": "grading",
    "coordinator": "clash_day",
    "department_head": "course_performance",
    "advisor": "risk",
    "parent": "week_pressure",
    "registrar": "exam_slot",
    "admin": "ticket_load",
    "support": "resolution_time",
}
ML_DISCLAIMER = (
    "Advisory only. Trained on synthetic development data; accuracy on real students has not been evaluated. "
    "It never decides grades, deadlines, discipline or eligibility."
)
RULE_DISCLAIMER = "Rule-based fallback (no validated model is active). Advisory only."


def grading_features(a: Assessment, s: Submission) -> dict[str, Any]:
    return {
        "max_marks": float(a.max_marks),
        "weight": float(a.weight),
        "answer_length": math.log1p(len(s.body or "")),
        "has_file": 1.0 if s.file_id else 0.0,
        "is_late": 1.0 if s.is_late else 0.0,
        "effort_hours": float(a.estimated_effort_hours),
        "kind": a.kind,
        "submission_type": a.submission_type,
    }


def grading_rule(f: dict[str, Any]) -> float:
    return ml.GRADING_BASE_MIN.get(str(f["kind"]), 12.0) * (0.5 + f["max_marks"] / 100) + 6 * f["has_file"]


def week_pressure_features(db: Session, student: User, week: date) -> dict[str, Any]:
    tz = zone(student.timezone)
    start = local_midnight(week, tz)
    items = student_work_items(db, [student], start - timedelta(days=1), start + timedelta(days=7))[student.id]
    in_week = [i for i in items if start <= i.due_at < start + timedelta(days=7)]
    return {
        "deadlines": float(len(in_week)),
        "majors": float(sum(i.major for i in in_week)),
        "exams": float(sum(i.kind == "exam" for i in in_week)),
        "scheduled_hours": float(week_summary(db, student, week, items)["hours"]),
        "courses_with_work": float(len({i.course_code for i in in_week})),
        "busy_days": float(len({i.due_at.astimezone(tz).date() for i in in_week})),
    }


def week_pressure_rule(f: dict[str, Any]) -> float:
    return min(1.0, f["scheduled_hours"] / 30 + 0.1 * f["exams"])


def exam_calendar(db: Session, institution_id: uuid.UUID, tz: Any, first: date, last: date) -> list[dict[str, Any]]:
    """Exams between two local dates (scheduled sitting time, else due date) with their enrolled students."""
    rows = db.execute(
        join_section_course(
            select(Assessment, ExamSession.starts_at).outerjoin(ExamSession, ExamSession.assessment_id == Assessment.id)
        ).where(Course.institution_id == institution_id, Assessment.kind == "exam", Assessment.canceled_at.is_(None))
    ).all()
    members: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    if rows:
        for sid, student in db.execute(
            select(Enrollment.section_id, Enrollment.student_id).where(
                Enrollment.section_id.in_({a.section_id for a, _ in rows}), Enrollment.status == "active"
            )
        ):
            members[sid].add(student)
    out = []
    for a, starts in rows:
        day = (starts or a.due_at).astimezone(tz).date()
        if first <= day <= last:
            out.append({"a": a, "day": day, "starts": starts, "students": members[a.section_id]})
    return out


def exam_slot_features(exam: dict[str, Any], calendar: list[dict[str, Any]], term_end: date | None) -> dict[str, Any]:
    students, day = exam["students"], exam["day"]
    n = len(students) or 1
    others = [e for e in calendar if e["a"].id != exam["a"].id and e["students"] & students]
    same = set().union(*[e["students"] & students for e in others if e["day"] == day]) if others else set()
    near = (
        set().union(*[e["students"] & students for e in others if abs((e["day"] - day).days) == 1]) if others else set()
    )
    week_count = sum(len(e["students"] & students) for e in others if week_start(e["day"]) == week_start(day))
    return {
        "same_day_overlap": len(same) / n,
        "adjacent_day_overlap": len(near) / n,
        "week_exams": 1 + week_count / n,
        "week_hours": 0.0,
        "days_to_term_end": float((term_end - day).days) if term_end else float("nan"),
        "weekday": ml.WEEKDAYS[day.weekday()],
    }


def _band3(p: float) -> str:
    return "high" if p >= 0.5 else "medium" if p >= 0.25 else "low"


def _predict_student(db: Session, p: Principal) -> dict[str, Any]:
    """Miss risk of each pending assignment, from time left, effort, load, overdue work, progress and attendance."""
    now, me = utcnow(), p.user
    cards = my_assignments(db, p)
    pending = [c for c in cards if c["status"] == "pending" and c["state"] == "published"]
    overdue = sum(1 for c in cards if c["status"] == "overdue")
    items = student_work_items(db, [me], now - timedelta(days=8), now + timedelta(days=8), include_submitted=False)[
        me.id
    ]
    week = week_summary(db, me, now.astimezone(zone(me.timezone)).date(), items)
    available = (me.preferences.available_hours_per_week if me.preferences else 0) or 20.0
    logged = dict(
        db.execute(
            select(TimeEntry.assessment_id, func.sum(TimeEntry.accumulated_seconds))
            .where(TimeEntry.student_id == me.id)
            .group_by(TimeEntry.assessment_id)
        )
        .tuples()
        .all()
    )
    present = func.count().filter(AttendanceRecord.status.in_(("present", "late", "excused")))
    attendance = {
        sid: 100.0 * ok / total
        for sid, total, ok in db.execute(
            select(AttendanceRecord.section_id, func.count(), present)
            .where(AttendanceRecord.student_id == me.id)
            .group_by(AttendanceRecord.section_id)
        )
        if total
    }
    kinds = (
        dict(
            db.execute(
                select(Assessment.id, Assessment.kind).where(Assessment.id.in_([uuid.UUID(c["id"]) for c in pending]))
            )
            .tuples()
            .all()
        )
        if pending
        else {}
    )
    features = [
        {
            "days_until": max(0.0, (datetime.fromisoformat(c["dueAt"]) - now).total_seconds() / 86400),
            "est_hours": c["estimatedHours"] or 1.0,
            "weekly_load": float(week["hours"]),
            "capacity": float(available),
            "overdue": float(overdue),
            "progress": min(1.0, (logged.get(uuid.UUID(c["id"])) or 0) / 3600 / (c["estimatedHours"] or 1.0)),
            "attendance": attendance.get(uuid.UUID(c["courseId"]), 85.0),
            "kind": kinds.get(uuid.UUID(c["id"]), "assignment"),
        }
        for c in pending
    ]
    risks = model_scores(db, "deadline_miss", features, lambda f: float(ml.deadline_miss_rule(pd.DataFrame([f]))[0]))
    at_risk = sorted(
        (
            {
                "assignmentId": c["id"],
                "title": c["title"],
                "courseCode": c["courseCode"],
                "dueAt": c["dueAt"],
                "missRisk": round(r, 3),
            }
            for c, r in zip(pending, risks, strict=True)
        ),
        key=lambda r: -r["missRisk"],
    )
    overall = round(max((r["missRisk"] for r in sorted(at_risk, key=lambda r: r["dueAt"])[:3]), default=0.0), 3)
    top = at_risk[0] if at_risk else None
    return {
        "overallMissRisk": overall,
        "riskBand": _band3(overall),
        "assignmentsAtRisk": at_risk[:8],
        "recommendedDailyHours": round(float(week["hours"]) / 7, 1),
        "summary": f"{top['title']} has the highest miss risk ({round(top['missRisk'] * 100)}%). Start it first."
        if top and top["missRisk"] >= 0.25
        else "No upcoming deadline looks likely to be missed.",
    }


def _predict_grader(db: Session, p: Principal) -> dict[str, Any]:
    queue = [g for g in grading_queue(db, p) if g["status"] == "ungraded"][:60]
    ids = [uuid.UUID(g["submissionId"]) for g in queue]
    rows = (
        {
            s.id: (s, a)
            for s, a in db.execute(
                select(Submission, Assessment)
                .join(Assessment, Assessment.id == Submission.assessment_id)
                .where(Submission.id.in_(ids))
            )
        }
        if ids
        else {}
    )
    minutes = model_scores(db, "grading", [grading_features(rows[i][1], rows[i][0]) for i in ids], grading_rule)
    items = sorted(
        ({**g, "predictedMinutes": round(m)} for g, m in zip(queue, minutes, strict=True)),
        key=lambda g: -g["predictedMinutes"],
    )
    risky = []
    if p.holds("risk.read") or p.holds("student.read_assigned"):
        risky = [
            {"id": r["id"], "name": r["name"], "riskLevel": r["riskLevel"]}
            for r in students_at_risk(db, p)
            if r["riskLevel"] in ("high", "critical")
        ]
    total = round(sum(minutes) / 60, 1)
    return {
        "gradingQueue": items,
        "totalGradingHours": total,
        "atRiskStudents": risky,
        "summary": f"About {total} h of marking for {len(items)} ungraded submissions."
        if items
        else "Nothing waiting to be graded.",
    }


def _predict_coordinator(db: Session, p: Principal) -> dict[str, Any]:
    """Chance each of the next 14 days becomes a clash day for the cohort."""
    sections = coordinated_sections(db, p)
    tz = zone(p.user.timezone)
    today = utcnow().astimezone(tz).date()
    term = current_term(db, p.institution_id)
    min_weight = float(get_setting(db, p.institution_id, "clash.major_weight_min"))
    start = local_midnight(today, tz)
    due = [a for a, _ in deadlines_in(db, sections, start - timedelta(days=1), start + timedelta(days=15))]
    days = [today + timedelta(days=k) for k in range(14)]
    features: list[dict[str, Any]] = []
    for d in days:
        same = [a for a in due if a.due_at.astimezone(tz).date() == d]
        near = [a for a in due if abs((a.due_at.astimezone(tz).date() - d).days) <= 1]
        features.append(
            {
                "due_count": float(len(same)),
                "majors_due": float(sum(float(a.weight) >= min_weight for a in same)),
                "exams_due": float(sum(a.kind == "exam" for a in same)),
                "total_hours": float(sum(a.estimated_effort_hours for a in near)),
                "week_of_term": float((d - term.start_date).days // 7 + 1) if term else 8.0,
                "weekday": ml.WEEKDAYS[d.weekday()],
            }
        )
    chances = model_scores(db, "clash_day", features, lambda f: float(ml.clash_day_rule(pd.DataFrame([f]))[0]))
    forecast = [
        {
            "date": d.isoformat(),
            "clashProbability": round(c, 3),
            "deadlines": int(f["due_count"]),
            "band": "critical" if c >= 0.75 else "high" if c >= 0.5 else "medium" if c >= 0.25 else "low",
        }
        for d, f, c in zip(days, features, chances, strict=True)
    ]
    high = [x for x in forecast if x["band"] in ("high", "critical")]
    return {
        "clashForecast": forecast,
        "highRiskDays": high,
        "summary": f"{len(high)} day(s) in the next two weeks are likely to overload the cohort."
        if high
        else "No high-risk clash days in the next two weeks.",
    }


def _predict_head(db: Session, p: Principal) -> dict[str, Any]:
    """End-of-term average per course in the department."""
    p.need("analytics.read")
    rows = department_performance(db, p)
    sections = {
        s.course.code: s
        for s in db.scalars(
            select(Section)
            .where(Section.id.in_(scoped_sections(db, p, "analytics.read")))
            .options(selectinload(Section.course))
        )
    }
    features = [
        {
            "prior_avg": r["avgScore"] or 70.0,
            "late_rate": 0.0,
            "missing_rate": 1 - r["completion"] / 100,
            "weekly_hours": 9.0,
            "attendance": 85.0,
            "class_size": float(len(students_in_sections(db, [sections[r["code"]].id]))),
        }
        for r in rows
    ]
    predicted = model_scores(db, "course_performance", features, lambda f: f["prior_avg"])
    out = sorted(
        (
            {
                "courseCode": r["code"],
                "courseName": r["name"],
                "predictedAverage": round(v, 1),
                "currentAverage": round(f["prior_avg"], 1),
                "predictedCompletion": round(r["completion"]),
                "predictedAtRiskShare": round(r["atRisk"] / max(1, f["class_size"]), 3),
            }
            for r, f, v in zip(rows, features, predicted, strict=True)
        ),
        key=lambda c: c["predictedAverage"],
    )
    low = out[0] if out else None
    return {
        "courseForecasts": out,
        "summary": f"{low['courseCode']} is forecast lowest at {low['predictedAverage']}% "
        f"(now {low['currentAverage']}%)."
        if low
        else "No courses in scope.",
    }


def _predict_advisor(db: Session, p: Principal) -> dict[str, Any]:
    rows = [
        {
            "id": r["id"],
            "name": r["name"],
            "successProbability": r["successProbability"],
            "priorityScore": round(min(1.0, r["priorityScore"] / 100), 2),
            "riskLevel": r["riskLevel"],
            "reasons": r["reasons"],
        }
        for r in advisees(db, p)
    ]
    urgent = [r for r in rows if r["priorityScore"] >= 0.5]
    return {
        "interventionList": rows,
        "avgSuccessProbability": round(sum(r["successProbability"] for r in rows) / len(rows), 2) if rows else None,
        "summary": f"{len(urgent)} advisee(s) to contact first." if urgent else "No advisee needs urgent contact.",
    }


def _predict_parent(db: Session, p: Principal) -> dict[str, Any]:
    p.need("guardian.read_linked")
    student_id = db.scalar(
        select(GuardianLink.student_id).where(GuardianLink.guardian_id == p.id, GuardianLink.status == "active")
    )
    student = db.get(User, student_id) if student_id else None
    if student is None or "workload_level" not in (guardian_fields(db, p, student.id) or set()):
        return {
            "stressIndex": None,
            "band": "low",
            "drivers": {},
            "summary": "The student hasn't shared their workload level.",
        }
    features = week_pressure_features(db, student, week_start(utcnow().astimezone(zone(student.timezone)).date()))
    index = round(model_scores(db, "week_pressure", [features], week_pressure_rule)[0] * 100)
    return {
        "stressIndex": index,
        "band": "high" if index >= 66 else "medium" if index >= 40 else "low",
        "drivers": {
            "weeklyLoad": round(features["scheduled_hours"], 1),
            "overdue": 0,
            "upcomingExams": int(features["exams"]),
            "deadlines": int(features["deadlines"]),
        },
        "summary": "A heavy week: check in about planning." if index >= 66 else "A manageable week.",
    }


def _predict_registrar(db: Session, p: Principal) -> dict[str, Any]:
    p.require("exam.read")
    tz = zone(institution_timezone(db, p.institution_id))
    today = utcnow().astimezone(tz).date()
    calendar = exam_calendar(db, p.institution_id, tz, today - timedelta(days=7), today + timedelta(days=75))
    term = current_term(db, p.institution_id)
    upcoming = sorted((e for e in calendar if e["day"] >= today), key=lambda e: e["day"])[:12]
    risks = model_scores(
        db,
        "exam_slot",
        [exam_slot_features(e, calendar, term.end_date if term else None) for e in upcoming],
        lambda f: float(ml.exam_slot_rule(pd.DataFrame([f]))[0]),
    )
    codes = (
        dict(
            db.execute(
                select(Section.id, Course.code)
                .join(Course, Course.id == Section.course_id)
                .where(Section.id.in_({e["a"].section_id for e in upcoming}))
            )
            .tuples()
            .all()
        )
        if upcoming
        else {}
    )
    out = sorted(
        (
            {
                "examId": str(e["a"].id),
                "courseCode": codes.get(e["a"].section_id, ""),
                "date": e["day"].isoformat(),
                "startTime": f"{e['starts'].astimezone(tz):%H:%M}" if e["starts"] else "",
                "conflictRisk": round(r, 3),
                "sameDayExams": sum(
                    1
                    for o in calendar
                    if o["day"] == e["day"] and o["a"].id != e["a"].id and o["students"] & e["students"]
                ),
            }
            for e, r in zip(upcoming, risks, strict=True)
        ),
        key=lambda s: -s["conflictRisk"],
    )
    risky = [s for s in out if s["conflictRisk"] >= 0.5]
    return {
        "slotRisks": out,
        "summary": f"{len(risky)} exam(s) likely to clash for shared students."
        if risky
        else "No exam looks likely to clash.",
    }


def _predict_admin(db: Session, p: Principal) -> dict[str, Any]:
    """Support tickets per day for the next week (recursive one-step forecast) and today's anomaly score."""
    p.require("user.manage")
    tz = zone(p.user.timezone)
    today = utcnow().astimezone(tz).date()
    counts: dict[date, float] = defaultdict(float)
    for (created,) in db.execute(
        select(SupportTicket.created_at).where(
            SupportTicket.institution_id == p.institution_id,
            SupportTicket.created_at >= local_midnight(today - timedelta(days=14), tz),
        )
    ):
        counts[created.astimezone(tz).date()] += 1
    history = {today - timedelta(days=k): counts[today - timedelta(days=k)] for k in range(1, 15)}
    active = float(
        db.scalar(
            select(func.count()).where(
                User.institution_id == p.institution_id, User.last_active_at >= utcnow() - timedelta(days=1)
            )
        )
        or 0
    )
    sections = list(
        db.scalars(
            select(Section.id)
            .join(Course, Course.id == Section.course_id)
            .where(Course.institution_id == p.institution_id)
        )
    )
    upcoming = (
        [
            a.due_at.astimezone(tz).date()
            for a, _ in deadlines_in(
                db, sections, local_midnight(today, tz), local_midnight(today + timedelta(days=9), tz)
            )
        ]
        if sections
        else []
    )
    first = min(history)
    forecast: list[dict[str, Any]] = []
    for k in range(7):
        d = today + timedelta(days=k)
        features = {
            "day_index": float((d - first).days + 700),
            "deadlines_next_2d": float(sum(d <= x <= d + timedelta(days=1) for x in upcoming)),
            "exam_week": 0.0,
            "active_users": active,
            "lag_1": history.get(d - timedelta(days=1), 0.0),
            "lag_7": history.get(d - timedelta(days=7), 0.0),
            "weekday": ml.WEEKDAYS[d.weekday()],
        }
        history[d] = model_scores(db, "ticket_load", [features], lambda f: f["lag_7"])[0]
        forecast.append({"date": d.isoformat(), "predictedTickets": round(history[d], 1)})
    past = [history[today - timedelta(days=k)] for k in range(1, 15)]
    spread = statistics.pstdev(past) or 1.0
    z = round((counts[today] - statistics.fmean(past)) / spread, 2)
    total = round(sum(x["predictedTickets"] for x in forecast))
    return {
        "ticketForecast": forecast,
        "weeklyTotal": total,
        "anomalyZScore": z,
        "anomaly": abs(z) >= 2,
        "summary": f"About {total} tickets expected this week.",
    }


def _predict_support(db: Session, p: Principal) -> dict[str, Any]:
    p.require("support.read")
    open_tickets = list(
        db.scalars(
            select(SupportTicket)
            .where(SupportTicket.institution_id == p.institution_id, SupportTicket.status.in_(OPEN_TICKET_STATES))
            .limit(40)
        )
    )
    history = (
        dict(
            db.execute(
                select(SupportTicket.requester_id, func.count())
                .where(SupportTicket.requester_id.in_({t.requester_id for t in open_tickets}))
                .group_by(SupportTicket.requester_id)
            )
            .tuples()
            .all()
        )
        if open_tickets
        else {}
    )
    features = [
        {
            "words": float(len((t.description or "").split())),
            "attachments": 0.0,
            "prior_tickets": float(history.get(t.requester_id, 1) - 1),
            "open_queue": float(len(open_tickets)),
            "hour_created": float(t.created_at.hour),
            "category": t.category if t.category in ml.TRIAGE_CATEGORIES else "other",
            "priority": t.priority if t.priority in ml.TRIAGE_PRIORITIES else "normal",
        }
        for t in open_tickets
    ]
    base = {"account": 4, "access": 6, "extension_dispute": 30, "deadline": 18, "technical": 14, "other": 10}
    hours = model_scores(db, "resolution_time", features, lambda f: base.get(f["category"], 10))
    rows = []
    for t, hrs in zip(open_tickets, hours, strict=True):
        suggestion = triage_suggestion(db, t.subject, t.description)
        rows.append(
            {
                "ticketId": str(t.id),
                "subject": t.subject,
                "predictedResolutionHours": round(hrs, 1),
                "escalationProbability": {"urgent": 0.85, "high": 0.6, "normal": 0.3, "low": 0.1}.get(
                    suggestion["priority"] or t.priority, 0.3
                ),
                "suggestedPriority": suggestion["priority"],
                "suggestedCategory": suggestion["category"],
            }
        )
    rows.sort(key=lambda r: -r["escalationProbability"])
    return {
        "triage": rows,
        "summary": f"{len(rows)} open tickets; the slowest is expected to take ~{max(hours):.0f} h."
        if rows
        else "The queue is empty.",
    }


ROLE_PREDICTORS = {
    "student": _predict_student,
    "instructor": _predict_grader,
    "teaching_assistant": _predict_grader,
    "coordinator": _predict_coordinator,
    "department_head": _predict_head,
    "advisor": _predict_advisor,
    "parent": _predict_parent,
    "registrar": _predict_registrar,
    "admin": _predict_admin,
    "support": _predict_support,
}


def role_predictions(db: Session, p: Principal, role: str) -> dict[str, Any]:
    """A role's prediction card: the active model when one is validated and activated, otherwise its rules."""
    role = "admin" if role == "superadmin" else role
    if role not in ROLE_PREDICTORS:
        raise NotFound()
    held = p.role_keys | ({"admin"} if "superadmin" in p.role_keys else set())
    if role not in held and not p.has("ml.read"):
        raise PermissionDenied("This prediction belongs to a role you don't hold.")
    predictions = ROLE_PREDICTORS[role](db, p)
    model = provenance(db, ROLE_MODEL_TASK[role])
    predictions["disclaimer"] = ML_DISCLAIMER if model["method"] == "ml" else RULE_DISCLAIMER
    return {"role": role, "generatedAt": iso(utcnow()), "model": model, "predictions": predictions}
