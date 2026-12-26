"""HTTP endpoints for F20"""

from __future__ import annotations

import uuid
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.controllers import discussions
from app.database import get_db
from app.views.discussions_schemas import (
    AnnouncementCreate,
    AnnouncementOut,
    AnnouncementUpdate,
    ReplyCreate,
    ReplyModerate,
    ReplyOut,
    ThreadCreate,
    ThreadOut,
)
from app.views.helpers import get_principal
from app.views.schemas import Principal

discussions_router = APIRouter(prefix="/community", tags=["F20 announcements & discussions"])


@discussions_router.post(
    "/announcements", response_model=AnnouncementOut, status_code=status.HTTP_201_CREATED
)
def post_announcement(
    data: AnnouncementCreate,
    db: Session = Depends(get_db),
    p: Principal = Depends(get_principal),
):
    return discussions.create_announcement(db, data, p)


@discussions_router.get("/announcements", response_model=list[AnnouncementOut])
def get_announcements(
    scope_type: str | None = Query(default=None),
    scope_id: uuid.UUID | None = Query(default=None),
    include_scheduled: bool = Query(default=False),
    db: Session = Depends(get_db),
    p: Principal = Depends(get_principal),
):
    return discussions.list_announcements(db, p, scope_type, scope_id, include_scheduled)


@discussions_router.patch(
    "/announcements/{announcement_id}", response_model=AnnouncementOut
)
def patch_announcement(
    announcement_id: uuid.UUID,
    data: AnnouncementUpdate,
    db: Session = Depends(get_db),
    p: Principal = Depends(get_principal),
):
    return discussions.update_announcement(db, announcement_id, data, p)


@discussions_router.post(
    "/assessments/{assessment_id}/threads",
    response_model=ThreadOut,
    status_code=status.HTTP_201_CREATED,
)
def post_thread(
    assessment_id: uuid.UUID,
    data: ThreadCreate,
    db: Session = Depends(get_db),
    p: Principal = Depends(get_principal),
):
    return discussions.create_thread(db, assessment_id, data, p)


@discussions_router.get(
    "/assessments/{assessment_id}/threads", response_model=list[ThreadOut]
)
def get_threads(
    assessment_id: uuid.UUID,
    db: Session = Depends(get_db),
    p: Principal = Depends(get_principal),
):
    return discussions.list_threads(db, assessment_id, p)


@discussions_router.post(
    "/threads/{thread_id}/replies",
    response_model=ReplyOut,
    status_code=status.HTTP_201_CREATED,
)
def post_reply(
    thread_id: uuid.UUID,
    data: ReplyCreate,
    db: Session = Depends(get_db),
    p: Principal = Depends(get_principal),
):
    return discussions.create_reply(db, thread_id, data, p)


@discussions_router.get("/threads/{thread_id}/replies", response_model=list[ReplyOut])
def get_replies(
    thread_id: uuid.UUID,
    db: Session = Depends(get_db),
    p: Principal = Depends(get_principal),
):
    return discussions.list_replies(db, thread_id, p)


@discussions_router.patch("/replies/{reply_id}/accept", response_model=ReplyOut)
def patch_accept_answer(
    reply_id: uuid.UUID,
    db: Session = Depends(get_db),
    p: Principal = Depends(get_principal),
):
    return discussions.accept_answer(db, reply_id, p)


@discussions_router.patch("/replies/{reply_id}/moderate", response_model=ReplyOut)
def patch_moderate_reply(
    reply_id: uuid.UUID,
    data: ReplyModerate,
    db: Session = Depends(get_db),
    p: Principal = Depends(get_principal),
):
    return discussions.moderate_reply(db, reply_id, data, p)
