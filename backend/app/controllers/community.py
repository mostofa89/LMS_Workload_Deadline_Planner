"""Announcements, discussions and messages on the web pages (feature 20)."""

from __future__ import annotations

import re
import uuid
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session, selectinload

from app.controllers.assessments import active_students
from app.controllers.course_access import (
    Principal,
    assessment_or_404,
    can_on_section,
    can_view_assessment,
    enrolled_section_ids_stmt,
    principal_of,
    readable_section_ids_stmt,
    require_section,
    section_ctx,
)
from app.controllers.course_queries import audit, user_by_email
from app.controllers.exceptions import Conflict, NotFound, PermissionDenied, ValidationFailed
from app.controllers.formatting import iso
from app.controllers.queries import teaching, user_names
from app.controllers.reminders import notify, notify_many
from app.database import utcnow
from app.models import (
    Announcement,
    Assessment,
    Cohort,
    Course,
    DiscussionLike,
    DiscussionReply,
    DiscussionThread,
    Section,
)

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
