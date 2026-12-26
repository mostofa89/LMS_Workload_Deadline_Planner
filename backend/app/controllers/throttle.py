"""Failure throttling for sign-in, 2FA codes and guessable codes.

Each key is a (name, lockout threshold) pair. The first `login_free_attempts` failures cost nothing;
after that each failure doubles the wait (capped at `login_max_delay_seconds`); reaching the
threshold locks the key for `login_lockout_minutes`. Failures older than the lockout window are
forgotten. Callers must commit after `register_failure`, including just before raising.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.config import get_settings
from app.controllers.exceptions import TooManyRequests
from app.controllers.formatting import normalize_email
from app.controllers.security import token_digest
from app.database import as_utc
from app.models import LoginThrottle

ThrottleKeys = list[tuple[str, int]]
IP_LIMIT_FACTOR = 5  # many students share a campus NAT address


def _email_key(email: str) -> str:
    return "email:" + token_digest(normalize_email(email))[:60]


def mfa_key(user_id: object) -> str:
    return f"mfa:{user_id}"


def account_keys(user: Any) -> list[str]:
    """The throttle keys that belong to one account (sign-in and 2FA), for unlocking it."""
    return [_email_key(user.email), mfa_key(user.id)]


def login_keys(email: str, ip: str | None) -> ThrottleKeys:
    """By account (email digest, so unknown emails are throttled too) and by client IP, with a higher limit."""
    threshold = get_settings().login_lockout_threshold
    keys = [(_email_key(email), threshold)]
    if ip:
        keys.append(("ip:" + ip[:60], threshold * IP_LIMIT_FACTOR))
    return keys


def check(
    db: Session, keys: ThrottleKeys, now: datetime, advice: str = " and try again, or reset your password."
) -> None:
    for key, _ in keys:
        row = db.get(LoginThrottle, key)
        if row is None:
            continue
        locked_until, next_allowed = as_utc(row.locked_until), as_utc(row.next_allowed_at)
        blocked_until = max((t for t in (locked_until, next_allowed) if t is not None), default=None)
        if blocked_until is None or blocked_until <= now:
            continue
        wait = int((blocked_until - now).total_seconds()) + 1
        locked = locked_until is not None and locked_until > now
        raise TooManyRequests(
            "Too many attempts. Wait "
            + (f"{max(1, wait // 60)} minutes" if locked else f"{wait} seconds")
            + advice,
            code="ACCOUNT_TEMPORARILY_LOCKED" if locked else "SLOW_DOWN",
            headers={"Retry-After": str(wait)},
        )


def register_failure(db: Session, keys: ThrottleKeys, now: datetime) -> None:
    settings = get_settings()
    window = timedelta(minutes=settings.login_lockout_minutes)
    for key, threshold in keys:
        row = db.get(LoginThrottle, key)
        if row is None:
            row = LoginThrottle(key=key, failures=0)
            db.add(row)
        last = as_utc(row.last_failure_at)
        if last is not None and now - last > window:
            row.failures = 0
        row.failures = (row.failures or 0) + 1
        row.last_failure_at = now
        over = row.failures - settings.login_free_attempts
        if over > 0:
            row.next_allowed_at = now + timedelta(seconds=min(2 ** (over - 1), settings.login_max_delay_seconds))
        if row.failures >= threshold:
            row.locked_until = now + window
    db.flush()


def clear(db: Session, keys: ThrottleKeys) -> None:
    """On success only the first (account) key resets; the IP counter keeps decaying on its own."""
    if keys:
        db.execute(delete(LoginThrottle).where(LoginThrottle.key == keys[0][0]))
