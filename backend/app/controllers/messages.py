"""Messages between people (feature 20): whom each role may write to, and their conversations."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import timedelta
from typing import Any

from sqlalchemy import func, or_, select, union
from sqlalchemy.orm import Session, selectinload

from app.controllers.course_access import Principal, enrolled_section_ids_stmt
from app.controllers.course_queries import role_keys_by_user
from app.controllers.exceptions import NotFound, ValidationFailed
from app.controllers.formatting import iso
from app.controllers.profile import initials_of
from app.controllers.profile_navigation import ROLE_LABELS, ROLE_PRECEDENCE
from app.controllers.queries import load_users, teaching
from app.database import utcnow
from app.models import AdvisorAssignment, Conversation, ConversationMember, GuardianLink, Message, User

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
