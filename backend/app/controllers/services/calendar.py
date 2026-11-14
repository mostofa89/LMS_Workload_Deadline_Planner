"""Calendar sync service: a student's deadline events, external calendar connections and incremental sync."""

# Calendar integration (ADR-0007).
#
# - ICS export: real (RFC 5545 text, escaping and line folding), served only
#   to the authenticated owner. No secret-URL feeds.
# - Google Calendar: live adapter (Calendar API v3) once Google credentials are set; events go only
#   into a dedicated "WorkloadHub deadlines" calendar the app creates. Without credentials it falls
#   back to the simulated adapter. Covered by tests with a stand-in transport; not yet exercised
#   against live Google from this codebase.
# - Microsoft: **Simulated** adapter.
# - Sync logic (create/update/cancel, duplicate prevention via a unique sync record, revocation,
#   status) is shared by both adapters.

from __future__ import annotations

import hashlib
from datetime import timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.controllers import queries
from app.controllers.providers.calendar import (
    GOOGLE_CALENDAR_SCOPE,
    CalendarProviderError,
    GoogleCalendarProvider,
    cal_log,
    google_calendar_redirect_uri,
    provider_for,
)
from app.controllers.providers.sso import (
    GOOGLE_TOKEN_URL,
    SsoFailed,
    SsoNotConfigured,
    _token_request,
    google_configured,
)
from app.controllers.queries import join_section_course
from app.models.models import (
    Assessment,
    CalendarConnection,
    CalendarSyncRecord,
    Course,
    Enrollment,
    Section,
    StudyBlock,
    User,
)
from app.security import encrypt
from app.utils import utcnow


# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
def student_events(db: Session, p: Any, horizon_days: int = 120) -> list[dict[str, Any]]:
    user: User = p.user if hasattr(p, "user") else p
    now = utcnow()
    rows = db.execute(
        join_section_course(select(Assessment, Course.code))
        .join(
            Enrollment,
            (Enrollment.section_id == Section.id)
            & (Enrollment.student_id == user.id)
            & (Enrollment.status == "active"),
        )
        .where(
            Assessment.state == "published",
            Assessment.canceled_at.is_(None),
            Assessment.due_at >= now - timedelta(days=30),
            Assessment.due_at < now + timedelta(days=horizon_days),
        )
    ).all()
    ov = queries.overrides_for_student(db, user.id, [a.id for a, _ in rows])
    events = []
    for a, code in rows:
        due = max(a.due_at, ov[a.id]) if a.id in ov else a.due_at
        events.append(
            {
                "source_type": "assessment",
                "source_id": a.id,
                "title": f"{code}: {a.title} due",
                "start": due - timedelta(minutes=30),
                "end": due,
                "description": f"{a.kind.title()} for {code}. Weight {float(a.weight):g}%.",
            }
        )
    for b in db.scalars(
        select(StudyBlock).where(
            StudyBlock.student_id == user.id, StudyBlock.status == "accepted", StudyBlock.end_at > now
        )
    ):
        events.append(
            {
                "source_type": "study_block",
                "source_id": b.id,
                "title": "Study block",
                "start": b.start_at,
                "end": b.end_at,
                "description": "Planned study time.",
            }
        )
    return events


# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
def connect(db: Session, user: User, provider: str, token: str) -> CalendarConnection:
    """Simulated connection: records a connection without contacting any provider."""
    conn = db.scalar(
        select(CalendarConnection).where(CalendarConnection.user_id == user.id, CalendarConnection.provider == provider)
    )
    if conn is None:
        conn = CalendarConnection(user_id=user.id, provider=provider)
        db.add(conn)
    conn.access_token_encrypted = encrypt(token)
    conn.refresh_token_encrypted = None
    conn.status, conn.simulated, conn.last_error = "active", True, None
    db.flush()
    return conn


# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
def connect_google(db: Session, user: User, code: str) -> CalendarConnection:
    """Live Google connection: trade the authorization code for a refresh token and make sure the
    dedicated WorkloadHub calendar exists. The caller commits."""
    s = get_settings()
    if not google_configured() or s.google_client_secret is None:
        raise SsoNotConfigured("google")
    try:
        body = _token_request(
            GOOGLE_TOKEN_URL,
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": google_calendar_redirect_uri(),
                "client_id": str(s.google_client_id),
                "client_secret": s.google_client_secret.get_secret_value(),
            },
        )
    except SsoFailed as exc:
        raise CalendarProviderError("Google didn't accept the connection. Start again from Settings.") from exc
    refresh = str(body.get("refresh_token") or "")
    if GOOGLE_CALENDAR_SCOPE not in str(body.get("scope") or "").split():
        raise CalendarProviderError("Calendar access wasn't granted. Connect again and allow calendar access.")
    if not refresh:
        raise CalendarProviderError(
            "Google didn't grant ongoing access. Remove WorkloadHub under your Google Account's "
            "third-party access, then connect again."
        )
    conn = db.scalar(
        select(CalendarConnection).where(CalendarConnection.user_id == user.id, CalendarConnection.provider == "google")
    )
    if conn is None:
        conn = CalendarConnection(user_id=user.id, provider="google")
        db.add(conn)
    elif conn.simulated:
        # Moving from the simulated adapter: its fake event ids mean nothing to Google.
        db.flush()
        db.execute(delete(CalendarSyncRecord).where(CalendarSyncRecord.connection_id == conn.id))
        conn.external_calendar_id = None
    conn.simulated = False
    conn.access_token_encrypted = None
    conn.refresh_token_encrypted = encrypt(refresh)
    prov = GoogleCalendarProvider()
    try:
        conn.external_calendar_id = prov.ensure_calendar(conn, user.timezone)
    finally:
        prov.close()
    conn.status, conn.last_error = "active", None
    db.flush()
    return conn


def _hash(ev: dict[str, Any]) -> str:
    return hashlib.sha256(
        f"{ev['title']}|{ev['start'].isoformat()}|{ev['end'].isoformat()}|{ev['description']}".encode()
    ).hexdigest()


# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
def sync(db: Session, conn: CalendarConnection) -> dict[str, Any]:
    """Push the user's deadlines and study blocks to the connected calendar. Work done before a
    provider failure is kept (each event has its own record), and the failure is reported in
    `error` and on the connection instead of being raised, so the caller can still commit."""
    stats: dict[str, Any] = {"created": 0, "updated": 0, "canceled": 0}
    if conn.status != "active":
        return stats
    user = db.get(User, conn.user_id)
    assert user is not None
    prov = provider_for(conn)
    events = student_events(db, user)
    existing = {
        (r.source_type, r.source_id): r
        for r in db.scalars(select(CalendarSyncRecord).where(CalendarSyncRecord.connection_id == conn.id))
    }
    seen = set()
    try:
        for ev in events:
            key = (ev["source_type"], ev["source_id"])
            seen.add(key)
            h = _hash(ev)
            rec = existing.get(key)
            if rec is None:
                ext = prov.create_event(conn, ev)
                db.add(
                    CalendarSyncRecord(
                        connection_id=conn.id,
                        source_type=key[0],
                        source_id=key[1],
                        external_event_id=ext,
                        content_hash=h,
                    )
                )
                stats["created"] += 1
            elif rec.status == "canceled" or rec.content_hash != h:
                rec.external_event_id = prov.update_event(conn, rec.external_event_id, ev)
                rec.content_hash, rec.status = h, "synced"
                stats["updated"] += 1
        for key, rec in existing.items():
            if key not in seen and rec.status != "canceled":
                prov.cancel_event(conn, rec.external_event_id)
                rec.status = "canceled"
                stats["canceled"] += 1
        conn.last_error = None
        conn.last_sync_at = utcnow()
    except CalendarProviderError as exc:
        conn.last_error = str(exc)[:300]
        if exc.reconnect:
            conn.status = "error"
        stats["error"] = conn.last_error
        cal_log.warning("calendar_sync_failed", extra={"provider": conn.provider, "reconnect": exc.reconnect})
    finally:
        if isinstance(prov, GoogleCalendarProvider):
            prov.close()
    db.flush()
    return stats


# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
def revoke(db: Session, conn: CalendarConnection) -> None:
    prov = provider_for(conn)
    try:
        prov.revoke(conn)
    finally:
        if isinstance(prov, GoogleCalendarProvider):
            prov.close()
    conn.status, conn.access_token_encrypted, conn.refresh_token_encrypted = "revoked", None, None
    db.flush()
