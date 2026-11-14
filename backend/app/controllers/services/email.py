"""Notification delivery: sends queued deliveries through the email/SMS providers with retries, and
transactional email."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from app.config import get_settings
from app.controllers.constants import (
    TERMINAL,
)
from app.controllers.controllers import get_setting, render
from app.controllers.providers.email import ProviderError, email_provider, sms_provider
from app.models.models import (
    Notification,
    NotificationDelivery,
    User,
)
from app.utils import (
    utcnow,
)


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
def send_transactional_email(db: Session, user: User, kind: str, ctx: dict[str, Any], key: str) -> NotificationDelivery:
    """Security emails (OTP, password reset): bypass preferences and quiet
    hours, send immediately, never create an in-app copy of the secret."""
    text = render(kind, user.locale, ctx)
    provider = email_provider()
    keep_body = provider.simulated and get_settings().env != "production"
    d = NotificationDelivery(
        user_id=user.id,
        channel="email",
        provider=provider.name,
        simulated=provider.simulated,
        to_address=user.email,
        subject=text["title"],
        body=text["body"] if keep_body else None,
        status="queued",
        next_attempt_at=utcnow(),
        idempotency_key=key,
    )
    db.add(d)
    db.flush()
    # The rendered text is passed directly: for a real provider it isn't stored (it may hold a code or link).
    deliver(db, d, content=text["body"])
    return d


def _delivery_content(db: Session, d: NotificationDelivery) -> str | None:
    """Message text for a delivery: the stored copy (simulated, non-production) or the in-app notification
    it belongs to. Security emails keep no copy, so a retry of one has nothing to send."""
    if d.body:
        return d.body
    if d.notification_id:
        n = db.get(Notification, d.notification_id)
        if n is not None:
            return n.body
    return None


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
def deliver(db: Session, d: NotificationDelivery, now: datetime | None = None, content: str | None = None) -> None:
    """One attempt. Idempotent: terminal deliveries are never re-sent."""
    if d.status in TERMINAL:
        return
    now = now or utcnow()
    text = content if content is not None else _delivery_content(db, d)
    if text is None:
        # Never send an empty message. Security emails aren't retained, so the user requests a new one.
        d.status, d.next_attempt_at = "failed", None
        d.last_error = "Message text not retained for retry; ask the user to request a new code or link"
        db.flush()
        return
    inst = None
    if d.user_id:
        u = db.get(User, d.user_id)
        inst = u.institution_id if u else None
    max_attempts = get_setting(db, inst, "notifications.retry_max_attempts") if inst else 5
    base = get_setting(db, inst, "notifications.retry_base_seconds") if inst else 60
    d.attempts += 1
    try:
        if d.channel == "email":
            res = email_provider().send(d.to_address, d.subject, text, d.idempotency_key)
        elif d.channel == "sms":
            res = sms_provider().send(d.to_address, text or d.subject, d.idempotency_key)
        else:
            d.status, d.last_error = "skipped", "No provider configured for this channel"
            return
        d.status, d.provider_message_id, d.provider, d.simulated = (
            res.status,
            res.provider_message_id,
            res.provider,
            res.simulated,
        )
        d.last_error = None
        d.next_attempt_at = None
    except ProviderError as exc:
        d.last_error = str(exc)[:300]
        if d.attempts >= max_attempts:
            d.status, d.next_attempt_at = "failed", None
        else:
            d.status = "queued"
            d.next_attempt_at = now + timedelta(seconds=base * 2 ** (d.attempts - 1))
    db.flush()
