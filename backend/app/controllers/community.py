"""People working together: announcements, discussions and messages (feature 20), and task boards and project groups for
the web pages (feature 19).
"""

from __future__ import annotations

import random
import re
import uuid
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, or_, select, union, update
from sqlalchemy.orm import Session, selectinload

from app.controllers.assessments import active_students, assessment_course
from app.controllers.controls import _activity, _members
from app.controllers.courses import HIDDEN_STATES, get_academic_assessment
from app.controllers.dashboard import load_users, notify, notify_many, teaching, user_names
from app.controllers.security import (
    ROLE_LABELS,
    ROLE_PRECEDENCE,
    Conflict,
    NotFound,
    PermissionDenied,
    Principal,
    ValidationFailed,
    assessment_or_404,
    audit,
    can_on_section,
    can_view_assessment,
    enrolled_section_ids_stmt,
    initials_of,
    is_enrolled,
    iso,
    principal_of,
    readable_section_ids_stmt,
    require_section,
    role_keys_by_user,
    section_ctx,
    section_ids_stmt,
    user_by_email,
)
from app.database import utcnow
from app.models import (
    AdvisorAssignment,
    Announcement,
    Assessment,
    BoardActivity,
    BoardMember,
    CardAttachment,
    Cohort,
    Conversation,
    ConversationMember,
    Course,
    DiscussionLike,
    DiscussionReply,
    DiscussionThread,
    Enrollment,
    GuardianLink,
    Message,
    Program,
    ProjectBoard,
    ProjectCard,
    Section,
    User,
)
from app.views.schemas import (
    AnnouncementCreate,
    AnnouncementUpdate,
    Principal as SignedInUser,
    ReplyCreate,
    ReplyModerate,
    ThreadCreate,
)


# ==================================================================================================
# Announcements, discussions and messages on the web pages (feature 20).
# ==================================================================================================


MENTION = re.compile(r"@([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})")


def _visible_announcement_filter(db: Session, p: Principal) -> Any:
    sections = set(db.scalars(enrolled_section_ids_stmt(p.id))) | {
        g.scope_id for g in p.grants if g.scope_type == "section" and g.scope_id
    }
    # One without a place is for the whole institution.
    conditions = [Announcement.author_id == p.id, Announcement.scope_id.is_(None)]
    if sections:
        courses = set(db.scalars(select(Section.course_id).where(Section.id.in_(sections))))
        programs = set(
            db.scalars(
                select(Cohort.program_id).join(Section, Section.cohort_id == Cohort.id).where(Section.id.in_(sections))
            )
        )
        conditions.append((Announcement.scope_type == "section") & Announcement.scope_id.in_(sections))
        conditions.append((Announcement.scope_type == "course") & Announcement.scope_id.in_(courses))
        if programs:
            conditions.append((Announcement.scope_type == "program") & Announcement.scope_id.in_(programs))
    live = (Announcement.institution_id == p.institution_id) & Announcement.is_archived.is_(False)
    return live & or_(*conditions)


def announcements(db: Session, p: Principal) -> list[dict[str, Any]]:
    now = utcnow()
    rows = [
        a
        for a in db.scalars(
            select(Announcement)
            .where(_visible_announcement_filter(db, p))
            .order_by(Announcement.is_pinned.desc(), Announcement.publish_at.desc())
            .limit(100)
        )
        if a.publish_at <= now or a.author_id == p.id
    ]
    return _announcement_cards(db, rows, now)


def _announcement_cards(db: Session, rows: list[Announcement], now: datetime) -> list[dict[str, Any]]:
    names = user_names(db, {a.author_id for a in rows})
    section_codes = dict(
        db.execute(
            select(Section.id, Course.code)
            .join(Course, Course.id == Section.course_id)
            .where(Section.id.in_({a.scope_id for a in rows if a.scope_type == "section"}))
        )
        .tuples()
        .all()
    )
    course_codes = dict(
        db.execute(
            select(Course.id, Course.code).where(Course.id.in_({a.scope_id for a in rows if a.scope_type == "course"}))
        )
        .tuples()
        .all()
    )
    return [
        {
            "id": str(a.id),
            "title": a.title,
            "body": a.body,
            "author": names.get(a.author_id, ""),
            "scope": "course" if a.scope_id and a.scope_type in ("section", "course") else "department",
            "courseCode": section_codes.get(a.scope_id) or course_codes.get(a.scope_id),
            "at": iso(a.publish_at),
            "priority": "important" if a.is_pinned else "normal",
            "pinned": a.is_pinned,
            "scheduledFor": iso(a.publish_at) if a.publish_at > now else None,
        }
        for a in rows
    ]


def create_announcement(
    db: Session, p: Principal, section_id: uuid.UUID, title: str, body: str, pinned: bool, publish_at: datetime | None
) -> dict[str, Any]:
    """A section announcement by staff holding `announcement.manage` there. Immediate ones notify students now;
    scheduled ones are sent by the worker when they go live."""
    require_section(db, p, "announcement.manage", section_id)
    now = utcnow()
    item = Announcement(
        institution_id=p.institution_id,
        scope_type="section",
        scope_id=section_id,
        title=title,
        body=body,
        is_pinned=pinned,
        publish_at=publish_at or now,
        author_id=p.id,
    )
    db.add(item)
    db.flush()
    if item.publish_at <= now:
        _notify_announcement(db, item)
    audit(
        db,
        p,
        "academic.announcement_created",
        "academic",
        f"Announcement '{title[:80]}'",
        target_type="announcement",
        target_id=item.id,
    )
    return _announcement_cards(db, [item], now)[0]


def _notify_announcement(db: Session, item: Announcement) -> int:
    section = db.get(Section, item.scope_id) if item.scope_type == "section" else None
    if section is None:
        return 0
    ctx = {"title": item.title, "body": item.body[:500], "scope_name": f"{section.course.code} section {section.code}"}
    return notify_many(
        db,
        active_students(db, section.id),
        "announcement",
        ctx,
        f"ann:{item.id}",
        data={"announcement_id": str(item.id), "course_code": section.course.code},
    )


def send_scheduled_announcements(db: Session, now: datetime | None = None) -> int:
    """Worker job: notify for scheduled announcements that went live in the last day (idempotent per recipient)."""
    now = now or utcnow()
    due = db.scalars(
        select(Announcement).where(
            Announcement.is_archived.is_(False),
            Announcement.publish_at <= now,
            Announcement.publish_at > now - timedelta(days=1),
            Announcement.publish_at > Announcement.created_at + timedelta(seconds=1),
        )
    )
    return sum(_notify_announcement(db, a) for a in due)


def _thread_or_404(db: Session, p: Principal, thread_id: uuid.UUID) -> tuple[DiscussionThread, Assessment, Section]:
    thread = db.get(DiscussionThread, thread_id)
    a = db.get(Assessment, thread.assessment_id) if thread else None
    if thread is None or a is None or not can_view_assessment(db, p, a):
        raise NotFound()
    section = db.get(Section, a.section_id)
    assert section is not None
    return thread, a, section


def _discussion_cards(
    db: Session, p: Principal, rows: list[tuple[DiscussionThread, Assessment, Section]]
) -> list[dict[str, Any]]:
    """The web UI's `Discussion` shape, batched: posts, likes, names and staff roles in a fixed number of queries."""
    if not rows:
        return []
    thread_ids = [t.id for t, _, _ in rows]
    section_ids = {s.id for _, _, s in rows}
    moderated = {sid for sid in section_ids if can_on_section(p, "discussion.moderate", section_ctx(db, sid))}
    posts: dict[uuid.UUID, list[DiscussionReply]] = defaultdict(list)
    for post in db.scalars(
        select(DiscussionReply).where(DiscussionReply.thread_id.in_(thread_ids)).order_by(DiscussionReply.created_at)
    ):
        posts[post.thread_id].append(post)
    post_ids = [x.id for items in posts.values() for x in items]
    post_likes = (
        dict(
            db.execute(
                select(DiscussionLike.reply_id, func.count())
                .where(DiscussionLike.reply_id.in_(post_ids))
                .group_by(DiscussionLike.reply_id)
            )
            .tuples()
            .all()
        )
        if post_ids
        else {}
    )
    thread_likes = dict(
        db.execute(
            select(DiscussionLike.thread_id, func.count())
            .where(DiscussionLike.thread_id.in_(thread_ids))
            .group_by(DiscussionLike.thread_id)
        )
        .tuples()
        .all()
    )
    liked = set(
        db.scalars(
            select(DiscussionLike.thread_id).where(
                DiscussionLike.thread_id.in_(thread_ids), DiscussionLike.user_id == p.id
            )
        )
    )
    authors = {t.author_id for t, _, _ in rows} | {x.author_id for items in posts.values() for x in items}
    names = user_names(db, authors)
    instructors, tas = (
        set(db.execute(select(who).where(who.c.section_id.in_(section_ids))).tuples().all())
        for who in (teaching(), teaching("teaching_assistant"))
    )

    def role(section_id: uuid.UUID, uid: uuid.UUID) -> str:
        return (
            "instructor"
            if (section_id, uid) in instructors
            else "teaching_assistant"
            if (section_id, uid) in tas
            else "student"
        )

    out = []
    for t, a, s in rows:
        out.append(
            {
                "id": str(t.id),
                "courseId": str(s.id),
                "courseCode": s.course.code,
                "assignmentId": str(a.id),
                "assignmentTitle": a.title,
                "title": t.title,
                "body": t.body,
                "author": names.get(t.author_id, ""),
                "authorRole": "student" if role(s.id, t.author_id) == "student" else "instructor",
                "at": iso(t.created_at),
                "replies": [
                    {
                        "id": str(x.id),
                        "author": names.get(x.author_id, ""),
                        "role": role(s.id, x.author_id),
                        "text": "(hidden by a moderator)" if x.is_moderated else x.body,
                        "at": iso(x.created_at),
                        "likes": post_likes.get(x.id, 0),
                        "accepted": x.is_accepted_answer,
                    }
                    for x in posts[t.id]
                    if not x.is_moderated or s.id in moderated
                ],
                "likes": thread_likes.get(t.id, 0),
                "liked": t.id in liked,
                "views": t.view_count,
                "tags": list(t.tags or []),
                "pinned": t.is_pinned,
                "canAccept": t.author_id == p.id or s.id in moderated,
            }
        )
    return out


def discussions(db: Session, p: Principal) -> list[dict[str, Any]]:
    sections = list(db.scalars(readable_section_ids_stmt(p, "assessment.read")))
    if not sections:
        return []
    rows = db.execute(
        select(DiscussionThread, Assessment, Section)
        .join(Assessment, Assessment.id == DiscussionThread.assessment_id)
        .join(Section, Section.id == Assessment.section_id)
        .where(Assessment.section_id.in_(sections), Assessment.state == "published")
        .options(selectinload(Section.course))
        .order_by(DiscussionThread.is_pinned.desc(), DiscussionThread.created_at.desc())
        .limit(200)
    ).all()
    return _discussion_cards(db, p, [tuple(r) for r in rows])  # type: ignore[misc]


def create_discussion(
    db: Session, p: Principal, assessment_id: uuid.UUID, title: str, body: str, tags: list[str]
) -> dict[str, Any]:
    a = assessment_or_404(db, p, assessment_id)
    thread = DiscussionThread(
        assessment_id=a.id,
        author_id=p.id,
        title=title.strip()[:200],
        body=body,
        tags=[x.strip()[:30] for x in tags if x.strip()][:5],
    )
    db.add(thread)
    db.flush()
    section = db.get(Section, a.section_id)
    return _discussion_cards(db, p, [(thread, a, section)])[0]  # type: ignore[list-item]


def reply_discussion(db: Session, p: Principal, thread_id: uuid.UUID, text: str) -> dict[str, Any]:
    """Reply; `@email` mentions notify people who can see the assessment."""
    thread, a, section = _thread_or_404(db, p, thread_id)
    body = text.strip()
    if not body:
        raise ValidationFailed("Write a reply first.")
    if thread.is_locked:
        raise Conflict("This discussion thread is locked.")
    mentioned = []
    for email in set(MENTION.findall(body)):
        user = user_by_email(db, email)
        if (
            user is not None
            and user.id != p.id
            and user.institution_id == p.institution_id
            and can_view_assessment(db, principal_of(db, user), a)
        ):
            mentioned.append(user)
    post = DiscussionReply(thread_id=thread.id, author_id=p.id, body=body)
    db.add(post)
    db.flush()
    for user in mentioned:
        notify(
            db,
            user,
            "mention",
            {"author": p.user.full_name, "title": a.title},
            data={"thread_id": str(thread.id), "post_id": str(post.id)},
            idempotency_key=f"mention:{post.id}:{user.id}",
        )
    return _discussion_cards(db, p, [(thread, a, section)])[0]


def like_discussion(db: Session, p: Principal, thread_id: uuid.UUID) -> dict[str, Any]:
    """Toggle the caller's like on a thread."""
    thread, a, section = _thread_or_404(db, p, thread_id)
    like = db.scalar(
        select(DiscussionLike).where(DiscussionLike.thread_id == thread.id, DiscussionLike.user_id == p.id)
    )
    if like is None:
        db.add(DiscussionLike(thread_id=thread.id, user_id=p.id))
    else:
        db.delete(like)
    db.flush()
    return _discussion_cards(db, p, [(thread, a, section)])[0]


def view_discussion(db: Session, p: Principal, thread_id: uuid.UUID) -> dict[str, Any]:
    thread, a, section = _thread_or_404(db, p, thread_id)
    db.execute(
        update(DiscussionThread)
        .where(DiscussionThread.id == thread.id)
        .values(view_count=DiscussionThread.view_count + 1)
    )
    db.refresh(thread)
    return _discussion_cards(db, p, [(thread, a, section)])[0]


def accept_reply(db: Session, p: Principal, thread_id: uuid.UUID, post_id: uuid.UUID) -> dict[str, Any]:
    thread, a, section = _thread_or_404(db, p, thread_id)
    if not (thread.author_id == p.id or can_on_section(p, "discussion.moderate", section_ctx(db, section.id))):
        raise PermissionDenied("Only the person who asked or a moderator can accept an answer.")
    post = db.get(DiscussionReply, post_id)
    if post is None or post.thread_id != thread.id or post.is_moderated:
        raise ValidationFailed("Choose a visible reply in this thread.")
    db.execute(
        update(DiscussionReply)
        .where(DiscussionReply.thread_id == thread.id)
        .values(is_accepted_answer=DiscussionReply.id == post.id)
    )
    db.flush()
    return _discussion_cards(db, p, [(thread, a, section)])[0]


# ==================================================================================================
# Business logic for F20 (Announcements & Discussion Threads)
# ==================================================================================================


ANNOUNCER_ROLES = {"instructor", "coordinator", "admin", "superadmin", "department_head"}
MODERATOR_ROLES = {"instructor", "ta", "teaching_assistant", "coordinator", "admin", "superadmin"}
ANNOUNCEMENT_SCOPES = {"course": Course, "section": Section, "program": Program}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_tz(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _role_keys(p: SignedInUser) -> set[str]:
    roles = getattr(p, "roles", None) or getattr(p, "role_keys", None) or []
    return {r.lower() if isinstance(r, str) else str(getattr(r, "key", r)).lower() for r in roles}


def _require_announcer(p: SignedInUser) -> None:
    if not (_role_keys(p) & ANNOUNCER_ROLES):
        raise PermissionDenied("Only staff or administrators can manage announcements.")


def _require_moderator(db: Session, assessment: Assessment, p: SignedInUser) -> None:
    if _role_keys(p) & MODERATOR_ROLES:
        return
    section = db.get(Section, assessment.section_id)
    if section and section.instructor_id == p.id:
        return
    raise PermissionDenied("Only assigned staff or TAs can moderate this discussion.")


def _can_access_assessment(db: Session, assessment: Assessment, p: SignedInUser) -> None:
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
    if assessment.state in HIDDEN_STATES:  # still hidden from students
        raise NotFound("Assessment not found.")


# ---- Announcements ----

def create_academic_announcement(
    db: Session, data: AnnouncementCreate, p: SignedInUser
) -> Announcement:
    _require_announcer(p)
    model = ANNOUNCEMENT_SCOPES.get(data.scope_type)
    if model and data.scope_id:
        scope = db.get(model, data.scope_id)
        if not scope or scope.institution_id != p.institution_id:
            raise NotFound(f"{model.__name__} not found.")

    publish_at = _ensure_tz(data.publish_at) if data.publish_at else _now()
    ann = Announcement(
        institution_id=p.institution_id,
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


def list_academic_announcements(
    db: Session,
    p: SignedInUser,
    scope_type: str | None = None,
    scope_id: uuid.UUID | None = None,
    include_scheduled: bool = False,
) -> list[Announcement]:
    q = db.query(Announcement).filter(
        Announcement.institution_id == p.institution_id, Announcement.is_archived.is_(False)
    )
    if scope_type:
        q = q.filter(Announcement.scope_type == scope_type)
    if scope_id is not None:
        q = q.filter(Announcement.scope_id == scope_id)

    can_see_scheduled = include_scheduled and bool(_role_keys(p) & ANNOUNCER_ROLES)
    if not can_see_scheduled:
        q = q.filter(Announcement.publish_at <= _now())

    return q.order_by(Announcement.is_pinned.desc(), Announcement.publish_at.desc()).all()


def update_academic_announcement(
    db: Session, announcement_id: uuid.UUID, data: AnnouncementUpdate, p: SignedInUser
) -> Announcement:
    _require_announcer(p)
    ann = db.get(Announcement, announcement_id)
    if not ann or ann.institution_id != p.institution_id:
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

def _get_thread(
    db: Session, thread_id: uuid.UUID, p: SignedInUser, missing: str = "Discussion thread not found."
) -> tuple[DiscussionThread, Assessment]:
    thread = db.get(DiscussionThread, thread_id)
    if not thread:
        raise NotFound(missing)
    return thread, get_academic_assessment(db, thread.assessment_id, p, missing)


def create_thread(
    db: Session, assessment_id: uuid.UUID, data: ThreadCreate, p: SignedInUser
) -> DiscussionThread:
    assessment = get_academic_assessment(db, assessment_id, p)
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
    db: Session, assessment_id: uuid.UUID, p: SignedInUser
) -> list[DiscussionThread]:
    assessment = get_academic_assessment(db, assessment_id, p)
    _can_access_assessment(db, assessment, p)

    return (
        db.query(DiscussionThread)
        .filter(DiscussionThread.assessment_id == assessment_id)
        .order_by(DiscussionThread.is_pinned.desc(), DiscussionThread.created_at.desc())
        .all()
    )


def create_reply(
    db: Session, thread_id: uuid.UUID, data: ReplyCreate, p: SignedInUser
) -> DiscussionReply:
    thread, assessment = _get_thread(db, thread_id, p)
    _can_access_assessment(db, assessment, p)
    if thread.is_locked:
        raise Conflict("This discussion thread is locked.")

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


def list_replies(db: Session, thread_id: uuid.UUID, p: SignedInUser) -> list[DiscussionReply]:
    _, assessment = _get_thread(db, thread_id, p)
    _can_access_assessment(db, assessment, p)

    return (
        db.query(DiscussionReply)
        .filter(DiscussionReply.thread_id == thread_id)
        .order_by(DiscussionReply.is_accepted_answer.desc(), DiscussionReply.created_at.asc())
        .all()
    )


def accept_answer(
    db: Session, reply_id: uuid.UUID, p: SignedInUser
) -> DiscussionReply:
    reply = db.get(DiscussionReply, reply_id)
    if not reply:
        raise NotFound("Reply not found.")
    thread, assessment = _get_thread(db, reply.thread_id, p, "Reply not found.")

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
    db: Session, reply_id: uuid.UUID, data: ReplyModerate, p: SignedInUser
) -> DiscussionReply:
    reply = db.get(DiscussionReply, reply_id)
    if not reply:
        raise NotFound("Reply not found.")
    _, assessment = _get_thread(db, reply.thread_id, p, "Reply not found.")

    _require_moderator(db, assessment, p)
    reply.is_moderated = data.is_moderated
    db.commit()
    db.refresh(reply)
    return reply


# ==================================================================================================
# Messages between people (feature 20): whom each role may write to, and their conversations.
# ==================================================================================================


AVATAR_COLORS = ["#6366f1", "#0ea5e9", "#10b981", "#f59e0b", "#ef4444", "#8b5cf6", "#14b8a6", "#ec4899"]


def escape_like(term: str) -> str:
    """Escape %, _ and \\ so user input is matched literally by LIKE/ILIKE."""
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def role_labels(db: Session, user_ids: list[uuid.UUID]) -> dict[uuid.UUID, str]:
    """Each user's primary role, as a display label."""
    out = {}
    for uid, keys in role_keys_by_user(db, user_ids).items():
        key = next((k for k in ROLE_PRECEDENCE if k in keys), "student")
        out[uid] = ROLE_LABELS.get(key, key)
    return out


def directory(db: Session, p: Principal, q: str) -> list[dict[str, Any]]:
    """People the caller may message. Students: their sections' staff and their advisor. Guardians: their linked
    students. Staff: anyone in the institution."""
    stmt = select(User).where(User.institution_id == p.institution_id, User.status == "active", User.id != p.id)
    if all(k in ("student", "parent") for k in p.role_keys):
        if "parent" in p.role_keys:
            allowed: Any = select(GuardianLink.student_id).where(
                GuardianLink.guardian_id == p.id, GuardianLink.status == "active"
            )
        else:
            mine = enrolled_section_ids_stmt(p.id)
            instructors, assistants = teaching(), teaching("teaching_assistant")
            allowed = union(
                select(instructors.c.user_id).where(instructors.c.section_id.in_(mine)),
                select(assistants.c.user_id).where(assistants.c.section_id.in_(mine)),
                select(AdvisorAssignment.advisor_id).where(AdvisorAssignment.student_id == p.id),
            )
        stmt = stmt.where(User.id.in_(allowed))
    if q.strip():
        like = f"%{escape_like(q.strip().lower())}%"
        stmt = stmt.where(
            or_(func.lower(User.full_name).like(like, escape="\\"), func.lower(User.email).like(like, escape="\\"))
        )
    users = list(db.scalars(stmt.order_by(User.full_name).limit(50)))
    labels = role_labels(db, [u.id for u in users])
    return [
        {
            "id": str(u.id),
            "name": u.full_name,
            "email": u.email,
            "role": labels.get(u.id, "Student"),
            "initials": initials_of(u.full_name),
        }
        for u in users
    ]


def _conversation_cards(db: Session, p: Principal, ids: list[uuid.UUID] | None = None) -> list[dict[str, Any]]:
    stmt = (
        select(Conversation, ConversationMember)
        .join(ConversationMember, ConversationMember.conversation_id == Conversation.id)
        .where(ConversationMember.user_id == p.id)
        .options(selectinload(Conversation.members))
        .order_by(Conversation.last_message_at.desc().nulls_last())
    )
    if ids is not None:
        stmt = stmt.where(Conversation.id.in_(ids))
    rows = db.execute(stmt).all()
    if not rows:
        return []
    conversation_ids = [c.id for c, _ in rows]
    others = {c.id: [m.user_id for m in c.members if m.user_id != p.id] for c, _ in rows}
    people = load_users(db, {u for ids_ in others.values() for u in ids_})
    labels = role_labels(db, list(people))
    latest = (
        select(
            Message.conversation_id,
            Message.body,
            Message.sent_at,
            func.row_number().over(partition_by=Message.conversation_id, order_by=Message.sent_at.desc()).label("rn"),
        )
        .where(Message.conversation_id.in_(conversation_ids))
        .subquery()
    )
    last = {
        cid: (body, at)
        for cid, body, at in db.execute(
            select(latest.c.conversation_id, latest.c.body, latest.c.sent_at).where(latest.c.rn == 1)
        )
    }
    read_at = {c.id: mine.last_read_at for c, mine in rows}
    unread: dict[uuid.UUID, int] = defaultdict(int)
    for cid, sent_at in db.execute(
        select(Message.conversation_id, Message.sent_at).where(
            Message.conversation_id.in_(conversation_ids), Message.sender_id != p.id
        )
    ):
        if read_at[cid] is None or sent_at > read_at[cid]:
            unread[cid] += 1
    now, out = utcnow(), []
    for c, _ in rows:
        who = [people[u] for u in others[c.id] if u in people]
        body, at = last.get(c.id, ("", c.created_at))
        out.append(
            {
                "id": str(c.id),
                "withName": ", ".join(u.full_name for u in who) or "Just you",
                "subject": c.subject,
                "role": labels.get(who[0].id, "") if who else "",
                "initials": initials_of(who[0].full_name) if who else "?",
                "color": AVATAR_COLORS[int(c.id.hex, 16) % len(AVATAR_COLORS)],
                "lastMessage": body[:140],
                "lastAt": iso(at),
                "unread": unread[c.id],
                "online": any(u.last_active_at and now - u.last_active_at < timedelta(minutes=5) for u in who),
            }
        )
    return out


def conversations(db: Session, p: Principal) -> list[dict[str, Any]]:
    return _conversation_cards(db, p)


def _membership(db: Session, p: Principal, conversation_id: uuid.UUID) -> ConversationMember:
    member = db.get(ConversationMember, (conversation_id, p.id))
    if member is None:
        raise NotFound()
    return member


def messages(db: Session, p: Principal, conversation_id: uuid.UUID) -> list[dict[str, Any]]:
    """The conversation's messages; opening it marks it read."""
    member = _membership(db, p, conversation_id)
    rows = db.execute(
        select(Message, User.full_name)
        .outerjoin(User, User.id == Message.sender_id)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.sent_at)
        .limit(500)
    )
    member.last_read_at = utcnow()
    return [
        {
            "id": str(m.id),
            "senderId": str(m.sender_id) if m.sender_id else None,
            "sender": name or "Deleted user",
            "mine": m.sender_id == p.id,
            "body": m.body,
            "at": iso(m.sent_at),
        }
        for m, name in rows
    ]


def send_message(db: Session, p: Principal, conversation_id: uuid.UUID, body: str) -> dict[str, Any]:
    member = _membership(db, p, conversation_id)
    text = body.strip()
    if not text:
        raise ValidationFailed("Write a message first.")
    now = utcnow()
    message = Message(conversation_id=conversation_id, sender_id=p.id, body=text[:5000], sent_at=now)
    db.add(message)
    conversation = db.get(Conversation, conversation_id)
    assert conversation is not None
    conversation.last_message_at, member.last_read_at = now, now
    db.flush()
    return {
        "id": str(message.id),
        "senderId": str(p.id),
        "sender": p.user.full_name,
        "mine": True,
        "body": message.body,
        "at": iso(now),
    }


def start_conversation(
    db: Session, p: Principal, recipient_ids: list[uuid.UUID], subject: str, body: str
) -> dict[str, Any]:
    """Students and guardians may only message people in their directory."""
    restricted = all(k in ("student", "parent") for k in p.role_keys)
    allowed = {d["id"] for d in directory(db, p, "")} if restricted else None
    people = load_users(db, list(dict.fromkeys(recipient_ids)))
    if not recipient_ids:
        raise ValidationFailed("Choose at least one recipient.")
    for rid in recipient_ids:
        person = people.get(rid)
        if (
            person is None
            or person.institution_id != p.institution_id
            or (allowed is not None and str(rid) not in allowed)
        ):
            raise ValidationFailed("You can't message that person.", code="RECIPIENT_NOT_ALLOWED")
    conversation = Conversation(
        institution_id=p.institution_id,
        subject=subject.strip()[:200],
        members=[ConversationMember(user_id=u) for u in [p.id, *people]],
    )
    db.add(conversation)
    db.flush()
    send_message(db, p, conversation.id, body)
    return _conversation_cards(db, p, [conversation.id])[0]


# ==================================================================================================
# Task boards for the web pages (feature 19). They are the same boards, cards and activity as in
# controls.py.
# ==================================================================================================


COLUMN_NAMES = {
    "todo": ("to do", "todo", "backlog"),
    "in_progress": ("in progress", "doing"),
    "under_review": ("under review", "review", "in review"),
    "completed": ("done", "completed"),
}
COLUMN_TITLES = {"todo": "To Do", "in_progress": "In Progress", "under_review": "Review", "completed": "Done"}
ACTIONS = {
    "card_created": "created",
    "card_updated": "updated",
    "card_moved": "moved",
    "card_deleted": "deleted",
    "comment_added": "commented",
}


def new_columns() -> list[dict[str, Any]]:
    return [
        {"id": str(uuid.uuid4()), "name": title, "done": key == "completed"} for key, title in COLUMN_TITLES.items()
    ]


def column_key(column: dict[str, Any]) -> str:
    """One of the four columns of the web page. A team can name its columns as it likes."""
    if column["done"]:
        return "completed"
    name = column["name"].strip().lower()
    return next((key for key, names in COLUMN_NAMES.items() if name in names), "todo")


def _can_manage(db: Session, p: Principal, board: ProjectBoard) -> bool:
    """The team, while enrolled in the section, and the staff who manage its boards."""
    if can_on_section(p, "board.manage", section_ctx(db, board.section_id)):
        return True
    return db.get(BoardMember, (board.id, p.id)) is not None and is_enrolled(db, p.id, board.section_id)


def open_board(db: Session, p: Principal, board_id: uuid.UUID, write: bool = False) -> ProjectBoard:
    board = db.get(ProjectBoard, board_id)
    if board is None:
        raise NotFound()
    ctx = section_ctx(db, board.section_id)
    if ctx.institution_id != p.institution_id:
        raise NotFound()
    manages = _can_manage(db, p, board)
    if not manages and not can_on_section(p, "course.read", ctx):
        raise NotFound()
    if write and not manages:
        raise PermissionDenied("Only group members and course staff can change this board.")
    return board


def _boards_for(db: Session, p: Principal) -> list[ProjectBoard]:
    """The caller's own boards, and those of the sections whose boards they manage."""
    own = ProjectBoard.id.in_(select(BoardMember.board_id).where(BoardMember.user_id == p.id))
    own &= ProjectBoard.section_id.in_(enrolled_section_ids_stmt(p.id))
    managed = ProjectBoard.section_id.in_(section_ids_stmt(p, "board.manage"))
    stmt = (
        select(ProjectBoard)
        .join(Section, Section.id == ProjectBoard.section_id)
        .join(Course, Course.id == Section.course_id)
        .where(Course.institution_id == p.institution_id, own | managed)
    )
    return list(db.scalars(stmt.order_by(ProjectBoard.created_at)))


def kanban_projects(db: Session, p: Principal) -> list[dict[str, Any]]:
    boards = _boards_for(db, p)
    if not boards:
        return []
    members: dict[uuid.UUID, list[dict[str, str]]] = defaultdict(list)
    for board_id, uid, name, role in db.execute(
        select(BoardMember.board_id, User.id, User.full_name, BoardMember.role)
        .join(User, User.id == BoardMember.user_id)
        .join(ProjectBoard, ProjectBoard.id == BoardMember.board_id)
        .join(Enrollment, (Enrollment.student_id == User.id) & (Enrollment.section_id == ProjectBoard.section_id))
        .where(BoardMember.board_id.in_([b.id for b in boards]), Enrollment.status == "active", User.status == "active")
        .order_by(User.full_name)
    ):
        members[board_id].append({"id": str(uid), "name": name, "initials": initials_of(name), "role": role})
    codes = dict(
        db.execute(
            select(Section.id, Course.code)
            .join(Course, Course.id == Section.course_id)
            .where(Section.id.in_({b.section_id for b in boards}))
        )
        .tuples()
        .all()
    )
    return [
        {
            "id": str(b.id),
            "name": b.title,
            "courseCode": codes[b.section_id],
            "members": members[b.id],
            "roleRequirements": b.role_requirements,
            "canManage": True,  # the list holds only boards the caller may change
        }
        for b in boards
    ]


def update_project_roles(
    db: Session, p: Principal, board_id: uuid.UUID, requirements: list[str], member_roles: dict[uuid.UUID, str]
) -> dict[str, Any]:
    """Course staff define the roles a group needs and who plays which."""
    board = open_board(db, p, board_id, write=True)
    require_section(db, p, "board.manage", board.section_id)
    members = {m.user_id: m for m in db.scalars(select(BoardMember).where(BoardMember.board_id == board.id))}
    for user_id, role in member_roles.items():
        if user_id not in members:
            raise ValidationFailed("Project roles can only be assigned to current members.")
        members[user_id].role = role.strip()[:60] or "Member"
    board.role_requirements = [r.strip()[:60] for r in requirements if r.strip()]
    db.flush()
    return next(x for x in kanban_projects(db, p) if x["id"] == str(board.id))


def _comments(db: Session, card_ids: list[uuid.UUID]) -> dict[uuid.UUID | None, list[dict[str, Any]]]:
    out: dict[uuid.UUID | None, list[dict[str, Any]]] = defaultdict(list)
    for event, name in db.execute(
        select(BoardActivity, User.full_name)
        .outerjoin(User, User.id == BoardActivity.actor_id)
        .where(BoardActivity.card_id.in_(card_ids), BoardActivity.action == "comment_added")
        .order_by(BoardActivity.created_at)
    ):
        out[event.card_id].append(
            {"author": name or "Former member", "text": event.details["text"], "at": iso(event.created_at)}
        )
    return out


def _card_cards(db: Session, cards: list[ProjectCard], boards: list[ProjectBoard]) -> list[dict[str, Any]]:
    columns = {col["id"]: column_key(col) for b in boards for col in b.columns}
    names = user_names(db, {c.assignee_id for c in cards})
    ids = [c.id for c in cards]
    comments = _comments(db, ids)
    files: dict[uuid.UUID, int] = defaultdict(int)
    for card_id in db.scalars(select(CardAttachment.card_id).where(CardAttachment.card_id.in_(ids))):
        files[card_id] += 1
    out = []
    for c in cards:
        name = names.get(c.assignee_id, "Unassigned") if c.assignee_id else "Unassigned"
        out.append(
            {
                "id": str(c.id),
                "column": columns.get(c.column_id, "todo"),
                "title": c.title,
                "projectId": str(c.board_id),
                "assigneeId": str(c.assignee_id or ""),
                "assigneeName": name,
                "assigneeInitials": initials_of(name) if c.assignee_id else "–",
                "dueDate": iso(c.due_at),
                "estimatedHours": c.estimated_hours,
                "priority": c.priority,
                "labels": c.labels,
                "checklist": c.checklist,
                "comments": comments[c.id],
                "attachments": files[c.id],
                "description": c.description,
            }
        )
    return out


def kanban_tasks(db: Session, p: Principal) -> list[dict[str, Any]]:
    boards = _boards_for(db, p)
    stmt = select(ProjectCard).where(ProjectCard.board_id.in_([b.id for b in boards]))
    return _card_cards(db, list(db.scalars(stmt.order_by(ProjectCard.position, ProjectCard.created_at))), boards)


def kanban_activity(db: Session, p: Principal) -> list[dict[str, Any]]:
    rows = db.execute(
        select(BoardActivity, User.full_name)
        .outerjoin(User, User.id == BoardActivity.actor_id)
        .where(BoardActivity.board_id.in_([b.id for b in _boards_for(db, p)]), BoardActivity.card_id.is_not(None))
        .order_by(BoardActivity.created_at.desc())
        .limit(50)
    )
    return [
        {
            "id": str(event.id),
            "member": name or "Former member",
            "action": ACTIONS.get(event.action, event.action.replace("_", " ")),
            "target": event.details.get("card_title", "a task"),
            "at": iso(event.created_at),
        }
        for event, name in rows
    ]


def _column_id(board: ProjectBoard, key: str) -> str:
    column = next((col for col in board.columns if column_key(col) == key), None)
    if column is None:
        raise ValidationFailed("This board has no such column.", code="UNKNOWN_COLUMN")
    return column["id"]


def _check_assignee(db: Session, board: ProjectBoard, assignee: uuid.UUID | None) -> None:
    if assignee and assignee not in {uid for uid, _ in _members(db, board)}:
        raise ValidationFailed("Assignees must be members of this board.", code="ASSIGNEE_NOT_MEMBER")


def _place_card(db: Session, card: ProjectCard, column_id: str) -> None:
    """Put the card at the end of the column, and number that column again."""
    others = db.scalars(
        select(ProjectCard)
        .where(ProjectCard.board_id == card.board_id, ProjectCard.column_id == column_id, ProjectCard.id != card.id)
        .order_by(ProjectCard.position, ProjectCard.created_at)
    ).all()
    card.column_id = column_id
    for position, item in enumerate([*others, card]):
        item.position = position


def create_card(db: Session, p: Principal, fields: dict[str, Any]) -> dict[str, Any]:
    board = open_board(db, p, fields["project_id"], write=True)
    _check_assignee(db, board, fields["assignee_id"])
    column_id = _column_id(board, fields["column"])
    card = ProjectCard(
        board_id=board.id,
        column_id=column_id,
        due_at=fields["due_date"],
        **{k: v for k, v in fields.items() if k not in ("project_id", "column", "due_date")},
    )
    db.add(card)
    db.flush()
    _place_card(db, card, column_id)
    _activity(db, p, board, "card_created", card, column_id=column_id)
    return _card_cards(db, [card], [board])[0]


def _own_card(db: Session, p: Principal, card_id: uuid.UUID) -> tuple[ProjectBoard, ProjectCard]:
    card = db.get(ProjectCard, card_id)
    if card is None:
        raise NotFound()
    return open_board(db, p, card.board_id, write=True), card


def _move(db: Session, p: Principal, board: ProjectBoard, card: ProjectCard, column: str) -> None:
    old, new = card.column_id, _column_id(board, column)
    _place_card(db, card, new)
    _activity(db, p, board, "card_moved", card, changes={"column_id": {"from": old, "to": new}})


def move_card(db: Session, p: Principal, card_id: uuid.UUID, column: str) -> dict[str, Any]:
    _move(db, p, *_own_card(db, p, card_id), column)
    return {"ok": True}


def _plain(value: Any) -> Any:
    """A value as the activity log keeps it."""
    return iso(value) if hasattr(value, "isoformat") else str(value) if isinstance(value, uuid.UUID) else value


def update_card(db: Session, p: Principal, card_id: uuid.UUID, changes: dict[str, Any]) -> dict[str, Any]:
    """Fields that weren't sent keep their value. Only the assignee and the due date can be cleared."""
    board, card = _own_card(db, p, card_id)
    column, comment = changes.pop("column", None), changes.pop("comment", None)
    changes = {k: v for k, v in changes.items() if v is not None or k in ("assignee_id", "due_date")}
    if "due_date" in changes:
        changes["due_at"] = changes.pop("due_date")
    _check_assignee(db, board, changes.get("assignee_id"))
    edited = {}
    for key, value in changes.items():
        old = getattr(card, key)
        if old != value:
            edited[key] = {"from": _plain(old), "to": _plain(value)}
            setattr(card, key, value)
    if edited:
        _activity(db, p, board, "card_updated", card, changes=edited)
    if column:
        _move(db, p, board, card, column)
    if comment:
        _activity(db, p, board, "comment_added", card, text=comment)
    db.flush()
    return _card_cards(db, [card], [board])[0]


def delete_card(db: Session, p: Principal, card_id: uuid.UUID) -> dict[str, Any]:
    board, card = _own_card(db, p, card_id)
    _activity(db, p, board, "card_deleted", card)
    audit(db, p, "collab.card_deleted", "academic", card.title, target_type="card", target_id=card.id)
    db.delete(card)
    return {"deleted": True}


# ==================================================================================================
# Groups for a group project, each with its own board and chat (feature 19).
# ==================================================================================================


GROUP_PROJECT_KINDS = ("project", "presentation")
GROUP_SIZE_MIN, GROUP_SIZE_MAX = 2, 10


def _group_project(db: Session, p: Principal, assessment_id: uuid.UUID) -> Assessment:
    """A group project in a section the caller manages boards for (404 otherwise)."""
    a = db.get(Assessment, assessment_id)
    if a is None or a.kind not in GROUP_PROJECT_KINDS or a.canceled_at is not None:
        raise NotFound()
    if not can_on_section(p, "board.manage", section_ctx(db, a.section_id)):
        raise NotFound()
    return a


def _group_project_card(db: Session, a: Assessment) -> dict[str, Any]:
    students = dict(
        db.execute(
            select(User.id, User.full_name)
            .join(Enrollment, Enrollment.student_id == User.id)
            .where(Enrollment.section_id == a.section_id, Enrollment.status == "active")
            .order_by(User.full_name)
        )
        .tuples()
        .all()
    )
    boards = list(
        db.scalars(
            select(ProjectBoard)
            .where(ProjectBoard.assessment_id == a.id)
            .order_by(ProjectBoard.created_at, ProjectBoard.title)
        )
    )
    members: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    if boards:
        for board_id, uid in db.execute(
            select(BoardMember.board_id, BoardMember.user_id).where(BoardMember.board_id.in_([b.id for b in boards]))
        ):
            if uid in students:
                members[board_id].append(uid)
    placed = {uid for ids in members.values() for uid in ids}

    def person(uid: uuid.UUID) -> dict[str, str]:
        return {"id": str(uid), "name": students[uid], "initials": initials_of(students[uid])}

    return {
        "assessmentId": str(a.id),
        "title": a.title,
        "kind": a.kind,
        "courseCode": assessment_course(db, a).code,
        "dueAt": iso(a.due_at),
        "students": len(students),
        "groups": [
            {
                "id": str(b.id),
                "name": b.title,
                "members": sorted((person(u) for u in members[b.id]), key=lambda m: m["name"]),
            }
            for b in boards
        ],
        "unassigned": [person(u) for u in students if u not in placed],
    }


def project_groups(db: Session, p: Principal) -> list[dict[str, Any]]:
    sections = list(db.scalars(section_ids_stmt(p, "board.manage")))
    if not sections:
        return []
    projects = db.scalars(
        select(Assessment)
        .where(
            Assessment.section_id.in_(sections),
            Assessment.kind.in_(GROUP_PROJECT_KINDS),
            Assessment.canceled_at.is_(None),
        )
        .order_by(Assessment.due_at)
    )
    return [_group_project_card(db, a) for a in projects]


def _chat_members(db: Session, board: ProjectBoard) -> set[uuid.UUID]:
    """The group, and the teacher who made it."""
    members = set(db.scalars(select(BoardMember.user_id).where(BoardMember.board_id == board.id)))
    return members | ({board.created_by} if board.created_by else set())


def _sync_board_chat(db: Session, board: ProjectBoard) -> None:
    """Keep an existing group chat's members in step with the group (chats are created on first open)."""
    conversation = db.scalar(select(Conversation).where(Conversation.board_id == board.id))
    if conversation is None:
        return
    want = _chat_members(db, board)
    have = {m.user_id: m for m in conversation.members}
    conversation.members.extend(ConversationMember(user_id=uid) for uid in want - set(have))
    for uid in set(have) - want:
        conversation.members.remove(have[uid])


def assign_project_groups(db: Session, p: Principal, assessment_id: uuid.UUID, group_size: int) -> dict[str, Any]:
    """Place every enrolled student without a group into one, at random. Existing groups are topped up first; a
    single leftover joins the smallest group; new groups differ in size by at most one. Each new group gets its
    own task board. Safe to run again after students join."""
    a = _group_project(db, p, assessment_id)
    if not GROUP_SIZE_MIN <= group_size <= GROUP_SIZE_MAX:
        raise ValidationFailed(f"Choose a group size from {GROUP_SIZE_MIN} to {GROUP_SIZE_MAX}.", code="BAD_GROUP_SIZE")
    enrolled = {s.id for s in active_students(db, a.section_id)}
    boards = list(
        db.scalars(
            select(ProjectBoard)
            .where(ProjectBoard.assessment_id == a.id)
            .order_by(ProjectBoard.created_at, ProjectBoard.title)
        )
    )
    members: dict[uuid.UUID, list[uuid.UUID]] = {b.id: [] for b in boards}
    if boards:
        for board_id, uid in db.execute(
            select(BoardMember.board_id, BoardMember.user_id).where(BoardMember.board_id.in_(list(members)))
        ):
            if uid in enrolled:
                members[board_id].append(uid)
    waiting = sorted(enrolled - {u for ids in members.values() for u in ids}, key=str)
    random.shuffle(waiting)
    placed: list[tuple[uuid.UUID, ProjectBoard]] = []

    def put(student: uuid.UUID, board: ProjectBoard) -> None:
        db.add(BoardMember(board_id=board.id, user_id=student, role="Member"))
        members[board.id].append(student)
        placed.append((student, board))

    while waiting and (open_groups := [b for b in boards if len(members[b.id]) < group_size]):
        put(waiting.pop(), min(open_groups, key=lambda b: len(members[b.id])))
    if len(waiting) == 1 and boards:
        put(waiting.pop(), min(boards, key=lambda b: len(members[b.id])))
    if waiting:
        count = max(1, -(-len(waiting) // group_size))
        if len(waiting) > 1 and len(waiting) / count < GROUP_SIZE_MIN:
            count = max(1, len(waiting) // GROUP_SIZE_MIN)
        new = []
        for k in range(count):
            board = ProjectBoard(
                section_id=a.section_id,
                assessment_id=a.id,
                title=f"{a.title[:100]} — Group {len(boards) + k + 1}",
                created_by=p.id,
                columns=new_columns(),
            )
            db.add(board)
            new.append(board)
        db.flush()
        for board in new:
            members[board.id] = []
        for i, student in enumerate(waiting):
            put(student, new[i % count])
        boards += new
    db.flush()
    course = assessment_course(db, a).code
    touched = {b.id: b for _, b in placed}
    for board in touched.values():
        _sync_board_chat(db, board)
    people = load_users(db, [s for s, _ in placed])
    for student, board in placed:
        if student in people:
            notify(
                db,
                people[student],
                "group_assigned",
                {"group": board.title, "course": course, "title": a.title},
                data={"board_id": str(board.id), "assessment_id": str(a.id)},
                idempotency_key=f"group:{board.id}:{student}",
            )
    audit(
        db,
        p,
        "collab.groups_assigned",
        "academic",
        f"{len(placed)} student(s) placed into {len(touched)} group(s) for {a.title}",
        target_type="assessment",
        target_id=a.id,
        meta={"group_size": group_size, "placed": len(placed), "groups": len(boards)},
    )
    db.flush()
    return {**_group_project_card(db, a), "placed": len(placed)}


def move_group_member(
    db: Session, p: Principal, assessment_id: uuid.UUID, student_id: uuid.UUID, board_id: uuid.UUID
) -> dict[str, Any]:
    a = _group_project(db, p, assessment_id)
    boards = {b.id: b for b in db.scalars(select(ProjectBoard).where(ProjectBoard.assessment_id == a.id))}
    target = boards.get(board_id)
    if target is None:
        raise NotFound()
    if not is_enrolled(db, student_id, a.section_id):
        raise ValidationFailed("That student isn't enrolled in this section.", code="MEMBER_NOT_ENROLLED")
    current = list(
        db.scalars(select(BoardMember).where(BoardMember.user_id == student_id, BoardMember.board_id.in_(list(boards))))
    )
    if [m.board_id for m in current] == [target.id]:
        return _group_project_card(db, a)
    left = {m.board_id for m in current if m.board_id != target.id}
    for m in current:
        if m.board_id != target.id:
            db.delete(m)
    if not any(m.board_id == target.id for m in current):
        db.add(BoardMember(board_id=target.id, user_id=student_id, role="Member"))
    db.flush()
    for bid in left | {target.id}:
        _sync_board_chat(db, boards[bid])
    student = db.get(User, student_id)
    if student is not None:
        notify(
            db,
            student,
            "group_assigned",
            {"group": target.title, "course": assessment_course(db, a).code, "title": a.title},
            data={"board_id": str(target.id), "assessment_id": str(a.id)},
        )
    audit(
        db,
        p,
        "collab.group_member_moved",
        "academic",
        f"Student moved to {target.title}",
        target_type="board",
        target_id=target.id,
        meta={"student_id": str(student_id)},
    )
    db.flush()
    return _group_project_card(db, a)


def project_chat(db: Session, p: Principal, board_id: uuid.UUID) -> dict[str, Any]:
    """The group's chat, created on first open with every member and the board's creator."""
    board = open_board(db, p, board_id)
    conversation = db.scalar(select(Conversation).where(Conversation.board_id == board.id))
    if conversation is None:
        conversation = Conversation(
            institution_id=p.institution_id,
            board_id=board.id,
            subject=f"{board.title} group chat",
            members=[ConversationMember(user_id=u) for u in _chat_members(db, board)],
        )
        db.add(conversation)
        db.flush()
    if not db.get(ConversationMember, (conversation.id, p.id)):
        conversation.members.append(ConversationMember(user_id=p.id))  # course staff joining to help
        db.flush()
    return _conversation_cards(db, p, [conversation.id])[0]
