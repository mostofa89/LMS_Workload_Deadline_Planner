"""Real-time event bus: queue events in a transaction and publish them to Redis after commit.

Importing this module registers the SQLAlchemy after_commit / after_rollback hooks.
"""

from __future__ import annotations

import json
import logging
import uuid
from typing import Any

from sqlalchemy import event
from sqlalchemy.orm import Session

# Real-time events over WebSockets, fanned out with Redis pub/sub.
#
# Producers call `queue_event(db, user_id, event)` inside a transaction. The
# event is published to `lms:user:<id>` only after that transaction commits
# (never for rolled-back work). Each API process subscribes per connected
# socket, so any replica can deliver to any user.
#
# Events carry identifiers and display text the recipient may already see in
# their notification list - never tokens or other users' data.
log = logging.getLogger("app.realtime")


def publish_now(user_id: uuid.UUID | str, payload: dict[str, Any]) -> bool:
    from app.controllers.tasks import redis_conn

    try:
        redis_conn().publish(channel(user_id), json.dumps(payload, default=str))
        return True
    except Exception as exc:  # noqa: BLE001 - best effort; the notification is already stored
        log.warning("realtime_publish_failed", extra={"error_type": type(exc).__name__})
        return False


@event.listens_for(Session, "after_commit")
def _after_commit(session: Session) -> None:
    pending = session.info.pop(_KEY, None)
    for uid, payload in pending or []:
        publish_now(uid, payload)


@event.listens_for(Session, "after_rollback")
def _after_rollback(session: Session) -> None:
    # A rollback of the outer transaction discards events for work that never happened.
    if not session.in_transaction():
        session.info.pop(_KEY, None)


_KEY = "realtime_events"


def channel(user_id: uuid.UUID | str) -> str:
    return f"lms:user:{user_id}"


def queue_event(db: Session, user_id: uuid.UUID, payload: dict[str, Any]) -> None:
    db.info.setdefault(_KEY, []).append((str(user_id), payload))
