"""HTTP endpoints for F20"""

from __future__ import annotations

import uuid
from fastapi import Depends, Query
from sqlalchemy.orm import Session

from app.controllers import discussions
from app.database import get_db
from app.views.discussions_schemas import (
    AnnouncementCreate,
    AnnouncementUpdate,
    ReplyCreate,
    ReplyModerate,
    ThreadCreate,
)
from app.views.helpers import get_principal
from app.views.schemas import Principal


def post_announcement(
    data: AnnouncementCreate,
    db: Session = Depends(get_db),
    p: Principal = Depends(get_principal),
):
    return discussions.create_announcement(db, data, p)


def get_announcements(
    scope_type: str | None = Query(default=None),
    scope_id: uuid.UUID | None = Query(default=None),
    include_scheduled: bool = Query(default=False),
    db: Session = Depends(get_db),
    p: Principal = Depends(get_principal),
):
    return discussions.list_announcements(db, p, scope_type, scope_id, include_scheduled)


def patch_announcement(
    announcement_id: uuid.UUID,
    data: AnnouncementUpdate,
    db: Session = Depends(get_db),
    p: Principal = Depends(get_principal),
):
    return discussions.update_announcement(db, announcement_id, data, p)


def post_thread(
    assessment_id: uuid.UUID,
    data: ThreadCreate,
    db: Session = Depends(get_db),
    p: Principal = Depends(get_principal),
):
    return discussions.create_thread(db, assessment_id, data, p)


def get_threads(
    assessment_id: uuid.UUID,
    db: Session = Depends(get_db),
    p: Principal = Depends(get_principal),
):
    return discussions.list_threads(db, assessment_id, p)


def post_reply(
    thread_id: uuid.UUID,
    data: ReplyCreate,
    db: Session = Depends(get_db),
    p: Principal = Depends(get_principal),
):
    return discussions.create_reply(db, thread_id, data, p)


def get_replies(
    thread_id: uuid.UUID,
    db: Session = Depends(get_db),
    p: Principal = Depends(get_principal),
):
    return discussions.list_replies(db, thread_id, p)


def patch_accept_answer(
    reply_id: uuid.UUID,
    db: Session = Depends(get_db),
    p: Principal = Depends(get_principal),
):
    return discussions.accept_answer(db, reply_id, p)


def patch_moderate_reply(
    reply_id: uuid.UUID,
    data: ReplyModerate,
    db: Session = Depends(get_db),
    p: Principal = Depends(get_principal),
):
    return discussions.moderate_reply(db, reply_id, data, p)
