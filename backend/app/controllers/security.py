"""Cryptographic primitives: password hashing, token digests, JWTs and field encryption.

Nothing here touches the database.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import uuid
from datetime import timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from cryptography.fernet import Fernet, InvalidToken

from app.config import get_settings
from app.database import utcnow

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
