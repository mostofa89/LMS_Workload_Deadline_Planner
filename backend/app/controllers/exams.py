"""The exam timetable of the current term (feature 27)."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.controllers.course_access import Principal
from app.controllers.course_queries import audit, current_term
from app.controllers.exceptions import AppError, Conflict, NotFound, ValidationFailed
from app.controllers.formatting import iso, zone
from app.controllers.queries import institution_timezone, join_section_course, load_users, user_names
from app.controllers.reminders import notify_many
from app.database import utcnow
from app.models import Assessment, Course, Enrollment, ExamSession, Term, User


def _current_term_or_404(db: Session, p: Principal) -> Term:
    term = current_term(db, p.institution_id)
    if term is None:
        raise NotFound("There's no current term. Create one first.")
    return term


def _exam_rows(db: Session, term: Term) -> list[dict[str, Any]]:
    """Exam-type assessments of the term with their session (if scheduled) and enrolled students."""
    rows = db.execute(
        join_section_course(select(Assessment, Course.code, Course.title, ExamSession))
        .outerjoin(ExamSession, ExamSession.assessment_id == Assessment.id)
        .where(Course.term_id == term.id, Assessment.kind == "exam", Assessment.canceled_at.is_(None))
        .order_by(Assessment.due_at)
    ).all()
    members: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    if rows:
        for sid, student in db.execute(
            select(Enrollment.section_id, Enrollment.student_id).where(
                Enrollment.section_id.in_({a.section_id for a, *_ in rows}), Enrollment.status == "active"
            )
        ):
            members[sid].add(student)
    return [
        {
            "assessment": a,
            "course_code": code,
            "course_title": title,
            "session": session,
            "students": members[a.section_id],
        }
        for a, code, title, session in rows
    ]


def _exam_clashes(rows: list[dict[str, Any]], tz_name: str) -> list[dict[str, Any]]:
    """Pairs of scheduled exams sharing students that overlap in time (or fall on the same local day)."""
    tz = zone(tz_name)
    scheduled = [r for r in rows if r["session"] is not None]
    out = []
    for i, a in enumerate(scheduled):
        for b in scheduled[i + 1 :]:
            shared = a["students"] & b["students"]
            if not shared:
                continue
            sa, sb = a["session"], b["session"]
            overlap = sa.starts_at < sb.starts_at + timedelta(
                minutes=sb.duration_minutes
            ) and sb.starts_at < sa.starts_at + timedelta(minutes=sa.duration_minutes)
            if overlap or sa.starts_at.astimezone(tz).date() == sb.starts_at.astimezone(tz).date():
                out.append({"severity": "overlap" if overlap else "same_day", "a": a, "b": b, "shared": len(shared)})
    return out


def exams(db: Session, p: Principal) -> list[dict[str, Any]]:
    """The current term's exam timetable, with clashes marked."""
    p.require("exam.read")
    term = _current_term_or_404(db, p)
    tz_name = institution_timezone(db, p.institution_id)
    tz = zone(tz_name)
    rows = _exam_rows(db, term)
    clash_with: dict[uuid.UUID, str] = {}
    for clash in _exam_clashes(rows, tz_name):
        clash_with.setdefault(clash["a"]["assessment"].id, clash["b"]["course_code"])
        clash_with.setdefault(clash["b"]["assessment"].id, clash["a"]["course_code"])
    invigilators = user_names(db, {uuid.UUID(i) for r in rows if r["session"] for i in r["session"].invigilator_ids})
    out = []
    for r in rows:
        a, session = r["assessment"], r["session"]
        start = (session.starts_at if session else a.due_at).astimezone(tz)
        status = (
            "draft"
            if session is None
            else "clash"
            if a.id in clash_with
            else "published"
            if term.timetable_published_at
            else "scheduled"
        )
        out.append(
            {
                "id": str(a.id),
                "assessmentId": str(a.id),
                "courseCode": r["course_code"],
                "courseName": r["course_title"],
                "title": a.title,
                "date": start.date().isoformat(),
                "startTime": f"{start:%H:%M}",
                "durationMinutes": session.duration_minutes if session else 120,
                "room": session.room if session else "",
                "seats": (session.seats if session and session.seats else len(r["students"])),
                "enrolled": len(r["students"]),
                "invigilators": [
                    invigilators[uuid.UUID(i)]
                    for i in (session.invigilator_ids if session else [])
                    if uuid.UUID(i) in invigilators
                ],
                "status": status,
                "clashWith": clash_with.get(a.id),
                "term": term.name,
            }
        )
    return out


def schedule_exam(db: Session, p: Principal, fields: dict[str, Any]) -> dict[str, Any]:
    """Schedule (or move) an exam sitting inside the term; invigilators are given by name."""
    p.require("exam.manage")
    term = _current_term_or_404(db, p)
    if term.status == "archived":
        raise Conflict("This term is archived and read-only.", code="TERM_ARCHIVED")
    rows = _exam_rows(db, term)
    if fields["assessment_id"]:
        row = next((r for r in rows if r["assessment"].id == fields["assessment_id"]), None)
    else:
        row = next((r for r in rows if r["course_code"] == fields["course_code"] and r["session"] is None), None)
    if row is None:
        raise ValidationFailed(
            "That course has no unscheduled exam this term. Ask the instructor to create one first.",
            code="NO_EXAM_ASSESSMENT",
        )
    tz = zone(institution_timezone(db, p.institution_id))
    try:
        starts = datetime.combine(
            date.fromisoformat(fields["date"]), time.fromisoformat(fields["start_time"]), tzinfo=tz
        )
    except ValueError as exc:
        raise ValidationFailed("Give a valid date and start time.") from exc
    if not term.start_date <= starts.date() <= term.end_date:
        raise ValidationFailed("The exam must be inside the term dates.", code="OUTSIDE_TERM")
    staff = []
    for name in fields["invigilators"]:
        person = db.scalar(
            select(User).where(
                User.institution_id == p.institution_id, func.lower(User.full_name) == name.strip().lower()
            )
        )
        if person is None:
            raise ValidationFailed(f"No staff member called {name!r}.", code="UNKNOWN_INVIGILATOR")
        staff.append(str(person.id))
    a = row["assessment"]
    session = db.scalar(select(ExamSession).where(ExamSession.assessment_id == a.id).with_for_update())
    before = session.starts_at.isoformat() if session else None
    if session is None:
        session = ExamSession(assessment_id=a.id, term_id=term.id)
        db.add(session)
    session.starts_at, session.duration_minutes, session.room = (
        starts,
        fields["duration_minutes"],
        fields["room"].strip(),
    )
    session.seats, session.invigilator_ids, session.scheduled_by = fields["seats"], staff, p.id
    db.flush()
    audit(
        db,
        p,
        "academic.exam_scheduled",
        "academic",
        f"Exam session scheduled for '{a.title}'",
        target_type="assessment",
        target_id=a.id,
        meta={"before": before, "after": starts.isoformat(), "room": session.room},
    )
    return next(x for x in exams(db, p) if x["id"] == str(a.id))


def publish_exam_timetable(db: Session, p: Principal, confirm: bool) -> dict[str, Any]:
    """Publish the term's timetable and notify every student with a scheduled exam. Overlapping clashes must be
    acknowledged (`confirm`)."""
    p.require("exam.manage")
    term = db.scalar(select(Term).where(Term.id == _current_term_or_404(db, p).id).with_for_update())
    assert term is not None
    rows = _exam_rows(db, term)
    if not any(r["session"] for r in rows):
        raise ValidationFailed("Schedule at least one exam before publishing.", code="NOTHING_TO_PUBLISH")
    overlaps = sum(
        1 for c in _exam_clashes(rows, institution_timezone(db, p.institution_id)) if c["severity"] == "overlap"
    )
    if overlaps and not confirm:
        raise AppError(
            f"{overlaps} exam clashes overlap in time for shared students. Resolve them or confirm.",
            code="EXAM_CLASHES",
            status_code=409,
            details={"overlap_clashes": overlaps},
        )
    now = utcnow()
    term.timetable_published_at, term.timetable_published_by = now, p.id
    students = load_users(db, set().union(*(r["students"] for r in rows if r["session"])))
    notified = notify_many(
        db,
        list(students.values()),
        "exam_timetable_published",
        {"term": term.name},
        f"exam-tt:{term.id}:{now.isoformat()}",
        data={"term_id": str(term.id)},
    )
    audit(
        db,
        p,
        "academic.exam_timetable_published",
        "academic",
        f"Exam timetable published for {term.code}",
        target_type="term",
        target_id=term.id,
        meta={"overlap_clashes": overlaps, "students": len(students)},
    )
    return {"ok": True, "publishedAt": iso(now), "notified": notified}
