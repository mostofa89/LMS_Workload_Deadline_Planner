"""Main business logic for every feature, one section per feature (FEATURE 01 - FEATURE 32).

Views call these functions with a session and the signed-in `Principal`; the functions enforce the rules,
coordinate queries and helpers, and raise typed errors. They flush but never commit: the view commits once
per successful request. Supporting logic lives in controller_helpers.py with matching section numbers.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.constants import (
    ADMIN_ROLES,
    DEMO_INSTITUTION_SLUG,
    DEMO_PERSONA_FALLBACKS,
    DEMO_PERSONAS,
    GUARDIAN_INVITE_DAYS,
    MAX_OPEN_GUARDIAN_INVITES,
    OTP_EXPIRY_MINUTES,
    PROTECTED_CAPS,
    SIGNUP_KEY_ROLES,
    SSO_SIGNUP_MINUTES,
    STAFF_SIGNUP_ROLES,
    VERIFY_CODE_MAX_ATTEMPTS,
)
from app.controllers import controller_helpers as h
from app.controllers import providers
from app.controllers.formatting import (
    ROLE_KEY_PREFIX,
    human_code,
    iso,
    normalize_code,
    normalize_code_text,
    normalize_email,
)
from app.controllers.permissions import (
    ROLE_LABELS,
    SYSTEM_ROLES,
    UI_PERMISSIONS,
    Principal,
    apply_overrides,
    ensure_no_escalation,
    nav_for,
    role_overrides,
    ui_flags,
    ui_flags_for_caps,
)
from app.controllers.queries import confirmed_factors, get_setting, mfa_required_for, user_by_email
from app.exceptions import (
    AppError,
    Conflict,
    NotAuthenticated,
    NotFound,
    PermissionDenied,
    TooManyRequests,
    ValidationFailed,
)
from app.models.models import (
    AuditEvent,
    AuthSession,
    EmailVerificationToken,
    GuardianInvite,
    Institution,
    MfaFactor,
    OtpChallenge,
    PasswordResetToken,
    PermissionOverride,
    RecoveryCode,
    RefreshToken,
    RegistrationKey,
    Role,
    SsoIdentity,
    User,
    UserRole,
)
from app.security import (
    constant_time_equals,
    create_jwt,
    decode_jwt,
    encrypt,
    hash_password,
    needs_rehash,
    new_numeric_code,
    new_token,
    password_problems,
    random_totp_secret,
    token_digest,
    totp_provisioning_uri,
    verify_password,
)
from app.utils import utcnow

# ============================================================
# FEATURE 01: USER AUTHENTICATION
# ============================================================


def login(db: Session, email: str, password: str, ip: str | None, ua: str | None) -> h.LoginOutcome:
    """Password sign-in with progressive throttling. Unknown accounts and wrong passwords look identical."""
    now = utcnow()
    keys = h.login_throttle_keys(email, ip)
    h.check_throttle(db, keys, now)
    user = user_by_email(db, email)
    if not verify_password(password, user.password_hash if user else None) or user is None or user.status != "active":
        h.register_failure(db, keys, now)
        h.record(db, "auth.login_failed", category="security", actor_id=user.id if user else None,
                 institution_id=user.institution_id if user else None, ip=ip, summary="Failed sign-in attempt")
        h.commit_then_raise(db, h.invalid_credentials())
    h.clear_throttle(db, keys)
    if user.password_hash and needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    if get_settings().require_email_verification and user.email_verified_at is None:
        message = "Confirm your email address first. We can send you a new confirmation link."
        h.commit_then_raise(db, AppError(message, code="EMAIL_NOT_VERIFIED", status_code=403))
    return _second_factor_or_session(db, user, "password", ip, ua)


def _second_factor_or_session(db: Session, user: User, method: str, ip: str | None, ua: str | None) -> h.LoginOutcome:
    """The same two-factor rules for every way of signing in."""
    methods = h.mfa_methods(db, user)
    if methods:
        return h.LoginOutcome(mfa_token=h.mfa_step(user, enrollment=False), mfa_methods=methods)
    if mfa_required_for(db, user):
        return h.LoginOutcome(mfa_token=h.mfa_step(user, enrollment=True), enrollment_required=True)
    return h.LoginOutcome(tokens=h.create_session(db, user, method=method, mfa_verified=False, ip=ip, ua=ua))


def user_from_mfa_token(db: Session, token: str, purpose: str) -> User:
    claims = decode_jwt(token, purpose)
    if claims is None:
        raise AppError("Your sign-in step expired. Sign in again.", code="MFA_TOKEN_EXPIRED", status_code=401)
    user = db.get(User, uuid.UUID(claims["sub"]))
    if user is None or user.status != "active":
        raise NotAuthenticated()
    return user


def verify_mfa(db: Session, mfa_token: str, method: str, code: str, ip: str | None, ua: str | None) -> h.TokenPair:
    now = utcnow()
    user = user_from_mfa_token(db, mfa_token, "mfa")
    keys = [("mfa:" + str(user.id), get_settings().login_lockout_threshold)]
    h.check_throttle(db, keys, now)
    clean = normalize_code(code)
    if method == "totp":
        factor = next((f for f in confirmed_factors(db, user.id) if f.kind == "totp"), None)
        ok = factor is not None and h.verify_totp(factor, clean, now)
    elif method == "recovery_code":
        ok = h.verify_recovery_code(db, user.id, clean, now)
        if ok:
            h.record(db, "auth.recovery_code_used", category="security", actor_id=user.id,
                     institution_id=user.institution_id, ip=ip, summary="Recovery code used")
    else:
        ok = h.verify_email_otp(db, user.id, clean, now)
    if not ok:
        h.register_failure(db, keys, now)
        h.record(db, "auth.mfa_failed", category="security", actor_id=user.id, institution_id=user.institution_id,
                 ip=ip, summary=f"2FA failed ({method})")
        h.commit_then_raise(db, h.invalid_code())
    h.clear_throttle(db, keys)
    return h.create_session(db, user, method="password", mfa_verified=True, ip=ip, ua=ua)


def send_email_otp(db: Session, mfa_token: str) -> None:
    if not get_settings().mfa_email_otp_enabled:
        raise ValidationFailed("Email codes are turned off. Use your authenticator app.")
    user = user_from_mfa_token(db, mfa_token, "mfa")
    now = utcnow()
    recent = db.scalar(
        select(OtpChallenge.id).where(OtpChallenge.user_id == user.id, OtpChallenge.created_at > now - timedelta(seconds=30))
    )
    if recent:
        raise TooManyRequests("A code was just sent. Wait 30 seconds before asking for another.")
    code = new_numeric_code()
    challenge = OtpChallenge(user_id=user.id, channel="email", code_hash="", expires_at=now + timedelta(minutes=OTP_EXPIRY_MINUTES))
    db.add(challenge)
    db.flush()
    challenge.code_hash = token_digest(f"{challenge.id}:{code}")
    h.send_transactional_email(db, user, "otp_email", {"code": code}, key=f"otp:{challenge.id}")


def totp_begin(db: Session, user: User) -> dict[str, str]:
    """Start authenticator setup: a new secret (encrypted at rest) and its otpauth:// URI."""
    factor = db.scalar(select(MfaFactor).where(MfaFactor.user_id == user.id, MfaFactor.kind == "totp"))
    if factor is not None and factor.confirmed_at is not None:
        message = "An authenticator app is already set up. Remove it before adding a new one."
        raise AppError(message, code="MFA_ALREADY_ENROLLED", status_code=409)
    if factor is None:
        factor = MfaFactor(user_id=user.id, kind="totp")
        db.add(factor)
    secret = random_totp_secret()
    factor.secret_encrypted, factor.last_used_step = encrypt(secret), None
    db.flush()
    return {"secret": secret, "otpauth_uri": totp_provisioning_uri(secret, user.email, get_settings().app_name)}


def totp_confirm(db: Session, user: User, code: str, ip: str | None) -> list[str]:
    """Finish authenticator setup with a valid code; returns fresh recovery codes (shown once)."""
    factor = db.scalar(select(MfaFactor).where(MfaFactor.user_id == user.id, MfaFactor.kind == "totp"))
    if factor is None or factor.confirmed_at is not None:
        raise ValidationFailed("Start authenticator setup first.", code="MFA_SETUP_NOT_STARTED")
    if not h.verify_totp(factor, normalize_code(code), utcnow()):
        h.commit_then_raise(db, h.invalid_code())
    factor.confirmed_at = utcnow()
    codes = h.new_recovery_codes(db, user.id)
    h.record(db, "auth.mfa_enrolled", category="security", actor_id=user.id, institution_id=user.institution_id,
             ip=ip, summary="Authenticator app added")
    return codes


def enrollment_confirm(db: Session, mfa_token: str, code: str, ip: str | None, ua: str | None) -> tuple[list[str], h.TokenPair]:
    """Mandatory enrolment during sign-in: confirm the authenticator, then sign in with 2FA verified."""
    user = user_from_mfa_token(db, mfa_token, "mfa_enroll")
    codes = totp_confirm(db, user, code, ip)
    return codes, h.create_session(db, user, method="password", mfa_verified=True, ip=ip, ua=ua)


def mfa_status(db: Session, p: Principal) -> dict[str, Any]:
    kinds = {f.kind for f in confirmed_factors(db, p.id)}
    remaining = db.scalar(
        select(func.count()).select_from(RecoveryCode).where(RecoveryCode.user_id == p.id, RecoveryCode.used_at.is_(None))
    )
    return {
        "totp_enabled": "totp" in kinds,
        "required_for_role": mfa_required_for(db, p.user),
        "recovery_codes_remaining": remaining or 0,
        "email_otp_available": get_settings().mfa_email_otp_enabled,
    }


def refresh_session(db: Session, raw: str, ip: str | None) -> h.TokenPair:
    """Rotate the refresh token. A reused (already rotated) token means theft: the whole session is revoked."""
    now = utcnow()
    token = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == token_digest(raw)).with_for_update())
    session = db.get(AuthSession, token.session_id) if token else None
    if token is None or session is None:
        raise NotAuthenticated()
    if token.used_at is not None:
        h.revoke_session(session, "refresh_reuse")
        user = db.get(User, session.user_id)
        h.record(db, "auth.refresh_reuse_detected", category="security", actor_id=session.user_id,
                 institution_id=user.institution_id if user else None, target_type="session", target_id=session.id,
                 ip=ip, summary="Refresh token reuse detected; session revoked")
        h.commit_then_raise(db, NotAuthenticated())
    user = db.get(User, session.user_id)
    if session.revoked_at is not None or token.expires_at <= now or session.expires_at <= now:
        raise NotAuthenticated()
    if user is None or user.status != "active":
        raise NotAuthenticated()
    new_raw, new_row = h.new_refresh_token(db, session, now)
    token.used_at, token.replaced_by_id, session.last_seen_at = now, new_row.id, now
    return h.token_pair(user, session, new_raw)


def logout(db: Session, raw: str) -> None:
    token = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == token_digest(raw)))
    session = db.get(AuthSession, token.session_id) if token else None
    if session is not None:
        h.revoke_session(session, "logout")


def logout_everywhere(db: Session, p: Principal) -> int:
    count = h.revoke_all_sessions(db, p.id, "logout_all")
    h.audit(db, p, "auth.logout_everywhere", "security", f"Signed out of {count} sessions")
    return count


def list_sessions(db: Session, p: Principal) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(AuthSession)
        .where(AuthSession.user_id == p.id, AuthSession.revoked_at.is_(None), AuthSession.expires_at > func.now())
        .order_by(AuthSession.last_seen_at.desc())
    )
    return [
        {"id": s.id, "created_at": s.created_at, "last_seen_at": s.last_seen_at, "ip": s.ip, "user_agent": s.user_agent,
         "auth_method": s.auth_method, "mfa_verified": s.mfa_verified, "current": s.id == p.session_id}
        for s in rows
    ]


def revoke_own_session(db: Session, p: Principal, session_id: uuid.UUID) -> None:
    session = db.get(AuthSession, session_id)
    if session is None or session.user_id != p.id:
        raise NotFound()
    h.revoke_session(session, "user_revoked")
    h.audit(db, p, "auth.session_revoked", "security", "Session signed out", target_type="session", target_id=session_id)


def change_password(db: Session, p: Principal, current: str, new: str) -> None:
    """Other devices are signed out; the current session stays."""
    user = p.user
    if not verify_password(current, user.password_hash):
        raise AppError("Your current password is incorrect.", code="INVALID_CREDENTIALS", status_code=400)
    problems = password_problems(new, user.email)
    if problems:
        raise ValidationFailed(" ".join(problems), code="WEAK_PASSWORD")
    user.password_hash, user.password_changed_at = hash_password(new), utcnow()
    h.revoke_all_sessions(db, user.id, "password_changed", except_id=p.session_id)
    h.audit(db, p, "auth.password_changed", "security", "Password changed; other sessions signed out")


def request_password_reset(db: Session, email: str, ip: str | None) -> None:
    """Always "succeeds" for the caller (no account enumeration)."""
    now = utcnow()
    allowed, user = h.public_email_request(db, "reset:", email, now)
    if not allowed or user is None or user.status != "active":
        return
    s = get_settings()
    raw = new_token(32)
    token = PasswordResetToken(user_id=user.id, token_hash=token_digest(raw),
                               expires_at=now + timedelta(minutes=s.password_reset_minutes))
    db.add(token)
    db.flush()
    link = f"{s.public_app_url}/reset-password#token={raw}"
    h.send_transactional_email(db, user, "password_reset", {"link": link, "minutes": s.password_reset_minutes},
                               key=f"reset:{token.id}")
    h.record(db, "auth.password_reset_requested", category="security", actor_id=user.id,
             institution_id=user.institution_id, ip=ip, summary="Password reset requested")


def confirm_password_reset(db: Session, raw: str, new_password: str, ip: str | None) -> None:
    now = utcnow()
    token = db.scalar(select(PasswordResetToken).where(PasswordResetToken.token_hash == token_digest(raw)).with_for_update())
    if token is None or token.used_at is not None or token.expires_at <= now:
        raise AppError("This reset link is invalid or has expired. Request a new one.", code="RESET_LINK_INVALID", status_code=400)
    user = db.get(User, token.user_id)
    assert user is not None
    problems = password_problems(new_password, user.email)
    if problems:
        raise ValidationFailed(" ".join(problems), code="WEAK_PASSWORD")
    db.execute(  # every other outstanding reset link stops working too
        update(PasswordResetToken)
        .where(PasswordResetToken.user_id == user.id, PasswordResetToken.used_at.is_(None))
        .values(used_at=now)
    )
    user.password_hash, user.password_changed_at = hash_password(new_password), now
    user.email_verified_at = user.email_verified_at or now  # the inbox link proves control of the address
    h.revoke_all_sessions(db, user.id, "password_reset")
    h.record(db, "auth.password_reset_completed", category="security", actor_id=user.id,
             institution_id=user.institution_id, ip=ip, summary="Password reset; all sessions signed out")


def resend_email_verification(db: Session, email: str) -> None:
    allowed, user = h.public_email_request(db, "verify:", email, utcnow())
    if allowed and user is not None and user.status == "active" and user.email_verified_at is None:
        h.issue_email_verification(db, user)


def confirm_email_link(db: Session, raw: str, new_password: str | None, ip: str | None) -> User:
    now = utcnow()
    token = db.scalar(
        select(EmailVerificationToken).where(EmailVerificationToken.token_hash == token_digest(raw)).with_for_update()
    )
    user = db.get(User, token.user_id) if token else None
    if token is None or user is None or token.used_at is not None or token.expires_at <= now or user.email != token.email:
        message = "This confirmation link is invalid or has expired. Request a new one."
        raise AppError(message, code="VERIFY_LINK_INVALID", status_code=400)
    return _complete_email_verification(db, token, user, new_password, ip)


def confirm_email_code(db: Session, email: str, code: str, new_password: str | None, ip: str | None) -> User:
    """Same answer for unknown emails and wrong codes; throttled per email and IP; five tries per code."""
    now = utcnow()
    email = normalize_email(email)
    keys = [("verifycode:" + token_digest(email)[:53], 10), ("verifycode-ip:" + (ip or "unknown"), 50)]
    h.check_throttle(db, keys, now)
    user = user_by_email(db, email)
    token = None
    if user is not None:
        token = db.scalar(
            select(EmailVerificationToken)
            .where(
                EmailVerificationToken.user_id == user.id, EmailVerificationToken.email == email,
                EmailVerificationToken.used_at.is_(None), EmailVerificationToken.expires_at > now,
                EmailVerificationToken.code_hash.is_not(None),
            )
            .order_by(EmailVerificationToken.created_at.desc())
            .limit(1)
            .with_for_update()
        )
    ok = (
        token is not None
        and token.code_attempts < VERIFY_CODE_MAX_ATTEMPTS
        and constant_time_equals(token.code_hash or "", h.email_verify_code_digest(token.id, code.strip()))
    )
    if not ok or token is None or user is None:
        if token is not None:
            token.code_attempts += 1
        h.register_failure(db, keys, now)
        message = "That code is wrong or has expired. Check the latest email or request a new code."
        h.commit_then_raise(db, AppError(message, code="VERIFY_CODE_INVALID", status_code=400))
    h.clear_throttle(db, keys)
    return _complete_email_verification(db, token, user, new_password, ip)


def _complete_email_verification(
    db: Session, token: EmailVerificationToken, user: User, new_password: str | None, ip: str | None
) -> User:
    now = utcnow()
    if user.password_hash is None:  # invited account: confirming also sets the first password
        if not new_password:
            raise ValidationFailed("Choose a password to finish setting up your account.", code="PASSWORD_REQUIRED")
        problems = password_problems(new_password, user.email)
        if problems:
            raise ValidationFailed(" ".join(problems), code="WEAK_PASSWORD")
        user.password_hash, user.password_changed_at = hash_password(new_password), now
    token.used_at, user.email_verified_at = now, now
    h.activate_invited_guardian_links(db, user)
    h.record(db, "auth.email_verified", category="security", actor_id=user.id, institution_id=user.institution_id,
             ip=ip, summary="Email address confirmed")
    return user


def demo_enabled() -> bool:
    s = get_settings()
    return s.demo_mode and s.env in ("development", "test")


def demo_sign_in(db: Session, role: str, ip: str | None, ua: str | None) -> h.TokenPair:
    """Sign in as the seeded demo persona for `role` (development/test with demo mode only)."""
    email = DEMO_PERSONAS.get(role)
    if not demo_enabled() or email is None:
        raise NotFound()
    emails = [email, *([DEMO_PERSONA_FALLBACKS[role]] if role in DEMO_PERSONA_FALLBACKS else [])]
    user = db.scalar(
        select(User)
        .join(Institution, Institution.id == User.institution_id)
        .where(Institution.slug == DEMO_INSTITUTION_SLUG, User.email.in_(emails), User.status == "active")
        .order_by((User.email == email).desc())
    )
    if user is None:
        raise NotFound("The demo data isn't loaded. Run: python -m app.seed demo")
    pair = h.create_session(db, user, method="demo", mfa_verified=True, ip=ip, ua=ua)
    h.record(db, "security.demo_sign_in", category="security", actor_id=user.id, institution_id=user.institution_id,
             ip=ip, summary=f"Demo sign-in as {role}")
    return pair


def _sso_not_configured() -> AppError:
    message = "Sign-in with this provider isn't set up yet. Sign in with your email and password."
    return AppError(message, code="SSO_NOT_CONFIGURED", status_code=501)


def _known_sso_provider(provider: str) -> None:
    if provider not in {p["key"] for p in providers.sso_providers()}:
        raise NotFound("That sign-in provider isn't available.")


def sso_start(provider: str) -> tuple[str, str]:
    """The provider's consent URL and the browser binder to store in a cookie."""
    _known_sso_provider(provider)
    state, nonce, binder = h.oauth_state("sso", provider)
    try:
        return providers.sso_authorization_url(provider, state, nonce), binder
    except providers.SsoNotConfigured as exc:
        raise _sso_not_configured() from exc


def sso_sign_in(
    db: Session, provider: str, code: str, state: str | None, binder: str | None, ip: str | None, ua: str | None
) -> h.LoginOutcome:
    """Finish a provider sign-in. Links to an existing account by verified email; a verified identity with no
    account gets a short-lived sign-up token instead (a signup key or guardian code is still required)."""
    _known_sso_provider(provider)
    if providers.sso_status(provider) == "not_configured":
        raise _sso_not_configured()
    nonce = None if provider == "simulated" else h.check_oauth_state(state, binder, "sso", provider)
    try:
        assertion = providers.sso_exchange(provider, code[:2000], nonce)
    except providers.SsoNotConfigured as exc:
        raise _sso_not_configured() from exc
    except providers.SsoFailed as exc:
        h.log.warning("sso_exchange_failed", extra={"provider": provider, "reason": str(exc)[:60]})
        raise AppError("That sign-in couldn't be completed. Start again.", code="SSO_FAILED", status_code=400) from exc
    identity = db.scalar(
        select(SsoIdentity).where(SsoIdentity.provider == provider, SsoIdentity.subject == assertion.subject)
    )
    user = db.get(User, identity.user_id) if identity else None
    if user is None and assertion.email_verified:
        user = user_by_email(db, assertion.email)
        if user is not None:
            db.add(SsoIdentity(user_id=user.id, provider=provider, subject=assertion.subject))
        elif identity is None:
            claims = {"prv": provider, "sid": assertion.subject, "email": assertion.email}
            token = create_jwt(h.NO_USER, "sso_signup", timedelta(minutes=SSO_SIGNUP_MINUTES), claims)
            return h.LoginOutcome(signup_token=token, signup_email=assertion.email, signup_name=assertion.name)
    if user is None or user.status != "active":
        raise PermissionDenied("No active account matches this sign-in. Contact your administrator.")
    if user.email_verified_at is None and assertion.email_verified:
        user.email_verified_at = utcnow()
    return _second_factor_or_session(db, user, f"sso:{provider}", ip, ua)


# ============================================================
# FEATURE 02: ROLE-BASED ACCESS CONTROL
# ============================================================


def list_users(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require("user.manage")
    users = list(db.scalars(select(User).where(User.institution_id == p.institution_id).order_by(User.full_name).limit(2000)))
    return h.users_public(db, users)


def set_user_status(db: Session, p: Principal, user_id: uuid.UUID, status: str, reason: str) -> dict[str, Any]:
    p.require("user.manage")
    user = db.get(User, user_id)
    if user is None or user.institution_id != p.institution_id:
        raise NotFound()
    if user.id == p.id:
        raise PermissionDenied("You can't disable your own account.")
    user.status = status
    if status == "disabled":
        h.revoke_all_sessions(db, user.id, "account_disabled")
    h.audit(db, p, f"access.user_{status}", "access", f"Account {status}", target_type="user", target_id=user.id,
            meta={"reason": reason})
    return h.users_public(db, [user])[0]


def _role_caps(db: Session, institution_id: uuid.UUID, role_key: str) -> tuple[set[str], dict[str, bool]]:
    overrides = role_overrides(db, institution_id).get(role_key, {})
    return apply_overrides(set(SYSTEM_ROLES[role_key][2]), overrides), overrides


def _system_role_key(p: Principal, role_key: str) -> None:
    p.require("role.manage")
    if role_key not in SYSTEM_ROLES:
        raise NotFound()


def role_permissions(db: Session, p: Principal, role_key: str) -> dict[str, Any]:
    _system_role_key(p, role_key)
    caps, overrides = _role_caps(db, p.institution_id, role_key)
    return {
        "role": role_key, "roleName": ROLE_LABELS[role_key], "permissions": ui_flags_for_caps(caps),
        "keys": list(UI_PERMISSIONS), "capabilities": sorted(caps), "overrides": overrides,
    }


def role_permission_rows(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require("role.manage")
    overrides = role_overrides(db, p.institution_id)
    return [
        {"role": key, "roleName": ROLE_LABELS[key],
         "permissions": ui_flags_for_caps(apply_overrides(set(caps), overrides.get(key)))}
        for key, (_, _, caps) in SYSTEM_ROLES.items()
    ]


def update_role_permissions(db: Session, p: Principal, role_key: str, flags: dict[str, bool]) -> dict[str, Any]:
    """Turn the UI's permission switches into capability overrides on a built-in role. Switching a key on adds
    its `grants`; switching it off removes every capability that keeps it on. The escalation guard applies."""
    _system_role_key(p, role_key)
    unknown = set(flags) - set(UI_PERMISSIONS)
    if unknown:
        raise ValidationFailed("Unknown permission: " + ", ".join(sorted(unknown)), code="UNKNOWN_PERMISSION")
    base = set(SYSTEM_ROLES[role_key][2])
    caps, previous = _role_caps(db, p.institution_id, role_key)
    before = set(caps)
    for key, on in flags.items():
        spec = UI_PERMISSIONS[key]
        if spec.get("always"):
            continue
        held = caps & set(spec["any"])
        if on and not held:
            caps |= set(spec["grants"])
        elif not on and held:
            if held & PROTECTED_CAPS:
                message = f"'{key}' is part of this role's core access and can't be switched off."
                raise ValidationFailed(message, code="CORE_PERMISSION")
            caps -= held
    added, removed = caps - before, before - caps
    if added or removed:
        ensure_no_escalation(p, added, role_key)
        row = db.get(PermissionOverride, (p.institution_id, role_key))
        if row is None:
            row = PermissionOverride(institution_id=p.institution_id, role_key=role_key)
            db.add(row)
        row.overrides = dict.fromkeys(caps - base, True) | dict.fromkeys(base - caps, False)
        row.updated_by = p.id
        h.audit(db, p, "access.role_permissions_changed", "access", f"Changed {ROLE_LABELS[role_key]} permissions",
                target_type="role", target_id=role_key,
                meta={"added": sorted(added), "removed": sorted(removed), "previous_overrides": previous})
        db.flush()
    return role_permissions(db, p, role_key)


def reset_role_permissions(db: Session, p: Principal, role_key: str) -> dict[str, Any]:
    _system_role_key(p, role_key)
    row = db.get(PermissionOverride, (p.institution_id, role_key))
    if row is not None:
        ensure_no_escalation(p, {c for c, on in row.overrides.items() if not on}, role_key)
        h.audit(db, p, "access.role_permissions_reset", "access", f"Reset {ROLE_LABELS[role_key]} permissions",
                target_type="role", target_id=role_key, meta={"previous_overrides": dict(row.overrides)})
        db.delete(row)
        db.flush()
    return role_permissions(db, p, role_key)


def _admin_grants(db: Session, institution_id: uuid.UUID) -> list[tuple[UserRole, User, Role]]:
    rows = db.execute(
        select(UserRole, User, Role)
        .join(User, User.id == UserRole.user_id)
        .join(Role, Role.id == UserRole.role_id)
        .where(User.institution_id == institution_id, Role.key.in_(ADMIN_ROLES))
        .order_by(Role.key.desc(), User.full_name)
    )
    return [tuple(r) for r in rows]  # type: ignore[misc]


def super_admin_overview(db: Session, p: Principal) -> dict[str, Any]:
    """Who holds administrator access, whether they use 2FA, and recent privileged changes."""
    p.require("admin.manage")
    grants = _admin_grants(db, p.institution_id)
    with_mfa = set(
        db.scalars(
            select(MfaFactor.user_id).where(
                MfaFactor.user_id.in_([u.id for _, u, _ in grants]), MfaFactor.confirmed_at.is_not(None)
            )
        )
    )
    admins = [
        {"userId": str(u.id), "name": u.full_name, "email": u.email, "role": r.key, "status": u.status,
         "mfa": u.id in with_mfa, "lastLoginAt": iso(u.last_login_at), "grantedAt": iso(grant.created_at),
         "isYou": u.id == p.id}
        for grant, u, r in grants
    ]
    routine = ("auth.login", "auth.refresh", "auth.logout", "security.demo_sign_in")
    events = [
        e for e in db.scalars(
            select(AuditEvent)
            .where(
                AuditEvent.institution_id == p.institution_id, AuditEvent.at >= utcnow() - timedelta(days=7),
                AuditEvent.category.in_(("access", "config", "security")),
            )
            .order_by(AuditEvent.at.desc())
            .limit(500)
        )
        if not e.action.startswith(routine)
    ]
    names = dict(db.execute(select(User.id, User.full_name).where(User.id.in_({e.actor_id for e in events}))).tuples().all())
    return {
        "kpis": {
            "superadmins": sum(1 for a in admins if a["role"] == "superadmin"),
            "admins": sum(1 for a in admins if a["role"] == "admin"),
            "withoutMfa": sum(1 for a in admins if not a["mfa"] and a["status"] == "active"),
            "privilegedChanges7d": len(events),
        },
        "administrators": admins,
        "recentChanges": [
            {"id": str(e.id), "at": iso(e.at), "action": e.action, "category": e.category, "summary": e.summary,
             "actor": names.get(e.actor_id, "System") if e.actor_id else "System"}
            for e in events[:25]
        ],
    }


def grant_admin(db: Session, p: Principal, email: str, role_key: str) -> dict[str, Any]:
    p.require("admin.manage")
    user = user_by_email(db, email)
    if user is None or user.institution_id != p.institution_id:
        raise NotFound("No account in your institution uses that email.")
    if user.status != "active":
        raise Conflict("This account is disabled. Re-enable it first.", code="USER_DISABLED")
    h.grant_role(db, p, user, role_key, "institution", None)
    return super_admin_overview(db, p)


def revoke_admin(db: Session, p: Principal, user_id: uuid.UUID, role_key: str) -> dict[str, Any]:
    """The last super administrator can't be removed."""
    p.require("admin.manage")
    if role_key not in ADMIN_ROLES:
        raise ValidationFailed("Only administrator roles are managed here.", code="ROLE_NOT_ALLOWED")
    grants = _admin_grants(db, p.institution_id)
    grant = next((g for g, u, r in grants if u.id == user_id and r.key == role_key), None)
    if grant is None:
        raise NotFound()
    if role_key == "superadmin" and sum(1 for _, _, r in grants if r.key == "superadmin") <= 1:
        raise Conflict("You can't remove the last super administrator.", code="LAST_SUPERADMIN")
    h.revoke_grant(db, p, grant)
    return super_admin_overview(db, p)


# ============================================================
# FEATURE 03: PROFILE AND NOTIFICATION PREFERENCES
# ============================================================


def me(db: Session, p: Principal) -> dict[str, Any]:
    """The signed-in user, their permission flags and their sidebar. Marks the user active (at most every 5 min)."""
    now = utcnow()
    if p.user.last_active_at is None or now - p.user.last_active_at > timedelta(minutes=5):
        p.user.last_active_at = now
    return {"user": h.users_public(db, [p.user], p)[0], "permissions": ui_flags(p), "nav": nav_for(p)}


def update_profile(db: Session, p: Principal, changes: dict[str, Any]) -> dict[str, Any]:
    for key, value in changes.items():
        setattr(p.user, key, value)
    if "full_name" in changes:
        p.user.avatar_initials = ""  # recomputed from the new name
    db.flush()
    return h.users_public(db, [p.user], p)[0]


def get_preferences(db: Session, p: Principal) -> Any:
    return h.preferences_for(db, p.id)


def save_preferences(db: Session, p: Principal, values: dict[str, Any]) -> Any:
    pref = h.preferences_for(db, p.id)
    for key, value in values.items():
        setattr(pref, key, value)
    db.flush()
    return pref


# ============================================================
# FEATURE 31: SELF SIGN-UP
# ============================================================


def signup_options(db: Session) -> dict[str, Any]:
    """Public: institutions that accept self sign-up (names and switches only)."""
    institutions = db.scalars(select(Institution).order_by(Institution.name).limit(100))
    return {
        "institutions": [
            {"id": i.id, "name": i.name,
             "students_open": bool(get_setting(db, i.id, "signup.students_open")),
             "guardians_open": bool(get_setting(db, i.id, "signup.guardians_open")),
             "email_domains": list(get_setting(db, i.id, "signup.allowed_email_domains"))}
            for i in institutions
        ],
        "staff_roles": list(STAFF_SIGNUP_ROLES),
    }


def _signup_rejected() -> AppError:
    message = "That code isn't valid. Check it with the person who gave it to you."
    return AppError(message, code="SIGNUP_CODE_INVALID", status_code=400)


def signup(
    db: Session,
    *,
    account_type: str,
    full_name: str,
    email: str,
    password: str | None,
    timezone: str,
    institution_id: uuid.UUID | None,
    registration_key: str | None,
    role_key: str | None,
    guardian_code: str | None,
    ip: str | None,
    sso: tuple[str, str] | None = None,
) -> User | None:
    """Create an unverified account and email a confirmation. Students and staff need a signup key; parents need a
    code from their student. An email that already has an account gets a notice instead (same response).

    With `sso=(provider, subject)` the identity was verified by the provider: no password, email already verified,
    and the new user is returned so the caller can sign them in."""
    now = utcnow()
    email = normalize_email(email)
    full_name = " ".join(full_name.split())[:200]
    if sso is None:
        problems = password_problems(password or "", email)
        if problems:
            raise ValidationFailed(" ".join(problems), code="WEAK_PASSWORD")
    guess_keys = [("signupcode:" + (ip or "unknown"), 50)]
    h.check_throttle(db, guess_keys, now)
    key_row, invite = None, None
    if account_type in ("staff", "student"):
        key_row = _redeemable_key(db, registration_key, guess_keys, now)
        expected_role = role_key or ("student" if account_type == "student" else None)
        if expected_role is None or key_row.role_key != expected_role:
            raise ValidationFailed("That signup key is for a different role.", code="ROLE_KEY_MISMATCH")
        institution = key_row.institution_id
        if account_type == "student":
            _check_student_signup(db, institution, institution_id, email)
    elif account_type == "parent":
        invite = _redeemable_invite(db, guardian_code, guess_keys, now)
        student = db.get(User, invite.student_id)
        assert student is not None
        institution = student.institution_id
        if not get_setting(db, institution, "signup.guardians_open"):
            raise PermissionDenied("Guardian sign-up is turned off. Ask the school.")
    else:
        raise ValidationFailed("Choose an account type.")

    existing = user_by_email(db, email)
    if existing is not None:
        if sso is not None:  # the provider proved ownership, so saying so reveals nothing
            raise ValidationFailed("An account with this email already exists. Sign in instead.", code="ACCOUNT_EXISTS")
        ctx = {"app": get_settings().app_name, "link": get_settings().public_app_url + "/login"}
        h.send_transactional_email(db, existing, "signup_existing_account", ctx,
                                   key=f"signup-existing:{existing.id}:{now:%Y%m%d%H}")
        return None

    user = User(institution_id=institution, email=email, full_name=full_name, timezone=timezone or "UTC")
    if sso is None:
        user.password_hash, user.password_changed_at = hash_password(password or ""), now
    else:
        user.email_verified_at = now
    db.add(user)
    db.flush()
    if sso is not None:
        db.add(SsoIdentity(user_id=user.id, provider=sso[0], subject=sso[1]))
    h.preferences_for(db, user.id)
    _grant_self_service_role(db, user, account_type, key_row, now)
    if invite is not None:
        h.link_from_invite(db, user, invite, now)
    h.record(db, "access.self_signup", category="access", actor_id=user.id, institution_id=institution,
             target_type="user", target_id=user.id, ip=ip, summary=f"Self sign-up ({account_type})",
             meta={"account_type": account_type, "registration_key_id": str(key_row.id) if key_row else None,
                   "sso_provider": sso[0] if sso else None})
    if sso is None:
        h.issue_email_verification(db, user)
    return user


def _redeemable_key(db: Session, raw: str | None, guess_keys: h.ThrottleKeys, now: Any) -> RegistrationKey:
    if not raw:
        raise ValidationFailed("Enter the signup key from your administrator.", code="KEY_REQUIRED")
    row = db.scalar(
        select(RegistrationKey)
        .where(RegistrationKey.key_hash == token_digest("regkey:" + normalize_code_text(raw)))
        .with_for_update()
    )
    if row is None or row.revoked_at is not None or row.expires_at <= now or row.uses >= row.max_uses:
        h.register_failure(db, guess_keys, now)
        h.commit_then_raise(db, _signup_rejected())
    return row


def _redeemable_invite(db: Session, raw: str | None, guess_keys: h.ThrottleKeys, now: Any) -> GuardianInvite:
    if not raw:
        raise ValidationFailed("Enter the code your student gave you.", code="CODE_REQUIRED")
    invite = db.scalar(
        select(GuardianInvite)
        .where(GuardianInvite.code_hash == token_digest("guardian:" + normalize_code_text(raw)))
        .with_for_update()
    )
    if invite is None or invite.used_at is not None or invite.revoked_at is not None or invite.expires_at <= now:
        h.register_failure(db, guess_keys, now)
        h.commit_then_raise(db, _signup_rejected())
    return invite


def _check_student_signup(db: Session, key_institution: uuid.UUID, chosen: uuid.UUID | None, email: str) -> None:
    if chosen is None:
        raise ValidationFailed("Choose your institution.", code="INSTITUTION_REQUIRED")
    if chosen != key_institution or not get_setting(db, key_institution, "signup.students_open"):
        raise PermissionDenied("This student signup key is not valid for the selected institution.", code="SIGNUP_CLOSED")
    domains = [d.lower().lstrip("@") for d in get_setting(db, key_institution, "signup.allowed_email_domains")]
    if domains and email.rsplit("@", 1)[-1] not in domains:
        message = "Use your institution email address (" + ", ".join("@" + d for d in domains) + ")."
        raise ValidationFailed(message, code="EMAIL_DOMAIN_NOT_ALLOWED")


def _grant_self_service_role(db: Session, user: User, account_type: str, key_row: RegistrationKey | None, now: Any) -> None:
    if key_row is not None:
        role_key, scope_type, scope_id = key_row.role_key, key_row.scope_type, key_row.scope_id
        key_row.uses += 1
        key_row.last_used_at = now
        if account_type == "student":
            scope_type, scope_id = "self", None
    else:
        role_key, scope_type, scope_id = "parent", "institution", None
    role = h.get_role(db, user.institution_id, role_key)
    grant = UserRole(user_id=user.id, role_id=role.id, scope_type=scope_type, scope_id=scope_id)
    db.add(grant)
    db.flush()
    h.sync_teaching_assignment(db, grant, role.key, None)


def sso_signup(
    db: Session, *, signup_token: str, account_type: str, full_name: str, timezone: str,
    institution_id: uuid.UUID | None, registration_key: str | None, role_key: str | None,
    guardian_code: str | None, ip: str | None, ua: str | None,
) -> h.LoginOutcome:
    """Finish signing up with a provider identity; the email comes from the provider, not the form."""
    claims = decode_jwt(signup_token, "sso_signup")
    if claims is None or not claims.get("email") or not claims.get("sid") or not claims.get("prv"):
        message = "That sign-up link has expired. Start again with Google or Apple."
        raise AppError(message, code="SSO_SIGNUP_EXPIRED", status_code=400)
    provider = str(claims["prv"])
    user = signup(
        db, account_type=account_type, full_name=full_name, email=str(claims["email"]), password=None,
        timezone=timezone, institution_id=institution_id, registration_key=registration_key, role_key=role_key,
        guardian_code=guardian_code, ip=ip, sso=(provider, str(claims["sid"])),
    )
    assert user is not None  # the SSO path creates the user or raises
    return _second_factor_or_session(db, user, f"sso:{provider}", ip, ua)


def _key_out(k: RegistrationKey, names: dict[uuid.UUID, str], raw: str | None = None) -> dict[str, Any]:
    now = utcnow()
    status = "revoked" if k.revoked_at or k.expires_at <= now else "used" if k.uses >= k.max_uses else "unused"
    return {
        "id": str(k.id), "key": raw or f"••••{k.key_hint}", "role": k.role_key, "note": k.label,
        "createdAt": iso(k.created_at), "expiresAt": iso(k.expires_at), "status": status, "uses": k.uses,
        "maxUses": k.max_uses, "createdBy": names.get(k.created_by) if k.created_by else None, "shownOnce": raw is not None,
    }


def registration_keys(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require("user.manage")
    keys = list(db.scalars(
        select(RegistrationKey).where(RegistrationKey.institution_id == p.institution_id).order_by(RegistrationKey.created_at.desc())
    ))
    names = dict(db.execute(select(User.id, User.full_name).where(User.id.in_({k.created_by for k in keys}))).tuples().all())
    return [_key_out(k, names) for k in keys]


def create_registration_key(db: Session, p: Principal, role_key: str, note: str, max_uses: int, days: int) -> dict[str, Any]:
    """An institution-wide signup key for one role. The raw key is shown once and never stored."""
    p.require("user.manage")
    if role_key not in SIGNUP_KEY_ROLES:
        raise ValidationFailed("That role cannot be used for self-signup.", code="ROLE_NOT_ALLOWED")
    role = h.get_role(db, p.institution_id, role_key)
    ensure_no_escalation(p, {c.capability for c in role.capabilities}, role.key)
    raw = ROLE_KEY_PREFIX.get(role_key, "KEY") + "-" + human_code(6)
    key = RegistrationKey(
        institution_id=p.institution_id, role_key=role.key, scope_type="institution", scope_id=None,
        label=note.strip()[:120] or f"{ROLE_LABELS.get(role_key, role_key)} sign-up",
        key_hash=token_digest("regkey:" + normalize_code_text(raw)), key_hint=raw[-4:], max_uses=max_uses,
        expires_at=utcnow() + timedelta(days=days), created_by=p.id,
    )
    db.add(key)
    db.flush()
    h.audit(db, p, "access.registration_key_issued", "access", f"Registration key issued for {role.key}",
            target_type="registration_key", target_id=key.id, meta={"role": role.key, "max_uses": max_uses, "days": days})
    return _key_out(key, {p.id: p.user.full_name}, raw)


def _own_key(db: Session, p: Principal, key_id: uuid.UUID) -> RegistrationKey:
    p.require("user.manage")
    key = db.get(RegistrationKey, key_id)
    if key is None or key.institution_id != p.institution_id:
        raise NotFound()
    return key


def revoke_registration_key(db: Session, p: Principal, key_id: uuid.UUID) -> dict[str, Any]:
    key = _own_key(db, p, key_id)
    if key.revoked_at is None:
        key.revoked_at = utcnow()
        h.audit(db, p, "access.registration_key_revoked", "access", "Registration key revoked",
                target_type="registration_key", target_id=key.id)
    names = dict(db.execute(select(User.id, User.full_name).where(User.id == key.created_by)).tuples().all())
    return _key_out(key, names)


def delete_registration_key(db: Session, p: Principal, key_id: uuid.UUID) -> dict[str, Any]:
    key = _own_key(db, p, key_id)
    if _key_out(key, {})["status"] == "unused":
        raise Conflict("Revoke the key before deleting it.", code="KEY_ACTIVE")
    h.audit(db, p, "access.registration_key_deleted", "access", f"Deleted key ••••{key.key_hint}",
            target_type="registration_key", target_id=key.id)
    db.delete(key)
    return {"deleted": True}


def _invite_out(invite: GuardianInvite, student: User, raw: str | None = None) -> dict[str, Any]:
    status = (
        "revoked" if invite.revoked_at else "accepted" if invite.used_at
        else "expired" if invite.expires_at <= utcnow() else "sent"
    )
    return {
        "id": str(invite.id), "guardianEmail": invite.guardian_email, "studentName": student.full_name,
        "relation": invite.relation, "code": raw or f"••••{invite.code_hint}", "status": status,
        "invitedAt": iso(invite.created_at), "expiresAt": iso(invite.expires_at),
        "permittedFields": list(invite.permitted_fields), "shownOnce": raw is not None,
    }


def family_invites(db: Session, p: Principal) -> list[dict[str, Any]]:
    if "student" not in p.role_keys:
        return []
    rows = db.scalars(select(GuardianInvite).where(GuardianInvite.student_id == p.id).order_by(GuardianInvite.created_at.desc()))
    return [_invite_out(i, p.user) for i in rows]


def create_family_invite(db: Session, p: Principal, guardian_email: str, relation: str, fields: list[str] | None) -> dict[str, Any]:
    """A student creates a single-use code for a parent or guardian (shown once)."""
    if "student" not in p.role_keys:
        raise PermissionDenied("Only students can invite a parent or guardian.")
    ceiling = set(get_setting(db, p.institution_id, "guardian.allowed_fields"))
    fields = fields or sorted(ceiling)
    if not set(fields) <= ceiling:
        message = "Choose what they may see from: " + ", ".join(sorted(ceiling)) + "."
        raise ValidationFailed(message, code="FIELD_NOT_PERMITTED")
    now = utcnow()
    open_count = db.scalar(
        select(func.count()).select_from(GuardianInvite).where(
            GuardianInvite.student_id == p.id, GuardianInvite.used_at.is_(None),
            GuardianInvite.revoked_at.is_(None), GuardianInvite.expires_at > now,
        )
    ) or 0
    if open_count >= MAX_OPEN_GUARDIAN_INVITES:
        message = f"You already have {MAX_OPEN_GUARDIAN_INVITES} unused codes. Revoke one first."
        raise Conflict(message, code="TOO_MANY_INVITES")
    raw = human_code(3)
    invite = GuardianInvite(
        student_id=p.id, code_hash=token_digest("guardian:" + normalize_code_text(raw)), code_hint=raw[-4:],
        guardian_email=normalize_email(guardian_email) if guardian_email.strip() else "", relation=relation.strip()[:40],
        permitted_fields=sorted(set(fields)), notify=True, expires_at=now + timedelta(days=GUARDIAN_INVITE_DAYS),
    )
    db.add(invite)
    db.flush()
    h.audit(db, p, "access.guardian_invite_created", "access", "Student created a guardian invite code",
            target_type="guardian_invite", target_id=invite.id, meta={"fields": invite.permitted_fields})
    return _invite_out(invite, p.user, raw)


def revoke_family_invite(db: Session, p: Principal, invite_id: uuid.UUID) -> dict[str, Any]:
    invite = db.get(GuardianInvite, invite_id)
    if invite is None or invite.student_id != p.id:
        raise NotFound()
    if invite.used_at is None and invite.revoked_at is None:
        invite.revoked_at = utcnow()
    return _invite_out(invite, p.user)
