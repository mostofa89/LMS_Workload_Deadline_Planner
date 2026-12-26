"""Business logic for F20 (Announcements & Discussion Threads)"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.controllers.exceptions import Conflict, NotFound, PermissionDenied
from app.models import (
    Announcement,
    Assessment,
    Course,
    DiscussionReply,
    DiscussionThread,
    Enrollment,
    Section,
    User,
)
from app.views.discussions_schemas import (
    AnnouncementCreate,
    AnnouncementUpdate,
    ReplyCreate,
    ReplyModerate,
    ThreadCreate,
)
from app.views.schemas import Principal

ANNOUNCER_ROLES = {"instructor", "coordinator", "admin", "super_admin", "department_head"}
MODERATOR_ROLES = {"instructor", "ta", "teaching_assistant", "coordinator", "admin", "super_admin"}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_tz(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _role_keys(p: Principal) -> set[str]:
    roles = getattr(p, "roles", None) or getattr(p, "role_keys", None) or []
    return {r.lower() if isinstance(r, str) else str(getattr(r, "key", r)).lower() for r in roles}


def _require_announcer(p: Principal) -> None:
    if not (_role_keys(p) & ANNOUNCER_ROLES):
        raise PermissionDenied("Only staff or administrators can manage announcements.")


def _require_moderator(db: Session, assessment: Assessment, p: Principal) -> None:
    if _role_keys(p) & MODERATOR_ROLES:
        return
    section = db.get(Section, assessment.section_id)
    if section and section.instructor_id == p.id:
        return
    raise PermissionDenied("Only assigned staff or TAs can moderate this discussion.")


def _can_access_assessment(db: Session, assessment: Assessment, p: Principal) -> None:
    keys = _role_keys(p)
    if keys & (ANNOUNCER_ROLES | MODERATOR_ROLES):
        return
    enrolled = (
        db.query(Enrollment)
        .filter(
            Enrollment.section_id == assessment.section_id,
            Enrollment.student_id == p.id,
            Enrollment.status == "active",
        )
        .first()
    )
    if not enrolled:
        raise PermissionDenied("You do not have access to this assessment's discussions.")


# ---- Announcements ----

def create_announcement(
    db: Session, data: AnnouncementCreate, p: Principal
) -> Announcement:
    _require_announcer(p)
    user = db.get(User, p.id)
    institution_id = user.institution_id if user else None

    if data.scope_type == "course" and data.scope_id:
        course = db.get(Course, data.scope_id)
        if not course:
            raise NotFound("Course not found.")
        institution_id = course.institution_id or institution_id
    elif data.scope_type == "section" and data.scope_id:
        section = db.get(Section, data.scope_id)
        if not section:
            raise NotFound("Section not found.")
        course = db.get(Course, section.course_id)
        if course:
            institution_id = course.institution_id or institution_id

    publish_at = _ensure_tz(data.publish_at) if data.publish_at else _now()
    ann = Announcement(
        institution_id=institution_id,
        scope_type=data.scope_type,
        scope_id=data.scope_id,
        author_id=p.id,
        title=data.title.strip(),
        body=data.body.strip(),
        is_pinned=data.is_pinned,
        publish_at=publish_at,
        is_archived=False,
    )
    db.add(ann)
    db.commit()
    db.refresh(ann)
    return ann


def list_announcements(
    db: Session,
    p: Principal,
    scope_type: str | None = None,
    scope_id: uuid.UUID | None = None,
    include_scheduled: bool = False,
) -> list[Announcement]:
    q = db.query(Announcement).filter(Announcement.is_archived.is_(False))
    if scope_type:
        q = q.filter(Announcement.scope_type == scope_type)
    if scope_id is not None:
        q = q.filter(Announcement.scope_id == scope_id)

    can_see_scheduled = include_scheduled and bool(_role_keys(p) & ANNOUNCER_ROLES)
    if not can_see_scheduled:
        q = q.filter(Announcement.publish_at <= _now())

    return q.order_by(Announcement.is_pinned.desc(), Announcement.publish_at.desc()).all()


def update_announcement(
    db: Session, announcement_id: uuid.UUID, data: AnnouncementUpdate, p: Principal
) -> Announcement:
    _require_announcer(p)
    ann = db.get(Announcement, announcement_id)
    if not ann:
        raise NotFound("Announcement not found.")

    if data.title is not None:
        ann.title = data.title.strip()
    if data.body is not None:
        ann.body = data.body.strip()
    if data.is_pinned is not None:
        ann.is_pinned = data.is_pinned
    if data.publish_at is not None:
        ann.publish_at = _ensure_tz(data.publish_at)
    if data.is_archived is not None:
        ann.is_archived = data.is_archived

    db.commit()
    db.refresh(ann)
    return ann


# ---- Discussion Threads & Replies ----

def create_thread(
    db: Session, assessment_id: uuid.UUID, data: ThreadCreate, p: Principal
) -> DiscussionThread:
    assessment = db.get(Assessment, assessment_id)
    if not assessment:
        raise NotFound("Assessment not found.")
    _can_access_assessment(db, assessment, p)

    thread = DiscussionThread(
        assessment_id=assessment_id,
        author_id=p.id,
        title=data.title.strip(),
        body=data.body.strip(),
    )
    db.add(thread)
    db.commit()
    db.refresh(thread)
    return thread


def list_threads(
    db: Session, assessment_id: uuid.UUID, p: Principal
) -> list[DiscussionThread]:
    assessment = db.get(Assessment, assessment_id)
    if not assessment:
        raise NotFound("Assessment not found.")
    _can_access_assessment(db, assessment, p)

    return (
        db.query(DiscussionThread)
        .filter(DiscussionThread.assessment_id == assessment_id)
        .order_by(DiscussionThread.is_pinned.desc(), DiscussionThread.created_at.desc())
        .all()
    )


def create_reply(
    db: Session, thread_id: uuid.UUID, data: ReplyCreate, p: Principal
) -> DiscussionReply:
    thread = db.get(DiscussionThread, thread_id)
    if not thread:
        raise NotFound("Discussion thread not found.")
    if thread.is_locked:
        raise Conflict("This discussion thread is locked.")

    assessment = db.get(Assessment, thread.assessment_id)
    if not assessment:
        raise NotFound("Assessment not found.")
    _can_access_assessment(db, assessment, p)

    if data.parent_reply_id is not None:
        parent = db.get(DiscussionReply, data.parent_reply_id)
        if not parent or parent.thread_id != thread_id:
            raise NotFound("Parent reply not found in this thread.")

    reply = DiscussionReply(
        thread_id=thread_id,
        author_id=p.id,
        parent_reply_id=data.parent_reply_id,
        body=data.body.strip(),
    )
    db.add(reply)
    db.commit()
    db.refresh(reply)
    return reply


def list_replies(db: Session, thread_id: uuid.UUID, p: Principal) -> list[DiscussionReply]:
    thread = db.get(DiscussionThread, thread_id)
    if not thread:
        raise NotFound("Discussion thread not found.")
    assessment = db.get(Assessment, thread.assessment_id)
    if not assessment:
        raise NotFound("Assessment not found.")
    _can_access_assessment(db, assessment, p)

    return (
        db.query(DiscussionReply)
        .filter(DiscussionReply.thread_id == thread_id)
        .order_by(DiscussionReply.is_accepted_answer.desc(), DiscussionReply.created_at.asc())
        .all()
    )


def accept_answer(
    db: Session, reply_id: uuid.UUID, p: Principal
) -> DiscussionReply:
    reply = db.get(DiscussionReply, reply_id)
    if not reply:
        raise NotFound("Reply not found.")
    thread = db.get(DiscussionThread, reply.thread_id)
    if not thread:
        raise NotFound("Discussion thread not found.")
    assessment = db.get(Assessment, thread.assessment_id)
    if not assessment:
        raise NotFound("Assessment not found.")

    if p.id != thread.author_id:
        _require_moderator(db, assessment, p)

    db.query(DiscussionReply).filter(DiscussionReply.thread_id == thread.id).update(
        {DiscussionReply.is_accepted_answer: False}
    )
    reply.is_accepted_answer = True
    db.commit()
    db.refresh(reply)
    return reply


def moderate_reply(
    db: Session, reply_id: uuid.UUID, data: ReplyModerate, p: Principal
) -> DiscussionReply:
    reply = db.get(DiscussionReply, reply_id)
    if not reply:
        raise NotFound("Reply not found.")
    thread = db.get(DiscussionThread, reply.thread_id)
    if not thread:
        raise NotFound("Discussion thread not found.")
    assessment = db.get(Assessment, thread.assessment_id)
    if not assessment:
        raise NotFound("Assessment not found.")

    _require_moderator(db, assessment, p)
    reply.is_moderated = data.is_moderated
    db.commit()
    db.refresh(reply)
    return reply
