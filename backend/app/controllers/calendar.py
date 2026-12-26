"""F06 deadline calendar. Both HTTP representations share the same visibility checks."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import and_, literal, or_, select
from sqlalchemy.orm import Session, selectinload

from app.controllers.course_access import (
    Principal,
    enrolled_section_ids_stmt,
    readable_section_ids_stmt,
)
from app.database import utcnow
from app.models import (
    Assessment,
    Course,
    DueDateOverride,
    ExamSession,
    GuardianLink,
    Institution,
    Section,
    StudyBlock,
    Submission,
    User,
)

UI_KIND = {"lab": "assignment", "project": "project_milestone"}


def _ics_fold(line: str) -> str:
    """Fold at 75 UTF-8 bytes, including the continuation space."""
    chunks = []
    offset = size = 0
    for index, char in enumerate(line):
        width = len(char.encode("utf-8"))
        if size + width > 75:
            chunks.append(line[offset:index])
            offset = index
            size = 1
        size += width
    chunks.append(line[offset:])
    return "\r\n ".join(chunks)


def event_status(due: datetime, done: bool, now: datetime) -> str:
    if done:
        return "submitted"
    if due < now:
        return "overdue"
    return "due_soon" if due - now <= timedelta(hours=72) else "upcoming"


def _ics_escape(text: str) -> str:
    return (
        text.replace("\r\n", "\n")
        .replace("\r", "\n")
        .replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\n", "\\n")
    )


def _ics_time(d: datetime) -> str:
    return d.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def build_ics(events: list[dict[str, Any]]) -> str:
    """iCalendar text for events with uid, title, description, start, end."""
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//WorkloadHub//Deadlines//EN", "CALSCALE:GREGORIAN"]
    stamp = _ics_time(utcnow())
    for ev in events:
        lines += [
            "BEGIN:VEVENT",
            f"UID:{ev['uid']}",
            f"DTSTAMP:{stamp}",
            f"DTSTART:{_ics_time(ev['start'])}",
            f"DTEND:{_ics_time(ev['end'])}",
            f"SUMMARY:{_ics_escape(ev['title'])}",
            f"DESCRIPTION:{_ics_escape(ev['description'])}",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    return "\r\n".join(_ics_fold(line) for line in lines) + "\r\n"


def _deadlines(
    db: Session,
    p: Principal,
    now: datetime,
    *,
    student: User | None = None,
    share_status: bool = True,
    spread_days: int = 0,
) -> list[dict[str, Any]]:
    """Use the linked student's enrollment and extensions only after consent checks."""
    owner = student or p.user
    sections = enrolled_section_ids_stmt(owner.id) if student else readable_section_ids_stmt(p, "assessment.read")
    submitted = Submission.id if share_status else literal(None)
    stmt = (
        select(Assessment, Section, DueDateOverride.due_at, submitted)
        .join(Section, Section.id == Assessment.section_id)
        .outerjoin(
            DueDateOverride,
            and_(DueDateOverride.assessment_id == Assessment.id, DueDateOverride.student_id == owner.id),
        )
        .where(
            Section.institution_id == p.institution_id,
            Section.id.in_(sections),
            Assessment.state == "published",
            Assessment.canceled_at.is_(None),
        )
        .options(selectinload(Section.course), selectinload(Assessment.milestones))
        .order_by(Assessment.due_at, Assessment.id)
    )
    if share_status:
        stmt = stmt.outerjoin(
            Submission, and_(Submission.assessment_id == Assessment.id, Submission.student_id == owner.id)
        )
    prefix = f"g-{owner.id.hex[:8]}-" if student else ""
    title_prefix = f"{owner.full_name.split(' ')[0]}: " if student else ""
    start = now - timedelta(days=30)
    end = now + timedelta(days=120)
    deadlines = []
    milestones = []
    for task, section, override, submission in db.execute(stmt):
        course = section.course
        common = {
            "courseId": str(course.id if student else section.id),
            "courseCode": course.code,
            "courseColor": course.color,
            "allDay": False,
        }
        due = max(task.due_at, override) if override else task.due_at
        if not student or start <= due < end + timedelta(days=spread_days):
            kind = UI_KIND.get(task.kind, task.kind)
            lines = [line.strip(" -\u2022*\t") for line in task.description.splitlines() if line.strip()]
            deadlines.append(
                {
                    **common,
                    "id": f"{prefix or 'a-'}{task.id}",
                    "title": title_prefix + task.title,
                    "type": "assignment" if not student and kind == "study_session" else kind,
                    "start": due.isoformat(),
                    "status": event_status(due, submission is not None, now)
                    if share_status
                    else _neutral(due, now),
                    "description": f"Deadline for {owner.full_name}" if student else (lines[0] if lines else ""),
                }
            )
        if task.kind != "project":
            continue
        for milestone in task.milestones:
            if student and not start <= milestone.due_at < end:
                continue
            milestones.append(
                {
                    **common,
                    "id": f"{prefix}m-{milestone.id}",
                    "title": title_prefix + milestone.title,
                    "type": "project_milestone",
                    "start": milestone.due_at.isoformat(),
                    "status": _neutral(milestone.due_at, now)
                    if student
                    else event_status(milestone.due_at, False, now),
                    "description": f"Deadline for {owner.full_name}"
                    if student
                    else (milestone.deliverable or f"Milestone for {task.title}"),
                }
            )
    return milestones + deadlines if student else deadlines + milestones


def _neutral(due: datetime, now: datetime) -> str:
    # Legacy guardian date label, independent of the actual submission record.
    return "upcoming" if due > now else "submitted"


def _guardian_events(db: Session, p: Principal, now: datetime) -> list[dict[str, Any]]:
    if not p.has("guardian.read_linked"):
        return []
    institution = db.get(Institution, p.institution_id)
    if institution is None:
        return []
    settings = institution.settings or {}
    ceiling = settings.get("guardian.allowed_fields", ["deadlines", "workload_level", "submission_status"])
    if not isinstance(ceiling, list) or "deadlines" not in ceiling:
        return []
    spread = settings.get("workload.spread_days", 7)
    links = (
        select(GuardianLink, User)
        .join(User, User.id == GuardianLink.student_id)
        .where(
            GuardianLink.guardian_id == p.id,
            GuardianLink.status == "active",
            GuardianLink.verified_at.is_not(None),
            GuardianLink.revoked_at.is_(None),
            GuardianLink.student_consented_at.is_not(None),
            User.institution_id == p.institution_id,
        )
    )
    out = []
    for link, student in db.execute(links):
        fields = link.permitted_fields
        if not isinstance(fields, list) or "deadlines" not in fields:
            continue
        out.extend(
            _deadlines(
                db,
                p,
                now,
                student=student,
                share_status="submission_status" in fields and "submission_status" in ceiling,
                spread_days=spread if isinstance(spread, int) and 0 <= spread <= 365 else 7,
            )
        )
    return out


def calendar_events(db: Session, p: Principal) -> list[dict[str, Any]]:
    now = utcnow()
    events = _deadlines(db, p, now)
    events.extend(_exam_events(db, p, now))
    events.extend(_study_block_events(db, p, now))
    events.extend(_guardian_events(db, p, now))
    return sorted(events, key=lambda item: datetime.fromisoformat(item["start"]))


def _exam_events(db: Session, p: Principal, now: datetime) -> list[dict[str, Any]]:
    stmt = (
        select(ExamSession, Assessment, Section)
        .join(Assessment, Assessment.id == ExamSession.assessment_id)
        .join(Section, Section.id == Assessment.section_id)
        .join(Course, Course.id == Section.course_id)
        .where(
            Section.institution_id == p.institution_id,
            Assessment.state == "published",
            Assessment.canceled_at.is_(None),
            ExamSession.term_id == Course.term_id,
        )
        .options(selectinload(Section.course))
    )
    if not p.has("exam.read"):
        stmt = stmt.where(Assessment.section_id.in_(readable_section_ids_stmt(p, "assessment.read")))
    return [
        {
            "id": f"x-{es.id}",
            "title": f"{sec.course.code} {a.title}",
            "type": "exam",
            "courseId": str(sec.id),
            "courseCode": sec.course.code,
            "courseColor": sec.course.color,
            "start": es.starts_at.isoformat(),
            "end": (es.starts_at + timedelta(minutes=es.duration_minutes)).isoformat(),
            "allDay": False,
            "status": "upcoming" if es.starts_at > now else "submitted",
            "location": es.room,
        }
        for es, a, sec in db.execute(stmt)
    ]


def _study_block_events(db: Session, p: Principal, now: datetime) -> list[dict[str, Any]]:
    if not p.has_self("studyplan.manage"):
        return []
    rows = db.execute(
        select(StudyBlock, Assessment, Section)
        .outerjoin(Assessment, Assessment.id == StudyBlock.assessment_id)
        .outerjoin(Section, Section.id == Assessment.section_id)
        .where(
            StudyBlock.student_id == p.id,
            StudyBlock.end_at >= now - timedelta(days=14),
            or_(
                StudyBlock.assessment_id.is_(None),
                and_(
                    Section.institution_id == p.institution_id,
                    Section.id.in_(enrolled_section_ids_stmt(p.id)),
                    Assessment.state == "published",
                    Assessment.canceled_at.is_(None),
                ),
            ),
        )
        .options(selectinload(Section.course))
    )
    return [
        {
            "id": f"s-{b.id}",
            "title": f"Study: {a.title}" if a else "Study block",
            "type": "study_session",
            "courseId": str(sec.id) if sec else "",
            "courseCode": sec.course.code if sec else "",
            "courseColor": sec.course.color if sec else "#64748b",
            "start": b.start_at.isoformat(),
            "end": b.end_at.isoformat(),
            "allDay": False,
            "status": "upcoming",
        }
        for b, a, sec in rows
    ]


def calendar_ics(db: Session, p: Principal) -> str:
    """The caller's upcoming deadlines and exam sittings as an iCalendar file."""
    now = utcnow()
    events = []
    for e in calendar_events(db, p):
        start = datetime.fromisoformat(e["start"])
        if start < now - timedelta(days=7) or e["type"] == "study_session":
            continue
        end = datetime.fromisoformat(e["end"]) if e.get("end") else start + timedelta(minutes=30)
        events.append(
            {
                "uid": f"{e['id']}@workloadhub",
                "title": f"{e['courseCode']} {e['title']}".strip(),
                "description": e.get("description") or "",
                "start": start,
                "end": end,
            }
        )
    return build_ics(events)
