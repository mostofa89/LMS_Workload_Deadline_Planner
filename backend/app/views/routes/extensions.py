"""Routes under /extensions: the deadline extension workflow."""

from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.controllers import (
    actions,
    queries,
)
from app.controllers.domains import (
    extensions,
)
from app.controllers.permissions import (
    Principal,
    can_view,
)
from app.database import get_db
from app.models.models import (
    Assessment,
    StoredFile,
)
from app.security import get_principal, require
from app.utils import (
    NotFound,
    Page,
    PageParams,
    PermissionDenied,
    paginate,
)
from app.views import schemas
from app.views.dependencies import (
    DB,
    J,
    P,
    _get,
)
from app.views.serializers import (
    _extensions_out,
)

# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
# Controllers: extension requests, decisions, counter-offers, withdrawals,
# disputes; redacted Helpdesk dispute view.
router = APIRouter(prefix="/extensions", tags=["extensions"])


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
@router.post("", response_model=schemas.ExtensionOut, status_code=201)
def extensions_create(
    body: schemas.ExtensionRequestIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.ExtensionOut:
    a = db.get(Assessment, body.assessment_id)
    if a is None or not can_view(db, p, a):
        raise NotFound()
    for fid in body.file_ids:
        f = db.get(StoredFile, fid)
        if f is None or f.owner_id != p.id:
            raise PermissionDenied("Attach files you uploaded yourself.")
    r = extensions.request(db, p, a, body.reason, body.requested_due_at, body.file_ids)
    db.commit()
    return _extensions_out(db, r)


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
@router.get("", response_model=Page[schemas.ExtensionOut])
def list_requests(
    params: PageParams = Depends(),
    scope: Literal["mine", "review"] = "mine",
    status: str | None = None,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> Page[schemas.ExtensionOut]:
    rows, total = paginate(db, queries.extension_requests_stmt(p, scope, status), params)
    return Page(items=[_extensions_out(db, r) for r in rows], total=total, limit=params.limit, offset=params.offset)


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
@router.get("/disputes", response_model=Page[schemas.ExtensionOut])
def disputes(
    params: PageParams = Depends(), p: Principal = Depends(require("support.read")), db: Session = Depends(get_db)
) -> Page[schemas.ExtensionOut]:
    """Helpdesk: read-only, reason and attachments redacted."""
    rows, total = paginate(db, queries.disputes_stmt(p), params)
    actions.record_disputes_viewed(db, p, len(rows))
    db.commit()
    return Page(
        items=[_extensions_out(db, r, redact_reason=True) for r in rows],
        total=total,
        limit=params.limit,
        offset=params.offset,
    )


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
@router.get("/{rid}", response_model=schemas.ExtensionOut)
def extensions_get_one(
    rid: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.ExtensionOut:
    return _extensions_out(db, _get(db, p, rid))


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
@router.post("/{rid}/decision", response_model=schemas.ExtensionOut)
def decide(
    rid: uuid.UUID, body: schemas.DecisionIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.ExtensionOut:
    r = extensions.decide(db, p, _get(db, p, rid), body.action, body.comment, body.counter_due_at)
    db.commit()
    return _extensions_out(db, r)


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
@router.post("/{rid}/counter-response", response_model=schemas.ExtensionOut)
def counter_response(
    rid: uuid.UUID,
    body: schemas.CounterResponseIn,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.ExtensionOut:
    r = extensions.respond_counter(db, p, _get(db, p, rid), body.accept, body.comment)
    db.commit()
    return _extensions_out(db, r)


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
@router.post("/{rid}/withdraw", response_model=schemas.ExtensionOut)
def withdraw(
    rid: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.ExtensionOut:
    r = extensions.withdraw(db, p, _get(db, p, rid))
    db.commit()
    return _extensions_out(db, r)


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
@router.post("/{rid}/dispute", response_model=schemas.ExtensionOut)
def dispute(
    rid: uuid.UUID,
    body: schemas.ExtensionsCommentIn,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.ExtensionOut:
    r = extensions.dispute(db, p, _get(db, p, rid), body.comment)
    db.commit()
    return _extensions_out(db, r)


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
@router.post("/{rid}/advise")
def extension_advise(rid: uuid.UUID, body: schemas.ExtensionReviewIn, p: Principal = P, db: Session = DB) -> J:
    """F7 — an Academic Advisor or the Help Desk records a review on an extension request (no decision)."""
    out = extensions.ui_advise_extension(db, p, rid, body.recommendation, body.comment)
    db.commit()
    return out
