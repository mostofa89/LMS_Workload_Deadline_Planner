"""Routes under /support: support tickets."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.controllers import (
    queries,
)
from app.controllers.domains import (
    role_dashboards,
    support,
)
from app.controllers.permissions import (
    Principal,
)
from app.database import get_db
from app.security import get_principal
from app.utils import (
    Page,
    PageParams,
)
from app.views import schemas
from app.views.serializers import (
    _support_out,
)

# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
# Support ticket routes.
router = APIRouter(prefix="/support", tags=["support"])


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
@router.post("/tickets", response_model=schemas.TicketOut, status_code=201)
def create_ticket(
    body: schemas.TicketIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.TicketOut:
    t = support.support_create(db, p, body)
    db.commit()
    db.refresh(t)
    return _support_out(db, p, t)


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
@router.get("/tickets", response_model=Page[schemas.TicketOut])
def list_tickets(
    params: PageParams = Depends(),
    status: str | None = Query(None, pattern="^(active|open|in_progress|waiting|resolved|closed)$"),
    category: str | None = Query(None, max_length=20),
    mine: bool = False,
    assigned_to_me: bool = False,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> Page[schemas.TicketOut]:
    rows, total = support.list_tickets(
        db, p, params, status=status, category=category, mine_only=mine, assigned_to_me=assigned_to_me
    )
    return Page(
        items=[_support_out(db, p, t, with_events=False) for t in rows],
        total=total,
        limit=params.limit,
        offset=params.offset,
    )


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
@router.get("/tickets/stats", response_model=schemas.TicketStats)
def ticket_stats(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> schemas.TicketStats:
    return schemas.TicketStats(**role_dashboards.stats(db, p))


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
@router.get("/tickets/{ticket_id}", response_model=schemas.TicketOut)
def get_ticket(
    ticket_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.TicketOut:
    return _support_out(db, p, queries.get_ticket(db, p, ticket_id))


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
@router.patch("/tickets/{ticket_id}", response_model=schemas.TicketOut)
def patch_ticket(
    ticket_id: uuid.UUID,
    body: schemas.TicketPatch,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.TicketOut:
    t = support.support_update(db, p, queries.get_ticket(db, p, ticket_id), body)
    db.commit()
    db.refresh(t)
    return _support_out(db, p, t)


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
@router.post("/tickets/{ticket_id}/comments", response_model=schemas.TicketOut, status_code=201)
def support_add_comment(
    ticket_id: uuid.UUID,
    body: schemas.SupportCommentIn,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.TicketOut:
    t = support.comment(db, p, queries.get_ticket(db, p, ticket_id), body.body, body.internal)
    db.commit()
    db.refresh(t)
    return _support_out(db, p, t)
