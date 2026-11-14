"""Routes for notifications, the developer outbox and the realtime WebSocket."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Response, WebSocket
from sqlalchemy.orm import Session

from app.config import get_settings
from app.controllers import (
    actions,
    queries,
)
from app.controllers.domains import (
    notifications,
)
from app.controllers.permissions import (
    Principal,
)
from app.controllers.providers.realtime import channel
from app.database import get_db
from app.models.models import (
    Notification,
)
from app.security import get_principal
from app.utils import (
    NotFound,
    Page,
    PageParams,
    paginate,
    utcnow,
)
from app.views.schemas import (
    AlertOut,
    DeliveryOut,
    NotificationOut,
    OutboxItem,
    UnreadOut,
)
from app.views.sessions import (
    WS_AUTH_TIMEOUT,
    WS_RECHECK_SECONDS,
    _safe_close,
    _ws_authenticate,
)

# Feature F3 / FR-03 — Profile and Notification Preferences (Owner: Member 1)
# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
# Feature F18 / FR-18 — Escalation Alerts (Owner: Member 4)
# Controllers + views: notification center, delivery status, dev outbox, alerts.
router = APIRouter(tags=["notifications"])


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
@router.get("/notifications", response_model=Page[NotificationOut])
def list_notifications(
    params: PageParams = Depends(),
    unread_only: bool = False,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> Page[NotificationOut]:
    rows, total = paginate(db, queries.notifications_stmt(p, unread_only), params)
    deliveries = queries.deliveries_by_notification(db, [n.id for n in rows])
    items = [
        NotificationOut(
            id=n.id,
            kind=n.kind,
            title=n.title,
            body=n.body,
            why=n.why,
            data=n.data,
            created_at=n.created_at,
            read_at=n.read_at,
            deliveries=[DeliveryOut.model_validate(d, from_attributes=True) for d in deliveries.get(n.id, [])],
        )
        for n in rows
    ]
    return Page(items=items, total=total, limit=params.limit, offset=params.offset)


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
@router.get("/notifications/unread-count", response_model=UnreadOut)
def unread(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> UnreadOut:
    return UnreadOut(unread=queries.unread_count(db, p))


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
@router.post("/notifications/{nid}/read", status_code=204)
def mark_read(nid: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> Response:
    n = db.get(Notification, nid)
    if n is None or n.user_id != p.id:
        raise NotFound()
    n.read_at = n.read_at or utcnow()
    db.commit()
    return Response(status_code=204)


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
@router.post("/notifications/read-all", response_model=UnreadOut)
def mark_all(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> UnreadOut:
    actions.mark_all_notifications_read(db, p)
    db.commit()
    return UnreadOut(unread=0)


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
@router.get("/dev/outbox", response_model=list[OutboxItem])
def dev_outbox(
    limit: int = Query(20, le=100), p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> list[OutboxItem]:
    """Development only, own messages only: shows simulated deliveries so you
    can follow sign-in codes and reset links locally. 404 in production."""
    return [OutboxItem.model_validate(d, from_attributes=True) for d in queries.dev_outbox(db, p, limit)]


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
@router.websocket("/ws")
async def realtime(websocket: WebSocket) -> None:
    """Real-time notifications. Protocol:
    1. Connect (the Origin must be an allowed origin - blocks cross-site use).
    2. Within 5 s send {"type": "auth", "token": "<access token>"}. Tokens are
       never put in the URL, so they don't land in proxy logs.
    3. Receive {"type": "ready"}, then {"type": "notification", ...} events.
       Send {"type": "ping"} for {"type": "pong"}.
    The server closes with 4401 when the token expires or the session is
    revoked (re-checked every 60 s); clients reconnect with a fresh token."""
    import asyncio
    import contextlib
    import json
    import time

    import redis.asyncio as aioredis
    from starlette.concurrency import run_in_threadpool
    from starlette.websockets import WebSocketDisconnect

    origin = websocket.headers.get("origin")
    if origin is not None and origin not in get_settings().allowed_origins:
        await _safe_close(websocket, 4403)
        return
    await websocket.accept()
    try:
        first = await asyncio.wait_for(websocket.receive_json(), timeout=WS_AUTH_TIMEOUT)
    except WebSocketDisconnect:
        return  # client left before authenticating
    except (TimeoutError, json.JSONDecodeError, KeyError):
        await _safe_close(websocket, 4401)
        return
    token = first.get("token") if isinstance(first, dict) and first.get("type") == "auth" else None
    auth = await run_in_threadpool(_ws_authenticate, str(token)[:4096]) if token else None
    if auth is None:
        await _safe_close(websocket, 4401)
        return
    user_id, exp = auth
    r = aioredis.from_url(get_settings().redis_url)
    pubsub = r.pubsub()
    try:
        await pubsub.subscribe(channel(user_id))
    except Exception:  # noqa: BLE001 - Redis down: tell the client to fall back to polling
        await websocket.send_json({"type": "unavailable"})
        await _safe_close(websocket, 1011)
        await r.aclose()
        return
    await websocket.send_json({"type": "ready"})
    last_check = time.monotonic()

    async def client_loop() -> None:
        while True:
            msg = await websocket.receive_json()
            if isinstance(msg, dict) and msg.get("type") == "ping":
                await websocket.send_json({"type": "pong"})

    client = asyncio.create_task(client_loop())
    try:
        while not client.done():
            m = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
            if m and m.get("type") == "message":
                await websocket.send_text(m["data"].decode() if isinstance(m["data"], bytes) else str(m["data"]))
            now = time.monotonic()
            if time.time() >= exp:
                await _safe_close(websocket, 4401)
                break
            if now - last_check >= WS_RECHECK_SECONDS:
                last_check = now
                if await run_in_threadpool(_ws_authenticate, str(token)) is None:
                    await _safe_close(websocket, 4401)
                    break
    except (WebSocketDisconnect, RuntimeError):
        pass  # peer disconnected mid-send
    finally:
        client.cancel()
        with contextlib.suppress(asyncio.CancelledError, WebSocketDisconnect, RuntimeError):
            await client
        await pubsub.unsubscribe()
        await pubsub.aclose()
        await r.aclose()


# Feature F18 / FR-18 — Escalation Alerts (Owner: Member 4)
@router.get("/alerts", response_model=list[AlertOut])
def alerts(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[AlertOut]:
    """Alerts are visible only to the recipients they were addressed to."""
    return [
        AlertOut.model_validate(a, from_attributes=True).model_copy(update={"student_name": name})
        for a, name in notifications.alerts_for(db, p)
    ]


# Feature F18 / FR-18 — Escalation Alerts (Owner: Member 4)
@router.post("/alerts/{aid}/acknowledge", response_model=AlertOut)
def ack(aid: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> AlertOut:
    a, name = notifications.acknowledge_alert(db, p, aid)
    db.commit()
    return AlertOut.model_validate(a, from_attributes=True).model_copy(update={"student_name": name})
