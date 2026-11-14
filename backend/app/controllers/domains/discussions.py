"""Announcements and discussion threads (F20) and direct messages."""

# Collaboration use cases: boards/cards (with activity history), announcements
# (scoped, pinned, scheduled), assignment discussions (mentions, accepted
# answers, moderation).

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app.controllers.constants import (
    AVATAR_COLORS,
    MENTION,
)
from app.controllers.controllers import notify, record
from app.controllers.formatting import (
    _iso,
    initials_of,
)
from app.controllers.permissions import (
    Principal,
    _staff_on,
    can_on_section,
    can_view,
    load_principal,
    readable_section_ids_stmt,
    section_ctx,
)
from app.controllers.providers import realtime
from app.controllers.queries import (
    _member,
    _role_label,
    _thread,
    _thread_assessment,
    get,
)
from app.models.models import (
    AdvisorAssignment,
    Announcement,
    Assessment,
    Cohort,
    Conversation,
    ConversationMember,
    Course,
    DiscussionLike,
    DiscussionPost,
    DiscussionThread,
    Enrollment,
    GuardianLink,
    InstructorAssignment,
    Message,
    Program,
    Section,
    TAAssignment,
    User,
)
from app.utils import (
    NotFound,
    PermissionDenied,
    ValidationFailed,
    escape_like,
    utcnow,
)


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
def _scope_check(db: Session, p: Principal, scope_type: str, scope_id: uuid.UUID) -> None:
    if scope_type == "section":
        ok = can_on_section(p, "announcement.manage", section_ctx(db, scope_id))
    elif scope_type == "course":
        sids = list(db.scalars(select(Section.id).where(Section.course_id == scope_id)))
        ok = bool(sids) and all(can_on_section(p, "announcement.manage", section_ctx(db, s)) for s in sids)
    else:
        prog = db.get(Program, scope_id)
        ok = prog is not None and (
            scope_id in p.scopes("announcement.manage").get("program", set())
            or prog.department_id in p.scopes("announcement.manage").get("department", set())
            or p.institution_id in p.scopes("announcement.manage").get("institution", set())
        )
    if not ok:
        raise PermissionDenied()


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
def _recipients(db: Session, a: Announcement) -> list[User]:
    if a.scope_type == "section":
        sections = [a.scope_id]
    elif a.scope_type == "course":
        sections = list(db.scalars(select(Section.id).where(Section.course_id == a.scope_id)))
    else:
        sections = list(
            db.scalars(
                select(Section.id).join(Cohort, Cohort.id == Section.cohort_id).where(Cohort.program_id == a.scope_id)
            )
        )
    if not sections:
        return []
    return list(
        db.scalars(
            select(User)
            .join(Enrollment, Enrollment.student_id == User.id)
            .where(Enrollment.section_id.in_(sections), Enrollment.status == "active")
            .distinct()
        )
    )


def _scope_name(db: Session, a: Announcement) -> str:
    if a.scope_type == "section":
        s = db.get(Section, a.scope_id)
        c = db.get(Course, s.course_id) if s else None
        return f"{c.code} section {s.code}" if s and c else "your section"
    if a.scope_type == "course":
        c = db.get(Course, a.scope_id)
        return c.code if c else "your course"
    pr = db.get(Program, a.scope_id)
    return pr.name if pr else "your program"


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
def notify_announcement(db: Session, a: Announcement) -> int:
    n = 0
    name = _scope_name(db, a)
    for u in _recipients(db, a):
        if notify(
            db,
            u,
            "announcement",
            {"title": a.title, "body": a.body[:500], "scope_name": name},
            data={"announcement_id": str(a.id)},
            idempotency_key=f"ann:{a.id}:{u.id}",
        ):
            n += 1
    return n


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
def create_announcement(
    db: Session,
    p: Principal,
    scope_type: str,
    scope_id: uuid.UUID,
    title: str,
    body: str,
    pinned: bool,
    publish_at: datetime | None,
) -> Announcement:
    _scope_check(db, p, scope_type, scope_id)
    a = Announcement(
        institution_id=p.institution_id,
        scope_type=scope_type,
        scope_id=scope_id,
        title=title,
        body=body,
        pinned=pinned,
        publish_at=publish_at or utcnow(),
        author_id=p.id,
    )
    db.add(a)
    db.flush()
    if a.publish_at <= utcnow():
        notify_announcement(db, a)
    return a


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
def visible_announcements(db: Session, p: Principal) -> list[Announcement]:
    now = utcnow()
    sections = list(
        db.scalars(select(Enrollment.section_id).where(Enrollment.student_id == p.id, Enrollment.status == "active"))
    )
    staff_sections = [g.scope_id for g in p.grants if g.scope_type == "section" and g.scope_id]
    all_sections = set(sections) | set(staff_sections)
    courses = set(db.scalars(select(Section.course_id).where(Section.id.in_(all_sections)))) if all_sections else set()
    programs = (
        set(
            db.scalars(
                select(Cohort.program_id)
                .join(Section, Section.cohort_id == Cohort.id)
                .where(Section.id.in_(all_sections))
            )
        )
        if all_sections
        else set()
    )
    conds = []
    from sqlalchemy import and_, or_

    if all_sections:
        conds.append(and_(Announcement.scope_type == "section", Announcement.scope_id.in_(all_sections)))
    if courses:
        conds.append(and_(Announcement.scope_type == "course", Announcement.scope_id.in_(courses)))
    if programs:
        conds.append(and_(Announcement.scope_type == "program", Announcement.scope_id.in_(programs)))
    stmt = select(Announcement).where(Announcement.institution_id == p.institution_id)
    if not conds:
        return list(db.scalars(stmt.where(Announcement.author_id == p.id)))
    stmt = stmt.where(or_(*conds, Announcement.author_id == p.id))
    rows = db.scalars(stmt.order_by(Announcement.pinned.desc(), Announcement.publish_at.desc()).limit(100)).all()
    return [a for a in rows if a.publish_at <= now or a.author_id == p.id]


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
def add_post(
    db: Session, p: Principal, t: DiscussionThread, body: str, parent_id: uuid.UUID | None, file_ids: list[uuid.UUID]
) -> DiscussionPost:
    a = _thread_assessment(db, p, t)
    if parent_id is not None:
        parent = db.get(DiscussionPost, parent_id)
        if parent is None or parent.thread_id != t.id:
            raise ValidationFailed("You can only reply to posts in this thread.")
    mentioned: list[User] = []
    for email in set(MENTION.findall(body)):
        u = db.scalar(select(User).where(User.email == email.lower(), User.institution_id == p.institution_id))
        # only people who can see the assessment
        if u is not None and u.id != p.id and can_view(db, load_principal(db, u, None), a):
            mentioned.append(u)
    post = DiscussionPost(
        thread_id=t.id,
        parent_id=parent_id,
        author_id=p.id,
        body=body,
        mention_ids=[str(u.id) for u in mentioned],
        file_ids=[str(f) for f in file_ids],
    )
    db.add(post)
    db.flush()
    for u in mentioned:
        notify(
            db,
            u,
            "mention",
            {"author": p.user.full_name, "title": a.title},
            data={"thread_id": str(t.id), "post_id": str(post.id)},
            idempotency_key=f"mention:{post.id}:{u.id}",
        )
    return post


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
def accept_answer(db: Session, p: Principal, t: DiscussionThread, post_id: uuid.UUID) -> DiscussionThread:
    a = _thread_assessment(db, p, t)
    moderator = can_on_section(p, "discussion.moderate", section_ctx(db, a.section_id))
    if not (t.author_id == p.id or moderator):
        raise PermissionDenied("Only the person who asked or a moderator can accept an answer.")
    post = db.get(DiscussionPost, post_id)
    if post is None or post.thread_id != t.id or post.hidden:
        raise ValidationFailed("Choose a visible reply in this thread.")
    t.accepted_post_id = post.id
    db.flush()
    return t


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
def hide_post(db: Session, p: Principal, post: DiscussionPost, reason: str) -> DiscussionPost:
    t = db.get(DiscussionThread, post.thread_id)
    assert t is not None
    a = _thread_assessment(db, p, t)
    if not can_on_section(p, "discussion.moderate", section_ctx(db, a.section_id)):
        raise PermissionDenied()
    post.hidden, post.hidden_reason, post.hidden_by = True, reason, p.id
    record(
        db,
        "academic.post_hidden",
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="post",
        target_id=post.id,
        ip=p.ip,
        summary="Discussion post hidden",
        meta={"reason": reason},
    )
    db.flush()
    return post


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
def _discussion_out(db: Session, p: Principal, t: DiscussionThread, a: Assessment, sec: Section) -> dict[str, Any]:
    mod = can_on_section(p, "discussion.moderate", section_ctx(db, sec.id))
    posts = db.scalars(
        select(DiscussionPost).where(DiscussionPost.thread_id == t.id).order_by(DiscussionPost.created_at)
    ).all()
    people = {
        u.id: u.full_name
        for u in db.scalars(select(User).where(User.id.in_({t.author_id, *(x.author_id for x in posts)})))
    }
    likes = (
        dict(
            db.execute(
                select(DiscussionLike.post_id, func.count())
                .where(DiscussionLike.post_id.in_([x.id for x in posts]))
                .group_by(DiscussionLike.post_id)
            ).all()
        )
        if posts
        else {}
    )

    def role(uid: uuid.UUID) -> str:
        if not _staff_on(db, uid, sec.id):
            return "student"
        return (
            "instructor"
            if db.scalar(
                select(InstructorAssignment.id).where(
                    InstructorAssignment.section_id == sec.id, InstructorAssignment.instructor_id == uid
                )
            )
            else "teaching_assistant"
        )

    return {
        "id": str(t.id),
        "courseId": str(sec.id),
        "courseCode": sec.course.code,
        "assignmentId": str(a.id),
        "assignmentTitle": a.title,
        "title": t.title,
        "body": t.body,
        "author": people.get(t.author_id, ""),
        "authorRole": "student" if role(t.author_id) == "student" else "instructor",
        "at": _iso(t.created_at),
        "replies": [
            {
                "id": str(x.id),
                "author": people.get(x.author_id, ""),
                "role": role(x.author_id),
                "text": x.body if not x.hidden else "(hidden by a moderator)",
                "at": _iso(x.created_at),
                "likes": likes.get(x.id, 0),
                "accepted": t.accepted_post_id == x.id,
            }
            for x in posts
            if not x.hidden or mod
        ],
        "likes": db.scalar(select(func.count()).where(DiscussionLike.thread_id == t.id)) or 0,
        "liked": bool(
            db.scalar(select(DiscussionLike.id).where(DiscussionLike.thread_id == t.id, DiscussionLike.user_id == p.id))
        ),
        "views": t.view_count,
        "tags": list(t.tags or []),
        "pinned": t.pinned,
        "canAccept": t.author_id == p.id or mod,
    }


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
def ui_discussions(db: Session, p: Principal) -> list[dict[str, Any]]:
    secs = list(db.scalars(readable_section_ids_stmt(p, "assessment.read")))
    if not secs:
        return []
    rows = db.execute(
        select(DiscussionThread, Assessment, Section)
        .join(Assessment, Assessment.id == DiscussionThread.assessment_id)
        .join(Section, Section.id == Assessment.section_id)
        .where(Assessment.section_id.in_(secs), DiscussionThread.hidden.is_(False), Assessment.state == "published")
        .order_by(DiscussionThread.pinned.desc(), DiscussionThread.created_at.desc())
        .limit(200)
    ).all()
    return [_discussion_out(db, p, t, a, s) for t, a, s in rows]


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
def ui_create_discussion(
    db: Session, p: Principal, assessment_id: uuid.UUID, title: str, body: str, tags: list[str]
) -> dict[str, Any]:
    a = get(db, assessment_id)
    if not can_view(db, p, a):
        raise NotFound()
    t = DiscussionThread(
        assessment_id=a.id,
        author_id=p.id,
        title=title.strip()[:200],
        body=body,
        tags=[x.strip()[:30] for x in tags if x.strip()][:5],
    )
    db.add(t)
    db.commit()
    return _discussion_out(db, p, t, a, db.get(Section, a.section_id))  # type: ignore[arg-type]


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
def ui_reply_discussion(db: Session, p: Principal, thread_id: uuid.UUID, text: str) -> dict[str, Any]:
    t, a, sec = _thread(db, p, thread_id)
    if not text.strip():
        raise ValidationFailed("Write a reply first.")
    add_post(db, p, t, text.strip(), None, [])
    db.commit()
    return _discussion_out(db, p, t, a, sec)


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
def ui_like_discussion(db: Session, p: Principal, thread_id: uuid.UUID) -> dict[str, Any]:
    t, a, sec = _thread(db, p, thread_id)
    row = db.scalar(select(DiscussionLike).where(DiscussionLike.thread_id == t.id, DiscussionLike.user_id == p.id))
    if row is None:
        db.add(DiscussionLike(thread_id=t.id, user_id=p.id))
    else:
        db.delete(row)
    db.commit()
    return _discussion_out(db, p, t, a, sec)


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
def ui_view_discussion(db: Session, p: Principal, thread_id: uuid.UUID) -> dict[str, Any]:
    t, a, sec = _thread(db, p, thread_id)
    db.execute(
        update(DiscussionThread).where(DiscussionThread.id == t.id).values(view_count=DiscussionThread.view_count + 1)
    )
    db.commit()
    db.refresh(t)
    return _discussion_out(db, p, t, a, sec)


def ui_accept_reply(db: Session, p: Principal, thread_id: uuid.UUID, post_id: uuid.UUID) -> dict[str, Any]:
    t, a, sec = _thread(db, p, thread_id)
    accept_answer(db, p, t, post_id)
    db.commit()
    return _discussion_out(db, p, t, a, sec)


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
def _announcement_out(db: Session, x: Announcement, now: datetime) -> dict[str, Any]:
    author = db.get(User, x.author_id)
    code = None
    if x.scope_type == "section":
        sec = db.get(Section, x.scope_id)
        code = sec.course.code if sec else None
    elif x.scope_type == "course":
        c = db.get(Course, x.scope_id)
        code = c.code if c else None
    return {
        "id": str(x.id),
        "title": x.title,
        "body": x.body,
        "author": author.full_name if author else "",
        "scope": "course" if x.scope_type in ("section", "course") else "department",
        "courseCode": code,
        "at": _iso(x.publish_at),
        "priority": "important" if x.pinned else "normal",
        "pinned": x.pinned,
        "scheduledFor": _iso(x.publish_at) if x.publish_at > now else None,
    }


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
def ui_announcements(db: Session, p: Principal) -> list[dict[str, Any]]:
    now = utcnow()
    return [_announcement_out(db, x, now) for x in visible_announcements(db, p)]


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
def ui_create_announcement(
    db: Session, p: Principal, section_id: uuid.UUID, title: str, body: str, pinned: bool, publish_at: datetime | None
) -> dict[str, Any]:
    x = create_announcement(db, p, "section", section_id, title, body, pinned, publish_at)
    db.commit()
    return _announcement_out(db, x, utcnow())


def ui_directory(db: Session, p: Principal, q: str = "") -> list[dict[str, Any]]:
    """People the caller may start a conversation with. Students see the staff of their sections and
    their advisor; staff see everyone in the institution."""
    stmt = select(User).where(User.institution_id == p.institution_id, User.status == "active", User.id != p.id)
    staffish = any(k not in ("student", "parent") for k in p.role_keys)
    if not staffish:
        secs = select(Enrollment.section_id).where(Enrollment.student_id == p.id, Enrollment.status == "active")
        from sqlalchemy import union

        ids = union(
            select(InstructorAssignment.instructor_id).where(InstructorAssignment.section_id.in_(secs)),
            select(TAAssignment.ta_id).where(TAAssignment.section_id.in_(secs)),
            select(AdvisorAssignment.advisor_id).where(AdvisorAssignment.student_id == p.id),
        )
        if "parent" in p.role_keys:
            ids = select(GuardianLink.student_id).where(
                GuardianLink.guardian_id == p.id, GuardianLink.status == "active"
            )
        stmt = stmt.where(User.id.in_(ids))
    if q.strip():
        like = f"%{escape_like(q.strip().lower())}%"
        stmt = stmt.where(
            or_(func.lower(User.full_name).like(like, escape="\\"), func.lower(User.email).like(like, escape="\\"))
        )
    return [
        {
            "id": str(u.id),
            "name": u.full_name,
            "email": u.email,
            "role": _role_label(db, u),
            "initials": initials_of(u.full_name),
        }
        for u in db.scalars(stmt.order_by(User.full_name).limit(50))
    ]


def ui_conversations(db: Session, p: Principal) -> list[dict[str, Any]]:
    out = []
    now = utcnow()
    for c, mine in db.execute(
        select(Conversation, ConversationMember)
        .join(ConversationMember, ConversationMember.conversation_id == Conversation.id)
        .where(ConversationMember.user_id == p.id)
        .order_by(Conversation.last_message_at.desc().nulls_last())
    ).all():
        others = [db.get(User, m.user_id) for m in c.members if m.user_id != p.id]
        others = [o for o in others if o is not None]
        last = db.scalar(select(Message).where(Message.conversation_id == c.id).order_by(Message.sent_at.desc()))
        unread_q = select(func.count()).where(Message.conversation_id == c.id, Message.sender_id != p.id)
        if mine.last_read_at is not None:
            unread_q = unread_q.where(Message.sent_at > mine.last_read_at)
        name = ", ".join(o.full_name for o in others) or "Just you"
        out.append(
            {
                "id": str(c.id),
                "withName": name,
                "subject": c.subject,
                "role": _role_label(db, others[0]) if others else "",
                "initials": initials_of(others[0].full_name) if others else "?",
                "color": AVATAR_COLORS[int(c.id.hex, 16) % len(AVATAR_COLORS)],
                "lastMessage": last.body[:140] if last else "",
                "lastAt": _iso(last.sent_at if last else c.created_at),
                "unread": db.scalar(unread_q) or 0,
                "online": any(o.last_active_at and now - o.last_active_at < timedelta(minutes=5) for o in others),
            }
        )
    return out


def ui_messages(db: Session, p: Principal, conversation_id: uuid.UUID) -> list[dict[str, Any]]:
    m = _member(db, p, conversation_id)
    rows = db.execute(
        select(Message, User.full_name)
        .outerjoin(User, User.id == Message.sender_id)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.sent_at)
        .limit(500)
    ).all()
    m.last_read_at = utcnow()
    db.commit()
    return [
        {
            "id": str(x.id),
            "senderId": str(x.sender_id) if x.sender_id else None,
            "sender": n or "Deleted user",
            "mine": x.sender_id == p.id,
            "body": x.body,
            "at": _iso(x.sent_at),
        }
        for x, n in rows
    ]


def ui_send_message(db: Session, p: Principal, conversation_id: uuid.UUID, body: str) -> dict[str, Any]:
    _member(db, p, conversation_id)
    text_ = body.strip()
    if not text_:
        raise ValidationFailed("Write a message first.")
    now = utcnow()
    msg = Message(conversation_id=conversation_id, sender_id=p.id, body=text_[:5000], sent_at=now)
    db.add(msg)
    c = db.get(Conversation, conversation_id)
    assert c is not None
    c.last_message_at = now
    db.get(ConversationMember, (conversation_id, p.id)).last_read_at = now  # type: ignore[union-attr]
    for mem in c.members:
        if mem.user_id != p.id:
            u = db.get(User, mem.user_id)
            if u is not None:
                realtime.queue_event(db, u.id, {"type": "message", "conversation_id": str(c.id)})
    db.commit()
    return {
        "id": str(msg.id),
        "senderId": str(p.id),
        "sender": p.user.full_name,
        "mine": True,
        "body": msg.body,
        "at": _iso(now),
    }


def ui_start_conversation(
    db: Session, p: Principal, recipient_ids: list[uuid.UUID], subject: str, body: str
) -> dict[str, Any]:
    allowed = {d["id"] for d in ui_directory(db, p)} if any(k in ("student", "parent") for k in p.role_keys) else None
    people = []
    for rid in dict.fromkeys(recipient_ids):
        u = db.get(User, rid)
        if u is None or u.institution_id != p.institution_id or (allowed is not None and str(rid) not in allowed):
            raise ValidationFailed("You can't message that person.", code="RECIPIENT_NOT_ALLOWED")
        people.append(u)
    if not people:
        raise ValidationFailed("Choose at least one recipient.")
    c = Conversation(institution_id=p.institution_id, subject=subject.strip()[:200])
    c.members = [ConversationMember(user_id=p.id)] + [ConversationMember(user_id=u.id) for u in people]
    db.add(c)
    db.flush()
    ui_send_message(db, p, c.id, body)
    return next(x for x in ui_conversations(db, p) if x["id"] == str(c.id))
