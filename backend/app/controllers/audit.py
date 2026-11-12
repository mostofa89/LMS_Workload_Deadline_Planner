"""Audit trail. Writes join the caller's transaction, so an action and its record commit together."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.models import Record


def record(
    db: Session,
    action: str,
    *,
    category: str = "general",
    actor_id: uuid.UUID | None = None,
    institution_id: uuid.UUID | None = None,
    target_type: str | None = None,
    target_id: uuid.UUID | None = None,
    summary: str = "",
    ip: str | None = None,
    meta: dict[str, Any] | None = None,
) -> Record:
    """Never put passwords, tokens or codes in `summary` or `meta`."""
    rec = Record(
        category=category,
        action=action,
        actor_id=actor_id,
        institution_id=institution_id,
        target_type=target_type,
        target_id=target_id,
        summary=summary[:500],
        ip=ip,
        meta=meta or {},
    )
    db.add(rec)
    return rec
