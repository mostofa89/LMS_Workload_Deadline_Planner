"""Passkeys: sign in with the fingerprint, face or PIN of a device (feature 1).

The device checks the person and holds the private key; only the public key is stored here. That makes a passkey two
factors in one, so this sign-in skips the second step and the session counts as verified with two factors.
"""

from __future__ import annotations

import json
import secrets
import uuid
from datetime import timedelta
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import func, select
from sqlalchemy.orm import Session
from webauthn import (
    base64url_to_bytes,
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers.exceptions import WebAuthnException
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    AuthenticatorTransport,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from app.config import get_settings
from app.controllers import throttle
from app.controllers.audit import record
from app.controllers.controls import ClientInfo, LoginOutcome, create_session
from app.controllers.exceptions import AppError, Conflict, NotFound, ValidationFailed
from app.controllers.notifications import send_transactional_email
from app.controllers.security import verify_password
from app.database import as_utc, utcnow
from app.models import AuthSession, PasskeyCredential, User, WebauthnChallenge

MAX_PER_USER = 10
CHALLENGE_MINUTES = 5
TIMEOUT_MS = 120_000
REAUTH_MINUTES = 15  # accounts without a password prove control with a recent sign-in instead
FAILURES_PER_IP = 30
TRANSPORTS = {t.value for t in AuthenticatorTransport}
REJECTED = (WebAuthnException, ValueError, KeyError, TypeError)


def _relying_party() -> tuple[str, str]:
    """The website's host, which each passkey belongs to, and its full origin."""
    url = urlsplit(get_settings().public_app_url)
    return url.hostname or "localhost", f"{url.scheme}://{url.netloc}"


def _new_challenge(db: Session, purpose: str, user_id: uuid.UUID | None) -> WebauthnChallenge:
    challenge = WebauthnChallenge(
        user_id=user_id,
        purpose=purpose,
        challenge=secrets.token_bytes(32),
        expires_at=utcnow() + timedelta(minutes=CHALLENGE_MINUTES),
    )
    db.add(challenge)
    db.flush()
    return challenge


def _use_challenge(
    db: Session, challenge_id: uuid.UUID, purpose: str, user_id: uuid.UUID | None
) -> WebauthnChallenge | None:
    """Takes a challenge exactly once (row lock). None when it is unknown, used, expired or someone else's."""
    row = db.scalar(select(WebauthnChallenge).where(WebauthnChallenge.id == challenge_id).with_for_update())
    if row is None or row.used_at is not None or as_utc(row.expires_at) <= utcnow():
        return None
    if row.purpose != purpose or row.user_id != user_id:
        return None
    row.used_at = utcnow()
    return row


def _options(challenge: WebauthnChallenge, options: Any) -> dict[str, Any]:
    return {"challenge_id": challenge.id, "options": json.loads(options_to_json(options))}


def passkeys(db: Session, user_id: uuid.UUID) -> list[PasskeyCredential]:
    stmt = select(PasskeyCredential).where(PasskeyCredential.user_id == user_id)
    return list(db.scalars(stmt.order_by(PasskeyCredential.created_at)))


def _check_it_is_them(db: Session, user: User, session_id: uuid.UUID, password: str | None) -> None:
    """Adding a way to sign in needs fresh proof: the password, or a recent sign-in for accounts without one."""
    if user.password_hash:
        if not password or not verify_password(password, user.password_hash):
            raise AppError("Your current password is incorrect.", code="INVALID_CREDENTIALS", status_code=400)
        return
    session = db.get(AuthSession, session_id)
    if session is None or utcnow() - as_utc(session.created_at) > timedelta(minutes=REAUTH_MINUTES):
        message = "Sign out and sign in again, then add the passkey within a few minutes."
        raise AppError(message, code="REAUTH_REQUIRED", status_code=403)


def start_registration(db: Session, user: User, session_id: uuid.UUID, password: str | None) -> dict[str, Any]:
    _check_it_is_them(db, user, session_id, password)
    existing = passkeys(db, user.id)
    if len(existing) >= MAX_PER_USER:
        message = f"You can have up to {MAX_PER_USER} passkeys. Remove one first."
        raise Conflict(message, code="TOO_MANY_PASSKEYS")
    challenge = _new_challenge(db, "register", user.id)
    options = generate_registration_options(
        rp_id=_relying_party()[0],
        rp_name=get_settings().app_name,
        user_name=user.email,
        user_id=user.id.bytes,
        user_display_name=user.full_name,
        challenge=challenge.challenge,
        timeout=TIMEOUT_MS,
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.REQUIRED, user_verification=UserVerificationRequirement.REQUIRED
        ),
        exclude_credentials=[PublicKeyCredentialDescriptor(id=key.credential_id) for key in existing],
    )
    db.commit()
    return _options(challenge, options)


def finish_registration(
    db: Session, user: User, challenge_id: uuid.UUID, credential: dict[str, Any], name: str, ip: str | None
) -> PasskeyCredential:
    """Checks the device's answer to our challenge and stores its public key."""
    challenge = _use_challenge(db, challenge_id, "register", user.id)
    db.commit()  # the challenge stays used, whatever happens next
    if challenge is None:
        raise AppError("This passkey setup expired. Start again.", code="PASSKEY_EXPIRED", status_code=400)
    rp_id, origin = _relying_party()
    try:
        verified = verify_registration_response(
            credential=credential,
            expected_challenge=challenge.challenge,
            expected_rp_id=rp_id,
            expected_origin=origin,
            require_user_verification=True,
        )
    except REJECTED as exc:
        message = "Your device's answer couldn't be verified. Try again."
        raise ValidationFailed(message, code="PASSKEY_INVALID") from exc
    same_key = PasskeyCredential.credential_id == verified.credential_id
    if db.scalar(select(func.count()).select_from(PasskeyCredential).where(same_key)):
        raise Conflict("This passkey is already registered.", code="PASSKEY_EXISTS")
    transports = (credential.get("response") or {}).get("transports") or []
    key = PasskeyCredential(
        user_id=user.id,
        credential_id=verified.credential_id,
        public_key=verified.credential_public_key,
        sign_count=verified.sign_count,
        transports=[t for t in transports if t in TRANSPORTS],
        name=" ".join(name.split())[:80] or "Passkey",
        backed_up=verified.credential_backed_up,
    )
    db.add(key)
    db.flush()
    _record(db, user, ip, "auth.passkey_added", f"Passkey '{key.name}' added", key.id)
    send_transactional_email(db, user, "passkey_added", {"name": key.name}, key=f"passkey-added:{key.id}")
    db.commit()
    return key


def _record(db: Session, user: User | None, ip: str | None, action: str, summary: str, key_id: Any = None) -> None:
    record(
        db,
        action,
        category="security",
        actor_id=user.id if user else None,
        institution_id=user.institution_id if user else None,
        ip=ip,
        summary=summary,
        target_type="passkey",
        target_id=key_id,
    )


def remove(db: Session, user: User, key_id: uuid.UUID, ip: str | None) -> None:
    key = db.get(PasskeyCredential, key_id)
    if key is None or key.user_id != user.id:
        raise NotFound()
    _record(db, user, ip, "auth.passkey_removed", f"Passkey '{key.name}' removed", key.id)
    db.delete(key)
    db.commit()


def start_sign_in(db: Session) -> dict[str, Any]:
    """No email needed: the browser offers the passkeys it holds for this website."""
    challenge = _new_challenge(db, "login", None)
    options = generate_authentication_options(
        rp_id=_relying_party()[0],
        challenge=challenge.challenge,
        timeout=TIMEOUT_MS,
        user_verification=UserVerificationRequirement.REQUIRED,
    )
    db.commit()
    return _options(challenge, options)


def _verified_answer(
    challenge: WebauthnChallenge | None, key: PasskeyCredential | None, credential: dict[str, Any]
) -> Any:
    """The library's result, or one of `REJECTED`."""
    if challenge is None or key is None:
        raise ValueError("unknown challenge or passkey")
    handle = (credential.get("response") or {}).get("userHandle")
    if handle and base64url_to_bytes(str(handle)) != key.user_id.bytes:
        raise ValueError("this passkey belongs to someone else")
    rp_id, origin = _relying_party()
    return verify_authentication_response(
        credential=credential,
        expected_challenge=challenge.challenge,
        expected_rp_id=rp_id,
        expected_origin=origin,
        credential_public_key=key.public_key,
        credential_current_sign_count=key.sign_count,
        require_user_verification=True,
    )


def _find_key(db: Session, credential: dict[str, Any]) -> PasskeyCredential | None:
    try:
        raw_id = base64url_to_bytes(str(credential.get("rawId") or credential.get("id") or ""))
    except ValueError:
        return None
    stmt = select(PasskeyCredential).where(PasskeyCredential.credential_id == raw_id)
    return db.scalar(stmt.with_for_update())


def sign_in(db: Session, challenge_id: uuid.UUID, credential: dict[str, Any], client: ClientInfo) -> LoginOutcome:
    """Every failure gets the same answer and counts towards the limit of this network address."""
    now = utcnow()
    throttle_keys = [("passkey-ip:" + (client.ip or "unknown")[:60], FAILURES_PER_IP)]
    throttle.check(db, throttle_keys, now, advice=" and try again, or sign in with your password.")
    challenge = _use_challenge(db, challenge_id, "login", None)
    key = _find_key(db, credential)
    user = db.get(User, key.user_id) if key else None
    try:
        verified = _verified_answer(challenge, key, credential)
    except REJECTED:
        verified = None
    if verified is None or key is None or user is None or user.status != "active":
        throttle.register_failure(db, throttle_keys, now)
        _record(db, user, client.ip, "auth.passkey_failed", "Passkey sign-in failed")
        db.commit()
        message = "That passkey couldn't be verified. Try again or sign in with your password."
        raise AppError(message, code="PASSKEY_INVALID", status_code=401)
    throttle.clear(db, throttle_keys)
    key.sign_count, key.last_used_at, key.backed_up = verified.new_sign_count, now, verified.credential_backed_up
    if get_settings().require_email_verification and user.email_verified_at is None:
        db.commit()
        message = "Confirm your email address first. We can send you a new confirmation code."
        raise AppError(message, code="EMAIL_NOT_VERIFIED", status_code=403)
    pair = create_session(db, user, method="passkey", mfa_verified=True, ip=client.ip, ua=client.user_agent)
    db.commit()
    return LoginOutcome(tokens=pair)
