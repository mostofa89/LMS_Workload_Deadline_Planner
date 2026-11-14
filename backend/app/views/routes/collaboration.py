"""Routes for project boards, cards, announcements and discussion threads."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.controllers import (
    actions,
    queries,
)
from app.controllers.domains import (
    discussions,
    project_boards,
)
from app.controllers.permissions import (
    Principal,
)
from app.database import get_db
from app.models.models import (
    DiscussionPost,
    User,
)
from app.security import get_principal
from app.utils import (
    NotFound,
    utcnow,
)
from app.views import schemas
from app.views.dependencies import (
    _moderator,
)
from app.views.serializers import (
    _announcement_out,
    _board,
    _card,
    _posts,
    _thread_out,
)

# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
# Controllers: boards, cards, comments, activity; announcements; discussions.
router = APIRouter(tags=["collaboration"])


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@router.get("/boards", response_model=list[schemas.BoardOut])
def boards(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[schemas.BoardOut]:
    return [_board(db, p, b) for b in queries.visible_boards(db, p)]


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@router.post("/boards", response_model=schemas.BoardOut, status_code=201)
def create_board(
    body: schemas.BoardIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.BoardOut:
    b = project_boards.create_board(db, p, body)
    db.commit()
    db.refresh(b)
    return _board(db, p, b)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@router.get("/boards/{board_id}", response_model=schemas.BoardOut)
def get_board(
    board_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.BoardOut:
    return _board(db, p, queries.get_board(db, p, board_id))


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@router.put("/boards/{board_id}/columns", response_model=schemas.BoardOut)
def set_columns(
    board_id: uuid.UUID, body: schemas.ColumnsIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.BoardOut:
    b = project_boards.set_columns(db, p, queries.get_board(db, p, board_id, write=True), body)
    db.commit()
    return _board(db, p, b)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@router.post("/boards/{board_id}/cards", response_model=schemas.CardOut, status_code=201)
def create_card(
    board_id: uuid.UUID, body: schemas.CardIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.CardOut:
    c = project_boards.create_card(db, p, queries.get_board(db, p, board_id, write=True), body)
    db.commit()
    return _card(c)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@router.patch("/cards/{card_id}", response_model=schemas.CardOut)
def update_card(
    card_id: uuid.UUID, body: schemas.CardPatch, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.CardOut:
    c, b = queries._card_and_board(db, p, card_id)
    project_boards.update_card(db, p, b, c, body)
    db.commit()
    return _card(c)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@router.post("/cards/{card_id}/move", response_model=schemas.CardOut)
def move_card(
    card_id: uuid.UUID, body: schemas.MoveIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.CardOut:
    c, b = queries._card_and_board(db, p, card_id)
    project_boards.move_card(db, p, b, c, body.column_id, body.position)
    db.commit()
    return _card(c)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@router.delete("/cards/{card_id}", status_code=204)
def delete_card(card_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> Response:
    actions.delete_card(db, p, card_id)
    db.commit()
    return Response(status_code=204)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@router.get("/cards/{card_id}/comments", response_model=list[schemas.CommentOut])
def comments(
    card_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> list[schemas.CommentOut]:
    return [schemas.CommentOut.model_validate(c, from_attributes=True) for c in queries.card_comments(db, p, card_id)]


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@router.post("/cards/{card_id}/comments", response_model=schemas.CommentOut, status_code=201)
def collaboration_add_comment(
    card_id: uuid.UUID,
    body: schemas.CollaborationCommentIn,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.CommentOut:
    cm = actions.add_card_comment(db, p, card_id, body.body)
    db.commit()
    return schemas.CommentOut.model_validate(cm, from_attributes=True)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
@router.get("/cards/{card_id}/activity", response_model=list[schemas.ActivityOut])
def activity(
    card_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> list[schemas.ActivityOut]:
    return [schemas.ActivityOut.model_validate(a, from_attributes=True) for a in queries.card_activity(db, p, card_id)]


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
@router.get("/announcements", response_model=list[schemas.AnnouncementOut])
def announcements(
    p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> list[schemas.AnnouncementOut]:
    now = utcnow()
    return [_announcement_out(a, now) for a in discussions.visible_announcements(db, p)]


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
@router.post("/announcements", response_model=schemas.AnnouncementOut, status_code=201)
def create_announcement(
    body: schemas.AnnouncementIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.AnnouncementOut:
    a = discussions.create_announcement(
        db, p, body.scope_type, body.scope_id, body.title, body.body, body.pinned, body.publish_at
    )
    db.commit()
    return _announcement_out(a, utcnow())


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
@router.get("/assessments/{assessment_id}/threads", response_model=list[schemas.ThreadOut])
def threads(
    assessment_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> list[schemas.ThreadOut]:
    return [_thread_out(t) for t in queries.visible_threads(db, p, assessment_id)]


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
@router.post("/assessments/{assessment_id}/threads", response_model=schemas.ThreadOut, status_code=201)
def create_thread(
    assessment_id: uuid.UUID,
    body: schemas.ThreadIn,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.ThreadOut:
    t = actions.start_thread(db, p, assessment_id, body.title, body.body)
    db.commit()
    return _thread_out(t)


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
@router.get("/threads/{tid}", response_model=schemas.ThreadOut)
def get_thread(
    tid: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.ThreadOut:
    t = queries._thread(db, p, tid)[0]
    mod = _moderator(db, p, t.assessment_id)
    return schemas.ThreadOut(
        id=t.id,
        assessment_id=t.assessment_id,
        author_id=t.author_id,
        title=t.title,
        body=t.body,
        accepted_post_id=t.accepted_post_id,
        created_at=t.created_at,
        posts=_posts(db, t, mod),
    )


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
@router.post("/threads/{tid}/posts", response_model=schemas.PostOut, status_code=201)
def add_post(
    tid: uuid.UUID, body: schemas.PostIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.PostOut:
    t = queries._thread(db, p, tid)[0]
    post = discussions.add_post(db, p, t, body.body, body.parent_id, body.file_ids)
    db.commit()
    return schemas.PostOut(
        id=post.id,
        parent_id=post.parent_id,
        author_id=post.author_id,
        author_name=p.user.full_name,
        body=post.body,
        hidden=False,
        hidden_reason=None,
        accepted=False,
        created_at=post.created_at,
    )


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
@router.post("/threads/{tid}/accept", response_model=schemas.ThreadOut)
def collaboration_accept(
    tid: uuid.UUID, body: schemas.AcceptIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.ThreadOut:
    t = discussions.accept_answer(db, p, queries._thread(db, p, tid)[0], body.post_id)
    db.commit()
    return get_thread(t.id, p, db)


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
@router.post("/posts/{post_id}/hide", response_model=schemas.PostOut)
def hide(
    post_id: uuid.UUID, body: schemas.HideIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.PostOut:
    post = db.get(DiscussionPost, post_id)
    if post is None:
        raise NotFound()
    discussions.hide_post(db, p, post, body.reason)
    db.commit()
    author = db.get(User, post.author_id)
    return schemas.PostOut(
        id=post.id,
        parent_id=post.parent_id,
        author_id=post.author_id,
        author_name=author.full_name if author else "",
        body=post.body,
        hidden=True,
        hidden_reason=post.hidden_reason,
        accepted=False,
        created_at=post.created_at,
    )
