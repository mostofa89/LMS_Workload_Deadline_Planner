"""Authentication primitives and the authentication dependency.

- Passwords: Argon2id (OWASP 2024 baseline), constant-time verification for unknown users.
- Access tokens: HS256 JWTs (algorithm pinned, issuer/audience/type checked).
- Opaque tokens and codes: HMAC-SHA256 digests with a server pepper; plaintext is never stored.
- Encryption at rest: Fernet (TOTP secrets, third-party OAuth tokens).
- TOTP (RFC 6238) using only the standard library.
- `authenticate`: bearer token -> live session -> active user. Authorization lives in controllers/permissions.py.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import quote, urlencode

import jwt
from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from cryptography.fernet import Fernet, InvalidToken
from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.exceptions import NotAuthenticated
from app.models.models import AuthSession, User
from app.utils import user_id_ctx, utcnow

# ============================================================
# PASSWORDS
# ============================================================

_hasher = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1, type=Type.ID)
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))

COMMON_PASSWORDS = frozenset(
    {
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
)


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    """Always runs one Argon2 verification, even for unknown users, so timing reveals nothing."""
    ok: bool
    try:
        ok = _hasher.verify(password_hash or _DUMMY_HASH, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        ok = False
    return ok and password_hash is not None


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


def password_problems(password: str, email: str | None = None) -> list[str]:
    """Human-readable reasons a new password is rejected (empty list = acceptable)."""
    min_len = get_settings().password_min_length
    problems = []
    if len(password) < min_len:
        problems.append(f"Use at least {min_len} characters.")
    if len(password) > 128:
        problems.append("Use 128 characters or fewer.")
    if password.lower() in COMMON_PASSWORDS:
        problems.append("This password is too common. Choose a less predictable one.")
    local = (email or "").split("@")[0].lower()
    if len(local) > 3 and local in password.lower():
        problems.append("Don't include your email name in your password.")
    return problems


# ============================================================
# OPAQUE TOKENS, DIGESTS AND ENCRYPTION
# ============================================================


def new_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def new_numeric_code(digits: int = 6) -> str:
    return f"{secrets.randbelow(10**digits):0{digits}d}"


def token_digest(token: str) -> str:
    pepper = get_settings().token_pepper
    if pepper is None:  # settings validation guarantees a pepper; fail closed if bypassed
        raise RuntimeError("token pepper is not configured")
    return hmac.new(pepper.get_secret_value().encode(), token.encode(), hashlib.sha256).hexdigest()


def constant_time_equals(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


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


# ============================================================
# JWT
# ============================================================


def _jwt_key() -> str:
    secret = get_settings().jwt_secret
    assert secret is not None
    return secret.get_secret_value()


def create_jwt(subject: uuid.UUID, purpose: str, ttl: timedelta, extra: dict[str, Any] | None = None) -> str:
    s = get_settings()
    now = int(utcnow().timestamp())
    claims: dict[str, Any] = {
        "sub": str(subject),
        "iss": s.jwt_issuer,
        "aud": s.jwt_audience,
        "iat": now,
        "nbf": now,
        "exp": now + int(ttl.total_seconds()),
        "jti": uuid.uuid4().hex,
        "typ": purpose,
        **(extra or {}),
    }
    return jwt.encode(claims, _jwt_key(), algorithm="HS256")


def decode_jwt(token: str, purpose: str) -> dict[str, Any] | None:
    """Claims of a valid token of the given purpose, else None. HS256 is pinned (no alg confusion)."""
    s = get_settings()
    try:
        claims: dict[str, Any] = jwt.decode(
            token,
            _jwt_key(),
            algorithms=["HS256"],
            audience=s.jwt_audience,
            issuer=s.jwt_issuer,
            options={"require": ["exp", "iat", "sub", "typ", "jti"]},
            leeway=5,
        )
    except jwt.PyJWTError:
        return None
    return claims if claims.get("typ") == purpose else None


# ============================================================
# TOTP (RFC 6238, SHA-1, 6 digits, 30-second steps)
# ============================================================

TOTP_STEP_SECONDS = 30


def random_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def totp_code(secret_b32: str, step: int) -> str:
    padded = secret_b32.upper() + "=" * (-len(secret_b32) % 8)
    digest = hmac.new(base64.b32decode(padded), struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return f"{value % 1_000_000:06d}"


def totp_matching_step(secret_b32: str, code: str, at: datetime) -> int | None:
    """The time step (current +/- 1) whose code matches, or None."""
    if not (code.isdigit() and len(code) == 6):
        return None
    current = int(at.timestamp()) // TOTP_STEP_SECONDS
    for step in (current - 1, current, current + 1):
        if hmac.compare_digest(totp_code(secret_b32, step), code):
            return step
    return None


def totp_provisioning_uri(secret_b32: str, account: str, issuer: str) -> str:
    label = quote(f"{issuer}:{account}")
    return f"otpauth://totp/{label}?" + urlencode({"secret": secret_b32, "issuer": issuer})


# ============================================================
# AUTHENTICATION DEPENDENCY
# ============================================================


@dataclass(frozen=True)
class AuthContext:
    user: User
    session_id: uuid.UUID
    ip: str | None


def client_ip(request: Request) -> str | None:
    # Behind a trusted reverse proxy, uvicorn --proxy-headers sets client.host.
    return request.client.host if request.client else None


def authenticate(request: Request, db: Session = Depends(get_db)) -> AuthContext:
    """Bearer access token -> live, unrevoked session -> active user.

    The session is checked on every request, so revocation (logout, password change) takes effect
    immediately rather than when the 15-minute access token expires.
    """
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        raise NotAuthenticated()
    claims = decode_jwt(header[7:].strip(), "access")
    if claims is None:
        raise NotAuthenticated()
    try:
        user_id = uuid.UUID(claims["sub"])
        session_id = uuid.UUID(claims["sid"])
    except (KeyError, ValueError) as exc:
        raise NotAuthenticated() from exc
    session = db.get(AuthSession, session_id)
    now = utcnow()
    if session is None or session.user_id != user_id or session.revoked_at is not None or session.expires_at <= now:
        raise NotAuthenticated()
    user = db.get(User, user_id)
    if user is None or user.status != "active":
        raise NotAuthenticated()
    if session.last_seen_at is None or now - session.last_seen_at > timedelta(minutes=5):
        session.last_seen_at = now
        db.commit()
    user_id_ctx.set(str(user.id))
    return AuthContext(user=user, session_id=session_id, ip=client_ip(request))
