"""Role dashboards (F26): the home screen of every role."""

# Role dashboards. Every figure is computed from live data on request; there
# are no stored or hard-coded numbers. Each builder enforces its own scope:
# the caller only sees sections, students and records their grants cover, and
# aggregate panels apply small-cohort suppression where individuals could be
# identified.

from __future__ import annotations

import statistics
import uuid
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.controllers import ml as ml_mod
from app.controllers.constants import (
    OPEN,
    OPEN_EXT,
)
from app.controllers.controllers import get_setting, template_overrides
from app.controllers.data_types import Filters
from app.controllers.domains.advising import intervention_out, missed_assessments
from app.controllers.domains.analytics import due_items, summarize
from app.controllers.domains.assessments import _weekly_estimated_hours
from app.controllers.domains.audit_config import _template_out
from app.controllers.domains.clashes import _last_six_months
from app.controllers.domains.discussions import _announcement_out, visible_announcements
from app.controllers.domains.exams import exams_overview
from app.controllers.domains.ml_models import monitoring
from app.controllers.domains.workload import dashboard
from app.controllers.email_templates import TEMPLATES
from app.controllers.formatting import (
    _iso,
    _pairs,
    _suppress,
)
from app.controllers.permissions import (
    ROLE_LABELS,
    Principal,
    advisor_level,
    guardian_fields,
    is_agent,
    section_ids_stmt,
)
from app.controllers.queries import (
    _dashboards_activity,
    _instructor_sections,
    _min_n,
    _risk_counts,
    _section_labels,
    _students_in,
    _submission_stats,
    _term,
    active_guardian_links,
    assigned_student_ids,
    current_term,
    institution_timezone,
    join_section_course,
    latest_scores,
    users_per_role,
)
from app.controllers.workload_math import week_start
from app.models.models import (
    AdvisorIntervention,
    Assessment,
    AuditEvent,
    AuthSession,
    ClashRecord,
    Course,
    DeadlineChangeRequest,
    Department,
    DiscussionPost,
    DiscussionThread,
    DueDateOverride,
    Enrollment,
    ExtensionRequest,
    Grade,
    Holiday,
    InstructorAssignment,
    JobRun,
    Milestone,
    Notification,
    NotificationDelivery,
    Section,
    StudyBlock,
    Submission,
    SupportTicket,
    TAAssignment,
    Term,
    TimeEntry,
    User,
)
from app.utils import (
    PermissionDenied,
    utcnow,
    zone,
)


def my_recent(db: Session, p: Principal, limit: int = 20) -> list[AdvisorIntervention]:
    ids = assigned_student_ids(db, p.id)
    if not ids:
        return []
    return list(
        db.scalars(
            select(AdvisorIntervention)
            .where(AdvisorIntervention.student_id.in_(ids))
            .order_by(AdvisorIntervention.created_at.desc())
            .limit(limit)
        )
    )


def _pending_grading(db: Session, section_ids: list[uuid.UUID], limit: int = 10) -> tuple[int, list[dict[str, Any]]]:
    if not section_ids:
        return 0, []
    base = (
        join_section_course(
            select(
                Submission.id,
                Submission.submitted_at,
                Submission.is_late,
                Assessment.id,
                Assessment.title,
                Course.code,
                User.full_name,
            ).join(Assessment, Assessment.id == Submission.assessment_id)
        )
        .join(User, User.id == Submission.student_id)
        .outerjoin(Grade, Grade.submission_id == Submission.id)
        .where(Assessment.section_id.in_(section_ids), Grade.id.is_(None), Assessment.canceled_at.is_(None))
    )
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = db.execute(base.order_by(Submission.submitted_at).limit(limit)).all()
    return int(total), [
        {
            "submission_id": sid,
            "submitted_at": at,
            "is_late": late,
            "assessment_id": aid,
            "assessment": t,
            "course_code": cc,
            "student_name": name,
        }
        for sid, at, late, aid, t, cc, name in rows
    ]


# Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
def student(db: Session, p: Principal) -> dict[str, Any]:
    if not p.has_self("self.read"):
        raise PermissionDenied()

    u = p.user
    now = utcnow()
    tz = zone(u.timezone)
    wd = dashboard(db, u)
    # Per-course progress & performance over enrolled sections.
    secs = list(
        db.scalars(select(Enrollment.section_id).where(Enrollment.student_id == u.id, Enrollment.status == "active"))
    )
    labels = _section_labels(db, secs)
    rows = db.execute(
        select(Assessment, DueDateOverride.due_at, Submission)
        .outerjoin(
            DueDateOverride, (DueDateOverride.assessment_id == Assessment.id) & (DueDateOverride.student_id == u.id)
        )
        .outerjoin(Submission, (Submission.assessment_id == Assessment.id) & (Submission.student_id == u.id))
        .where(Assessment.section_id.in_(secs), Assessment.state == "published", Assessment.canceled_at.is_(None))
    ).all()
    per: dict[uuid.UUID, dict[str, Any]] = {}
    status: Counter[str] = Counter()
    grades: list[dict[str, Any]] = []
    for a, ov, sub in rows:
        lab = labels.get(a.section_id)
        if lab is None:
            continue
        d = per.setdefault(
            a.section_id,
            {
                **lab,
                "assessments": 0,
                "due": 0,
                "submitted": 0,
                "graded": 0,
                "weight_done": 0.0,
                "weight_total": 0.0,
                "grade_points": [],
            },
        )
        eff = max(a.due_at, ov) if ov else a.due_at
        d["assessments"] += 1
        d["weight_total"] += float(a.weight)
        if eff < now and a.submission_type != "none":
            d["due"] += 1
            status["missing" if sub is None else ("late" if sub.is_late else "on_time")] += 1
        if sub is not None:
            d["submitted"] += 1
            if sub.adjusted_score is not None and a.max_marks:
                pct = 100 * sub.adjusted_score / a.max_marks
                d["graded"] += 1
                d["weight_done"] += float(a.weight)
                d["grade_points"].append(pct)
                grades.append(
                    {"at": sub.graded_at, "title": a.title, "course_code": lab["course_code"], "percent": round(pct, 1)}
                )
    courses = []
    for d in per.values():
        gp = d.pop("grade_points")
        d["average_percent"] = round(statistics.mean(gp), 1) if gp else None
        d["progress_percent"] = round(100 * d["weight_done"] / d["weight_total"], 1) if d["weight_total"] else None
        courses.append(d)
    courses.sort(key=lambda d: d["course_code"])
    grades.sort(key=lambda g: g["at"] or now)
    # Study time: last 4 weeks of timer/manual entries.
    ws0 = week_start(now.astimezone(tz).date())
    since = datetime.combine(ws0 - timedelta(weeks=3), datetime.min.time(), tzinfo=tz)
    entries = db.execute(
        select(TimeEntry.started_at, TimeEntry.accumulated_seconds, TimeEntry.assessment_id).where(
            TimeEntry.student_id == u.id, TimeEntry.started_at >= since
        )
    ).all()
    weeks_hours = {ws0 - timedelta(weeks=i): 0.0 for i in range(3, -1, -1)}
    for at, secs_, _aid in entries:
        w = week_start(at.astimezone(tz).date())
        if w in weeks_hours:
            weeks_hours[w] += secs_ / 3600
    blocks = db.scalars(
        select(StudyBlock)
        .where(StudyBlock.student_id == u.id, StudyBlock.end_at > now)
        .order_by(StudyBlock.start_at)
        .limit(5)
    )
    unread = db.scalar(select(func.count()).where(Notification.user_id == u.id, Notification.read_at.is_(None))) or 0
    latest = db.scalars(
        select(Notification).where(Notification.user_id == u.id).order_by(Notification.created_at.desc()).limit(5)
    )
    total_due = sum(status.values())
    return {
        "welcome": {"name": wd["greeting_name"], "term": _term(db, p), "timezone": u.timezone},
        "kpis": {
            "due_next_7_days": len(wd["next_7_days"]),
            "overdue": len(wd["overdue"]),
            "week_hours": wd["week"]["hours"],
            "week_level": wd["week"]["level"],
            "available_hours": wd["week"]["available_hours"],
            "completion_rate": round((status["on_time"] + status["late"]) / total_due, 3) if total_due else None,
            "average_percent": round(statistics.mean(g["percent"] for g in grades), 1) if grades else None,
            "study_hours_this_week": round(weeks_hours.get(ws0, 0.0), 1),
        },
        "upcoming": wd["next_7_days"],
        "overdue": wd["overdue"],
        "suggested_actions": wd["suggested_actions"],
        "study_plan": [
            {
                "id": b.id,
                "assessment_id": b.assessment_id,
                "start_at": b.start_at,
                "end_at": b.end_at,
                "status": b.status,
            }
            for b in blocks
        ],
        "courses": courses,
        "study_time": [{"week_start": w, "hours": round(h, 1)} for w, h in weeks_hours.items()],
        "completion": {"on_time": status["on_time"], "late": status["late"], "missing": status["missing"]},
        "performance": grades[-12:],
        "notifications": {
            "unread": unread,
            "latest": [
                {
                    "id": n.id,
                    "title": n.title,
                    "kind": n.kind,
                    "created_at": n.created_at,
                    "read": n.read_at is not None,
                }
                for n in latest
            ],
        },
        "activity": _dashboards_activity(db, u.id),
    }


# Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
def instructor(db: Session, p: Principal) -> dict[str, Any]:
    secs = _instructor_sections(db, p)
    if not secs and not p.has("assessment.create"):
        raise PermissionDenied()
    labels = _section_labels(db, secs)
    now = utcnow()
    students = _students_in(db, secs)
    assessments = list(
        db.scalars(
            select(Assessment)
            .where(Assessment.section_id.in_(secs), Assessment.canceled_at.is_(None))
            .order_by(Assessment.due_at.desc())
        )
    )
    published = [a for a in assessments if a.state == "published"]
    stats = _submission_stats(db, [a.id for a in published])
    enrolled_by_sec = Counter(
        sid
        for (sid,) in db.execute(
            select(Enrollment.section_id).where(Enrollment.section_id.in_(secs), Enrollment.status == "active")
        )
    )
    sub_rows = []
    for a in [a for a in published if a.due_at < now][:10]:
        st = stats[a.id]
        n = enrolled_by_sec.get(a.section_id, 0)
        sub_rows.append(
            {
                "assessment_id": a.id,
                "title": a.title,
                "course_code": labels[a.section_id]["course_code"],
                "due_at": a.due_at,
                "enrolled": n,
                "submitted": st["submitted"],
                "late": st["late"],
                "missing": max(n - st["submitted"], 0),
                "graded": st["graded"],
            }
        )
    pending_n, pending = _pending_grading(db, secs)
    ext = db.execute(
        select(ExtensionRequest, Assessment.title, User.full_name)
        .join(Assessment, Assessment.id == ExtensionRequest.assessment_id)
        .join(User, User.id == ExtensionRequest.student_id)
        .where(Assessment.section_id.in_(secs), ExtensionRequest.status.in_(OPEN_EXT))
        .order_by(ExtensionRequest.created_at)
    ).all()
    aids = [a.id for a in assessments]
    clashes = db.scalars(
        select(ClashRecord)
        .where(or_(ClashRecord.assessment_a_id.in_(aids), ClashRecord.assessment_b_id.in_(aids)))
        .order_by(ClashRecord.detected_at.desc())
        .limit(20)
    ).all()
    seen: set[tuple[uuid.UUID, uuid.UUID]] = set()
    clash_rows = []
    titles = {a.id: a.title for a in assessments}
    for c in clashes:
        k = (c.assessment_a_id, c.assessment_b_id)
        if k in seen:
            continue
        seen.add(k)
        clash_rows.append(
            {
                "a": titles.get(c.assessment_a_id, "Another course's assessment"),
                "b": titles.get(c.assessment_b_id, "Another course's assessment"),
                "affected_students": c.affected_students,
                "detected_at": c.detected_at,
            }
        )
    # Grade distribution across graded work in these sections.
    bands: Counter[int] = Counter()
    for adj, mx in db.execute(
        select(Grade.adjusted_score, Assessment.max_marks)
        .join(Submission, Submission.id == Grade.submission_id)
        .join(Assessment, Assessment.id == Submission.assessment_id)
        .where(Assessment.section_id.in_(secs))
    ):
        if mx:
            bands[min(int(100 * adj / mx) // 10 * 10, 90)] += 1
    min_n = _min_n(db, p)
    risk = _risk_counts(db, students) if p.has("risk.read") else None
    return {
        "term": _term(db, p),
        "kpis": {
            "sections": len(secs),
            "students": len(students),
            "assessments": len(published),
            "drafts": sum(1 for a in assessments if a.state in ("draft", "scheduled")),
            "pending_grading": pending_n,
            "open_extensions": len(ext),
            "deadline_conflicts": len(clash_rows),
            "high_risk_students": risk["high"] if risk and len(students) >= min_n else None,
        },
        "courses": [{**labels[s], "students": enrolled_by_sec.get(s, 0)} for s in secs],
        "submission_stats": sub_rows,
        "pending_grading": pending,
        "extension_requests": [
            {
                "id": r.id,
                "assessment": t,
                "student_name": n,
                "status": r.status,
                "requested_due_at": r.requested_due_at,
                "created_at": r.created_at,
            }
            for r, t, n in ext[:8]
        ],
        "conflicts": clash_rows[:8],
        "course_workload": _weekly_estimated_hours(db, secs, institution_timezone(db, p.institution_id)),
        "risk_summary": _suppress(risk, len(students), min_n) if risk else None,
        "grade_distribution": [
            {"band": f"{b}-{b + 9 if b < 90 else 100}", "count": bands.get(b, 0)} for b in range(0, 100, 10)
        ],
        "assessments": [
            {
                "id": a.id,
                "title": a.title,
                "kind": a.kind,
                "state": a.state,
                "due_at": a.due_at,
                "course_code": labels[a.section_id]["course_code"],
                "weight": float(a.weight),
            }
            for a in assessments[:15]
        ],
    }


# Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
def ta(db: Session, p: Principal) -> dict[str, Any]:
    rows = db.execute(select(TAAssignment.section_id, TAAssignment.can_grade).where(TAAssignment.ta_id == p.id)).all()
    if not rows:
        raise PermissionDenied()
    secs = [s for s, _ in rows]
    grading_secs = [s for s, g in rows if g]
    labels = _section_labels(db, secs)
    now = utcnow()
    pending_n, pending = _pending_grading(db, grading_secs)
    late = db.execute(
        join_section_course(
            select(
                Submission.id,
                Submission.submitted_at,
                Submission.late_days,
                Assessment.title,
                Course.code,
                User.full_name,
            ).join(Assessment, Assessment.id == Submission.assessment_id)
        )
        .join(User, User.id == Submission.student_id)
        .where(
            Assessment.section_id.in_(secs),
            Submission.is_late.is_(True),
            Submission.submitted_at >= now - timedelta(days=21),
        )
        .order_by(Submission.submitted_at.desc())
        .limit(10)
    ).all()
    # A question is open if nobody but its author has replied and no answer is accepted.
    answered = (
        select(DiscussionPost.thread_id)
        .join(DiscussionThread, DiscussionThread.id == DiscussionPost.thread_id)
        .where(DiscussionPost.author_id != DiscussionThread.author_id, DiscussionPost.hidden.is_(False))
    )
    questions = db.execute(
        join_section_course(
            select(
                DiscussionThread.id, DiscussionThread.title, DiscussionThread.created_at, Assessment.title, Course.code
            ).join(Assessment, Assessment.id == DiscussionThread.assessment_id)
        )
        .where(
            Assessment.section_id.in_(secs),
            DiscussionThread.hidden.is_(False),
            DiscussionThread.accepted_post_id.is_(None),
            DiscussionThread.id.not_in(answered),
        )
        .order_by(DiscussionThread.created_at.desc())
        .limit(10)
    ).all()
    milestones = db.execute(
        join_section_course(
            select(
                Milestone.id, Milestone.title, Milestone.due_at, Milestone.progress, Assessment.title, Course.code
            ).join(Assessment, Assessment.id == Milestone.assessment_id)
        )
        .where(
            Assessment.section_id.in_(secs),
            Milestone.due_at >= now - timedelta(days=7),
            Milestone.due_at < now + timedelta(days=14),
        )
        .order_by(Milestone.due_at)
    ).all()
    recent = db.execute(
        join_section_course(
            select(Grade.graded_at, Grade.adjusted_score, Assessment.title, Assessment.max_marks, Course.code)
            .join(Submission, Submission.id == Grade.submission_id)
            .join(Assessment, Assessment.id == Submission.assessment_id)
        )
        .where(Grade.graded_by == p.id)
        .order_by(Grade.graded_at.desc())
        .limit(10)
    ).all()
    week_ago = now - timedelta(days=7)
    return {
        "term": _term(db, p),
        "kpis": {
            "assigned_sections": len(secs),
            "pending_grading": pending_n,
            "late_submissions_21d": len(late),
            "open_questions": len(questions),
            "milestones_upcoming": sum(1 for m in milestones if m[2] >= now),
            "graded_7d": sum(1 for r in recent if r[0] >= week_ago),
        },
        "courses": [{**labels[s], "can_grade": g} for s, g in rows],
        "pending_grading": pending,
        "late_submissions": [
            {
                "submission_id": i,
                "submitted_at": at,
                "late_days": d,
                "assessment": t,
                "course_code": c,
                "student_name": n,
            }
            for i, at, d, t, c, n in late
        ],
        "questions": [
            {"thread_id": i, "title": t, "created_at": at, "assessment": a, "course_code": c}
            for i, t, at, a, c in questions
        ],
        "milestones": [
            {"id": i, "title": t, "due_at": d, "progress": pr, "assessment": a, "course_code": c}
            for i, t, d, pr, a, c in milestones
        ],
        "recent_grading": [
            {"graded_at": at, "assessment": t, "course_code": c, "percent": round(100 * s / mx, 1) if mx else None}
            for at, s, t, mx, c in recent
        ],
    }


# Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
def coordinator(db: Session, p: Principal) -> dict[str, Any]:
    if not (p.has("extension.coordinate") or p.has("deadline_swap.decide")) or not p.has("workload.read"):
        raise PermissionDenied()
    secs = list(db.scalars(section_ids_stmt(p, "workload.read")))
    labels = _section_labels(db, secs)
    tz_name = institution_timezone(db, p.institution_id)
    now = utcnow()
    weekly = _weekly_estimated_hours(db, secs, tz_name, weeks=8)
    peaks = sorted(weekly, key=lambda w: (-w["total_hours"], -w["major_count"]))[:3]
    upcoming = db.execute(
        select(
            Assessment.id,
            Assessment.title,
            Assessment.kind,
            Assessment.due_at,
            Assessment.weight,
            Assessment.section_id,
        )
        .where(
            Assessment.section_id.in_(secs),
            Assessment.state == "published",
            Assessment.canceled_at.is_(None),
            Assessment.due_at >= now,
            Assessment.due_at < now + timedelta(days=30),
        )
        .order_by(Assessment.due_at)
    ).all()
    aids = [r[0] for r in db.execute(select(Assessment.id).where(Assessment.section_id.in_(secs)))]
    clashes = db.execute(
        select(
            ClashRecord.detected_at,
            ClashRecord.affected_students,
            ClashRecord.assessment_a_id,
            ClashRecord.assessment_b_id,
        ).where(ClashRecord.assessment_a_id.in_(aids), ClashRecord.detected_at >= now - timedelta(days=14))
    ).all()
    uniq: dict[tuple[uuid.UUID, uuid.UUID], int] = {}
    for _at, n, a, b in clashes:
        uniq[(a, b)] = max(uniq.get((a, b), 0), n)
    titles = _pairs(
        db.execute(select(Assessment.id, Assessment.title).where(Assessment.id.in_({x for k in uniq for x in k}))).all()
    )
    # Course comparison.
    per_course: dict[str, dict[str, Any]] = {}
    stats = _submission_stats(db, aids)
    for aid, sec, est, state in db.execute(
        select(
            Assessment.id,
            Assessment.section_id,
            Assessment.estimated_effort_hours,
            Assessment.state,
        ).where(Assessment.section_id.in_(secs), Assessment.canceled_at.is_(None))
    ):
        lab = labels[sec]
        d = per_course.setdefault(
            lab["course_code"],
            {
                "course_code": lab["course_code"],
                "course_title": lab["course_title"],
                "assessments": 0,
                "estimated_hours": 0.0,
                "submitted": 0,
                "late": 0,
            },
        )
        if state != "published":
            continue
        d["assessments"] += 1
        d["estimated_hours"] = round(d["estimated_hours"] + est, 1)
        d["submitted"] += stats[aid]["submitted"]
        d["late"] += stats[aid]["late"]
    for d in per_course.values():
        d["late_rate"] = round(d["late"] / d["submitted"], 3) if d["submitted"] else None
    # Instructor workload.
    inst_rows = db.execute(
        select(User.id, User.full_name, InstructorAssignment.section_id)
        .join(InstructorAssignment, InstructorAssignment.instructor_id == User.id)
        .where(InstructorAssignment.section_id.in_(secs))
    ).all()
    by_inst: dict[uuid.UUID, dict[str, Any]] = {}
    for uid, name, sec in inst_rows:
        d = by_inst.setdefault(uid, {"instructor_id": uid, "name": name, "sections": []})
        d["sections"].append(sec)
    inst_out = []
    for d in by_inst.values():
        s_ = d.pop("sections")
        pend, _ = _pending_grading(db, s_, limit=0)
        upcoming_n = db.scalar(
            select(func.count()).where(
                Assessment.section_id.in_(s_),
                Assessment.state == "published",
                Assessment.due_at >= now,
                Assessment.due_at < now + timedelta(days=14),
            )
        )
        inst_out.append(
            {
                **d,
                "sections": len(s_),
                "students": len(_students_in(db, s_)),
                "pending_grading": pend,
                "assessments_next_14d": upcoming_n or 0,
            }
        )
    swaps = db.execute(
        select(DeadlineChangeRequest, Assessment.title, User.full_name)
        .join(Assessment, Assessment.id == DeadlineChangeRequest.assessment_id)
        .join(User, User.id == DeadlineChangeRequest.requested_by)
        .where(Assessment.section_id.in_(secs), DeadlineChangeRequest.status == "open")
        .order_by(DeadlineChangeRequest.created_at)
    ).all()
    pending_coord = (
        db.scalar(
            select(func.count())
            .select_from(ExtensionRequest)
            .join(Assessment, Assessment.id == ExtensionRequest.assessment_id)
            .where(Assessment.section_id.in_(secs), ExtensionRequest.status == "pending_coordinator")
        )
        or 0
    )
    return {
        "term": _term(db, p),
        "kpis": {
            "courses": len(per_course),
            "students": len(_students_in(db, secs)),
            "conflicts_14d": len(uniq),
            "open_swap_requests": len(swaps),
            "extensions_awaiting_you": pending_coord,
            "peak_week_hours": peaks[0]["total_hours"] if peaks else 0,
        },
        "cross_course_workload": weekly,
        "peak_weeks": peaks,
        "calendar": [
            {
                "assessment_id": i,
                "title": t,
                "kind": k,
                "due_at": d,
                "weight": float(w),
                "course_code": labels[s]["course_code"],
            }
            for i, t, k, d, w, s in upcoming
        ],
        "conflicts": [
            {"a": titles.get(a), "b": titles.get(b), "affected_students": n}
            for (a, b), n in sorted(uniq.items(), key=lambda kv: -kv[1])
        ][:10],
        "course_comparison": sorted(per_course.values(), key=lambda d: d["course_code"]),
        "instructor_workload": sorted(inst_out, key=lambda d: -d["pending_grading"]),
        "swap_requests": [
            {
                "id": r.id,
                "assessment": t,
                "requested_by": n,
                "proposed_due_at": r.proposed_due_at,
                "reason": r.reason,
                "created_at": r.created_at,
            }
            for r, t, n in swaps
        ],
    }


def _per_student_weekly_hours(db: Session, section_ids: list[uuid.UUID], tz_name: str, weeks: int = 6) -> float | None:
    """Average instructor-estimated hours per enrolled student per week:
    sum over assessments of (hours x students enrolled in its section),
    divided by distinct students and by weeks."""
    tz = zone(tz_name)
    start = datetime.combine(week_start(utcnow().astimezone(tz).date()), datetime.min.time(), tzinfo=tz)
    end = start + timedelta(weeks=weeks)
    enrolled = Counter(
        sid
        for (sid,) in db.execute(
            select(Enrollment.section_id).where(Enrollment.section_id.in_(section_ids), Enrollment.status == "active")
        )
    )
    students = len(_students_in(db, section_ids))
    if not students:
        return None
    total = 0.0
    for sec, hrs in db.execute(
        select(Assessment.section_id, Assessment.estimated_effort_hours).where(
            Assessment.section_id.in_(section_ids),
            Assessment.state == "published",
            Assessment.canceled_at.is_(None),
            Assessment.due_at >= start,
            Assessment.due_at < end,
        )
    ):
        total += hrs * enrolled.get(sec, 0)
    return round(total / students / weeks, 2)


# Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
def department_head(db: Session, p: Principal) -> dict[str, Any]:
    depts = p.scopes("analytics.read").get("department", set())
    if not depts:
        raise PermissionDenied()

    secs = list(db.scalars(section_ids_stmt(p, "analytics.read")))
    labels = _section_labels(db, secs)
    min_n = _min_n(db, p)
    tz_name = institution_timezone(db, p.institution_id)
    students = _students_in(db, secs)
    today = utcnow().astimezone(zone(tz_name)).date()
    f = Filters(date_from=today - timedelta(days=56), date_to=today + timedelta(days=1))
    rows = due_items(db, p, f)
    summary = summarize(rows, min_n)

    scores = latest_scores(db, list(students))
    course_students: dict[str, set[uuid.UUID]] = defaultdict(set)
    for sid, stu in db.execute(
        select(Enrollment.section_id, Enrollment.student_id).where(
            Enrollment.section_id.in_(secs), Enrollment.status == "active"
        )
    ):
        course_students[labels[sid]["course_code"]].add(stu)
    per: dict[str, dict[str, Any]] = {}
    for r in rows:
        d = per.setdefault(r["course_code"], {"due": 0, "missing": 0, "late": 0, "pcts": []})
        d["due"] += 1
        d["missing"] += r["status"] == "missing"
        d["late"] += r["status"] == "late"
        if r["adjusted_score"] is not None and r["max_marks"]:
            d["pcts"].append(100 * r["adjusted_score"] / r["max_marks"])
    courses = []
    register = []
    weekly = _weekly_estimated_hours(db, secs, tz_name, weeks=6)
    overloaded_weeks = sum(1 for w in weekly if w["major_count"] >= 3)
    for code, stu in sorted(course_students.items()):
        d = per.get(code, {"due": 0, "missing": 0, "late": 0, "pcts": []})
        n = len(stu)
        dist = Counter(scores[s].level for s in stu if s in scores)
        small = n < min_n
        row = {
            "course_code": code,
            "students": n,
            "suppressed": small,
            "completion_rate": None if small or not d["due"] else round(1 - d["missing"] / d["due"], 3),
            "late_rate": None if small or not d["due"] else round(d["late"] / d["due"], 3),
            "average_percent": None if small or len(d["pcts"]) < min_n else round(statistics.mean(d["pcts"]), 1),
            "risk": None
            if small
            else {"low": dist.get("low", 0), "medium": dist.get("medium", 0), "high": dist.get("high", 0)},
        }
        courses.append(row)
        if not small:
            high_share = dist.get("high", 0) / n if n else 0
            miss = d["missing"] / d["due"] if d["due"] else 0
            sev = (
                "critical"
                if high_share >= 0.2 or miss >= 0.2
                else "warning"
                if high_share >= 0.1 or miss >= 0.1
                else None
            )
            if sev:
                register.append(
                    {
                        "course_code": code,
                        "severity": sev,
                        "issue": f"{round(high_share * 100)}% high-risk students; "
                        f"{round(miss * 100)}% missed submissions",
                        "high_risk_share": round(high_share, 3),
                        "missing_rate": round(miss, 3),
                    }
                )
    score = _per_student_weekly_hours(db, secs, tz_name, weeks=6) if students else None
    risk_total = Counter(s.level for s in scores.values())
    dept_names = [d.name for d in db.scalars(select(Department).where(Department.id.in_(depts)))]
    return {
        "term": _term(db, p),
        "departments": dept_names,
        "kpis": {
            "courses": len(course_students),
            "students": len(students),
            "workload_score": score,
            "at_risk_students": risk_total.get("high", 0) if len(students) >= min_n else None,
            "on_time_rate": summary["rates"]["on_time_rate"]["value"],
            "missing_rate": summary["rates"]["missing_rate"]["value"],
            "risk_register_items": len(register),
        },
        "workload_score_definition": (
            "Average instructor-estimated hours of work due per enrolled student per week over the next 6 weeks."
        ),
        "risk_distribution": _suppress(
            {"low": risk_total.get("low", 0), "medium": risk_total.get("medium", 0), "high": risk_total.get("high", 0)},
            len(students),
            min_n,
        ),
        "courses": courses,
        "weekly_workload": weekly,
        "completion": summary,
        "risk_register": sorted(register, key=lambda r: (r["severity"] != "critical", -r["high_risk_share"])),
        "stacked_weeks": overloaded_weeks,
    }


# Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
def advisor(db: Session, p: Principal) -> dict[str, Any]:
    if not p.has("student.read_assigned"):
        raise PermissionDenied()

    ids = assigned_student_ids(db, p.id)
    scores = latest_scores(db, ids)
    users = {u.id: u for u in db.scalars(select(User).where(User.id.in_(ids)))} if ids else {}
    rows: list[dict[str, Any]] = []
    for sid in ids:
        u = users.get(sid)
        if u is None:
            continue
        sc = scores.get(sid)
        missed = len(missed_assessments(db, u, days=28))
        rows.append(
            {
                "student_id": sid,
                "name": u.full_name,
                "visibility": advisor_level(db, p, sid),
                "level": sc.level if sc else None,
                "probability_high": sc.probability_high if sc else None,
                "method": sc.method if sc else None,
                "reasons": sc.reasons if sc else [],
                "reason_summary": " · ".join(ml_mod.plain_risk_reasons(sc.reasons)) if sc else "",
                "computed_at": sc.computed_at if sc else None,
                "missed_28d": missed,
            }
        )
    order: dict[Any, int] = {"high": 0, "medium": 1, "low": 2, None: 3}
    rows.sort(key=lambda r: (order[r["level"]], -r["missed_28d"]))
    recent = my_recent(db, p, limit=10)
    today = utcnow().date()
    follow = [
        intervention_out(db, iv)
        for iv in recent
        if iv.follow_up_on and iv.follow_up_on <= today + timedelta(days=7) and iv.outcome == "pending"
    ]
    dist = Counter(r["level"] for r in rows)
    return {
        "kpis": {
            "assigned_students": len(rows),
            "high_risk": dist.get("high", 0),
            "medium_risk": dist.get("medium", 0),
            "missed_28d": sum(r["missed_28d"] for r in rows),
            "follow_ups_due": len(follow),
        },
        "risk_distribution": {
            "low": dist.get("low", 0),
            "medium": dist.get("medium", 0),
            "high": dist.get("high", 0),
            "unscored": dist.get(None, 0),
        },
        "students": rows,
        "high_risk": [r for r in rows if r["level"] == "high"],
        "interventions": [intervention_out(db, iv) for iv in recent],
        "follow_ups": follow,
        "note": "Risk levels support conversations; they don't decide grades, discipline or eligibility.",
    }


# Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
def guardian(db: Session, p: Principal) -> dict[str, Any]:
    if not p.has("guardian.read_linked"):
        raise PermissionDenied()

    out = []
    for link in db.scalars(active_guardian_links(p.id)):
        fields = guardian_fields(db, p, link.student_id)
        if fields is None:
            continue
        s = db.get(User, link.student_id)
        if s is None:
            continue
        wd = dashboard(db, s)
        item: dict[str, Any] = {"student_id": s.id, "name": s.full_name, "fields": sorted(fields)}
        if "deadlines" in fields:
            item["upcoming"] = [
                {"title": i["title"], "course_code": i["course_code"], "due_at": i["due_at"]} for i in wd["next_7_days"]
            ]
        if "workload_level" in fields:
            item["workload_level"] = wd["week"]["level"]
        if "submission_status" in fields:
            item["assignment_status"] = {
                "submitted": wd["progress"]["submitted"],
                "due": wd["progress"]["due"],
                "overdue": len(wd["overdue"]),
            }
            secs = list(
                db.scalars(
                    select(Enrollment.section_id).where(Enrollment.student_id == s.id, Enrollment.status == "active")
                )
            )
            labels = _section_labels(db, secs)
            prog = []
            for sec in secs:
                aid_rows = db.execute(
                    select(Assessment.id, Assessment.due_at).where(
                        Assessment.section_id == sec, Assessment.state == "published", Assessment.canceled_at.is_(None)
                    )
                ).all()
                done = (
                    db.scalar(
                        select(func.count()).where(
                            Submission.student_id == s.id, Submission.assessment_id.in_([a for a, _ in aid_rows])
                        )
                    )
                    or 0
                )
                prog.append(
                    {
                        "course_code": labels[sec]["course_code"],
                        "course_title": labels[sec]["course_title"],
                        "assessments": len(aid_rows),
                        "submitted": done,
                    }
                )
            item["course_progress"] = prog
        if "grades" in fields:
            g = db.execute(
                select(Assessment.title, Grade.adjusted_score, Assessment.max_marks)
                .join(Submission, Submission.id == Grade.submission_id)
                .join(Assessment, Assessment.id == Submission.assessment_id)
                .where(Submission.student_id == s.id)
                .order_by(Grade.graded_at.desc())
                .limit(10)
            ).all()
            item["grades"] = [{"title": t, "percent": round(100 * sc / mx, 1) if mx else None} for t, sc, mx in g]
        out.append(item)
    notes = db.scalars(
        select(Notification).where(Notification.user_id == p.id).order_by(Notification.created_at.desc()).limit(8)
    )
    return {
        "students": out,
        "notifications": [
            {"id": n.id, "title": n.title, "created_at": n.created_at, "read": n.read_at is not None} for n in notes
        ],
        "privacy_note": "You see only what the student and the institution have authorized. Study logs and risk "
        "information are never shared with guardians.",
    }


# Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
def registrar(db: Session, p: Principal) -> dict[str, Any]:
    if not p.has("exam.read"):
        raise PermissionDenied()

    t = current_term(db, p.institution_id)
    ov = exams_overview(db, p, t) if t else None
    now = utcnow()
    terms = db.scalars(select(Term).where(Term.institution_id == p.institution_id).order_by(Term.start_date.desc()))
    holidays = db.scalars(
        select(Holiday)
        .where(Holiday.institution_id == p.institution_id, Holiday.day >= now.date())
        .order_by(Holiday.day)
        .limit(10)
    )
    upcoming = [e for e in (ov["exams"] if ov else []) if e["starts_at"] and e["starts_at"] >= now][:10]
    return {
        "term": _term(db, p),
        "kpis": {
            "exams": len(ov["exams"]) if ov else 0,
            "scheduled": ov["scheduled"] if ov else 0,
            "unscheduled": ov["unscheduled"] if ov else 0,
            "overlap_clashes": ov["overlap_clashes"] if ov else 0,
            "same_day_clashes": ov["same_day_clashes"] if ov else 0,
            "timetable_published": bool(ov and ov["published_at"]),
        },
        "exam_overview": ov,
        "upcoming_exams": upcoming,
        "terms": [
            {
                "id": x.id,
                "code": x.code,
                "name": x.name,
                "start_date": x.start_date,
                "end_date": x.end_date,
                "status": x.status,
                "timetable_published_at": x.timetable_published_at,
            }
            for x in terms
        ],
        "holidays": [{"id": h.id, "day": h.day, "name": h.name} for h in holidays],
    }


# Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
def admin(db: Session, p: Principal) -> dict[str, Any]:
    if not (p.has("config.manage") or p.has("user.manage")):
        raise PermissionDenied()

    now = utcnow()
    day = now - timedelta(days=1)
    inst = p.institution_id
    users_by_status = _pairs(
        db.execute(select(User.status, func.count()).where(User.institution_id == inst).group_by(User.status)).all()
    )
    by_role = _pairs(db.execute(users_per_role(inst)).all())
    sessions = (
        db.scalar(
            select(func.count())
            .select_from(AuthSession)
            .join(User, User.id == AuthSession.user_id)
            .where(User.institution_id == inst, AuthSession.revoked_at.is_(None), AuthSession.expires_at > now)
        )
        or 0
    )
    failed_logins = (
        db.scalar(
            select(func.count()).where(
                AuditEvent.action == "auth.login_failed",
                AuditEvent.at >= day,
                or_(AuditEvent.institution_id == inst, AuditEvent.institution_id.is_(None)),
            )
        )
        or 0
    )
    jobs = _pairs(
        db.execute(select(JobRun.status, func.count()).where(JobRun.started_at >= day).group_by(JobRun.status)).all()
    )
    deliveries = _pairs(
        db.execute(
            select(NotificationDelivery.status, func.count())
            .where(NotificationDelivery.created_at >= day)
            .group_by(NotificationDelivery.status)
        ).all()
    )
    security = db.scalars(
        select(AuditEvent)
        .where(
            AuditEvent.category.in_(("security", "access", "config")),
            or_(AuditEvent.institution_id == inst, AuditEvent.institution_id.is_(None)),
        )
        .order_by(AuditEvent.at.desc())
        .limit(10)
    )
    counts = {
        "departments": db.scalar(select(func.count()).where(Department.institution_id == inst)) or 0,
        "courses": db.scalar(select(func.count()).where(Course.institution_id == inst)) or 0,
        "sections": db.scalar(
            select(func.count())
            .select_from(Section)
            .join(Course, Course.id == Section.course_id)
            .where(Course.institution_id == inst)
        )
        or 0,
    }
    ml = monitoring(db) if p.has("ml.read") else []
    return {
        "kpis": {
            "users": sum(users_by_status.values()),
            "active_users": users_by_status.get("active", 0),
            "active_sessions": sessions,
            "failed_logins_24h": failed_logins,
            "failed_jobs_24h": jobs.get("failed", 0),
            "failed_deliveries_24h": deliveries.get("failed", 0),
            **counts,
        },
        "users_by_role": by_role,
        "users_by_status": users_by_status,
        "jobs_24h": jobs,
        "deliveries_24h": deliveries,
        "workload_thresholds": get_setting(db, inst, "workload.thresholds"),
        "ml_models": [
            {
                "task": m["task"],
                "active_version": m["active"]["version"] if m["active"] else None,
                "algorithm": m["active"]["algorithm"] if m["active"] else None,
                "data_label": m["active"]["data_label"] if m["active"] else None,
                "drift": (m["drift"] or {}).get("status"),
                "predictions_7d": m["predictions_7d"],
                "fallback_share_7d": m["fallback_share_7d"],
                "candidates": m["candidates"],
            }
            for m in ml
        ],
        "recent_security_events": [
            {"at": e.at, "action": e.action, "category": e.category, "summary": e.summary} for e in security
        ],
    }


# Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
def support(db: Session, p: Principal) -> dict[str, Any]:
    if not p.has("support.read"):
        raise PermissionDenied()

    st = stats(db, p)
    tickets = db.scalars(
        select(SupportTicket)
        .where(
            SupportTicket.institution_id == p.institution_id,
            SupportTicket.status.in_(("open", "in_progress", "waiting")),
        )
        .order_by(SupportTicket.updated_at.desc())
        .limit(10)
    )
    disputes = (
        db.scalar(
            select(func.count())
            .select_from(ExtensionRequest)
            .join(User, User.id == ExtensionRequest.student_id)
            .where(User.institution_id == p.institution_id, ExtensionRequest.disputed.is_(True))
        )
        or 0
    )
    audit_rows = db.scalars(
        select(AuditEvent)
        .where(
            AuditEvent.category.in_(("security", "access", "academic")),
            or_(AuditEvent.institution_id == p.institution_id, AuditEvent.institution_id.is_(None)),
        )
        .order_by(AuditEvent.at.desc())
        .limit(10)
    )
    return {
        "kpis": {**{k: v for k, v in st.items() if k != "by_category"}, "extension_disputes": disputes},
        "by_category": st["by_category"],
        "open_tickets": [
            {
                "id": t.id,
                "subject": t.subject,
                "status": t.status,
                "priority": t.priority,
                "category": t.category,
                "updated_at": t.updated_at,
                "assignee_id": t.assignee_id,
            }
            for t in tickets
        ],
        "recent_audit": [{"at": e.at, "action": e.action, "summary": e.summary} for e in audit_rows],
    }


BUILDERS = {
    "student": student,
    "instructor": instructor,
    "teaching_assistant": ta,
    "coordinator": coordinator,
    "department_head": department_head,
    "advisor": advisor,
    "parent": guardian,
    "registrar": registrar,
    "admin": admin,
    "support": support,
}


def available(p: Principal) -> list[str]:
    """Dashboards this principal may open, by the role keys they hold."""
    keys = {g.role_key for g in p.grants}
    if "superadmin" in keys:  # super administrators get the administrator views
        keys.add("admin")
    return [k for k in BUILDERS if k in keys]


def stats(db: Session, p: Principal) -> dict[str, Any]:
    if not is_agent(p):
        raise PermissionDenied()
    base = select(SupportTicket).where(SupportTicket.institution_id == p.institution_id)
    rows = list(db.scalars(base))
    since = utcnow() - timedelta(days=7)
    by_cat: dict[str, int] = {}
    for t in rows:
        if t.status in OPEN:
            by_cat[t.category] = by_cat.get(t.category, 0) + 1
    durations = [
        (t.resolved_at - t.created_at).total_seconds() / 3600
        for t in rows
        if t.resolved_at is not None and t.resolved_at >= utcnow() - timedelta(days=30)
    ]
    return {
        "open": sum(1 for t in rows if t.status == "open"),
        "in_progress": sum(1 for t in rows if t.status == "in_progress"),
        "waiting": sum(1 for t in rows if t.status == "waiting"),
        "resolved_7d": sum(1 for t in rows if t.resolved_at is not None and t.resolved_at >= since),
        "unassigned": sum(1 for t in rows if t.status in OPEN and t.assignee_id is None),
        "by_category": by_cat,
        "median_resolution_hours": round(statistics.median(durations), 1) if durations else None,
    }


def ui_recent_activity(db: Session, p: Principal) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for sub, a, code in db.execute(
        join_section_course(
            select(Submission, Assessment, Course.code).join(Assessment, Assessment.id == Submission.assessment_id)
        )
        .where(Submission.student_id == p.id)
        .order_by(Submission.submitted_at.desc())
        .limit(10)
    ).all():
        items.append(
            {
                "id": f"s-{sub.id}",
                "type": "submission",
                "title": f"Submitted {a.title}",
                "course": code,
                "at": _iso(sub.submitted_at),
            }
        )
        if sub.grade is not None:
            items.append(
                {
                    "id": f"g-{sub.id}",
                    "type": "grade",
                    "title": f"Graded: {a.title}",
                    "course": code,
                    "at": _iso(sub.grade.graded_at),
                }
            )
    now = utcnow()
    for x in visible_announcements(db, p)[:5]:
        o = _announcement_out(db, x, now)
        items.append(
            {
                "id": f"n-{x.id}",
                "type": "announcement",
                "title": x.title,
                "course": o["courseCode"] or "",
                "at": o["at"],
            }
        )
    items.sort(key=lambda i: i["at"] or "", reverse=True)
    return items[:12]


# Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
def ui_admin_overview(db: Session, p: Principal) -> dict[str, Any]:
    p.require("user.manage")
    tz = zone(p.user.timezone)
    today = utcnow().astimezone(tz).date()
    growth = []
    for y, m, _start, end in _last_six_months(today, tz):
        n = db.scalar(select(func.count()).where(User.institution_id == p.institution_id, User.created_at < end)) or 0
        growth.append({"month": f"{datetime(y, m, 1):%b}", "users": n})
    colors = [
        "#6366f1",
        "#0ea5e9",
        "#10b981",
        "#f59e0b",
        "#ef4444",
        "#8b5cf6",
        "#14b8a6",
        "#ec4899",
        "#64748b",
        "#84cc16",
        "#a855f7",
    ]
    dist = db.execute(users_per_role(p.institution_id)).all()
    jobs = db.execute(
        select(JobRun.job_name, func.max(JobRun.finished_at))
        .where(JobRun.status == "succeeded")
        .group_by(JobRun.job_name)
    ).all()
    active = (
        db.scalar(
            select(func.count()).where(
                User.institution_id == p.institution_id, User.last_active_at >= utcnow() - timedelta(minutes=15)
            )
        )
        or 0
    )
    return {
        "userGrowth": growth,
        "roleDistribution": [
            {"name": ROLE_LABELS.get(k, k), "value": n, "color": colors[i % len(colors)]}
            for i, (k, n) in enumerate(sorted(dist))
        ],
        "activeNow": active,
        "totalUsers": growth[-1]["users"] if growth else 0,
        "openTickets": db.scalar(
            select(func.count()).where(
                SupportTicket.institution_id == p.institution_id,
                SupportTicket.status.in_(("open", "in_progress", "waiting")),
            )
        )
        or 0,
        "jobs": [{"job": j, "lastFinishedAt": _iso(t)} for j, t in jobs],
        "notificationTemplates": [
            {"kind": t["kind"], "title": t["title"], "body": t["body"]}
            for t in (_template_out(k, template_overrides(db, p.institution_id)) for k in TEMPLATES["en"])
        ],
    }
