"""Routes for file upload/download, calendar connections, ICS export and the AI workload summary."""

from __future__ import annotations

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Form, Request, Response, UploadFile
from sqlalchemy.orm import Session

from app.config import get_settings
from app.controllers import (
    permissions,
    queries,
)
from app.controllers.domains import (
    deadline_calendar,
    workload,
)
from app.controllers.permissions import (
    Principal,
)
from app.controllers.providers import calendar as calendar_provider
from app.controllers.services import calendar as calendar_sync
from app.controllers.services import storage
from app.database import get_db
from app.models.models import (
    StoredFile,
)
from app.security import get_principal
from app.utils import (
    NotFound,
    PermissionDenied,
)
from app.views import schemas
from app.views.dependencies import (
    _conn,
)
from app.views.schemas import (
    AISuggestionOut,
    ConnectIn,
    ConnectionOut,
    FileOut,
)
from app.views.sessions import (
    OAUTH_CAL_COOKIE,
    _set_oauth_cookie,
)

# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
# Controllers + views: file upload/download, calendar connections & sync, AI suggestions.
router = APIRouter(tags=["integrations"])


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
@router.post("/files", response_model=FileOut, status_code=201)
async def upload(
    purpose: Literal["submission", "extension", "card", "post", "assessment"] = Form(...),
    file: UploadFile = File(...),
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> FileOut:
    data = await file.read(get_settings().max_upload_mb * 1024 * 1024 + 1)
    f = storage.save(db, p.id, purpose, file.filename or "upload", data)
    db.commit()
    return FileOut.model_validate(f, from_attributes=True)


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
@router.get("/files/{file_id}")
def integrations_download(
    file_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> Response:
    f = db.get(StoredFile, file_id)
    if f is None or not permissions.can_download(db, p, f):
        raise NotFound()
    safe = "".join(c for c in f.original_name if c.isalnum() or c in "._- ")[:100] or "file"
    return Response(
        storage.read(f),
        media_type=f.content_type,
        headers={"Content-Disposition": f'attachment; filename="{safe}"', "X-Content-Type-Options": "nosniff"},
    )


# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
@router.post("/ai/workload-summary", response_model=AISuggestionOut)
def ai_summary(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> AISuggestionOut:
    if not p.has_self("self.read"):
        raise PermissionDenied()
    out = workload.workload_summary(db, p.user)
    db.commit()
    return AISuggestionOut(**out)


# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
@router.get("/calendar-connections", response_model=list[ConnectionOut])
def connections(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[ConnectionOut]:
    return [ConnectionOut.model_validate(c, from_attributes=True) for c in queries.my_calendar_connections(db, p)]


# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
@router.get("/calendar-providers", response_model=list[schemas.CalendarProviderOut])
def calendar_providers(_: Principal = Depends(get_principal)) -> list[schemas.CalendarProviderOut]:
    """Which calendars can be connected, and whether each is live or simulated in this deployment."""
    return [schemas.CalendarProviderOut(**c) for c in calendar_provider.calendar_providers()]


# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
@router.post("/calendar-connections/{provider}/start", response_model=schemas.OAuthStartOut)
def calendar_connect_start(
    provider: Literal["google", "microsoft"], response: Response, p: Principal = Depends(get_principal)
) -> schemas.OAuthStartOut:
    """Begins a live calendar connection: returns the provider's consent URL."""
    if not p.has_self("self.read"):
        raise PermissionDenied("Calendar sync is available for students' own deadlines.")
    url, binder = deadline_calendar.calendar_connect_start(p, provider)
    _set_oauth_cookie(response, OAUTH_CAL_COOKIE, binder)
    return schemas.OAuthStartOut(url=url)


# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
@router.post("/calendar-connections", response_model=ConnectionOut, status_code=201)
def connect(
    body: ConnectIn,
    request: Request,
    response: Response,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> ConnectionOut:
    if not p.has_self("self.read"):
        raise PermissionDenied("Calendar sync is available for students' own deadlines.")
    conn = deadline_calendar.calendar_connect(
        db, p, body.provider, body.authorization_code, body.state, request.cookies.get(OAUTH_CAL_COOKIE)
    )
    db.commit()
    response.delete_cookie(OAUTH_CAL_COOKIE, path="/api/v1", domain=get_settings().cookie_domain)
    return ConnectionOut.model_validate(conn, from_attributes=True)


# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
@router.post("/calendar-connections/{cid}/sync")
def sync_now(cid: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Pushes deadlines to the connected calendar. A provider failure is reported in `error` (and on
    the connection) with whatever was synced before it kept."""
    conn = _conn(db, p, cid)
    stats = calendar_sync.sync(db, conn)
    db.commit()
    return {"simulated": conn.simulated, **stats}


# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
@router.post("/calendar-connections/{cid}/revoke", response_model=ConnectionOut)
def integrations_revoke(
    cid: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> ConnectionOut:
    c = _conn(db, p, cid)
    calendar_sync.revoke(db, c)
    db.commit()
    return ConnectionOut.model_validate(c, from_attributes=True)
