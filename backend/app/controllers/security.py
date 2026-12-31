"""Who is calling and what they may do. Every other controller builds on this file.

Errors, text formatting, passwords and tokens, the audit trail, sign-in limits, Google and Apple sign-in, sending email
(feature 1), roles and permissions (feature 2), profile and menu (feature 3) and institution settings (feature 25).
It imports no other controller.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import os
import re
import secrets
import smtplib
import ssl
import string
import time
import uuid
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import date, datetime, time as clock_time, timedelta
from email.message import EmailMessage
from functools import lru_cache
from html import escape
from typing import Any, Literal
from urllib.parse import urlencode
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
import jwt
from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from cryptography.fernet import Fernet, InvalidToken
from pydantic import BaseModel, Field, TypeAdapter, ValidationError
from sqlalchemy import Select, delete, false, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.config import get_settings
from app.database import as_utc, utcnow
from app.models import (
    Assessment,
    AttendanceRecord,
    Cohort,
    Course,
    CourseLesson,
    CourseModule,
    Enrollment,
    Grade,
    GuardianLink,
    Institution,
    LessonProgress,
    LoginThrottle,
    PermissionOverride,
    Record,
    Role,
    Section,
    Submission,
    Term,
    User,
    UserPreferences,
    UserRole,
)
from app.views.schemas import Principal as SignedInUser


# ==================================================================================================
# Application errors. Each carries a stable `code` the frontend can switch on and an HTTP status.
# ==================================================================================================


class AppError(Exception):
    """Subclasses only set the defaults. Every value can be given for one error."""

    default_message = "An unexpected error occurred."
    default_code = "INTERNAL_ERROR"
    default_status = 500

    def __init__(
        self,
        message: str | None = None,
        code: str | None = None,
        status_code: int | None = None,
        details: Any = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.message = self.default_message if message is None else message
        self.code = self.default_code if code is None else code
        self.status_code = self.default_status if status_code is None else status_code
        self.details = details
        self.headers = headers
        super().__init__(self.message)

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {"error": self.message, "code": self.code}
        if self.details is not None:
            data["details"] = self.details
        return data


class ValidationFailed(AppError):
    default_message = "Validation failed."
    default_code = "VALIDATION_FAILED"
    default_status = 400


class NotAuthenticated(AppError):
    default_message = "Sign in to continue."
    default_code = "NOT_AUTHENTICATED"
    default_status = 401


class PermissionDenied(AppError):
    default_message = "You do not have permission to perform this action."
    default_code = "PERMISSION_DENIED"
    default_status = 403


class NotFound(AppError):
    default_message = "Not found."
    default_code = "NOT_FOUND"
    default_status = 404


class Conflict(AppError):
    default_message = "Conflict."
    default_code = "CONFLICT"
    default_status = 409


class TooManyRequests(AppError):
    default_message = "Too many requests."
    default_code = "TOO_MANY_REQUESTS"
    default_status = 429


# ===================================================================================================
# Shared error factories (same wording everywhere, so responses never reveal which part was wrong) ||
# ===================================================================================================

def invalid_credentials() -> AppError:
    return AppError(
        "Email or password is incorrect. Check your details and try again.",
        code="INVALID_CREDENTIALS",
        status_code=401,
    )


def session_ended() -> NotAuthenticated:
    return NotAuthenticated("Your session has ended. Sign in again.", code="SESSION_EXPIRED")


def user_not_found() -> NotFound:
    return NotFound("We couldn't find that user.")


def term_not_found() -> NotFound:
    return NotFound("No active or upcoming term is available.", code="TERM_NOT_FOUND")


def invalid_code() -> AppError:
    return AppError(
        "That code isn't valid. Check you typed it correctly and that it hasn't expired or been used.",
        code="INVALID_CODE",
        status_code=400,
    )


def signup_rejected() -> AppError:
    return AppError(
        "The registration code is invalid, expired, or has reached its usage limit.",
        code="SIGNUP_REJECTED",
        status_code=400,
    )


# ==================================================================================================
# Pure text functions: normalising emails and codes, generating human-readable codes.
# ==================================================================================================


# No 0/O, 1/I/L: easy to read aloud and type.
KEY_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def normalize_email(email: str) -> str:
    return email.strip().lower()


def normalize_code(code: str) -> str:
    """Case, spaces and dashes are ignored when a code or key is checked."""
    return "".join(ch for ch in code.upper() if ch.isalnum())


def human_code(groups: int) -> str:
    """Random code like `K7QM-2XRT-PW9H` (each character carries ~5 bits)."""
    return "-".join("".join(secrets.choice(KEY_ALPHABET) for _ in range(4)) for _ in range(groups))


def iso(value: datetime | date | None) -> str | None:
    return value.isoformat() if value is not None else None


def file_size(n: int) -> str:
    return f"{n / 1_048_576:.1f} MB" if n >= 1_048_576 else f"{max(1, n // 1024)} KB"


def rate(num: int, den: int) -> float | None:
    return round(num / den, 4) if den else None


def pct(num: float, den: float) -> float:
    return round(100.0 * num / den, 1) if den else 0.0


def format_when(dt: datetime, tz_name: str) -> str:
    """Human date with the time-zone abbreviation, e.g. 'Mon 03 Nov 2026, 17:00 +06'."""
    return dt.astimezone(zone(tz_name)).strftime("%a %d %b %Y, %H:%M %Z")


def relative_offset(minutes: int) -> str:
    named = {10080: "in 7 days", 4320: "in 3 days", 1440: "in 24 hours", 120: "in 2 hours"}
    return named.get(minutes) or f"in {minutes // 60} hours"


def template_placeholders(text: str) -> set[str]:
    """Names used as `{name}` placeholders. Raises ValueError for malformed braces."""
    names: set[str] = set()
    for _, name, spec, conversion in string.Formatter().parse(text):
        if name is None:
            continue
        if not name.isidentifier() or spec or conversion:
            raise ValueError(f"'{{{name}}}' isn't a valid placeholder. Use a plain name like {{title}}.")
        names.add(name)
    return names


def zone(name: str | None) -> ZoneInfo:
    """The named zone, or UTC when the name is empty or unknown."""
    try:
        return ZoneInfo(name or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def parse_hhmm(value: str | None) -> clock_time | None:
    if not value:
        return None
    hours, minutes = value.split(":")
    return clock_time(int(hours), int(minutes))


def priority_of(weight: float, due: datetime, done: bool, now: datetime) -> str:
    hours = (due - now).total_seconds() / 3600
    if not done and 0 <= hours <= 48:
        return "critical"
    if weight >= 20 or (not done and 0 <= hours <= 120):
        return "high"
    return "medium" if weight >= 10 else "low"


def difficulty_of(level: int | None, effort: float) -> str:
    if level is None:
        level = 1 if effort < 3 else 3 if effort < 8 else 4 if effort < 14 else 5
    return "easy" if level <= 2 else "moderate" if level == 3 else "hard" if level == 4 else "expert"


def late_policy_text(
    mode: str | None, grace: int = 0, per_day: float = 0, maximum: float = 0, cutoff: int | None = None
) -> str:
    if mode is None:
        return "Institution default late policy"
    if mode == "no_late":
        return "Late submissions are not accepted"
    if mode == "grace_only":
        return f"{grace}-minute grace period, then closed"
    closes = f", closes {cutoff} h after the deadline" if cutoff else ""
    return f"−{per_day:g}% per day late (max −{maximum:g}%){closes}"


def is_major(kind: str, weight: float, min_weight: float, major_kinds: list[str]) -> bool:
    return float(weight) >= min_weight or kind in major_kinds


def deadlines_clash(a_due: datetime, b_due: datetime, window_hours: int, tz_name: str) -> bool:
    tz = zone(tz_name)
    same_day = a_due.astimezone(tz).date() == b_due.astimezone(tz).date()
    return same_day or abs(a_due - b_due) <= timedelta(hours=window_hours)


# ==================================================================================================
# Cryptographic primitives: password hashing, token digests, JWTs and field encryption. Nothing here
# touches the database.
# ==================================================================================================


#=============================================================================================
# passwords.                                                                                ||
#=============================================================================================

_hasher = PasswordHasher(time_cost=2, memory_cost=102400, parallelism=1, type=Type.ID)
# Verified against when the account doesn't exist, so a wrong email takes as long as a wrong password.
_DUMMY_HASH = _hasher.hash(secrets.token_hex(16))

PASSWORD_MAX_LENGTH = 128
COMMON_PASSWORDS = {
    "password",
    "password1",
    "password123",
    "password1234",
    "12345678",
    "123456789",
    "123456789012",
    "qwerty123",
    "qwertyuiopas",
    "letmein12345",
    "iloveyou1234",
    "welcome12345",
    "password123!",
    "adminadmin12",
    "changeme1234",
    "universityof",
}


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    try:
        matches: bool = _hasher.verify(password_hash or _DUMMY_HASH, password)
    except (InvalidHashError, VerificationError, VerifyMismatchError):
        matches = False
    return bool(matches and password_hash is not None)


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


def password_problems(password: str, email: str | None = None) -> list[str]:
    settings = get_settings()
    problems: list[str] = []
    if len(password) < settings.password_min_length:
        problems.append(f"Password must be at least {settings.password_min_length} characters.")
    if len(password) > PASSWORD_MAX_LENGTH:
        problems.append(f"Password must be at most {PASSWORD_MAX_LENGTH} characters.")
    if password.lower() in COMMON_PASSWORDS:
        problems.append("Password is too common. Choose a more unique password.")
    if email:
        username = email.split("@")[0].lower()
        if len(username) > 3 and username in password.lower():
            problems.append("Password contains your email username. Choose a more unique password.")
    return problems


#=============================================================================================
# opaque tokens.                                                                            ||
#=============================================================================================


def new_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def new_numeric_code() -> str:
    """Six random digits."""
    return f"{secrets.randbelow(10**6):06d}"


def token_digest(token: str) -> str:
    """Keyed digest of a token or code. Only the digest is stored, never the raw value."""
    pepper = get_settings().token_pepper.get_secret_value().encode()
    return hmac.new(pepper, token.encode(), hashlib.sha256).hexdigest()


def constant_time_equals(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


#=============================================================================================
# JWT                                                                                       ||
#=============================================================================================
def create_jwt_token(
    subject: uuid.UUID | str, purpose: str, ttl: timedelta, extra: dict[str, Any] | None = None
) -> str:
    settings = get_settings()
    now = utcnow()
    claims: dict[str, Any] = {
        "sub": str(subject),
        "typ": purpose,
        "iat": int(now.timestamp()),
        "exp": int((now + ttl).timestamp()),
        "jti": secrets.token_hex(16),
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
    }
    if extra:
        claims.update(extra)
    return jwt.encode(claims, settings.jwt_secret.get_secret_value(), algorithm="HS256")


def decode_jwt_token(token: str, purpose: str) -> dict[str, Any] | None:
    """Claims of a valid, unexpired token issued for `purpose`, else None."""
    settings = get_settings()
    try:
        claims: dict[str, Any] = jwt.decode(
            token,
            settings.jwt_secret.get_secret_value(),
            algorithms=["HS256"],
            audience=settings.jwt_audience,
            issuer=settings.jwt_issuer,
            options={"require": ["exp", "iat", "sub", "typ", "jti"]},
            leeway=5,
        )
    except jwt.PyJWTError:
        return None
    if claims.get("typ") != purpose:
        return None
    return claims


#=============================================================================================
# field encryption.                                                                         ||
#=============================================================================================


def _fernet() -> Fernet:
    secret = get_settings().encryption_key.get_secret_value()
    try:
        return Fernet(secret.encode())
    except ValueError:
        # Not a Fernet key: derive one from the configured secret.
        return Fernet(base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest()))


def encrypt(plaintext: str) -> str:
    return _fernet().encrypt(plaintext.encode()).decode()


def decrypt(ciphertext: str) -> str | None:
    try:
        return _fernet().decrypt(ciphertext.encode()).decode()
    except InvalidToken:
        return None


# ==================================================================================================
# Audit trail. Writes join the caller's transaction, so an action and its record commit together.
# ==================================================================================================


def record_audit(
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


# ==================================================================================================
# Failure throttling for sign-in, 2FA codes and guessable codes. Each key is a (name, lockout
# threshold) pair. The first `login_free_attempts` failures cost nothing; after that each failure
# doubles the wait (capped at `login_max_delay_seconds`); reaching the threshold locks the key for
# `login_lockout_minutes`. Failures older than the lockout window are forgotten. Callers must commit
# after `register_failure`, including just before raising.
# ==================================================================================================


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


def check_throttle(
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


def clear_throttle(db: Session, keys: ThrottleKeys) -> None:
    """On success only the first (account) key resets; the IP counter keeps decaying on its own."""
    if keys:
        db.execute(delete(LoginThrottle).where(LoginThrottle.key == keys[0][0]))


# ==================================================================================================
# Sign in with Google / Apple — OpenID Connect provider adapters (used by controls.py). Each
# adapter builds the provider's consent URL and turns the authorization code it sends back into a
# verified identity: the ID token's signature is checked against the provider's published keys, and
# its audience, issuer, expiry and nonce are checked too. Decisions (link, sign in, sign up) live in
# controls.py. The `simulated` provider stands in for a real one in demo mode (never in
# production): its "code" is `email|full name|subject`.
# ==================================================================================================


@dataclass(frozen=True)
class ProviderIdentity:
    provider: str
    subject: str
    email: str
    email_verified: bool
    name: str = ""


class SsoNotConfigured(Exception):
    pass


class SsoFailed(Exception):
    pass


#==========================================================================================================
# HTTP and key lookups (patched in tests)                                                                ||
#==========================================================================================================


def _post_token(url: str, data: dict[str, str]) -> dict[str, Any]:
    try:
        response = httpx.post(url, data=data, headers={"Accept": "application/json"}, timeout=10)
    except httpx.HTTPError as exc:
        raise SsoFailed("provider unreachable") from exc
    if response.status_code != 200:
        raise SsoFailed(f"token endpoint answered {response.status_code}")
    return response.json()


@lru_cache(maxsize=4)
def _jwks_client(url: str) -> jwt.PyJWKClient:
    return jwt.PyJWKClient(url, cache_keys=True, lifespan=3600)


def _signing_key(jwks_url: str, token: str) -> Any:
    try:
        return _jwks_client(jwks_url).get_signing_key_from_jwt(token).key
    except jwt.PyJWTError as exc:
        raise SsoFailed("signing key not found") from exc


def _verify_id_token(token: str, *, jwks_url: str, audience: str, issuers: tuple[str, ...], nonce: str) -> dict:
    key = _signing_key(jwks_url, token)
    try:
        claims: dict[str, Any] = jwt.decode(
            token,
            key,
            algorithms=["RS256"],
            audience=audience,
            issuer=list(issuers),
            options={"require": ["exp", "iat", "sub", "iss", "aud"]},
            leeway=30,
        )
    except jwt.PyJWTError as exc:
        raise SsoFailed(f"invalid id_token: {type(exc).__name__}") from exc
    if not constant_time_equals(str(claims.get("nonce", "")), nonce):
        raise SsoFailed("nonce mismatch")
    return claims


def _truthy(value: Any) -> bool:
    return value is True or str(value).lower() == "true"  # Apple sends "true" as a string


#==========================================================================================================
# Providers                                                                                              ||
#==========================================================================================================

class OidcProvider:
    """What Google and Apple have in common: trading the code for an ID token and checking it."""

    key: str
    TOKEN_URL: str
    JWKS_URL: str
    ISSUERS: tuple[str, ...]

    def configured(self) -> bool:
        raise NotImplementedError

    def redirect_uri(self) -> str:
        raise NotImplementedError

    def _credentials(self) -> tuple[str, str]:
        """The client ID and the client secret."""
        raise NotImplementedError

    def _name(self, claims: dict[str, Any]) -> str:
        """Apple sends the person's name only to the browser, on first consent (see the /return route)."""
        return ""

    def exchange(self, code: str, nonce: str) -> ProviderIdentity:
        if not self.configured():
            raise SsoNotConfigured(self.key)
        client_id, client_secret = self._credentials()
        tokens = _post_token(self.TOKEN_URL, {
            "code": code,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": self.redirect_uri(),
            "grant_type": "authorization_code",
        })
        claims = _verify_id_token(str(tokens.get("id_token", "")), jwks_url=self.JWKS_URL,
                                  audience=client_id, issuers=self.ISSUERS, nonce=nonce)
        return ProviderIdentity(self.key, str(claims["sub"]), str(claims.get("email", "")),
                        _truthy(claims.get("email_verified")), self._name(claims))


class Google(OidcProvider):
    key, label = "google", "Google"
    AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
    TOKEN_URL = "https://oauth2.googleapis.com/token"
    JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
    ISSUERS = ("https://accounts.google.com", "accounts.google.com")

    def configured(self) -> bool:
        settings = get_settings()
        return bool(settings.google_client_id and settings.google_client_secret.get_secret_value())

    def redirect_uri(self) -> str:
        return get_settings().public_app_url.rstrip("/") + "/sso/callback/google"

    def authorization_url(self, state: str, nonce: str) -> str:
        if not self.configured():
            raise SsoNotConfigured(self.key)
        params = {
            "client_id": get_settings().google_client_id,
            "redirect_uri": self.redirect_uri(),
            "response_type": "code",
            "scope": "openid email profile",
            "state": state,
            "nonce": nonce,
            "prompt": "select_account",
        }
        return f"{self.AUTH_URL}?{urlencode(params)}"

    def _credentials(self) -> tuple[str, str]:
        settings = get_settings()
        return settings.google_client_id, settings.google_client_secret.get_secret_value()

    def _name(self, claims: dict[str, Any]) -> str:
        return str(claims.get("name", ""))


class Apple(OidcProvider):
    key, label = "apple", "Apple"
    AUTH_URL = "https://appleid.apple.com/auth/authorize"
    TOKEN_URL = "https://appleid.apple.com/auth/token"
    JWKS_URL = "https://appleid.apple.com/auth/keys"
    ISSUERS = ("https://appleid.apple.com",)

    def configured(self) -> bool:
        settings = get_settings()
        return bool(settings.apple_client_id and settings.apple_team_id and settings.apple_key_id
                    and settings.apple_private_key.get_secret_value())

    def redirect_uri(self) -> str:
        # Apple posts the result (form_post), so it comes back to the API, which redirects to the web app.
        return get_settings().api_public_url.rstrip("/") + "/api/v1/auth/sso/apple/return"

    def authorization_url(self, state: str, nonce: str) -> str:
        if not self.configured():
            raise SsoNotConfigured(self.key)
        params = {
            "client_id": get_settings().apple_client_id,
            "redirect_uri": self.redirect_uri(),
            "response_type": "code",
            "response_mode": "form_post",
            "scope": "name email",
            "state": state,
            "nonce": nonce,
        }
        return f"{self.AUTH_URL}?{urlencode(params)}"

    def _client_secret(self) -> str:
        """Apple's client secret is a short-lived JWT signed with the team's private key."""
        settings = get_settings()
        now = int(time.time())
        return jwt.encode(
            {"iss": settings.apple_team_id, "iat": now, "exp": now + 300, "aud": "https://appleid.apple.com",
             "sub": settings.apple_client_id},
            settings.apple_private_key.get_secret_value(),
            algorithm="ES256",
            headers={"kid": settings.apple_key_id},
        )

    def _credentials(self) -> tuple[str, str]:
        return get_settings().apple_client_id, self._client_secret()


class Simulated:
    key, label = "simulated", "Simulated (development)"

    def configured(self) -> bool:
        return get_settings().demo_allowed  # it accepts any email address without a check

    def authorization_url(self, state: str, nonce: str) -> str:
        if not self.configured():
            raise SsoNotConfigured(self.key)
        return get_settings().public_app_url.rstrip("/") + "/sso/callback/simulated?" + urlencode({"state": state})

    def exchange(self, code: str, nonce: str) -> ProviderIdentity:
        if not self.configured():
            raise SsoNotConfigured(self.key)
        parts = code.split("|")
        if len(parts) != 3 or "@" not in parts[0]:
            raise SsoFailed("simulated code must be 'email|full name|subject'")
        return ProviderIdentity(self.key, parts[2], parts[0], True, parts[1])


SSO_PROVIDERS: dict[str, Any] = {p.key: p for p in (Google(), Apple(), Simulated())}


def get_sso_provider(key: str) -> Any | None:
    return SSO_PROVIDERS.get(key)


def available_sso_providers() -> list[dict[str, Any]]:
    """Providers the web app may show. The simulated one is listed only in demo mode."""
    providers = []
    for provider in SSO_PROVIDERS.values():
        if provider.key == "simulated" and not provider.configured():
            continue
        status = "configured" if provider.configured() else "not_configured"
        providers.append({"key": provider.key, "label": provider.label, "status": status})
    return providers


# ==================================================================================================
# Email delivery — transactional security mail. Set `SMTP_HOST` in `.env` to switch from simulated
# delivery to a real server: - Port 465 -> implicit TLS (SMTP_SSL). Gmail: smtp.gmail.com:465 with
# an App Password. - Port 587 -> STARTTLS. Outlook: smtp-mail.outlook.com:587. Office365:
# smtp.office365.com:587. - No SMTP_HOST -> development mode: messages are kept in `DEV_OUTBOX` and
# logged, so codes and links can be followed locally. In production this logs a warning. Delivery
# never raises: a broken SMTP server must not turn a sign-up into a 500. Failures are logged
# (`email_delivery_failed`) and recorded in the audit trail (`email.failed`).
# ==================================================================================================


email_log = logging.getLogger("app.email")

IMPLICIT_TLS_PORT = 465
SMTP_TIMEOUT_SECONDS = 10

EMAIL_TEMPLATES: dict[str, dict[str, str]] = {
    "passkey_added": {
        "subject": "A passkey was added to your account",
        "body": "A passkey named \"{name}\" was added to your {app} account. If this wasn't you, remove it in "
        "Settings > Security and change your password.",
    },
    "otp_email": {
        "subject": "Your sign-in code",
        "body": "Your sign-in code is {code}. It expires in {minutes} minutes. "
        "If you didn't try to sign in, change your password.",
        "intro": "Enter this code to finish signing in to {app}.",
        "note": "The code works once, for {minutes} minutes. Never share it. If you didn't try to sign in, change your "
        "password.",
    },
    "email_verification": {
        "subject": "Confirm your email address",
        "body": "Your confirmation code for {app} is {code}. Enter it on the confirmation page, or open "
        "this link: {link} (valid for {hours} hours). If you didn't expect this, ignore it.",
        "intro": "Welcome! Enter this code on the confirmation page to finish creating your {app} account.",
        "button": "Confirm my email",
        "note": "The code and the button work for {hours} hours. If you didn't create an account, ignore this email.",
    },
    "password_reset": {
        "subject": "Reset your password",
        "body": "Use this link to reset your password. It expires in {minutes} minutes and works once: {link}\n"
        "If you didn't ask for this, ignore this email.",
    },
    "signup_existing_account": {
        "subject": "Someone tried to create an account with your email",
        "body": "Someone tried to sign up for {app} with this email address, which already has an account. "
        "If it was you, sign in or reset your password: {link}. If not, you can ignore this email.",
    },
}

DEV_OUTBOX: deque[dict[str, str]] = deque(maxlen=50)


def html_wrapper(subject: str, text: str, code: str = "", button: str = "", link: str = "", note: str = "") -> str:
    """The designed version of an email. Styles are inline and the layout is a table, because mail apps ignore
    style sheets. `code` is shown in large digits, `button` opens `link`, and `note` is the small print."""
    app = escape(get_settings().app_name)
    font = "font-family:-apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"
    rows = [f'<p style="margin:0;font-size:16px;line-height:25px;color:#4a4d54;white-space:pre-wrap">{escape(text, quote=False)}</p>']
    if code:
        rows.append(
            '<div style="margin:28px 0 0;padding:22px 12px;border:1px solid #d9deff;border-radius:14px;background:#eef0ff;'
            'text-align:center"><div style="font-size:12px;line-height:16px;letter-spacing:1.5px;color:#3b4fd8;'
            'font-weight:600">YOUR CODE</div><div style="margin-top:8px;font-family:Menlo,Consolas,monospace;font-size:38px;'
            f'line-height:46px;letter-spacing:10px;padding-left:10px;font-weight:700;color:#030712">{escape(code)}</div></div>'
        )
    if button:
        rows.append(
            f'<div style="margin:24px 0 0;text-align:center"><a href="{escape(link)}" style="display:inline-block;'
            'padding:14px 32px;border-radius:10px;background:#030712;color:#ffffff;font-size:15px;line-height:20px;'
            f'font-weight:600;text-decoration:none">{escape(button)}</a></div>'
        )
    if note:
        rows.append(f'<p style="margin:28px 0 0;padding-top:20px;border-top:1px solid #e5e7eb;font-size:13px;'
                    f'line-height:20px;color:#6b7280">{escape(note, quote=False)}</p>')
    footer = "This is an automatic security message." if code else \
        "You can manage notification channels in your profile preferences."
    return (
        f'<!doctype html><html><body style="margin:0;padding:0;background:#f3f4f8;{font}">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f3f4f8">'
        '<tr><td align="center" style="padding:32px 16px">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:520px;background:#ffffff;'
        'border-radius:18px;overflow:hidden;border:1px solid #e5e7eb">'
        '<tr><td style="padding:24px 32px;background:#0b0a1f;border-bottom:3px solid #ffab48">'
        '<span style="display:inline-block;width:36px;height:36px;line-height:36px;border-radius:10px;background:#ffffff;'
        'text-align:center;font-size:19px;vertical-align:middle">&#127891;</span>'
        f'<span style="padding-left:12px;font-size:19px;font-weight:700;color:#ffffff;vertical-align:middle">{app}</span></td></tr>'
        f'<tr><td style="padding:32px"><h1 style="margin:0 0 12px;font-size:24px;line-height:31px;font-weight:700;'
        f'color:#030712">{escape(subject)}</h1>{"".join(rows)}</td></tr></table>'
        f'<p style="margin:20px 0 0;font-size:12px;line-height:18px;color:#6b7280">Sent by {app}. {footer}</p>'
        "</td></tr></table></body></html>"
    )


#==============================================================================================
# SMTP transport                                                                             ||
#==============================================================================================


def _smtp_connect(settings: Any) -> smtplib.SMTP:
    """Connect, secure and authenticate. Port 465 speaks TLS from the first byte; any other
    port uses STARTTLS when `smtp_starttls` is set (the default)."""
    if settings.smtp_port == IMPLICIT_TLS_PORT:
        smtp: smtplib.SMTP = smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=SMTP_TIMEOUT_SECONDS,
                                              context=ssl.create_default_context())
    else:
        smtp = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=SMTP_TIMEOUT_SECONDS)
        if settings.smtp_starttls:
            smtp.ehlo()
            smtp.starttls(context=ssl.create_default_context())
    if settings.smtp_user:
        smtp.login(settings.smtp_user, settings.smtp_password)
    return smtp


def _send_by_smtp(settings: Any, message: EmailMessage, domain: str) -> bool:
    """False if it failed. The logs get only the recipient's domain."""
    subject = message["Subject"]
    try:
        with _smtp_connect(settings) as smtp:
            smtp.send_message(message)
        email_log.info("email_sent to=%s subject=%s", domain, subject)
        return True
    except Exception:
        email_log.exception("email_delivery_failed to=%s subject=%s", domain, subject)
        return False


def deliver_email(to: str, subject: str, body: str, html: str) -> bool:
    """Return whether the provider accepted the message, without retrying via SMTP."""
    settings = get_settings()
    if getattr(settings, "apps_script_url", "") and settings.env == "production":
        from app.script_mail import send
        accepted = send(settings.apps_script_url.strip(), settings.apps_script_secret.get_secret_value().strip(),
                        to, subject, body, html)
        if not accepted:
            email_log.warning("apps_script_delivery_failed")
        return accepted
    brevo = getattr(settings, "brevo_api_key", None)
    if brevo and brevo.get_secret_value():
        if to.lower().endswith("@example.com"):
            return False
        try:
            response = httpx.post(
                "https://api.brevo.com/v3/smtp/email",
                headers={"api-key": brevo.get_secret_value()},
                json={"sender": {"name": "DeadlineX", "email": settings.email_from},
                      "to": [{"email": to}], "subject": subject, "textContent": body, "htmlContent": html},
                timeout=5.0,
            )
        except (httpx.HTTPError, ValueError):
            email_log.warning("brevo_delivery_failed")
            return False
        if not response.is_success:
            email_log.warning("brevo_delivery_failed status=%d", response.status_code)
        return response.is_success
    key = settings.resend_api_key.get_secret_value()
    if key:
        if to.lower().endswith("@example.com"):
            return False  # Reserved faculty accounts have no mailbox.
        try:
            response = httpx.post(
                "https://api.resend.com/emails",
                headers={"Authorization": f"Bearer {key}"},
                json={"from": settings.email_from, "to": [to], "subject": subject,
                      "text": body, "html": html},
                timeout=4.0,
            )
        except (httpx.HTTPError, ValueError):
            email_log.warning("resend_delivery_failed")
            return False
        if not response.is_success:
            email_log.warning("resend_delivery_failed status=%d", response.status_code)
        return response.is_success
    if settings.env == "production" and os.getenv("RENDER") == "true":
        email_log.warning("email_not_sent_no_provider")
        return False
    message = EmailMessage()
    message["From"] = settings.email_from
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)
    message.add_alternative(html, subtype="html")

    domain = to.rsplit("@", 1)[-1]
    if settings.smtp_host:
        if _send_by_smtp(settings, message, domain):
            return True
        if settings.env != "production":
            DEV_OUTBOX.append({"to": to, "subject": subject, "body": body, "error": "delivery_failed"})
        return False

    if settings.env == "production":
        email_log.warning("email_not_sent_no_provider")
        return False
    DEV_OUTBOX.append({"to": to, "subject": subject, "body": body})
    email_log.info("simulated email to=%s subject=%s\n%s", to, subject, body)
    return True


#==============================================================================================
# Rendered mail with audit trail                                                             ||
#==============================================================================================


def send_app_email(
    db: Session,
    *,
    to: str,
    template: str,
    context: dict[str, Any],
    key: str,
    actor_id: uuid.UUID | None = None,
    institution_id: uuid.UUID | None = None,
) -> bool:
    """Render one of `TEMPLATES`, deliver it and leave an audit record (no secrets in meta)."""
    texts = EMAIL_TEMPLATES[template]
    values = {"app": get_settings().app_name, **context}
    subject = texts["subject"].format(**values)
    body = texts["body"].format(**values)
    if "intro" in texts:  # a code to enter: show it large instead of inside the text
        html = html_wrapper(subject, texts["intro"].format(**values), code=values["code"], button=texts.get("button", ""),
                            link=values.get("link", ""), note=texts["note"].format(**values))
    else:
        html = html_wrapper(subject, body)
    delivered = deliver_email(to, subject, body, html=html)
    record_audit(
        db,
        "email.sent" if delivered else "email.failed",
        category="notification",
        actor_id=actor_id,
        institution_id=institution_id,
        target_type="email",
        summary=f"{template} email to {to}",
        meta={"template": template, "key": key, "delivered": delivered},
    )
    return delivered


def send_transactional_email(db: Session, user: User, template: str, context: dict[str, Any], key: str) -> bool:
    """Security emails bypass notification preferences. `key` identifies the message for auditing."""
    return send_app_email(db, to=user.email, template=template, context=context, key=key,
                          actor_id=user.id, institution_id=user.institution_id)


# ==================================================================================================
# Roles, capabilities and per-institution settings.
# ==================================================================================================


STAFF_SIGNUP_ROLES = (
    "instructor",
    "teaching_assistant",
    "coordinator",
    "department_head",
    "advisor",
    "exam_controller",
    "registrar",
    "admin",
    "superadmin",
    "support",
)
SIGNUP_KEY_ROLES = ("student", *STAFF_SIGNUP_ROLES)

ROLE_KEY_PREFIX: dict[str, str] = {
    "student": "STU",
    "instructor": "INST",
    "teaching_assistant": "TA",
    "coordinator": "CORD",
    "department_head": "DHOD",
    "advisor": "ADV",
    "exam_controller": "EXAM",
    "registrar": "REG",
    "admin": "ADM",
    "superadmin": "SADM",
    "support": "SUP",
}

CAPABILITY_CATALOG: dict[str, str] = {
    "auth.manage": "Recover accounts, reset 2FA, sign out or unlock users",
    "users.read": "View user profiles and directory",
    "users.write": "Create and update user accounts",
    "roles.read": "View roles and capabilities",
    "roles.write": "Create custom roles and assign role grants",
    "regkeys.manage": "Issue, view and revoke self-signup registration keys",
    "institution.manage": "Update institution signup and policy settings",
    "courses.read": "View courses and workloads",
    "courses.write": "Manage courses, sections, deadlines and assessments",
    "advising.read": "View assigned students' aggregate workload",
    "guardian.read": "View linked student progress",
    "workload.self": "Manage own workload and study plan",
}
KNOWN_CAPABILITIES: set[str] = set(CAPABILITY_CATALOG)
STAFF_ONLY: set[str] = {
    "auth.manage",
    "users.read",
    "users.write",
    "roles.read",
    "roles.write",
    "regkeys.manage",
    "institution.manage",
    "courses.write",
    "advising.read",
}
# Capabilities over one's own data. Handing them out gives nobody power over other people.
PERSONAL: set[str] = {"workload.self", "guardian.read"}

SYSTEM_ROLES: dict[str, dict[str, Any]] = {
    "student": {"name": "Student", "scope": "self", "caps": ["workload.self", "courses.read"]},
    "parent": {"name": "Parent / Guardian", "scope": "self", "caps": ["guardian.read"]},
    "instructor": {"name": "Instructor", "scope": "section", "caps": ["courses.read", "courses.write", "users.read"]},
    "teaching_assistant": {"name": "Teaching Assistant", "scope": "section", "caps": ["courses.read", "courses.write"]},
    "coordinator": {"name": "Course Coordinator", "scope": "program",
                    "caps": ["courses.read", "courses.write", "users.read"]},
    "department_head": {"name": "Department Head", "scope": "department",
                        "caps": ["courses.read", "courses.write", "users.read", "roles.read"]},
    "advisor": {"name": "Academic Advisor", "scope": "institution",
                "caps": ["courses.read", "users.read", "advising.read"]},
    "exam_controller": {"name": "Exam Controller", "scope": "institution", "caps": ["courses.read"]},
    "registrar": {"name": "Registrar", "scope": "institution",
                  "caps": ["users.read", "users.write", "regkeys.manage", "courses.read"]},
    "support": {"name": "Support / Help Desk", "scope": "institution", "caps": ["users.read", "auth.manage"]},
    "admin": {"name": "System Administrator", "scope": "institution", "caps": sorted(KNOWN_CAPABILITIES)},
    "superadmin": {"name": "Super Administrator", "scope": "institution", "caps": sorted(KNOWN_CAPABILITIES)},
}

# Capabilities every built-in role carries, on top of any stored in `role_capabilities`.
SYSTEM_ROLE_CAPABILITIES: dict[str, set[str]] = {
    key: set(spec["caps"]) for key, spec in SYSTEM_ROLES.items()
}


def check_caps_known(caps: list[str] | set[str]) -> None:
    unknown = sorted(set(caps) - KNOWN_CAPABILITIES)
    if unknown:
        raise ValidationFailed(
            "Unknown capability: " + ", ".join(unknown),
            code="UNKNOWN_CAPABILITY",
        )


# Defaults for keys stored in `Institution.settings`.
INSTITUTION_SETTING_DEFAULTS: dict[str, Any] = {
    "signup.student_open": True,
    "signup.student_key_required": True,
    "signup.parent_open": True,
    "signup.student_email_domains": [],
    "workload.spread_days": 7,
    "workload.daily_thresholds": {"light_max": 0.5, "moderate_max": 0.8, "heavy_max": 1.0},
    "workload.daily_threshold_hours": None,
    "workload.weekly_threshold_hours": 20.0,
    "clash.window_hours": 24,
    "clash.major_types": ["exam", "project", "presentation"],
    "clash.suggestion_days": 7,
}


def role_prefix(role_key: str) -> str:
    return ROLE_KEY_PREFIX.get(role_key, "KEY")


def institution_settings(db: Session, institution_id: uuid.UUID | None) -> dict[str, Any]:
    """The settings the institution has stored; empty if it has none."""
    institution = db.get(Institution, institution_id) if institution_id else None
    return institution.settings if institution is not None and institution.settings else {}


def setting_value(settings: dict[str, Any], key: str) -> Any:
    """The stored value for `key`, falling back to the documented default."""
    return settings.get(key, INSTITUTION_SETTING_DEFAULTS.get(key))


def institution_setting(db: Session, institution_id: uuid.UUID | None, key: str) -> Any:
    return setting_value(institution_settings(db, institution_id), key)


def get_role(db: Session, institution_id: uuid.UUID | None, role_key: str) -> Role:
    """The institution's role for `role_key` (or the system-wide one). Built-in roles are created on first use."""
    stmt = select(Role).where(Role.key == role_key)
    if institution_id:
        stmt = stmt.where((Role.institution_id == institution_id) | (Role.institution_id.is_(None)))
    else:
        stmt = stmt.where(Role.institution_id.is_(None))
    role = db.scalars(stmt.order_by(Role.institution_id.is_(None))).first()
    if role is None:
        if role_key not in SYSTEM_ROLES:
            raise NotFound("We couldn't find that role.", code="ROLE_NOT_FOUND")
        role = Role(key=role_key, name=role_key.replace("_", " ").title(), is_system=True, institution_id=None)
        db.add(role)
        db.flush()
    return role


def user_role_keys(user: User) -> set[str]:
    return {ur.role.key for ur in user.roles}


def role_capabilities(role: Role) -> set[str]:
    """The stored capabilities, and those a built-in role always has."""
    return {c.capability for c in role.capabilities} | SYSTEM_ROLE_CAPABILITIES.get(role.key, set())


def is_admin(actor: Any) -> bool:
    return not {"admin", "superadmin"}.isdisjoint(actor.roles)


def user_capabilities(db: Session, user: User) -> set[str]:
    overrides: dict[str, dict[str, bool]] = {}
    if user.institution_id is not None:
        rows = db.scalars(
            select(PermissionOverride).where(PermissionOverride.institution_id == user.institution_id)
        )
        overrides = {row.role_key: dict(row.overrides or {}) for row in rows}

    caps: set[str] = set()
    for grant in user.roles:
        role_caps = role_capabilities(grant.role)
        if grant.granted_capabilities is not None:
            role_caps &= set(grant.granted_capabilities)
        override = overrides.get(grant.role.key)
        if override:
            role_caps |= {c for c, allowed in override.items() if allowed}
            role_caps -= {c for c, allowed in override.items() if not allowed}
        caps |= role_caps
    return caps


def ensure_no_escalation(actor: Any, capabilities: set[str]) -> None:
    """An actor can't hand out capabilities they don't hold (super administrators excepted)."""
    if actor is None or "superadmin" in getattr(actor, "roles", []):
        return
    missing = set(capabilities) - PERSONAL - set(getattr(actor, "capabilities", set()))
    if missing:
        raise PermissionDenied("You can't grant capabilities you don't hold.", code="PRIVILEGE_ESCALATION")


def ensure_roles_stay_manageable(role_key: str, overrides: dict[str, bool]) -> None:
    """Without these permissions nobody could undo the change."""
    if role_key in ("admin", "superadmin") and not all(overrides.get(c, True) for c in ("roles.read", "roles.write")):
        raise PermissionDenied("Administrators always keep the permissions to view and manage roles.",
                               code="CORE_PERMISSION")


def ensure_may_assign(actor: Any, role_key: str) -> None:
    """Administrators hold the same capabilities as super administrators, so the check above can't stop them."""
    if role_key == "superadmin" and actor is not None and "superadmin" not in actor.roles:
        raise PermissionDenied("Only a super administrator can give someone this role.", code="ESCALATION_DENIED")


def _grant_scope_id(scope_type: str, scope_id: uuid.UUID | None) -> uuid.UUID | None:
    """The checked scope ID; None for a grant on the whole institution or on oneself."""
    if scope_type not in ("institution", "department", "program", "section", "self"):
        raise ValidationFailed("Choose a valid scope.", code="INVALID_SCOPE")
    if scope_type in ("department", "program", "section") and scope_id is None:
        raise ValidationFailed("Choose the department, program or section for this grant.", code="SCOPE_ID_REQUIRED")
    return None if scope_type in ("institution", "self") else scope_id


def _effective_caps(role: Role, granted_capabilities: list[str] | None) -> set[str]:
    """The chosen capabilities, or everything the role has when none were chosen."""
    if granted_capabilities is not None:
        check_caps_known(granted_capabilities)
        return set(granted_capabilities)
    return role_capabilities(role)


def _find_grant(
    db: Session, user_id: uuid.UUID, role_id: uuid.UUID, scope_type: str, scope_id: uuid.UUID | None
) -> UserRole | None:
    return db.scalar(
        select(UserRole).where(
            UserRole.user_id == user_id,
            UserRole.role_id == role_id,
            UserRole.scope_type == scope_type,
            UserRole.scope_id == scope_id,
        )
    )


def grant_role(
    db: Session,
    actor: Any,
    target: User,
    role_key: str,
    scope_type: str,
    scope_id: uuid.UUID | None,
    granted_capabilities: list[str] | None = None,
) -> UserRole:
    if target.institution_id != actor.institution_id:
        raise user_not_found()
    scope_id = _grant_scope_id(scope_type, scope_id)

    role = get_role(db, actor.institution_id, role_key)
    ensure_no_escalation(actor, _effective_caps(role, granted_capabilities))
    ensure_may_assign(actor, role.key)

    if _find_grant(db, target.id, role.id, scope_type, scope_id) is not None:
        raise Conflict("The user already holds that role in this scope.", code="ROLE_ALREADY_GRANTED")

    grant = UserRole(
        user_id=target.id,
        role_id=role.id,
        scope_type=scope_type,
        scope_id=scope_id,
        granted_capabilities=sorted(set(granted_capabilities)) if granted_capabilities is not None else None,
        created_by=actor.id,
    )
    db.add(grant)
    db.flush()
    record_audit(
        db,
        "access.role_granted",
        category="access",
        actor_id=actor.id,
        institution_id=actor.institution_id,
        target_type="user",
        target_id=target.id,
        ip=getattr(actor, "ip", None),
        summary=f"Granted role '{role.key}' ({scope_type}) to user",
        meta={"role": role.key, "scope_type": scope_type, "scope_id": str(scope_id) if scope_id else None},
    )
    return grant


# ==================================================================================================
# Who may do what, and where (feature 2): the finer permissions of each role, the signed-in caller
# with the scope of each of their roles, and the checks on sections. Never use `caps` or `holds`
# alone to authorize a section.
# ==================================================================================================


STUDENT_CAPS = {"self.read", "submission.create", "extension.request", "studyplan.manage", "timelog.manage",
           "deadline_swap.request"}
STAFF_READ_CAPS = {"course.read", "assessment.read", "submission.read", "extension.read"}
ADMIN_CAPS = {
    "audit.read", "audit.read_minimal", "config.manage", "role.manage", "user.manage", "mfa.reset",
    "integration.manage", "course.read", "course.manage", "enrollment.manage", "term.archive", "term.manage",
    "submission.read", "extension.read", "analytics.read", "risk.read", "report.export", "support.read",
    "support.manage", "ml.read", "ml.manage", "announcement.manage", "discussion.moderate", "regkeys.manage",
}
# The most a teaching assistant can do. Each grant can narrow it.
TA_CAPS = {
    *STAFF_READ_CAPS, "submission.grade", "workload.read", "discussion.moderate", "assessment.create", "assessment.update",
    "analytics.read", "board.manage", "announcement.manage",
}
DEFAULT_ROLE_CAPS = {
    "admin": ADMIN_CAPS,
    "superadmin": ADMIN_CAPS | {"admin.manage"},
    "registrar": {
        "course.read", "term.manage", "term.archive", "exam.read", "exam.manage", "user.manage", "regkeys.manage",
    },
    "exam_controller": {"course.read", "exam.read"},
    "department_head": {
        "course.read", "assessment.read", "workload.read", "analytics.read", "report.export", "announcement.manage",
    },
    "coordinator": {
        *STAFF_READ_CAPS, "extension.coordinate", "extension.approve", "workload.read", "analytics.read", "risk.read",
        "report.export", "deadline_swap.decide", "announcement.manage", "latepolicy.manage", "penalty.waive",
    },
    "instructor": {
        *STAFF_READ_CAPS, "assessment.create", "assessment.update", "assessment.publish", "submission.grade",
        "penalty.waive", "extension.approve", "deadline_swap.decide", "workload.read", "analytics.read", "risk.read",
        "report.export", "announcement.manage", "discussion.moderate", "board.manage", "enrollment.manage",
    },
    "teaching_assistant": TA_CAPS,
    "advisor": {
        "student.read_assigned", "risk.read", "intervention.manage", "extension.review", "timelog.read_assigned",
        "report.export_student",
    },
    "support": {"support.read", "support.manage", "audit.read_minimal", "extension.review"},
    "student": STUDENT_CAPS,
    "parent": {"guardian.read_linked", "report.export_student"},
}
# The finer permissions that belong to each of the 12 in `roles.CAPABILITY_CATALOG`: switching one of the 12 off, or
# leaving it out of a grant, takes these away too.
FINER = {
    "workload.self": STUDENT_CAPS - {"self.read"},
    "courses.read": STAFF_READ_CAPS | {"self.read", "workload.read", "analytics.read", "risk.read", "report.export",
                                  "exam.read"},
    "courses.write": {
        "course.manage", "enrollment.manage", "term.manage", "term.archive", "assessment.create", "assessment.update",
        "assessment.publish", "submission.grade", "penalty.waive", "latepolicy.manage", "extension.approve",
        "extension.coordinate", "deadline_swap.decide", "announcement.manage", "discussion.moderate", "board.manage",
        "exam.manage",
    },
    "advising.read": {"student.read_assigned", "timelog.read_assigned", "intervention.manage"},
    "guardian.read": {"guardian.read_linked"},
    "users.read": {"support.read"},
    "users.write": {"user.manage"},
    "auth.manage": {"mfa.reset"},
    "roles.write": {"role.manage"},
    "institution.manage": {"config.manage", "integration.manage", "ml.manage"},
}


@dataclass(frozen=True)
class Grant:
    role_key: str
    caps: set[str]
    scope_type: str
    scope_id: uuid.UUID | None


@dataclass
class Principal:
    user: User
    ip: str | None
    grants: list[Grant]

    @property
    def id(self):
        return self.user.id

    @property
    def institution_id(self):
        return self.user.institution_id

    def scopes(self, cap: str) -> dict[str, set[uuid.UUID]]:
        scopes = defaultdict(set)
        for grant in self.grants:
            if cap in grant.caps and grant.scope_id is not None:
                scopes[grant.scope_type].add(grant.scope_id)
        return scopes

    def has_self(self, cap: str) -> bool:
        return any(g.scope_type == "self" and cap in g.caps for g in self.grants)

    @property
    def role_keys(self) -> set[str]:
        return {g.role_key for g in self.grants}

    @property
    def caps(self) -> set[str]:
        return {c for g in self.grants for c in g.caps}

    def holds(self, cap: str) -> bool:
        """In any scope. What the caller then sees or changes is limited to that scope."""
        return any(cap in g.caps for g in self.grants)

    def need(self, *caps: str) -> None:
        if not any(self.holds(cap) for cap in caps):
            raise PermissionDenied()

    def has(self, cap: str) -> bool:
        """In the whole institution."""
        return self.institution_id in self.scopes(cap).get("institution", set())

    def require(self, cap: str) -> None:
        if not self.has(cap):
            raise PermissionDenied()


def _with_overrides(caps: set[str], overrides: dict[str, bool]) -> set[str]:
    """The administrator's changes to a role; the 12 main permissions first, so a finer one can still be changed."""
    for key in sorted(overrides, key=lambda key: key not in FINER):
        if overrides[key]:
            caps = caps | {key}
        else:
            caps = caps - FINER.get(key, set()) - {key}
    return caps


def role_caps(role_key: str, overrides: dict[str, bool], stored: set[str] | None = None) -> set[str]:
    """What a role can do in an institution with these changes. `stored` are permissions kept with a custom role."""
    caps = _with_overrides((stored or set()) | DEFAULT_ROLE_CAPS.get(role_key, set()), overrides)
    return caps & TA_CAPS if role_key == "teaching_assistant" else caps


def academic_principal(db: Session, identity: SignedInUser) -> Principal:
    user = db.get(User, identity.id)
    if not user or not user.institution_id or user.institution_id != identity.institution_id:
        raise PermissionDenied()
    return principal_of(db, user, identity.ip)


def principal_of(db: Session, user: User, ip: str | None = None) -> Principal:
    overrides = {
        r.role_key: r.overrides
        for r in db.scalars(
            select(PermissionOverride).where(PermissionOverride.institution_id == user.institution_id)
        )
    }
    grants = []
    for assignment in user.roles:
        role = assignment.role
        if role.institution_id not in (None, user.institution_id):
            continue
        scope, scope_id = assignment.scope_type, assignment.scope_id
        if scope == "institution":
            if scope_id not in (None, user.institution_id):
                continue
            scope_id = user.institution_id
        caps = role_caps(role.key, overrides.get(role.key, {}), {c.capability for c in role.capabilities})
        if assignment.granted_capabilities is not None:
            granted = set(assignment.granted_capabilities)
            caps &= granted.union(*(FINER.get(key, set()) for key in granted))
        grants.append(Grant(role.key, caps, scope, scope_id))
    return Principal(user, ip, grants)


@dataclass(frozen=True)
class SectionCtx:
    section_id: uuid.UUID
    course_id: uuid.UUID
    department_id: uuid.UUID
    program_id: uuid.UUID | None
    institution_id: uuid.UUID


def section_ctx(db: Session, section_id: uuid.UUID) -> SectionCtx:
    row = db.execute(
        select(Section.id, Course.id, Course.department_id, Cohort.program_id, Course.institution_id)
        .join(Course, Section.course_id == Course.id)
        .outerjoin(Cohort, Section.cohort_id == Cohort.id)
        .where(Section.id == section_id)
    ).first()
    if row is None:
        raise NotFound()
    return SectionCtx(*row)


def can_on_section(p: Principal, cap: str, ctx: SectionCtx) -> bool:
    s = p.scopes(cap)
    return (
        ctx.institution_id in s.get("institution", set())
        or ctx.department_id in s.get("department", set())
        or (ctx.program_id is not None and ctx.program_id in s.get("program", set()))
        or ctx.section_id in s.get("section", set())
    )


def require_section(db: Session, p: Principal, cap: str, section_id: uuid.UUID) -> SectionCtx:
    ctx = section_ctx(db, section_id)
    if ctx.institution_id != p.institution_id:
        raise NotFound()
    if not can_on_section(p, cap, ctx):
        raise PermissionDenied()
    return ctx


def can_on_department(p: Principal, cap: str, department_id: uuid.UUID) -> bool:
    s = p.scopes(cap)
    return p.institution_id in s.get("institution", set()) or department_id in s.get("department", set())


def section_ids_stmt(p: Principal, cap: str) -> Select[tuple[uuid.UUID]]:
    """Section ids where `p` holds `cap`, as a subquery."""
    s = p.scopes(cap)
    conds = []
    if s.get("institution"):
        conds.append(Course.institution_id.in_(s["institution"]))
    if s.get("department"):
        conds.append(Course.department_id.in_(s["department"]))
    if s.get("program"):
        conds.append(Cohort.program_id.in_(s["program"]))
    if s.get("section"):
        conds.append(Section.id.in_(s["section"]))
    stmt = (
        select(Section.id)
        .join(Course, Section.course_id == Course.id)
        .outerjoin(Cohort, Section.cohort_id == Cohort.id)
    )
    return stmt.where(or_(*conds)) if conds else stmt.where(false())


def enrolled_section_ids_stmt(student_id: uuid.UUID) -> Select[tuple[uuid.UUID]]:
    return select(Enrollment.section_id).where(Enrollment.student_id == student_id, Enrollment.status == "active")


def readable_section_ids_stmt(p: Principal, staff_cap: str) -> Select[tuple[uuid.UUID]]:
    """Sections readable as staff (`staff_cap`) or as an enrolled student."""
    staff = section_ids_stmt(p, staff_cap)
    if p.has_self("self.read"):
        return staff.union(enrolled_section_ids_stmt(p.id))  # type: ignore[return-value]
    return staff


def is_enrolled(db: Session, student_id: uuid.UUID, section_id: uuid.UUID) -> bool:
    stmt = select(Enrollment.id).where(
        Enrollment.student_id == student_id, Enrollment.section_id == section_id, Enrollment.status == "active"
    )
    return db.scalar(stmt) is not None


def can_read_section(db: Session, p: Principal, ctx: SectionCtx, staff_cap: str) -> bool:
    if ctx.institution_id != p.institution_id:
        return False
    if can_on_section(p, staff_cap, ctx):
        return True
    return p.has_self("self.read") and is_enrolled(db, p.id, ctx.section_id)


def ensure_writable(db: Session, section: Section) -> None:
    """Archived terms and courses are read-only."""
    course = db.get(Course, section.course_id)
    term = db.get(Term, course.term_id) if course else None
    if course is None or course.status == "archived" or (term is not None and term.status == "archived"):
        raise Conflict("This course's term is archived. Archived terms are read-only.", code="TERM_ARCHIVED")


def assessment_or_404(db: Session, p: Principal, assessment_id: uuid.UUID) -> Assessment:
    assessment = db.get(Assessment, assessment_id)
    if assessment is None:
        raise NotFound()
    ctx = section_ctx(db, assessment.section_id)
    if ctx.institution_id != p.institution_id:
        raise NotFound()
    if can_on_section(p, "assessment.read", ctx):
        return assessment
    if (
        p.has_self("self.read")
        and assessment.state == "published"
        and assessment.canceled_at is None
        and is_enrolled(db, p.id, assessment.section_id)
    ):
        return assessment
    raise NotFound()


def can_view_assessment(db: Session, p: Principal, a: Assessment) -> bool:
    """Staff with `assessment.read` in scope, or an enrolled student once it is published."""
    ctx = section_ctx(db, a.section_id)
    if ctx.institution_id != p.institution_id:
        return False
    if can_on_section(p, "assessment.read", ctx):
        return True
    published = a.state == "published" and a.canceled_at is None
    return p.has_self("self.read") and published and is_enrolled(db, p.id, a.section_id)


def can_manage_late_policy(db: Session, p: Principal, a: Assessment) -> bool:
    ctx = section_ctx(db, a.section_id)
    if ctx.institution_id != p.institution_id:
        return False
    return can_on_section(p, "latepolicy.manage", ctx) or can_on_section(p, "assessment.update", ctx)


# ==================================================================================================
# F04 queries, audit adapter and presentation for courses.
# ==================================================================================================


def audit(db: Session, p: Principal, action: str, category: str, summary: str, **details: Any) -> None:
    record_audit(
        db,
        action,
        category=category,
        summary=summary,
        actor_id=p.id,
        institution_id=p.institution_id,
        ip=p.ip,
        **details,
    )


def role_keys_by_user(db: Session, user_ids: list[uuid.UUID] | set[uuid.UUID]) -> dict[uuid.UUID, set[str]]:
    out: dict[uuid.UUID, set[str]] = defaultdict(set)
    if user_ids:
        rows = db.execute(
            select(UserRole.user_id, Role.key)
            .join(Role, Role.id == UserRole.role_id)
            .join(User, User.id == UserRole.user_id)
            .where(
                UserRole.user_id.in_(list(user_ids)),
                Role.institution_id.is_(None) | (Role.institution_id == User.institution_id),
            )
        )
        for uid, key in rows:
            out[uid].add(key)
    return out


def user_by_email(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == email.strip().lower()))


def current_term(db: Session, institution_id: uuid.UUID) -> Term | None:
    """The active term containing today; else the next upcoming one; else the latest."""
    today = utcnow().date()
    terms = list(db.scalars(select(Term).where(Term.institution_id == institution_id, Term.status == "active")))
    inside = [t for t in terms if t.start_date <= today <= t.end_date]
    if inside:
        return min(inside, key=lambda t: t.end_date)
    upcoming = [t for t in terms if t.start_date > today]
    if upcoming:
        return min(upcoming, key=lambda t: t.start_date)
    return max(terms, key=lambda t: t.end_date) if terms else None


def readable_sections(
    db: Session, p: Principal, cap: str = "course.read", active_only: bool = False
) -> list[Section]:
    """Sections the caller reads as staff (`cap`) or as an enrolled student, with course, term and department
    loaded in the same round trips."""
    stmt = (
        select(Section)
        .join(Course, Course.id == Section.course_id)
        .where(Section.id.in_(readable_section_ids_stmt(p, cap)), Course.institution_id == p.institution_id)
        .options(
            selectinload(Section.course).selectinload(Course.term),
            selectinload(Section.course).selectinload(Course.department),
        )
        .order_by(Course.code, Section.code)
    )
    if active_only:
        stmt = stmt.where(Course.status == "active")
    return list(db.scalars(stmt))


def section_or_404(db: Session, p: Principal, section_id: uuid.UUID, cap: str = "course.read") -> Section:
    section = db.get(Section, section_id)
    if section is None or section.course.institution_id != p.institution_id:
        raise NotFound()
    ctx = section_ctx(db, section_id)
    if not can_read_section(db, p, ctx, cap):
        raise PermissionDenied()
    return section


def is_student(db: Session, user_id: uuid.UUID) -> bool:
    return "student" in role_keys_by_user(db, [user_id]).get(user_id, set())


def section_record(s: Section, p: Principal | None = None) -> dict[str, Any]:
    """The core API's section shape (course management screens)."""
    role = None
    if p is not None:
        role = next((g.role_key for g in p.grants if g.scope_type == "section" and g.scope_id == s.id), None)
        role = role or ("student" if p.has_self("self.read") else None)
    return {
        "id": s.id,
        "course_id": s.course_id,
        "course_code": s.course.code,
        "course_title": s.course.title,
        "code": s.code,
        "cohort_id": s.cohort_id,
        "schedule": list(s.schedule or []),
        "term_status": s.course.term.status,
        "my_role": role,
    }


def letter_grade(percent: float | None) -> str | None:
    if percent is None:
        return None
    for cut, grade in ((90, "A"), (85, "A-"), (80, "B+"), (75, "B"), (70, "B-"), (65, "C+"), (60, "C"), (50, "D")):
        if percent >= cut:
            return grade
    return "F"


def _published():
    return (Assessment.state == "published", Assessment.canceled_at.is_(None))


def _score_rows(
    db: Session, section_ids: list[uuid.UUID], student_id: uuid.UUID | None, now: datetime
) -> dict[uuid.UUID, tuple[Any, Any, Any]]:
    """Per section: (average %, average % in the last 30 days, average % 30-60 days ago)."""
    if not section_ids:
        return {}
    pct_expr = Grade.adjusted_score * 100.0 / Assessment.max_marks
    recent, older = now - timedelta(days=30), now - timedelta(days=60)
    stmt = (
        select(
            Assessment.section_id,
            func.avg(pct_expr),
            func.avg(pct_expr).filter(Grade.graded_at >= recent),
            func.avg(pct_expr).filter(Grade.graded_at >= older, Grade.graded_at < recent),
        )
        .select_from(Grade)
        .join(Submission, Submission.id == Grade.submission_id)
        .join(Assessment, Assessment.id == Submission.assessment_id)
        .join(Section, Section.id == Assessment.section_id)
        .join(User, User.id == Submission.student_id)
        .join(Enrollment, (Enrollment.section_id == Section.id) & (Enrollment.student_id == Submission.student_id))
        .where(
            *_published(),
            Assessment.max_marks > 0,
            Assessment.section_id.in_(section_ids),
            User.institution_id == Section.institution_id,
        )
        .group_by(Assessment.section_id)
    )
    if student_id is not None:
        stmt = stmt.where(Submission.student_id == student_id)
    return {sid: (a, r, o) for sid, a, r, o in db.execute(stmt)}


def _attendance_rows(
    db: Session, section_ids: list[uuid.UUID], student_id: uuid.UUID | None
) -> dict[uuid.UUID, float]:
    if not section_ids:
        return {}
    present = func.count().filter(AttendanceRecord.status.in_(("present", "late", "excused")))
    stmt = (
        select(AttendanceRecord.section_id, func.count(), present)
        .join(Section, Section.id == AttendanceRecord.section_id)
        .join(User, User.id == AttendanceRecord.student_id)
        .where(AttendanceRecord.section_id.in_(section_ids), User.institution_id == Section.institution_id)
        .group_by(AttendanceRecord.section_id)
    )
    if student_id is not None:
        stmt = stmt.where(AttendanceRecord.student_id == student_id)
    return {sid: round(100.0 * ok / total, 1) for sid, total, ok in db.execute(stmt) if total}


def course_cards(db: Session, p: Principal, sections: list[Section], now: datetime) -> list[dict[str, Any]]:
    """Batch card metrics, preferring personal results for an enrolled caller with both roles."""
    sections = [s for s in sections if s.institution_id == p.institution_id]
    if not sections:
        return []
    ids = [s.id for s in sections]
    course_ids = list({s.course_id for s in sections})
    mine = set(
        db.scalars(
            select(Enrollment.section_id).where(
                Enrollment.student_id == p.id, Enrollment.status == "active", Enrollment.section_id.in_(ids)
            )
        )
    )
    # The catalog also includes unenrolled sections. Absence of enrollment isn't a staff grant.
    if not p.has_self("self.read"):
        mine.clear()
    staff_ids = list(
        db.scalars(
            section_ids_stmt(p, "course.read").where(
                Section.id.in_(set(ids) - mine), Section.institution_id == p.institution_id
            )
        )
    )
    visible_ids = mine.union(staff_ids)
    assessments: dict[uuid.UUID, list[tuple[uuid.UUID, str, datetime]]] = defaultdict(list)
    for aid, sid, title, due in db.execute(
        select(Assessment.id, Assessment.section_id, Assessment.title, Assessment.due_at)
        .where(Assessment.section_id.in_(visible_ids), *_published())
        .order_by(Assessment.due_at, Assessment.id)
    ):
        assessments[sid].append((aid, title, due))
    submitted = (
        set(
            db.scalars(
                select(Submission.assessment_id)
                .join(Assessment, Assessment.id == Submission.assessment_id)
                .where(Submission.student_id == p.id, Assessment.section_id.in_(mine), *_published())
            )
        )
        if mine
        else set()
    )
    scores = {**_score_rows(db, staff_ids, None, now), **_score_rows(db, list(mine), p.id, now)}
    attendance = {**_attendance_rows(db, staff_ids, None), **_attendance_rows(db, list(mine), p.id)}
    instructors: dict[uuid.UUID, tuple[str, str]] = {}
    # Section-scoped role grants are the destination's teaching assignments.
    for sid, name, email in db.execute(
        select(UserRole.scope_id, User.full_name, User.email)
        .join(User, User.id == UserRole.user_id)
        .join(Role, Role.id == UserRole.role_id)
        .where(
            UserRole.scope_type == "section",
            UserRole.scope_id.in_(ids),
            Role.key == "instructor",
            User.institution_id == p.institution_id,
        )
        .order_by(UserRole.created_at, UserRole.id)
    ):
        instructors.setdefault(sid, (name, email))
    enrolled_counts = dict(
        db.execute(
            select(Enrollment.section_id, func.count())
            .join(User, User.id == Enrollment.student_id)
            .where(
                Enrollment.section_id.in_(ids),
                Enrollment.status == "active",
                User.institution_id == p.institution_id,
            )
            .group_by(Enrollment.section_id)
        )
        .tuples()
        .all()
    )
    module_counts = dict(
        db.execute(
            select(CourseModule.course_id, func.count())
            .where(CourseModule.course_id.in_(course_ids))
            .group_by(CourseModule.course_id)
        )
        .tuples()
        .all()
    )
    lesson_counts = dict(
        db.execute(
            select(CourseModule.course_id, func.count(CourseLesson.id))
            .join(CourseLesson, CourseLesson.module_id == CourseModule.id)
            .where(CourseModule.course_id.in_(course_ids))
            .group_by(CourseModule.course_id)
        )
        .tuples()
        .all()
    )
    my_done = (
        dict(
            db.execute(
                select(CourseModule.course_id, func.count())
                .select_from(LessonProgress)
                .join(CourseLesson, CourseLesson.id == LessonProgress.lesson_id)
                .join(CourseModule, CourseModule.id == CourseLesson.module_id)
                .where(LessonProgress.student_id == p.id, CourseModule.course_id.in_(course_ids))
                .group_by(CourseModule.course_id)
            )
            .tuples()
            .all()
        )
        if mine
        else {}
    )
    section_done = (
        dict(
            db.execute(
                select(Enrollment.section_id, func.count())
                .select_from(LessonProgress)
                .join(CourseLesson, CourseLesson.id == LessonProgress.lesson_id)
                .join(CourseModule, CourseModule.id == CourseLesson.module_id)
                .join(
                    Enrollment,
                    (Enrollment.student_id == LessonProgress.student_id) & (Enrollment.status == "active"),
                )
                .join(
                    Section, (Section.id == Enrollment.section_id) & (Section.course_id == CourseModule.course_id)
                )
                .join(User, User.id == Enrollment.student_id)
                .where(Enrollment.section_id.in_(staff_ids), User.institution_id == p.institution_id)
                .group_by(Enrollment.section_id)
            )
            .tuples()
            .all()
        )
        if staff_ids
        else {}
    )
    today = now.date()
    cards = []
    for s in sections:
        course, term = s.course, s.course.term
        is_mine = s.id in mine
        rows = assessments.get(s.id, [])
        upcoming = next((row for row in rows if row[2] > now), None)
        score, recent, older = scores.get(s.id, (None, None, None))
        lessons = lesson_counts.get(course.id, 0)
        if is_mine:
            completed = sum(aid in submitted for aid, _, _ in rows)
            progress = round(100.0 * my_done.get(course.id, 0) / lessons, 1) if lessons else 0.0
        else:
            completed = sum(due <= now for _, _, due in rows)
            students = enrolled_counts.get(s.id, 0)
            progress = (
                round(100.0 * section_done.get(s.id, 0) / (lessons * students), 1) if lessons and students else 0.0
            )
        status = "upcoming" if term.start_date > today else "completed" if term.end_date < today else "active"
        name, email = instructors.get(s.id, ("Not assigned", ""))
        cards.append(
            {
                "id": str(s.id),
                "code": course.code,
                "section": s.code,
                "name": course.title,
                "instructor": name,
                "instructorEmail": email,
                "department": course.department.name,
                "semester": term.name,
                "credits": float(course.credits),
                "progress": progress,
                "totalModules": module_counts.get(course.id, 0),
                "totalAssignments": len(rows),
                "completedAssignments": completed,
                "nextDeadline": upcoming[2].isoformat() if upcoming else None,
                "nextDeadlineTitle": upcoming[1] if upcoming else None,
                "status": status,
                "color": course.color,
                "icon": course.icon,
                "description": course.description,
                "objectives": list(course.objectives or []),
                "enrolledStudents": enrolled_counts.get(s.id, 0),
                "attendance": attendance.get(s.id, 0.0),
                "performanceScore": round(float(score), 1) if score is not None else 0.0,
                "improvement": round(float(recent) - float(older), 1)
                if recent is not None and older is not None
                else 0.0,
                "grade": letter_grade(float(score)) if is_mine and score is not None else None,
                "remainingLessons": round(lessons * (1 - progress / 100)) if lessons else 0,
                "schedule": list(s.schedule or []),
            }
        )
    return cards


# ==================================================================================================
# The wording of every notification (feature 17), and the check on wording that an institution
# chooses itself.
# ==================================================================================================


TEMPLATE_FIELDS = ("title", "body", "why")
TEMPLATE_MAX_LEN = {"title": 200, "body": 2000, "why": 300}
# Security and recovery messages carry codes and links; institutions can't reword them.
LOCKED_TEMPLATE_KINDS = frozenset(
    {"otp_email", "password_reset", "email_verification", "signup_existing_account", "passkey_added"}
)
NOTIFICATION_TEMPLATES: dict[str, dict[str, str]] = {
    "reminder": {
        "title": "{title} is due {relative}",
        "body": "{course}: {title} is due {when}.",
        "why": "You're enrolled in {course} and reminders are on for deadlines.",
    },
    "group_assigned": {
        "title": "You're in {group}",
        "body": "{course}: you've been placed in {group} for {title}. Open Project boards to meet your team.",
        "why": "You're enrolled in {course}, and its staff assigned project groups.",
    },
    "assessment_published": {
        "title": "New {kind}: {title}",
        "body": "{course} published {title}, due {when}.",
        "why": "You're enrolled in {course}.",
    },
    "assessment_rescheduled": {
        "title": "{title} has a new due date",
        "body": "{course} moved {title} from {old_when} to {when}.",
        "why": "You're enrolled in {course} and this deadline changed.",
    },
    "extension_requested": {
        "title": "Extension requested for {title}",
        "body": "{student} requested an extension for {title} to {when}.",
        "why": "You review extension requests for {course}.",
    },
    "extension_decision": {
        "title": "Extension {decision_label} for {title}",
        "body": "Your extension request for {title} was {decision_label}. {comment}",
        "why": "You requested an extension for {title}.",
    },
    "extension_reviewed": {
        "title": "{role} reviewed {student}'s extension for {title}",
        "body": "{reviewer} ({role}) {recommendation} for {title} in {course}.",
        "why": "You review extension requests for {course}.",
    },
    "grade_posted": {
        "title": "Grade posted for {title}",
        "body": "Your grade for {title} in {course} is available.",
        "why": "You submitted {title}.",
    },
    "announcement": {"title": "{title}", "body": "{body}", "why": "You're a member of {scope_name}."},
    "escalation": {"title": "{student_name} may need support", "body": "{summary}", "why": "{why}"},
    "staff_reminder": {"title": "{title} {relative}", "body": "{context}: {title} — {when}.", "why": "{why}"},
    "mention": {
        "title": "{author} mentioned you",
        "body": "{author} mentioned you in a discussion on {title}.",
        "why": "Someone mentioned you in a discussion you can see.",
    },
    "digest": {"title": "Your {period} summary", "body": "{summary}", "why": "You chose to receive a {period} digest."},
    "report_ready": {
        "title": "Your report is ready",
        "body": "The {kind} report you requested is ready to download.",
        "why": "You requested this report.",
    },
    "exam_timetable_published": {
        "title": "Exam timetable published for {term}",
        "body": "The exam timetable for {term} is now available in your calendar.",
        "why": "You're enrolled in a course with an exam this term.",
    },
    "ticket_update": {
        "title": "Support ticket updated: {subject}",
        "body": "Your ticket is now {status}.",
        "why": "You opened this support ticket.",
    },
    "risk_review": {
        "title": "{count} students need a check-in",
        "body": "{count} of your assigned students are currently at high risk. Review them on your dashboard.",
        "why": "You're the academic advisor for these students.",
    },
    "guardian_linked": {
        "title": "{guardian} can now see your selected information",
        "body": "{guardian} used your code and is now linked to your account. You can end the link in Settings.",
        "why": "You created a guardian invite code.",
    },
    "otp_email": {
        "title": "Your sign-in code",
        "body": "Your sign-in code is {code}. It expires in 10 minutes. If you didn't try to sign in, change your "
        "password.",
        "why": "Someone is signing in to your account.",
    },
    "email_verification": {
        "title": "Confirm your email address",
        "body": "Your confirmation code for {app} is {code}. Enter it on the confirmation page, or open this link: "
        "{link} (valid for {hours} hours). If you didn't expect this, ignore it.",
        "why": "An account was created or its email was changed.",
    },
    "signup_existing_account": {
        "title": "Someone tried to create an account with your email",
        "body": "Someone tried to sign up for {app} with this email address, which already has an account. If it was "
        "you, sign in or reset your password: {link}. If not, you can ignore this email.",
        "why": "Sign-up was attempted with your email address.",
    },
    "passkey_added": {
        "title": "A passkey was added to your account",
        "body": 'A passkey named "{name}" was added to your {app} account. If this wasn\'t you, remove it in '
        "Settings > Security and change your password.",
        "why": "Passkeys can sign in to your account, so every new one is announced.",
    },
    "password_reset": {
        "title": "Reset your password",
        "body": "Use this link to reset your password. It expires in {minutes} minutes and works once: {link}\n"
        "If you didn't ask for this, ignore this email.",
        "why": "A password reset was requested for your account.",
    },
}


class _BlankMissing(dict[str, Any]):
    def __missing__(self, key: str) -> str:
        return ""


def render_template(
    kind: str, ctx: dict[str, Any], overrides: dict[str, dict[str, str]] | None = None
) -> dict[str, str]:
    template = dict(NOTIFICATION_TEMPLATES[kind])
    if overrides and kind not in LOCKED_TEMPLATE_KINDS:
        template.update({k: v for k, v in (overrides.get(kind) or {}).items() if k in TEMPLATE_FIELDS})
    values = _BlankMissing(ctx)
    return {k: v.format_map(values) for k, v in template.items()}


def validate_template_overrides(value: dict[str, dict[str, str]]) -> dict[str, dict[str, str]]:
    """Each override names a known, unlocked kind, uses only title/body/why within length limits, and only the
    placeholders the built-in template provides."""
    out: dict[str, dict[str, str]] = {}
    for kind, fields in value.items():
        if kind not in NOTIFICATION_TEMPLATES:
            raise ValidationFailed(f"There's no notification template called '{kind}'.", code="INVALID_TEMPLATE")
        if kind in LOCKED_TEMPLATE_KINDS:
            raise ValidationFailed("Security message templates can't be changed.", code="TEMPLATE_LOCKED")
        if set(fields) - set(TEMPLATE_FIELDS):
            raise ValidationFailed("Templates have only a title, body and reason (why).", code="INVALID_TEMPLATE")
        allowed = set().union(*(template_placeholders(NOTIFICATION_TEMPLATES[kind][f]) for f in TEMPLATE_FIELDS))
        clean: dict[str, str] = {}
        for name, text in fields.items():
            text = text.strip()
            if not text:
                raise ValidationFailed(f"The {name} can't be empty.", code="INVALID_TEMPLATE")
            if len(text) > TEMPLATE_MAX_LEN[name]:
                raise ValidationFailed(
                    f"The {name} can be at most {TEMPLATE_MAX_LEN[name]} characters.", code="INVALID_TEMPLATE"
                )
            try:
                extra = template_placeholders(text) - allowed
            except ValueError as exc:
                raise ValidationFailed(str(exc), code="INVALID_TEMPLATE") from exc
            if extra:
                raise ValidationFailed(
                    "Unknown placeholder(s): "
                    + ", ".join("{" + x + "}" for x in sorted(extra))
                    + ". Available: "
                    + ", ".join("{" + x + "}" for x in sorted(allowed)),
                    code="INVALID_TEMPLATE",
                    details={"unknown": sorted(extra), "allowed": sorted(allowed)},
                )
            clean[name] = text
        if clean:
            out[kind] = clean
    return out


# ==================================================================================================
# Institution settings (feature 25): what can be set, its default and its check. Stored in
# `Institution.settings`.
# ==================================================================================================


class LatePolicyDefault(BaseModel):
    mode: Literal["no_late", "grace_only", "per_day"] = "per_day"
    grace_minutes: int = Field(15, ge=0, le=1440)
    percent_per_day: float = Field(10, ge=0, le=100)
    max_deduction_percent: float = Field(50, ge=0, le=100)
    hard_cutoff_hours: int | None = Field(120, ge=0)


class WorkloadThresholds(BaseModel):
    light_max: float = Field(0.5, gt=0)  # ratio < light_max => light
    moderate_max: float = Field(0.8, gt=0)  # < moderate_max => moderate
    heavy_max: float = Field(1.0, gt=0)  # <= heavy_max => heavy; above => overloaded


class EscalationRules(BaseModel):
    missed_enabled: bool = True
    repeated_missed_threshold: int = Field(3, ge=2)
    repeated_missed_window_days: int = Field(30, ge=1)
    at_risk_min_level: Literal["watch", "elevated", "high"] = "elevated"
    notify_advisor: bool = True
    notify_instructor: bool = True
    notify_ta: bool = True
    notify_guardian: bool = True


class RiskRules(BaseModel):
    window_days: int = Field(14, ge=1, le=120)
    missing_watch: int = Field(1, ge=1)
    missing_elevated: int = Field(2, ge=1)
    missing_high: int = Field(3, ge=1)
    late_rate_watch: float = Field(0.3, ge=0, le=1)
    overloaded_weeks_watch: int = Field(1, ge=1)


@dataclass(frozen=True)
class SettingDef:
    default: Any
    type_: Any  # a pydantic model class or a TypeAdapter
    description: str


GUARDIAN_FIELD_CATALOG = frozenset({"deadlines", "workload_level", "submission_status", "grades"})
SETTINGS_REGISTRY: dict[str, SettingDef] = {
    "workload.thresholds": SettingDef(
        WorkloadThresholds().model_dump(),
        WorkloadThresholds,
        "Weekly workload level boundaries as a ratio of estimated hours to available hours.",
    ),
    "workload.daily_thresholds": SettingDef(
        WorkloadThresholds().model_dump(),
        WorkloadThresholds,
        "Daily workload level boundaries (ratio of the day's hours to daily available hours).",
    ),
    "workload.spread_days": SettingDef(
        7,
        TypeAdapter(int),
        "An assessment's estimated effort is spread evenly over this many days before it is due "
        "(or from its release date, if later).",
    ),
    "clash.major_weight_min": SettingDef(15.0, TypeAdapter(float), "Assessments with weight >= this % count as major."),
    "clash.major_types": SettingDef(
        ["exam", "project"], TypeAdapter(list[str]), "Assessment types that always count as major."
    ),
    "clash.window_hours": SettingDef(
        24,
        TypeAdapter(int),
        "Two major assessments for the same students due within this many hours (or on the same local day) clash.",
    ),
    "clash.suggestion_range_days": SettingDef(
        7, TypeAdapter(int), "Alternative dates are searched within +/- this many days."
    ),
    "calendar.weekend_days": SettingDef(
        [5, 6], TypeAdapter(list[int]), "Weekend days (Mon=0..Sun=6); excluded from alternative-date suggestions."
    ),
    "extensions.coordinator_threshold_days": SettingDef(
        7, TypeAdapter(int), "Requests longer than this also need Course Coordinator approval."
    ),
    "extensions.notify_advisor": SettingDef(
        True, TypeAdapter(bool), "Notify the student's assigned advisor of extension requests."
    ),
    "late.default_policy": SettingDef(
        LatePolicyDefault().model_dump(),
        LatePolicyDefault,
        "Late policy used when neither the assessment nor the course defines one.",
    ),
    "reminders.offsets_minutes": SettingDef(
        [10080, 4320, 1440, 120],
        TypeAdapter(list[int]),
        "Reminder offsets before the effective due date (7d, 3d, 24h, 2h).",
    ),
    "notifications.retry_max_attempts": SettingDef(5, TypeAdapter(int), "Delivery retry limit."),
    "notifications.retry_base_seconds": SettingDef(
        60, TypeAdapter(int), "Exponential backoff base: delay = base * 2^(attempt-1)."
    ),
    "escalation.rules": SettingDef(
        EscalationRules().model_dump(), EscalationRules, "Escalation rules for missed work."
    ),
    "risk.rules": SettingDef(RiskRules().model_dump(), RiskRules, "Early-warning thresholds."),
    "analytics.min_cohort_size": SettingDef(
        10, TypeAdapter(int), "Groups smaller than this are suppressed in aggregate views."
    ),
    "studyplan.buffer_hours": SettingDef(
        24, TypeAdapter(int), "Study blocks finish at least this long before the due time."
    ),
    "guardian.allowed_fields": SettingDef(
        ["deadlines", "workload_level", "submission_status"],
        TypeAdapter(list[str]),
        "Fields a guardian link may ever expose (policy ceiling).",
    ),
    "guardian.require_student_consent": SettingDef(
        True, TypeAdapter(bool), "Guardian links need the student's consent before activation."
    ),
    "signup.students_open": SettingDef(
        True, TypeAdapter(bool), "Students can create their own accounts (email confirmation required)."
    ),
    "signup.student_key_required": SettingDef(
        True, TypeAdapter(bool), "Students need a registration key. If off, anyone can create a student account."
    ),
    "signup.guardians_open": SettingDef(
        True, TypeAdapter(bool), "Parents/guardians can sign up with a code issued by a student."
    ),
    "signup.allowed_email_domains": SettingDef(
        [], TypeAdapter(list[str]), "If set, self sign-up is limited to these email domains (e.g. uni.edu)."
    ),
    "notifications.templates": SettingDef(
        {},
        TypeAdapter(dict[str, dict[str, str]]),
        "Institution wording for notification templates (title, body, why), keyed by kind. Only the placeholders of "
        "the built-in template may be used; security templates can't be changed.",
    ),
}
# The admin "System thresholds" screen: (id, setting key, sub-key, name, unit, category).
UI_THRESHOLDS: list[tuple[str, str, str | None, str, str, str]] = [
    ("weekly-light", "workload.thresholds", "light_max", "Light week below", "× available hours", "workload"),
    ("weekly-moderate", "workload.thresholds", "moderate_max", "Moderate week below", "× available hours", "workload"),
    ("weekly-heavy", "workload.thresholds", "heavy_max", "Overloaded week above", "× available hours", "workload"),
    ("spread-days", "workload.spread_days", None, "Spread effort over", "days", "workload"),
    ("clash-window", "clash.window_hours", None, "Deadline clash window", "hours", "workload"),
    ("major-weight", "clash.major_weight_min", None, "Major assessment weight from", "%", "workload"),
    ("late-grace", "late.default_policy", "grace_minutes", "Default grace period", "minutes", "late_policy"),
    ("late-per-day", "late.default_policy", "percent_per_day", "Default late penalty", "% per day", "late_policy"),
    ("late-max", "late.default_policy", "max_deduction_percent", "Maximum late penalty", "%", "late_policy"),
    ("late-cutoff", "late.default_policy", "hard_cutoff_hours", "Late submissions close after", "hours", "late_policy"),
    (
        "esc-repeat",
        "escalation.rules",
        "repeated_missed_threshold",
        "Escalate after missed deadlines",
        "missed",
        "escalation",
    ),
    ("esc-window", "escalation.rules", "repeated_missed_window_days", "Missed-deadline window", "days", "escalation"),
    (
        "ext-coordinator",
        "extensions.coordinator_threshold_days",
        None,
        "Coordinator approval for extensions over",
        "days",
        "escalation",
    ),
    ("retry-max", "notifications.retry_max_attempts", None, "Notification delivery retries", "attempts", "reminders"),
    ("min-cohort", "analytics.min_cohort_size", None, "Hide analytics for groups smaller than", "students", "workload"),
]


# Settings that the older settings page has under another name. Both pages change the same stored value.
STORED_AS = {
    "signup.students_open": "signup.student_open",
    "signup.guardians_open": "signup.parent_open",
    "signup.allowed_email_domains": "signup.student_email_domains",
    "clash.suggestion_range_days": "clash.suggestion_days",
}


def get_setting(db: Session, institution_id: uuid.UUID | None, key: str) -> Any:
    """The institution's value, or else the default."""
    if key not in SETTINGS_REGISTRY:
        raise NotFound(f"There's no setting called '{key}'.")
    return institution_settings(db, institution_id).get(STORED_AS.get(key, key), SETTINGS_REGISTRY[key].default)


def _validate_setting(key: str, value: Any) -> Any:
    definition = SETTINGS_REGISTRY[key]
    try:
        if isinstance(definition.type_, type) and issubclass(definition.type_, BaseModel):
            return definition.type_.model_validate(value).model_dump()
        return definition.type_.validate_python(value)
    except ValidationError as exc:
        raise ValidationFailed(
            f"That value isn't valid for '{key}'. {definition.description}",
            code="INVALID_SETTING",
            details={"errors": [e["msg"] for e in exc.errors()]},
        ) from exc


def set_setting(db: Session, p: Principal, key: str, value: Any) -> Any:
    """Validate, store and audit (before/after) an institution setting. Returns the new value."""
    if key not in SETTINGS_REGISTRY:
        raise NotFound(f"There's no setting called '{key}'.")
    new = _validate_setting(key, value)
    if key in ("workload.thresholds", "workload.daily_thresholds") and not (
        new["light_max"] < new["moderate_max"] <= new["heavy_max"]
    ):
        raise ValidationFailed("Thresholds must increase: light < moderate <= heavy.", code="INVALID_SETTING")
    if key == "guardian.allowed_fields" and not set(new) <= GUARDIAN_FIELD_CATALOG:
        message = "Allowed guardian fields must come from: " + ", ".join(sorted(GUARDIAN_FIELD_CATALOG))
        raise ValidationFailed(message, code="INVALID_SETTING")
    if key == "notifications.templates":
        new = validate_template_overrides(new)
    old = get_setting(db, p.institution_id, key)
    _store_setting(db, p, key, new)
    _audit_change(db, p, "config.setting_changed", key, f"Setting '{key}' changed", {"before": old, "after": new})
    return new


def clear_setting(db: Session, p: Principal, key: str) -> None:
    """Back to the default."""
    old = get_setting(db, p.institution_id, key)
    _store_setting(db, p, key)
    _audit_change(db, p, "config.setting_reset", key, f"Setting '{key}' reset to default", {"before": old})


def _store_setting(db: Session, p: Principal, key: str, *value: Any) -> None:
    """Keep the value, or without one forget it."""
    institution = db.get_one(Institution, p.institution_id)
    stored = STORED_AS.get(key, key)
    kept = {k: v for k, v in (institution.settings or {}).items() if k != stored}
    institution.settings = kept | ({stored: value[0]} if value else {})
    db.flush()


def _audit_change(db: Session, p: Principal, action: str, key: str, summary: str, meta: dict[str, Any]) -> None:
    audit(db, p, action, "config", summary, target_type="setting", meta={"key": key, **meta})


def settings_rows(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require("config.manage")
    stored = institution_settings(db, p.institution_id)
    return [
        {
            "key": key,
            "value": get_setting(db, p.institution_id, key),
            "default": d.default,
            "description": d.description,
            "overridden": STORED_AS.get(key, key) in stored,
        }
        for key, d in SETTINGS_REGISTRY.items()
    ]


def update_setting(db: Session, p: Principal, key: str, value: Any) -> dict[str, Any]:
    p.require("config.manage")
    new = set_setting(db, p, key, value)
    d = SETTINGS_REGISTRY[key]
    return {"key": key, "value": new, "default": d.default, "description": d.description, "overridden": True}


def system_thresholds(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require("config.manage")
    out = []
    for tid, key, sub, name, unit, category in UI_THRESHOLDS:
        value = get_setting(db, p.institution_id, key)
        if sub is not None:
            value = value.get(sub) if isinstance(value, dict) else None
        out.append(
            {
                "id": tid,
                "name": name,
                "description": SETTINGS_REGISTRY[key].description,
                "value": "" if value is None else str(value),
                "unit": unit,
                "category": category,
            }
        )
    return out


def update_threshold(db: Session, p: Principal, threshold_id: str, raw: str) -> dict[str, Any]:
    p.require("config.manage")
    spec = next((t for t in UI_THRESHOLDS if t[0] == threshold_id), None)
    if spec is None:
        raise NotFound()
    _, key, sub, *_ = spec
    text = raw.strip()
    try:
        parsed: Any = None if text == "" else float(text) if "." in text else int(text)
    except ValueError as exc:
        raise ValidationFailed("Enter a number.") from exc
    if sub is not None:
        parsed = {**get_setting(db, p.institution_id, key), sub: parsed}
    set_setting(db, p, key, parsed)
    return next(t for t in system_thresholds(db, p) if t["id"] == threshold_id)


def reset_setting(db: Session, p: Principal, key: str) -> dict[str, Any]:
    p.require("config.manage")
    clear_setting(db, p, key)
    d = SETTINGS_REGISTRY[key]
    return {"key": key, "value": d.default, "default": d.default, "description": d.description, "overridden": False}


# ==================================================================================================
# F03 sidebar presentation only. Authorization stays in the destination role system.
# ==================================================================================================


ROLE_LABELS = {key: role["name"] for key, role in SYSTEM_ROLES.items()}
ROLE_PRECEDENCE = [
    "superadmin",
    "admin",
    "registrar",
    "department_head",
    "coordinator",
    "instructor",
    "teaching_assistant",
    "advisor",
    "support",
    "parent",
    "student",
]

UI_PERMISSIONS: dict[str, dict[str, Any]] = {
    "dashboard.access": {"always": True},
    "notifications.access": {"always": True},
    "settings.access": {"always": True},
    "support.access": {"always": True},
    "courses.access": {"any": ["self.read", "course.read"], "grants": ["course.read"]},
    "calendar.access": {
        "any": ["self.read", "course.read", "exam.read", "guardian.read_linked"],
        "grants": ["course.read"],
    },
    "workload.access": {
        "any": ["self.read", "workload.read"],
        "grants": ["workload.read"],
    },
    "planner.access": {"any": ["studyplan.manage"], "grants": ["studyplan.manage"]},
    "analytics.access": {
        "any": ["analytics.read", "risk.read"],
        "grants": ["analytics.read"],
    },
    "assessments.access": {
        "any": ["self.read", "assessment.read"],
        "grants": ["assessment.read"],
    },
    "extensions.access": {
        "any": ["extension.request", "extension.read"],
        "grants": ["extension.read"],
    },
    "projects.access": {
        "any": ["self.read", "course.read", "student.read_assigned", "board.manage"],
        "grants": ["board.manage"],
    },
    "messages.access": {
        "any": ["self.read", "course.read", "student.read_assigned", "board.manage"],
        "grants": ["course.read"],
    },
    "announcements.access": {
        "any": ["self.read", "course.read", "announcement.manage"],
        "grants": ["course.read"],
    },
    "advisees.access": {
        "any": ["student.read_assigned"],
        "grants": ["student.read_assigned"],
    },
    "exams.access": {"any": ["exam.read"], "grants": ["exam.read"]},
    "terms.access": {"any": ["term.manage"], "grants": ["term.manage"]},
    "courses.manage": {
        "any": ["course.manage", "enrollment.manage"],
        "grants": ["enrollment.manage"],
    },
    "admins.manage": {"any": ["admin.manage"], "grants": ["admin.manage"]},
    "users.access": {"any": ["user.manage"], "grants": ["user.manage"]},
    "regkeys.access": {"any": ["regkeys.manage"], "grants": ["regkeys.manage"]},
    "roles.access": {"any": ["role.manage"], "grants": ["role.manage"]},
    "settings.manage": {"any": ["config.manage"], "grants": ["config.manage"]},
    "ml.access": {"any": ["ml.read"], "grants": ["ml.read"]},
    "audit.access": {
        "any": ["audit.read", "audit.read_minimal"],
        "grants": ["audit.read_minimal"],
    },
    "grading.grade": {"any": ["submission.grade"], "grants": ["submission.grade"]},
    "extensions.review": {
        "any": ["extension.approve", "extension.coordinate"],
        "grants": ["extension.approve"],
    },
    "exams.publish": {"any": ["exam.manage"], "grants": ["exam.manage"]},
    "report_export": {
        "any": ["report.export", "report.export_student"],
        "grants": ["report.export"],
    },
    "extensions.advise": {"any": ["extension.review"], "grants": ["extension.review"]},
    "latepolicy.manage": {
        "any": ["latepolicy.manage", "assessment.update"],
        "grants": ["latepolicy.manage"],
    },
    "timelogs.advisee": {
        "any": ["timelog.read_assigned"],
        "grants": ["timelog.read_assigned"],
    },
}

NAV_TREE: list[dict[str, Any]] = [
    {
        "title": "Overview",
        "items": [
            {
                "label": "Dashboard",
                "href": "/dashboard",
                "icon": "LayoutDashboard",
                "permission": "dashboard.access",
                "roleHome": True,
            },
            {
                "label": "Courses",
                "href": "/courses",
                "icon": "BookOpen",
                "permission": "courses.access",
            },
            {
                "label": "Calendar",
                "href": "/calendar",
                "icon": "CalendarDays",
                "permission": "calendar.access",
            },
            {
                "label": "Workload",
                "href": "/workload",
                "icon": "Gauge",
                "permission": "workload.access",
            },
            {
                "label": "Planner",
                "href": "/planner",
                "icon": "GanttChartSquare",
                "permission": "planner.access",
            },
            {
                "label": "Analytics",
                "href": "/analytics",
                "icon": "ChartColumnBig",
                "permission": "analytics.access",
            },
            {
                "label": "Reports",
                "href": "/reports",
                "icon": "FileBarChart",
                "permission": "report_export",
            },
            {
                "label": "Notifications",
                "href": "/notifications",
                "icon": "Bell",
                "permission": "notifications.access",
                "badge": "notifications",
            },
        ],
    },
    {
        "title": "Teaching & learning",
        "items": [
            {
                "label": "Assessments",
                "href": "/assessments",
                "icon": "ClipboardList",
                "permission": "assessments.access",
                "badge": "grading",
            },
            {
                "label": "Extensions",
                "href": "/extensions",
                "icon": "FileClock",
                "permission": "extensions.access",
            },
            {
                "label": "Project boards",
                "href": "/projects",
                "icon": "KanbanSquare",
                "permission": "projects.access",
            },
            {
                "label": "Groups",
                "href": "/projects",
                "icon": "Users",
                "permission": "projects.access",
            },
            {
                "label": "Messages",
                "href": "/messages",
                "icon": "Mail",
                "permission": "messages.access",
            },
            {
                "label": "Advisees",
                "href": "/advisees",
                "icon": "Users",
                "permission": "advisees.access",
            },
            {
                "label": "Announcements",
                "href": "/announcements",
                "icon": "Megaphone",
                "permission": "announcements.access",
            },
        ],
    },
    {
        "title": "Administration",
        "items": [
            {
                "label": "Examinations",
                "href": "/examinations",
                "icon": "FileSpreadsheet",
                "permission": "exams.access",
            },
            {
                "label": "Super admin",
                "href": "/super-admin",
                "icon": "Crown",
                "permission": "admins.manage",
            },
            {
                "label": "Course management",
                "href": "/course-management",
                "icon": "LibraryBig",
                "permission": "courses.manage",
            },
            {
                "label": "Terms & holidays",
                "href": "/terms",
                "icon": "CalendarRange",
                "permission": "terms.access",
            },
            {
                "label": "Users",
                "href": "/users",
                "icon": "Users",
                "permission": "users.access",
            },
            {
                "label": "Registration keys",
                "href": "/registration-keys",
                "icon": "KeyRound",
                "permission": "regkeys.access",
            },
            {
                "label": "Roles & permissions",
                "href": "/roles-permissions",
                "icon": "ShieldCheck",
                "permission": "roles.access",
            },
            {
                "label": "System settings",
                "href": "/settings?tab=system",
                "icon": "Settings",
                "permission": "settings.manage",
            },
            {
                "label": "ML models",
                "href": "/ml-models",
                "icon": "BrainCircuit",
                "permission": "ml.access",
            },
            {
                "label": "Audit log",
                "href": "/audit-log",
                "icon": "ScrollText",
                "permission": "audit.access",
            },
            {
                "label": "Support",
                "href": "/support",
                "icon": "LifeBuoy",
                "permission": "support.access",
                "badge": "tickets",
            },
        ],
    },
]

ROLE_HOME = {
    "student": "/dashboard",
    "instructor": "/instructor",
    "teaching_assistant": "/teaching-assistant",
    "coordinator": "/coordinator",
    "department_head": "/department-head",
    "advisor": "/advisor",
    "parent": "/parent",
    "registrar": "/registrar",
    "admin": "/admin",
    "superadmin": "/super-admin",
    "support": "/support",
}


def ui_flags(capabilities: set[str]) -> dict[str, bool]:
    return {
        key: bool(rule.get("always"))
        or bool(capabilities.intersection(rule.get("any", [])))
        for key, rule in UI_PERMISSIONS.items()
    }


def nav_for(role: str, flags: dict[str, bool]) -> list[dict[str, Any]]:
    home = ROLE_HOME.get(role, "/dashboard")
    groups = []
    for group in NAV_TREE:
        items = []
        for item in group["items"]:
            if not flags.get(item["permission"]):
                continue
            entry = {k: v for k, v in item.items() if k != "roleHome"}
            if item.get("roleHome"):
                entry["href"] = home
            items.append(entry)
        if items:
            groups.append({"title": group["title"], "items": items})
    return groups


# ==================================================================================================
# F03 self-service profile and preference operations.
# ==================================================================================================


def initials_of(name: str) -> str:
    """Initials for an avatar, skipping titles such as Dr or Prof."""
    words = [
        w for w in re.split(r"\s+", name.replace(".", " ")) if w and w[0].isalpha()
    ]
    words = [
        w for w in words if w.lower() not in {"dr", "prof", "mr", "mrs", "ms"}
    ] or words
    return "".join(w[0] for w in words[:2]).upper() or "?"


def _profile_owner(db: Session, p: SignedInUser) -> User:
    user = db.get(User, p.id)
    if user is None:
        raise NotAuthenticated()
    return user


def _own_profile(db: Session, p: SignedInUser, user: User) -> dict[str, Any]:
    role = next(
        (key for key in ROLE_PRECEDENCE if key in p.roles),
        next(iter(p.roles), "student"),
    )
    label = next(
        (grant.role.name for grant in user.roles if grant.role.key == role),
        role.replace("_", " ").title(),
    )
    active = user.last_active_at or user.last_login_at
    row: dict[str, Any] = {
        "id": str(user.id),
        "name": user.full_name,
        "email": user.email,
        "phone": user.phone,
        "role": role,
        "roleName": label,
        "roles": p.roles,
        "department": user.department or None,
        "avatarInitials": user.avatar_initials or initials_of(user.full_name),
        "title": user.title or label,
        "status": user.status,
        "lastActive": active.isoformat() if active else None,
        "created_at": user.created_at.isoformat(),
        "timezone": user.timezone,
    }
    if "student" in p.roles:
        row["studentId"] = user.external_id
        term = current_term(db, user.institution_id) if user.institution_id else None
        if term:
            row["semester"] = term.name
    elif user.external_id:
        row["employeeId"] = user.external_id
    if role == "parent":
        student = db.scalar(
            select(User)
            .join(GuardianLink, GuardianLink.student_id == User.id)
            .where(
                GuardianLink.guardian_id == p.id,
                GuardianLink.status == "active",
                User.institution_id == p.institution_id,
            )
        )
        row["linkedStudentId"] = (
            (student.external_id or str(student.id)) if student else None
        )
    return row


def my_profile(db: Session, p: SignedInUser) -> dict[str, Any]:
    user = _profile_owner(db, p)
    now = utcnow()
    active = as_utc(user.last_active_at)
    if active is None or now - active > timedelta(minutes=5):
        user.last_active_at = now
    profile = _own_profile(db, p, user)
    flags = ui_flags(p.capabilities)
    if user.institution_id:
        # What each role allows, with its scope. The checks still happen on each request.
        caller = academic_principal(db, p)
        flags = ui_flags(caller.caps)
        flags["calendar.access"] = (
            caller.has_self("self.read") or bool(caller.scopes("assessment.read"))
            or caller.has("exam.read") or caller.has("guardian.read_linked")
        )
        flags["terms.access"] = caller.has("term.manage")
    return {
        "user": profile,
        "permissions": flags,
        "nav": nav_for(profile["role"], flags),
    }


def update_profile(
    db: Session, p: SignedInUser, changes: dict[str, Any]
) -> dict[str, Any]:
    user = _profile_owner(db, p)
    for key in ("full_name", "phone", "timezone"):
        if key in changes:
            setattr(user, key, changes[key])
    if "full_name" in changes:
        user.avatar_initials = ""
    db.flush()
    return _own_profile(db, p, user)


def get_preferences(db: Session, p: SignedInUser) -> UserPreferences:
    pref = db.get(UserPreferences, p.id)
    if pref is None:
        pref = UserPreferences(user_id=p.id)
        db.add(pref)
        db.flush()
    return pref


def save_preferences(
    db: Session, p: SignedInUser, values: dict[str, Any]
) -> UserPreferences:
    pref = get_preferences(db, p)
    for key, value in values.items():
        setattr(pref, key, value)
    db.flush()
    return pref
