"""Routes under /audit: the audit log."""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.controllers import (
    queries,
)
from app.controllers.permissions import (
    Principal,
)
from app.database import get_db
from app.security import get_principal
from app.utils import (
    Page,
    PageParams,
    paginate,
)
from app.views.schemas import (
    AuditOut,
)

# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
# Controllers + views: audit log. Full detail for `audit.read`; Helpdesk
# (`audit.read_minimal`) sees only the minimum: what happened, when, and to what.
router = APIRouter(prefix="/audit", tags=["audit"])


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
@router.get("", response_model=Page[AuditOut])
def list_events(
    params: PageParams = Depends(),
    action: str | None = Query(None, max_length=60),
    category: str | None = Query(None, max_length=20),
    target_id: str | None = Query(None, max_length=64),
    actor_id: uuid.UUID | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> Page[AuditOut]:
    stmt, full = queries.audit_events_stmt(
        p, action=action, category=category, target_id=target_id, actor_id=actor_id, since=since, until=until
    )
    rows, total = paginate(db, stmt, params)
    items = []
    for e in rows:
        o = AuditOut(
            id=e.id,
            at=e.at,
            action=e.action,
            category=e.category,
            target_type=e.target_type,
            target_id=e.target_id,
            summary=e.summary,
        )
        if full:
            o.actor_id, o.ip, o.request_id, o.meta = e.actor_id, e.ip, e.request_id, e.meta
        items.append(o)
    return Page(items=items, total=total, limit=params.limit, offset=params.offset)
