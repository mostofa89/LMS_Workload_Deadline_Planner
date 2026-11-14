"""Exam timetable (F27)."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.controllers import ml as ml_mod
from app.controllers import workload_math
from app.controllers.controllers import notify, record
from app.controllers.formatting import (
    _iso,
)
from app.controllers.permissions import (
    Principal,
)
from app.controllers.queries import (
    _current_term_or_404,
    _exams_tz,
    _students_in,
    join_section_course,
)
from app.models.models import (
    Assessment,
    Course,
    Enrollment,
    ExamSession,
    Section,
    Term,
    User,
)
from app.utils import (
    AppError,
    NotFound,
    PermissionDenied,
    ValidationFailed,
    utcnow,
    zone,
)


# Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]
# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
# Exam scheduling business logic (registrar).
#
# Exam clash rule (documented in-product):
#     Two scheduled sessions clash when at least one actively enrolled student
#     sits both. Severity `overlap`: their time ranges intersect (a student
#     cannot attend both - must be resolved before publication unless the
#     registrar explicitly confirms). Severity `same_day`: same local calendar
#     day in the institution time zone (a warning).
def _exam_rows(db: Session, term: Term) -> list[dict[str, Any]]:
    rows = db.execute(
        join_section_course(select(Assessment, Course.code, Section.code, ExamSession))
        .outerjoin(ExamSession, ExamSession.assessment_id == Assessment.id)
        .where(
            Course.term_id == term.id,
            Assessment.kind == "exam",
            Assessment.canceled_at.is_(None),
            Assessment.state != "canceled",
        )
        .order_by(Assessment.due_at)
    ).all()
    section_ids = {a.section_id for a, *_ in rows}
    members: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    if section_ids:
        for sid, stu in db.execute(
            select(Enrollment.section_id, Enrollment.student_id).where(
                Enrollment.section_id.in_(section_ids), Enrollment.status == "active"
            )
        ):
            members[sid].add(stu)
    out = []
    for a, ccode, scode, sess in rows:
        out.append(
            {
                "assessment": a,
                "course_code": ccode,
                "section_code": scode,
                "session": sess,
                "students": members[a.section_id],
            }
        )
    return out


# Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]
def exams_find_clashes(rows: list[dict[str, Any]], tz_name: str) -> list[dict[str, Any]]:
    tz = zone(tz_name)
    sched = [r for r in rows if r["session"] is not None]
    out = []
    for i in range(len(sched)):
        for j in range(i + 1, len(sched)):
            a, b = sched[i], sched[j]
            shared = a["students"] & b["students"]
            if not shared:
                continue
            sa, sb = a["session"], b["session"]
            ea = sa.starts_at + timedelta(minutes=sa.duration_minutes)
            eb = sb.starts_at + timedelta(minutes=sb.duration_minutes)
            if sa.starts_at < eb and sb.starts_at < ea:
                sev = "overlap"
            elif sa.starts_at.astimezone(tz).date() == sb.starts_at.astimezone(tz).date():
                sev = "same_day"
            else:
                continue
            out.append(
                {
                    "severity": sev,
                    "a_assessment_id": a["assessment"].id,
                    "a_title": a["assessment"].title,
                    "a_course": a["course_code"],
                    "b_assessment_id": b["assessment"].id,
                    "b_title": b["assessment"].title,
                    "b_course": b["course_code"],
                    "shared_students": len(shared),
                    "a_starts_at": sa.starts_at,
                    "b_starts_at": sb.starts_at,
                }
            )
    out.sort(key=lambda c: (c["severity"] != "overlap", -c["shared_students"]))
    return out


# Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]
def exams_overview(db: Session, p: Principal, term: Term) -> dict[str, Any]:
    if not p.has("exam.read"):
        raise PermissionDenied()
    tz_name = _exams_tz(db, term.institution_id)
    rows = _exam_rows(db, term)
    clashes = exams_find_clashes(rows, tz_name)
    per: dict[uuid.UUID, int] = defaultdict(int)
    for c in clashes:
        per[c["a_assessment_id"]] += 1
        per[c["b_assessment_id"]] += 1
    exams = []
    for r in rows:
        a, s = r["assessment"], r["session"]
        exams.append(
            {
                "assessment_id": a.id,
                "title": a.title,
                "course_code": r["course_code"],
                "section_code": r["section_code"],
                "students": len(r["students"]),
                "due_at": a.due_at,
                "session_id": s.id if s else None,
                "starts_at": s.starts_at if s else None,
                "ends_at": s.starts_at + timedelta(minutes=s.duration_minutes) if s else None,
                "room": s.room if s else None,
                "clash_count": per.get(a.id, 0),
            }
        )
    return {
        "term_id": term.id,
        "term_name": term.name,
        "timezone": tz_name,
        "published_at": term.timetable_published_at,
        "exams": exams,
        "scheduled": sum(1 for e in exams if e["session_id"]),
        "unscheduled": sum(1 for e in exams if not e["session_id"]),
        "clashes": clashes,
        "overlap_clashes": sum(1 for c in clashes if c["severity"] == "overlap"),
        "same_day_clashes": sum(1 for c in clashes if c["severity"] == "same_day"),
    }


def _exam_assessment(db: Session, p: Principal, assessment_id: uuid.UUID) -> tuple[Assessment, Term]:
    a = db.get(Assessment, assessment_id)
    if a is None or a.institution_id != p.institution_id:
        raise NotFound()
    if a.kind != "exam":
        raise ValidationFailed("Only exam-type assessments can be scheduled as exam sessions.", code="NOT_AN_EXAM")
    term = db.scalar(
        select(Term)
        .join(Course, Course.term_id == Term.id)
        .join(Section, Section.course_id == Course.id)
        .where(Section.id == a.section_id)
    )
    assert term is not None
    if term.status == "archived":
        raise AppError("This term is archived and read-only.", code="TERM_ARCHIVED", status_code=409)
    return a, term


def schedule(
    db: Session, p: Principal, assessment_id: uuid.UUID, starts_at: datetime, duration: int, room: str
) -> ExamSession:
    p.require("exam.manage")
    a, term = _exam_assessment(db, p, assessment_id)
    tz = zone(_exams_tz(db, term.institution_id))
    local = starts_at.astimezone(tz).date()
    if not (term.start_date <= local <= term.end_date):
        raise ValidationFailed("The exam must be inside the term dates.", code="OUTSIDE_TERM")
    sess = db.scalar(select(ExamSession).where(ExamSession.assessment_id == a.id).with_for_update())
    before = sess.starts_at.isoformat() if sess else None
    if sess is None:
        sess = ExamSession(assessment_id=a.id, term_id=term.id)
        db.add(sess)
    sess.starts_at, sess.duration_minutes, sess.room, sess.scheduled_by = starts_at, duration, room.strip(), p.id
    db.flush()
    record(
        db,
        "academic.exam_scheduled",
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="assessment",
        target_id=a.id,
        ip=p.ip,
        summary=f"Exam session scheduled for '{a.title}'",
        meta={"before": before, "after": starts_at.isoformat(), "room": room},
    )
    return sess


def unschedule(db: Session, p: Principal, assessment_id: uuid.UUID) -> None:
    p.require("exam.manage")
    a, _ = _exam_assessment(db, p, assessment_id)
    sess = db.scalar(select(ExamSession).where(ExamSession.assessment_id == a.id))
    if sess is None:
        raise NotFound()
    db.delete(sess)
    record(
        db,
        "academic.exam_unscheduled",
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="assessment",
        target_id=a.id,
        ip=p.ip,
        summary=f"Exam session removed for '{a.title}'",
    )


# Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]
def exams_publish(db: Session, p: Principal, term: Term, confirm_clashes: bool) -> tuple[datetime, int]:
    p.require("exam.manage")
    db.refresh(term, with_for_update=True)
    data = exams_overview(db, p, term)
    if data["scheduled"] == 0:
        raise ValidationFailed("Schedule at least one exam before publishing.", code="NOTHING_TO_PUBLISH")
    if data["overlap_clashes"] and not confirm_clashes:
        raise AppError(
            f"{data['overlap_clashes']} exam clashes overlap in time for shared students. Resolve them or confirm.",
            code="EXAM_CLASHES",
            status_code=409,
            details={"overlap_clashes": data["overlap_clashes"]},
        )
    now = utcnow()
    term.timetable_published_at, term.timetable_published_by = now, p.id
    rows = _exam_rows(db, term)
    students = set().union(*(r["students"] for r in rows if r["session"] is not None))
    for sid in students:
        u = db.get(User, sid)
        if u is not None:
            notify(
                db,
                u,
                "exam_timetable_published",
                {"term": term.name},
                data={"term_id": str(term.id)},
                idempotency_key=f"exam-tt:{term.id}:{now.isoformat()}:{sid}",
            )
    record(
        db,
        "academic.exam_timetable_published",
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="term",
        target_id=term.id,
        ip=p.ip,
        summary=f"Exam timetable published for {term.code}",
        meta={"overlap_clashes": data["overlap_clashes"], "students": len(students)},
    )
    return now, len(students)


def student_exam_sessions(db: Session, student_id: uuid.UUID) -> list[dict[str, Any]]:
    """Published exam sessions for a student's active sections."""
    rows = db.execute(
        join_section_course(
            select(ExamSession, Assessment.title, Course.code).join(
                Assessment, Assessment.id == ExamSession.assessment_id
            )
        )
        .join(Term, Term.id == ExamSession.term_id)
        .join(Enrollment, (Enrollment.section_id == Section.id) & (Enrollment.status == "active"))
        .where(Enrollment.student_id == student_id, Term.timetable_published_at.is_not(None))
        .order_by(ExamSession.starts_at)
    ).all()
    return [
        {
            "assessment_id": s.assessment_id,
            "title": t,
            "course_code": c,
            "starts_at": s.starts_at,
            "ends_at": s.starts_at + timedelta(minutes=s.duration_minutes),
            "room": s.room,
        }
        for s, t, c in rows
    ]


# Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]
def _exam_calendar(db: Session, institution_id: uuid.UUID, tz: ZoneInfo, lo: date, hi: date) -> list[dict[str, Any]]:
    """Exams (scheduled session time, else due date) between lo and hi with their students."""

    rows = db.execute(
        join_section_course(
            select(Assessment, ExamSession.starts_at).outerjoin(ExamSession, ExamSession.assessment_id == Assessment.id)
        ).where(
            Course.institution_id == institution_id,
            Assessment.kind == "exam",
            Assessment.state != "canceled",
            Assessment.canceled_at.is_(None),
        )
    ).all()
    out = []
    for a, starts in rows:
        d = (starts or a.due_at).astimezone(tz).date()
        if lo <= d <= hi:
            out.append({"a": a, "day": d, "students": _students_in(db, [a.section_id])})
    return out


# Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]
def exam_slot_features(
    exam: dict[str, Any], day: date, calendar: list[dict[str, Any]], term_end: date | None, hours: float
) -> dict[str, Any]:
    st = exam["students"]
    n = len(st) or 1
    others = [e for e in calendar if e["a"].id != exam["a"].id and e["students"] & st]
    same = set().union(*[e["students"] & st for e in others if e["day"] == day]) if others else set()
    adj = set().union(*[e["students"] & st for e in others if abs((e["day"] - day).days) == 1]) if others else set()
    ws = workload_math.week_start(day)
    week_count = sum(len(e["students"] & st) for e in others if workload_math.week_start(e["day"]) == ws)
    return {
        "same_day_overlap": len(same) / n,
        "adjacent_day_overlap": len(adj) / n,
        "week_exams": 1 + week_count / n,
        "week_hours": hours,
        "days_to_term_end": float((term_end - day).days) if term_end else float("nan"),
        "weekday": ml_mod.WEEKDAYS[day.weekday()],
    }


# Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]
def exam_slot_rule(f: dict[str, Any]) -> float:
    return float(ml_mod.exam_slot_rule(pd.DataFrame([f]))[0])


# Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]
def ui_exams(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require("exam.read")
    term = _current_term_or_404(db, p)
    tzname = _exams_tz(db, p.institution_id)
    tz = zone(tzname)
    rows = _exam_rows(db, term)
    clash_with: dict[uuid.UUID, str] = {}
    for c in exams_find_clashes(rows, tzname):
        clash_with.setdefault(c["a_assessment_id"], c["b_course"])
        clash_with.setdefault(c["b_assessment_id"], c["a_course"])
    out = []
    for r in rows:
        a, s = r["assessment"], r["session"]
        sec = db.get(Section, a.section_id)
        start = (s.starts_at if s else a.due_at).astimezone(tz)
        names = [
            u.full_name
            for u in db.scalars(
                select(User).where(User.id.in_([uuid.UUID(i) for i in (s.invigilator_ids if s else [])]))
            )
        ]
        if s is None:
            status = "draft"
        elif a.id in clash_with:
            status = "clash"
        else:
            status = "published" if term.timetable_published_at else "scheduled"
        out.append(
            {
                "id": str(a.id),
                "assessmentId": str(a.id),
                "courseCode": r["course_code"],
                "courseName": sec.course.title if sec else "",
                "title": a.title,
                "date": start.date().isoformat(),
                "startTime": f"{start:%H:%M}",
                "durationMinutes": s.duration_minutes if s else 120,
                "room": s.room if s else "",
                "seats": (s.seats if s and s.seats else len(r["students"])),
                "enrolled": len(r["students"]),
                "invigilators": names,
                "status": status,
                "clashWith": clash_with.get(a.id),
                "term": term.name,
            }
        )
    return out


def ui_schedule_exam(db: Session, p: Principal, body: dict[str, Any]) -> dict[str, Any]:
    p.require("exam.manage")
    term = _current_term_or_404(db, p)
    tz = zone(_exams_tz(db, p.institution_id))
    if body.get("assessmentId"):
        aid = uuid.UUID(str(body["assessmentId"]))
    else:
        aid = next(
            (
                r["assessment"].id
                for r in _exam_rows(db, term)
                if r["course_code"] == body.get("courseCode") and r["session"] is None
            ),
            None,
        )
        if aid is None:
            raise ValidationFailed(
                "That course has no unscheduled exam. Ask the instructor to create one first.",
                code="NO_EXAM_ASSESSMENT",
            )
    try:
        starts = datetime.combine(date.fromisoformat(body["date"]), time.fromisoformat(body["startTime"]), tzinfo=tz)
    except (KeyError, ValueError) as exc:
        raise ValidationFailed("Give a valid date and start time.") from exc
    s = schedule(db, p, aid, starts, int(body.get("durationMinutes") or 120), str(body.get("room") or "").strip())
    staff: list[str] = []
    for name in body.get("invigilators") or []:
        u = db.scalar(
            select(User).where(
                User.institution_id == p.institution_id, func.lower(User.full_name) == str(name).strip().lower()
            )
        )
        if u is None:
            raise ValidationFailed(f"No staff member called {name!r}.", code="UNKNOWN_INVIGILATOR")
        staff.append(str(u.id))
    s.invigilator_ids = staff
    s.seats = int(body["seats"]) if body.get("seats") else None
    db.commit()
    return next(x for x in ui_exams(db, p) if x["id"] == str(aid))


def ui_publish_exams(db: Session, p: Principal, confirm: bool) -> dict[str, Any]:
    at, n = exams_publish(db, p, _current_term_or_404(db, p), confirm)
    db.commit()
    return {"ok": True, "publishedAt": _iso(at), "notified": n}
