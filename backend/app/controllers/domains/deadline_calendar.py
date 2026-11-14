"""Unified deadline calendar (F6) and external calendar synchronization (F24)."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.controllers.controllers import get_setting
from app.controllers.domains.assessments import ui_assignments
from app.controllers.domains.grading import evaluate_late, policy_for
from app.controllers.formatting import (
    _event_status,
    _iso,
    is_major,
)
from app.controllers.permissions import (
    Principal,
    guardian_fields,
    readable_section_ids_stmt,
    section_ids_stmt,
)
from app.controllers.providers import calendar as calendar_provider
from app.controllers.providers import sso
from app.controllers.queries import (
    active_guardian_links,
    effective_due,
    join_section_course,
    overrides_for_student,
    student_items,
)
from app.controllers.services import calendar as calendar_sync
from app.controllers.services.sso import check_oauth_state, oauth_state
from app.models.models import (
    Assessment,
    Course,
    ExamSession,
    Section,
    StudyBlock,
    Submission,
    User,
)
from app.utils import (
    AppError,
    ValidationFailed,
    utcnow,
)

_UNSET: Any = object()


def student_status(
    db: Session,
    a: Assessment,
    student_id: uuid.UUID,
    now: datetime | None = None,
    *,
    sub: Any = _UNSET,
    due: datetime | None = None,
) -> str:
    """Pass `sub` (Submission or None) and `due` when already batch-loaded."""
    now = now or utcnow()
    if sub is _UNSET:
        sub = db.scalar(select(Submission).where(Submission.assessment_id == a.id, Submission.student_id == student_id))
    if sub:
        return "late" if sub.is_late else "submitted"
    due = due or effective_due(db, a, student_id)
    if now <= due:
        return "pending"
    res = evaluate_late(policy_for(db, a), due, now)
    return "overdue" if res.accepted else "missing"


def major(db: Session, a: Assessment) -> bool:
    return is_major(
        a.kind,
        float(a.weight),
        float(get_setting(db, a.institution_id, "clash.major_weight_min")),
        list(get_setting(db, a.institution_id, "clash.major_types")),
    )


# Feature F6 / FR-06 — Unified Deadline Calendar (Owner: Member 2)
def ui_calendar(db: Session, p: Principal) -> list[dict[str, Any]]:
    now = utcnow()
    out = [
        {
            "id": f"a-{x['id']}",
            "title": x["title"],
            "type": x["type"] if x["type"] != "study_session" else "assignment",
            "courseId": x["courseId"],
            "courseCode": x["courseCode"],
            "courseColor": x["courseColor"],
            "start": x["dueAt"],
            "allDay": False,
            "status": _event_status(datetime.fromisoformat(x["dueAt"]), x["status"] in ("submitted", "graded"), now),
            "description": x["description"],
        }
        for x in ui_assignments(db, p)
        if x["state"] == "published"
    ]
    # Scheduled exam sittings the caller may see.
    sec_ids = set(db.scalars(readable_section_ids_stmt(p, "assessment.read")))
    if p.has("exam.read") or sec_ids:
        stmt = (
            select(ExamSession, Assessment, Section)
            .join(Assessment, Assessment.id == ExamSession.assessment_id)
            .join(Section, Section.id == Assessment.section_id)
            .where(Assessment.institution_id == p.institution_id)
        )
        if not p.has("exam.read"):
            stmt = stmt.where(Assessment.section_id.in_(sec_ids))
        for es, a, sec in db.execute(stmt).all():
            out.append(
                {
                    "id": f"x-{es.id}",
                    "title": f"{sec.course.code} {a.title}",
                    "type": "exam",
                    "courseId": str(sec.id),
                    "courseCode": sec.course.code,
                    "courseColor": sec.course.color,
                    "start": _iso(es.starts_at),
                    "end": _iso(es.starts_at + timedelta(minutes=es.duration_minutes)),
                    "allDay": False,
                    "status": "upcoming" if es.starts_at > now else "submitted",
                    "location": es.room,
                }
            )
    if p.has("studyplan.manage"):
        for b in db.scalars(
            select(StudyBlock).where(StudyBlock.student_id == p.id, StudyBlock.end_at >= now - timedelta(days=14))
        ):
            a = db.get(Assessment, b.assessment_id) if b.assessment_id else None
            sec = db.get(Section, a.section_id) if a else None
            out.append(
                {
                    "id": f"s-{b.id}",
                    "title": f"Study: {a.title}" if a else "Study block",
                    "type": "study_session",
                    "courseId": str(sec.id) if sec else "",
                    "courseCode": sec.course.code if sec else "",
                    "courseColor": sec.course.color if sec else "#64748b",
                    "start": _iso(b.start_at),
                    "end": _iso(b.end_at),
                    "allDay": False,
                    "status": "upcoming",
                }
            )
    # F6: a Parent/Guardian sees the linked student's deadlines (when the student shares them).
    out += guardian_calendar_events(db, p, now)
    out.sort(key=lambda e: e["start"] or "")
    return out


# Feature F6 / FR-06 — Unified Deadline Calendar (Owner: Member 2)
def calendar_events(
    db: Session,
    p: Principal,
    start: datetime,
    end: datetime,
    *,
    course_id: uuid.UUID | None = None,
    kind: str | None = None,
    status: str | None = None,
    priority: str | None = None,
) -> list[dict[str, Any]]:
    """Unified calendar (F6): assessments at each student's effective due date, milestones and study blocks.
    Students: published items in enrolled sections. Staff: any state in their sections. Registrar
    (exam.read): published exams across the institution."""

    if start.tzinfo is None or end.tzinfo is None:
        raise ValidationFailed("Include a time zone offset in start and end.")
    if end <= start or end - start > timedelta(days=100):
        raise ValidationFailed("Choose a range of up to 100 days.")
    stmt = join_section_course(select(Assessment, Course.code)).where(
        Assessment.canceled_at.is_(None),
        Assessment.due_at >= start - timedelta(days=30),
        Assessment.due_at < end,
    )
    visible = Assessment.section_id.in_(readable_section_ids_stmt(p, "assessment.read")) & (
        Assessment.section_id.in_(section_ids_stmt(p, "assessment.read")) | (Assessment.state == "published")
        if p.has("assessment.read")
        else Assessment.state == "published"
    )
    if p.has("exam.read"):
        visible = visible | (
            (Assessment.institution_id == p.institution_id)
            & (Assessment.kind == "exam")
            & (Assessment.state == "published")
        )
    stmt = stmt.where(visible)
    if course_id:
        stmt = stmt.where(Section.course_id == course_id)
    if kind:
        stmt = stmt.where(Assessment.kind == kind)
    events: list[dict[str, Any]] = []
    is_student = p.has_self("self.read")
    rows = db.execute(stmt).all()
    overrides = overrides_for_student(db, p.id, [a.id for a, _ in rows]) if is_student else {}
    subs = (
        {
            x.assessment_id: x
            for x in db.scalars(
                select(Submission).where(
                    Submission.student_id == p.id, Submission.assessment_id.in_([a.id for a, _ in rows])
                )
            )
        }
        if is_student and rows
        else {}
    )
    for a, code in rows:
        due = max(a.due_at, overrides[a.id]) if a.id in overrides else a.due_at
        if not (start <= due < end):
            continue
        st = student_status(db, a, p.id, sub=subs.get(a.id), due=due) if is_student else a.state
        prio = "high" if major(db, a) else "normal"
        if status and st != status:
            continue
        if priority and prio != priority:
            continue
        events.append(
            {
                "id": str(a.id),
                "source": "assessment",
                "title": a.title,
                "course_code": code,
                "kind": a.kind,
                "start": due,
                "end": None,
                "status": st,
                "priority": prio,
                "section_id": a.section_id,
            }
        )
        for m in a.milestones:
            if start <= m.due_at < end and not status:
                events.append(
                    {
                        "id": str(m.id),
                        "source": "milestone",
                        "title": m.title,
                        "course_code": code,
                        "kind": "milestone",
                        "start": m.due_at,
                        "end": None,
                        "status": None,
                        "priority": "normal",
                        "section_id": a.section_id,
                    }
                )
    if is_student and not (status or kind or priority):
        for b in db.scalars(
            select(StudyBlock).where(
                StudyBlock.student_id == p.id, StudyBlock.start_at < end, StudyBlock.end_at > start
            )
        ):
            events.append(
                {
                    "id": str(b.id),
                    "source": "study_block",
                    "title": "Study block",
                    "course_code": None,
                    "kind": "study",
                    "start": b.start_at,
                    "end": b.end_at,
                    "status": b.status,
                    "priority": "normal",
                }
            )
    return sorted(events, key=lambda e: e["start"])


# Feature F6 / FR-06 — Unified Deadline Calendar (Owner: Member 2)
def guardian_calendar_events(db: Session, p: Principal, now: datetime) -> list[dict[str, Any]]:
    """F6 — Unified Deadline Calendar for a Parent/Guardian: the linked students' published deadlines,
    only when the link (and the institution's ceiling) permits the "deadlines" field."""
    if not p.has("guardian.read_linked"):
        return []
    out: list[dict[str, Any]] = []
    links = db.scalars(active_guardian_links(p.id)).all()
    for link in links:
        fields = guardian_fields(db, p, link.student_id)
        if not fields or "deadlines" not in fields:
            continue
        student = db.get(User, link.student_id)
        if student is None:
            continue
        items = student_items(db, student, now - timedelta(days=30), now + timedelta(days=120))
        for it in items:
            if it.source != "assessment":
                continue
            a = db.get(Assessment, it.id)
            sec = db.get(Section, a.section_id) if a else None
            out.append(
                {
                    "id": f"g-{student.id.hex[:8]}-{it.id}",
                    "title": f"{student.full_name.split(' ')[0]}: {it.title}",
                    "type": it.kind if it.kind in ("assignment", "quiz", "exam", "project") else "assignment",
                    "courseId": str(sec.id) if sec else "",
                    "courseCode": it.course_code,
                    "courseColor": sec.course.color if sec else "#64748b",
                    "start": _iso(it.due_at),
                    "allDay": False,
                    # Submission status is a separate guardian field; without it the event stays neutral.
                    "status": _event_status(it.due_at, it.submitted, now)
                    if "submission_status" in fields
                    else ("upcoming" if it.due_at > now else "submitted"),
                    "description": f"Deadline for {student.full_name}",
                }
            )
    return out


# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
def calendar_connect_start(p: Principal, provider: str) -> tuple[str, str]:
    """Where to send the browser to grant calendar access. Returns (url, binder for the cookie)."""
    if provider != "google" or not sso.google_configured():
        raise AppError(
            "This calendar provider isn't set up for live sync.", code="CALENDAR_NOT_CONFIGURED", status_code=501
        )
    state, _nonce, binder = oauth_state("calendar", provider, p.id)
    return calendar_provider.google_calendar_authorization_url(state), binder


def calendar_connect(db: Session, p: Principal, provider: str, code: str, state: str | None, binder: str | None) -> Any:
    """Connect a calendar. Google is live once its credentials are set (the code comes from Google's
    consent screen and is checked against this browser's state); otherwise the simulated adapter
    records a connection without contacting anyone. The caller commits."""
    if provider == "google" and sso.google_configured():
        check_oauth_state(state, binder, "calendar", provider, p.id)
        try:
            return calendar_sync.connect_google(db, p.user, code)
        except calendar_provider.CalendarProviderError as exc:
            raise AppError(str(exc), code="CALENDAR_CONNECT_FAILED", status_code=400) from exc
    return calendar_sync.connect(db, p.user, provider, code)
