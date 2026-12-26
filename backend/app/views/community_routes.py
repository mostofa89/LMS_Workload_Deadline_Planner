"""Announcements and discussions for the web pages (feature 20)"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import Depends
from sqlalchemy.orm import Session

from app.controllers import community as c
from app.controllers.course_access import Principal
from app.database import get_db
from app.views import community_schemas as schemas
from app.views.course_routes import course_caller

Json = dict[str, Any]
P = Depends(course_caller)
DB = Depends(get_db)


def announcements(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.announcements(db, p)


def create_announcement(body: schemas.AnnouncementIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.create_announcement(db, p, body.course_id, body.title, body.body, body.pinned, body.publish_at)
    db.commit()
    return out


def discussions(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.discussions(db, p)


def create_discussion(body: schemas.DiscussionIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.create_discussion(db, p, body.assignment_id, body.title, body.body, body.tags)
    db.commit()
    return out


def reply_discussion(thread_id: uuid.UUID, body: schemas.ReplyIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.reply_discussion(db, p, thread_id, body.text)
    db.commit()
    return out


def like_discussion(thread_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = c.like_discussion(db, p, thread_id)
    db.commit()
    return out


def view_discussion(thread_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = c.view_discussion(db, p, thread_id)
    db.commit()
    return out


def accept_reply(thread_id: uuid.UUID, body: schemas.AcceptReplyIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.accept_reply(db, p, thread_id, body.reply_id)
    db.commit()
    return out
