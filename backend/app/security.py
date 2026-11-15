"""Authentication: password hashing (Argon2id), JWTs, token digests, encryption at rest, and the FastAPI
dependencies that turn a bearer token into a `Principal` (`get_principal`, `require`, `require_any`)."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from cryptography.fernet import Fernet, InvalidToken
from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.exceptions import NotAuthenticated, PermissionDenied
from app.models import AuthSession, User
from app.utils import user_id_ctx, utcnow
from controllers.permissions import Principal, load_principal

# Cryptographic primitives: Argon2id passwords, JWT access tokens, opaque
# token hashing (HMAC-SHA256 with a server pepper), and Fernet encryption at rest.

# OWASP 2024 Argon2id baseline: m=19 MiB, t=2, p=1.
_hasher = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1, type=Type.ID)
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))

COMMON_PASSWORDS = {
    "password1234",
    "123456789012",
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
    """Constant-ish time: always runs one Argon2 verification even for unknown users."""
    target = password_hash or _DUMMY_HASH
    ok: bool
    try:
        ok = _hasher.verify(target, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        ok = False
    return ok and password_hash is not None


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


def password_problems(password: str, email: str | None = None) -> list[str]:
    s = get_settings()
    problems = []
    if len(password) < s.password_min_length:
        problems.append(f"Use at least {s.password_min_length} characters.")
    if len(password) > 128:
        problems.append("Use 128 characters or fewer.")
    if password.lower() in COMMON_PASSWORDS:
        problems.append("This password is too common. Choose a less predictable one.")
    if email and email.split("@")[0].lower() in password.lower() and len(email.split("@")[0]) > 3:
        problems.append("Don't include your email name in your password.")
    return problems


def new_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def token_digest(token: str) -> str:
    pepper = get_settings().token_pepper
    if pepper is None:  # settings validation guarantees this; fail closed if bypassed
        raise RuntimeError("token pepper is not configured")
    return hmac.new(pepper.get_secret_value().encode(), token.encode(), hashlib.sha256).hexdigest()


def constant_time_equals(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


def _jwt_key() -> str:
    secret = get_settings().jwt_secret
    assert secret is not None
    return secret.get_secret_value()


def create_jwt(subject: uuid.UUID, purpose: str, ttl: timedelta, extra: dict[str, Any] | None = None) -> str:
    s = get_settings()
    now = utcnow()
    claims: dict[str, Any] = {
        "sub": str(subject),
        "iss": s.jwt_issuer,
        "aud": s.jwt_audience,
        "iat": int(now.timestamp()),
        "nbf": int(now.timestamp()),
        "exp": int((now + ttl).timestamp()),
        "jti": uuid.uuid4().hex,
        "typ": purpose,
    }
    if extra:
        claims.update(extra)
    return jwt.encode(claims, _jwt_key(), algorithm="HS256")


def decode_jwt(token: str, purpose: str) -> dict[str, Any] | None:
    s = get_settings()
    try:
        claims: dict[str, Any] = jwt.decode(
            token,
            _jwt_key(),
            algorithms=["HS256"],  # pinned: rejects alg=none / alg confusion
            audience=s.jwt_audience,
            issuer=s.jwt_issuer,
            options={"require": ["exp", "iat", "sub", "typ", "jti"]},
            leeway=5,
        )
    except jwt.PyJWTError:
        return None
    if claims.get("typ") != purpose:
        return None
    return claims


def _fernet() -> Fernet:
    key = get_settings().encryption_key
    assert key is not None
    return Fernet(key.get_secret_value().encode())


def encrypt(plaintext: str) -> str:
    return _fernet().encrypt(plaintext.encode()).decode()


def decrypt(ciphertext: str) -> str | None:
    try:
        return _fernet().decrypt(ciphertext.encode()).decode()
    except InvalidToken:
        return None


def expires_in(minutes: int = 0, days: int = 0) -> datetime:
    return utcnow() + timedelta(minutes=minutes, days=days)


# Request dependencies: authenticated principal, capability guard, client IP.
def client_ip(request: Request) -> str | None:
    # Behind a trusted reverse proxy, uvicorn --proxy-headers sets client.host.
    return request.client.host if request.client else None


def get_principal(request: Request, db: Session = Depends(get_db)) -> Principal:
    # Request-scoped caches (settings, course policies) start empty each request.
    for k in ("settings_cache", "course_policy_cache"):
        db.info.pop(k, None)
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        raise NotAuthenticated()
    claims = decode_jwt(auth[7:].strip(), "access")
    if claims is None:
        raise NotAuthenticated()
    try:
        user_id = uuid.UUID(claims["sub"])
        sid = uuid.UUID(claims["sid"])
    except (KeyError, ValueError) as exc:
        raise NotAuthenticated() from exc
    # Session check on every request => revocation takes effect immediately,
    # not only when the 15-minute access token expires.
    sess = db.get(AuthSession, sid)
    now = utcnow()
    if sess is None or sess.user_id != user_id or sess.revoked_at is not None or sess.expires_at <= now:
        raise NotAuthenticated()
    user = db.get(User, user_id)
    if user is None or user.status != "active":
        raise NotAuthenticated()
    if sess.last_seen_at is None or now - sess.last_seen_at > timedelta(minutes=5):
        sess.last_seen_at = now
        db.commit()
    user_id_ctx.set(str(user.id))
    return load_principal(db, user, sid, client_ip(request))


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
def require(cap: str) -> Callable[[Principal], Principal]:
    """Coarse gate: the principal holds `cap` in *some* scope. Endpoints then
    apply the resource-specific scope check."""

    def dep(p: Principal = Depends(get_principal)) -> Principal:
        p.require(cap)
        return p

    return dep


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
def require_any(*caps: str) -> Callable[[Principal], Principal]:
    """Coarse gate: the principal holds at least one of `caps` in some scope (F23 report export accepts
    `report.export` or `report.export_student`). Endpoints still apply resource-specific checks."""

    def dep(p: Principal = Depends(get_principal)) -> Principal:
        if not any(p.has(c) for c in caps):
            raise PermissionDenied()
        return p

    return dep
