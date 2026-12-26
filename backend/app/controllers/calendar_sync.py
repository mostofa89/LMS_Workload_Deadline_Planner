"""Sends a student's deadlines and study blocks to their own calendar (feature 24)."""

from __future__ import annotations

import hashlib
import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.controllers import calendar_providers as providers
from app.controllers.course_access import Principal
from app.controllers.course_queries import audit
from app.controllers.exceptions import AppError, NotFound, PermissionDenied
from app.controllers.queries import student_work_items
from app.controllers.security import (
    constant_time_equals,
    create_jwt_token,
    decode_jwt_token,
    encrypt,
    new_token,
    token_digest,
)
from app.database import utcnow
from app.models import CalendarConnection, CalendarSyncRecord, StudyBlock, User


def _connection_row(c: CalendarConnection) -> dict[str, Any]:
    return {
        "id": c.id,
        "provider": c.provider,
        "status": c.status,
        "simulated": c.simulated,
        "last_sync_at": c.last_sync_at,
        "last_error": c.last_error,
    }


def calendar_connections(db: Session, p: Principal) -> list[dict[str, Any]]:
    return [
        _connection_row(c) for c in db.scalars(select(CalendarConnection).where(CalendarConnection.user_id == p.id))
    ]


def _calendar_owner(p: Principal) -> None:
    if not p.has_self("self.read"):
        raise PermissionDenied("Calendar sync is available for students' own deadlines.")


def calendar_connect_start(p: Principal, provider: str) -> tuple[str, str]:
    """Google's consent URL (live sync) and the browser binder for the state cookie."""
    _calendar_owner(p)
    if provider != "google" or not providers.google_configured():
        raise AppError(
            "This calendar provider isn't set up for live sync.", code="CALENDAR_NOT_CONFIGURED", status_code=501
        )
    state, binder = _new_state(provider, p.id)
    return providers.google_calendar_authorization_url(state), binder


def calendar_connect(
    db: Session, p: Principal, provider: str, code: str, state: str | None, binder: str | None
) -> dict[str, Any]:
    """Live Google once configured (code and browser state checked); otherwise a simulated connection."""
    _calendar_owner(p)
    connection = db.scalar(
        select(CalendarConnection).where(CalendarConnection.user_id == p.id, CalendarConnection.provider == provider)
    )
    if connection is None:
        connection = CalendarConnection(user_id=p.id, provider=provider)
        db.add(connection)
        db.flush()
    if provider == "google" and providers.google_configured():
        _check_state(state, binder, provider, p.id)
        try:
            refresh = providers.google_calendar_exchange(code)
            if connection.simulated:  # simulated event ids mean nothing to Google
                db.execute(delete(CalendarSyncRecord).where(CalendarSyncRecord.connection_id == connection.id))
                connection.external_calendar_id = None
            connection.simulated, connection.access_token_encrypted = False, None
            connection.refresh_token_encrypted = encrypt(refresh)
            google = providers.GoogleCalendarProvider()
            try:
                connection.external_calendar_id = google.ensure_calendar(connection, p.user.timezone)
            finally:
                google.close()
        except providers.CalendarProviderError as exc:
            raise AppError(str(exc), code="CALENDAR_CONNECT_FAILED", status_code=400) from exc
    else:
        connection.simulated, connection.refresh_token_encrypted = True, None
        connection.access_token_encrypted = encrypt(code)
    connection.status, connection.last_error = "active", None
    audit(
        db,
        p,
        "integration.calendar_connected",
        "access",
        f"{provider} calendar connected",
        target_type="calendar_connection",
        target_id=connection.id,
    )
    db.flush()
    return _connection_row(connection)


def _own_connection(db: Session, p: Principal, connection_id: uuid.UUID) -> CalendarConnection:
    connection = db.get(CalendarConnection, connection_id)
    if connection is None or connection.user_id != p.id:
        raise NotFound()
    return connection


def _sync_events(db: Session, user: User) -> list[dict[str, Any]]:
    now = utcnow()
    events = [
        {
            "source_type": "assessment",
            "source_id": it.id,
            "title": f"{it.course_code}: {it.title} due",
            "start": it.due_at - timedelta(minutes=30),
            "end": it.due_at,
            "description": f"{it.kind.title()} for {it.course_code}. Weight {it.weight:g}%.",
        }
        for it in student_work_items(db, [user], now - timedelta(days=30), now + timedelta(days=120))[user.id]
        if it.source == "assessment"
    ]
    events += [
        {
            "source_type": "study_block",
            "source_id": b.id,
            "title": "Study block",
            "start": b.start_at,
            "end": b.end_at,
            "description": "Planned study time.",
        }
        for b in db.scalars(
            select(StudyBlock).where(
                StudyBlock.student_id == user.id, StudyBlock.status == "accepted", StudyBlock.end_at > now
            )
        )
    ]
    return events


def sync_calendar(db: Session, p: Principal, connection_id: uuid.UUID) -> dict[str, Any]:
    """Push deadlines and accepted study blocks; each event has its own record, so work done before a provider
    failure is kept and the failure is reported (not raised)."""
    connection = _own_connection(db, p, connection_id)
    stats: dict[str, Any] = {"simulated": connection.simulated, "created": 0, "updated": 0, "canceled": 0}
    if connection.status != "active":
        return stats
    provider = providers.calendar_provider_for(connection)
    existing = {
        (r.source_type, r.source_id): r
        for r in db.scalars(select(CalendarSyncRecord).where(CalendarSyncRecord.connection_id == connection.id))
    }
    seen = set()
    try:
        for event in _sync_events(db, p.user):
            key = (event["source_type"], event["source_id"])
            seen.add(key)
            digest = hashlib.sha256(
                f"{event['title']}|{event['start'].isoformat()}|{event['end'].isoformat()}|{event['description']}".encode()
            ).hexdigest()
            record_ = existing.get(key)
            if record_ is None:
                external = provider.create_event(connection, event)
                db.add(
                    CalendarSyncRecord(
                        connection_id=connection.id,
                        source_type=key[0],
                        source_id=key[1],
                        external_event_id=external,
                        content_hash=digest,
                    )
                )
                stats["created"] += 1
            elif record_.status == "canceled" or record_.content_hash != digest:
                record_.external_event_id = provider.update_event(connection, record_.external_event_id, event)
                record_.content_hash, record_.status = digest, "synced"
                stats["updated"] += 1
        for key, record_ in existing.items():
            if key not in seen and record_.status != "canceled":
                provider.cancel_event(connection, record_.external_event_id)
                record_.status = "canceled"
                stats["canceled"] += 1
        connection.last_error, connection.last_sync_at = None, utcnow()
    except providers.CalendarProviderError as exc:
        connection.last_error = str(exc)[:300]
        if exc.reconnect:
            connection.status = "error"
        stats["error"] = connection.last_error
    finally:
        provider.close()
    db.flush()
    return stats


def revoke_calendar(db: Session, p: Principal, connection_id: uuid.UUID) -> dict[str, Any]:
    connection = _own_connection(db, p, connection_id)
    provider = providers.calendar_provider_for(connection)
    try:
        provider.revoke(connection)
    finally:
        provider.close()
    connection.status, connection.access_token_encrypted, connection.refresh_token_encrypted = "revoked", None, None
    audit(
        db,
        p,
        "integration.calendar_revoked",
        "access",
        f"{connection.provider} calendar disconnected",
        target_type="calendar_connection",
        target_id=connection.id,
    )
    return _connection_row(connection)


OAUTH_STATE_MINUTES = 10
STATE_PURPOSE = "calendar_state"  # never accepted for signing in


def _new_state(provider: str, user_id: uuid.UUID) -> tuple[str, str]:
    """(signed state, browser binder). Only the binder's digest is in the state, so the state is useless in a
    browser other than the one that started."""
    binder = new_token(24)
    claims = {"prv": provider, "bh": token_digest("oauth:" + binder)}
    return create_jwt_token(user_id, STATE_PURPOSE, timedelta(minutes=OAUTH_STATE_MINUTES), claims), binder


def _check_state(state: str | None, binder: str | None, provider: str, user_id: uuid.UUID) -> None:
    claims = decode_jwt_token(state or "", STATE_PURPOSE)
    if (
        claims is None
        or not binder
        or claims.get("prv") != provider
        or claims.get("sub") != str(user_id)
        or not constant_time_equals(str(claims.get("bh")), token_digest("oauth:" + binder))
    ):
        message = "That attempt expired or didn't start in this browser. Start again."
        raise AppError(message, code="OAUTH_STATE_INVALID", status_code=400)
