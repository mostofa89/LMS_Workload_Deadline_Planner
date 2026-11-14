"""Authentication and account security (F1) and profile preferences (F3): sign-in, sessions, MFA,
password reset, email verification, SSO sign-in and demo sign-in."""

# Authentication use cases.
#
# - Generic failures: wrong email and wrong password produce the same response,
#   status and (approximately) the same timing.
# - Throttling: progressive delay after `login_free_attempts`, lockout after
#   `login_lockout_threshold`, keyed by email digest and by IP.
# - Refresh tokens: opaque, HMAC-digested at rest, single-use, rotated on every
#   refresh. Presenting an already-used token revokes the whole family (session).
# - 2FA: TOTP (with replay protection), email/SMS OTP (configurable), recovery
#   codes. Mandatory for configured roles.

from __future__ import annotations

import logging
import secrets
import uuid
from datetime import datetime, timedelta
from typing import Any

import pyotp
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.controllers.constants import (
    DEMO_INSTITUTION_SLUG,
    DEMO_PERSONA_FALLBACKS,
    DEMO_PERSONAS,
    SSO_SIGNUP_MINUTES,
    VERIFY_CODE_MAX_ATTEMPTS,
)
from app.controllers.controllers import get_setting, notify, record
from app.controllers.data_types import LoginOutcome, TokenPair
from app.controllers.exceptions import (
    _verify_code_rejected,
    invalid_code,
    invalid_credentials,
)
from app.controllers.formatting import (
    normalize_code,
    normalize_email,
)
from app.controllers.permissions import (
    ROLE_PRECEDENCE,
    Principal,
    nav_for,
    ui_flags,
)
from app.controllers.providers import sso
from app.controllers.queries import (
    confirmed_factors,
    mfa_required_for,
    ui_user_public,
)
from app.controllers.services.email import send_transactional_email
from app.controllers.services.sso import _NO_USER, check_oauth_state, oauth_state
from app.models.models import (
    AuthSession,
    CourseLesson,
    CourseModule,
    EmailVerificationToken,
    Enrollment,
    GuardianLink,
    Institution,
    LessonProgress,
    LoginThrottle,
    MfaFactor,
    OtpChallenge,
    PasswordResetToken,
    RecoveryCode,
    RefreshToken,
    Section,
    SsoIdentity,
    User,
    UserPreferences,
)
from app.security import (
    create_jwt,
    decode_jwt,
    decrypt,
    encrypt,
    hash_password,
    needs_rehash,
    new_token,
    password_problems,
    token_digest,
    verify_password,
)
from app.utils import (
    AppError,
    NotAuthenticated,
    NotFound,
    PermissionDenied,
    TooManyRequests,
    ValidationFailed,
    utcnow,
)

log = logging.getLogger(__name__)


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
def _throttle_keys(email: str, ip: str | None) -> list[tuple[str, int]]:
    s = get_settings()
    keys = [("email:" + token_digest(normalize_email(email))[:60], s.login_lockout_threshold)]
    if ip:
        # Campus NAT: per-IP lockout tolerates many more failures.
        keys.append(("ip:" + ip[:60], s.login_lockout_threshold * 5))
    return keys


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
def check_throttle(db: Session, keys: list[tuple[str, int]], now: datetime) -> None:
    for key, _ in keys:
        row = db.get(LoginThrottle, key)
        if row is None:
            continue
        blocked_until = max((t for t in (row.locked_until, row.next_allowed_at) if t is not None), default=None)
        if blocked_until and blocked_until > now:
            wait = int((blocked_until - now).total_seconds()) + 1
            locked = row.locked_until is not None and row.locked_until > now
            raise TooManyRequests(
                "Too many sign-in attempts. Wait "
                + (f"{max(1, wait // 60)} minutes" if locked else f"{wait} seconds")
                + " and try again, or reset your password.",
                code="ACCOUNT_TEMPORARILY_LOCKED" if locked else "SLOW_DOWN",
                headers={"Retry-After": str(wait)},
            )


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
def register_failure(db: Session, keys: list[tuple[str, int]], now: datetime) -> None:
    s = get_settings()
    for key, threshold in keys:
        row = db.get(LoginThrottle, key)
        if row is None:
            row = LoginThrottle(key=key, failures=0)
            db.add(row)
        # Failures older than the lockout window are forgotten.
        if row.last_failure_at and now - row.last_failure_at > timedelta(minutes=s.login_lockout_minutes):
            row.failures = 0
        row.failures += 1
        row.last_failure_at = now
        over = row.failures - s.login_free_attempts
        if over > 0:  # the first `login_free_attempts` failures carry no delay
            delay = min(2 ** (over - 1), s.login_max_delay_seconds)
            row.next_allowed_at = now + timedelta(seconds=delay)
        if row.failures >= threshold:
            row.locked_until = now + timedelta(minutes=s.login_lockout_minutes)
    db.flush()


def clear_throttle(db: Session, keys: list[tuple[str, int]]) -> None:
    # Only the account key resets on success; the IP counter keeps decaying.
    db.execute(delete(LoginThrottle).where(LoginThrottle.key == keys[0][0]))


def _issue_access(user: User, sess: AuthSession) -> str:
    s = get_settings()
    return create_jwt(user.id, "access", timedelta(minutes=s.access_token_minutes), {"sid": str(sess.id)})


def _new_refresh(db: Session, sess: AuthSession, now: datetime) -> tuple[str, RefreshToken]:
    raw = new_token(32)
    rt = RefreshToken(
        session_id=sess.id,
        token_hash=token_digest(raw),
        issued_at=now,
        expires_at=min(sess.expires_at, now + timedelta(days=get_settings().refresh_token_days)),
    )
    db.add(rt)
    db.flush()
    return raw, rt


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
def create_session(
    db: Session, user: User, *, method: str, mfa_verified: bool, ip: str | None, ua: str | None
) -> TokenPair:
    s = get_settings()
    now = utcnow()
    sess = AuthSession(
        user_id=user.id,
        auth_method=method,
        mfa_verified=mfa_verified,
        ip=ip,
        user_agent=(ua or "")[:200],
        last_seen_at=now,
        expires_at=now + timedelta(days=s.refresh_token_days),
    )
    db.add(sess)
    db.flush()
    raw, _ = _new_refresh(db, sess, now)
    user.last_login_at = now
    record(
        db,
        "auth.login_succeeded",
        category="security",
        actor_id=user.id,
        institution_id=user.institution_id,
        target_type="session",
        target_id=sess.id,
        ip=ip,
        summary=f"Signed in ({method}{', 2FA' if mfa_verified else ''})",
    )
    return TokenPair(_issue_access(user, sess), raw, sess.id, s.access_token_minutes * 60)


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
def revoke_session(db: Session, sess: AuthSession, reason: str) -> None:
    if sess.revoked_at is None:
        sess.revoked_at = utcnow()
        sess.revoked_reason = reason


def revoke_all_sessions(db: Session, user_id: uuid.UUID, reason: str, except_id: uuid.UUID | None = None) -> int:
    stmt = (
        update(AuthSession)
        .where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
        .values(revoked_at=utcnow(), revoked_reason=reason)
    )
    if except_id:
        stmt = stmt.where(AuthSession.id != except_id)
    return db.execute(stmt).rowcount or 0  # type: ignore[attr-defined]


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
def refresh(db: Session, raw: str, ip: str | None) -> TokenPair:
    now = utcnow()
    rt = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == token_digest(raw)).with_for_update())
    if rt is None:
        raise NotAuthenticated()
    sess = db.get(AuthSession, rt.session_id)
    if sess is None:
        raise NotAuthenticated()
    if rt.used_at is not None:
        # Reuse detected: someone holds a stale token. Kill the whole family.
        revoke_session(db, sess, "refresh_reuse")
        user = db.get(User, sess.user_id)
        record(
            db,
            "auth.refresh_reuse_detected",
            category="security",
            actor_id=sess.user_id,
            institution_id=user.institution_id if user else None,
            target_type="session",
            target_id=sess.id,
            ip=ip,
            summary="Refresh token reuse detected; session revoked",
        )
        db.commit()
        raise NotAuthenticated()
    if sess.revoked_at is not None or rt.expires_at <= now or sess.expires_at <= now:
        raise NotAuthenticated()
    user = db.get(User, sess.user_id)
    if user is None or user.status != "active":
        raise NotAuthenticated()
    new_raw, new_rt = _new_refresh(db, sess, now)
    rt.used_at = now
    rt.replaced_by_id = new_rt.id
    sess.last_seen_at = now
    db.commit()
    return TokenPair(_issue_access(user, sess), new_raw, sess.id, get_settings().access_token_minutes * 60)


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
def session_status(db: Session, raw: str | None) -> dict[str, Any]:
    """Read-only "is this browser signed in?" check for the public landing page.

    Applies the same validity rules as `refresh` but never rotates or marks the token used, so a
    landing-page visit can't race the app's own refresh into reuse detection. Returns only the
    primary role key (to pick the home screen); no tokens, no personal data.
    """
    out: dict[str, Any] = {"authenticated": False, "role": None}
    if not raw:
        return out
    now = utcnow()
    rt = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == token_digest(raw)))
    if rt is None or rt.used_at is not None or rt.expires_at <= now:
        return out
    sess = db.get(AuthSession, rt.session_id)
    if sess is None or sess.revoked_at is not None or sess.expires_at <= now:
        return out
    user = db.get(User, sess.user_id)
    if user is None or user.status != "active":
        return out
    keys = {ur.role.key for ur in user.roles}
    role = next((k for k in ROLE_PRECEDENCE if k in keys), next(iter(sorted(keys)), "student"))
    return {"authenticated": True, "role": role}


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
def _mfa_methods(db: Session, user: User) -> list[str]:
    s = get_settings()
    kinds = {f.kind for f in confirmed_factors(db, user.id)}
    methods = []
    if "totp" in kinds:
        methods.append("totp")
    if s.mfa_email_otp_enabled and kinds:
        methods.append("email")
    if s.mfa_sms_otp_enabled and user.phone and kinds:
        methods.append("sms")
    if kinds:
        methods.append("recovery_code")
    return methods


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
def login(db: Session, email: str, password: str, ip: str | None, ua: str | None) -> LoginOutcome:
    now = utcnow()
    keys = _throttle_keys(email, ip)
    check_throttle(db, keys, now)
    user = db.scalar(select(User).where(User.email == normalize_email(email)))
    ok = verify_password(password, user.password_hash if user else None)
    if not ok or user is None or user.status != "active":
        register_failure(db, keys, now)
        record(
            db,
            "auth.login_failed",
            category="security",
            actor_id=user.id if user else None,
            institution_id=user.institution_id if user else None,
            ip=ip,
            summary="Failed sign-in attempt",
        )
        db.commit()
        raise invalid_credentials()
    clear_throttle(db, keys)
    if user.password_hash and needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    s = get_settings()
    if s.require_email_verification and user.email_verified_at is None:
        # Only reached with a correct password, so this reveals nothing new.
        db.commit()
        raise AppError(
            "Confirm your email address first. We can send you a new confirmation link.",
            code="EMAIL_NOT_VERIFIED",
            status_code=403,
        )
    methods = _mfa_methods(db, user)
    if methods:
        token = create_jwt(user.id, "mfa", timedelta(minutes=s.mfa_token_minutes))
        db.commit()
        return LoginOutcome(mfa_token=token, mfa_methods=methods)
    if mfa_required_for(db, user):
        token = create_jwt(user.id, "mfa_enroll", timedelta(minutes=s.mfa_token_minutes * 2))
        db.commit()
        return LoginOutcome(mfa_token=token, enrollment_required=True)
    pair = create_session(db, user, method="password", mfa_verified=False, ip=ip, ua=ua)
    db.commit()
    return LoginOutcome(tokens=pair)


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
def _user_from_mfa_token(db: Session, token: str, purpose: str) -> User:
    claims = decode_jwt(token, purpose)
    if claims is None:
        raise AppError("Your sign-in step expired. Sign in again.", code="MFA_TOKEN_EXPIRED", status_code=401)
    user = db.get(User, uuid.UUID(claims["sub"]))
    if user is None or user.status != "active":
        raise NotAuthenticated()
    return user


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
def _verify_totp(factor: MfaFactor, code: str, now: datetime) -> bool:
    secret = decrypt(factor.secret_encrypted or "")
    if not secret or not code.isdigit() or len(code) != 6:
        return False
    totp = pyotp.TOTP(secret)
    current = int(now.timestamp()) // 30
    for step in (current - 1, current, current + 1):
        if secrets.compare_digest(totp.at(step * 30), code):
            if factor.last_used_step is not None and step <= factor.last_used_step:
                return False  # replay of an already-used code
            factor.last_used_step = step
            return True
    return False


def _verify_recovery(db: Session, user_id: uuid.UUID, code: str, now: datetime) -> bool:
    rc = db.scalar(
        select(RecoveryCode).where(
            RecoveryCode.user_id == user_id,
            RecoveryCode.code_hash == token_digest(code),
            RecoveryCode.used_at.is_(None),
        )
    )
    if rc is None:
        return False
    rc.used_at = now
    return True


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
def _verify_otp(db: Session, user_id: uuid.UUID, code: str, now: datetime) -> bool:
    ch = db.scalar(
        select(OtpChallenge)
        .where(OtpChallenge.user_id == user_id, OtpChallenge.consumed_at.is_(None), OtpChallenge.expires_at > now)
        .order_by(OtpChallenge.created_at.desc())
    )
    if ch is None or ch.attempts >= 5:
        return False
    ch.attempts += 1
    if secrets.compare_digest(ch.code_hash, token_digest(f"{ch.id}:{code}")):
        ch.consumed_at = now
        return True
    return False


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
def verify_mfa(db: Session, mfa_token: str, method: str, code: str, ip: str | None, ua: str | None) -> TokenPair:
    now = utcnow()
    user = _user_from_mfa_token(db, mfa_token, "mfa")
    keys = [("mfa:" + str(user.id), get_settings().login_lockout_threshold)]
    check_throttle(db, keys, now)
    c = normalize_code(code)
    ok = False
    if method == "totp":
        f = next((f for f in confirmed_factors(db, user.id) if f.kind == "totp"), None)
        ok = f is not None and _verify_totp(f, c, now)
    elif method == "recovery_code":
        ok = _verify_recovery(db, user.id, c, now)
        if ok:
            record(
                db,
                "auth.recovery_code_used",
                category="security",
                actor_id=user.id,
                institution_id=user.institution_id,
                ip=ip,
                summary="Recovery code used",
            )
    elif method in ("email", "sms"):
        ok = _verify_otp(db, user.id, c, now)
    if not ok:
        register_failure(db, keys, now)
        record(
            db,
            "auth.mfa_failed",
            category="security",
            actor_id=user.id,
            institution_id=user.institution_id,
            ip=ip,
            summary=f"2FA failed ({method})",
        )
        db.commit()
        raise invalid_code()
    clear_throttle(db, keys)
    pair = create_session(db, user, method="password", mfa_verified=True, ip=ip, ua=ua)
    db.commit()
    return pair


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
def send_otp(db: Session, mfa_token: str, channel: str) -> None:
    s = get_settings()
    user = _user_from_mfa_token(db, mfa_token, "mfa")
    if channel == "email" and not s.mfa_email_otp_enabled:
        raise ValidationFailed("Email codes are turned off. Use your authenticator app.")
    if channel == "sms" and not (s.mfa_sms_otp_enabled and user.phone):
        raise ValidationFailed("Text-message codes aren't available for this account.")
    now = utcnow()
    recent = db.scalar(
        select(OtpChallenge).where(
            OtpChallenge.user_id == user.id, OtpChallenge.created_at > now - timedelta(seconds=30)
        )
    )
    if recent:
        raise TooManyRequests("A code was just sent. Wait 30 seconds before asking for another.")
    code = f"{secrets.randbelow(10**6):06d}"
    ch = OtpChallenge(
        user_id=user.id,
        channel=channel,
        code_hash="",
        expires_at=now + timedelta(minutes=OtpChallenge.EXPIRY_MINUTES),
    )
    db.add(ch)
    db.flush()
    ch.code_hash = token_digest(f"{ch.id}:{code}")
    send_transactional_email(db, user, "otp_email", {"code": code}, key=f"otp:{ch.id}")
    db.commit()


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
def totp_begin(db: Session, user: User) -> dict[str, str]:
    secret = pyotp.random_base32()
    f = db.scalar(select(MfaFactor).where(MfaFactor.user_id == user.id, MfaFactor.kind == "totp"))
    if f is not None and f.confirmed_at is not None:
        raise AppError(
            "An authenticator app is already set up. Remove it before adding a new one.",
            code="MFA_ALREADY_ENROLLED",
            status_code=409,
        )
    if f is None:
        f = MfaFactor(user_id=user.id, kind="totp")
        db.add(f)
    f.secret_encrypted = encrypt(secret)
    f.last_used_step = None
    db.commit()
    uri = pyotp.TOTP(secret).provisioning_uri(name=user.email, issuer_name=get_settings().app_name)
    return {"secret": secret, "otpauth_uri": uri}


def _new_recovery_codes(db: Session, user_id: uuid.UUID) -> list[str]:
    db.execute(delete(RecoveryCode).where(RecoveryCode.user_id == user_id))
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    codes = []
    for _ in range(10):
        raw = "".join(secrets.choice(alphabet) for _ in range(10))
        codes.append(f"{raw[:5]}-{raw[5:]}")
        db.add(RecoveryCode(user_id=user_id, code_hash=token_digest(raw)))
    return codes


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
def totp_confirm(db: Session, user: User, code: str, ip: str | None) -> list[str]:
    f = db.scalar(select(MfaFactor).where(MfaFactor.user_id == user.id, MfaFactor.kind == "totp"))
    if f is None or f.confirmed_at is not None:
        raise ValidationFailed("Start authenticator setup first.", code="MFA_SETUP_NOT_STARTED")
    if not _verify_totp(f, normalize_code(code), utcnow()):
        db.commit()
        raise invalid_code()
    f.confirmed_at = utcnow()
    codes = _new_recovery_codes(db, user.id)
    record(
        db,
        "auth.mfa_enrolled",
        category="security",
        actor_id=user.id,
        institution_id=user.institution_id,
        ip=ip,
        summary="Authenticator app added",
    )
    db.commit()
    return codes


def regenerate_recovery_codes(db: Session, user: User, totp_code: str, ip: str | None) -> list[str]:
    f = next((f for f in confirmed_factors(db, user.id) if f.kind == "totp"), None)
    if f is None or not _verify_totp(f, normalize_code(totp_code), utcnow()):
        db.commit()
        raise invalid_code()
    codes = _new_recovery_codes(db, user.id)
    record(
        db,
        "auth.recovery_codes_regenerated",
        category="security",
        actor_id=user.id,
        institution_id=user.institution_id,
        ip=ip,
        summary="Recovery codes replaced",
    )
    db.commit()
    return codes


def remove_own_factor(db: Session, user: User, password: str, code: str, ip: str | None) -> None:
    """Safe self-reset: needs password + a valid code, and is refused for roles
    where 2FA is mandatory (they re-enroll instead via admin reset)."""
    if not verify_password(password, user.password_hash):
        raise invalid_credentials()
    c = normalize_code(code)
    f = next((f for f in confirmed_factors(db, user.id) if f.kind == "totp"), None)
    if f is None:
        raise ValidationFailed("There's no authenticator app to remove.")
    if not (_verify_totp(f, c, utcnow()) or _verify_recovery(db, user.id, c, utcnow())):
        db.commit()
        raise invalid_code()
    if mfa_required_for(db, user):
        raise PermissionDenied(
            "Two-step verification is required for your role. Ask an administrator to reset it if you lost your device."
        )
    db.delete(f)
    db.execute(delete(RecoveryCode).where(RecoveryCode.user_id == user.id))
    record(
        db,
        "auth.mfa_removed",
        category="security",
        actor_id=user.id,
        institution_id=user.institution_id,
        ip=ip,
        summary="Authenticator app removed",
    )
    db.commit()


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
def admin_reset_mfa(db: Session, actor: User, target: User, reason: str, ip: str | None) -> None:
    if actor.id == target.id:
        raise PermissionDenied("You can't reset your own second factor. Ask another administrator.")
    if len(reason.strip()) < 5:
        raise ValidationFailed("Add a reason of at least 5 characters.", code="REASON_REQUIRED")
    db.execute(delete(MfaFactor).where(MfaFactor.user_id == target.id))
    db.execute(delete(RecoveryCode).where(RecoveryCode.user_id == target.id))
    n = revoke_all_sessions(db, target.id, "mfa_reset")
    record(
        db,
        "auth.mfa_reset_by_admin",
        category="security",
        actor_id=actor.id,
        institution_id=target.institution_id,
        target_type="user",
        target_id=target.id,
        ip=ip,
        summary="Second factor reset by administrator",
        meta={"reason": reason[:300], "sessions_revoked": n},
    )
    db.commit()


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
def _public_email_request(
    db: Session, prefix: str, digest_len: int, email: str, now: datetime
) -> tuple[bool, User | None]:
    """Rate-limit a public "email me" request per address (every request counts) and find the account.
    Returns (allowed, user); callers answer the same way whether or not the account exists."""
    keys = [(prefix + token_digest(normalize_email(email))[:digest_len], 5)]
    try:
        check_throttle(db, keys, now)
    except TooManyRequests:
        return False, None
    register_failure(db, keys, now)
    return True, db.scalar(select(User).where(User.email == normalize_email(email)))


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
def request_password_reset(db: Session, email: str, ip: str | None) -> None:
    """Always succeeds from the caller's view (no account enumeration)."""
    now = utcnow()
    allowed, user = _public_email_request(db, "reset:", 60, email, now)
    if not allowed:
        return
    if user is None or user.status != "active":
        db.commit()
        return
    s = get_settings()
    raw = new_token(32)
    t = PasswordResetToken(
        user_id=user.id, token_hash=token_digest(raw), expires_at=now + timedelta(minutes=s.password_reset_minutes)
    )
    db.add(t)
    db.flush()
    link = f"{s.public_app_url}/reset-password#token={raw}"  # fragment: not sent in Referer/logs
    send_transactional_email(
        db, user, "password_reset", {"link": link, "minutes": s.password_reset_minutes}, key=f"reset:{t.id}"
    )
    record(
        db,
        "auth.password_reset_requested",
        category="security",
        actor_id=user.id,
        institution_id=user.institution_id,
        ip=ip,
        summary="Password reset requested",
    )
    db.commit()


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
def confirm_password_reset(db: Session, raw: str, new_password: str, ip: str | None) -> None:
    now = utcnow()
    t = db.scalar(
        select(PasswordResetToken).where(PasswordResetToken.token_hash == token_digest(raw)).with_for_update()
    )
    if t is None or t.used_at is not None or t.expires_at <= now:
        raise AppError(
            "This reset link is invalid or has expired. Request a new one.", code="RESET_LINK_INVALID", status_code=400
        )
    user = db.get(User, t.user_id)
    assert user is not None
    problems = password_problems(new_password, user.email)
    if problems:
        raise ValidationFailed(" ".join(problems), code="WEAK_PASSWORD")
    t.used_at = now
    # Invalidate every other outstanding reset token too.
    db.execute(
        update(PasswordResetToken)
        .where(PasswordResetToken.user_id == user.id, PasswordResetToken.used_at.is_(None))
        .values(used_at=now)
    )
    user.password_hash = hash_password(new_password)
    user.password_changed_at = now
    # Using a link delivered to the inbox also proves control of the address.
    user.email_verified_at = user.email_verified_at or now
    revoke_all_sessions(db, user.id, "password_reset")
    record(
        db,
        "auth.password_reset_completed",
        category="security",
        actor_id=user.id,
        institution_id=user.institution_id,
        ip=ip,
        summary="Password reset; all sessions signed out",
    )
    db.commit()


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
def change_password(
    db: Session, user: User, current: str, new: str, session_id: uuid.UUID | None, ip: str | None
) -> None:
    if not verify_password(current, user.password_hash):
        raise AppError("Your current password is incorrect.", code="INVALID_CREDENTIALS", status_code=400)
    problems = password_problems(new, user.email)
    if problems:
        raise ValidationFailed(" ".join(problems), code="WEAK_PASSWORD")
    user.password_hash = hash_password(new)
    user.password_changed_at = utcnow()
    revoke_all_sessions(db, user.id, "password_changed", except_id=session_id)
    record(
        db,
        "auth.password_changed",
        category="security",
        actor_id=user.id,
        institution_id=user.institution_id,
        ip=ip,
        summary="Password changed; other sessions signed out",
    )
    db.commit()


def _verify_code_digest(token_id: uuid.UUID, code: str) -> str:
    return token_digest(f"verifycode:{token_id}:{code}")


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
def issue_email_verification(db: Session, user: User) -> None:
    """Send a single-use verification link and a 6-digit code (both hashed at rest, expiring).
    Older unused links and codes for the same user are invalidated."""
    s = get_settings()
    now = utcnow()
    db.execute(
        update(EmailVerificationToken)
        .where(EmailVerificationToken.user_id == user.id, EmailVerificationToken.used_at.is_(None))
        .values(used_at=now)
    )
    raw = new_token(32)
    t = EmailVerificationToken(
        user_id=user.id,
        email=user.email,
        token_hash=token_digest(raw),
        expires_at=now + timedelta(hours=s.email_verification_hours),
    )
    db.add(t)
    db.flush()
    code = f"{secrets.randbelow(1_000_000):06d}"
    t.code_hash = _verify_code_digest(t.id, code)
    link = f"{s.public_app_url}/verify-email#token={raw}"  # fragment: not sent in Referer/logs
    send_transactional_email(
        db,
        user,
        "email_verification",
        {"link": link, "code": code, "hours": s.email_verification_hours, "app": "LMS Workload & Deadline Planner"},
        key=f"verify:{t.id}",
    )


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
def resend_email_verification(db: Session, email: str) -> None:
    """Public resend: always succeeds from the caller's view (no enumeration)."""
    allowed, user = _public_email_request(db, "verify:", 59, email, utcnow())
    if not allowed:
        return
    if user is not None and user.status == "active" and user.email_verified_at is None:
        issue_email_verification(db, user)
    db.commit()


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
def confirm_email_verification(db: Session, raw: str, new_password: str | None, ip: str | None) -> User:
    now = utcnow()
    t = db.scalar(
        select(EmailVerificationToken).where(EmailVerificationToken.token_hash == token_digest(raw)).with_for_update()
    )
    if t is None or t.used_at is not None or t.expires_at <= now:
        raise AppError(
            "This confirmation link is invalid or has expired. Request a new one.",
            code="VERIFY_LINK_INVALID",
            status_code=400,
        )
    user = db.get(User, t.user_id)
    assert user is not None
    if user.email != t.email:
        raise AppError(
            "This link was for a different email address. Request a new one.",
            code="VERIFY_LINK_INVALID",
            status_code=400,
        )
    return _complete_email_verification(db, t, user, new_password, ip)


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
def confirm_email_verification_code(
    db: Session, email: str, code: str, new_password: str | None, ip: str | None
) -> User:
    """Confirm with the emailed 6-digit code. Same answer for unknown emails and wrong codes
    (no enumeration); throttled per email and per IP; each code allows five wrong tries."""
    now = utcnow()
    email = normalize_email(email)
    keys = [("verifycode:" + token_digest(email)[:53], 10), ("verifycode-ip:" + (ip or "unknown"), 50)]
    check_throttle(db, keys, now)
    user = db.scalar(select(User).where(User.email == email))
    t = (
        db.scalar(
            select(EmailVerificationToken)
            .where(
                EmailVerificationToken.user_id == user.id,
                EmailVerificationToken.email == email,
                EmailVerificationToken.used_at.is_(None),
                EmailVerificationToken.expires_at > now,
                EmailVerificationToken.code_hash.is_not(None),
            )
            .order_by(EmailVerificationToken.created_at.desc())
            .limit(1)
            .with_for_update()
        )
        if user is not None
        else None
    )
    ok = (
        t is not None
        and user is not None
        and t.code_attempts < VERIFY_CODE_MAX_ATTEMPTS
        and secrets.compare_digest(t.code_hash or "", _verify_code_digest(t.id, code.strip()))
    )
    if not ok:
        if t is not None:
            t.code_attempts += 1
        register_failure(db, keys, now)
        db.commit()
        raise _verify_code_rejected()
    assert t is not None and user is not None
    clear_throttle(db, keys)
    return _complete_email_verification(db, t, user, new_password, ip)


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
def _complete_email_verification(
    db: Session, t: EmailVerificationToken, user: User, new_password: str | None, ip: str | None
) -> User:
    now = utcnow()
    if user.password_hash is None:
        # Invited account: the confirmation link also sets the first password.
        if not new_password:
            raise ValidationFailed("Choose a password to finish setting up your account.", code="PASSWORD_REQUIRED")
        problems = password_problems(new_password, user.email)
        if problems:
            raise ValidationFailed(" ".join(problems), code="WEAK_PASSWORD")
        user.password_hash = hash_password(new_password)
        user.password_changed_at = now
    t.used_at = now
    user.email_verified_at = now
    activate_invited_guardian_links(db, user)
    record(
        db,
        "auth.email_verified",
        category="security",
        actor_id=user.id,
        institution_id=user.institution_id,
        ip=ip,
        summary="Email address confirmed",
    )
    db.commit()
    return user


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
def _lesson_counts(db: Session, course_id: uuid.UUID, student_ids: list[uuid.UUID]) -> tuple[int, int, float]:
    """(modules, lessons, average completion % over `student_ids`)."""
    lesson_ids = list(
        db.scalars(
            select(CourseLesson.id)
            .join(CourseModule, CourseModule.id == CourseLesson.module_id)
            .where(CourseModule.course_id == course_id)
        )
    )
    modules = db.scalar(select(func.count()).where(CourseModule.course_id == course_id)) or 0
    if not lesson_ids or not student_ids:
        return modules, len(lesson_ids), 0.0
    done = (
        db.scalar(
            select(func.count()).where(
                LessonProgress.lesson_id.in_(lesson_ids), LessonProgress.student_id.in_(student_ids)
            )
        )
        or 0
    )
    return modules, len(lesson_ids), round(100.0 * done / (len(lesson_ids) * len(student_ids)), 1)


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
def ui_complete_lesson(db: Session, p: Principal, lesson_id: uuid.UUID, done: bool) -> dict[str, Any]:
    lsn = db.get(CourseLesson, lesson_id)
    if lsn is None:
        raise NotFound()
    course_id = lsn.module.course_id
    enrolled = db.scalar(
        select(Enrollment.id)
        .join(Section, Section.id == Enrollment.section_id)
        .where(Section.course_id == course_id, Enrollment.student_id == p.id, Enrollment.status == "active")
    )
    if not (p.has_self("self.read") and enrolled):
        raise PermissionDenied()
    row = db.get(LessonProgress, (lesson_id, p.id))
    if done and row is None:
        db.add(LessonProgress(lesson_id=lesson_id, student_id=p.id))
    elif not done and row is not None:
        db.delete(row)
    db.commit()
    return {"id": str(lesson_id), "completed": done}


def demo_enabled() -> bool:
    s = get_settings()
    return s.demo_mode and s.env in ("development", "test")


def demo_session(db: Session, role: str, ip: str | None, ua: str | None) -> TokenPair:
    """Signs in as the seeded demo persona for `role`. Refused (404) unless demo mode is on in a
    development or test deployment, and only for accounts of the demo institution."""
    if not demo_enabled():
        raise NotFound()
    email = DEMO_PERSONAS.get(role)
    if email is None:
        raise NotFound()
    emails = [email]
    fallback = DEMO_PERSONA_FALLBACKS.get(role)
    if fallback is not None:
        emails.append(fallback)
    user = db.scalar(
        select(User)
        .join(Institution, Institution.id == User.institution_id)
        .where(Institution.slug == DEMO_INSTITUTION_SLUG, User.email.in_(emails), User.status == "active")
        .order_by(User.email == email)
    )
    if user is None:
        raise NotFound("The demo data isn't loaded. Run: python -m app.seed demo")
    pair = create_session(db, user, method="demo", mfa_verified=True, ip=ip, ua=ua)
    record(
        db,
        "security.demo_sign_in",
        category="security",
        actor_id=user.id,
        institution_id=user.institution_id,
        ip=ip,
        summary=f"Demo sign-in as {role}",
    )
    db.commit()
    return pair


def _sso_session(db: Session, user: User, provider: str, ip: str | None, ua: str | None) -> LoginOutcome:
    """Same two-factor rules as a password sign-in."""

    if confirmed_factors(db, user.id):
        return LoginOutcome(
            mfa_token=create_jwt(user.id, "mfa", timedelta(minutes=5)), mfa_methods=_mfa_methods(db, user)
        )
    if mfa_required_for(db, user):
        return LoginOutcome(
            mfa_token=create_jwt(user.id, "mfa_enroll", timedelta(minutes=10)), enrollment_required=True
        )
    return LoginOutcome(tokens=create_session(db, user, method=f"sso:{provider}", mfa_verified=False, ip=ip, ua=ua))


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
def sso_sign_in(
    db: Session,
    provider: str,
    code: str,
    ip: str | None,
    ua: str | None,
    state: str | None = None,
    binder: str | None = None,
) -> LoginOutcome:
    """Completes a provider sign-in (F1). Links the identity to an existing active account by verified
    email, then applies the same two-factor rules as a password sign-in. A verified identity with no
    account gets a short-lived signup token instead, to finish signing up with a signup key or guardian
    code. The simulated provider works only outside production. The caller commits."""

    adapter = sso.PROVIDERS.get(provider)
    if adapter is None:
        raise NotFound("That sign-in provider isn't available.")
    if adapter.status == "not_configured":
        raise _sso_not_configured(sso.SsoNotConfigured(provider))
    # Real providers must come back with the state this browser started with; the simulated one has
    # no redirect to protect.
    nonce = None if provider == "simulated" else check_oauth_state(state, binder, "sso", provider)
    try:
        assertion = adapter.exchange(code[:2000], nonce)
    except sso.SsoNotConfigured as exc:
        raise _sso_not_configured(exc) from exc
    except sso.SsoFailed as exc:
        log.warning("sso_exchange_failed", extra={"provider": provider, "reason": str(exc)[:60]})
        raise AppError("That sign-in couldn't be completed. Start again.", code="SSO_FAILED", status_code=400) from exc
    ident = db.scalar(
        select(SsoIdentity).where(SsoIdentity.provider == provider, SsoIdentity.subject == assertion.subject)
    )
    user = db.get(User, ident.user_id) if ident else None
    if user is None and assertion.email_verified:
        user = db.scalar(select(User).where(User.email == assertion.email))
        if user:
            db.add(SsoIdentity(user_id=user.id, provider=provider, subject=assertion.subject))
    if user is None and assertion.email_verified and ident is None:
        return LoginOutcome(
            signup_token=create_jwt(
                _NO_USER,
                "sso_signup",
                timedelta(minutes=SSO_SIGNUP_MINUTES),
                {"prv": provider, "sid": assertion.subject, "email": assertion.email},
            ),
            signup_email=assertion.email,
            signup_name=assertion.name,
        )
    if user is None or user.status != "active":
        raise PermissionDenied("No active account matches this sign-in. Contact your administrator.")
    if user.email_verified_at is None and assertion.email_verified:
        user.email_verified_at = utcnow()  # the identity provider verified it
    return _sso_session(db, user, provider, ip, ua)


# Feature F3 / FR-03 — Profile and Notification Preferences (Owner: Member 1)
def preferences(db: Session, user_id: uuid.UUID) -> UserPreferences:
    pref = db.get(UserPreferences, user_id)
    if pref is None:
        pref = UserPreferences(user_id=user_id)
        db.add(pref)
        db.flush()
    return pref


# Feature F3 / FR-03 — Profile and Notification Preferences (Owner: Member 1)
def ui_me(db: Session, p: Principal) -> dict[str, Any]:
    return {"user": ui_user_public(db, p.user, p), "permissions": ui_flags(p), "nav": nav_for(p)}


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
def activate_invited_guardian_links(db: Session, user: User) -> int:
    """After a guardian confirms their email, links that came from a student's code
    count as verified (the student vouched by creating the code; the guardian proved
    the address)."""

    links = db.scalars(
        select(GuardianLink).where(
            GuardianLink.guardian_id == user.id,
            GuardianLink.invite_id.is_not(None),
            GuardianLink.verified_at.is_(None),
            GuardianLink.status == "pending",
        )
    ).all()

    for link in links:
        link.verified_at = utcnow()
        _maybe_activate(db, link, user.institution_id)
        student = db.get(User, link.student_id)
        if student is not None and link.status == "active":
            notify(db, student, "guardian_linked", {"guardian": user.full_name}, idempotency_key=f"glink:{link.id}")
    return len(links)


def _maybe_activate(db: Session, link: GuardianLink, institution_id: uuid.UUID) -> None:
    need_consent = get_setting(db, institution_id, "guardian.require_student_consent")
    if link.verified_at and (link.student_consented_at or not need_consent) and link.status == "pending":
        link.status = "active"


def _sso_not_configured(exc: Exception) -> AppError:
    err = AppError(
        "Sign-in with this provider isn't set up yet. Sign in with your email and password.",
        code="SSO_NOT_CONFIGURED",
        status_code=501,
    )
    err.__cause__ = exc
    return err


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
def sso_start(provider: str) -> tuple[str, str]:
    """Where to send the browser to sign in with `provider`. Returns (url, binder for the cookie)."""
    adapter = sso.PROVIDERS.get(provider)
    if adapter is None:
        raise NotFound("That sign-in provider isn't available.")
    state, nonce, binder = oauth_state("sso", provider)
    try:
        return adapter.authorization_url(state, nonce), binder
    except sso.SsoNotConfigured as exc:
        raise _sso_not_configured(exc) from exc
