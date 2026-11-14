"""Per-role ML insight cards and prediction screens, built from the other domains' data."""

# Each role card below uses its own dedicated model. With no active (validated) version, the documented
# rule in ml.py answers and the card says "Rules". Outputs are suggestions for people; nothing changes
# automatically (no grade, deadline, exam date or account is altered by a prediction).

from __future__ import annotations

import math
import uuid
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.controllers import ml as ml_mod
from app.controllers import workload_math
from app.controllers.constants import (
    ANOMALY_ACTIONS,
    DISCLAIMER,
    RULE_DISCLAIMER,
    UI_ROLE_TASK,
)
from app.controllers.controllers import get_setting
from app.controllers.domains.advising import ui_advisees
from app.controllers.domains.analytics import risk_list, ui_students_at_risk
from app.controllers.domains.assessments import ui_assignments
from app.controllers.domains.exams import _exam_calendar, exam_slot_features, exam_slot_rule
from app.controllers.domains.extensions import extension_demand_features, extension_demand_rule
from app.controllers.domains.grading import ui_grading_queue
from app.controllers.domains.ml_models import (
    _provenance,
    _record_recent,
    estimation_analysis,
    forecast_student,
    ml_scores,
    monitoring,
    personal_model,
    personal_out,
    predict_triage,
)
from app.controllers.domains.role_dashboards import available
from app.controllers.domains.workload import dashboard, week_summary
from app.controllers.formatting import (
    _analytics_filters,
    _anomaly_reasons,
    _band,
    _band3,
    _iso,
    _pct,
    _suppress,
)
from app.controllers.permissions import (
    Principal,
    guardian_fields,
    is_agent,
    section_ids_stmt,
)
from app.controllers.queries import (
    _attendance_pct,
    _coordinator_sections,
    _deadlines_in,
    _inst_zone,
    _instructor_sections,
    _min_n,
    _risk_counts,
    _score_pct,
    _students_in,
    _workload_prefs,
    active_guardian_links,
    active_version,
    assigned_student_ids,
    current_term,
    latest_scores,
    scoped_sections,
    section_students,
    student_items,
)
from app.controllers.services import chatbot
from app.models.models import (
    Assessment,
    AuditEvent,
    Course,
    ExamSession,
    Grade,
    Holiday,
    ModelVersion,
    PersonalModel,
    Section,
    Submission,
    SupportTicket,
    Term,
    TimeEntry,
    User,
)
from app.utils import (
    NotFound,
    PermissionDenied,
    utcnow,
    zone,
)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def _ml_card(
    db: Session,
    role: str,
    title: str,
    summary: str,
    items: list[dict[str, Any]],
    *,
    task: str | None = None,
    personal: PersonalModel | None = None,
    method: str | None = None,
) -> dict[str, Any]:
    mv = active_version(db, task) if task else None
    if method is None:
        method = "personal" if personal is not None and task is None else "ml" if mv else "rule_fallback"
    return {
        "role": role,
        "title": title,
        "summary": summary,
        "method": method,
        "model": {"task": mv.task, "version": mv.version, "algorithm": mv.algorithm, "data_label": mv.data_label}
        if mv
        else None,
        "personal": personal_out(personal) if personal is not None else None,
        "items": items,
        "disclaimer": DISCLAIMER if (mv or personal) else RULE_DISCLAIMER,
        "generated_at": utcnow(),
    }


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
def _insight_student(db: Session, p: Principal) -> dict[str, Any]:
    me = p.user
    fc = forecast_student(db, me, 3, record=False)
    pm = personal_model(db, me, "student_effort")
    items: list[dict[str, Any]] = [
        {
            "label": f"Week of {w['week_start']:%d %b}",
            "value": f"{w['predicted_hours']} h",
            "detail": f"overload chance {_pct(w['overload_probability'])}"
            if w["overload_probability"] is not None
            else f"level: {w['level']}",
            "probability": w["overload_probability"],
            "level": "high" if w["high_pressure"] else "low",
        }
        for w in fc["weeks"]
    ]
    upcoming = dashboard(db, me)["next_7_days"][:4]
    whose = "your" if pm.status == "personalised" else "typical"
    for it in upcoming:
        a = db.get(Assessment, uuid.UUID(it["id"])) if it.get("source") == "assessment" else None
        est = float(a.estimated_effort_hours) if a and a.estimated_effort_hours else None
        if est is None or a is None:
            continue
        f = pm.params["by_kind"].get(a.kind, {"factor": pm.params["person_factor"]})["factor"]
        items.append(
            {
                "label": a.title,
                "value": f"~{round(est * f, 1)} h for you",
                "detail": f"estimate {est:g} h × {whose} {a.kind} factor {f:.2f}",
                "level": "medium" if f > 1.15 else "low",
            }
        )
    high = [w for w in fc["weeks"] if w["high_pressure"]]
    summary = (
        f"Week of {high[0]['week_start']:%d %b} looks heavy. Start early on the items below."
        if high
        else "No overloaded week predicted in the next three weeks."
    )
    card = _ml_card(
        db,
        "student",
        "Your forecast and personal estimates",
        summary,
        items,
        task="forecast",
        personal=pm,
        method="mixed",
    )
    return card


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
def _insight_instructor(db: Session, p: Principal) -> dict[str, Any]:
    pm = personal_model(db, p.user, "instructor_estimate")
    items = [
        {
            "label": f"Your {kind} estimates",
            "value": f"× {v['factor']:.2f}",
            "detail": f"students report {'more' if v['factor'] > 1 else 'less'} time than estimated "
            f"({v['n']} of your assessments)",
            "level": "high"
            if v["factor"] >= 1.3 or v["factor"] <= 0.7
            else "medium"
            if abs(v["factor"] - 1) >= 0.15
            else "low",
        }
        for kind, v in sorted(pm.params.get("by_kind", {}).items(), key=lambda kv: -abs(kv[1]["factor"] - 1))[:4]
    ]
    secs = _instructor_sections(db, p)
    students = _students_in(db, secs)
    risk = _suppress(_risk_counts(db, students), len(students), _min_n(db, p))
    if not risk.get("suppressed"):
        counts = risk
        items.append(
            {
                "label": "Students in your sections at high risk",
                "value": str(counts.get("high", 0)),
                "detail": f"{counts.get('medium', 0)} medium · {counts.get('low', 0)} low (aggregate only)",
                "level": "high" if counts.get("high", 0) else "low",
            }
        )
    worst = max(pm.params.get("by_kind", {}).items(), key=lambda kv: kv[1]["factor"], default=None)
    summary = (
        f"Students report about {worst[1]['factor']:.2f}× your estimate for {worst[0]}s; "
        "consider raising those estimates."
        if worst and worst[1]["factor"] >= 1.15
        else "Your estimates are close to what students report."
    )
    return _ml_card(
        db,
        "instructor",
        "Estimate calibration and section risk",
        summary,
        items,
        task="risk",
        personal=pm,
        method="mixed",
    )


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
def _insight_head(db: Session, p: Principal) -> dict[str, Any]:
    secs = list(db.scalars(section_ids_stmt(p, "analytics.read")))
    min_n = _min_n(db, p)
    est = estimation_analysis(db, p, secs, min_n)
    items = [
        {
            "label": f"{g['course_code']} {g['kind']}s",
            "value": f"× {g['median_ratio']:.2f}",
            "detail": f"reported / estimated hours (n={g['n']})",
            "level": "high" if g["median_ratio"] >= 1.3 else "medium" if g["median_ratio"] >= 1.15 else "low",
        }
        for g in sorted(
            [g for g in est["groups"] if not g.get("suppressed") and g.get("median_ratio")],
            key=lambda g: -g["median_ratio"],
        )[:4]
    ]
    students = _students_in(db, secs)
    risk = _suppress(_risk_counts(db, students), len(students), min_n)
    if not risk.get("suppressed"):
        c = {k: int(risk.get(k, 0)) for k in ("low", "medium", "high")}
        total = max(sum(c.values()), 1)
        items.append(
            {
                "label": "Department students at high risk",
                "value": _pct(c.get("high", 0) / total),
                "detail": f"{c.get('high', 0)} of {total} (aggregate)",
                "level": "medium",
            }
        )
    summary = (
        f"{items[0]['label']} take about {items[0]['value'].lstrip('× ')}× the estimate."
        if items and items[0]["value"].startswith("×")
        else "Not enough reported effort yet to compare with estimates."
    )
    return _ml_card(db, "department_head", "Estimate accuracy and risk (department)", summary, items, task="estimation")


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
def _insight_advisor(db: Session, p: Principal) -> dict[str, Any]:
    ids = assigned_student_ids(db, p.id)
    scores = latest_scores(db, ids)
    users = {u.id: u for u in db.scalars(select(User).where(User.id.in_(ids)))} if ids else {}
    ranked = sorted(
        scores.items(),
        key=lambda kv: -(kv[1].probability_high or {"high": 3, "medium": 2, "low": 1}.get(kv[1].level, 0) / 3),
    )
    items = []
    for sid, sc in ranked[:5]:
        u = users.get(sid)
        if u is None:
            continue
        reasons = ml_mod.plain_risk_reasons(sc.reasons)
        items.append(
            {
                "label": u.full_name,
                "value": sc.level,
                "detail": " · ".join(reasons) or "No single factor stands out",
                "probability": sc.probability_high,
                "level": sc.level,
                "link": f"/advising/{sid}",
            }
        )
    n_high = sum(1 for sc in scores.values() if sc.level == "high")
    summary = f"{n_high} of your {len(ids)} advisees are at high risk." if ids else "You have no assigned advisees."
    return _ml_card(db, "advisor", "Who to check in with", summary, items, task="risk")


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
def _insight_helpdesk(db: Session, p: Principal) -> dict[str, Any]:
    tickets = db.scalars(
        select(SupportTicket)
        .where(
            SupportTicket.institution_id == p.institution_id,
            SupportTicket.status.in_(("open", "in_progress", "waiting")),
        )
        .order_by(SupportTicket.created_at.desc())
        .limit(25)
    ).all()
    order = {"low": 0, "normal": 1, "high": 2, "urgent": 3}
    items = []
    for t in tickets:
        sug = predict_triage(db, t.subject, t.description)
        bump = order[sug["priority"]] > order.get(t.priority, 1)
        recat = sug["category"] != t.category and t.category == "other"
        if bump or recat:
            items.append(
                {
                    "label": t.subject[:80],
                    "value": f"{sug['priority']} · {sug['category']}",
                    "detail": f"currently {t.priority} · {t.category}"
                    + (f" · confidence {_pct(sug['priority_confidence'])}" if sug["priority_confidence"] else ""),
                    "level": "high" if sug["priority"] == "urgent" else "medium",
                    "link": f"/support/{t.id}",
                }
            )
    summary = (
        f"{len(items)} of {len(tickets)} open tickets may need a different priority or category."
        if tickets
        else "No open tickets."
    )
    return _ml_card(db, "support", "Ticket triage suggestions", summary, items[:8], task="triage")


# ---- model 6: grading time (TA)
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
    return ml_mod.GRADING_BASE_MIN.get(str(f["kind"]), 12.0) * (0.5 + f["max_marks"] / 100) + 6 * f["has_file"]


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
def _insight_ta(db: Session, p: Principal) -> dict[str, Any]:
    secs = list(db.scalars(section_ids_stmt(p, "submission.read")))
    rows = (
        db.execute(
            select(Submission, Assessment)
            .join(Assessment, Assessment.id == Submission.assessment_id)
            .outerjoin(Grade, Grade.submission_id == Submission.id)
            .where(Assessment.section_id.in_(secs), Grade.id.is_(None))
            .order_by(Assessment.due_at)
            .limit(500)
        ).all()
        if secs
        else []
    )
    feats = [grading_features(a, s) for s, a in rows]
    scores, mv = ml_scores(db, "grading", feats)
    minutes = scores if scores is not None else [grading_rule(f) for f in feats]
    by_a: dict[uuid.UUID, dict[str, Any]] = {}
    for i, ((s, a), f, m) in enumerate(zip(rows, feats, minutes, strict=True)):
        g = by_a.setdefault(a.id, {"a": a, "n": 0, "min": 0.0})
        g["n"] += 1
        g["min"] += m
        if i < 20:  # a sample is enough for monitoring and drift
            _record_recent(db, "grading", mv, "submission", s.id, f, {"minutes": round(m, 1)})
    items = []
    for g in list(by_a.values())[:8]:
        a = g["a"]
        each = g["min"] / g["n"]
        items.append(
            {
                "label": a.title,
                "value": f"~{g['min'] / 60:.1f} h",
                "detail": f"{g['n']} to mark · ~{each:.0f} min each · due {a.due_at:%d %b}",
                "level": _band(g["min"] / 60, 3, 1),
                "link": f"/assessments/{a.id}",
            }
        )
    total = sum(minutes) / 60
    summary = (
        f"About {total:.1f} hours of marking waiting across {len(rows)} submissions."
        if rows
        else "Nothing waiting to be marked."
    )
    return _ml_card(db, "teaching_assistant", "Your grading queue", summary, items, task="grading")


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
def _insight_coordinator(db: Session, p: Principal) -> dict[str, Any]:
    secs = list(db.scalars(section_ids_stmt(p, "workload.read")))
    now = utcnow()
    upcoming = (
        list(
            db.scalars(
                select(Assessment)
                .where(
                    Assessment.section_id.in_(secs),
                    Assessment.state == "published",
                    Assessment.due_at >= now,
                    Assessment.due_at < now + timedelta(days=28),
                )
                .order_by(Assessment.due_at)
                .limit(15)
            )
        )
        if secs
        else []
    )
    tz = _inst_zone(db, p.institution_id)
    cache: dict[Any, Any] = {}
    pairs = [extension_demand_features(db, a, tz, cache) for a in upcoming]
    feats = [f for f, _ in pairs]
    scores, mv = ml_scores(db, "extension_demand", feats)
    rates = scores if scores is not None else [extension_demand_rule(f) for f in feats]
    ranked = sorted(zip(upcoming, pairs, rates, strict=True), key=lambda t: -t[2] * t[1][1])
    items = []
    for a, (f, n), rate in ranked[:8]:
        expected = rate * n / 100
        _record_recent(db, "extension_demand", mv, "assessment", a.id, f, {"rate_per_100": round(rate, 2)})
        items.append(
            {
                "label": a.title,
                "value": "<1 request"
                if expected < 0.5
                else f"~{expected:.0f} request{'s' if round(expected) != 1 else ''}",
                "detail": f"{rate:.0f} per 100 students · {n} enrolled · due {a.due_at.astimezone(tz):%d %b}"
                + (f" · {f['majors_same_week']:.1f} other majors that week" if f["majors_same_week"] >= 0.5 else ""),
                "level": _band(rate, 10, 5),
                "link": f"/assessments/{a.id}",
            }
        )
    busiest = ranked[0] if ranked else None
    summary = (
        f"Most extension requests expected for {busiest[0].title} (~{busiest[2] * busiest[1][1] / 100:.0f}). "
        "Consider moving deadlines out of crowded weeks."
        if busiest and busiest[2] >= 5
        else "No unusual extension demand expected in the next four weeks."
        if upcoming
        else "No published deadlines in the next four weeks."
    )
    return _ml_card(db, "coordinator", "Expected extension requests", summary, items, task="extension_demand")


# ---- model 8: week pressure (guardian), guardian-visible fields only
def week_pressure_features(db: Session, student: User, week: date) -> dict[str, Any]:
    tz = zone(student.timezone)
    start = datetime.combine(week, datetime.min.time(), tzinfo=tz)
    end = start + timedelta(days=7)
    items = [i for i in student_items(db, student, start, end) if start <= i.due_at < end]
    s = week_summary(db, student, week)
    return {
        "deadlines": float(len(items)),
        "majors": float(sum(1 for i in items if i.major)),
        "exams": float(sum(1 for i in items if i.kind == "exam")),
        "scheduled_hours": float(s["hours"]),
        "courses_with_work": float(len({i.course_code for i in items})),
        "busy_days": float(len({i.due_at.astimezone(tz).date() for i in items})),
    }


def week_pressure_rule(f: dict[str, Any]) -> float:
    return min(1.0, f["scheduled_hours"] / 30 + 0.1 * f["exams"])


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
def _insight_guardian(db: Session, p: Principal) -> dict[str, Any]:
    items = []
    mv_used: ModelVersion | None = None
    for link in db.scalars(active_guardian_links(p.id)):
        fields = guardian_fields(db, p, link.student_id) or set()
        s = db.get(User, link.student_id)
        if s is None or "workload_level" not in fields:
            continue
        today = utcnow().astimezone(zone(s.timezone)).date()
        weeks = [workload_math.week_start(today) + timedelta(days=7 * i) for i in range(4)]
        feats = [week_pressure_features(db, s, w) for w in weeks]
        scores, mv = ml_scores(db, "week_pressure", feats)
        probs = scores if scores is not None else [week_pressure_rule(f) for f in feats]
        mv_used = mv_used or mv
        _record_recent(db, "week_pressure", mv, "student", s.id, feats[0], {"p_high": round(probs[0], 3)})
        busy = [(w, pr) for w, pr in zip(weeks, probs, strict=True) if pr >= 0.5]
        label = {"high": "very busy", "medium": "busy", "low": "calm"}
        nxt = busy[0] if busy else None
        items.append(
            {
                "label": s.full_name,
                "value": f"{len(busy)} busy week{'s' if len(busy) != 1 else ''}",
                "detail": (
                    f"next: week of {nxt[0]:%d %b} ({label[_band(nxt[1], 0.75, 0.5)]})"
                    if nxt
                    else f"next four weeks look {label[_band(max(probs), 0.75, 0.5)]}"
                ),
                "level": _band(max(probs), 0.75, 0.5),
            }
        )
    summary = (
        "How busy the coming weeks look, from deadlines and workload your student shares. "
        "Grades and risk are never used or shown."
        if items
        else "Your student hasn't shared their workload level."
    )
    return _ml_card(db, "parent", "Busy weeks ahead", summary, items, task="week_pressure")


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
def _insight_registrar(db: Session, p: Principal) -> dict[str, Any]:
    tz = _inst_zone(db, p.institution_id)
    today = utcnow().astimezone(tz).date()
    calendar = _exam_calendar(db, p.institution_id, tz, today - timedelta(days=7), today + timedelta(days=75))
    upcoming = sorted([e for e in calendar if e["day"] >= today], key=lambda e: e["day"])[:10]
    holidays = set(db.scalars(select(Holiday.day).where(Holiday.institution_id == p.institution_id)))
    term = db.scalar(
        select(Term)
        .where(Term.institution_id == p.institution_id, Term.start_date <= today, Term.end_date >= today)
        .limit(1)
    )
    term_end = term.end_date if term else None
    hours_cache: dict[Any, float] = {}

    def week_hours(students: set[uuid.UUID], day: date) -> float:
        ws = workload_math.week_start(day)
        vals = []
        for sid in sorted(students)[:6]:
            if (sid, ws) not in hours_cache:
                u = db.get(User, sid)
                hours_cache[(sid, ws)] = float(week_summary(db, u, ws)["hours"]) if u else 0.0
            vals.append(hours_cache[(sid, ws)])
        return float(np.mean(vals)) if vals else 0.0

    items = []
    flagged = 0
    for e in upcoming:
        options = [e["day"]] + [
            e["day"] + timedelta(days=k)
            for k in (-3, -2, -1, 1, 2, 3, 4)
            if (e["day"] + timedelta(days=k)).weekday() < 5
            and e["day"] + timedelta(days=k) > today
            and e["day"] + timedelta(days=k) not in holidays
        ]
        feats = [exam_slot_features(e, d, calendar, term_end, week_hours(e["students"], d)) for d in options]
        scores, mv = ml_scores(db, "exam_slot", feats)
        probs = scores if scores is not None else [exam_slot_rule(f) for f in feats]
        _record_recent(db, "exam_slot", mv, "assessment", e["a"].id, feats[0], {"p_conflict": round(probs[0], 3)})
        best_i = int(np.argmin(probs))
        cur = probs[0]
        flagged += cur >= 0.5
        better = best_i != 0 and probs[best_i] <= cur - 0.1
        items.append(
            {
                "label": f"{e['a'].title} · {e['day']:%a %d %b}",
                "value": f"{round(cur * 100)}% clash risk",
                "detail": (
                    f"better: {options[best_i]:%a %d %b} ({round(probs[best_i] * 100)}%)"
                    if better
                    else f"{round(feats[0]['same_day_overlap'] * 100)}% of its students have another exam that day"
                    if feats[0]["same_day_overlap"] > 0
                    else "no better nearby day"
                ),
                "level": _band(cur, 0.6, 0.35),
                "link": "/exams",
            }
        )
    items.sort(key=lambda it: {"high": 0, "medium": 1, "low": 2}[it["level"]])
    summary = (
        f"{flagged} of {len(upcoming)} upcoming exams are likely to cause clashes; suggested days are shown."
        if flagged
        else f"None of the {len(upcoming)} upcoming exams looks likely to cause clashes."
        if upcoming
        else "No exams in the next ten weeks."
    )
    return _ml_card(db, "registrar", "Exam slot advisor", summary, items[:8], task="exam_slot")


def login_activity_rows(db: Session, institution_id: uuid.UUID, days: int = 7) -> list[dict[str, Any]]:
    """Per account-day sign-in features from the audit log (accounts only; unknown emails have no account)."""
    tz = _inst_zone(db, institution_id)
    now = utcnow()
    since = now - timedelta(days=days)
    history_since = since - timedelta(days=30)
    events = db.execute(
        select(AuditEvent.actor_id, AuditEvent.action, AuditEvent.ip, AuditEvent.at)
        .where(
            AuditEvent.institution_id == institution_id,
            AuditEvent.actor_id.is_not(None),
            AuditEvent.action.in_(ANOMALY_ACTIONS),
            AuditEvent.at >= history_since,
        )
        .order_by(AuditEvent.at)
        .limit(200000)
    ).all()
    known: dict[Any, dict[str, datetime]] = defaultdict(dict)  # user -> ip -> last successful sign-in
    acc: dict[tuple[Any, date], dict[str, Any]] = {}
    for uid, action, ip, at in events:
        if at >= since:
            day = at.astimezone(tz).date()
            r = acc.setdefault(
                (uid, day),
                {"failed": 0, "ok": 0, "mfa": 0, "reset": 0, "ips": set(), "new": set(), "night": 0, "n": 0},
            )
            r["n"] += 1
            r["night"] += at.astimezone(tz).hour < 5
            if ip:
                r["ips"].add(ip)
                last = known[uid].get(ip)
                if last is None or last < at - timedelta(days=30):
                    r["new"].add(ip)
            r["failed"] += action == "auth.login_failed"
            r["ok"] += action == "auth.login_succeeded"
            r["mfa"] += action == "auth.mfa_failed"
            r["reset"] += action == "auth.password_reset_requested"
        if action == "auth.login_succeeded" and ip:
            known[uid][ip] = at
    out = []
    for (uid, day), r in acc.items():
        out.append(
            {
                "user_id": uid,
                "day": day,
                "features": {
                    "failed_logins": float(r["failed"]),
                    "successful_logins": float(r["ok"]),
                    "distinct_ips": float(len(r["ips"])),
                    "new_ips": float(len(r["new"])),
                    "night_share": r["night"] / r["n"] if r["n"] else 0.0,
                    "mfa_failures": float(r["mfa"]),
                    "reset_requests": float(r["reset"]),
                },
            }
        )
    return out


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
def _insight_admin(db: Session, p: Principal) -> dict[str, Any]:
    rows = login_activity_rows(db, p.institution_id)
    feats = [r["features"] for r in rows]
    scores, mv = ml_scores(db, "login_anomaly", feats)
    if scores is not None and mv is not None:
        # score = -decision_function: above 0 means the model's alert threshold (chosen in training) is crossed
        flagged = [(r, s) for r, s in zip(rows, scores, strict=True) if s > 0]
    else:
        rule = ml_mod.anomaly_rule(pd.DataFrame(feats)) if feats else []
        flagged = [(r, float(s)) for r, s in zip(rows, rule, strict=True) if s >= 0.5]
    flagged.sort(key=lambda t: -t[1])
    names = (
        {u.id: u.full_name for u in db.scalars(select(User).where(User.id.in_([r["user_id"] for r, _ in flagged])))}
        if flagged
        else {}
    )
    items = []
    for r, s in flagged[:8]:
        _record_recent(db, "login_anomaly", mv, "user", r["user_id"], r["features"], {"score": round(s, 4)})
        items.append(
            {
                "label": f"{names.get(r['user_id'], 'Account')} · {r['day']:%a %d %b}",
                "value": "review",
                "detail": _anomaly_reasons(r["features"]),
                "level": "high",
                "link": "/admin/audit",
            }
        )
    health = monitoring(db)
    active = sum(1 for h in health if h["active"])
    summary = (
        f"{len(flagged)} unusual account-day{'s' if len(flagged) != 1 else ''} in the last 7 days "
        f"({len(rows)} checked). Review them in the audit log; nothing is locked automatically. "
        if rows
        else "No sign-in activity in the last 7 days. "
    ) + f"Models: {active} of {len(health)} active."
    return _ml_card(db, "admin", "Unusual sign-in activity", summary, items, task="login_anomaly")


INSIGHT_BUILDERS = {
    "student": _insight_student,
    "instructor": _insight_instructor,
    "teaching_assistant": _insight_ta,
    "coordinator": _insight_coordinator,
    "department_head": _insight_head,
    "advisor": _insight_advisor,
    "parent": _insight_guardian,
    "registrar": _insight_registrar,
    "admin": _insight_admin,
    "support": _insight_helpdesk,
}


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
def insights(db: Session, p: Principal, role: str) -> dict[str, Any]:
    if role not in available(p):
        raise PermissionDenied("This insight belongs to a role you don't hold.")
    return INSIGHT_BUILDERS[role](db, p)


def _scores(db: Session, task: str, feats: list[dict[str, Any]], rule: Any) -> list[float]:
    vals, _mv = ml_scores(db, task, feats)
    return vals if vals is not None else [float(rule(f)) for f in feats]


def _pred_student(db: Session, p: Principal) -> dict[str, Any]:
    me, now = p.user, utcnow()
    prefs = _workload_prefs(db, me.id)
    week = week_summary(db, me)
    overdue = sum(1 for x in ui_assignments(db, p) if x["status"] == "overdue")
    rows, feats = [], []
    for x in ui_assignments(db, p):
        if x["status"] != "pending":
            continue
        a = db.get(Assessment, uuid.UUID(x["id"]))
        if a is None:
            continue
        logged = (
            float(
                db.scalar(
                    select(func.coalesce(func.sum(TimeEntry.accumulated_seconds), 0)).where(
                        TimeEntry.student_id == me.id, TimeEntry.assessment_id == a.id
                    )
                )
                or 0
            )
            / 3600
        )
        est = float(a.estimated_effort_hours) or 1.0
        feats.append(
            {
                "days_until": max(0.0, (datetime.fromisoformat(x["dueAt"]) - now).total_seconds() / 86400),
                "est_hours": est,
                "weekly_load": float(week["hours"]),
                "capacity": float(prefs.available_hours_per_week),
                "overdue": float(overdue),
                "progress": min(1.0, logged / est),
                "attendance": _attendance_pct(db, a.section_id, me.id) or 85.0,
                "kind": a.kind,
            }
        )
        rows.append(x)
    probs = _scores(db, "deadline_miss", feats, lambda f: ml_mod.deadline_miss_rule(pd.DataFrame([f]))[0])
    at_risk = sorted(
        [
            {
                "assignmentId": r["id"],
                "title": r["title"],
                "courseCode": r["courseCode"],
                "dueAt": r["dueAt"],
                "missRisk": round(pr, 3),
            }
            for r, pr in zip(rows, probs, strict=True)
        ],
        key=lambda r: -r["missRisk"],
    )
    nxt = sorted(at_risk, key=lambda r: r["dueAt"])[:3]
    overall = round(max((r["missRisk"] for r in nxt), default=0.0), 3)
    fc = forecast_student(db, me, 1, record=False)["weeks"]
    daily = round(float(fc[0]["predicted_hours"]) / 7, 1) if fc else round(float(week["hours"]) / 7, 1)
    top = at_risk[0] if at_risk else None
    return {
        "overallMissRisk": overall,
        "riskBand": _band3(overall),
        "assignmentsAtRisk": at_risk[:8],
        "recommendedDailyHours": daily,
        "summary": f"{top['title']} has the highest miss risk ({round(top['missRisk'] * 100)}%). Start it first."
        if top and top["missRisk"] >= 0.25
        else "No upcoming deadline looks likely to be missed.",
    }


def _pred_grader(db: Session, p: Principal) -> dict[str, Any]:
    queue = [g for g in ui_grading_queue(db, p) if g["status"] == "ungraded"][:60]
    feats = []
    for g in queue:
        a, s = db.get(Assessment, uuid.UUID(g["assignmentId"])), db.get(Submission, uuid.UUID(g["submissionId"]))
        feats.append(grading_features(a, s))  # type: ignore[arg-type]
    mins = _scores(db, "grading", feats, grading_rule)
    items = [{**g, "predictedMinutes": round(m)} for g, m in zip(queue, mins, strict=True)]
    # Teaching assistants grade but hold neither risk.read nor student.read_assigned: they still get the
    # grading-time forecast, just without the named at-risk list (which would otherwise 403 the whole call).
    can_see_risk = p.has("risk.read") or p.has("student.read_assigned")
    risk = [r for r in ui_students_at_risk(db, p) if r["riskLevel"] in ("high", "critical")] if can_see_risk else []
    total = round(sum(mins) / 60, 1)
    return {
        "gradingQueue": sorted(items, key=lambda g: -g["predictedMinutes"]),
        "totalGradingHours": total,
        "atRiskStudents": [{"id": r["id"], "name": r["name"], "riskLevel": r["riskLevel"]} for r in risk],
        "summary": f"About {total} h of marking for {len(items)} ungraded submissions."
        if items
        else "Nothing waiting to be graded.",
    }


def _pred_coordinator(db: Session, p: Principal) -> dict[str, Any]:
    secs = _coordinator_sections(db, p)
    tz = zone(p.user.timezone)
    today = utcnow().astimezone(tz).date()
    term = current_term(db, p.institution_id)
    w_min = float(get_setting(db, p.institution_id, "clash.major_weight_min"))
    start = datetime.combine(today, time(0), tzinfo=tz)
    due = _deadlines_in(db, secs, start - timedelta(days=1), start + timedelta(days=15))
    feats, days = [], []
    for k in range(14):
        d = today + timedelta(days=k)
        same = [a for a, _ in due if a.due_at.astimezone(tz).date() == d]
        near = [a for a, _ in due if abs((a.due_at.astimezone(tz).date() - d).days) <= 1]
        feats.append(
            {
                "due_count": float(len(same)),
                "majors_due": float(sum(float(a.weight) >= w_min for a in same)),
                "exams_due": float(sum(a.kind == "exam" for a in same)),
                "total_hours": float(sum(a.estimated_effort_hours for a in near)),
                "week_of_term": float((d - term.start_date).days // 7 + 1) if term else 8.0,
                "weekday": ml_mod.WEEKDAYS[d.weekday()],
            }
        )
        days.append(d)
    probs = _scores(db, "clash_day", feats, lambda f: ml_mod.clash_day_rule(pd.DataFrame([f]))[0])
    out = [
        {
            "date": d.isoformat(),
            "clashProbability": round(pr, 3),
            "deadlines": int(f["due_count"]),
            "band": "critical" if pr >= 0.75 else "high" if pr >= 0.5 else "medium" if pr >= 0.25 else "low",
        }
        for d, f, pr in zip(days, feats, probs, strict=True)
    ]
    high = [x for x in out if x["band"] in ("high", "critical")]
    return {
        "clashForecast": out,
        "highRiskDays": high,
        "summary": f"{len(high)} day(s) in the next two weeks are likely to overload the cohort."
        if high
        else "No high-risk clash days in the next two weeks.",
    }


def _pred_head(db: Session, p: Principal) -> dict[str, Any]:
    if not p.has("analytics.read"):
        raise PermissionDenied()
    f = _analytics_filters(120)
    secs = scoped_sections(db, p, f)
    risk = risk_list(db, p, f, cap="analytics.read")
    at_risk = {r["student_id"] for r in risk["students"] if r["level"] in ("elevated", "high")}
    rows, feats = [], []
    now = utcnow()
    for sec in db.scalars(select(Section).where(Section.id.in_(secs))):
        enrolled = [str(i) for i in section_students(db, sec.id)]
        if not enrolled:
            continue
        past = db.execute(
            select(Assessment.id, Assessment.estimated_effort_hours).where(
                Assessment.section_id == sec.id, Assessment.state == "published", Assessment.due_at < now
            )
        ).all()
        subs = (
            db.execute(
                select(Submission.is_late)
                .join(Assessment, Assessment.id == Submission.assessment_id)
                .where(Assessment.section_id == sec.id, Assessment.due_at < now)
            )
            .scalars()
            .all()
        )
        expected = len(past) * len(enrolled)
        missing = max(0, expected - len(subs)) / expected if expected else 0.0
        weeks = max(1.0, ((sec.course.term.end_date - sec.course.term.start_date).days) / 7)
        total_h = float(
            db.scalar(
                select(func.coalesce(func.sum(Assessment.estimated_effort_hours), 0)).where(
                    Assessment.section_id == sec.id, Assessment.state == "published"
                )
            )
            or 0
        )
        feats.append(
            {
                "prior_avg": _score_pct(db, sec.id, None) or 70.0,
                "late_rate": (sum(subs) / len(subs)) if subs else 0.0,
                "missing_rate": missing,
                "weekly_hours": total_h / weeks,
                "attendance": _attendance_pct(db, sec.id, None) or 85.0,
                "class_size": float(len(enrolled)),
            }
        )
        rows.append((sec, enrolled, missing))
    preds = _scores(db, "course_performance", feats, lambda f: f["prior_avg"])
    out = [
        {
            "courseCode": sec.course.code,
            "courseName": sec.course.title,
            "predictedAverage": round(pr, 1),
            "currentAverage": round(f["prior_avg"], 1),
            "predictedCompletion": round(100 * (1 - miss)),
            "predictedAtRiskShare": round(sum(1 for s in enr if s in at_risk) / len(enr), 3),
        }
        for (sec, enr, miss), f, pr in zip(rows, feats, preds, strict=True)
    ]
    out.sort(key=lambda c: c["predictedAverage"])
    low = out[0] if out else None
    return {
        "courseForecasts": out,
        "summary": f"{low['courseCode']} is forecast lowest at {low['predictedAverage']}% "
        f"(now {low['currentAverage']}%)."
        if low
        else "No courses in scope.",
    }


def _pred_advisor(db: Session, p: Principal) -> dict[str, Any]:
    rows = ui_advisees(db, p)
    out = [
        {
            "id": r["id"],
            "name": r["name"],
            "successProbability": r["successProbability"],
            "priorityScore": round(min(1.0, r["priorityScore"] / 100), 2),
            "riskLevel": r["riskLevel"],
            "reasons": r["reasons"],
        }
        for r in rows
    ]
    avg = round(sum(r["successProbability"] for r in out) / len(out), 2) if out else None
    urgent = [r for r in out if r["priorityScore"] >= 0.5]
    return {
        "interventionList": out,
        "avgSuccessProbability": avg,
        "summary": f"{len(urgent)} advisee(s) to contact first." if urgent else "No advisee needs urgent contact.",
    }


def _pred_parent(db: Session, p: Principal) -> dict[str, Any]:
    p.require("guardian.read_linked")
    link = db.scalar(active_guardian_links(p.id))
    if link is None or "workload_level" not in (guardian_fields(db, p, link.student_id) or set()):
        return {
            "stressIndex": None,
            "band": "low",
            "drivers": {},
            "summary": "The student hasn't shared their workload level.",
        }
    s = db.get(User, link.student_id)
    assert s is not None
    tz = zone(s.timezone)
    f = week_pressure_features(db, s, workload_math.week_start(utcnow().astimezone(tz).date()))
    pr = _scores(db, "week_pressure", [f], week_pressure_rule)[0]
    idx = round(pr * 100)
    return {
        "stressIndex": idx,
        "band": "high" if idx >= 66 else "medium" if idx >= 40 else "low",
        "drivers": {
            "weeklyLoad": round(f["scheduled_hours"], 1),
            "overdue": 0,
            "upcomingExams": int(f["exams"]),
            "deadlines": int(f["deadlines"]),
        },
        "summary": "A heavy week: check in about planning." if idx >= 66 else "A manageable week.",
    }


def _pred_registrar(db: Session, p: Principal) -> dict[str, Any]:
    p.require("exam.read")
    tz = _inst_zone(db, p.institution_id)
    today = utcnow().astimezone(tz).date()
    cal = _exam_calendar(db, p.institution_id, tz, today - timedelta(days=7), today + timedelta(days=75))
    term = current_term(db, p.institution_id)
    upcoming = sorted([e for e in cal if e["day"] >= today], key=lambda e: e["day"])[:12]
    feats = [exam_slot_features(e, e["day"], cal, term.end_date if term else None, 0.0) for e in upcoming]
    probs = _scores(db, "exam_slot", feats, exam_slot_rule)
    sessions = (
        {
            es.assessment_id: es
            for es in db.scalars(
                select(ExamSession).where(ExamSession.assessment_id.in_([e["a"].id for e in upcoming]))
            )
        }
        if upcoming
        else {}
    )
    out = []
    for e, pr in zip(upcoming, probs, strict=True):
        es = sessions.get(e["a"].id)
        sec = db.get(Section, e["a"].section_id)
        out.append(
            {
                "examId": str(e["a"].id),
                "courseCode": sec.course.code if sec else "",
                "date": e["day"].isoformat(),
                "startTime": f"{es.starts_at.astimezone(tz):%H:%M}" if es else "",
                "conflictRisk": round(pr, 3),
                "sameDayExams": sum(
                    1 for o in cal if o["day"] == e["day"] and o["a"].id != e["a"].id and o["students"] & e["students"]
                ),
            }
        )
    out.sort(key=lambda s: -s["conflictRisk"])
    risky = [s for s in out if s["conflictRisk"] >= 0.5]
    return {
        "slotRisks": out,
        "summary": f"{len(risky)} exam(s) likely to clash for shared students."
        if risky
        else "No exam looks likely to clash.",
    }


def _pred_admin(db: Session, p: Principal) -> dict[str, Any]:
    p.require("user.manage")
    tz = zone(p.user.timezone)
    today = utcnow().astimezone(tz).date()

    def count(d: date) -> float:
        lo = datetime.combine(d, time(0), tzinfo=tz)
        return float(
            db.scalar(
                select(func.count()).where(
                    SupportTicket.institution_id == p.institution_id,
                    SupportTicket.created_at >= lo,
                    SupportTicket.created_at < lo + timedelta(days=1),
                )
            )
            or 0
        )

    history = {today - timedelta(days=k): count(today - timedelta(days=k)) for k in range(1, 15)}
    active = float(
        db.scalar(
            select(func.count()).where(
                User.institution_id == p.institution_id, User.last_active_at >= utcnow() - timedelta(days=1)
            )
        )
        or 0
    )
    secs = list(
        db.scalars(
            select(Section.id)
            .join(Course, Course.id == Section.course_id)
            .where(Course.institution_id == p.institution_id)
        )
    )
    out = []
    first = min(history)
    for k in range(7):
        d = today + timedelta(days=k)
        lo = datetime.combine(d, time(0), tzinfo=tz)
        dl = float(len(_deadlines_in(db, secs, lo, lo + timedelta(days=2)))) if secs else 0.0
        f = {
            "day_index": float((d - first).days + 700),
            "deadlines_next_2d": dl,
            "exam_week": 0.0,
            "active_users": active,
            "lag_1": history.get(d - timedelta(days=1), 0.0),
            "lag_7": history.get(d - timedelta(days=7), 0.0),
            "weekday": ml_mod.WEEKDAYS[d.weekday()],
        }
        pred = _scores(db, "ticket_load", [f], lambda x: x["lag_7"])[0]
        history[d] = pred  # recursive multi-step forecast
        out.append({"date": d.isoformat(), "predictedTickets": round(pred, 1)})
    past = [history[today - timedelta(days=k)] for k in range(1, 15)]
    mean = float(np.mean(past)) if past else 0.0
    sd = float(np.std(past)) or 1.0
    z = round((count(today) - mean) / sd, 2)
    return {
        "ticketForecast": out,
        "weeklyTotal": round(sum(x["predictedTickets"] for x in out)),
        "anomalyZScore": z,
        "anomaly": abs(z) >= 2,
        "summary": f"About {round(sum(x['predictedTickets'] for x in out))} tickets expected this week.",
    }


def _pred_support(db: Session, p: Principal) -> dict[str, Any]:
    if not is_agent(p):
        raise PermissionDenied()
    open_ = db.scalars(
        select(SupportTicket)
        .where(
            SupportTicket.institution_id == p.institution_id,
            SupportTicket.status.in_(("open", "in_progress", "waiting")),
        )
        .limit(40)
    ).all()
    queue = float(len(open_))
    feats = []
    for t in open_:
        prior = float(
            db.scalar(
                select(func.count()).where(SupportTicket.requester_id == t.requester_id, SupportTicket.id != t.id)
            )
            or 0
        )
        feats.append(
            {
                "words": float(len((t.description or "").split())),
                "attachments": 0.0,
                "prior_tickets": prior,
                "open_queue": queue,
                "hour_created": float(t.created_at.hour),
                "category": t.category if t.category in ml_mod.TRIAGE_CATEGORIES else "other",
                "priority": t.priority if t.priority in ml_mod.TRIAGE_PRIORITIES else "normal",
            }
        )
    base = {"account": 4, "access": 6, "extension_dispute": 30, "deadline": 18, "technical": 14, "other": 10}
    hours = _scores(db, "resolution_time", feats, lambda f: base.get(f["category"], 10))
    out = []
    for t, h in zip(open_, hours, strict=True):
        tri = predict_triage(db, t.subject, t.description)
        esc = {"urgent": 0.85, "high": 0.6, "normal": 0.3, "low": 0.1}.get(tri.get("priority") or t.priority, 0.3)
        out.append(
            {
                "ticketId": str(t.id),
                "subject": t.subject,
                "predictedResolutionHours": round(h, 1),
                "escalationProbability": esc,
                "suggestedPriority": tri.get("priority"),
                "suggestedCategory": tri.get("category"),
            }
        )
    out.sort(key=lambda x: -x["escalationProbability"])
    return {
        "triage": out,
        "summary": f"{len(out)} open tickets; the slowest is expected to take ~{max(hours):.0f} h."
        if out
        else "The queue is empty.",
    }


UI_PREDICTORS = {
    "student": _pred_student,
    "instructor": _pred_grader,
    "teaching_assistant": _pred_grader,
    "coordinator": _pred_coordinator,
    "department_head": _pred_head,
    "advisor": _pred_advisor,
    "parent": _pred_parent,
    "registrar": _pred_registrar,
    "admin": _pred_admin,
    "support": _pred_support,
}


def ui_ml_predictions(db: Session, p: Principal, role: str) -> dict[str, Any]:
    role = "admin" if role == "superadmin" else role
    if role not in UI_PREDICTORS:
        raise NotFound()
    if role not in available(p) and not p.has("ml.read"):
        raise PermissionDenied("This prediction belongs to a role you don't hold.")
    preds = UI_PREDICTORS[role](db, p)
    prov = _provenance(db, UI_ROLE_TASK[role])
    preds["disclaimer"] = DISCLAIMER if prov["method"] == "ml" else RULE_DISCLAIMER
    return {"role": role, "generatedAt": _iso(utcnow()), "model": prov, "predictions": preds}


def model_chat_info(db: Session, p: Principal, role: str) -> dict[str, Any]:
    """Chat panel for a role's prediction card (same access check as the card)."""
    return chatbot.chat_info(ui_ml_predictions(db, p, role))


def ask_model(db: Session, p: Principal, role: str, messages: list[dict[str, str]]) -> dict[str, Any]:
    """Answer a question about a role's prediction card from that card's own data."""
    return chatbot.answer(ui_ml_predictions(db, p, role), messages)
