"""Main business logic for every feature, one section per feature (FEATURE 01 - FEATURE 32).

Views call these functions with a session and the signed-in `Principal`; the functions enforce the rules,
coordinate queries and helpers, and raise typed errors. They flush but never commit: the view commits once
per successful request. Supporting logic lives in controller_helpers.py with matching section numbers.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import random
import statistics
import uuid
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from typing import Any

import pandas as pd
from email_validator import EmailNotValidError, validate_email
from sqlalchemy import ColumnElement, cast, delete, func, or_, select, union, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session, selectinload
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
from app.constants import (
    ADMIN_ROLES,
    AVATAR_COLORS,
    DEMO_INSTITUTION_SLUG,
    DEMO_PERSONA_FALLBACKS,
    DEMO_PERSONAS,
    EXTENSION_STATUS_LABEL,
    GROUP_PROJECT_KINDS,
    GUARDIAN_INVITE_DAYS,
    LOCKED_TEMPLATE_KINDS,
    MAX_IMPORT_ROWS,
    MAX_OPEN_EXTENSIONS_PER_USER,
    MAX_OPEN_GUARDIAN_INVITES,
    MENTION,
    ML_DISCLAIMER,
    MODEL_TITLES,
    OPEN_EXTENSION_STATES,
    OPEN_TICKET_STATES,
    OTP_EXPIRY_MINUTES,
    PASSKEY_MAX_PER_USER,
    PASSKEY_REAUTH_MINUTES,
    PROTECTED_CAPS,
    REPORT_REQUIRED_CAP,
    RISK_COLORS,
    RISK_LEVEL_ORDER,
    RISK_LEVEL_SCORE,
    RISK_LEVEL_UI,
    ROLE_MODEL_TASK,
    RULE_DISCLAIMER,
    SETTINGS_REGISTRY,
    SIGNUP_KEY_ROLES,
    SSO_SIGNUP_MINUTES,
    STAFF_SIGNUP_ROLES,
    TEMPLATE_FIELDS,
    TEMPLATE_MAX_LEN,
    TEMPLATES,
    UI_EXTENSION_STATUS,
    UI_KIND,
    UI_KIND_IN,
    UI_NOTIFICATION_CATEGORY,
    UI_THRESHOLDS,
    UI_TICKET_CATEGORY,
    UI_TICKET_CATEGORY_IN,
    UI_TICKET_PRIORITY,
    UI_TICKET_PRIORITY_IN,
    UI_TICKET_STATUS,
    UI_TICKET_STATUS_IN,
    VERIFY_CODE_MAX_ATTEMPTS,
    WEBAUTHN_TIMEOUT_MS,
    WEEKDAYS,
)
from app.controllers import controller_helpers as h
from app.controllers import ml, providers
from app.controllers.formatting import (
    COLUMN_TITLES,
    ROLE_KEY_PREFIX,
    build_ics,
    column_key,
    deadlines_clash,
    difficulty_of,
    event_status,
    file_size,
    format_when,
    gpa_from_percent,
    human_code,
    initials_of,
    is_major,
    iso,
    normalize_code,
    normalize_code_text,
    normalize_email,
    priority_of,
    relative_offset,
    template_placeholders,
    to_pdf,
    to_xlsx,
)
from app.controllers.permissions import (
    ROLE_LABELS,
    ROLE_PRECEDENCE,
    SYSTEM_ROLES,
    UI_PERMISSIONS,
    Principal,
    advisor_level,
    apply_overrides,
    can_download,
    can_export_student,
    can_manage_board,
    can_manage_late_policy,
    can_on_department,
    can_on_section,
    can_read_board,
    can_read_section,
    can_review_extension,
    can_view_assessment,
    enrolled_section_ids_stmt,
    ensure_no_escalation,
    ensure_writable,
    guardian_fields,
    is_board_member,
    is_enrolled,
    load_principal,
    nav_for,
    readable_section_ids_stmt,
    require_assigned,
    require_section,
    role_overrides,
    section_ctx,
    section_ids_stmt,
    ui_flags,
    ui_flags_for_caps,
)
from app.controllers.queries import (
    confirmed_factors,
    current_term,
    effective_due,
    get_setting,
    institution_timezone,
    join_section_course,
    load_users,
    mfa_required_for,
    overrides_for,
    role_keys_by_user,
    student_work_items,
    submissions_for,
    user_by_email,
    user_names,
)
from app.controllers.workload_math import (
    PlanItem,
    PlanPrefs,
    distribute,
    parse_hhmm,
    percentile,
    plan_study_blocks,
    week_start,
)
from app.exceptions import (
    AppError,
    Conflict,
    NotAuthenticated,
    NotFound,
    PermissionDenied,
    TooManyRequests,
    ValidationFailed,
)
from app.middleware import enforce
from app.models.models import (
    AdvisorAssignment,
    AdvisorIntervention,
    Announcement,
    Assessment,
    AttendanceRecord,
    AuditEvent,
    AuthSession,
    Board,
    BoardColumn,
    BoardMember,
    CalendarConnection,
    CalendarSyncRecord,
    Card,
    CardActivity,
    CardComment,
    ClashRecord,
    Cohort,
    Conversation,
    ConversationMember,
    Course,
    CourseLesson,
    CourseModule,
    DeadlineChangeRequest,
    Department,
    DiscussionLike,
    DiscussionPost,
    DiscussionThread,
    DueDateOverride,
    EffortLog,
    EmailVerificationToken,
    Enrollment,
    EscalationAlert,
    ExamSession,
    ExtensionEvent,
    ExtensionRequest,
    Grade,
    GuardianInvite,
    GuardianLink,
    Holiday,
    Institution,
    InstitutionSetting,
    InstructorAssignment,
    JobRun,
    LessonProgress,
    Message,
    MfaFactor,
    Milestone,
    MilestoneDependency,
    ModelVersion,
    Notification,
    NotificationDelivery,
    OtpChallenge,
    PasskeyCredential,
    PasswordResetToken,
    PermissionOverride,
    Program,
    RecoveryCode,
    RefreshToken,
    RegistrationKey,
    ReportExport,
    Role,
    Section,
    SsoIdentity,
    StoredFile,
    StudentEstimate,
    StudentRiskScore,
    StudyBlock,
    StudyPlan,
    Submission,
    SupportTicket,
    TAAssignment,
    Term,
    TicketEvent,
    TimeEntry,
    User,
    UserPreferences,
    UserRole,
    WebauthnChallenge,
    WorkloadEstimate,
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
from app.utils import escape_like, utcnow, zone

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
        h.record(
            db,
            "auth.login_failed",
            category="security",
            actor_id=user.id if user else None,
            institution_id=user.institution_id if user else None,
            ip=ip,
            summary="Failed sign-in attempt",
        )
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
            h.record(
                db,
                "auth.recovery_code_used",
                category="security",
                actor_id=user.id,
                institution_id=user.institution_id,
                ip=ip,
                summary="Recovery code used",
            )
    else:
        ok = h.verify_email_otp(db, user.id, clean, now)
    if not ok:
        h.register_failure(db, keys, now)
        h.record(
            db,
            "auth.mfa_failed",
            category="security",
            actor_id=user.id,
            institution_id=user.institution_id,
            ip=ip,
            summary=f"2FA failed ({method})",
        )
        h.commit_then_raise(db, h.invalid_code())
    h.clear_throttle(db, keys)
    return h.create_session(db, user, method="password", mfa_verified=True, ip=ip, ua=ua)


def send_email_otp(db: Session, mfa_token: str) -> None:
    if not get_settings().mfa_email_otp_enabled:
        raise ValidationFailed("Email codes are turned off. Use your authenticator app.")
    user = user_from_mfa_token(db, mfa_token, "mfa")
    now = utcnow()
    recent = db.scalar(
        select(OtpChallenge.id).where(
            OtpChallenge.user_id == user.id, OtpChallenge.created_at > now - timedelta(seconds=30)
        )
    )
    if recent:
        raise TooManyRequests("A code was just sent. Wait 30 seconds before asking for another.")
    code = new_numeric_code()
    challenge = OtpChallenge(
        user_id=user.id, channel="email", code_hash="", expires_at=now + timedelta(minutes=OTP_EXPIRY_MINUTES)
    )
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
    h.record(
        db,
        "auth.mfa_enrolled",
        category="security",
        actor_id=user.id,
        institution_id=user.institution_id,
        ip=ip,
        summary="Authenticator app added",
    )
    return codes


def enrollment_confirm(
    db: Session, mfa_token: str, code: str, ip: str | None, ua: str | None
) -> tuple[list[str], h.TokenPair]:
    """Mandatory enrolment during sign-in: confirm the authenticator, then sign in with 2FA verified."""
    user = user_from_mfa_token(db, mfa_token, "mfa_enroll")
    codes = totp_confirm(db, user, code, ip)
    return codes, h.create_session(db, user, method="password", mfa_verified=True, ip=ip, ua=ua)


def mfa_status(db: Session, p: Principal) -> dict[str, Any]:
    kinds = {f.kind for f in confirmed_factors(db, p.id)}
    remaining = db.scalar(
        select(func.count())
        .select_from(RecoveryCode)
        .where(RecoveryCode.user_id == p.id, RecoveryCode.used_at.is_(None))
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
        h.record(
            db,
            "auth.refresh_reuse_detected",
            category="security",
            actor_id=session.user_id,
            institution_id=user.institution_id if user else None,
            target_type="session",
            target_id=session.id,
            ip=ip,
            summary="Refresh token reuse detected; session revoked",
        )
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
        {
            "id": s.id,
            "created_at": s.created_at,
            "last_seen_at": s.last_seen_at,
            "ip": s.ip,
            "user_agent": s.user_agent,
            "auth_method": s.auth_method,
            "mfa_verified": s.mfa_verified,
            "current": s.id == p.session_id,
        }
        for s in rows
    ]


def revoke_own_session(db: Session, p: Principal, session_id: uuid.UUID) -> None:
    session = db.get(AuthSession, session_id)
    if session is None or session.user_id != p.id:
        raise NotFound()
    h.revoke_session(session, "user_revoked")
    h.audit(
        db, p, "auth.session_revoked", "security", "Session signed out", target_type="session", target_id=session_id
    )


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
    token = PasswordResetToken(
        user_id=user.id, token_hash=token_digest(raw), expires_at=now + timedelta(minutes=s.password_reset_minutes)
    )
    db.add(token)
    db.flush()
    link = f"{s.public_app_url}/reset-password#token={raw}"
    h.send_transactional_email(
        db, user, "password_reset", {"link": link, "minutes": s.password_reset_minutes}, key=f"reset:{token.id}"
    )
    h.record(
        db,
        "auth.password_reset_requested",
        category="security",
        actor_id=user.id,
        institution_id=user.institution_id,
        ip=ip,
        summary="Password reset requested",
    )


def confirm_password_reset(db: Session, raw: str, new_password: str, ip: str | None) -> None:
    now = utcnow()
    token = db.scalar(
        select(PasswordResetToken).where(PasswordResetToken.token_hash == token_digest(raw)).with_for_update()
    )
    if token is None or token.used_at is not None or token.expires_at <= now:
        raise AppError(
            "This reset link is invalid or has expired. Request a new one.", code="RESET_LINK_INVALID", status_code=400
        )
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
    h.record(
        db,
        "auth.password_reset_completed",
        category="security",
        actor_id=user.id,
        institution_id=user.institution_id,
        ip=ip,
        summary="Password reset; all sessions signed out",
    )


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
    if (
        token is None
        or user is None
        or token.used_at is not None
        or token.expires_at <= now
        or user.email != token.email
    ):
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
    h.record(
        db,
        "auth.email_verified",
        category="security",
        actor_id=user.id,
        institution_id=user.institution_id,
        ip=ip,
        summary="Email address confirmed",
    )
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
    h.record(
        db,
        "security.demo_sign_in",
        category="security",
        actor_id=user.id,
        institution_id=user.institution_id,
        ip=ip,
        summary=f"Demo sign-in as {role}",
    )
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


# --- Passkeys (WebAuthn) ------------------------------------------------------------------------
# A passkey with user verification (biometric or device PIN) is phishing-resistant and already two factors, so a
# passkey sign-in skips the TOTP step and the session counts as 2FA-verified. Only public keys are stored.

_TRANSPORTS = {t.value for t in AuthenticatorTransport}


def _passkey_row(c: PasskeyCredential) -> dict[str, Any]:
    return {
        "id": c.id,
        "name": c.name,
        "created_at": c.created_at,
        "last_used_at": c.last_used_at,
        "backed_up": c.backed_up,
        "transports": list(c.transports or []),
    }


def _options_out(challenge_id: uuid.UUID, options: Any) -> dict[str, Any]:
    return {"challenge_id": challenge_id, "options": json.loads(options_to_json(options))}


def passkeys(db: Session, p: Principal) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(PasskeyCredential).where(PasskeyCredential.user_id == p.id).order_by(PasskeyCredential.created_at)
    )
    return [_passkey_row(c) for c in rows]


def passkey_register_options(db: Session, p: Principal, password: str | None) -> dict[str, Any]:
    """Start adding a passkey. Adding a way to sign in needs fresh proof: the password, or (for accounts without
    one, e.g. created through Google) a sign-in within the last few minutes."""
    user = p.user
    if user.password_hash:
        if not password or not verify_password(password, user.password_hash):
            raise AppError("Your current password is incorrect.", code="INVALID_CREDENTIALS", status_code=400)
    else:
        session = db.get(AuthSession, p.session_id) if p.session_id else None
        if session is None or utcnow() - session.created_at > timedelta(minutes=PASSKEY_REAUTH_MINUTES):
            message = "Sign out and sign in again, then add the passkey within a few minutes."
            raise AppError(message, code="REAUTH_REQUIRED", status_code=403)
    existing = list(db.scalars(select(PasskeyCredential).where(PasskeyCredential.user_id == user.id)))
    if len(existing) >= PASSKEY_MAX_PER_USER:
        raise Conflict(
            f"You can have up to {PASSKEY_MAX_PER_USER} passkeys. Remove one first.", code="TOO_MANY_PASSKEYS"
        )
    rp_id, _ = h.webauthn_relying_party()
    challenge = h.new_webauthn_challenge(db, "register", user.id)
    options = generate_registration_options(
        rp_id=rp_id,
        rp_name=get_settings().webauthn_rp_name,
        user_name=user.email,
        user_id=user.id.bytes,
        user_display_name=user.full_name,
        challenge=challenge.challenge,
        timeout=WEBAUTHN_TIMEOUT_MS,
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.REQUIRED, user_verification=UserVerificationRequirement.REQUIRED
        ),
        exclude_credentials=[PublicKeyCredentialDescriptor(id=c.credential_id) for c in existing],
    )
    return _options_out(challenge.id, options)


def passkey_register(
    db: Session, p: Principal, challenge_id: uuid.UUID, credential: dict[str, Any], name: str
) -> dict[str, Any]:
    """Finish adding a passkey: verify the authenticator's answer to our challenge, store the public key."""
    challenge = h.take_webauthn_challenge(db, challenge_id, "register", p.id)
    if challenge is None:
        h.commit_then_raise(
            db, AppError("This passkey setup expired. Start again.", code="PASSKEY_EXPIRED", status_code=400)
        )
    rp_id, origins = h.webauthn_relying_party()
    try:
        verified = verify_registration_response(
            credential=credential,
            expected_challenge=challenge.challenge,
            expected_rp_id=rp_id,
            expected_origin=origins,
            require_user_verification=True,
        )
    except (WebAuthnException, ValueError, KeyError, TypeError) as exc:
        h.log.info("passkey_registration_rejected", extra={"reason": type(exc).__name__})
        h.commit_then_raise(
            db, ValidationFailed("Your device's answer couldn't be verified. Try again.", code="PASSKEY_INVALID")
        )
    if db.scalar(select(PasskeyCredential.id).where(PasskeyCredential.credential_id == verified.credential_id)):
        raise Conflict("This passkey is already registered.", code="PASSKEY_EXISTS")
    transports = (credential.get("response") or {}).get("transports") or []
    row = PasskeyCredential(
        user_id=p.id,
        credential_id=verified.credential_id,
        public_key=verified.credential_public_key,
        sign_count=verified.sign_count,
        transports=[t for t in transports if t in _TRANSPORTS][:6],
        name=" ".join(name.split())[:80] or "Passkey",
        backed_up=verified.credential_backed_up,
    )
    db.add(row)
    db.flush()
    h.audit(
        db, p, "auth.passkey_added", "security", f"Passkey '{row.name}' added", target_type="passkey", target_id=row.id
    )
    h.send_transactional_email(
        db,
        p.user,
        "passkey_added",
        {"name": row.name, "app": get_settings().webauthn_rp_name},
        key=f"passkey-added:{row.id}",
    )
    return _passkey_row(row)


def delete_passkey(db: Session, p: Principal, passkey_id: uuid.UUID) -> None:
    row = db.get(PasskeyCredential, passkey_id)
    if row is None or row.user_id != p.id:
        raise NotFound()
    h.audit(
        db,
        p,
        "auth.passkey_removed",
        "security",
        f"Passkey '{row.name}' removed",
        target_type="passkey",
        target_id=row.id,
    )
    db.delete(row)


def passkey_login_options(db: Session) -> dict[str, Any]:
    """Usernameless sign-in: the browser offers the passkeys it holds for this site."""
    rp_id, _ = h.webauthn_relying_party()
    challenge = h.new_webauthn_challenge(db, "login", None)
    options = generate_authentication_options(
        rp_id=rp_id,
        challenge=challenge.challenge,
        timeout=WEBAUTHN_TIMEOUT_MS,
        user_verification=UserVerificationRequirement.REQUIRED,
    )
    return _options_out(challenge.id, options)


def passkey_login(
    db: Session, challenge_id: uuid.UUID, credential: dict[str, Any], ip: str | None, ua: str | None
) -> h.LoginOutcome:
    """Sign in with a passkey. Every failure gets the same answer and counts towards the per-IP throttle."""
    now = utcnow()
    keys = [("passkey-ip:" + (ip or "unknown"), 30)]
    h.check_throttle(db, keys, now)
    challenge = h.take_webauthn_challenge(db, challenge_id, "login", None)
    row, user = None, None
    try:
        raw_id = base64url_to_bytes(str(credential.get("rawId") or credential.get("id") or ""))
        row = db.scalar(select(PasskeyCredential).where(PasskeyCredential.credential_id == raw_id).with_for_update())
        user = db.get(User, row.user_id) if row else None
        handle = (credential.get("response") or {}).get("userHandle")
        if challenge is None or row is None or user is None:
            raise ValueError("unknown challenge or credential")
        if handle and base64url_to_bytes(str(handle)) != user.id.bytes:
            raise ValueError("user handle mismatch")
        rp_id, origins = h.webauthn_relying_party()
        verified = verify_authentication_response(
            credential=credential,
            expected_challenge=challenge.challenge,
            expected_rp_id=rp_id,
            expected_origin=origins,
            credential_public_key=row.public_key,
            credential_current_sign_count=row.sign_count,
            require_user_verification=True,
        )
    except (WebAuthnException, ValueError, KeyError, TypeError) as exc:
        h.register_failure(db, keys, now)
        h.record(
            db,
            "auth.passkey_failed",
            category="security",
            actor_id=user.id if user else None,
            institution_id=user.institution_id if user else None,
            ip=ip,
            summary=f"Passkey sign-in failed ({type(exc).__name__})",
        )
        h.commit_then_raise(db, h.passkey_failed())
    if user.status != "active":
        h.commit_then_raise(db, h.passkey_failed())
    if get_settings().require_email_verification and user.email_verified_at is None:
        message = "Confirm your email address first. We can send you a new confirmation link."
        h.commit_then_raise(db, AppError(message, code="EMAIL_NOT_VERIFIED", status_code=403))
    h.clear_throttle(db, keys)
    row.sign_count, row.last_used_at, row.backed_up = verified.new_sign_count, now, verified.credential_backed_up
    return h.LoginOutcome(tokens=h.create_session(db, user, method="passkey", mfa_verified=True, ip=ip, ua=ua))


# ============================================================
# FEATURE 02: ROLE-BASED ACCESS CONTROL
# ============================================================


def list_users(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require("user.manage")
    users = list(
        db.scalars(select(User).where(User.institution_id == p.institution_id).order_by(User.full_name).limit(2000))
    )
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
    h.audit(
        db,
        p,
        f"access.user_{status}",
        "access",
        f"Account {status}",
        target_type="user",
        target_id=user.id,
        meta={"reason": reason},
    )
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
        "role": role_key,
        "roleName": ROLE_LABELS[role_key],
        "permissions": ui_flags_for_caps(caps),
        "keys": list(UI_PERMISSIONS),
        "capabilities": sorted(caps),
        "overrides": overrides,
    }


def role_permission_rows(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require("role.manage")
    overrides = role_overrides(db, p.institution_id)
    return [
        {
            "role": key,
            "roleName": ROLE_LABELS[key],
            "permissions": ui_flags_for_caps(apply_overrides(set(caps), overrides.get(key))),
        }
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
        h.audit(
            db,
            p,
            "access.role_permissions_changed",
            "access",
            f"Changed {ROLE_LABELS[role_key]} permissions",
            target_type="role",
            target_id=role_key,
            meta={"added": sorted(added), "removed": sorted(removed), "previous_overrides": previous},
        )
        db.flush()
    return role_permissions(db, p, role_key)


def reset_role_permissions(db: Session, p: Principal, role_key: str) -> dict[str, Any]:
    _system_role_key(p, role_key)
    row = db.get(PermissionOverride, (p.institution_id, role_key))
    if row is not None:
        ensure_no_escalation(p, {c for c, on in row.overrides.items() if not on}, role_key)
        h.audit(
            db,
            p,
            "access.role_permissions_reset",
            "access",
            f"Reset {ROLE_LABELS[role_key]} permissions",
            target_type="role",
            target_id=role_key,
            meta={"previous_overrides": dict(row.overrides)},
        )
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
        {
            "userId": str(u.id),
            "name": u.full_name,
            "email": u.email,
            "role": r.key,
            "status": u.status,
            "mfa": u.id in with_mfa,
            "lastLoginAt": iso(u.last_login_at),
            "grantedAt": iso(grant.created_at),
            "isYou": u.id == p.id,
        }
        for grant, u, r in grants
    ]
    routine = ("auth.login", "auth.refresh", "auth.logout", "security.demo_sign_in")
    events = [
        e
        for e in db.scalars(
            select(AuditEvent)
            .where(
                AuditEvent.institution_id == p.institution_id,
                AuditEvent.at >= utcnow() - timedelta(days=7),
                AuditEvent.category.in_(("access", "config", "security")),
            )
            .order_by(AuditEvent.at.desc())
            .limit(500)
        )
        if not e.action.startswith(routine)
    ]
    names = dict(
        db.execute(select(User.id, User.full_name).where(User.id.in_({e.actor_id for e in events}))).tuples().all()
    )
    return {
        "kpis": {
            "superadmins": sum(1 for a in admins if a["role"] == "superadmin"),
            "admins": sum(1 for a in admins if a["role"] == "admin"),
            "withoutMfa": sum(1 for a in admins if not a["mfa"] and a["status"] == "active"),
            "privilegedChanges7d": len(events),
        },
        "administrators": admins,
        "recentChanges": [
            {
                "id": str(e.id),
                "at": iso(e.at),
                "action": e.action,
                "category": e.category,
                "summary": e.summary,
                "actor": names.get(e.actor_id, "System") if e.actor_id else "System",
            }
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
    """Return the signed-in user, permission flags and sidebar."""

    now = utcnow()

    if (
        p.user.last_active_at is None
        or now - p.user.last_active_at > timedelta(minutes=5)
    ):
        p.user.last_active_at = now

    user = h.users_public(db, [p.user], p)[0]
    user["phone"] = p.user.phone

    return {
        "user": user,
        "permissions": ui_flags(p),
        "nav": nav_for(p),
    }

def update_profile(
    db: Session,
    p: Principal,
    changes: dict[str, Any],
) -> dict[str, Any]:

    for key, value in changes.items():
        setattr(p.user, key, value)

    if "full_name" in changes:
        p.user.avatar_initials = ""

    db.flush()

    user = h.users_public(db, [p.user], p)[0]
    user["phone"] = p.user.phone

    return user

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
            {
                "id": i.id,
                "name": i.name,
                "students_open": bool(get_setting(db, i.id, "signup.students_open")),
                "guardians_open": bool(get_setting(db, i.id, "signup.guardians_open")),
                "email_domains": list(get_setting(db, i.id, "signup.allowed_email_domains")),
            }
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
        h.send_transactional_email(
            db, existing, "signup_existing_account", ctx, key=f"signup-existing:{existing.id}:{now:%Y%m%d%H}"
        )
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
    h.record(
        db,
        "access.self_signup",
        category="access",
        actor_id=user.id,
        institution_id=institution,
        target_type="user",
        target_id=user.id,
        ip=ip,
        summary=f"Self sign-up ({account_type})",
        meta={
            "account_type": account_type,
            "registration_key_id": str(key_row.id) if key_row else None,
            "sso_provider": sso[0] if sso else None,
        },
    )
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
        raise PermissionDenied(
            "This student signup key is not valid for the selected institution.", code="SIGNUP_CLOSED"
        )
    domains = [d.lower().lstrip("@") for d in get_setting(db, key_institution, "signup.allowed_email_domains")]
    if domains and email.rsplit("@", 1)[-1] not in domains:
        message = "Use your institution email address (" + ", ".join("@" + d for d in domains) + ")."
        raise ValidationFailed(message, code="EMAIL_DOMAIN_NOT_ALLOWED")


def _grant_self_service_role(
    db: Session, user: User, account_type: str, key_row: RegistrationKey | None, now: Any
) -> None:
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
    db: Session,
    *,
    signup_token: str,
    account_type: str,
    full_name: str,
    timezone: str,
    institution_id: uuid.UUID | None,
    registration_key: str | None,
    role_key: str | None,
    guardian_code: str | None,
    ip: str | None,
    ua: str | None,
) -> h.LoginOutcome:
    """Finish signing up with a provider identity; the email comes from the provider, not the form."""
    claims = decode_jwt(signup_token, "sso_signup")
    if claims is None or not claims.get("email") or not claims.get("sid") or not claims.get("prv"):
        message = "That sign-up link has expired. Start again with Google or Apple."
        raise AppError(message, code="SSO_SIGNUP_EXPIRED", status_code=400)
    provider = str(claims["prv"])
    user = signup(
        db,
        account_type=account_type,
        full_name=full_name,
        email=str(claims["email"]),
        password=None,
        timezone=timezone,
        institution_id=institution_id,
        registration_key=registration_key,
        role_key=role_key,
        guardian_code=guardian_code,
        ip=ip,
        sso=(provider, str(claims["sid"])),
    )
    assert user is not None  # the SSO path creates the user or raises
    return _second_factor_or_session(db, user, f"sso:{provider}", ip, ua)


def _key_out(k: RegistrationKey, names: dict[uuid.UUID, str], raw: str | None = None) -> dict[str, Any]:
    now = utcnow()
    status = "revoked" if k.revoked_at or k.expires_at <= now else "used" if k.uses >= k.max_uses else "unused"
    return {
        "id": str(k.id),
        "key": raw or f"••••{k.key_hint}",
        "role": k.role_key,
        "note": k.label,
        "createdAt": iso(k.created_at),
        "expiresAt": iso(k.expires_at),
        "status": status,
        "uses": k.uses,
        "maxUses": k.max_uses,
        "createdBy": names.get(k.created_by) if k.created_by else None,
        "shownOnce": raw is not None,
    }


def registration_keys(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require("user.manage")
    keys = list(
        db.scalars(
            select(RegistrationKey)
            .where(RegistrationKey.institution_id == p.institution_id)
            .order_by(RegistrationKey.created_at.desc())
        )
    )
    names = dict(
        db.execute(select(User.id, User.full_name).where(User.id.in_({k.created_by for k in keys}))).tuples().all()
    )
    return [_key_out(k, names) for k in keys]


def create_registration_key(
    db: Session, p: Principal, role_key: str, note: str, max_uses: int, days: int
) -> dict[str, Any]:
    """An institution-wide signup key for one role. The raw key is shown once and never stored."""
    p.require("user.manage")
    if role_key not in SIGNUP_KEY_ROLES:
        raise ValidationFailed("That role cannot be used for self-signup.", code="ROLE_NOT_ALLOWED")
    role = h.get_role(db, p.institution_id, role_key)
    ensure_no_escalation(p, {c.capability for c in role.capabilities}, role.key)
    raw = ROLE_KEY_PREFIX.get(role_key, "KEY") + "-" + human_code(6)
    key = RegistrationKey(
        institution_id=p.institution_id,
        role_key=role.key,
        scope_type="institution",
        scope_id=None,
        label=note.strip()[:120] or f"{ROLE_LABELS.get(role_key, role_key)} sign-up",
        key_hash=token_digest("regkey:" + normalize_code_text(raw)),
        key_hint=raw[-4:],
        max_uses=max_uses,
        expires_at=utcnow() + timedelta(days=days),
        created_by=p.id,
    )
    db.add(key)
    db.flush()
    h.audit(
        db,
        p,
        "access.registration_key_issued",
        "access",
        f"Registration key issued for {role.key}",
        target_type="registration_key",
        target_id=key.id,
        meta={"role": role.key, "max_uses": max_uses, "days": days},
    )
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
        h.audit(
            db,
            p,
            "access.registration_key_revoked",
            "access",
            "Registration key revoked",
            target_type="registration_key",
            target_id=key.id,
        )
    names = dict(db.execute(select(User.id, User.full_name).where(User.id == key.created_by)).tuples().all())
    return _key_out(key, names)


def delete_registration_key(db: Session, p: Principal, key_id: uuid.UUID) -> dict[str, Any]:
    key = _own_key(db, p, key_id)
    if _key_out(key, {})["status"] == "unused":
        raise Conflict("Revoke the key before deleting it.", code="KEY_ACTIVE")
    h.audit(
        db,
        p,
        "access.registration_key_deleted",
        "access",
        f"Deleted key ••••{key.key_hint}",
        target_type="registration_key",
        target_id=key.id,
    )
    db.delete(key)
    return {"deleted": True}


def _invite_out(invite: GuardianInvite, student: User, raw: str | None = None) -> dict[str, Any]:
    status = (
        "revoked"
        if invite.revoked_at
        else "accepted"
        if invite.used_at
        else "expired"
        if invite.expires_at <= utcnow()
        else "sent"
    )
    return {
        "id": str(invite.id),
        "guardianEmail": invite.guardian_email,
        "studentName": student.full_name,
        "relation": invite.relation,
        "code": raw or f"••••{invite.code_hint}",
        "status": status,
        "invitedAt": iso(invite.created_at),
        "expiresAt": iso(invite.expires_at),
        "permittedFields": list(invite.permitted_fields),
        "shownOnce": raw is not None,
    }


def family_invites(db: Session, p: Principal) -> list[dict[str, Any]]:
    if "student" not in p.role_keys:
        return []
    rows = db.scalars(
        select(GuardianInvite).where(GuardianInvite.student_id == p.id).order_by(GuardianInvite.created_at.desc())
    )
    return [_invite_out(i, p.user) for i in rows]


def create_family_invite(
    db: Session, p: Principal, guardian_email: str, relation: str, fields: list[str] | None
) -> dict[str, Any]:
    """A student creates a single-use code for a parent or guardian (shown once)."""
    if "student" not in p.role_keys:
        raise PermissionDenied("Only students can invite a parent or guardian.")
    ceiling = set(get_setting(db, p.institution_id, "guardian.allowed_fields"))
    fields = fields or sorted(ceiling)
    if not set(fields) <= ceiling:
        message = "Choose what they may see from: " + ", ".join(sorted(ceiling)) + "."
        raise ValidationFailed(message, code="FIELD_NOT_PERMITTED")
    now = utcnow()
    open_count = (
        db.scalar(
            select(func.count())
            .select_from(GuardianInvite)
            .where(
                GuardianInvite.student_id == p.id,
                GuardianInvite.used_at.is_(None),
                GuardianInvite.revoked_at.is_(None),
                GuardianInvite.expires_at > now,
            )
        )
        or 0
    )
    if open_count >= MAX_OPEN_GUARDIAN_INVITES:
        message = f"You already have {MAX_OPEN_GUARDIAN_INVITES} unused codes. Revoke one first."
        raise Conflict(message, code="TOO_MANY_INVITES")
    raw = human_code(3)
    invite = GuardianInvite(
        student_id=p.id,
        code_hash=token_digest("guardian:" + normalize_code_text(raw)),
        code_hint=raw[-4:],
        guardian_email=normalize_email(guardian_email) if guardian_email.strip() else "",
        relation=relation.strip()[:40],
        permitted_fields=sorted(set(fields)),
        notify=True,
        expires_at=now + timedelta(days=GUARDIAN_INVITE_DAYS),
    )
    db.add(invite)
    db.flush()
    h.audit(
        db,
        p,
        "access.guardian_invite_created",
        "access",
        "Student created a guardian invite code",
        target_type="guardian_invite",
        target_id=invite.id,
        meta={"fields": invite.permitted_fields},
    )
    return _invite_out(invite, p.user, raw)


def revoke_family_invite(db: Session, p: Principal, invite_id: uuid.UUID) -> dict[str, Any]:
    invite = db.get(GuardianInvite, invite_id)
    if invite is None or invite.student_id != p.id:
        raise NotFound()
    if invite.used_at is None and invite.revoked_at is None:
        invite.revoked_at = utcnow()
    return _invite_out(invite, p.user)


# ============================================================
# FEATURE 04: COURSE AND SECTION MANAGEMENT
# ============================================================


def departments(db: Session, p: Principal) -> list[Department]:
    return list(
        db.scalars(select(Department).where(Department.institution_id == p.institution_id).order_by(Department.code))
    )


def cohorts(db: Session, p: Principal) -> list[Cohort]:
    return list(db.scalars(select(Cohort).where(Cohort.institution_id == p.institution_id).order_by(Cohort.code)))


def terms(db: Session, p: Principal) -> list[Term]:
    return list(
        db.scalars(select(Term).where(Term.institution_id == p.institution_id).order_by(Term.start_date.desc()))
    )


def _own_term(db: Session, p: Principal, term_id: uuid.UUID) -> Term:
    term = db.get(Term, term_id)
    if term is None or term.institution_id != p.institution_id:
        raise NotFound()
    return term


def create_term(db: Session, p: Principal, fields: dict[str, Any]) -> Term:
    p.require("term.manage")
    if db.scalar(select(Term.id).where(Term.institution_id == p.institution_id, Term.code == fields["code"])):
        raise Conflict("A term with this code already exists.", code="TERM_EXISTS")
    term = Term(institution_id=p.institution_id, **fields)
    db.add(term)
    db.flush()
    h.audit(
        db, p, "academic.term_created", "academic", f"Term {term.code} created", target_type="term", target_id=term.id
    )
    return term


def update_term(db: Session, p: Principal, term_id: uuid.UUID, changes: dict[str, Any]) -> Term:
    p.require("term.manage")
    term = _own_term(db, p, term_id)
    if term.status == "archived":
        raise Conflict("This term is archived and read-only.", code="TERM_ARCHIVED")
    if changes.get("end_date", term.end_date) <= changes.get("start_date", term.start_date):
        raise ValidationFailed("The end date must be after the start date.")
    before = {k: str(getattr(term, k)) for k in changes}
    for key, value in changes.items():
        setattr(term, key, value)
    h.audit(
        db,
        p,
        "academic.term_updated",
        "academic",
        f"Term {term.code} updated",
        target_type="term",
        target_id=term.id,
        meta={"before": before, "after": {k: str(v) for k, v in changes.items()}},
    )
    return term


def archive_term(db: Session, p: Principal, term_id: uuid.UUID) -> Term:
    """Archiving makes the term and its courses read-only."""
    p.require("term.archive")
    term = _own_term(db, p, term_id)
    if term.status == "archived":
        raise Conflict("This term is already archived.")
    term.status = "archived"
    count = db.execute(update(Course).where(Course.term_id == term.id).values(status="archived")).rowcount  # type: ignore[attr-defined]
    h.audit(
        db,
        p,
        "academic.term_archived",
        "academic",
        f"Term {term.code} archived ({count} courses)",
        target_type="term",
        target_id=term.id,
    )
    return term


def create_holiday(db: Session, p: Principal, day: date, name: str) -> Holiday:
    p.require("term.manage")
    if db.scalar(select(Holiday.id).where(Holiday.institution_id == p.institution_id, Holiday.day == day)):
        raise Conflict("There's already a holiday on that day.", code="HOLIDAY_EXISTS")
    holiday = Holiday(institution_id=p.institution_id, day=day, name=name)
    db.add(holiday)
    db.flush()
    h.audit(
        db,
        p,
        "config.holiday_added",
        "config",
        f"Holiday {day.isoformat()} ({name}) added",
        target_type="holiday",
        target_id=holiday.id,
    )
    return holiday


def delete_holiday(db: Session, p: Principal, holiday_id: uuid.UUID) -> None:
    p.require("term.manage")
    holiday = db.get(Holiday, holiday_id)
    if holiday is None or holiday.institution_id != p.institution_id:
        raise NotFound()
    h.audit(
        db,
        p,
        "config.holiday_removed",
        "config",
        f"Holiday {holiday.day.isoformat()} ({holiday.name}) removed",
        target_type="holiday",
        target_id=holiday.id,
    )
    db.delete(holiday)


def terms_overview(db: Session, p: Principal) -> dict[str, Any]:
    """Terms and holidays screen (registrar, administrators)."""
    if not (p.has("term.manage") or p.has("exam.read")):
        raise PermissionDenied()
    current = current_term(db, p.institution_id)
    today = utcnow().date()

    def status(t: Term) -> str:
        if t.status == "archived":
            return "archived"
        return "current" if t.start_date <= today <= t.end_date else "upcoming" if t.start_date > today else "past"

    holidays = db.scalars(select(Holiday).where(Holiday.institution_id == p.institution_id).order_by(Holiday.day))
    return {
        "currentTerm": current.name if current else "",
        "terms": [
            {
                "id": str(t.id),
                "code": t.code,
                "name": t.name,
                "start": t.start_date.isoformat(),
                "end": t.end_date.isoformat(),
                "weeks": round((t.end_date - t.start_date).days / 7),
                "status": status(t),
            }
            for t in terms(db, p)
        ],
        "holidays": [
            {"id": str(x.id), "name": x.name, "start": x.day.isoformat(), "end": x.day.isoformat(), "days": 1}
            for x in holidays
        ],
    }


def semester(db: Session, p: Principal) -> dict[str, Any]:
    term = current_term(db, p.institution_id)
    if term is None:
        return {"current": "No current term", "academicYear": "", "weeksElapsed": 0, "weeksTotal": 0}
    total = max(1, round((term.end_date - term.start_date).days / 7))
    elapsed = (utcnow().date() - term.start_date).days // 7 + 1
    return {
        "current": term.name,
        "academicYear": f"{term.start_date.year} / {term.start_date.year + 1}",
        "weeksElapsed": max(0, min(total, elapsed)),
        "weeksTotal": total,
        "startDate": term.start_date.isoformat(),
        "endDate": term.end_date.isoformat(),
    }


def managed_courses(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Courses the caller manages (every section) or reads as staff (those sections only)."""
    readable = set(db.scalars(section_ids_stmt(p, "course.read")))
    courses = db.scalars(
        select(Course)
        .where(Course.institution_id == p.institution_id, Course.status == "active")
        .options(selectinload(Course.sections), selectinload(Course.term))
        .order_by(Course.code)
        .limit(1000)
    )
    out = []
    for course in courses:
        manages = can_on_department(p, "course.manage", course.department_id)
        sections = sorted((s for s in course.sections if manages or s.id in readable), key=lambda s: s.code)
        if manages or sections:
            out.append(_course_record(course, [h.section_record(s, p) for s in sections]))
    return out


def _course_record(course: Course, sections: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "id": course.id,
        "code": course.code,
        "title": course.title,
        "credits": float(course.credits),
        "department_id": course.department_id,
        "term_id": course.term_id,
        "status": course.status,
        "sections": sections,
    }


def create_course(db: Session, p: Principal, fields: dict[str, Any]) -> dict[str, Any]:
    department = db.get(Department, fields["department_id"])
    term = db.get(Term, fields["term_id"])
    if (
    department is None
    or term is None
    or department.institution_id != p.institution_id
    or term.institution_id != p.institution_id
    ):
        raise NotFound()
    if not can_on_department(p, "course.manage", department.id):
        raise PermissionDenied()
    if term.status == "archived":
        raise ValidationFailed("You can't add courses to an archived term.")
    if db.scalar(select(Course.id).where(Course.term_id == term.id, Course.code == fields["code"])):
        raise Conflict("This term already has a course with that code.", code="COURSE_EXISTS")
    course = Course(institution_id=p.institution_id, **fields)
    db.add(course)
    db.flush()
    h.audit(
        db,
        p,
        "academic.course_created",
        "academic",
        f"Course {course.code} created",
        target_type="course",
        target_id=course.id,
    )
    return _course_record(course, [])


def create_section(
    db: Session,
    p: Principal,
    course_id: uuid.UUID,
    code: str,
    cohort_id: uuid.UUID | None,
    schedule: list[dict[str, Any]],
) -> dict[str, Any]:
    course = db.get(Course, course_id)
    if course is None or course.institution_id != p.institution_id:
        raise NotFound()
    if not can_on_department(p, "course.manage", course.department_id):
        raise PermissionDenied()
    if course.term.status == "archived":
        raise Conflict(
        "This term is archived and read-only.",
        code="TERM_ARCHIVED"
    )

    if cohort_id is not None:
        cohort = db.get(Cohort, cohort_id)

        if cohort is None or cohort.institution_id != p.institution_id:
            raise NotFound()
    
    if db.scalar(select(Section.id).where(Section.course_id == course.id, Section.code == code)):
        raise Conflict("This course already has a section with that code.", code="SECTION_EXISTS")
    section = Section(course_id=course.id, code=code, cohort_id=cohort_id, schedule=schedule)
    db.add(section)
    db.flush()
    h.audit(
        db,
        p,
        "academic.section_created",
        "academic",
        f"Section {course.code}-{code} created",
        target_type="section",
        target_id=section.id,
    )
    return h.section_record(section, p)


def section_roster(db: Session, p: Principal, section_id: uuid.UUID) -> list[dict[str, Any]]:
    """Student-level roster: teaching staff (submission.read) or enrollment managers only."""
    ctx = section_ctx(db, section_id)
    if ctx.institution_id != p.institution_id or not (
        can_on_section(p, "submission.read", ctx) or can_on_section(p, "enrollment.manage", ctx)
    ):
        raise PermissionDenied()
    rows = db.execute(
        select(Enrollment, User)
        .join(User, User.id == Enrollment.student_id)
        .where(Enrollment.section_id == section_id)
        .order_by(User.full_name)
    )
    return [{"student_id": u.id, "full_name": u.full_name, "email": u.email, "status": e.status} for e, u in rows]


def _managed_section(db: Session, p: Principal, section_id: uuid.UUID, cap: str = "enrollment.manage") -> Section:
    require_section(db, p, cap, section_id)
    section = db.get(Section, section_id)
    assert section is not None
    ensure_writable(db, section)
    return section


def _student_by_email(db: Session, p: Principal, email: str) -> User:
    user = user_by_email(db, email)
    if user is None or user.institution_id != p.institution_id:
        raise NotFound("No account in your institution uses that email.")
    if not h.is_student(db, user.id):
        raise ValidationFailed("Only accounts with the Student role can be enrolled.", code="NOT_A_STUDENT")
    return user


def _enroll(db: Session, p: Principal, section: Section, student: User, source: str) -> Enrollment:
    enrollment = db.scalar(
        select(Enrollment).where(Enrollment.section_id == section.id, Enrollment.student_id == student.id)
    )
    if enrollment is None:
        enrollment = Enrollment(section_id=section.id, student_id=student.id, source=source)
        db.add(enrollment)
    elif enrollment.status == "active":
        raise Conflict("This student is already enrolled.", code="ALREADY_ENROLLED")
    enrollment.status = "active"
    db.flush()
    h.audit(
        db,
        p,
        "academic.enrolled",
        "academic",
        "Student enrolled",
        target_type="section",
        target_id=section.id,
        meta={"student_id": str(student.id), "source": source},
    )
    return enrollment


def enroll_by_email(db: Session, p: Principal, section_id: uuid.UUID, email: str) -> dict[str, Any]:
    section = _managed_section(db, p, section_id)
    enrollment = _enroll(db, p, section, _student_by_email(db, p, email), "staff")
    return {"id": str(enrollment.id), "status": enrollment.status}


def drop_student(db: Session, p: Principal, section_id: uuid.UUID, student_id: uuid.UUID) -> None:
    section = _managed_section(db, p, section_id)
    enrollment = db.scalar(
        select(Enrollment).where(
            Enrollment.section_id == section.id, Enrollment.student_id == student_id, Enrollment.status == "active"
        )
    )
    if enrollment is None:
        raise NotFound("This student isn't enrolled in the section.")
    enrollment.status = "dropped"
    h.audit(
        db,
        p,
        "academic.dropped",
        "academic",
        "Student dropped",
        target_type="section",
        target_id=section.id,
        meta={"student_id": str(student_id)},
    )


def import_roster(db: Session, p: Principal, section_id: uuid.UUID, content: bytes, dry_run: bool) -> dict[str, Any]:
    """All-or-nothing CSV import (an `email` column): every row is validated first; if any row fails nothing is
    written and the row-level report is returned."""
    section = _managed_section(db, p, section_id)
    try:
        reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig")))
    except UnicodeDecodeError as exc:
        raise ValidationFailed("Save the file as UTF-8 CSV and upload it again.", code="CSV_ENCODING") from exc
    if "email" not in [(f or "").strip().lower() for f in (reader.fieldnames or [])]:
        raise ValidationFailed("The file needs an 'email' column header.", code="CSV_MISSING_COLUMN")
    rows = list(reader)
    if len(rows) > MAX_IMPORT_ROWS:
        raise ValidationFailed(f"Import at most {MAX_IMPORT_ROWS} rows per file.", code="CSV_TOO_LARGE")
    emails: list[tuple[int, str]] = []
    errors: list[dict[str, Any]] = []
    seen: set[str] = set()
    for line, raw in enumerate(rows, start=2):  # row 1 is the header
        value = next((v or "" for k, v in raw.items() if (k or "").strip().lower() == "email"), "").strip()
        try:
            email = validate_email(value, check_deliverability=False).normalized.lower()
        except EmailNotValidError:
            errors.append(
                {
                    "row": line,
                    "value": value[:100],
                    "error": "Email is empty." if not value else "Not a valid email address.",
                }
            )
            continue
        if email in seen:
            errors.append({"row": line, "value": email, "error": "Duplicate of an earlier row."})
            continue
        seen.add(email)
        emails.append((line, email))
    users = {
        u.email: u
        for u in db.scalars(select(User).where(User.email.in_(list(seen)), User.institution_id == p.institution_id))
    }
    students = {uid for uid, keys in role_keys_by_user(db, [u.id for u in users.values()]).items() if "student" in keys}
    current = {e.student_id: e for e in db.scalars(select(Enrollment).where(Enrollment.section_id == section.id))}
    to_enroll, already = [], 0
    for line, email in emails:
        user = users.get(email)
        if user is None:
            errors.append({"row": line, "value": email, "error": "No account with this email."})
        elif user.id not in students:
            errors.append({"row": line, "value": email, "error": "This account isn't a student."})
        elif user.id in current and current[user.id].status == "active":
            already += 1
        else:
            to_enroll.append(user.id)
    applied = not errors and not dry_run
    if applied:
        for student_id in to_enroll:
            if student_id in current:
                current[student_id].status, current[student_id].source = "active", "csv"
            else:
                db.add(Enrollment(section_id=section.id, student_id=student_id, source="csv"))
        h.audit(
            db,
            p,
            "academic.roster_imported",
            "academic",
            f"CSV import: {len(to_enroll)} enrolled",
            target_type="section",
            target_id=section.id,
            meta={"rows": len(rows), "enrolled": len(to_enroll)},
        )
    return {
        "applied": applied,
        "total_rows": len(rows),
        "enrolled": len(to_enroll) if applied else 0,
        "already_enrolled": already,
        "errors": errors,
    }


def _staff_section(
    db: Session,
    p: Principal,
    section_id: uuid.UUID,
) -> tuple[Section, bool]:

    ctx = section_ctx(db, section_id)

    if ctx.institution_id != p.institution_id:
        raise NotFound()

    manages = can_on_section(p, "course.manage", ctx)

    if not (
        manages
        or can_on_section(p, "enrollment.manage", ctx)
    ):
        raise PermissionDenied()

    section = db.get(Section, section_id)

    assert section is not None

    ensure_writable(db, section)

    return section, manages
    
    ctx = section_ctx(db, section_id)
    if ctx.institution_id != p.institution_id:
        raise NotFound()
    manages = can_on_section(p, "course.manage", ctx)
    if not (manages or can_on_section(p, "enrollment.manage", ctx)):
        raise PermissionDenied()
    section = db.get(Section, section_id)
    assert section is not None
    return section, manages


def section_staff(db: Session, p: Principal, section_id: uuid.UUID) -> list[dict[str, Any]]:
    if not can_read_section(db, p, section_ctx(db, section_id), "course.read"):
        raise PermissionDenied()
    rows = db.execute(
        select(UserRole, User, Role)
        .join(User, User.id == UserRole.user_id)
        .join(Role, Role.id == UserRole.role_id)
        .where(UserRole.scope_type == "section", UserRole.scope_id == section_id)
    )
    return [
        {"user_id": u.id, "full_name": u.full_name, "role_key": r.key, "granted_capabilities": g.granted_capabilities}
        for g, u, r in rows
    ]


def set_section_staff(
    db: Session, p: Principal, section_id: uuid.UUID, email: str, role_key: str, granted: list[str] | None
) -> dict[str, Any]:
    """Assign an instructor (course managers only) or a TA (optionally narrowed capabilities)."""
    section, manages = _staff_section(db, p, section_id)
    if role_key == "instructor" and not manages:
        raise PermissionDenied("Only administrators can assign instructors.")
    if (
        role_key == "teaching_assistant"
        and granted is not None
        and not set(granted) <= set(SYSTEM_ROLES["teaching_assistant"][2])
    ):
        raise ValidationFailed("Teaching assistants can only receive TA capabilities.")
    user = user_by_email(db, email)
    if user is None or user.institution_id != p.institution_id:
        raise NotFound("No account in your institution uses that email.")
    if user.id == p.id:
        raise PermissionDenied("You can't change your own access.")
    role = h.get_role(db, p.institution_id, role_key)
    grant = db.scalar(
        select(UserRole).where(
            UserRole.user_id == user.id,
            UserRole.role_id == role.id,
            UserRole.scope_type == "section",
            UserRole.scope_id == section.id,
        )
    )
    before = grant.granted_capabilities if grant else None
    if grant is None:
        grant = UserRole(user_id=user.id, role_id=role.id, scope_type="section", scope_id=section.id, created_by=p.id)
        db.add(grant)
    grant.granted_capabilities = granted if role_key == "teaching_assistant" else None
    db.flush()
    h.sync_teaching_assignment(db, grant, role_key, p.id)
    h.audit(
        db,
        p,
        "access.section_staff_set",
        "access",
        f"{role_key} assigned to section",
        target_type="user",
        target_id=user.id,
        meta={"section_id": str(section.id), "before": before, "after": grant.granted_capabilities},
    )
    return {
        "user_id": user.id,
        "full_name": user.full_name,
        "role_key": role_key,
        "granted_capabilities": grant.granted_capabilities,
    }


def remove_section_staff(db: Session, p: Principal, section_id: uuid.UUID, user_id: uuid.UUID, role_key: str) -> None:
    section, manages = _staff_section(db, p, section_id)
    if role_key == "instructor" and not manages:
        raise PermissionDenied("Only administrators can remove instructors.")
    if user_id == p.id:
        raise PermissionDenied("You can't change your own access.")
    role = h.get_role(db, p.institution_id, role_key)
    grant = db.scalar(
        select(UserRole).where(
            UserRole.user_id == user_id,
            UserRole.role_id == role.id,
            UserRole.scope_type == "section",
            UserRole.scope_id == section.id,
        )
    )
    if grant is None:
        raise NotFound()
    db.delete(grant)
    h.drop_teaching_assignment(db, user_id, role_key, section.id)
    h.audit(
        db,
        p,
        "access.section_staff_removed",
        "access",
        f"{role_key} removed from section",
        target_type="user",
        target_id=user_id,
        meta={"section_id": str(section.id)},
    )


def my_courses(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Course cards for every section the caller studies in or reads as staff."""
    return h.course_cards(db, p, h.readable_sections(db, p), utcnow())


def course_detail(db: Session, p: Principal, section_id: uuid.UUID) -> dict[str, Any]:
    return h.course_cards(db, p, [h.section_or_404(db, p, section_id)], utcnow())[0]


def course_catalog(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Every open section of the current terms, for students choosing courses."""
    if not h.is_student(db, p.id):
        raise PermissionDenied("Only students can browse the enrollment catalog.")
    sections = list(
        db.scalars(
            select(Section)
            .join(Course, Course.id == Section.course_id)
            .join(Term, Term.id == Course.term_id)
            .where(Course.institution_id == p.institution_id, Course.status == "active", Term.status == "active")
            .options(
                selectinload(Section.course).selectinload(Course.term),
                selectinload(Section.course).selectinload(Course.department),
            )
            .order_by(Course.code, Section.code)
        )
    )
    mine = set(db.scalars(enrolled_section_ids_stmt(p.id)))
    return [{**card, "enrolled": uuid.UUID(card["id"]) in mine} for card in h.course_cards(db, p, sections, utcnow())]


def self_enroll(db: Session, p: Principal, section_id: uuid.UUID) -> dict[str, Any]:
    if not h.is_student(db, p.id):
        raise PermissionDenied("Only students can enroll in courses.")
    section = db.get(Section, section_id)
    if section is None or section.course.institution_id != p.institution_id:
        raise NotFound("We couldn't find that course.")
    ensure_writable(db, section)
    enrollment = _enroll(db, p, section, p.user, "self")
    return {"id": str(enrollment.id), "sectionId": str(section.id), "status": enrollment.status}


def course_modules(db: Session, p: Principal, section_id: uuid.UUID) -> list[dict[str, Any]]:
    section = h.section_or_404(db, p, section_id)
    done = set(db.scalars(select(LessonProgress.lesson_id).where(LessonProgress.student_id == p.id)))
    modules = db.scalars(
        select(CourseModule)
        .where(CourseModule.course_id == section.course_id)
        .options(selectinload(CourseModule.lessons))
        .order_by(CourseModule.position)
    )
    out = []
    for module in modules:
        lessons = [
            {
                "id": str(x.id),
                "title": x.title,
                "duration": _lesson_duration(x.duration_minutes),
                "type": x.kind,
                "completed": x.id in done,
            }
            for x in module.lessons
        ]
        out.append(
            {
                "id": str(module.id),
                "title": module.title,
                "lessons": lessons,
                "completed": bool(lessons) and all(x["completed"] for x in lessons),
            }
        )
    return out


def _lesson_duration(minutes: int) -> str:
    return f"{minutes // 60}:{minutes % 60:02d}:00" if minutes >= 60 else f"{minutes}:00"


def complete_lesson(db: Session, p: Principal, lesson_id: uuid.UUID, done: bool) -> dict[str, Any]:
    lesson = db.get(CourseLesson, lesson_id)
    if lesson is None:
        raise NotFound()
    enrolled = db.scalar(
        select(Enrollment.id)
        .join(Section, Section.id == Enrollment.section_id)
        .where(
            Section.course_id == lesson.module.course_id, Enrollment.student_id == p.id, Enrollment.status == "active"
        )
    )
    if not (p.has_self("self.read") and enrolled):
        raise PermissionDenied()
    row = db.get(LessonProgress, (lesson_id, p.id))
    if done and row is None:
        db.add(LessonProgress(lesson_id=lesson_id, student_id=p.id))
    elif not done and row is not None:
        db.delete(row)
    return {"id": str(lesson_id), "completed": done}


# ============================================================
# FEATURE 05: ASSESSMENT AND DEADLINE CREATION
# ============================================================


def assessment_detail(db: Session, a: Assessment) -> dict[str, Any]:
    course = h.assessment_course(db, a)
    return {
        "id": a.id,
        "section_id": a.section_id,
        "course_code": course.code,
        "course_title": course.title,
        "kind": a.kind,
        "title": a.title,
        "description": a.description,
        "release_at": a.release_at,
        "due_at": a.due_at,
        "weight": float(a.weight),
        "max_marks": float(a.max_marks),
        "estimated_effort_hours": float(a.estimated_effort_hours),
        "difficulty": a.difficulty,
        "state": a.state,
        "publish_at": a.publish_at,
        "version": a.version,
        "late_policy": h.late_policy_dict(a),
    }


def get_assessment(db: Session, p: Principal, assessment_id: uuid.UUID) -> dict[str, Any]:
    return assessment_detail(db, h.assessment_or_404(db, p, assessment_id))


def create_assessment(
    db: Session, p: Principal, fields: dict[str, Any], late_policy: dict[str, Any] | None
) -> Assessment:
    """A draft assessment in a section the caller may create assessments in."""
    require_section(db, p, "assessment.create", fields["section_id"])
    section = db.get(Section, fields["section_id"])
    assert section is not None
    ensure_writable(db, section)
    if fields.get("release_at") and fields["release_at"] >= fields["due_at"]:
        raise ValidationFailed("The release date must be before the due date.")
    a = Assessment(institution_id=p.institution_id, created_by=p.id, state="draft", **fields)
    db.add(a)
    h.apply_late_policy(a, late_policy)
    db.flush()
    db.add(WorkloadEstimate(assessment_id=a.id, source="instructor", hours=a.estimated_effort_hours, created_by=p.id))
    h.audit(
        db,
        p,
        "academic.assessment_created",
        "academic",
        f"Assessment '{a.title}' created",
        target_type="assessment",
        target_id=a.id,
    )
    return a


def update_assessment(
    db: Session,
    p: Principal,
    assessment_id: uuid.UUID,
    expected_version: int,
    changes: dict[str, Any],
    late_policy: dict[str, Any] | None,
    confirm_reschedule: bool,
    confirm_warnings: bool,
) -> dict[str, Any]:
    """Edit with optimistic concurrency (`expected_version`). Moving a published due date needs confirmation,
    re-checks clashes/overload and notifies every enrolled student."""
    a = h.assessment_or_404(db, p, assessment_id)
    require_section(db, p, "assessment.update", a.section_id)
    db.refresh(a, with_for_update={"of": Assessment})
    ensure_writable(db, db.get(Section, a.section_id))  # type: ignore[arg-type]
    if expected_version != a.version:
        raise Conflict(
            "Someone else changed this assessment. Reload it and apply your edits again.", code="VERSION_CONFLICT"
        )
    new_due = changes.get("due_at")
    rescheduling = new_due is not None and new_due != a.due_at and a.state in ("published", "scheduled")
    release = changes.get("release_at", a.release_at)
    if release and release >= changes.get("due_at", a.due_at):
        raise ValidationFailed("The release date must be before the due date.")
    if rescheduling:
        if not confirm_reschedule:
            raise AppError(
                "Students will be notified of the new due date. Confirm to reschedule.",
                code="RESCHEDULE_CONFIRMATION_REQUIRED",
                status_code=409,
                details={"old_due_at": iso(a.due_at), "new_due_at": iso(new_due)},
            )
        warnings = h.prepublish_warnings(db, a, new_due)
        if warnings and not confirm_warnings:
            raise AppError(
                "The new date clashes or overloads students. Review the warnings.",
                code="PUBLISH_WARNINGS",
                status_code=409,
                details={"warnings": warnings, "suggestions": h.suggest_dates(db, a)},
            )
    if "estimated_effort_hours" in changes and changes["estimated_effort_hours"] != a.estimated_effort_hours:
        db.add(
            WorkloadEstimate(
                assessment_id=a.id, source="instructor", hours=changes["estimated_effort_hours"], created_by=p.id
            )
        )
    due = changes.pop("due_at", None)
    for key, value in changes.items():
        setattr(a, key, value)
    h.apply_late_policy(a, late_policy)
    if due is not None and rescheduling:
        _reschedule(db, p, a, due)
    else:
        if due is not None:
            a.due_at = due
        a.version += 1
        h.audit(
            db,
            p,
            "academic.assessment_updated",
            "academic",
            f"Assessment '{a.title}' edited",
            target_type="assessment",
            target_id=a.id,
            meta={"fields": sorted([*changes, *(["due_at"] if due else [])])},
        )
    db.flush()
    return assessment_detail(db, a)


def _reschedule(db: Session, p: Principal, a: Assessment, new_due: datetime) -> None:
    """Move a published due date: bump the version, notify every enrolled student, audit before/after."""
    old_due, a.due_at = a.due_at, new_due
    a.version += 1
    course = h.assessment_course(db, a)
    for student in h.active_students(db, a.section_id):
        h.notify(
            db,
            student,
            "assessment_rescheduled",
            {
                "title": a.title,
                "course": course.code,
                "old_when": format_when(old_due, student.timezone),
                "when": format_when(new_due, student.timezone),
            },
            data={"assessment_id": str(a.id)},
            idempotency_key=f"resched:{a.id}:{a.version}:{student.id}",
        )
    h.audit(
        db,
        p,
        "academic.assessment_rescheduled",
        "academic",
        f"Due date changed for '{a.title}'",
        target_type="assessment",
        target_id=a.id,
        meta={"old_due_at": old_due.isoformat(), "new_due_at": iso(new_due)},
    )


def publish_assessment(
    db: Session, p: Principal, assessment_id: uuid.UUID, publish_at: datetime | None, confirm: bool
) -> tuple[Assessment, list[dict[str, Any]]]:
    """Publish now or schedule. Clash/overload warnings must be acknowledged (`confirm`)."""
    a = h.assessment_or_404(db, p, assessment_id)
    require_section(db, p, "assessment.publish", a.section_id)
    db.refresh(a, with_for_update={"of": Assessment})
    ensure_writable(db, db.get(Section, a.section_id))  # type: ignore[arg-type]
    if a.state in ("published", "canceled"):
        raise Conflict(f"This assessment is already {a.state}.", code="INVALID_STATE")
    warnings = h.prepublish_warnings(db, a)
    if warnings and not confirm:
        raise AppError(
            "Publishing this date clashes or overloads students. Review the warnings, pick another date, "
            "or publish anyway.",
            code="PUBLISH_WARNINGS",
            status_code=409,
            details={"warnings": warnings, "suggestions": h.suggest_dates(db, a)},
        )
    now = utcnow()
    if publish_at and publish_at > now:
        a.state, a.publish_at = "scheduled", publish_at
    else:
        _publish_now(db, a, now)
    action = "academic.assessment_published" if a.state == "published" else "academic.assessment_scheduled"
    h.audit(
        db,
        p,
        action,
        "academic",
        f"'{a.title}' {a.state}",
        target_type="assessment",
        target_id=a.id,
        meta={"warnings_acknowledged": [w["code"] for w in warnings]},
    )
    return a, warnings


def _publish_now(db: Session, a: Assessment, now: datetime) -> None:
    a.state, a.published_at = "published", now
    course = h.assessment_course(db, a)
    for student in h.active_students(db, a.section_id):
        h.notify(
            db,
            student,
            "assessment_published",
            {"title": a.title, "kind": a.kind, "course": course.code, "when": format_when(a.due_at, student.timezone)},
            data={"assessment_id": str(a.id)},
            idempotency_key=f"published:{a.id}:{student.id}",
        )


def publish_scheduled(db: Session, now: datetime | None = None) -> int:
    """Worker job: publish assessments whose publish_at has passed (rows locked, so two workers can't both)."""
    now = now or utcnow()
    due = db.scalars(
        select(Assessment)
        .where(Assessment.state == "scheduled", Assessment.publish_at <= now)
        .with_for_update(skip_locked=True, of=Assessment)
    ).all()
    for a in due:
        _publish_now(db, a, now)
    return len(due)


def cancel_assessment(db: Session, p: Principal, assessment_id: uuid.UUID, reason: str) -> dict[str, Any]:
    a = h.assessment_or_404(db, p, assessment_id)
    require_section(db, p, "assessment.update", a.section_id)
    if a.state != "canceled":
        a.state, a.canceled_at = "canceled", utcnow()
        a.version += 1
        h.audit(
            db,
            p,
            "academic.assessment_canceled",
            "academic",
            f"'{a.title}' canceled",
            target_type="assessment",
            target_id=a.id,
            meta={"reason": reason},
        )
    return assessment_detail(db, a)


def _assessment_card(a: Assessment, section: Section, submissions: int, students: int, now: datetime) -> dict[str, Any]:
    if a.state == "published":
        status = "closed" if a.due_at < now else "published"
    else:
        status = "scheduled" if a.state == "scheduled" else "draft"
    return {
        "id": str(a.id),
        "courseId": str(section.id),
        "courseCode": section.course.code,
        "title": a.title,
        "type": UI_KIND.get(a.kind, a.kind),
        "dueAt": iso(a.due_at),
        "estimatedHours": float(a.estimated_effort_hours),
        "maxMarks": float(a.max_marks),
        "weightage": float(a.weight),
        "submissionsCount": submissions,
        "totalStudents": students,
        "status": status,
        "latePolicy": h.late_policy_label(a),
    }


def staff_assessments(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Teaching staff's assessment table (drafts and scheduled included)."""
    sections = list(db.scalars(section_ids_stmt(p, "assessment.read")))
    if not sections:
        return []
    rows = db.execute(
        select(Assessment, Section)
        .join(Section, Section.id == Assessment.section_id)
        .where(Assessment.section_id.in_(sections), Assessment.canceled_at.is_(None))
        .options(selectinload(Section.course))
        .order_by(Assessment.due_at)
    ).all()
    ids = [a.id for a, _ in rows]
    submissions = (
        dict(
            db.execute(
                select(Submission.assessment_id, func.count())
                .where(Submission.assessment_id.in_(ids))
                .group_by(Submission.assessment_id)
            )
            .tuples()
            .all()
        )
        if ids
        else {}
    )
    students = dict(
        db.execute(
            select(Enrollment.section_id, func.count())
            .where(Enrollment.section_id.in_(sections), Enrollment.status == "active")
            .group_by(Enrollment.section_id)
        )
        .tuples()
        .all()
    )
    now = utcnow()
    return [_assessment_card(a, s, submissions.get(a.id, 0), students.get(s.id, 0), now) for a, s in rows]


def create_assessment_from_ui(db: Session, p: Principal, body: dict[str, Any]) -> dict[str, Any]:
    """The create-assessment dialog: create, attach the named late policy, publish (warnings acknowledged)."""
    if body["late_policy"] not in h.UI_LATE_POLICIES:
        raise ValidationFailed("Choose one of the listed late policies.", code="UNKNOWN_LATE_POLICY")
    fields = {
        "section_id": body["course_id"],
        "kind": UI_KIND_IN.get(body["type"], body["type"]),
        "title": body["title"],
        "description": body["description"],
        "due_at": body["due_at"],
        "weight": body["weightage"],
        "max_marks": body["max_marks"],
        "estimated_effort_hours": body["estimated_hours"],
    }
    a = create_assessment(db, p, fields, h.UI_LATE_POLICIES[body["late_policy"]])
    warnings: list[dict[str, Any]] = []
    if body["publish"]:
        a, warnings = publish_assessment(db, p, a.id, None, confirm=True)
    section = db.get(Section, a.section_id)
    assert section is not None
    students = len(h.section_students(db, section.id))
    return {**_assessment_card(a, section, 0, students, utcnow()), "warnings": warnings}


def _visible_assessment_rows(db: Session, p: Principal) -> list[tuple[Assessment, Section]]:
    """Students see published work in their sections; staff also see drafts and scheduled items."""
    readable = list(db.scalars(readable_section_ids_stmt(p, "assessment.read")))
    if not readable:
        return []
    staff = set(db.scalars(section_ids_stmt(p, "assessment.read")))
    rows = db.execute(
        select(Assessment, Section)
        .join(Section, Section.id == Assessment.section_id)
        .where(Assessment.section_id.in_(readable), Assessment.canceled_at.is_(None))
        .options(selectinload(Section.course))
        .order_by(Assessment.due_at)
    ).all()
    return [(a, s) for a, s in rows if a.state == "published" or s.id in staff]


def _assignment_cards(db: Session, p: Principal, rows: list[tuple[Assessment, Section]]) -> list[dict[str, Any]]:
    """The web UI's `Assignment` shape for the caller: their effective due date, submission, grade, extension."""
    if not rows:
        return []
    ids = [a.id for a, _ in rows]
    overrides = {aid: due for (_, aid), due in overrides_for(db, [p.id], ids).items()}
    subs = {aid: s for (_, aid), s in submissions_for(db, [p.id], ids).items()}
    extended = dict(
        db.execute(
            select(ExtensionRequest.assessment_id, ExtensionRequest.approved_due_at).where(
                ExtensionRequest.student_id == p.id,
                ExtensionRequest.assessment_id.in_(ids),
                ExtensionRequest.status == "approved",
            )
        )
        .tuples()
        .all()
    )
    now, out = utcnow(), []
    for a, section in rows:
        course, sub = section.course, subs.get(a.id)
        due = max(a.due_at, overrides[a.id]) if a.id in overrides else a.due_at
        lines = [ln.strip(" -•*\t") for ln in (a.description or "").splitlines() if ln.strip()]
        status = (
            ("graded" if sub.grade is not None else "submitted") if sub else ("overdue" if due < now else "pending")
        )
        card: dict[str, Any] = {
            "id": str(a.id),
            "courseId": str(section.id),
            "courseCode": course.code,
            "courseName": course.title,
            "courseColor": course.color,
            "title": a.title,
            "type": UI_KIND.get(a.kind, a.kind),
            "kind": a.kind,
            "state": a.state,
            "description": lines[0] if lines else "",
            "instructions": lines[1:],
            "attachments": [],
            "maxMarks": float(a.max_marks),
            "weightage": float(a.weight),
            "estimatedHours": float(a.estimated_effort_hours),
            "publishedAt": iso(a.published_at or a.release_at or a.created_at),
            "dueAt": iso(due),
            "status": status,
            "priority": priority_of(float(a.weight), due, sub is not None, now),
            "difficulty": difficulty_of(a.difficulty, float(a.estimated_effort_hours)),
            "latePolicy": h.late_policy_label(a),
            "submissionType": a.submission_type,
        }
        if a.id in extended:
            card["extendedDeadline"] = iso(extended[a.id])
        if sub is not None:
            late_hours = (sub.submitted_at - sub.effective_due_at).total_seconds() / 3600
            card.update(
                submissionId=str(sub.id),
                submittedAt=iso(sub.submitted_at),
                lateByHours=max(0, round(late_hours, 1)) if sub.is_late else 0,
                penaltyApplied=0 if sub.waived else float(sub.penalty_percent),
            )
            if sub.grade is not None:
                card.update(
                    grade=float(sub.grade.raw_score),
                    adjustedMarks=float(sub.grade.adjusted_score),
                    feedback=sub.grade.feedback,
                )
        out.append(card)
    return out


def my_assignments(db: Session, p: Principal) -> list[dict[str, Any]]:
    return _assignment_cards(db, p, _visible_assessment_rows(db, p))


def my_assignment(db: Session, p: Principal, assessment_id: uuid.UUID) -> dict[str, Any]:
    a = h.assessment_or_404(db, p, assessment_id)
    section = db.get(Section, a.section_id)
    assert section is not None
    return _assignment_cards(db, p, [(a, section)])[0]


# ============================================================
# FEATURE 06: UNIFIED DEADLINE CALENDAR
# ============================================================


def calendar_events(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Every dated item the caller should see: deadlines (at their effective date), exam sittings, own study
    blocks, and - for guardians - a linked student's deadlines when the student shares them."""
    now = utcnow()
    events = [
        {
            "id": f"a-{x['id']}",
            "title": x["title"],
            "type": x["type"] if x["type"] != "study_session" else "assignment",
            "courseId": x["courseId"],
            "courseCode": x["courseCode"],
            "courseColor": x["courseColor"],
            "start": x["dueAt"],
            "allDay": False,
            "status": event_status(datetime.fromisoformat(x["dueAt"]), x["status"] in ("submitted", "graded"), now),
            "description": x["description"],
        }
        for x in my_assignments(db, p)
        if x["state"] == "published"
    ]
    events += _exam_events(db, p, now) + _study_block_events(db, p, now) + _guardian_events(db, p, now)
    events += _milestone_events(db, p, now)
    return sorted(events, key=lambda e: e["start"] or "")
def _milestone_events(
    db: Session,
    p: Principal,
    now: datetime
) -> list[dict[str, Any]]:

    stmt = (
        select(Milestone, Assessment, Section)
        .join(Assessment, Assessment.id == Milestone.assessment_id)
        .join(Section, Section.id == Assessment.section_id)
        .where(
            Assessment.institution_id == p.institution_id,
            Assessment.kind == "project",
            Assessment.state == "published",
            Assessment.canceled_at.is_(None),
            Assessment.section_id.in_(
                readable_section_ids_stmt(p, "assessment.read")
            )
        )
        .options(selectinload(Section.course))
    )

    return [
        {
            "id": f"m-{m.id}",
            "title": m.title,
            "type": "project_milestone",
            "courseId": str(sec.id),
            "courseCode": sec.course.code,
            "courseColor": sec.course.color,
            "start": iso(m.due_at),
            "allDay": False,
            "status": event_status(m.due_at, False, now),
            "description": m.deliverable or f"Milestone for {a.title}",
        }
        for m, a, sec in db.execute(stmt)
    ]

def _exam_events(db: Session, p: Principal, now: datetime) -> list[dict[str, Any]]:
    stmt = (
        select(ExamSession, Assessment, Section)
        .join(Assessment, Assessment.id == ExamSession.assessment_id)
        .join(Section, Section.id == Assessment.section_id)
        .where(Assessment.institution_id == p.institution_id)
        .options(selectinload(Section.course))
    )
    if not p.has("exam.read"):
        stmt = stmt.where(Assessment.section_id.in_(readable_section_ids_stmt(p, "assessment.read")))
    return [
        {
            "id": f"x-{es.id}",
            "title": f"{sec.course.code} {a.title}",
            "type": "exam",
            "courseId": str(sec.id),
            "courseCode": sec.course.code,
            "courseColor": sec.course.color,
            "start": iso(es.starts_at),
            "end": iso(es.starts_at + timedelta(minutes=es.duration_minutes)),
            "allDay": False,
            "status": "upcoming" if es.starts_at > now else "submitted",
            "location": es.room,
        }
        for es, a, sec in db.execute(stmt)
    ]


def _study_block_events(db: Session, p: Principal, now: datetime) -> list[dict[str, Any]]:
    if not p.has("studyplan.manage"):
        return []
    rows = db.execute(
        select(StudyBlock, Assessment, Section)
        .outerjoin(Assessment, Assessment.id == StudyBlock.assessment_id)
        .outerjoin(Section, Section.id == Assessment.section_id)
        .where(StudyBlock.student_id == p.id, StudyBlock.end_at >= now - timedelta(days=14))
        .options(selectinload(Section.course))
    )
    return [
        {
            "id": f"s-{b.id}",
            "title": f"Study: {a.title}" if a else "Study block",
            "type": "study_session",
            "courseId": str(sec.id) if sec else "",
            "courseCode": sec.course.code if sec else "",
            "courseColor": sec.course.color if sec else "#64748b",
            "start": iso(b.start_at),
            "end": iso(b.end_at),
            "allDay": False,
            "status": "upcoming",
        }
        for b, a, sec in rows
    ]


def _guardian_milestone_events(
    db: Session,
    p: Principal,
    student: User,
    now: datetime,
) -> list[dict[str, Any]]:

    if student.institution_id != p.institution_id:
        return []

    stmt = (
        select(Milestone, Section)
        .join(Assessment, Assessment.id == Milestone.assessment_id)
        .join(Section, Section.id == Assessment.section_id)
        .where(
            Assessment.institution_id == p.institution_id,
            Assessment.kind == "project",
            Assessment.state == "published",
            Assessment.canceled_at.is_(None),
            Assessment.section_id.in_(
                enrolled_section_ids_stmt(student.id)
            ),
            Milestone.due_at >= now - timedelta(days=30),
            Milestone.due_at < now + timedelta(days=120),
        )
        .options(selectinload(Section.course))
    )

    return [
        {
            "id": f"g-{student.id.hex[:8]}-m-{m.id}",
            "title": f"{student.full_name.split(' ')[0]}: {m.title}",
            "type": "project_milestone",
            "courseId": str(sec.course_id),
            "courseCode": sec.course.code,
            "courseColor": sec.course.color,
            "start": iso(m.due_at),
            "allDay": False,
            "status": "upcoming" if m.due_at > now else "submitted",
            "description": f"Deadline for {student.full_name}",
        }
        for m, sec in db.execute(stmt)
    ]

def _guardian_events(db: Session, p: Principal, now: datetime) -> list[dict[str, Any]]:
    if not p.has("guardian.read_linked"):
        return []
    student_ids = list(
        db.scalars(
            select(GuardianLink.student_id).where(GuardianLink.guardian_id == p.id, GuardianLink.status == "active")
        )
    )
    out = []
    for student in load_users(db, student_ids).values():
        fields = guardian_fields(db, p, student.id)
        if not fields or "deadlines" not in fields:
            continue
        out.extend(_guardian_milestone_events(db, p, student, now))
        
        items = student_work_items(db, [student], now - timedelta(days=30), now + timedelta(days=120))[student.id]
        colors = dict(
            db.execute(
                select(Course.code, Course.color).where(
                    Course.code.in_({i.course_code for i in items}), Course.institution_id == student.institution_id
                )
            )
            .tuples()
            .all()
        )
        for it in items:
            if it.source != "assessment":
                continue
            # Submission status is a separate guardian field; without it the event stays neutral.
            status = (
                event_status(it.due_at, it.submitted, now)
                if "submission_status" in fields
                else ("upcoming" if it.due_at > now else "submitted")
            )
            out.append(
                {
                    "id": f"g-{student.id.hex[:8]}-{it.id}",
                    "title": f"{student.full_name.split(' ')[0]}: {it.title}",
                    "type": UI_KIND.get(it.kind, it.kind),
                    "courseId": str(it.course_id),
                    "courseCode": it.course_code,
                    "courseColor": colors.get(it.course_code, "#64748b"),
                    "start": iso(it.due_at),
                    "allDay": False,
                    "status": status,
                    "description": f"Deadline for {student.full_name}",
                }
            )
    return out


def calendar_ics(db: Session, p: Principal) -> str:
    """The caller's upcoming deadlines and exam sittings as an iCalendar file."""
    now = utcnow()
    events = []
    for e in calendar_events(db, p):
        start = datetime.fromisoformat(e["start"])
        if start < now - timedelta(days=7) or e["type"] == "study_session":
            continue
        end = datetime.fromisoformat(e["end"]) if e.get("end") else start + timedelta(minutes=30)
        events.append(
            {
                "uid": f"{e['id']}@workloadhub",
                "title": f"{e['courseCode']} {e['title']}".strip(),
                "description": e.get("description") or "",
                "start": start,
                "end": end,
            }
        )
    return build_ics(events)


# ============================================================
# FEATURE 07: DEADLINE EXTENSION WORKFLOW
# ============================================================


def _extension_event(
    req: ExtensionRequest,
    actor: Principal | None,
    role: str,
    action: str,
    comment: str = "",
    due: datetime | None = None,
) -> None:
    req.events.append(
        ExtensionEvent(
            actor_id=actor.id if actor else None,
            actor_role=role,
            action=action,
            comment=comment,
            due_at=due,
            at=utcnow(),
        )
    )


def extension_cards(db: Session, rows: list[ExtensionRequest]) -> list[dict[str, Any]]:
    """The web UI's `ExtensionRequest` shape, batched (events are loaded with each request)."""
    if not rows:
        return []
    assessments = {
        a.id: a for a in db.scalars(select(Assessment).where(Assessment.id.in_({r.assessment_id for r in rows})))
    }
    sections = {
        s.id: s
        for s in db.scalars(
            select(Section)
            .where(Section.id.in_({a.section_id for a in assessments.values()}))
            .options(selectinload(Section.course))
        )
    }
    actor_ids = {e.actor_id for r in rows for e in r.events} | {r.student_id for r in rows}
    names = user_names(db, actor_ids)
    file_ids = [uuid.UUID(f) for r in rows for f in (r.file_ids or [])]
    files = {f.id: f for f in db.scalars(select(StoredFile).where(StoredFile.id.in_(file_ids)))} if file_ids else {}
    out = []
    for r in rows:
        a = assessments.get(r.assessment_id)
        section = sections.get(a.section_id) if a else None
        doc = next((files[uuid.UUID(f)] for f in (r.file_ids or []) if uuid.UUID(f) in files), None)
        decision = next((e for e in reversed(r.events) if e.action in ("approved", "rejected", "countered")), None)
        out.append(
            {
                "id": str(r.id),
                "assignmentId": str(r.assessment_id),
                "assignmentTitle": a.title if a else "",
                "courseId": str(section.id) if section else "",
                "courseCode": section.course.code if section else "",
                "studentId": str(r.student_id),
                "studentName": names.get(r.student_id, ""),
                "originalDeadline": iso(r.original_due_at),
                "requestedDeadline": iso(r.requested_due_at),
                "approvedDeadline": iso(r.approved_due_at or r.counter_due_at),
                "reason": r.reason,
                "supportingDocument": {"name": doc.original_name, "size": file_size(doc.size_bytes)} if doc else None,
                "status": UI_EXTENSION_STATUS.get(r.status, r.status),
                "stage": r.status,
                "submittedAt": iso(r.created_at),
                "reviewedBy": names.get(decision.actor_id) if decision and decision.actor_id else None,
                "reviewedAt": iso(r.decided_at),
                "comments": [
                    {
                        "author": names.get(e.actor_id, "System") if e.actor_id else "System",
                        "role": e.actor_role,
                        "text": e.comment,
                        "at": iso(e.at),
                    }
                    for e in r.events
                    if e.comment
                ],
                "penaltyWaived": r.status == "approved",
                "history": [
                    {
                        "event": e.action.replace("_", " "),
                        "at": iso(e.at),
                        "actor": names.get(e.actor_id, "System") if e.actor_id else "System",
                    }
                    for e in r.events
                ],
            }
        )
    return out


def list_extensions(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Own requests (students) plus requests in sections the caller reviews (staff)."""
    staff = list(db.scalars(section_ids_stmt(p, "extension.read")))
    if not staff and not p.has_self("extension.request"):
        raise PermissionDenied()
    condition = ExtensionRequest.student_id == p.id
    if staff:
        condition = or_(condition, Assessment.section_id.in_(staff))
    rows = list(
        db.scalars(
            select(ExtensionRequest)
            .join(Assessment, Assessment.id == ExtensionRequest.assessment_id)
            .where(condition, Assessment.institution_id == p.institution_id)
            .order_by(ExtensionRequest.created_at.desc())
            .limit(500)
        )
    )
    return extension_cards(db, rows)


def request_extension(
    db: Session, p: Principal, assessment_id: uuid.UUID, reason: str, requested_due: datetime, file_ids: list[uuid.UUID]
) -> dict[str, Any]:
    """A student asks for a later date. Long requests also need the course coordinator."""
    a = h.assessment_or_404(db, p, assessment_id)
    if not (p.has_self("extension.request") and is_enrolled(db, p.id, a.section_id)):
        raise PermissionDenied()
    if a.state != "published" or a.canceled_at is not None:
        raise Conflict("You can only request extensions for published assessments.")
    open_count = (
        db.scalar(
            select(func.count())
            .select_from(ExtensionRequest)
            .where(ExtensionRequest.student_id == p.id, ExtensionRequest.status.in_(OPEN_EXTENSION_STATES))
        )
        or 0
    )
    if open_count >= MAX_OPEN_EXTENSIONS_PER_USER:
        raise Conflict("You have too many open extension requests. Wait for decisions first.", code="TOO_MANY_OPEN")
    if db.scalar(
        select(ExtensionRequest.id).where(
            ExtensionRequest.assessment_id == a.id,
            ExtensionRequest.student_id == p.id,
            ExtensionRequest.status.in_(OPEN_EXTENSION_STATES),
        )
    ):
        raise Conflict("You already have an open extension request for this assessment.", code="EXTENSION_ALREADY_OPEN")
    for file_id in file_ids:
        stored = db.get(StoredFile, file_id)
        if stored is None or stored.owner_id != p.id:
            raise ValidationFailed("Upload the document again, then send the request.", code="FILE_NOT_FOUND")
    current = effective_due(db, a, p.id)
    if requested_due <= current:
        raise ValidationFailed("Choose a date after the current due date.", code="DATE_NOT_LATER")
    if requested_due - a.due_at > timedelta(days=60):
        raise ValidationFailed("Extensions can be at most 60 days.", code="DATE_TOO_FAR")
    threshold = int(get_setting(db, p.institution_id, "extensions.coordinator_threshold_days"))
    req = ExtensionRequest(
        assessment_id=a.id,
        student_id=p.id,
        reason=reason.strip(),
        original_due_at=current,
        requested_due_at=requested_due,
        status="requested",
        requires_coordinator=(requested_due - a.due_at) > timedelta(days=threshold),
        notify_advisor=bool(get_setting(db, p.institution_id, "extensions.notify_advisor")),
        file_ids=[str(f) for f in file_ids],
    )
    db.add(req)
    _extension_event(req, p, "student", "requested", "", requested_due)
    db.flush()
    course = h.assessment_course(db, a)
    recipients = h.section_instructors(db, a.section_id)
    if req.notify_advisor:
        recipients += list(
            db.scalars(
                select(User)
                .join(AdvisorAssignment, AdvisorAssignment.advisor_id == User.id)
                .where(AdvisorAssignment.student_id == p.id, AdvisorAssignment.active.is_(True))
            )
        )
    for r in recipients:
        h.notify(
            db,
            r,
            "extension_requested",
            {
                "student": p.user.full_name,
                "title": a.title,
                "course": course.code,
                "when": format_when(requested_due, r.timezone),
            },
            data={"extension_id": str(req.id)},
            idempotency_key=f"extreq:{req.id}:{r.id}",
        )
    h.audit(
        db,
        p,
        "academic.extension_requested",
        "academic",
        "Extension requested",
        target_type="extension",
        target_id=req.id,
    )
    return extension_cards(db, [req])[0]


def _finalize_extension(db: Session, actor: Principal, req: ExtensionRequest, due: datetime) -> None:
    """Approval writes the student's due-date override, which also moves the late-penalty calculation."""
    req.status, req.approved_due_at, req.decided_at = "approved", due, utcnow()
    override = db.scalar(
        select(DueDateOverride).where(
            DueDateOverride.assessment_id == req.assessment_id, DueDateOverride.student_id == req.student_id
        )
    )
    if override is None:
        override = DueDateOverride(assessment_id=req.assessment_id, student_id=req.student_id)
        db.add(override)
    override.due_at, override.source, override.extension_id, override.created_by = due, "extension", req.id, actor.id


def _locked_extension(db: Session, request_id: uuid.UUID) -> ExtensionRequest:
    """Row lock: two reviewers deciding at once are serialised and the second sees the first decision."""
    req = db.scalar(
        select(ExtensionRequest).where(ExtensionRequest.id == request_id).with_for_update(of=ExtensionRequest)
    )
    if req is None:
        raise NotFound()
    db.refresh(req)
    return req


def review_extension(
    db: Session, p: Principal, request_id: uuid.UUID, decision: str, comment: str, counter_due: datetime | None
) -> dict[str, Any]:
    """Instructor (then, for long requests, coordinator) approves, rejects or offers another date."""
    req = _locked_extension(db, request_id)
    a = db.get(Assessment, req.assessment_id)
    assert a is not None
    ctx = section_ctx(db, a.section_id)
    if ctx.institution_id != p.institution_id:
        raise NotFound()
    if req.status == "requested":
        if not can_on_section(p, "extension.approve", ctx):
            raise PermissionDenied()
        role = "instructor"
    elif req.status == "pending_coordinator":
        if not can_on_section(p, "extension.coordinate", ctx):
            raise PermissionDenied("This request needs a course coordinator's decision.")
        role = "coordinator"
    else:
        raise Conflict(f"This request is already {EXTENSION_STATUS_LABEL[req.status].lower()}.", code="INVALID_STATE")
    if len(comment.strip()) < 5:
        raise ValidationFailed("Add a comment of at least 5 characters.", code="COMMENT_REQUIRED")
    if decision == "counter_offered":
        if counter_due is None or counter_due <= req.original_due_at:
            raise ValidationFailed("The offered date must be after the current due date.")
        req.status, req.counter_due_at = "countered", counter_due
        _extension_event(req, p, role, "countered", comment, counter_due)
    elif decision == "rejected":
        req.status, req.decided_at = "rejected", utcnow()
        _extension_event(req, p, role, "rejected", comment)
    elif role == "instructor" and req.requires_coordinator:
        req.status = "pending_coordinator"
        _extension_event(req, p, role, "approved_pending_coordinator", comment, req.requested_due_at)
    else:
        _finalize_extension(db, p, req, req.requested_due_at)
        _extension_event(req, p, role, "approved", comment, req.requested_due_at)
    if req.status in ("approved", "rejected", "countered"):
        student = db.get(User, req.student_id)
        label = {"approved": "approved", "rejected": "not approved", "countered": "answered with a new date"}[
            req.status
        ]
        if student is not None:
            h.notify(
                db,
                student,
                "extension_decision",
                {"title": a.title, "decision_label": label, "comment": comment},
                data={"extension_id": str(req.id)},
                idempotency_key=f"extdec:{req.id}:{len(req.events)}",
            )
    h.audit(
        db,
        p,
        f"academic.extension_{req.status}",
        "academic",
        f"Extension {req.status} by {role}",
        target_type="extension",
        target_id=req.id,
        meta={"comment": comment[:300]},
    )
    db.flush()
    return extension_cards(db, [req])[0]


def withdraw_extension(db: Session, p: Principal, request_id: uuid.UUID) -> dict[str, Any]:
    req = _locked_extension(db, request_id)
    if req.student_id != p.id:
        raise PermissionDenied()
    if req.status not in OPEN_EXTENSION_STATES:
        raise Conflict("Only open requests can be withdrawn.", code="INVALID_STATE")
    req.status, req.decided_at = "withdrawn", utcnow()
    _extension_event(req, p, "student", "withdrawn")
    h.audit(
        db,
        p,
        "academic.extension_withdrawn",
        "academic",
        "Extension request withdrawn",
        target_type="extension",
        target_id=req.id,
    )
    db.flush()
    return extension_cards(db, [req])[0]


def advise_extension(
    db: Session, p: Principal, request_id: uuid.UUID, recommendation: str, comment: str
) -> dict[str, Any]:
    """An advisor (assigned student) or the help desk (disputed request) records a review; they never decide.
    The reviewing instructors and coordinators are notified."""
    req = db.get(ExtensionRequest, request_id)
    if req is None or not can_review_extension(db, p, req):
        raise NotFound()
    comment = comment.strip()
    if len(comment) < 5:
        raise ValidationFailed("Add a comment of at least 5 characters.", code="COMMENT_REQUIRED")
    role = "advisor" if advisor_level(db, p, req.student_id) is not None else "support"
    _extension_event(req, p, role, "reviewed", f"[{recommendation}] {comment[:2000]}")
    h.audit(
        db,
        p,
        "academic.extension_reviewed",
        "academic",
        f"Extension request reviewed by {role}",
        target_type="extension",
        target_id=req.id,
        meta={"recommendation": recommendation},
    )
    a = db.get(Assessment, req.assessment_id)
    student = db.get(User, req.student_id)
    if a is not None:
        reviewers = h.section_instructors(db, a.section_id)
        if req.requires_coordinator or req.status == "pending_coordinator":
            reviewers += h.section_coordinators(db, a.section_id)
        label = {"support": "supports the request", "oppose": "does not support the request", "info": "added context"}
        ctx = {
            "title": a.title,
            "course": h.assessment_course(db, a).code,
            "student": student.full_name if student else "A student",
            "reviewer": p.user.full_name,
            "role": "Academic advisor" if role == "advisor" else "Help desk",
            "recommendation": label[recommendation],
        }
        for r in {u.id: u for u in reviewers}.values():
            h.notify(
                db,
                r,
                "extension_reviewed",
                ctx,
                data={"extension_id": str(req.id)},
                idempotency_key=f"ext-review:{req.id}:{p.id}:{len(req.events)}",
            )
    db.flush()
    return extension_cards(db, [req])[0]


def advisee_extensions(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require("student.read_assigned")
    ids = list(
        db.scalars(
            select(AdvisorAssignment.student_id).where(
                AdvisorAssignment.advisor_id == p.id, AdvisorAssignment.active.is_(True)
            )
        )
    )
    if not ids:
        return []
    rows = list(
        db.scalars(
            select(ExtensionRequest)
            .where(ExtensionRequest.student_id.in_(ids), ExtensionRequest.status.in_(OPEN_EXTENSION_STATES))
            .order_by(ExtensionRequest.created_at.desc())
        )
    )
    return extension_cards(db, rows)


def support_disputes(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Disputed extension decisions for the help desk. Viewing is audited."""
    p.require("extension.review")
    p.require("support.read")
    rows = list(
        db.scalars(
            select(ExtensionRequest)
            .join(User, User.id == ExtensionRequest.student_id)
            .where(User.institution_id == p.institution_id, ExtensionRequest.disputed.is_(True))
            .order_by(ExtensionRequest.created_at.desc())
            .limit(100)
        )
    )
    h.audit(db, p, "read.extension_disputes", "read", "Help desk viewed disputed extensions", meta={"count": len(rows)})
    return extension_cards(db, rows)


# ============================================================
# FEATURE 08: LATE SUBMISSION POLICIES
# ============================================================


def upload_file(db: Session, p: Principal, purpose: str, filename: str, data: bytes) -> StoredFile:
    return h.save_upload(db, p.id, purpose, filename, data)


def download_file(db: Session, p: Principal, file_id: uuid.UUID) -> tuple[StoredFile, bytes]:
    stored = db.get(StoredFile, file_id)
    if stored is None or not can_download(db, p, stored):
        raise NotFound()
    return stored, h.read_upload(stored)


def submit_assignment(
    db: Session, p: Principal, assessment_id: uuid.UUID, note: str, file_id: uuid.UUID | None
) -> dict[str, Any]:
    """Submit (or resubmit before the due date). The late policy decides acceptance and penalty."""
    a = h.assessment_or_404(db, p, assessment_id)
    if not (p.has_self("submission.create") and is_enrolled(db, p.id, a.section_id)):
        raise PermissionDenied()
    if file_id is not None:
        stored = db.get(StoredFile, file_id)
        if stored is None or stored.owner_id != p.id:
            raise ValidationFailed("Upload the file again, then submit.", code="FILE_NOT_FOUND")
    if a.state != "published" or a.canceled_at is not None:
        raise Conflict("This assessment isn't open for submissions.", code="NOT_OPEN")
    now = utcnow()
    if a.release_at and now < a.release_at:
        raise Conflict("This assessment hasn't been released yet.", code="NOT_RELEASED")
    if a.submission_type == "none":
        raise Conflict("This assessment doesn't take submissions here.", code="NO_SUBMISSION")
    due = effective_due(db, a, p.id)
    result = h.evaluate_late(h.policy_for(db, a), due, now)
    if not result.accepted:
        raise AppError(
            f"{result.reason} If you have a reason, request an extension.", code="LATE_NOT_ACCEPTED", status_code=409
        )
    sub = db.scalar(
        select(Submission)
        .where(Submission.assessment_id == a.id, Submission.student_id == p.id)
        .with_for_update(of=Submission)
    )
    if sub is not None:
        if sub.grade is not None or now > due:
            raise Conflict("You've already submitted, and resubmission is closed.", code="RESUBMISSION_CLOSED")
    else:
        sub = Submission(assessment_id=a.id, student_id=p.id)
        db.add(sub)
    sub.submitted_at, sub.body, sub.file_id, sub.effective_due_at = now, note, file_id, due
    sub.is_late, sub.late_days, sub.penalty_percent = result.is_late, result.late_days, result.penalty_percent
    db.flush()
    h.audit(
        db,
        p,
        "academic.submitted",
        "academic",
        "Late submission" if result.is_late else "Submission received",
        target_type="assessment",
        target_id=a.id,
        meta={"late_days": result.late_days, "penalty_percent": result.penalty_percent},
    )
    return _submission_cards(db, [sub])[0]


def _submission_cards(db: Session, subs: list[Submission]) -> list[dict[str, Any]]:
    names = user_names(db, {s.student_id for s in subs})
    file_ids = [s.file_id for s in subs if s.file_id]
    files = {f.id: f for f in db.scalars(select(StoredFile).where(StoredFile.id.in_(file_ids)))} if file_ids else {}
    out = []
    for s in subs:
        f = files.get(s.file_id) if s.file_id else None
        out.append(
            {
                "id": str(s.id),
                "assignmentId": str(s.assessment_id),
                "studentId": str(s.student_id),
                "studentName": names.get(s.student_id, ""),
                "submittedAt": iso(s.submitted_at),
                "fileName": f.original_name if f else "Text submission",
                "fileSize": file_size(f.size_bytes) if f else "",
                "fileId": str(f.id) if f else None,
                "note": s.body or None,
                "status": "graded" if s.grade is not None else "late" if s.is_late else "submitted",
                "grade": float(s.grade.adjusted_score) if s.grade is not None else None,
                "feedback": s.grade.feedback if s.grade is not None else None,
                "onTime": not s.is_late,
            }
        )
    return out


def list_submissions(db: Session, p: Principal) -> list[dict[str, Any]]:
    staff = list(db.scalars(section_ids_stmt(p, "submission.read")))
    condition = Submission.student_id == p.id
    if staff:
        condition = or_(condition, Assessment.section_id.in_(staff))
    subs = list(
        db.scalars(
            select(Submission)
            .join(Assessment, Assessment.id == Submission.assessment_id)
            .where(condition, Assessment.institution_id == p.institution_id)
            .order_by(Submission.submitted_at.desc())
            .limit(1000)
        )
    )
    return _submission_cards(db, subs)


def _queue_cards(
    db: Session, rows: list[tuple[Submission, Assessment, str]], gradable: set[uuid.UUID]
) -> list[dict[str, Any]]:
    names = user_names(db, {s.student_id for s, _, _ in rows})
    file_ids = [s.file_id for s, _, _ in rows if s.file_id]
    files = {f.id: f for f in db.scalars(select(StoredFile).where(StoredFile.id.in_(file_ids)))} if file_ids else {}
    out = []
    for s, a, code in rows:
        f, g = files.get(s.file_id) if s.file_id else None, s.grade
        late_hours = (s.submitted_at - s.effective_due_at).total_seconds() / 3600
        out.append(
            {
                "submissionId": str(s.id),
                "assignmentId": str(a.id),
                "assignmentTitle": a.title,
                "courseCode": code,
                "studentId": str(s.student_id),
                "studentName": names.get(s.student_id, ""),
                "submittedAt": iso(s.submitted_at),
                "dueAt": iso(s.effective_due_at),
                "late": s.is_late,
                "lateByHours": max(0, round(late_hours, 1)) if s.is_late else 0,
                "penalty": 0 if s.waived else float(s.penalty_percent),
                "waived": bool(s.waived),
                "waiverReason": s.waiver_reason if s.waived else None,
                "maxMarks": float(a.max_marks),
                "fileName": f.original_name if f else "Text submission",
                "fileId": str(f.id) if f else None,
                "note": s.body or None,
                "status": "graded" if g is not None else "ungraded",
                "marks": float(g.raw_score) if g else None,
                "adjustedMarks": float(g.adjusted_score) if g else None,
                "feedback": g.feedback if g else None,
                "gradedAt": iso(g.graded_at) if g else None,
                "canGrade": a.section_id in gradable,
            }
        )
    return out


def grading_queue(db: Session, p: Principal) -> list[dict[str, Any]]:
    sections = list(db.scalars(section_ids_stmt(p, "submission.read")))
    if not sections:
        return []
    gradable = set(db.scalars(section_ids_stmt(p, "submission.grade")))
    rows = db.execute(
        join_section_course(
            select(Submission, Assessment, Course.code).join(Assessment, Assessment.id == Submission.assessment_id)
        )
        .where(Assessment.section_id.in_(sections))
        .order_by(Submission.submitted_at)
        .limit(1000)
    ).all()
    return _queue_cards(db, [tuple(r) for r in rows], gradable)  # type: ignore[misc]


def grade_submission(db: Session, p: Principal, submission_id: uuid.UUID, raw: float, feedback: str) -> dict[str, Any]:
    """Record or update a grade; the late penalty applies unless waived. The first grade notifies the student
    (and guardians who may see grades)."""
    sub = db.scalar(select(Submission).where(Submission.id == submission_id).with_for_update(of=Submission))
    if sub is None:
        raise NotFound()
    a = db.get(Assessment, sub.assessment_id)
    assert a is not None
    require_section(db, p, "submission.grade", a.section_id)
    if raw > a.max_marks:
        raise ValidationFailed(f"The score can't be more than {a.max_marks:g}.")
    now, first = utcnow(), sub.grade is None
    adjusted = h.adjusted_score(raw, sub.penalty_percent, sub.waived)
    if sub.grade is None:
        sub.grade = Grade(
            submission_id=sub.id, raw_score=raw, adjusted_score=adjusted, feedback=feedback, graded_at=now
        )
    else:
        sub.grade.raw_score, sub.grade.adjusted_score, sub.grade.version = raw, adjusted, sub.grade.version + 1
        sub.grade.feedback = feedback or sub.grade.feedback
        sub.grade.graded_at = now
    sub.grade.graded_by = p.id
    course = h.assessment_course(db, a)
    if first:
        student = db.get(User, sub.student_id)
        assert student is not None
        ctx = {"title": a.title, "course": course.code}
        h.notify(db, student, "grade_posted", ctx, data={"assessment_id": str(a.id)}, idempotency_key=f"grade:{sub.id}")
        h.notify_guardians(db, student, "grade_posted", ctx, "grades", key=f"grade:{sub.id}")
    h.audit(
        db,
        p,
        "academic.graded",
        "academic",
        "Grade recorded" if first else "Grade updated",
        target_type="submission",
        target_id=sub.id,
        meta={"raw": raw, "adjusted": adjusted},
    )
    db.flush()
    return _queue_cards(db, [(sub, a, course.code)], {a.section_id})[0]


def waive_penalty(db: Session, p: Principal, submission_id: uuid.UUID, reason: str) -> dict[str, Any]:
    sub = db.get(Submission, submission_id)
    if sub is None:
        raise NotFound()
    a = db.get(Assessment, sub.assessment_id)
    assert a is not None
    require_section(db, p, "penalty.waive", a.section_id)
    if not sub.is_late:
        raise Conflict("This submission has no late penalty to waive.")
    sub.waived, sub.waiver_reason, sub.waived_by = True, reason.strip(), p.id
    if sub.grade is not None:
        sub.grade.adjusted_score = sub.grade.raw_score
    h.audit(
        db,
        p,
        "academic.penalty_waived",
        "academic",
        "Late penalty waived",
        target_type="submission",
        target_id=sub.id,
        meta={"reason": reason, "penalty_percent": sub.penalty_percent},
    )
    return {"id": str(sub.id), "waived": True}


def set_late_policy(db: Session, p: Principal, assessment_id: uuid.UUID, values: dict[str, Any]) -> dict[str, Any]:
    """Assessment editors and course coordinators configure the policy; before/after are audited."""
    a = h.assessment_or_404(db, p, assessment_id)
    if not can_manage_late_policy(db, p, a):
        raise PermissionDenied()
    ensure_writable(db, db.get(Section, a.section_id))  # type: ignore[arg-type]
    before = h.late_policy_dict(a)
    h.apply_late_policy(a, values)
    a.version += 1
    h.audit(
        db,
        p,
        "academic.late_policy_changed",
        "academic",
        "Late policy changed",
        target_type="assessment",
        target_id=a.id,
        meta={"before": before, "after": values},
    )
    db.flush()
    return assessment_detail(db, a)


def late_submissions(db: Session, p: Principal, assessment_id: uuid.UUID) -> list[dict[str, Any]]:
    a = h.assessment_or_404(db, p, assessment_id)
    require_section(db, p, "penalty.waive", a.section_id)
    rows = db.execute(
        select(Submission, User.full_name)
        .join(User, User.id == Submission.student_id)
        .where(Submission.assessment_id == a.id, Submission.is_late.is_(True))
        .order_by(Submission.submitted_at)
    )
    return [
        {
            "submissionId": str(s.id),
            "studentName": name,
            "submittedAt": iso(s.submitted_at),
            "penaltyPercent": float(s.penalty_percent or 0),
            "waived": bool(s.waived),
            "waiverReason": s.waiver_reason or "",
        }
        for s, name in rows
    ]


# ============================================================
# FEATURE 09: PROJECT MILESTONES
# ============================================================


def milestones(db: Session, p: Principal, assessment_id: uuid.UUID) -> list[dict[str, Any]]:
    """Milestones ordered by date, each with its dependencies and ordering warnings."""
    a = h.assessment_or_404(db, p, assessment_id)
    ids = [m.id for m in a.milestones]
    deps: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    if ids:
        for m, d in db.execute(
            select(MilestoneDependency.milestone_id, MilestoneDependency.depends_on_id).where(
                MilestoneDependency.milestone_id.in_(ids)
            )
        ):
            deps[m].append(d)
    by_id = {m.id: m for m in a.milestones}
    return [
        {
            "id": m.id,
            "title": m.title,
            "deliverable": m.deliverable,
            "due_at": m.due_at,
            "weight": m.weight,
            "progress": m.progress,
            "position": m.position,
            "depends_on": deps[m.id],
            "warnings": [
                f"Due before its dependency '{by_id[d].title}'."
                for d in deps[m.id]
                if d in by_id and by_id[d].due_at > m.due_at
            ],
        }
        for m in sorted(a.milestones, key=lambda m: (m.due_at, m.position))
    ]


def _depends_cycle(
    db: Session, milestone_id: uuid.UUID, depends_on: list[uuid.UUID], siblings: list[uuid.UUID]
) -> bool:
    graph: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    for m, d in db.execute(
        select(MilestoneDependency.milestone_id, MilestoneDependency.depends_on_id).where(
            MilestoneDependency.milestone_id.in_(siblings)
        )
    ):
        graph[m].add(d)
    graph[milestone_id] = set(depends_on)
    seen: set[uuid.UUID] = set()
    stack = list(depends_on)
    while stack:
        node = stack.pop()
        if node == milestone_id:
            return True
        if node not in seen:
            seen.add(node)
            stack.extend(graph[node])
    return False


def save_milestone(
    db: Session,
    p: Principal,
    fields: dict[str, Any],
    *,
    assessment_id: uuid.UUID | None = None,
    milestone_id: uuid.UUID | None = None,
) -> list[dict[str, Any]]:
    """Create (assessment_id) or edit (milestone_id) a project milestone; dependencies may not form a loop."""
    milestone = db.get(Milestone, milestone_id) if milestone_id else None
    if milestone_id and milestone is None:
        raise NotFound()
    a = h.assessment_or_404(db, p, milestone.assessment_id if milestone else assessment_id)  # type: ignore[arg-type]
    
    require_section(db, p, "assessment.update", a.section_id)
    section = db.get(Section, a.section_id)
    if section is None :
        raise NotFound()
    ensure_writable(db, section)
    
    if a.kind != "project":
        raise ValidationFailed("Milestones are available for projects.")
    if fields["due_at"] > a.due_at:
        raise ValidationFailed("A milestone must be due on or before the project's due date.")

    
    depends_on = fields.pop("depends_on")
    if len(depends_on) != len(set(depends_on)):
        raise ValidationFailed("Duplicate milestone dependencies are not allowed.")
    siblings = [m.id for m in a.milestones]

    
    if not set(depends_on) <= set(siblings) or (milestone and milestone.id in depends_on):
        raise ValidationFailed("Dependencies must be other milestones of the same project.")
    if milestone is None:
        milestone = Milestone(assessment_id=a.id, position=len(a.milestones))
        db.add(milestone)
    for key, value in fields.items():
        setattr(milestone, key, value)
    db.flush()
    if _depends_cycle(db, milestone.id, depends_on, siblings):
        raise ValidationFailed("These dependencies would create a loop.", code="DEPENDENCY_CYCLE")
    db.execute(delete(MilestoneDependency).where(MilestoneDependency.milestone_id == milestone.id))
    db.add_all(MilestoneDependency(milestone_id=milestone.id, depends_on_id=d) for d in depends_on)
    h.audit(
        db,
        p,
        "academic.milestone_saved",
        "academic",
        f"Milestone '{milestone.title}' saved",
        target_type="assessment",
        target_id=a.id,
    )
    db.flush()
    db.refresh(a)
    return milestones(db, p, a.id)


# ============================================================
# FEATURE 10: TASK EFFORT ESTIMATION
# ============================================================


def _enrolled_assessment(db: Session, p: Principal, assessment_id: uuid.UUID) -> Assessment:
    a = h.assessment_or_404(db, p, assessment_id)
    if not (p.has_self("self.read") and is_enrolled(db, p.id, a.section_id)):
        raise PermissionDenied("Only students enrolled in this course have their own estimate.")
    return a


def my_estimate(db: Session, p: Principal, assessment_id: uuid.UUID) -> dict[str, Any]:
    """The student's own estimate (with history) beside the instructor's, their reported and timed hours."""
    a = _enrolled_assessment(db, p, assessment_id)
    rows = db.scalars(
        select(StudentEstimate)
        .where(StudentEstimate.student_id == p.id, StudentEstimate.assessment_id == a.id)
        .order_by(StudentEstimate.created_at.desc())
    )
    history = [{"hours": r.hours, "note": r.note, "at": r.created_at} for r in rows]
    reported = db.scalar(select(EffortLog.hours).where(EffortLog.student_id == p.id, EffortLog.assessment_id == a.id))
    timed = (
        db.scalar(
            select(func.coalesce(func.sum(TimeEntry.accumulated_seconds), 0)).where(
                TimeEntry.student_id == p.id, TimeEntry.assessment_id == a.id
            )
        )
        or 0
    )
    return {
        "assessment_id": a.id,
        "current": history[0] if history else None,
        "history": history,
        "instructor_hours": float(a.estimated_effort_hours or 0),
        "reported_actual_hours": reported,
        "timer_hours": round(timed / 3600, 2),
    }


def set_my_estimate(db: Session, p: Principal, assessment_id: uuid.UUID, hours: float, note: str) -> dict[str, Any]:
    """Every revision is kept; the instructor's estimate and the workload engine are unchanged."""
    a = _enrolled_assessment(db, p, assessment_id)
    if a.state != "published" or a.canceled_at is not None:
        raise Conflict("You can estimate published assessments only.", code="NOT_PUBLISHED")
    
    section = db.get(Section, a.section_id)

    if section is None:
        raise NotFound()

    ensure_writable(db, section)
    
    latest = db.scalar(
        select(StudentEstimate)
        .where(StudentEstimate.student_id == p.id, StudentEstimate.assessment_id == a.id)
        .order_by(StudentEstimate.created_at.desc())
        .limit(1)
    )
    if latest is None or latest.hours != hours or latest.note != note.strip():
        db.add(
            StudentEstimate(
                assessment_id=a.id, student_id=p.id, hours=hours, note=note.strip()[:300], created_at=utcnow()
            )
        )
        db.flush()
    return my_estimate(db, p, assessment_id)


def estimate_summary(db: Session, p: Principal, assessment_id: uuid.UUID) -> dict[str, Any]:
    """Staff view of students' current estimates: aggregates only, suppressed for small groups."""
    a = h.assessment_or_404(db, p, assessment_id)
    require_section(db, p, "assessment.read", a.section_id)
    active_student_ids = select(Enrollment.student_id).where(
        Enrollment.section_id == a.section_id,
        Enrollment.status == "active",
    )

    latest = (
        select(
            StudentEstimate.hours,
            func.row_number()
            .over(
                partition_by=StudentEstimate.student_id,
                order_by=StudentEstimate.created_at.desc(),
            )
            .label("rn"),
        )
        .where(
            StudentEstimate.assessment_id == a.id,
            StudentEstimate.student_id.in_(active_student_ids),
        )
        .subquery()
    ) 
    hours = [float(x) for x in db.scalars(select(latest.c.hours).where(latest.c.rn == 1))]
    min_n = int(get_setting(db, a.institution_id, "analytics.min_cohort_size"))
    out: dict[str, Any] = {
        "assessment_id": a.id,
        "instructor_hours": float(a.estimated_effort_hours or 0),
        "students": len(hours),
        "suppressed": len(hours) < min_n,
        "min_cohort": min_n,
    }
    if hours and not out["suppressed"]:
        out["median_hours"] = round(statistics.median(hours), 1)
        out["mean_hours"] = round(statistics.fmean(hours), 1)
    return out


# ============================================================
# FEATURE 11: PERSONAL WORKLOAD DASHBOARD
# ============================================================


def workload_by_course(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Estimated hours of work due within four weeks either side of today, per course, against hours actually
    logged (timer entries plus reported effort). Staff see the mean per student in their sections."""
    students = h.workload_students(db, p)
    own = len(students) == 1 and students[0].id == p.id
    sections = (
        list(db.scalars(enrolled_section_ids_stmt(p.id)))
        if own
        else list(db.scalars(section_ids_stmt(p, "workload.read")))
    )
    if not sections:
        return []
    now, ids = utcnow(), [s.id for s in students]
    window = (Assessment.due_at >= now - timedelta(days=28)) & (Assessment.due_at < now + timedelta(days=28))
    estimated = dict(
        db.execute(
            select(Assessment.section_id, func.sum(Assessment.estimated_effort_hours))
            .where(
                Assessment.section_id.in_(sections),
                Assessment.state == "published",
                Assessment.canceled_at.is_(None),
                window,
            )
            .group_by(Assessment.section_id)
        )
        .tuples()
        .all()
    )
    timed = dict(
        db.execute(
            select(Assessment.section_id, func.sum(TimeEntry.accumulated_seconds))
            .join(Assessment, Assessment.id == TimeEntry.assessment_id)
            .where(Assessment.section_id.in_(sections), TimeEntry.student_id.in_(ids))
            .group_by(Assessment.section_id)
        )
        .tuples()
        .all()
    )
    reported = dict(
        db.execute(
            select(Assessment.section_id, func.sum(EffortLog.hours))
            .join(Assessment, Assessment.id == EffortLog.assessment_id)
            .where(Assessment.section_id.in_(sections), EffortLog.student_id.in_(ids))
            .group_by(Assessment.section_id)
        )
        .tuples()
        .all()
    )
    rows: list[dict[str, Any]] = []
    for section in db.scalars(select(Section).where(Section.id.in_(sections)).options(selectinload(Section.course))):
        actual = (timed.get(section.id) or 0) / 3600 + float(reported.get(section.id) or 0)
        rows.append(
            {
                "courseId": str(section.id),
                "courseCode": section.course.code,
                "courseName": section.course.title,
                "courseColor": section.course.color,
                "estimatedHours": round(float(estimated.get(section.id) or 0), 1),
                "actualHours": round(actual / max(1, len(ids)), 1),
                "percentage": 0.0,
            }
        )
    total = sum(r["estimatedHours"] for r in rows) or 1.0
    for r in rows:
        r["percentage"] = round(100 * r["estimatedHours"] / total, 1)
    return sorted(rows, key=lambda r: -r["estimatedHours"])


# ============================================================
# FEATURE 12: WEEKLY WORKLOAD HEATMAP
# ============================================================


def workload_cells(db: Session, p: Principal, weeks: int = 4) -> list[dict[str, Any]]:
    """Per day for four weeks from this Monday: estimated hours, deadlines and load level."""
    start = week_start(utcnow().astimezone(zone(p.user.timezone)).date())
    return h.workload_day_rows(db, p, h.workload_students(db, p), [start + timedelta(days=i) for i in range(7 * weeks)])


def workload_calendar(db: Session, p: Principal, month: str | None) -> dict[str, Any]:
    first, after = h.month_range(month, utcnow().astimezone(zone(p.user.timezone)).date())
    students = h.workload_students(db, p)
    days = [first + timedelta(days=i) for i in range((after - first).days)]
    return {"month": f"{first:%Y-%m}", "students": len(students), "days": h.workload_day_rows(db, p, students, days)}


def workload_week(db: Session, p: Principal, week: str | None) -> dict[str, Any]:
    """Course x weekday for one week: study hours spread over the days before each deadline, and deadlines."""
    students = h.workload_students(db, p)
    tz = zone(p.user.timezone)
    first = h.week_start_of(week, utcnow().astimezone(tz).date())
    spread = int(get_setting(db, p.institution_id, "workload.spread_days"))
    start, end = h.local_midnight(first, tz), h.local_midnight(first + timedelta(days=7 + max(spread, 0)), tz)
    hours: dict[str, list[float]] = defaultdict(lambda: [0.0] * 7)
    due: dict[str, list[set[str]]] = defaultdict(lambda: [set() for _ in range(7)])
    for items in student_work_items(db, students, start, end, include_submitted=False).values():
        for it in items:
            for day, value in distribute(it.effort_hours, it.due_at, it.release_at, spread, tz).items():
                if 0 <= (day - first).days < 7:
                    hours[it.course_code][(day - first).days] += value
            offset = (it.due_at.astimezone(tz).date() - first).days
            if 0 <= offset < 7:
                due[it.course_code][offset].add(it.title)
    n = max(1, len(students))
    return {
        "weekStart": first.isoformat(),
        "days": [(first + timedelta(days=i)).isoformat() for i in range(7)],
        "students": len(students),
        "rows": [
            {
                "course": code,
                "hours": [round(x / n, 1) for x in hours[code]],
                "deadlines": [sorted(d) for d in due[code]],
            }
            for code in sorted(set(hours) | set(due))
        ],
    }


def workload_monthly(db: Session, p: Principal) -> dict[str, Any]:
    """Course x month of the calendar year: estimated hours and deadline counts of work due each month."""
    students = h.workload_students(db, p)
    tz = zone(p.user.timezone)
    year = utcnow().astimezone(tz).year
    hours: dict[str, list[float]] = defaultdict(lambda: [0.0] * 12)
    due: dict[str, list[set[Any]]] = defaultdict(lambda: [set() for _ in range(12)])
    items_by_student = student_work_items(
        db, students, datetime(year, 1, 1, tzinfo=tz), datetime(year + 1, 1, 1, tzinfo=tz)
    )
    for items in items_by_student.values():
        for it in items:
            local = it.due_at.astimezone(tz)
            if local.year == year:
                hours[it.course_code][local.month - 1] += float(it.effort_hours or 0)
                due[it.course_code][local.month - 1].add(it.id)
    n = max(1, len(students))
    return {
        "year": year,
        "students": len(students),
        "rows": [
            {"course": code, "hours": [round(x / n, 1) for x in hours[code]], "deadlines": [len(d) for d in due[code]]}
            for code in sorted(hours)
        ],
    }


def coordinator_calendar(db: Session, p: Principal, month: str | None) -> dict[str, Any]:
    sections = h.coordinated_sections(db, p)
    tz = zone(p.user.timezone)
    first, after = h.month_range(month, utcnow().astimezone(tz).date())
    by_day: dict[date, list[dict[str, str]]] = defaultdict(list)
    for a, course in h.deadlines_in(db, sections, h.local_midnight(first, tz), h.local_midnight(after, tz)):
        by_day[a.due_at.astimezone(tz).date()].append({"course": course.code, "title": a.title, "kind": a.kind})
    days = [first + timedelta(days=i) for i in range((after - first).days)]
    return {
        "month": f"{first:%Y-%m}",
        "days": [
            {
                "date": d.isoformat(),
                "count": len(by_day[d]),
                "items": sorted(by_day[d], key=lambda x: (x["course"], x["title"]))[:12],
            }
            for d in days
        ],
    }


def coordinator_heatmap(db: Session, p: Principal, week: str | None) -> list[dict[str, Any]]:
    """Per course: deadlines on each day of one week and in each month of that week's year."""
    sections = h.coordinated_sections(db, p)
    tz = zone(p.user.timezone)
    first = h.week_start_of(week, utcnow().astimezone(tz).date())
    rows: dict[str, dict[str, Any]] = {}
    for section in db.scalars(select(Section).where(Section.id.in_(sections)).options(selectinload(Section.course))):
        rows.setdefault(
            section.course.code,
            {
                "course": section.course.code,
                "color": section.course.color,
                "days": [0] * 7,
                "months": [0] * 12,
                "year": first.year,
                "weekStart": first.isoformat(),
            },
        )
    year_start = datetime(first.year, 1, 1, tzinfo=tz)
    for a, course in h.deadlines_in(db, sections, year_start, datetime(first.year + 1, 1, 1, tzinfo=tz)):
        local = a.due_at.astimezone(tz)
        rows[course.code]["months"][local.month - 1] += 1
        if 0 <= (local.date() - first).days < 7:
            rows[course.code]["days"][(local.date() - first).days] += 1
    return sorted(rows.values(), key=lambda r: r["course"])


# ============================================================
# FEATURE 13: DEADLINE CLASH AND OVERLOAD DETECTION
# ============================================================


def _clash_card(
    card_id: str,
    severity: str,
    title: str,
    kind: str,
    courses: list[str],
    deadlines: list[tuple[str, datetime]],
    hours: float,
    recommendation: str,
) -> dict[str, Any]:
    return {
        "id": card_id,
        "severity": severity,
        "title": title,
        "type": kind,
        "affectedCourses": courses,
        "conflictingDeadlines": [{"title": t, "dueAt": iso(d)} for t, d in deadlines],
        "combinedWorkloadHours": round(hours, 1),
        "recommendation": recommendation,
        "suggestedAlternativeDates": [],
    }


def clash_alerts(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Students: their own deadline pairs within the clash window and overloaded/stacked weeks (next 6 weeks).
    Staff: the latest term-wide clash records touching their sections."""
    window = int(get_setting(db, p.institution_id, "clash.window_hours"))
    if p.has_self("self.read") and "student" in p.role_keys:
        return _student_clashes(db, p, window)
    sections = set(db.scalars(section_ids_stmt(p, "workload.read")))
    if not sections:
        raise PermissionDenied()
    records = list(
        db.scalars(
            select(ClashRecord)
            .where(ClashRecord.institution_id == p.institution_id)
            .order_by(ClashRecord.detected_at.desc())
            .limit(200)
        )
    )
    ids = {r.assessment_a_id for r in records} | {r.assessment_b_id for r in records}
    rows = (
        {
            a.id: (a, code)
            for a, code in db.execute(
                join_section_course(select(Assessment, Course.code)).where(Assessment.id.in_(ids))
            )
        }
        if ids
        else {}
    )
    out = []
    for r in records:
        if r.assessment_a_id not in rows or r.assessment_b_id not in rows:
            continue
        (a, code_a), (b, code_b) = rows[r.assessment_a_id], rows[r.assessment_b_id]
        if not {a.section_id, b.section_id} & sections:
            continue
        exam = "exam" in (a.kind, b.kind)
        severity = "critical" if exam or r.affected_students >= 20 else "high" if r.affected_students >= 5 else "medium"
        out.append(
            _clash_card(
                str(r.id),
                severity,
                f"{code_a} {a.title} / {code_b} {b.title}: {r.affected_students} students affected",
                "exam_clash" if exam else "deadline_24h",
                sorted({code_a, code_b}),
                [(a.title, a.due_at), (b.title, b.due_at)],
                float(a.estimated_effort_hours + b.estimated_effort_hours),
                r.note or "Ask one instructor to move a deadline (deadline swap).",
            )
        )
    return out


def _student_clashes(db: Session, p: Principal, window: int) -> list[dict[str, Any]]:
    now, tz = utcnow(), zone(p.user.timezone)
    first = week_start(now.astimezone(tz).date())
    all_items = student_work_items(
        db, [p.user], now - timedelta(days=7), now + timedelta(days=42), include_submitted=False
    )[p.id]
    items = sorted((i for i in all_items if i.kind != "task" and i.due_at >= now), key=lambda i: i.due_at)
    out = []
    for n, a in enumerate(items):
        for b in items[n + 1 :]:
            if (b.due_at - a.due_at).total_seconds() > window * 3600:
                break
            if a.course_code == b.course_code:
                continue
            exam = "exam" in (a.kind, b.kind)
            out.append(
                _clash_card(
                    f"c-{a.id}-{b.id}",
                    "critical" if exam or (a.major and b.major) else "high",
                    f"{a.course_code} and {b.course_code} due within {window} h",
                    "exam_clash" if exam else "deadline_24h",
                    [a.course_code, b.course_code],
                    [(a.title, a.due_at), (b.title, b.due_at)],
                    a.effort_hours + b.effort_hours,
                    f"Start {a.title} early, or request an extension if both can't fit.",
                )
            )
    for k in range(4):
        week = h.week_summary(db, p.user, first + timedelta(weeks=k), all_items)
        if week["level"] == "overloaded" or week["stacked"]:
            start = h.local_midnight(week["week_start"], tz)
            in_week = [i for i in items if start <= i.due_at < start + timedelta(days=7)]
            overloaded = week["level"] == "overloaded"
            out.append(
                _clash_card(
                    f"w-{week['week_start']}",
                    "high" if overloaded else "medium",
                    f"Week of {week['week_start']:%d %b}: {week['hours']:.0f} h estimated ({week['major_due_count']} major deadlines)",
                    "excessive_workload" if overloaded else "major_assessments_week",
                    sorted({i.course_code for i in in_week}),
                    [(i.title, i.due_at) for i in in_week],
                    week["hours"],
                    "Spread the work across the week; your planner can schedule study blocks.",
                )
            )
    return out


def term_clash_pass(db: Session, institution_id: uuid.UUID, run_key: str, now: datetime | None = None) -> int:
    """Worker job: record every clashing pair of major published assessments due in the next 120 days."""
    now = now or utcnow()
    if db.scalar(
        select(ClashRecord.id).where(ClashRecord.run_key == run_key, ClashRecord.institution_id == institution_id)
    ):
        return 0
    min_weight, major_kinds, window, tz_name = h.clash_settings(db, institution_id)
    majors = [
        a
        for a in db.scalars(
            select(Assessment)
            .where(
                Assessment.institution_id == institution_id,
                Assessment.state == "published",
                Assessment.canceled_at.is_(None),
                Assessment.due_at >= now - timedelta(days=1),
                Assessment.due_at < now + timedelta(days=120),
            )
            .order_by(Assessment.due_at)
        )
        if is_major(a.kind, float(a.weight), min_weight, major_kinds)
    ]
    members: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    if majors:
        for sid, student in db.execute(
            select(Enrollment.section_id, Enrollment.student_id).where(
                Enrollment.section_id.in_({a.section_id for a in majors}), Enrollment.status == "active"
            )
        ):
            members[sid].add(student)
    count = 0
    for n, a in enumerate(majors):
        for b in majors[n + 1 :]:
            if b.due_at - a.due_at > timedelta(hours=max(window, 48)):
                break  # sorted by due date: nothing later can clash with `a`
            if a.section_id == b.section_id or not deadlines_clash(a.due_at, b.due_at, window, tz_name):
                continue
            overlap = len(members[a.section_id] & members[b.section_id])
            if overlap:
                db.add(
                    ClashRecord(
                        institution_id=institution_id,
                        run_key=run_key,
                        assessment_a_id=a.id,
                        assessment_b_id=b.id,
                        affected_students=overlap,
                        detected_at=now,
                    )
                )
                count += 1
    db.flush()
    return count


# ============================================================
# FEATURE 14: SMART STUDY PLANNER
# ============================================================


def study_blocks(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require("studyplan.manage")
    now = utcnow()
    blocks = list(
        db.scalars(
            select(StudyBlock)
            .where(StudyBlock.student_id == p.id, StudyBlock.end_at >= now - timedelta(days=7))
            .order_by(StudyBlock.start_at)
        )
    )
    return h.block_cards(db, blocks, zone(p.user.timezone), now)


def regenerate_plan(db: Session, p: Principal, horizon_days: int = 28) -> dict[str, Any]:
    """Replace unaccepted future suggestions with a fresh plan around classes and kept blocks, for the remaining
    hours of each upcoming assessment (estimate minus time logged and time already planned)."""
    p.require("studyplan.manage")
    student, now = p.user, utcnow()
    prefs = h.preferences_for(db, student.id)
    db.execute(
        delete(StudyBlock).where(
            StudyBlock.student_id == student.id,
            StudyBlock.locked.is_(False),
            StudyBlock.status == "suggested",
            StudyBlock.start_at >= now,
        )
    )
    kept = db.scalars(select(StudyBlock).where(StudyBlock.student_id == student.id, StudyBlock.end_at > now)).all()
    planned: dict[uuid.UUID, float] = defaultdict(float)
    for b in kept:
        if b.assessment_id:
            planned[b.assessment_id] += (b.end_at - b.start_at).total_seconds() / 3600
    logged = dict(
        db.execute(
            select(TimeEntry.assessment_id, func.sum(TimeEntry.accumulated_seconds))
            .where(TimeEntry.student_id == student.id)
            .group_by(TimeEntry.assessment_id)
        )
        .tuples()
        .all()
    )
    upcoming = student_work_items(db, [student], now, now + timedelta(days=horizon_days), include_submitted=False)[
        student.id
    ]
    items = []
    for it in upcoming:
        remaining = (
            it.effort_hours - (logged.get(it.id) or 0) / 3600 - planned[it.id] if it.source == "assessment" else 0
        )
        if remaining > 0 and it.due_at > now:
            items.append(PlanItem(it.id, it.title, it.due_at, remaining))
    settings = PlanPrefs(
        block_minutes=prefs.study_block_minutes or 60,
        study_days=frozenset(prefs.study_days or range(7)),
        window_start=parse_hhmm(prefs.study_window_start) or time(8),
        window_end=parse_hhmm(prefs.study_window_end) or time(22),
        quiet_start=parse_hhmm(prefs.quiet_hours_start),
        quiet_end=parse_hhmm(prefs.quiet_hours_end),
        daily_max_hours=prefs.daily_available_hours or 4.0,
        buffer_hours=int(get_setting(db, student.institution_id, "studyplan.buffer_hours")),
    )
    busy = h.class_meetings(db, student, now, now + timedelta(days=horizon_days))
    result = plan_study_blocks(
        items, settings, zone(student.timezone), now, busy, [(b.start_at, b.end_at) for b in kept]
    )
    titles = {i.assessment_id: i.title for i in items}
    unscheduled = [
        {"assessment_id": str(k), "title": titles.get(k, ""), "hours": v} for k, v in result.unscheduled.items()
    ]
    db.execute(
        update(StudyPlan)
        .where(StudyPlan.student_id == student.id, StudyPlan.status == "active")
        .values(status="superseded")
    )
    plan = StudyPlan(
        student_id=student.id,
        status="active",
        horizon_start=now,
        horizon_end=now + timedelta(days=horizon_days),
        blocks_created=len(result.blocks),
        blocks_kept=len(kept),
        unscheduled=unscheduled,
        notes=list(result.notes),
    )
    db.add(plan)
    db.flush()
    db.add_all(
        StudyBlock(student_id=student.id, plan_id=plan.id, assessment_id=aid, start_at=s, end_at=e, status="suggested")
        for aid, s, e in result.blocks
    )
    db.flush()
    return {
        "plan_id": str(plan.id),
        "created": len(result.blocks),
        "kept": len(kept),
        "unscheduled": unscheduled,
        "notes": result.notes,
    }


def accept_block(db: Session, p: Principal, block_id: uuid.UUID) -> dict[str, Any]:
    block = h.own_block(db, p, block_id)
    block.status, block.locked = "accepted", True
    db.flush()
    return h.block_cards(db, [block], zone(p.user.timezone), utcnow())[0]


def move_block(db: Session, p: Principal, block_id: uuid.UUID, day: str, start: str, end: str) -> dict[str, Any]:
    """Move a block (local date and times); it may not overlap another block and becomes kept."""
    block = h.own_block(db, p, block_id)
    tz = zone(p.user.timezone)
    try:
        when = date.fromisoformat(day)
        start_at = datetime.combine(when, time.fromisoformat(start), tzinfo=tz)
        end_at = datetime.combine(when, time.fromisoformat(end), tzinfo=tz)
    except ValueError as exc:
        raise ValidationFailed("Give a valid date and times.") from exc
    if end_at <= start_at or end_at - start_at > timedelta(hours=6):
        raise ValidationFailed("A study block must end after it starts and be at most 6 hours.")
    overlap = db.scalar(
        select(StudyBlock.id).where(
            StudyBlock.student_id == p.id,
            StudyBlock.id != block.id,
            StudyBlock.start_at < end_at,
            StudyBlock.end_at > start_at,
        )
    )
    if overlap:
        raise Conflict("That time overlaps another study block. Choose a free time.", code="BLOCK_OVERLAP")
    block.start_at, block.end_at, block.locked = start_at, end_at, True
    db.flush()
    return h.block_cards(db, [block], tz, utcnow())[0]


def delete_block(db: Session, p: Principal, block_id: uuid.UUID) -> dict[str, Any]:
    db.delete(h.own_block(db, p, block_id))
    return {"deleted": True}


# ============================================================
# FEATURE 15: CROSS-COURSE WORKLOAD BALANCING
# ============================================================


def instructor_workload(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Estimated weekly hours per instructor: timetabled contact hours, 1.5 h preparation per section and
    15 minutes per ungraded submission (a planning estimate, not a time record)."""
    sections = set(db.scalars(section_ids_stmt(p, "workload.read"))) | set(
        db.scalars(section_ids_stmt(p, "analytics.read"))
    )
    if not sections:
        raise PermissionDenied()
    assignments = db.execute(
        select(InstructorAssignment, User, Section)
        .join(User, User.id == InstructorAssignment.instructor_id)
        .join(Section, Section.id == InstructorAssignment.section_id)
        .where(InstructorAssignment.section_id.in_(sections))
        .options(selectinload(Section.course).selectinload(Course.department))
    ).all()
    students = dict(
        db.execute(
            select(Enrollment.section_id, func.count())
            .where(Enrollment.section_id.in_(sections), Enrollment.status == "active")
            .group_by(Enrollment.section_id)
        )
        .tuples()
        .all()
    )
    pending = dict(
        db.execute(
            select(Assessment.section_id, func.count())
            .select_from(Submission)
            .join(Assessment, Assessment.id == Submission.assessment_id)
            .outerjoin(Grade, Grade.submission_id == Submission.id)
            .where(Assessment.section_id.in_(sections), Grade.id.is_(None))
            .group_by(Assessment.section_id)
        )
        .tuples()
        .all()
    )
    per: dict[uuid.UUID, dict[str, Any]] = {}
    for _, user, section in assignments:
        row = per.setdefault(
            user.id,
            {
                "instructor": user.full_name,
                "department": user.department or section.course.department.name,
                "courses": 0,
                "students": 0,
                "pendingGrading": 0,
                "weeklyHours": 0.0,
            },
        )
        contact = 0.0
        for meeting in section.schedule or []:
            begin, finish = parse_hhmm(str(meeting.get("start"))), parse_hhmm(str(meeting.get("end")))
            if begin and finish:
                contact += max(0, (finish.hour * 60 + finish.minute) - (begin.hour * 60 + begin.minute)) / 60
        waiting = pending.get(section.id, 0)
        row["courses"] += 1
        row["students"] += students.get(section.id, 0)
        row["pendingGrading"] += waiting
        row["weeklyHours"] += contact + 1.5 + waiting * 0.25
    out = []
    for row in per.values():
        row["weeklyHours"] = round(row["weeklyHours"], 1)
        row["loadPercent"] = round(100 * row["weeklyHours"] / 40)
        out.append(row)
    return sorted(out, key=lambda r: -r["loadPercent"])


def deadline_swaps(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Deadline-change requests in the caller's sections, with same-cohort deadlines near the proposed date."""
    sections = set(db.scalars(section_ids_stmt(p, "workload.read"))) | set(
        db.scalars(section_ids_stmt(p, "assessment.read"))
    )
    if not sections:
        return []
    return _swap_cards(
        db, p, DeadlineChangeRequest.assessment_id.in_(select(Assessment.id).where(Assessment.section_id.in_(sections)))
    )


def _swap_cards(db: Session, p: Principal, condition: Any) -> list[dict[str, Any]]:
    window = timedelta(hours=int(get_setting(db, p.institution_id, "clash.window_hours")))
    rows = db.execute(
        select(DeadlineChangeRequest, Assessment, Section)
        .join(Assessment, Assessment.id == DeadlineChangeRequest.assessment_id)
        .join(Section, Section.id == Assessment.section_id)
        .where(condition)
        .options(selectinload(Section.course))
        .order_by(DeadlineChangeRequest.created_at.desc())
    ).all()
    names = user_names(db, {r.requested_by for r, _, _ in rows})
    out = []
    for r, a, section in rows:
        near = (
            db.scalars(
                select(Course.code)
                .join(Section, Section.course_id == Course.id)
                .join(Assessment, Assessment.section_id == Section.id)
                .where(
                    Section.cohort_id == section.cohort_id,
                    Section.id != section.id,
                    Assessment.state == "published",
                    Assessment.due_at > r.proposed_due_at - window,
                    Assessment.due_at < r.proposed_due_at + window,
                )
            ).all()
            if section.cohort_id
            else []
        )
        out.append(
            {
                "id": str(r.id),
                "courseId": str(section.id),
                "courseCode": section.course.code,
                "assessmentTitle": a.title,
                "instructor": names.get(r.requested_by, ""),
                "currentDeadline": iso(a.due_at),
                "requestedDeadline": iso(r.proposed_due_at),
                "reason": r.reason,
                "status": {"open": "pending", "accepted": "approved"}.get(r.status, "rejected"),
                "conflictsWith": sorted(set(near)),
                "at": iso(r.created_at),
                "decisionComment": r.decision_comment,
            }
        )
    return out


def review_swap(db: Session, p: Principal, swap_id: uuid.UUID, decision: str, comment: str) -> dict[str, Any]:
    """Approving moves the assessment's due date (students are notified); either way the decision is recorded."""
    swap = db.scalar(select(DeadlineChangeRequest).where(DeadlineChangeRequest.id == swap_id).with_for_update())
    if swap is None:
        raise NotFound()
    a = db.get(Assessment, swap.assessment_id)
    assert a is not None
    require_section(db, p, "deadline_swap.decide", a.section_id)
    if swap.status != "open":
        raise Conflict("This request was already decided.", code="INVALID_STATE")
    if len(comment.strip()) < 5:
        raise ValidationFailed("Add a comment of at least 5 characters.", code="COMMENT_REQUIRED")
    if decision == "approved":
        _reschedule(db, p, a, swap.proposed_due_at)
    swap.status = "accepted" if decision == "approved" else "declined"
    swap.decided_by, swap.decision_comment = p.id, comment.strip()
    h.audit(
        db,
        p,
        f"academic.deadline_swap_{swap.status}",
        "academic",
        f"Deadline change {swap.status}",
        target_type="assessment",
        target_id=a.id,
    )
    db.flush()
    return _swap_cards(db, p, DeadlineChangeRequest.id == swap.id)[0]


def deadline_distribution(db: Session, p: Principal, weeks: int = 8) -> list[dict[str, Any]]:
    sections = h.coordinated_sections(db, p)
    tz = zone(p.user.timezone)
    first = week_start(utcnow().astimezone(tz).date())
    out: list[dict[str, Any]] = [
        {
            "week": f"W{i + 1}",
            "weekStart": (first + timedelta(weeks=i)).isoformat(),
            "assignments": 0,
            "quizzes": 0,
            "exams": 0,
            "projects": 0,
        }
        for i in range(weeks)
    ]
    bucket = {"quiz": "quizzes", "exam": "exams", "project": "projects", "presentation": "projects"}
    start = h.local_midnight(first, tz)
    for a, _ in h.deadlines_in(db, sections, start, start + timedelta(weeks=weeks)):
        out[(a.due_at.astimezone(tz).date() - first).days // 7][bucket.get(a.kind, "assignments")] += 1
    return out


# ============================================================
# FEATURE 16: TIME TRACKING PER TASK
# ============================================================


def timer_sessions(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require("studyplan.manage")
    entries = list(
        db.scalars(
            select(TimeEntry).where(TimeEntry.student_id == p.id).order_by(TimeEntry.started_at.desc()).limit(200)
        )
    )
    return h.timer_cards(db, entries, zone(p.user.timezone))


def log_timer_session(
    db: Session, p: Principal, task_id: str, minutes: int, mode: str, title: str, when: datetime | None
) -> dict[str, Any]:
    """Store a finished focus session as a time entry (breaks aren't study time and aren't stored)."""
    p.require("timelog.manage")
    if mode != "focus":
        return {"stored": False}
    try:
        assessment_id: uuid.UUID | None = uuid.UUID(task_id)
    except (TypeError, ValueError):
        assessment_id = None
    if assessment_id is not None:
        a = db.get(Assessment, assessment_id)
        if a is None or not is_enrolled(db, p.id, a.section_id):
            raise NotFound("We couldn't find that assessment in your courses.")
    now = utcnow()
    end = min(when, now) if when is not None else now
    if end < now - timedelta(days=30):
        raise ValidationFailed("You can log sessions from the last 30 days.")
    entry = TimeEntry(
        student_id=p.id,
        assessment_id=assessment_id,
        started_at=end - timedelta(minutes=minutes),
        ended_at=end,
        accumulated_seconds=minutes * 60,
        state="stopped",
        source="manual",
        note=title or "Focus session",
    )
    db.add(entry)
    db.flush()
    return h.timer_cards(db, [entry], zone(p.user.timezone))[0]


def advisee_time_tracking(db: Session, p: Principal, student_id: uuid.UUID, days: int) -> dict[str, Any]:
    """An advisor compares an advisee's logged time with their estimates. Needs the student's "detail"
    visibility; every read is audited."""
    p.require("timelog.read_assigned")
    if advisor_level(db, p, student_id) != "detail":
        raise NotFound("This student shares only aggregate information with advisors.")
    student = db.get(User, student_id)
    if student is None:
        raise NotFound()
    now = utcnow()
    since = now - timedelta(days=days)
    logged: dict[uuid.UUID | None, float] = defaultdict(float)
    for assessment_id, seconds in db.execute(
        select(TimeEntry.assessment_id, func.sum(TimeEntry.accumulated_seconds))
        .where(TimeEntry.student_id == student_id, TimeEntry.state == "stopped", TimeEntry.started_at >= since)
        .group_by(TimeEntry.assessment_id)
    ):
        logged[assessment_id] = (seconds or 0) / 3600
    items = [
        i
        for i in student_work_items(db, [student], since, now + timedelta(days=28))[student.id]
        if i.source == "assessment"
    ]
    latest = (
        select(
            StudentEstimate.assessment_id,
            StudentEstimate.hours,
            func.row_number()
            .over(partition_by=StudentEstimate.assessment_id, order_by=StudentEstimate.created_at.desc())
            .label("rn"),
        )
        .where(StudentEstimate.student_id == student_id)
        .subquery()
    )
    estimates = dict(db.execute(select(latest.c.assessment_id, latest.c.hours).where(latest.c.rn == 1)).tuples().all())
    rows: list[dict[str, Any]] = []
    for it in items:
        own = estimates.get(it.id)
        estimated = float(own) if own is not None else float(it.effort_hours or 0)
        actual = round(logged.get(it.id, 0.0), 2)
        rows.append(
            {
                "assessmentId": str(it.id),
                "title": it.title,
                "courseCode": it.course_code,
                "dueAt": iso(it.due_at),
                "estimatedHours": round(estimated, 2),
                "estimateSource": "student" if own is not None else "instructor",
                "loggedHours": actual,
                "varianceHours": round(actual - estimated, 2),
                "submitted": it.submitted,
            }
        )
    seen = {it.id for it in items}
    other = round(sum(v for k, v in logged.items() if k is None or k not in seen), 2)
    h.audit(
        db,
        p,
        "read.advisee_time_logs",
        "read",
        "Advisor viewed a student's time logs",
        target_type="user",
        target_id=student_id,
    )
    return {
        "studentId": str(student_id),
        "studentName": student.full_name,
        "periodDays": days,
        "rows": sorted(rows, key=lambda r: r["dueAt"] or ""),
        "totalEstimatedHours": round(sum(r["estimatedHours"] for r in rows), 2),
        "totalLoggedHours": round(sum(r["loggedHours"] for r in rows) + other, 2),
        "otherLoggedHours": other,
    }


# ============================================================
# FEATURE 17: MULTI-CHANNEL REMINDERS
# ============================================================


def _notification_card(n: Notification) -> dict[str, Any]:
    data = n.data or {}
    link = (
        f"/assignments/{data['assessment_id']}"
        if data.get("assessment_id")
        else "/extensions"
        if data.get("extension_id")
        else "/support"
        if data.get("ticket_id")
        else None
    )
    return {
        "id": str(n.id),
        "category": UI_NOTIFICATION_CATEGORY.get(n.kind, "system"),
        "kind": n.kind,
        "title": n.title,
        "body": n.body,
        "why": n.why,
        "at": iso(n.created_at),
        "read": n.read_at is not None,
        "link": link,
        "courseCode": data.get("course_code"),
    }


def notifications(db: Session, p: Principal) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(Notification).where(Notification.user_id == p.id).order_by(Notification.created_at.desc()).limit(200)
    )
    return [_notification_card(n) for n in rows]


def _own_notification(db: Session, p: Principal, notification_id: uuid.UUID) -> Notification:
    note = db.get(Notification, notification_id)
    if note is None or note.user_id != p.id:
        raise NotFound()
    return note


def mark_notification_read(db: Session, p: Principal, notification_id: uuid.UUID) -> dict[str, Any]:
    note = _own_notification(db, p, notification_id)
    note.read_at = note.read_at or utcnow()
    return {"ok": True}


def mark_all_notifications_read(db: Session, p: Principal) -> dict[str, Any]:
    db.execute(
        update(Notification)
        .where(Notification.user_id == p.id, Notification.read_at.is_(None))
        .values(read_at=utcnow())
    )
    return {"ok": True}


def delete_notification(db: Session, p: Principal, notification_id: uuid.UUID) -> dict[str, Any]:
    db.delete(_own_notification(db, p, notification_id))
    return {"deleted": True}


def _template_row(kind: str, overrides: dict[str, dict[str, str]]) -> dict[str, Any]:
    base, own = TEMPLATES[kind], overrides.get(kind) or {}
    placeholders = set().union(*(template_placeholders(base[f]) for f in TEMPLATE_FIELDS))
    return {
        "kind": kind,
        **{f: own.get(f, base[f]) for f in TEMPLATE_FIELDS},
        "default": dict(base),
        "placeholders": sorted(placeholders),
        "customized": bool(own),
        "locked": kind in LOCKED_TEMPLATE_KINDS,
        "maxLength": dict(TEMPLATE_MAX_LEN),
    }


def notification_templates(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require("config.manage")
    overrides = h.template_overrides(db, p.institution_id)
    return [_template_row(kind, overrides) for kind in TEMPLATES]


def update_notification_template(db: Session, p: Principal, kind: str, fields: dict[str, str]) -> dict[str, Any]:
    """Store only the wording that differs from the built-in template (validated: placeholders, length, lock)."""
    p.require("config.manage")
    if kind not in TEMPLATES:
        raise NotFound()
    base, current = TEMPLATES[kind], h.template_overrides(db, p.institution_id)
    merged = {**base, **(current.get(kind) or {}), **fields}
    h.validate_template_overrides({kind: {f: merged[f] for f in TEMPLATE_FIELDS}})  # refuses locked kinds too
    changed = {f: merged[f].strip() for f in TEMPLATE_FIELDS if merged[f].strip() != base[f]}
    new_all = {k: v for k, v in current.items() if k != kind} | ({kind: changed} if changed else {})
    if new_all:
        h.set_setting(db, p, "notifications.templates", new_all)
    else:
        h.reset_setting(db, p, "notifications.templates")
    return _template_row(kind, new_all)


def reset_notification_template(db: Session, p: Principal, kind: str) -> dict[str, Any]:
    p.require("config.manage")
    if kind not in TEMPLATES:
        raise NotFound()
    current = h.template_overrides(db, p.institution_id)
    if kind in current:
        new_all = {k: v for k, v in current.items() if k != kind}
        if new_all:
            h.set_setting(db, p, "notifications.templates", new_all)
        else:
            h.reset_setting(db, p, "notifications.templates")
        current = new_all
    return _template_row(kind, current)


def send_deadline_reminders(db: Session, now: datetime | None = None) -> int:
    """Worker job: remind students (and guardians who may see deadlines) at the configured offsets before each
    unsubmitted assessment's effective due date. One reminder per assessment, student, due date and offset."""
    now = now or utcnow()
    sent = 0
    for institution in db.scalars(select(Institution)):
        offsets = sorted(int(o) for o in get_setting(db, institution.id, "reminders.offsets_minutes"))
        if not offsets:
            continue
        horizon = now + timedelta(minutes=max(offsets))
        rows = db.execute(
            join_section_course(select(Assessment, Course.code, Enrollment.student_id))
            .join(Enrollment, (Enrollment.section_id == Section.id) & (Enrollment.status == "active"))
            .where(
                Assessment.institution_id == institution.id,
                Assessment.state == "published",
                Assessment.canceled_at.is_(None),
                Assessment.due_at > now - timedelta(days=60),
                Assessment.due_at <= horizon,
            )
        ).all()
        if not rows:
            continue
        student_ids = list({sid for _, _, sid in rows})
        assessment_ids = list({a.id for a, _, _ in rows})
        overrides = overrides_for(db, student_ids, assessment_ids)
        submitted = set(submissions_for(db, student_ids, assessment_ids))
        users = load_users(db, student_ids)
        for a, code, sid in rows:
            due = max(a.due_at, overrides.get((sid, a.id), a.due_at))
            applicable = [o for o in offsets if due - timedelta(minutes=o) <= now]
            if (sid, a.id) in submitted or not (now < due <= horizon) or not applicable or sid not in users:
                continue
            offset, student = min(applicable), users[sid]
            key = f"reminder:{a.id}:{sid}:{int(due.timestamp())}:{offset}"
            ctx = {
                "title": a.title,
                "course": code,
                "when": format_when(due, student.timezone),
                "relative": relative_offset(offset),
            }
            if h.notify(
                db,
                student,
                "reminder",
                ctx,
                data={"assessment_id": str(a.id), "course_code": code},
                idempotency_key=key,
                now=now,
            ):
                sent += 1
                h.notify_guardians(db, student, "reminder", ctx, "deadlines", key)
    db.flush()
    return sent


def process_deliveries(db: Session, now: datetime | None = None, limit: int = 200) -> int:
    """Worker job: attempt queued email deliveries (and deferred ones whose quiet hours ended)."""
    now = now or utcnow()
    due = db.scalars(
        select(NotificationDelivery)
        .where(NotificationDelivery.status.in_(("queued", "deferred")), NotificationDelivery.next_attempt_at <= now)
        .order_by(NotificationDelivery.next_attempt_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    ).all()
    for delivery in due:
        delivery.status = "queued"
        h.deliver(db, delivery, now)
    db.flush()
    return len(due)


def send_digests(db: Session, now: datetime | None = None) -> int:
    """Worker job: a daily (or Monday-weekly) summary of the coming week for users who asked for one."""
    now = now or utcnow()
    rows = db.execute(
        select(User, UserPreferences)
        .join(UserPreferences, UserPreferences.user_id == User.id)
        .where(UserPreferences.digest.in_(("daily", "weekly")), User.status == "active")
    ).all()
    users = [u for u, pref in rows if pref.digest == "daily" or now.weekday() == 0]
    if not users:
        return 0
    items = student_work_items(db, users, now - timedelta(days=8), now + timedelta(days=8), include_submitted=False)
    sent = 0
    for user in users:
        week = h.week_summary(db, user, now.astimezone(zone(user.timezone)).date(), items[user.id])
        summary = (
            f"This week: about {week['hours']:.1f} hours of estimated work, {week['major_due_count']} major deadlines. "
            f"Your week looks {week['level']}."
        )
        period = user.preferences.digest if user.preferences else "daily"
        if h.notify(
            db, user, "digest", {"period": period, "summary": summary}, idempotency_key=f"digest:{user.id}:{now.date()}"
        ):
            sent += 1
    return sent


# ============================================================
# FEATURE 18: ESCALATION ALERTS
# ============================================================


def _alert_row(alert: EscalationAlert, name: str) -> dict[str, Any]:
    return {
        "id": alert.id,
        "student_id": alert.student_id,
        "student_name": name,
        "rule_key": alert.rule_key,
        "level": alert.level,
        "reasons": alert.reasons,
        "status": alert.status,
        "created_at": alert.created_at,
        "why": "Rule-based alert for human review. It doesn't make any decision about the student.",
    }


def alerts(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Escalation alerts addressed to the caller (and only those), newest first."""
    rows = list(
        db.scalars(
            select(EscalationAlert)
            .where(cast(EscalationAlert.recipient_ids, JSONB).contains([str(p.id)]))
            .order_by(EscalationAlert.created_at.desc())
            .limit(200)
        )
    )
    names = user_names(db, {a.student_id for a in rows})
    return [_alert_row(a, names.get(a.student_id, "")) for a in rows]


def acknowledge_alert(db: Session, p: Principal, alert_id: uuid.UUID) -> dict[str, Any]:
    """Mark an alert as reviewed (audited once). It changes nothing about the student."""
    alert = db.get(EscalationAlert, alert_id)
    if alert is None or str(p.id) not in alert.recipient_ids:
        raise NotFound()
    if alert.status != "acknowledged":
        alert.status = "acknowledged"
        h.audit(
            db,
            p,
            "academic.alert_acknowledged",
            "academic",
            f"Escalation alert ({alert.rule_key}) acknowledged",
            target_type="escalation_alert",
            target_id=alert.id,
        )
    return _alert_row(alert, user_names(db, {alert.student_id}).get(alert.student_id, ""))


def _raise_alert(
    db: Session,
    student: User,
    rule: str,
    level: str,
    reasons: list[dict[str, Any]],
    recipients: list[User],
    run_key: str,
    summary: str,
    why: str,
) -> bool:
    if not recipients or db.scalar(select(EscalationAlert.id).where(EscalationAlert.run_key == run_key)):
        return False
    db.add(
        EscalationAlert(
            student_id=student.id,
            rule_key=rule,
            level=level,
            reasons=reasons,
            recipient_ids=[str(r.id) for r in recipients],
            run_key=run_key,
        )
    )
    for r in recipients:
        h.notify(
            db,
            r,
            "escalation",
            {"student_name": "You" if r.id == student.id else student.full_name, "summary": summary, "why": why},
            data={"student_id": str(student.id), "rule": rule},
            idempotency_key=f"{run_key}:{r.id}",
        )
    db.flush()
    return True


def run_escalations(db: Session, now: datetime | None = None) -> int:
    """Worker job. Missed: tell the student. Repeated missed (threshold in the window): tell advisor, instructors,
    TAs and guardians who may see submission status. At-risk advisees: tell the advisor (weekly per level)."""
    now = now or utcnow()
    created = 0
    for institution in db.scalars(select(Institution)):
        rules = get_setting(db, institution.id, "escalation.rules")
        window = timedelta(days=int(rules["repeated_missed_window_days"]))
        rows = db.execute(
            join_section_course(select(Assessment, Course.code, Enrollment.student_id))
            .join(Enrollment, (Enrollment.section_id == Section.id) & (Enrollment.status == "active"))
            .where(
                Assessment.institution_id == institution.id,
                Assessment.state == "published",
                Assessment.canceled_at.is_(None),
                Assessment.due_at < now,
                Assessment.due_at >= now - window,
            )
        ).all()
        student_ids = list({sid for _, _, sid in rows})
        assessment_ids = list({a.id for a, _, _ in rows})
        overrides = overrides_for(db, student_ids, assessment_ids)
        submitted = set(submissions_for(db, student_ids, assessment_ids))
        misses: dict[uuid.UUID, list[tuple[Assessment, str]]] = defaultdict(list)
        for a, code, sid in rows:
            if max(a.due_at, overrides.get((sid, a.id), a.due_at)) < now and (sid, a.id) not in submitted:
                misses[sid].append((a, code))
        users = load_users(db, list(misses))
        for sid, items in misses.items():
            student = users.get(sid)
            if student is None:
                continue
            if rules["missed_enabled"]:
                for a, code in items:
                    created += _raise_alert(
                        db,
                        student,
                        "missed",
                        "watch",
                        [{"code": "MISSED", "text": f"No submission for {code} {a.title}."}],
                        [student],
                        f"esc:missed:{a.id}:{sid}",
                        f"You missed {code} {a.title}.",
                        "Nothing was submitted by the due date. You can contact your instructor.",
                    )
            if len(items) >= int(rules["repeated_missed_threshold"]):
                sections = {a.section_id for a, _ in items}
                recipients: list[User] = []
                if rules["notify_advisor"]:
                    recipients += list(
                        db.scalars(
                            select(User)
                            .join(AdvisorAssignment, AdvisorAssignment.advisor_id == User.id)
                            .where(AdvisorAssignment.student_id == sid, AdvisorAssignment.active.is_(True))
                        )
                    )
                for section_id in sections:
                    if rules["notify_instructor"]:
                        recipients += h.section_instructors(db, section_id)
                    if rules.get("notify_ta", True):
                        recipients += list(
                            db.scalars(
                                select(User)
                                .join(TAAssignment, TAAssignment.ta_id == User.id)
                                .where(TAAssignment.section_id == section_id)
                            )
                        )
                if rules.get("notify_guardian", True):
                    recipients += h.guardian_recipients(db, student, "submission_status")
                text = f"{len(items)} missed assessments in the last {window.days} days."
                created += _raise_alert(
                    db,
                    student,
                    "repeated_missed",
                    "elevated",
                    [{"code": "REPEATED_MISSED", "text": text}],
                    list({r.id: r for r in recipients}.values()),
                    f"esc:repeat:{sid}:{now.date().isoformat()}",
                    text,
                    "You support this student, and the repeated-missed rule fired. Review before acting.",
                )
        minimum = RISK_LEVEL_ORDER.index(rules["at_risk_min_level"])
        advised = db.execute(
            select(AdvisorAssignment.student_id, AdvisorAssignment.advisor_id)
            .join(User, User.id == AdvisorAssignment.student_id)
            .where(AdvisorAssignment.active.is_(True), User.institution_id == institution.id)
        ).all()
        people = load_users(db, {i for row in advised for i in row})
        for student_id, advisor_id in advised:
            student, advisor = people.get(student_id), people.get(advisor_id)
            if student is None or advisor is None:
                continue
            risk = student_risk(db, student, now)
            if RISK_LEVEL_ORDER.index(risk["level"]) >= minimum:
                created += _raise_alert(
                    db,
                    student,
                    "at_risk",
                    risk["level"],
                    risk["reasons"],
                    [advisor],
                    f"esc:risk:{student.id}:{now.date().isocalendar()[1]}:{risk['level']}",
                    f"Early-warning level: {risk['level']}.",
                    "You're this student's advisor and the early-warning rule fired.",
                )
    return created


# ============================================================
# FEATURE 19: GROUP PROJECT TASK BOARD
# ============================================================

GROUP_SIZE_MIN, GROUP_SIZE_MAX = 2, 10


def _boards_for(db: Session, p: Principal) -> list[Board]:
    """Boards the caller is a member of, plus boards in sections they manage boards for."""
    condition: ColumnElement[bool] = Board.id.in_(select(BoardMember.board_id).where(BoardMember.user_id == p.id))
    staff = list(db.scalars(section_ids_stmt(p, "board.manage")))
    if staff:
        condition = or_(condition, Board.section_id.in_(staff))
    return list(db.scalars(select(Board).where(condition).order_by(Board.created_at)))


def _board(db: Session, p: Principal, board_id: uuid.UUID, write: bool = False) -> Board:
    board = db.get(Board, board_id)
    if board is None or not can_read_board(db, p, board):
        raise NotFound()
    if write and not can_manage_board(db, p, board):
        raise PermissionDenied("Only group members and course staff can change this board.")
    return board


def kanban_projects(db: Session, p: Principal) -> list[dict[str, Any]]:
    boards = _boards_for(db, p)
    if not boards:
        return []
    ids = [b.id for b in boards]
    members: dict[uuid.UUID, list[dict[str, str]]] = defaultdict(list)
    for board_id, uid, name, role in db.execute(
        select(BoardMember.board_id, User.id, User.full_name, BoardMember.role)
        .join(User, User.id == BoardMember.user_id)
        .where(BoardMember.board_id.in_(ids))
        .order_by(User.full_name)
    ):
        members[board_id].append({"id": str(uid), "name": name, "initials": initials_of(name), "role": role})
    codes = dict(
        db.execute(
            select(Section.id, Course.code)
            .join(Course, Course.id == Section.course_id)
            .where(Section.id.in_({b.section_id for b in boards}))
        )
        .tuples()
        .all()
    )
    managed = set(db.scalars(section_ids_stmt(p, "board.manage")))
    return [
        {
            "id": str(b.id),
            "name": b.name,
            "courseCode": codes.get(b.section_id, ""),
            "members": members[b.id],
            "roleRequirements": list(b.role_requirements or []),
            "canManage": b.section_id in managed or any(m["id"] == str(p.id) for m in members[b.id]),
        }
        for b in boards
    ]


def update_project_roles(
    db: Session, p: Principal, board_id: uuid.UUID, requirements: list[str], member_roles: dict[uuid.UUID, str]
) -> dict[str, Any]:
    """Course staff define the roles a group needs and who plays which."""
    board = _board(db, p, board_id, write=True)
    require_section(db, p, "board.manage", board.section_id)
    members = {m.user_id: m for m in db.scalars(select(BoardMember).where(BoardMember.board_id == board.id))}
    for user_id, role in member_roles.items():
        if user_id not in members:
            raise ValidationFailed("Project roles can only be assigned to current members.")
        members[user_id].role = role.strip()[:60] or "Member"
    board.role_requirements = [r.strip()[:60] for r in requirements if r.strip()]
    db.flush()
    return next(x for x in kanban_projects(db, p) if x["id"] == str(board.id))


def _card_cards(db: Session, cards: list[Card], boards: list[Board]) -> list[dict[str, Any]]:
    columns = {col.id: column_key(col.name) for b in boards for col in b.columns}
    assignee_ids = {uuid.UUID(a) for c in cards for a in (c.assignee_ids or [])[:1]}
    names = {str(k): v for k, v in user_names(db, set(assignee_ids)).items()}
    comments: dict[uuid.UUID, list[dict[str, Any]]] = defaultdict(list)
    if cards:
        for comment, name in db.execute(
            select(CardComment, User.full_name)
            .join(User, User.id == CardComment.author_id)
            .where(CardComment.card_id.in_([c.id for c in cards]))
            .order_by(CardComment.created_at)
        ):
            comments[comment.card_id].append({"author": name, "text": comment.body, "at": iso(comment.created_at)})
    out = []
    for c in cards:
        assignee = next(iter(c.assignee_ids or []), None)
        name = names.get(assignee or "", "Unassigned")
        out.append(
            {
                "id": str(c.id),
                "column": columns.get(c.column_id, "todo"),
                "title": c.title,
                "projectId": str(c.board_id),
                "assigneeId": assignee or "",
                "assigneeName": name,
                "assigneeInitials": initials_of(name) if assignee else "–",
                "dueDate": iso(c.due_at),
                "estimatedHours": float(c.effort_hours),
                "priority": c.priority,
                "labels": list(c.labels or []),
                "checklist": [{"text": x.get("text", ""), "done": bool(x.get("done"))} for x in (c.checklist or [])],
                "comments": comments[c.id],
                "attachments": len(c.file_ids or []),
                "description": c.description,
            }
        )
    return out


def kanban_tasks(db: Session, p: Principal) -> list[dict[str, Any]]:
    boards = _boards_for(db, p)
    if not boards:
        return []
    cards = list(db.scalars(select(Card).where(Card.board_id.in_([b.id for b in boards])).order_by(Card.position)))
    return _card_cards(db, cards, boards)


def kanban_activity(db: Session, p: Principal) -> list[dict[str, Any]]:
    boards = [b.id for b in _boards_for(db, p)]
    if not boards:
        return []
    rows = db.execute(
        select(CardActivity, Card.title, User.full_name)
        .join(Card, Card.id == CardActivity.card_id)
        .join(User, User.id == CardActivity.actor_id)
        .where(Card.board_id.in_(boards))
        .order_by(CardActivity.at.desc())
        .limit(50)
    )
    return [
        {"id": str(a.id), "member": name, "action": a.action.replace("_", " "), "target": title, "at": iso(a.at)}
        for a, title, name in rows
    ]


def _column_id(board: Board, key: str) -> uuid.UUID:
    column = next((col for col in board.columns if column_key(col.name) == key), None)
    if column is None:
        raise ValidationFailed("This board has no such column.", code="UNKNOWN_COLUMN")
    return column.id


def _assignees(db: Session, board: Board, assignee: uuid.UUID | None) -> list[str]:
    if assignee is None:
        return []
    if not is_board_member(db, board.id, assignee):
        raise ValidationFailed("Assignees must be members of this board.", code="ASSIGNEE_NOT_MEMBER")
    return [str(assignee)]


def _card_activity(db: Session, card: Card, p: Principal, action: str, **detail: object) -> None:
    db.add(
        CardActivity(
            card_id=card.id, actor_id=p.id, action=action, detail={k: str(v) for k, v in detail.items()}, at=utcnow()
        )
    )


def _place_card(db: Session, card: Card, column_id: uuid.UUID) -> None:
    """Append the card to the end of `column_id`, renumbering that column."""
    siblings = list(
        db.scalars(select(Card).where(Card.column_id == column_id, Card.id != card.id).order_by(Card.position))
    )
    card.column_id = column_id
    for position, item in enumerate([*siblings, card]):
        item.position = position


def create_card(db: Session, p: Principal, fields: dict[str, Any]) -> dict[str, Any]:
    board = _board(db, p, fields["project_id"], write=True)
    card = Card(
        board_id=board.id,
        column_id=_column_id(board, fields["column"]),
        title=fields["title"],
        description=fields["description"],
        due_at=fields["due_date"],
        effort_hours=fields["estimated_hours"],
        priority=fields["priority"],
        labels=fields["labels"],
        assignee_ids=_assignees(db, board, fields["assignee_id"]),
        checklist=fields["checklist"],
        position=0,
    )
    db.add(card)
    db.flush()
    _place_card(db, card, card.column_id)
    _card_activity(db, card, p, "created", title=card.title)
    db.flush()
    return _card_cards(db, [card], [board])[0]


def move_card(db: Session, p: Principal, card_id: uuid.UUID, column: str) -> dict[str, Any]:
    card = db.get(Card, card_id)
    if card is None:
        raise NotFound()
    board = _board(db, p, card.board_id, write=True)
    old = card.column_id
    _place_card(db, card, _column_id(board, column))
    _card_activity(db, card, p, "moved", from_column=old, to_column=card.column_id)
    return {"ok": True}


def update_card(db: Session, p: Principal, card_id: uuid.UUID, changes: dict[str, Any]) -> dict[str, Any]:
    card = db.get(Card, card_id)
    if card is None:
        raise NotFound()
    board = _board(db, p, card.board_id, write=True)
    renamed = {"due_date": "due_at", "estimated_hours": "effort_hours"}
    for key in ("title", "description", "due_date", "estimated_hours", "labels", "checklist", "priority"):
        if key in changes:
            setattr(card, renamed.get(key, key), changes[key])
    if "assignee_id" in changes:
        card.assignee_ids = _assignees(db, board, changes["assignee_id"])
    edited = sorted(k for k in changes if k not in ("column", "comment"))
    if edited:
        _card_activity(db, card, p, "updated", fields=",".join(edited))
    if changes.get("column"):
        _place_card(db, card, _column_id(board, changes["column"]))
        _card_activity(db, card, p, "moved", to_column=card.column_id)
    if changes.get("comment"):
        db.add(CardComment(card_id=card.id, author_id=p.id, body=changes["comment"][:5000]))
        _card_activity(db, card, p, "commented")
    db.flush()
    return _card_cards(db, [card], [board])[0]


def delete_card(db: Session, p: Principal, card_id: uuid.UUID) -> dict[str, Any]:
    card = db.get(Card, card_id)
    if card is None:
        raise NotFound()
    _board(db, p, card.board_id, write=True)
    h.audit(db, p, "collab.card_deleted", "academic", card.title, target_type="card", target_id=card.id)
    db.delete(card)
    return {"deleted": True}


def _group_project(db: Session, p: Principal, assessment_id: uuid.UUID) -> Assessment:
    """A group project in a section the caller manages boards for (404 otherwise)."""
    a = db.get(Assessment, assessment_id)
    if a is None or a.kind not in GROUP_PROJECT_KINDS or a.canceled_at is not None:
        raise NotFound()
    if not can_on_section(p, "board.manage", section_ctx(db, a.section_id)):
        raise NotFound()
    return a


def _group_project_card(db: Session, a: Assessment) -> dict[str, Any]:
    students = dict(
        db.execute(
            select(User.id, User.full_name)
            .join(Enrollment, Enrollment.student_id == User.id)
            .where(Enrollment.section_id == a.section_id, Enrollment.status == "active")
            .order_by(User.full_name)
        )
        .tuples()
        .all()
    )
    boards = list(db.scalars(select(Board).where(Board.assessment_id == a.id).order_by(Board.created_at, Board.name)))
    members: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    if boards:
        for board_id, uid in db.execute(
            select(BoardMember.board_id, BoardMember.user_id).where(BoardMember.board_id.in_([b.id for b in boards]))
        ):
            if uid in students:
                members[board_id].append(uid)
    placed = {uid for ids in members.values() for uid in ids}

    def person(uid: uuid.UUID) -> dict[str, str]:
        return {"id": str(uid), "name": students[uid], "initials": initials_of(students[uid])}

    return {
        "assessmentId": str(a.id),
        "title": a.title,
        "kind": a.kind,
        "courseCode": h.assessment_course(db, a).code,
        "dueAt": iso(a.due_at),
        "students": len(students),
        "groups": [
            {
                "id": str(b.id),
                "name": b.name,
                "members": sorted((person(u) for u in members[b.id]), key=lambda m: m["name"]),
            }
            for b in boards
        ],
        "unassigned": [person(u) for u in students if u not in placed],
    }


def project_groups(db: Session, p: Principal) -> list[dict[str, Any]]:
    sections = list(db.scalars(section_ids_stmt(p, "board.manage")))
    if not sections:
        return []
    projects = db.scalars(
        select(Assessment)
        .where(
            Assessment.section_id.in_(sections),
            Assessment.kind.in_(GROUP_PROJECT_KINDS),
            Assessment.canceled_at.is_(None),
        )
        .order_by(Assessment.due_at)
    )
    return [_group_project_card(db, a) for a in projects]


def _sync_board_chat(db: Session, board: Board) -> None:
    """Keep an existing group chat's members in step with the group (chats are created on first open)."""
    conversation = db.scalar(select(Conversation).where(Conversation.board_id == board.id))
    if conversation is None:
        return
    want = set(db.scalars(select(BoardMember.user_id).where(BoardMember.board_id == board.id))) | {board.created_by}
    have = {m.user_id: m for m in conversation.members}
    conversation.members.extend(ConversationMember(user_id=uid) for uid in want - set(have))
    for uid in set(have) - want:
        conversation.members.remove(have[uid])


def assign_project_groups(db: Session, p: Principal, assessment_id: uuid.UUID, group_size: int) -> dict[str, Any]:
    """Place every enrolled student without a group into one, at random. Existing groups are topped up first; a
    single leftover joins the smallest group; new groups differ in size by at most one. Each new group gets its
    own task board. Safe to run again after students join."""
    a = _group_project(db, p, assessment_id)
    if not GROUP_SIZE_MIN <= group_size <= GROUP_SIZE_MAX:
        raise ValidationFailed(f"Choose a group size from {GROUP_SIZE_MIN} to {GROUP_SIZE_MAX}.", code="BAD_GROUP_SIZE")
    enrolled = h.section_students(db, a.section_id)
    boards = list(db.scalars(select(Board).where(Board.assessment_id == a.id).order_by(Board.created_at, Board.name)))
    members: dict[uuid.UUID, list[uuid.UUID]] = {b.id: [] for b in boards}
    if boards:
        for board_id, uid in db.execute(
            select(BoardMember.board_id, BoardMember.user_id).where(BoardMember.board_id.in_(list(members)))
        ):
            if uid in enrolled:
                members[board_id].append(uid)
    waiting = sorted(enrolled - {u for ids in members.values() for u in ids}, key=str)
    random.shuffle(waiting)
    placed: list[tuple[uuid.UUID, Board]] = []

    def put(student: uuid.UUID, board: Board) -> None:
        db.add(BoardMember(board_id=board.id, user_id=student, role="Member"))
        members[board.id].append(student)
        placed.append((student, board))

    while waiting and (open_groups := [b for b in boards if len(members[b.id]) < group_size]):
        put(waiting.pop(), min(open_groups, key=lambda b: len(members[b.id])))
    if len(waiting) == 1 and boards:
        put(waiting.pop(), min(boards, key=lambda b: len(members[b.id])))
    if waiting:
        count = max(1, -(-len(waiting) // group_size))
        if len(waiting) > 1 and len(waiting) / count < GROUP_SIZE_MIN:
            count = max(1, len(waiting) // GROUP_SIZE_MIN)
        new = []
        for k in range(count):
            board = Board(
                section_id=a.section_id,
                assessment_id=a.id,
                name=f"{a.title[:100]} — Group {len(boards) + k + 1}",
                created_by=p.id,
                role_requirements=[],
            )
            board.columns = [BoardColumn(name=COLUMN_TITLES[key], position=i) for i, key in enumerate(COLUMN_TITLES)]
            db.add(board)
            new.append(board)
        db.flush()
        for board in new:
            members[board.id] = []
        for i, student in enumerate(waiting):
            put(student, new[i % count])
        boards += new
    db.flush()
    course = h.assessment_course(db, a).code
    touched = {b.id: b for _, b in placed}
    for board in touched.values():
        _sync_board_chat(db, board)
    people = load_users(db, [s for s, _ in placed])
    for student, board in placed:
        if student in people:
            h.notify(
                db,
                people[student],
                "group_assigned",
                {"group": board.name, "course": course, "title": a.title},
                data={"board_id": str(board.id), "assessment_id": str(a.id)},
                idempotency_key=f"group:{board.id}:{student}",
            )
    h.audit(
        db,
        p,
        "collab.groups_assigned",
        "academic",
        f"{len(placed)} student(s) placed into {len(touched)} group(s) for {a.title}",
        target_type="assessment",
        target_id=a.id,
        meta={"group_size": group_size, "placed": len(placed), "groups": len(boards)},
    )
    db.flush()
    return {**_group_project_card(db, a), "placed": len(placed)}


def move_group_member(
    db: Session, p: Principal, assessment_id: uuid.UUID, student_id: uuid.UUID, board_id: uuid.UUID
) -> dict[str, Any]:
    a = _group_project(db, p, assessment_id)
    boards = {b.id: b for b in db.scalars(select(Board).where(Board.assessment_id == a.id))}
    target = boards.get(board_id)
    if target is None:
        raise NotFound()
    if not is_enrolled(db, student_id, a.section_id):
        raise ValidationFailed("That student isn't enrolled in this section.", code="MEMBER_NOT_ENROLLED")
    current = list(
        db.scalars(select(BoardMember).where(BoardMember.user_id == student_id, BoardMember.board_id.in_(list(boards))))
    )
    if [m.board_id for m in current] == [target.id]:
        return _group_project_card(db, a)
    left = {m.board_id for m in current if m.board_id != target.id}
    for m in current:
        if m.board_id != target.id:
            db.delete(m)
    if not any(m.board_id == target.id for m in current):
        db.add(BoardMember(board_id=target.id, user_id=student_id, role="Member"))
    db.flush()
    for bid in left | {target.id}:
        _sync_board_chat(db, boards[bid])
    student = db.get(User, student_id)
    if student is not None:
        h.notify(
            db,
            student,
            "group_assigned",
            {"group": target.name, "course": h.assessment_course(db, a).code, "title": a.title},
            data={"board_id": str(target.id), "assessment_id": str(a.id)},
        )
    h.audit(
        db,
        p,
        "collab.group_member_moved",
        "academic",
        f"Student moved to {target.name}",
        target_type="board",
        target_id=target.id,
        meta={"student_id": str(student_id)},
    )
    db.flush()
    return _group_project_card(db, a)


def project_chat(db: Session, p: Principal, board_id: uuid.UUID) -> dict[str, Any]:
    """The group's chat, created on first open with every member and the board's creator."""
    board = _board(db, p, board_id)
    conversation = db.scalar(select(Conversation).where(Conversation.board_id == board.id))
    if conversation is None:
        member_ids = set(db.scalars(select(BoardMember.user_id).where(BoardMember.board_id == board.id))) | {
            board.created_by
        }
        conversation = Conversation(
            institution_id=p.institution_id,
            board_id=board.id,
            subject=f"{board.name} group chat",
            members=[ConversationMember(user_id=u) for u in member_ids],
        )
        db.add(conversation)
        db.flush()
    if not db.get(ConversationMember, (conversation.id, p.id)):
        conversation.members.append(ConversationMember(user_id=p.id))  # course staff joining to help
        db.flush()
    return _conversation_cards(db, p, [conversation.id])[0]


# ============================================================
# FEATURE 20: ANNOUNCEMENTS AND DISCUSSION THREADS
# ============================================================


def _visible_announcement_filter(db: Session, p: Principal) -> Any:
    sections = set(db.scalars(enrolled_section_ids_stmt(p.id))) | {
        g.scope_id for g in p.grants if g.scope_type == "section" and g.scope_id
    }
    conditions = [Announcement.author_id == p.id]
    if sections:
        courses = set(db.scalars(select(Section.course_id).where(Section.id.in_(sections))))
        programs = set(
            db.scalars(
                select(Cohort.program_id).join(Section, Section.cohort_id == Cohort.id).where(Section.id.in_(sections))
            )
        )
        conditions.append((Announcement.scope_type == "section") & Announcement.scope_id.in_(sections))
        conditions.append((Announcement.scope_type == "course") & Announcement.scope_id.in_(courses))
        if programs:
            conditions.append((Announcement.scope_type == "program") & Announcement.scope_id.in_(programs))
    return (Announcement.institution_id == p.institution_id) & or_(*conditions)


def announcements(db: Session, p: Principal) -> list[dict[str, Any]]:
    now = utcnow()
    rows = [
        a
        for a in db.scalars(
            select(Announcement)
            .where(_visible_announcement_filter(db, p))
            .order_by(Announcement.pinned.desc(), Announcement.publish_at.desc())
            .limit(100)
        )
        if a.publish_at <= now or a.author_id == p.id
    ]
    return _announcement_cards(db, rows, now)


def _announcement_cards(db: Session, rows: list[Announcement], now: datetime) -> list[dict[str, Any]]:
    names = user_names(db, {a.author_id for a in rows})
    section_codes = dict(
        db.execute(
            select(Section.id, Course.code)
            .join(Course, Course.id == Section.course_id)
            .where(Section.id.in_({a.scope_id for a in rows if a.scope_type == "section"}))
        )
        .tuples()
        .all()
    )
    course_codes = dict(
        db.execute(
            select(Course.id, Course.code).where(Course.id.in_({a.scope_id for a in rows if a.scope_type == "course"}))
        )
        .tuples()
        .all()
    )
    return [
        {
            "id": str(a.id),
            "title": a.title,
            "body": a.body,
            "author": names.get(a.author_id, ""),
            "scope": "course" if a.scope_type in ("section", "course") else "department",
            "courseCode": section_codes.get(a.scope_id) or course_codes.get(a.scope_id),
            "at": iso(a.publish_at),
            "priority": "important" if a.pinned else "normal",
            "pinned": a.pinned,
            "scheduledFor": iso(a.publish_at) if a.publish_at > now else None,
        }
        for a in rows
    ]


def create_announcement(
    db: Session, p: Principal, section_id: uuid.UUID, title: str, body: str, pinned: bool, publish_at: datetime | None
) -> dict[str, Any]:
    """A section announcement by staff holding `announcement.manage` there. Immediate ones notify students now;
    scheduled ones are sent by the worker when they go live."""
    require_section(db, p, "announcement.manage", section_id)
    now = utcnow()
    item = Announcement(
        institution_id=p.institution_id,
        scope_type="section",
        scope_id=section_id,
        title=title,
        body=body,
        pinned=pinned,
        publish_at=publish_at or now,
        author_id=p.id,
    )
    db.add(item)
    db.flush()
    if item.publish_at <= now:
        _notify_announcement(db, item)
    h.audit(
        db,
        p,
        "academic.announcement_created",
        "academic",
        f"Announcement '{title[:80]}'",
        target_type="announcement",
        target_id=item.id,
    )
    return _announcement_cards(db, [item], now)[0]


def _notify_announcement(db: Session, item: Announcement) -> int:
    section = db.get(Section, item.scope_id) if item.scope_type == "section" else None
    if section is None:
        return 0
    ctx = {"title": item.title, "body": item.body[:500], "scope_name": f"{section.course.code} section {section.code}"}
    return h.notify_many(
        db,
        h.active_students(db, section.id),
        "announcement",
        ctx,
        f"ann:{item.id}",
        data={"announcement_id": str(item.id), "course_code": section.course.code},
    )


def send_scheduled_announcements(db: Session, now: datetime | None = None) -> int:
    """Worker job: notify for scheduled announcements that went live in the last day (idempotent per recipient)."""
    now = now or utcnow()
    due = db.scalars(
        select(Announcement).where(
            Announcement.publish_at <= now,
            Announcement.publish_at > now - timedelta(days=1),
            Announcement.publish_at > Announcement.created_at + timedelta(seconds=1),
        )
    )
    return sum(_notify_announcement(db, a) for a in due)


def _thread_or_404(db: Session, p: Principal, thread_id: uuid.UUID) -> tuple[DiscussionThread, Assessment, Section]:
    thread = db.get(DiscussionThread, thread_id)
    a = db.get(Assessment, thread.assessment_id) if thread else None
    if (
        thread is None
        or a is None
        or not can_view_assessment(db, p, a)
        or (thread.hidden and not can_on_section(p, "discussion.moderate", section_ctx(db, a.section_id)))
    ):
        raise NotFound()
    section = db.get(Section, a.section_id)
    assert section is not None
    return thread, a, section


def _discussion_cards(
    db: Session, p: Principal, rows: list[tuple[DiscussionThread, Assessment, Section]]
) -> list[dict[str, Any]]:
    """The web UI's `Discussion` shape, batched: posts, likes, names and staff roles in a fixed number of queries."""
    if not rows:
        return []
    thread_ids = [t.id for t, _, _ in rows]
    section_ids = {s.id for _, _, s in rows}
    moderated = {sid for sid in section_ids if can_on_section(p, "discussion.moderate", section_ctx(db, sid))}
    posts: dict[uuid.UUID, list[DiscussionPost]] = defaultdict(list)
    for post in db.scalars(
        select(DiscussionPost).where(DiscussionPost.thread_id.in_(thread_ids)).order_by(DiscussionPost.created_at)
    ):
        posts[post.thread_id].append(post)
    post_ids = [x.id for items in posts.values() for x in items]
    post_likes = (
        dict(
            db.execute(
                select(DiscussionLike.post_id, func.count())
                .where(DiscussionLike.post_id.in_(post_ids))
                .group_by(DiscussionLike.post_id)
            )
            .tuples()
            .all()
        )
        if post_ids
        else {}
    )
    thread_likes = dict(
        db.execute(
            select(DiscussionLike.thread_id, func.count())
            .where(DiscussionLike.thread_id.in_(thread_ids))
            .group_by(DiscussionLike.thread_id)
        )
        .tuples()
        .all()
    )
    liked = set(
        db.scalars(
            select(DiscussionLike.thread_id).where(
                DiscussionLike.thread_id.in_(thread_ids), DiscussionLike.user_id == p.id
            )
        )
    )
    authors = {t.author_id for t, _, _ in rows} | {x.author_id for items in posts.values() for x in items}
    names = user_names(db, authors)
    instructors = set(
        db.execute(
            select(InstructorAssignment.section_id, InstructorAssignment.instructor_id).where(
                InstructorAssignment.section_id.in_(section_ids)
            )
        )
        .tuples()
        .all()
    )
    tas = set(
        db.execute(select(TAAssignment.section_id, TAAssignment.ta_id).where(TAAssignment.section_id.in_(section_ids)))
        .tuples()
        .all()
    )

    def role(section_id: uuid.UUID, uid: uuid.UUID) -> str:
        return (
            "instructor"
            if (section_id, uid) in instructors
            else "teaching_assistant"
            if (section_id, uid) in tas
            else "student"
        )

    out = []
    for t, a, s in rows:
        out.append(
            {
                "id": str(t.id),
                "courseId": str(s.id),
                "courseCode": s.course.code,
                "assignmentId": str(a.id),
                "assignmentTitle": a.title,
                "title": t.title,
                "body": t.body,
                "author": names.get(t.author_id, ""),
                "authorRole": "student" if role(s.id, t.author_id) == "student" else "instructor",
                "at": iso(t.created_at),
                "replies": [
                    {
                        "id": str(x.id),
                        "author": names.get(x.author_id, ""),
                        "role": role(s.id, x.author_id),
                        "text": "(hidden by a moderator)" if x.hidden else x.body,
                        "at": iso(x.created_at),
                        "likes": post_likes.get(x.id, 0),
                        "accepted": t.accepted_post_id == x.id,
                    }
                    for x in posts[t.id]
                    if not x.hidden or s.id in moderated
                ],
                "likes": thread_likes.get(t.id, 0),
                "liked": t.id in liked,
                "views": t.view_count,
                "tags": list(t.tags or []),
                "pinned": t.pinned,
                "canAccept": t.author_id == p.id or s.id in moderated,
            }
        )
    return out


def discussions(db: Session, p: Principal) -> list[dict[str, Any]]:
    sections = list(db.scalars(readable_section_ids_stmt(p, "assessment.read")))
    if not sections:
        return []
    rows = db.execute(
        select(DiscussionThread, Assessment, Section)
        .join(Assessment, Assessment.id == DiscussionThread.assessment_id)
        .join(Section, Section.id == Assessment.section_id)
        .where(Assessment.section_id.in_(sections), DiscussionThread.hidden.is_(False), Assessment.state == "published")
        .options(selectinload(Section.course))
        .order_by(DiscussionThread.pinned.desc(), DiscussionThread.created_at.desc())
        .limit(200)
    ).all()
    return _discussion_cards(db, p, [tuple(r) for r in rows])  # type: ignore[misc]


def create_discussion(
    db: Session, p: Principal, assessment_id: uuid.UUID, title: str, body: str, tags: list[str]
) -> dict[str, Any]:
    a = h.assessment_or_404(db, p, assessment_id)
    thread = DiscussionThread(
        assessment_id=a.id,
        author_id=p.id,
        title=title.strip()[:200],
        body=body,
        tags=[x.strip()[:30] for x in tags if x.strip()][:5],
    )
    db.add(thread)
    db.flush()
    section = db.get(Section, a.section_id)
    return _discussion_cards(db, p, [(thread, a, section)])[0]  # type: ignore[list-item]


def reply_discussion(db: Session, p: Principal, thread_id: uuid.UUID, text: str) -> dict[str, Any]:
    """Reply; `@email` mentions notify people who can see the assessment."""
    thread, a, section = _thread_or_404(db, p, thread_id)
    body = text.strip()
    if not body:
        raise ValidationFailed("Write a reply first.")
    mentioned = []
    for email in set(MENTION.findall(body)):
        user = user_by_email(db, email)
        if (
            user is not None
            and user.id != p.id
            and user.institution_id == p.institution_id
            and can_view_assessment(db, load_principal(db, user, None), a)
        ):
            mentioned.append(user)
    post = DiscussionPost(
        thread_id=thread.id, author_id=p.id, body=body, mention_ids=[str(u.id) for u in mentioned], file_ids=[]
    )
    db.add(post)
    db.flush()
    for user in mentioned:
        h.notify(
            db,
            user,
            "mention",
            {"author": p.user.full_name, "title": a.title},
            data={"thread_id": str(thread.id), "post_id": str(post.id)},
            idempotency_key=f"mention:{post.id}:{user.id}",
        )
    return _discussion_cards(db, p, [(thread, a, section)])[0]


def like_discussion(db: Session, p: Principal, thread_id: uuid.UUID) -> dict[str, Any]:
    """Toggle the caller's like on a thread."""
    thread, a, section = _thread_or_404(db, p, thread_id)
    like = db.scalar(
        select(DiscussionLike).where(DiscussionLike.thread_id == thread.id, DiscussionLike.user_id == p.id)
    )
    if like is None:
        db.add(DiscussionLike(thread_id=thread.id, user_id=p.id))
    else:
        db.delete(like)
    db.flush()
    return _discussion_cards(db, p, [(thread, a, section)])[0]


def view_discussion(db: Session, p: Principal, thread_id: uuid.UUID) -> dict[str, Any]:
    thread, a, section = _thread_or_404(db, p, thread_id)
    db.execute(
        update(DiscussionThread)
        .where(DiscussionThread.id == thread.id)
        .values(view_count=DiscussionThread.view_count + 1)
    )
    db.refresh(thread)
    return _discussion_cards(db, p, [(thread, a, section)])[0]


def accept_reply(db: Session, p: Principal, thread_id: uuid.UUID, post_id: uuid.UUID) -> dict[str, Any]:
    thread, a, section = _thread_or_404(db, p, thread_id)
    if not (thread.author_id == p.id or can_on_section(p, "discussion.moderate", section_ctx(db, section.id))):
        raise PermissionDenied("Only the person who asked or a moderator can accept an answer.")
    post = db.get(DiscussionPost, post_id)
    if post is None or post.thread_id != thread.id or post.hidden:
        raise ValidationFailed("Choose a visible reply in this thread.")
    thread.accepted_post_id = post.id
    db.flush()
    return _discussion_cards(db, p, [(thread, a, section)])[0]


def directory(db: Session, p: Principal, q: str) -> list[dict[str, Any]]:
    """People the caller may message. Students: their sections' staff and their advisor. Guardians: their linked
    students. Staff: anyone in the institution."""
    stmt = select(User).where(User.institution_id == p.institution_id, User.status == "active", User.id != p.id)
    if all(k in ("student", "parent") for k in p.role_keys):
        if "parent" in p.role_keys:
            allowed: Any = select(GuardianLink.student_id).where(
                GuardianLink.guardian_id == p.id, GuardianLink.status == "active"
            )
        else:
            mine = enrolled_section_ids_stmt(p.id)
            allowed = union(
                select(InstructorAssignment.instructor_id).where(InstructorAssignment.section_id.in_(mine)),
                select(TAAssignment.ta_id).where(TAAssignment.section_id.in_(mine)),
                select(AdvisorAssignment.advisor_id).where(AdvisorAssignment.student_id == p.id),
            )
        stmt = stmt.where(User.id.in_(allowed))
    if q.strip():
        like = f"%{escape_like(q.strip().lower())}%"
        stmt = stmt.where(
            or_(func.lower(User.full_name).like(like, escape="\\"), func.lower(User.email).like(like, escape="\\"))
        )
    users = list(db.scalars(stmt.order_by(User.full_name).limit(50)))
    labels = h.role_labels(db, [u.id for u in users])
    return [
        {
            "id": str(u.id),
            "name": u.full_name,
            "email": u.email,
            "role": labels.get(u.id, "Student"),
            "initials": initials_of(u.full_name),
        }
        for u in users
    ]


def _conversation_cards(db: Session, p: Principal, ids: list[uuid.UUID] | None = None) -> list[dict[str, Any]]:
    stmt = (
        select(Conversation, ConversationMember)
        .join(ConversationMember, ConversationMember.conversation_id == Conversation.id)
        .where(ConversationMember.user_id == p.id)
        .options(selectinload(Conversation.members))
        .order_by(Conversation.last_message_at.desc().nulls_last())
    )
    if ids is not None:
        stmt = stmt.where(Conversation.id.in_(ids))
    rows = db.execute(stmt).all()
    if not rows:
        return []
    conversation_ids = [c.id for c, _ in rows]
    others = {c.id: [m.user_id for m in c.members if m.user_id != p.id] for c, _ in rows}
    people = load_users(db, {u for ids_ in others.values() for u in ids_})
    labels = h.role_labels(db, list(people))
    latest = (
        select(
            Message.conversation_id,
            Message.body,
            Message.sent_at,
            func.row_number().over(partition_by=Message.conversation_id, order_by=Message.sent_at.desc()).label("rn"),
        )
        .where(Message.conversation_id.in_(conversation_ids))
        .subquery()
    )
    last = {
        cid: (body, at)
        for cid, body, at in db.execute(
            select(latest.c.conversation_id, latest.c.body, latest.c.sent_at).where(latest.c.rn == 1)
        )
    }
    read_at = {c.id: mine.last_read_at for c, mine in rows}
    unread: dict[uuid.UUID, int] = defaultdict(int)
    for cid, sent_at in db.execute(
        select(Message.conversation_id, Message.sent_at).where(
            Message.conversation_id.in_(conversation_ids), Message.sender_id != p.id
        )
    ):
        if read_at[cid] is None or sent_at > read_at[cid]:
            unread[cid] += 1
    now, out = utcnow(), []
    for c, _ in rows:
        who = [people[u] for u in others[c.id] if u in people]
        body, at = last.get(c.id, ("", c.created_at))
        out.append(
            {
                "id": str(c.id),
                "withName": ", ".join(u.full_name for u in who) or "Just you",
                "subject": c.subject,
                "role": labels.get(who[0].id, "") if who else "",
                "initials": initials_of(who[0].full_name) if who else "?",
                "color": AVATAR_COLORS[int(c.id.hex, 16) % len(AVATAR_COLORS)],
                "lastMessage": body[:140],
                "lastAt": iso(at),
                "unread": unread[c.id],
                "online": any(u.last_active_at and now - u.last_active_at < timedelta(minutes=5) for u in who),
            }
        )
    return out


def conversations(db: Session, p: Principal) -> list[dict[str, Any]]:
    return _conversation_cards(db, p)


def _membership(db: Session, p: Principal, conversation_id: uuid.UUID) -> ConversationMember:
    member = db.get(ConversationMember, (conversation_id, p.id))
    if member is None:
        raise NotFound()
    return member


def messages(db: Session, p: Principal, conversation_id: uuid.UUID) -> list[dict[str, Any]]:
    """The conversation's messages; opening it marks it read."""
    member = _membership(db, p, conversation_id)
    rows = db.execute(
        select(Message, User.full_name)
        .outerjoin(User, User.id == Message.sender_id)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.sent_at)
        .limit(500)
    )
    member.last_read_at = utcnow()
    return [
        {
            "id": str(m.id),
            "senderId": str(m.sender_id) if m.sender_id else None,
            "sender": name or "Deleted user",
            "mine": m.sender_id == p.id,
            "body": m.body,
            "at": iso(m.sent_at),
        }
        for m, name in rows
    ]


def send_message(db: Session, p: Principal, conversation_id: uuid.UUID, body: str) -> dict[str, Any]:
    member = _membership(db, p, conversation_id)
    text = body.strip()
    if not text:
        raise ValidationFailed("Write a message first.")
    now = utcnow()
    message = Message(conversation_id=conversation_id, sender_id=p.id, body=text[:5000], sent_at=now)
    db.add(message)
    conversation = db.get(Conversation, conversation_id)
    assert conversation is not None
    conversation.last_message_at, member.last_read_at = now, now
    db.flush()
    return {
        "id": str(message.id),
        "senderId": str(p.id),
        "sender": p.user.full_name,
        "mine": True,
        "body": message.body,
        "at": iso(now),
    }


def start_conversation(
    db: Session, p: Principal, recipient_ids: list[uuid.UUID], subject: str, body: str
) -> dict[str, Any]:
    """Students and guardians may only message people in their directory."""
    restricted = all(k in ("student", "parent") for k in p.role_keys)
    allowed = {d["id"] for d in directory(db, p, "")} if restricted else None
    people = load_users(db, list(dict.fromkeys(recipient_ids)))
    if not recipient_ids:
        raise ValidationFailed("Choose at least one recipient.")
    for rid in recipient_ids:
        person = people.get(rid)
        if (
            person is None
            or person.institution_id != p.institution_id
            or (allowed is not None and str(rid) not in allowed)
        ):
            raise ValidationFailed("You can't message that person.", code="RECIPIENT_NOT_ALLOWED")
    conversation = Conversation(
        institution_id=p.institution_id,
        subject=subject.strip()[:200],
        members=[ConversationMember(user_id=u) for u in [p.id, *people]],
    )
    db.add(conversation)
    db.flush()
    send_message(db, p, conversation.id, body)
    return _conversation_cards(db, p, [conversation.id])[0]


# ============================================================
# FEATURE 21: SUBMISSION AND PROGRESS ANALYTICS
# ============================================================


def submission_analytics(db: Session, p: Principal) -> dict[str, Any]:
    """On-time / late / missing rates, grade bands, estimated vs actual effort and the weekly trend over the last
    eight weeks, for the caller's analytics scope. Suppressed below the minimum cohort size."""
    if not (p.has("analytics.read") or p.has("risk.read")):
        raise PermissionDenied()
    sections = h.scoped_sections(db, p, "analytics.read") or h.scoped_sections(db, p, "risk.read")
    rows = h.due_items(db, p, h.AnalyticsScope.recent(), sections)
    min_n = int(get_setting(db, p.institution_id, "analytics.min_cohort_size"))
    cohort = len({r["student_id"] for r in rows})
    suppressed = cohort < min_n
    total = len(rows) or 1
    counts = {k: sum(1 for r in rows if r["status"] == k) for k in ("on_time", "late", "missing")}
    leads = [(r["effective_due_at"] - r["submitted_at"]).total_seconds() / 3600 for r in rows if r["submitted_at"]]
    bands = {f"{lo}-{lo + 9 if lo < 90 else 100}": 0 for lo in range(0, 100, 10)}
    for r in rows:
        if r["adjusted_score"] is not None and r["max_marks"]:
            lo = min(90, int(100 * r["adjusted_score"] / r["max_marks"] // 10) * 10)
            bands[f"{lo}-{lo + 9 if lo < 90 else 100}"] += 1
    effort: dict[uuid.UUID, dict[str, Any]] = {}
    for r in rows:
        if r["actual_hours"] is not None:
            e = effort.setdefault(
                r["assessment_id"],
                {
                    "label": f"{r['course_code']} {r['assessment'][:18]}",
                    "estimated": r["estimated_hours"],
                    "actual": [],
                },
            )
            e["actual"].append(r["actual_hours"])
    weeks: dict[date, dict[str, int]] = defaultdict(lambda: {"on_time": 0, "late": 0, "missing": 0})
    for r in rows:
        weeks[r["week"]][r["status"]] += 1
    if suppressed:
        return {
            "suppressed": True,
            "cohortSize": cohort,
            "onTimeRate": 0.0,
            "lateRate": 0.0,
            "missingRate": 0.0,
            "avgCompletionHours": 0.0,
            "gradeDistribution": [],
            "effortComparison": [],
            "submissionTrend": [],
        }
    return {
        "suppressed": False,
        "cohortSize": cohort,
        **{
            key: round(100 * counts[k] / total, 1) if rows else 0.0
            for key, k in (("onTimeRate", "on_time"), ("lateRate", "late"), ("missingRate", "missing"))
        },
        "avgCompletionHours": round(percentile(leads, 50) or 0.0, 1),
        "gradeDistribution": [{"grade": k, "count": v} for k, v in bands.items()],
        "effortComparison": [
            {"week": e["label"], "estimated": e["estimated"], "actual": percentile(e["actual"], 50) or 0}
            for e in effort.values()
        ][:12],
        "submissionTrend": [
            {"week": f"{w:%d %b}", "onTime": c["on_time"], "late": c["late"], "missing": c["missing"]}
            for w, c in sorted(weeks.items())
        ],
    }


def study_hours(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Hours the caller logged per weekday, this week and last week."""
    tz = zone(p.user.timezone)
    first = week_start(utcnow().astimezone(tz).date())
    current: dict[int, float] = defaultdict(float)
    previous: dict[int, float] = defaultdict(float)
    for started, seconds in db.execute(
        select(TimeEntry.started_at, TimeEntry.accumulated_seconds).where(
            TimeEntry.student_id == p.id, TimeEntry.started_at >= h.local_midnight(first - timedelta(days=7), tz)
        )
    ):
        day = started.astimezone(tz).date()
        (current if day >= first else previous)[day.weekday()] += seconds / 3600
    return [{"day": WEEKDAYS[i][:3], "hours": round(current[i], 1), "prev": round(previous[i], 1)} for i in range(7)]


def monthly_activity(db: Session, p: Principal) -> list[dict[str, Any]]:
    """The caller's logged hours and submissions per month, for the last six months."""
    tz = zone(p.user.timezone)
    today = utcnow().astimezone(tz).date()
    months = []
    for back in range(5, -1, -1):
        year, month = today.year, today.month - back
        while month <= 0:
            year, month = year - 1, month + 12
        months.append(date(year, month, 1))
    start = h.local_midnight(months[0], tz)
    hours: dict[tuple[int, int], float] = defaultdict(float)
    tasks: dict[tuple[int, int], int] = defaultdict(int)
    for started, seconds in db.execute(
        select(TimeEntry.started_at, TimeEntry.accumulated_seconds).where(
            TimeEntry.student_id == p.id, TimeEntry.started_at >= start
        )
    ):
        local = started.astimezone(tz)
        hours[(local.year, local.month)] += seconds / 3600
    for (submitted,) in db.execute(
        select(Submission.submitted_at).where(Submission.student_id == p.id, Submission.submitted_at >= start)
    ):
        local = submitted.astimezone(tz)
        tasks[(local.year, local.month)] += 1
    return [
        {"month": f"{m:%b}", "hours": round(hours[(m.year, m.month)], 1), "tasks": tasks[(m.year, m.month)]}
        for m in months
    ]


def recent_activity(db: Session, p: Principal) -> list[dict[str, Any]]:
    """The caller's latest submissions, grades and announcements."""
    items: list[dict[str, Any]] = []
    rows = db.execute(
        join_section_course(
            select(Submission, Assessment, Course.code).join(Assessment, Assessment.id == Submission.assessment_id)
        )
        .where(Submission.student_id == p.id)
        .order_by(Submission.submitted_at.desc())
        .limit(10)
    )
    for sub, a, code in rows:
        items.append(
            {
                "id": f"s-{sub.id}",
                "type": "submission",
                "title": f"Submitted {a.title}",
                "course": code,
                "at": iso(sub.submitted_at),
            }
        )
        if sub.grade is not None:
            items.append(
                {
                    "id": f"g-{sub.id}",
                    "type": "grade",
                    "title": f"Graded: {a.title}",
                    "course": code,
                    "at": iso(sub.grade.graded_at),
                }
            )
    for card in announcements(db, p)[:5]:
        items.append(
            {
                "id": f"n-{card['id']}",
                "type": "announcement",
                "title": card["title"],
                "course": card["courseCode"] or "",
                "at": card["at"],
            }
        )
    return sorted(items, key=lambda i: i["at"] or "", reverse=True)[:12]


def department_performance(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Per section in the analytics scope: average score, completion and number of students at elevated or high
    risk. Sections smaller than the minimum cohort are left out."""
    p.require("analytics.read")
    sections = h.scoped_sections(db, p, "analytics.read")
    if not sections:
        return []
    min_n = int(get_setting(db, p.institution_id, "analytics.min_cohort_size"))
    members: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    for sid, student in db.execute(
        select(Enrollment.section_id, Enrollment.student_id).where(
            Enrollment.section_id.in_(sections), Enrollment.status == "active"
        )
    ):
        members[sid].add(student)
    large = [s for s in sections if len(members[s]) >= min_n]
    if not large:
        return []
    now = utcnow()
    published = dict(
        db.execute(
            select(Assessment.section_id, func.count())
            .where(Assessment.section_id.in_(large), Assessment.state == "published", Assessment.due_at < now)
            .group_by(Assessment.section_id)
        )
        .tuples()
        .all()
    )
    submitted = dict(
        db.execute(
            select(Assessment.section_id, func.count())
            .select_from(Submission)
            .join(Assessment, Assessment.id == Submission.assessment_id)
            .where(Assessment.section_id.in_(large), Assessment.due_at < now)
            .group_by(Assessment.section_id)
        )
        .tuples()
        .all()
    )
    scores = dict(
        db.execute(
            select(Assessment.section_id, func.avg(Grade.adjusted_score * 100.0 / Assessment.max_marks))
            .select_from(Grade)
            .join(Submission, Submission.id == Grade.submission_id)
            .join(Assessment, Assessment.id == Submission.assessment_id)
            .where(Assessment.section_id.in_(large), Assessment.max_marks > 0)
            .group_by(Assessment.section_id)
        )
        .tuples()
        .all()
    )
    students = load_users(db, {u for s in large for u in members[s]})
    risky = {
        sid
        for sid, r in h.risk_for_students(db, list(students.values()), now).items()
        if r["level"] in ("elevated", "high")
    }
    out = []
    for section in db.scalars(select(Section).where(Section.id.in_(large)).options(selectinload(Section.course))):
        n = len(members[section.id])
        due = published.get(section.id, 0)
        out.append(
            {
                "code": section.course.code,
                "name": section.course.title,
                "avgScore": round(float(scores[section.id]), 1) if scores.get(section.id) is not None else 0.0,
                "completion": round(100 * submitted.get(section.id, 0) / (due * n), 1) if due else 0.0,
                "atRisk": len(members[section.id] & risky),
                "color": section.course.color,
            }
        )
    return out


# ============================================================
# FEATURE 22: AT-RISK STUDENT EARLY WARNING
# ============================================================


def student_risk(db: Session, student: User, now: datetime | None = None) -> dict[str, Any]:
    return h.risk_for_students(db, [student], now)[student.id]


def advisor_risk_review(db: Session, now: datetime | None = None) -> int:
    """Worker job (weekly): tell each advisor how many advisees are at high risk. Names stay on the dashboard."""
    now = now or utcnow()
    by_advisor: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    for advisor_id, student_id in db.execute(
        select(AdvisorAssignment.advisor_id, AdvisorAssignment.student_id).where(AdvisorAssignment.active.is_(True))
    ):
        by_advisor[advisor_id].append(student_id)
    people = load_users(db, set(by_advisor) | {s for ids in by_advisor.values() for s in ids})
    sent = 0
    for advisor_id, student_ids in by_advisor.items():
        students = [people[s] for s in student_ids if s in people]
        risks = h.risk_for_students(db, students, now) if students else {}
        high = sum(1 for r in risks.values() if r["level"] == "high")
        advisor = people.get(advisor_id)
        if (
            high
            and advisor
            and h.notify(
                db, advisor, "risk_review", {"count": high}, idempotency_key=f"risk-review:{advisor_id}:{now:%G-W%V}"
            )
        ):
            sent += 1
    return sent


def students_at_risk(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Named early-warning list (risk.read in scope, or assigned advisees). Viewing is audited."""
    if not (p.has("risk.read") or p.has("student.read_assigned")):
        raise PermissionDenied(
            "Individual early-warning details aren't available at your scope; you can see aggregates only.",
            code="AGGREGATE_ONLY",
        )
    students = h.risk_population(db, p)
    risks = h.risk_for_students(db, students)
    flagged = [s for s in students if risks[s.id]["level"] != "none"]
    cards = _risk_cards(db, flagged, risks)
    h.audit(db, p, "read.risk_list", "read", "Viewed early-warning list", meta={"students": len(cards)})
    return sorted(cards, key=lambda c: -c["riskScore"])


def _risk_cards(db: Session, students: list[User], risks: dict[uuid.UUID, dict[str, Any]]) -> list[dict[str, Any]]:
    """The web UI's `StudentRisk` shape: rules (or the latest ML probability), attendance, trends, interventions."""
    if not students:
        return []
    ids = [s.id for s in students]
    latest = (
        select(
            StudentRiskScore.student_id,
            StudentRiskScore.probability_high,
            func.row_number()
            .over(partition_by=StudentRiskScore.student_id, order_by=StudentRiskScore.computed_at.desc())
            .label("rn"),
        )
        .where(StudentRiskScore.student_id.in_(ids))
        .subquery()
    )
    ml = dict(db.execute(select(latest.c.student_id, latest.c.probability_high).where(latest.c.rn == 1)).tuples().all())
    last_iv = (
        select(
            AdvisorIntervention.student_id,
            AdvisorIntervention.created_at,
            AdvisorIntervention.follow_up_on,
            func.row_number()
            .over(partition_by=AdvisorIntervention.student_id, order_by=AdvisorIntervention.created_at.desc())
            .label("rn"),
        )
        .where(AdvisorIntervention.student_id.in_(ids))
        .subquery()
    )
    interventions = {
        sid: (at, follow)
        for sid, at, follow in db.execute(
            select(last_iv.c.student_id, last_iv.c.created_at, last_iv.c.follow_up_on).where(last_iv.c.rn == 1)
        )
    }
    present = func.count().filter(AttendanceRecord.status.in_(("present", "late", "excused")))
    attendance = {
        sid: round(100.0 * ok / total, 1)
        for sid, total, ok in db.execute(
            select(AttendanceRecord.student_id, func.count(), present)
            .where(AttendanceRecord.student_id.in_(ids))
            .group_by(AttendanceRecord.student_id)
        )
        if total
    }
    programs = dict(
        db.execute(
            select(Enrollment.student_id, Program.name)
            .join(Section, Section.id == Enrollment.section_id)
            .join(Cohort, Cohort.id == Section.cohort_id)
            .join(Program, Program.id == Cohort.program_id)
            .where(Enrollment.student_id.in_(ids))
            .distinct()
        )
        .tuples()
        .all()
    )
    gpa = h.period_scores(db, ids, 6, 30)
    weekly = h.period_scores(db, ids, 8, 7)
    today, out = utcnow().date(), []
    for s in students:
        risk, probability = risks[s.id], ml.get(s.id)
        iv = interventions.get(s.id)
        status = (
            ("monitoring" if risk["level"] != "none" else "none")
            if iv is None
            else ("meeting_scheduled" if iv[1] and iv[1] >= today else "contacted")
        )
        out.append(
            {
                "id": str(s.id),
                "name": s.full_name,
                "studentId": s.external_id or "",
                "department": s.department,
                "program": programs.get(s.id),
                "riskScore": round(100 * probability) if probability is not None else RISK_LEVEL_SCORE[risk["level"]],
                "riskSource": "ml" if probability is not None else "rules",
                "riskLevel": RISK_LEVEL_UI[risk["level"]],
                "reasons": [r["text"] for r in risk["reasons"]],
                "missedDeadlines": risk["inputs"]["missing"],
                "lateSubmissions": risk["inputs"]["late"],
                "gpaTrend": [gpa_from_percent(x) for x in gpa[s.id]],
                "attendance": attendance.get(s.id, 0.0),
                "workloadStatus": risk["current_week_level"],
                "performanceTrend": weekly[s.id],
                "lastIntervention": iso(iv[0]) if iv else None,
                "interventionStatus": status,
            }
        )
    return out


def risk_distribution(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Counts per early-warning level. Analytics-only holders (department heads) get counts over their analytics
    scope, suppressed below the minimum cohort size."""
    if p.has("risk.read") or p.has("student.read_assigned"):
        students = h.risk_population(db, p)
    elif p.has("analytics.read"):
        students = h.risk_population(db, p, "analytics.read")
        if len(students) < int(get_setting(db, p.institution_id, "analytics.min_cohort_size")):
            return []
    else:
        raise PermissionDenied()
    counts: dict[str, int] = defaultdict(int)
    for risk in h.risk_for_students(db, students).values():
        counts[risk["level"]] += 1
    return [
        {"level": RISK_LEVEL_UI[k].title(), "count": counts[k], "color": RISK_COLORS[RISK_LEVEL_UI[k]]}
        for k in RISK_LEVEL_ORDER
    ]


# ============================================================
# FEATURE 23: REPORT EXPORT
# ============================================================

REPORT_MEDIA = {"xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "pdf": "application/pdf"}


def _report_row(r: ReportExport) -> dict[str, Any]:
    return {
        "id": r.id,
        "kind": r.kind,
        "file_format": r.file_format,
        "status": r.status,
        "row_count": r.row_count,
        "error": r.error,
        "created_at": r.created_at,
        "finished_at": r.finished_at,
    }


def _require_report_access(db: Session, p: Principal, kind: str, student_id: uuid.UUID | None) -> None:
    if kind == "student_progress":
        if student_id is None:
            raise ValidationFailed("Choose a student for this report.", code="STUDENT_REQUIRED")
        if not can_export_student(db, p, student_id):
            raise PermissionDenied("You don't have access to this student's report.")
    elif not (p.has(REPORT_REQUIRED_CAP[kind]) or (kind == "risk_list" and p.has("student.read_assigned"))):
        raise PermissionDenied("You don't have access to this report.")


def my_reports(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require_any("report.export", "report.export_student")
    rows = db.scalars(
        select(ReportExport).where(ReportExport.requested_by == p.id).order_by(ReportExport.created_at.desc()).limit(50)
    )
    return [_report_row(r) for r in rows]


def request_report(db: Session, p: Principal, kind: str, file_format: str, scope: h.AnalyticsScope) -> dict[str, Any]:
    """Record an export request (audited). The file is built right after the request commits (`build_report`)."""
    p.require_any("report.export", "report.export_student")
    _require_report_access(db, p, kind, scope.student_id)
    scope.check()
    filters = {
        "date_from": scope.date_from.isoformat(),
        "date_to": scope.date_to.isoformat(),
        "section_id": str(scope.section_id) if scope.section_id else None,
        "student_id": str(scope.student_id) if scope.student_id else None,
    }
    export = ReportExport(requested_by=p.id, kind=kind, file_format=file_format, filters=filters)
    db.add(export)
    db.flush()
    h.audit(
        db,
        p,
        "export.report_requested",
        "export",
        f"{kind} report requested",
        target_type="report",
        target_id=export.id,
        meta={"format": file_format, "filters": filters},
    )
    return _report_row(export)


def build_report(db: Session, export_id: uuid.UUID) -> None:
    """Build the file for a queued export. Access is re-checked as the requester; failures are recorded on the row."""
    export = db.scalar(select(ReportExport).where(ReportExport.id == export_id).with_for_update(skip_locked=True))
    if export is None or export.status != "queued":
        return
    user = db.get(User, export.requested_by)
    assert user is not None
    p = load_principal(db, user, None)
    try:
        f = export.filters
        scope = h.AnalyticsScope(
            date.fromisoformat(f["date_from"]),
            date.fromisoformat(f["date_to"]),
            uuid.UUID(f["section_id"]) if f.get("section_id") else None,
            uuid.UUID(f["student_id"]) if f.get("student_id") else None,
        )
        _require_report_access(db, p, export.kind, scope.student_id)
        columns, rows, meta = _report_rows(db, p, export.kind, scope)
        meta = {
            "Generated (UTC)": utcnow().strftime("%Y-%m-%d %H:%M"),
            "Period": f"{scope.date_from} to {scope.date_to}",
            **meta,
        }
        title = export.kind.replace("_", " ").capitalize() + " report"
        data = (
            to_xlsx(title, columns, rows, meta) if export.file_format == "xlsx" else to_pdf(title, columns, rows, meta)
        )
        name = f"{export.id.hex}.{export.file_format}"
        providers.save_report_file(name, data)
        export.status, export.storage_key, export.row_count = "ready", name, len(rows)
    except PermissionDenied:
        export.status, export.error = "failed", "Access no longer permitted"
    except Exception as exc:  # noqa: BLE001 - recorded on the export; the requester sees it in the list
        h.log.exception("report_generation_failed", extra={"export_id": str(export_id), "kind": export.kind})
        export.status, export.error = "failed", f"{type(exc).__name__}: {exc}"[:300]
    export.finished_at = utcnow()
    db.flush()


def _fmt(value: datetime | None) -> str:
    return value.strftime("%Y-%m-%d %H:%M") if value else ""


def _report_rows(
    db: Session, p: Principal, kind: str, scope: h.AnalyticsScope
) -> tuple[list[str], list[list[Any]], dict[str, Any]]:
    if kind == "student_progress":
        return _progress_rows(db, p, scope)
    if kind in ("workload", "department_workload"):
        sections = h.scoped_sections(db, p, "workload.read", scope.section_id) or h.scoped_sections(
            db, p, "analytics.read", scope.section_id
        )
        tz = zone(institution_timezone(db, p.institution_id))
        min_weight, major_kinds, _, _ = h.clash_settings(db, p.institution_id)
        totals: dict[str, list[Any]] = {}
        for code, title, kind_, weight, hours in db.execute(
            select(Course.code, Course.title, Assessment.kind, Assessment.weight, Assessment.estimated_effort_hours)
            .join(Section, Section.course_id == Course.id)
            .join(Assessment, Assessment.section_id == Section.id)
            .where(
                Section.id.in_(sections),
                Assessment.state == "published",
                Assessment.canceled_at.is_(None),
                Assessment.due_at >= h.local_midnight(scope.date_from, tz),
                Assessment.due_at < h.local_midnight(scope.date_to, tz),
            )
        ):
            row = totals.setdefault(code, [code, title, 0, 0, 0.0])
            row[2] += 1
            row[3] += 1 if is_major(kind_, float(weight), min_weight, major_kinds) else 0
            row[4] = round(row[4] + hours, 2)
        rows = sorted(totals.values(), key=lambda r: -r[4])
        return ["Course", "Title", "Assessments", "Major", "Estimated hours"], rows, {"Rows": len(rows)}
    if kind == "deadlines":
        sections = h.scoped_sections(db, p, "analytics.read", scope.section_id)
        found = db.execute(
            join_section_course(
                select(
                    Course.code,
                    Assessment.title,
                    Assessment.kind,
                    Assessment.due_at,
                    Assessment.weight,
                    Assessment.estimated_effort_hours,
                    Assessment.state,
                )
            )
            .where(Section.id.in_(sections), Assessment.canceled_at.is_(None))
            .order_by(Assessment.due_at)
        ).all()
        return (
            ["Course", "Assessment", "Type", "Due (UTC)", "Weight %", "Estimated hours", "State"],
            [[c, t, k, _fmt(d), float(w), e, s] for c, t, k, d, w, e, s in found],
            {"Rows": len(found)},
        )
    if kind == "extension_history":  # reasons are excluded on purpose (data minimisation)
        sections = h.scoped_sections(db, p, "extension.read", scope.section_id)
        found = db.execute(
            join_section_course(
                select(
                    Course.code,
                    Assessment.title,
                    User.full_name,
                    ExtensionRequest.status,
                    ExtensionRequest.original_due_at,
                    ExtensionRequest.requested_due_at,
                    ExtensionRequest.approved_due_at,
                    ExtensionRequest.created_at,
                    ExtensionRequest.decided_at,
                ).join(Assessment, Assessment.id == ExtensionRequest.assessment_id)
            )
            .join(User, User.id == ExtensionRequest.student_id)
            .where(Section.id.in_(sections))
            .order_by(ExtensionRequest.created_at)
        ).all()
        return (
            [
                "Course",
                "Assessment",
                "Student",
                "Status",
                "Original due",
                "Requested",
                "Approved",
                "Requested at",
                "Decided at",
            ],
            [[c, t, n, s, _fmt(o), _fmt(r), _fmt(a), _fmt(cr), _fmt(de)] for c, t, n, s, o, r, a, cr, de in found],
            {"Rows": len(found)},
        )
    if kind == "late_submissions":
        items = [
            r
            for r in h.due_items(db, p, scope, h.scoped_sections(db, p, "submission.read", scope.section_id))
            if r["status"] == "late"
        ]
        names = user_names(db, {r["student_id"] for r in items})
        return (
            ["Course", "Assessment", "Student", "Effective due", "Submitted"],
            [
                [
                    r["course_code"],
                    r["assessment"],
                    names.get(r["student_id"], ""),
                    _fmt(r["effective_due_at"]),
                    _fmt(r["submitted_at"]),
                ]
                for r in items
            ],
            {"Rows": len(items)},
        )
    # risk_list
    students = h.risk_population(db, p)
    risks = h.risk_for_students(db, students)
    rows = [
        [
            s.full_name,
            risks[s.id]["level"],
            "; ".join(x["text"] for x in risks[s.id]["reasons"]),
            " ".join(risks[s.id]["support_actions"]),
        ]
        for s in sorted(students, key=lambda u: u.full_name)
        if risks[s.id]["level"] != "none"
    ]
    return (
        ["Student", "Level", "Reasons", "Suggested support"],
        rows,
        {"Rows": len(rows), "Note": "Rule-based indicators for human review only."},
    )


def _progress_rows(
    db: Session, p: Principal, scope: h.AnalyticsScope
) -> tuple[list[str], list[list[Any]], dict[str, Any]]:
    """One student's progress. Guardians see only the fields their link permits and never study logs."""
    assert scope.student_id is not None
    student = db.get(User, scope.student_id)
    assert student is not None
    shared = guardian_fields(db, p, student.id)
    is_guardian = bool(shared) and advisor_level(db, p, student.id) is None and not p.has("report.export")
    if is_guardian and "deadlines" not in (shared or set()):
        raise PermissionDenied("The student hasn't shared deadlines with you.")
    tz = zone(student.timezone)
    start, end, now = h.local_midnight(scope.date_from, tz), h.local_midnight(scope.date_to, tz), utcnow()
    items = [
        i
        for i in student_work_items(db, [student], start, end)[student.id]
        if i.source == "assessment" and i.due_at < end
    ]
    logged: dict[Any, float] = {}
    if not is_guardian:
        logged = {
            aid: (secs or 0) / 3600
            for aid, secs in db.execute(
                select(TimeEntry.assessment_id, func.sum(TimeEntry.accumulated_seconds))
                .where(TimeEntry.student_id == student.id, TimeEntry.state == "stopped")
                .group_by(TimeEntry.assessment_id)
            )
        }
    show_status = not is_guardian or "submission_status" in (shared or set())
    columns = (
        ["Course", "Assessment", "Type", "Due"]
        + (["Status"] if show_status else [])
        + ([] if is_guardian else ["Estimated hours", "Logged hours"])
    )
    rows = []
    for it in sorted(items, key=lambda i: i.due_at):
        row: list[Any] = [it.course_code, it.title, it.kind, it.due_at.astimezone(tz).strftime("%Y-%m-%d %H:%M")]
        if show_status:
            row.append("Submitted" if it.submitted else "Missing" if it.due_at < now else "Upcoming")
        if not is_guardian:
            row += [round(float(it.effort_hours or 0), 1), round(logged.get(it.id, 0.0), 1)]
        rows.append(row)
    h.audit(
        db,
        p,
        "read.student_progress_report",
        "read",
        "Student progress report built",
        target_type="user",
        target_id=student.id,
    )
    return columns, rows, {"Rows": len(rows), "Student": student.full_name}


def report_students(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Advisees and linked students the caller may export a progress report for."""
    p.require_any("report.export", "report.export_student")
    ids: set[uuid.UUID] = set()
    if p.has("report.export_student"):
        ids |= set(
            db.scalars(
                select(AdvisorAssignment.student_id).where(
                    AdvisorAssignment.advisor_id == p.id, AdvisorAssignment.active.is_(True)
                )
            )
        )
        ids |= set(
            db.scalars(
                select(GuardianLink.student_id).where(GuardianLink.guardian_id == p.id, GuardianLink.status == "active")
            )
        )
    users = load_users(db, [i for i in ids if can_export_student(db, p, i)])
    return sorted(
        ({"id": str(u.id), "name": u.full_name, "studentId": u.external_id or ""} for u in users.values()),
        key=lambda x: x["name"],
    )


def download_report(db: Session, p: Principal, report_id: uuid.UUID) -> tuple[str, str, bytes]:
    """The caller's own finished report (download audited): (filename, media type, bytes)."""
    p.require_any("report.export", "report.export_student")
    export = db.get(ReportExport, report_id)
    if export is None or export.requested_by != p.id or export.status != "ready" or not export.storage_key:
        raise NotFound()
    try:
        data = providers.load_report_file(export.storage_key)
    except FileNotFoundError as exc:
        raise NotFound("The report file has expired. Generate it again.") from exc
    h.audit(
        db,
        p,
        "export.report_downloaded",
        "export",
        f"{export.kind} report downloaded",
        target_type="report",
        target_id=export.id,
    )
    return f"{export.kind}.{export.file_format}", REPORT_MEDIA[export.file_format], data


# ============================================================
# FEATURE 24: CALENDAR SYNCHRONIZATION
# ============================================================


def _connection_row(c: CalendarConnection) -> dict[str, Any]:
    return {
        "id": c.id,
        "provider": c.provider,
        "status": c.status,
        "simulated": c.simulated,
        "last_sync_at": c.last_sync_at,
        "last_error": c.last_error,
    }


def calendar_connections(db: Session, p: Principal) -> list[dict[str, Any]]:
    return [
        _connection_row(c) for c in db.scalars(select(CalendarConnection).where(CalendarConnection.user_id == p.id))
    ]


def _calendar_owner(p: Principal) -> None:
    if not p.has_self("self.read"):
        raise PermissionDenied("Calendar sync is available for students' own deadlines.")


def calendar_connect_start(p: Principal, provider: str) -> tuple[str, str]:
    """Google's consent URL (live sync) and the browser binder for the state cookie."""
    _calendar_owner(p)
    if provider != "google" or not providers.google_configured():
        raise AppError(
            "This calendar provider isn't set up for live sync.", code="CALENDAR_NOT_CONFIGURED", status_code=501
        )
    state, _, binder = h.oauth_state("calendar", provider, p.id)
    return providers.google_calendar_authorization_url(state), binder


def calendar_connect(
    db: Session, p: Principal, provider: str, code: str, state: str | None, binder: str | None
) -> dict[str, Any]:
    """Live Google once configured (code and browser state checked); otherwise a simulated connection."""
    _calendar_owner(p)
    connection = db.scalar(
        select(CalendarConnection).where(CalendarConnection.user_id == p.id, CalendarConnection.provider == provider)
    )
    if connection is None:
        connection = CalendarConnection(user_id=p.id, provider=provider)
        db.add(connection)
        db.flush()
    if provider == "google" and providers.google_configured():
        h.check_oauth_state(state, binder, "calendar", provider, p.id)
        try:
            refresh = providers.google_calendar_exchange(code)
            if connection.simulated:  # simulated event ids mean nothing to Google
                db.execute(delete(CalendarSyncRecord).where(CalendarSyncRecord.connection_id == connection.id))
                connection.external_calendar_id = None
            connection.simulated, connection.access_token_encrypted = False, None
            connection.refresh_token_encrypted = encrypt(refresh)
            google = providers.GoogleCalendarProvider()
            try:
                connection.external_calendar_id = google.ensure_calendar(connection, p.user.timezone)
            finally:
                google.close()
        except providers.CalendarProviderError as exc:
            raise AppError(str(exc), code="CALENDAR_CONNECT_FAILED", status_code=400) from exc
    else:
        connection.simulated, connection.refresh_token_encrypted = True, None
        connection.access_token_encrypted = encrypt(code)
    connection.status, connection.last_error = "active", None
    h.audit(
        db,
        p,
        "integration.calendar_connected",
        "access",
        f"{provider} calendar connected",
        target_type="calendar_connection",
        target_id=connection.id,
    )
    db.flush()
    return _connection_row(connection)


def _own_connection(db: Session, p: Principal, connection_id: uuid.UUID) -> CalendarConnection:
    connection = db.get(CalendarConnection, connection_id)
    if connection is None or connection.user_id != p.id:
        raise NotFound()
    return connection


def _sync_events(db: Session, user: User) -> list[dict[str, Any]]:
    now = utcnow()
    events = [
        {
            "source_type": "assessment",
            "source_id": it.id,
            "title": f"{it.course_code}: {it.title} due",
            "start": it.due_at - timedelta(minutes=30),
            "end": it.due_at,
            "description": f"{it.kind.title()} for {it.course_code}. Weight {it.weight:g}%.",
        }
        for it in student_work_items(db, [user], now - timedelta(days=30), now + timedelta(days=120))[user.id]
        if it.source == "assessment"
    ]
    events += [
        {
            "source_type": "study_block",
            "source_id": b.id,
            "title": "Study block",
            "start": b.start_at,
            "end": b.end_at,
            "description": "Planned study time.",
        }
        for b in db.scalars(
            select(StudyBlock).where(
                StudyBlock.student_id == user.id, StudyBlock.status == "accepted", StudyBlock.end_at > now
            )
        )
    ]
    return events


def sync_calendar(db: Session, p: Principal, connection_id: uuid.UUID) -> dict[str, Any]:
    """Push deadlines and accepted study blocks; each event has its own record, so work done before a provider
    failure is kept and the failure is reported (not raised)."""
    connection = _own_connection(db, p, connection_id)
    stats: dict[str, Any] = {"simulated": connection.simulated, "created": 0, "updated": 0, "canceled": 0}
    if connection.status != "active":
        return stats
    provider = providers.calendar_provider_for(connection)
    existing = {
        (r.source_type, r.source_id): r
        for r in db.scalars(select(CalendarSyncRecord).where(CalendarSyncRecord.connection_id == connection.id))
    }
    seen = set()
    try:
        for event in _sync_events(db, p.user):
            key = (event["source_type"], event["source_id"])
            seen.add(key)
            digest = hashlib.sha256(
                f"{event['title']}|{event['start'].isoformat()}|{event['end'].isoformat()}|{event['description']}".encode()
            ).hexdigest()
            record_ = existing.get(key)
            if record_ is None:
                external = provider.create_event(connection, event)
                db.add(
                    CalendarSyncRecord(
                        connection_id=connection.id,
                        source_type=key[0],
                        source_id=key[1],
                        external_event_id=external,
                        content_hash=digest,
                    )
                )
                stats["created"] += 1
            elif record_.status == "canceled" or record_.content_hash != digest:
                record_.external_event_id = provider.update_event(connection, record_.external_event_id, event)
                record_.content_hash, record_.status = digest, "synced"
                stats["updated"] += 1
        for key, record_ in existing.items():
            if key not in seen and record_.status != "canceled":
                provider.cancel_event(connection, record_.external_event_id)
                record_.status = "canceled"
                stats["canceled"] += 1
        connection.last_error, connection.last_sync_at = None, utcnow()
    except providers.CalendarProviderError as exc:
        connection.last_error = str(exc)[:300]
        if exc.reconnect:
            connection.status = "error"
        stats["error"] = connection.last_error
    finally:
        provider.close()
    db.flush()
    return stats


def revoke_calendar(db: Session, p: Principal, connection_id: uuid.UUID) -> dict[str, Any]:
    connection = _own_connection(db, p, connection_id)
    provider = providers.calendar_provider_for(connection)
    try:
        provider.revoke(connection)
    finally:
        provider.close()
    connection.status, connection.access_token_encrypted, connection.refresh_token_encrypted = "revoked", None, None
    h.audit(
        db,
        p,
        "integration.calendar_revoked",
        "access",
        f"{connection.provider} calendar disconnected",
        target_type="calendar_connection",
        target_id=connection.id,
    )
    return _connection_row(connection)


# ============================================================
# FEATURE 25: AUDIT LOGS AND SYSTEM CONFIGURATION
# ============================================================


def audit_logs(db: Session, p: Principal, limit: int = 300) -> list[dict[str, Any]]:
    """Full detail for `audit.read`; `audit.read_minimal` sees security and access events without IPs."""
    full = p.has("audit.read")
    if not full and not p.has("audit.read_minimal"):
        raise PermissionDenied()
    stmt = select(AuditEvent).where(AuditEvent.institution_id == p.institution_id)
    if not full:
        stmt = stmt.where(AuditEvent.category.in_(("security", "access")))
    rows = list(db.scalars(stmt.order_by(AuditEvent.at.desc()).limit(limit)))
    actors = {r.actor_id for r in rows if r.actor_id}
    names = user_names(db, actors)
    keys = role_keys_by_user(db, actors)
    out = []
    for r in rows:
        failed = any(w in r.action for w in ("fail", "denied", "locked", "rejected", "reuse"))
        warning = any(w in r.action for w in ("reset", "revoke", "escalat", "disable"))
        role = (
            next((k for k in ROLE_PRECEDENCE if k in keys.get(r.actor_id, set())), "system") if r.actor_id else "system"
        )
        out.append(
            {
                "id": str(r.id),
                "timestamp": iso(r.at),
                "user": names.get(r.actor_id, "System") if r.actor_id else "System",
                "role": role,
                "action": r.action,
                "category": r.category,
                "resource": f"{r.target_type}:{r.target_id}" if r.target_type else "",
                "ip": (r.ip or "") if full else "",
                "status": "failed" if failed else "warning" if warning else "success",
                "details": r.summary,
            }
        )
    return out


def settings_rows(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require("config.manage")
    stored = {
        r.key
        for r in db.scalars(select(InstitutionSetting).where(InstitutionSetting.institution_id == p.institution_id))
    }
    return [
        {
            "key": key,
            "value": get_setting(db, p.institution_id, key),
            "default": d.default,
            "description": d.description,
            "overridden": key in stored,
        }
        for key, d in SETTINGS_REGISTRY.items()
    ]


def update_setting(db: Session, p: Principal, key: str, value: Any) -> dict[str, Any]:
    p.require("config.manage")
    new = h.set_setting(db, p, key, value)
    d = SETTINGS_REGISTRY[key]
    return {"key": key, "value": new, "default": d.default, "description": d.description, "overridden": True}


def reset_setting(db: Session, p: Principal, key: str) -> dict[str, Any]:
    p.require("config.manage")
    default = h.reset_setting(db, p, key)
    return {
        "key": key,
        "value": default,
        "default": default,
        "description": SETTINGS_REGISTRY[key].description,
        "overridden": False,
    }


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
    h.set_setting(db, p, key, parsed)
    return next(t for t in system_thresholds(db, p) if t["id"] == threshold_id)


def retention_cleanup(db: Session, now: datetime | None = None) -> dict[str, int]:
    """Worker job (nightly): expired sessions and one-time tokens go after 30 days; stored copies of simulated
    email bodies after 7 days."""
    now = now or utcnow()
    cutoff = now - timedelta(days=30)
    counts = {
        "sessions": db.execute(delete(AuthSession).where(AuthSession.expires_at < cutoff)).rowcount,  # type: ignore[attr-defined]
        "otp": db.execute(delete(OtpChallenge).where(OtpChallenge.expires_at < cutoff)).rowcount,  # type: ignore[attr-defined]
        "webauthn_challenges": db.execute(
            delete(WebauthnChallenge).where(WebauthnChallenge.expires_at < now - timedelta(days=1))
        ).rowcount,  # type: ignore[attr-defined]
        "reset_tokens": db.execute(delete(PasswordResetToken).where(PasswordResetToken.expires_at < cutoff)).rowcount,  # type: ignore[attr-defined]
        "verification_tokens": db.execute(
            delete(EmailVerificationToken).where(EmailVerificationToken.expires_at < cutoff)
        ).rowcount,  # type: ignore[attr-defined]
        "bodies_scrubbed": db.execute(
            update(NotificationDelivery)
            .where(NotificationDelivery.created_at < now - timedelta(days=7), NotificationDelivery.body.is_not(None))
            .values(body=None)
        ).rowcount,  # type: ignore[attr-defined]
    }
    return {k: int(v or 0) for k, v in counts.items()}


def admin_overview(db: Session, p: Principal) -> dict[str, Any]:
    p.require("user.manage")
    tz = zone(p.user.timezone)
    today = utcnow().astimezone(tz).date()
    created = list(db.scalars(select(User.created_at).where(User.institution_id == p.institution_id)))
    growth = []
    for back in range(5, -1, -1):
        year, month = today.year, today.month - back
        while month <= 0:
            year, month = year - 1, month + 12
        end = datetime(year + (month == 12), month % 12 + 1, 1, tzinfo=tz)
        growth.append({"month": f"{date(year, month, 1):%b}", "users": sum(1 for c in created if c < end)})
    per_role = db.execute(
        select(Role.key, func.count(func.distinct(UserRole.user_id)))
        .join(UserRole, UserRole.role_id == Role.id)
        .join(User, User.id == UserRole.user_id)
        .where(User.institution_id == p.institution_id)
        .group_by(Role.key)
    ).all()
    jobs = db.execute(
        select(JobRun.job_name, func.max(JobRun.finished_at))
        .where(JobRun.status == "succeeded")
        .group_by(JobRun.job_name)
    ).all()
    active = (
        db.scalar(
            select(func.count()).where(
                User.institution_id == p.institution_id, User.last_active_at >= utcnow() - timedelta(minutes=15)
            )
        )
        or 0
    )
    open_tickets = (
        db.scalar(
            select(func.count()).where(
                SupportTicket.institution_id == p.institution_id, SupportTicket.status.in_(OPEN_TICKET_STATES)
            )
        )
        or 0
    )
    overrides = h.template_overrides(db, p.institution_id)
    return {
        "userGrowth": growth,
        "roleDistribution": [
            {"name": ROLE_LABELS.get(k, k), "value": n, "color": AVATAR_COLORS[i % len(AVATAR_COLORS)]}
            for i, (k, n) in enumerate(sorted(per_role))
        ],
        "activeNow": active,
        "totalUsers": len(created),
        "openTickets": open_tickets,
        "jobs": [{"job": j, "lastFinishedAt": iso(t)} for j, t in jobs],
        "notificationTemplates": [
            {
                "kind": k,
                "title": (overrides.get(k) or {}).get("title", TEMPLATES[k]["title"]),
                "body": (overrides.get(k) or {}).get("body", TEMPLATES[k]["body"]),
            }
            for k in TEMPLATES
        ],
    }


def build_report_in_background(export_id: uuid.UUID) -> None:
    """Runs after the request that queued the export has committed (own session). The worker sweeps any leftovers."""
    with h.new_session() as db:
        build_report(db, export_id)
        db.commit()


# ============================================================
# FEATURE 26: ROLE DASHBOARDS
# ============================================================


def parent_summary(db: Session, p: Principal) -> dict[str, Any]:
    """The guardian dashboard for the linked student, limited to the fields the link (and institution) permit.
    Study logs and risk information are never shared with guardians."""
    p.require("guardian.read_linked")
    student_id = db.scalar(
        select(GuardianLink.student_id).where(GuardianLink.guardian_id == p.id, GuardianLink.status == "active")
    )
    student = db.get(User, student_id) if student_id else None
    if student is None:
        raise NotFound("No active link to a student yet. Ask the student for an invite code.")
    fields = guardian_fields(db, p, student.id) or set()
    term = current_term(db, student.institution_id)
    now = utcnow()
    items = [
        i
        for i in student_work_items(db, [student], now - timedelta(days=120), now + timedelta(days=7))[student.id]
        if i.source == "assessment"
    ]
    out: dict[str, Any] = {
        "student": {
            "name": student.full_name,
            "studentId": student.external_id or "",
            "program": student.department or "",
            "semester": term.name if term else "",
            "year": f"{term.start_date.year} / {term.start_date.year + 1}" if term else "",
            "avatarInitials": student.avatar_initials or initials_of(student.full_name),
        },
        "permittedFields": sorted(fields),
        "privacyNote": "You see only what the student and the institution have authorized. Study logs and risk "
        "information are never shared with guardians.",
        "gpa": None,
        "gpaTrend": [],
        "attendance": None,
        "assignmentsCompleted": None,
        "assignmentsTotal": None,
        "courseProgress": [],
        "upcomingDeadlines": [],
        "announcements": [],
        "weeklyActivity": [],
        "workloadLevel": None,
    }
    if "workload_level" in fields:
        first = week_start(now.astimezone(zone(student.timezone)).date())
        out["workloadLevel"] = h.week_summary(db, student, first, items)["level"]
    if "grades" in fields:
        overall = db.scalar(
            select(func.avg(Grade.adjusted_score * 100.0 / Assessment.max_marks))
            .select_from(Grade)
            .join(Submission, Submission.id == Grade.submission_id)
            .join(Assessment, Assessment.id == Submission.assessment_id)
            .where(Submission.student_id == student.id, Assessment.max_marks > 0)
        )
        out["gpa"] = gpa_from_percent(float(overall or 0))
        out["gpaTrend"] = [gpa_from_percent(x) for x in h.period_scores(db, [student.id], 6, 30)[student.id]]
    if "submission_status" in fields:
        due = [i for i in items if i.due_at < now]
        out["assignmentsCompleted"], out["assignmentsTotal"] = sum(1 for i in due if i.submitted), len(due)
        sections = h.readable_sections(db, load_principal(db, student, None), active_only=True)
        totals = dict(
            db.execute(
                select(Assessment.section_id, func.count())
                .where(
                    Assessment.section_id.in_([s.id for s in sections]),
                    Assessment.state == "published",
                    Assessment.canceled_at.is_(None),
                )
                .group_by(Assessment.section_id)
            )
            .tuples()
            .all()
        )
        done = dict(
            db.execute(
                select(Assessment.section_id, func.count())
                .select_from(Submission)
                .join(Assessment, Assessment.id == Submission.assessment_id)
                .where(Submission.student_id == student.id)
                .group_by(Assessment.section_id)
            )
            .tuples()
            .all()
        )
        cards = (
            {c["id"]: c for c in h.course_cards(db, load_principal(db, student, None), sections, now)}
            if "grades" in fields
            else {}
        )
        out["courseProgress"] = [
            {
                "code": s.course.code,
                "name": s.course.title,
                "color": s.course.color,
                "grade": (cards.get(str(s.id)) or {}).get("grade") or "—",
                "progress": round(100 * done.get(s.id, 0) / totals[s.id]) if totals.get(s.id) else 0,
            }
            for s in sections
        ]
    if "deadlines" in fields:
        out["upcomingDeadlines"] = [
            {"title": i.title, "course": i.course_code, "dueAt": iso(i.due_at), "submitted": i.submitted}
            for i in sorted(items, key=lambda i: i.due_at)
            if now <= i.due_at < now + timedelta(days=7)
        ]
        out["announcements"] = announcements(db, load_principal(db, student, None))[:5]
    return out


# ============================================================
# FEATURE 27: EXAM TIMETABLE
# ============================================================


def _current_term_or_404(db: Session, p: Principal) -> Term:
    term = current_term(db, p.institution_id)
    if term is None:
        raise NotFound("There's no current term. Create one first.")
    return term


def _exam_rows(db: Session, term: Term) -> list[dict[str, Any]]:
    """Exam-type assessments of the term with their session (if scheduled) and enrolled students."""
    rows = db.execute(
        join_section_course(select(Assessment, Course.code, Course.title, ExamSession))
        .outerjoin(ExamSession, ExamSession.assessment_id == Assessment.id)
        .where(Course.term_id == term.id, Assessment.kind == "exam", Assessment.canceled_at.is_(None))
        .order_by(Assessment.due_at)
    ).all()
    members: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    if rows:
        for sid, student in db.execute(
            select(Enrollment.section_id, Enrollment.student_id).where(
                Enrollment.section_id.in_({a.section_id for a, *_ in rows}), Enrollment.status == "active"
            )
        ):
            members[sid].add(student)
    return [
        {
            "assessment": a,
            "course_code": code,
            "course_title": title,
            "session": session,
            "students": members[a.section_id],
        }
        for a, code, title, session in rows
    ]


def _exam_clashes(rows: list[dict[str, Any]], tz_name: str) -> list[dict[str, Any]]:
    """Pairs of scheduled exams sharing students that overlap in time (or fall on the same local day)."""
    tz = zone(tz_name)
    scheduled = [r for r in rows if r["session"] is not None]
    out = []
    for i, a in enumerate(scheduled):
        for b in scheduled[i + 1 :]:
            shared = a["students"] & b["students"]
            if not shared:
                continue
            sa, sb = a["session"], b["session"]
            overlap = sa.starts_at < sb.starts_at + timedelta(
                minutes=sb.duration_minutes
            ) and sb.starts_at < sa.starts_at + timedelta(minutes=sa.duration_minutes)
            if overlap or sa.starts_at.astimezone(tz).date() == sb.starts_at.astimezone(tz).date():
                out.append({"severity": "overlap" if overlap else "same_day", "a": a, "b": b, "shared": len(shared)})
    return out


def exams(db: Session, p: Principal) -> list[dict[str, Any]]:
    """The current term's exam timetable, with clashes marked."""
    p.require("exam.read")
    term = _current_term_or_404(db, p)
    tz_name = institution_timezone(db, p.institution_id)
    tz = zone(tz_name)
    rows = _exam_rows(db, term)
    clash_with: dict[uuid.UUID, str] = {}
    for clash in _exam_clashes(rows, tz_name):
        clash_with.setdefault(clash["a"]["assessment"].id, clash["b"]["course_code"])
        clash_with.setdefault(clash["b"]["assessment"].id, clash["a"]["course_code"])
    invigilators = user_names(db, {uuid.UUID(i) for r in rows if r["session"] for i in r["session"].invigilator_ids})
    out = []
    for r in rows:
        a, session = r["assessment"], r["session"]
        start = (session.starts_at if session else a.due_at).astimezone(tz)
        status = (
            "draft"
            if session is None
            else "clash"
            if a.id in clash_with
            else "published"
            if term.timetable_published_at
            else "scheduled"
        )
        out.append(
            {
                "id": str(a.id),
                "assessmentId": str(a.id),
                "courseCode": r["course_code"],
                "courseName": r["course_title"],
                "title": a.title,
                "date": start.date().isoformat(),
                "startTime": f"{start:%H:%M}",
                "durationMinutes": session.duration_minutes if session else 120,
                "room": session.room if session else "",
                "seats": (session.seats if session and session.seats else len(r["students"])),
                "enrolled": len(r["students"]),
                "invigilators": [
                    invigilators[uuid.UUID(i)]
                    for i in (session.invigilator_ids if session else [])
                    if uuid.UUID(i) in invigilators
                ],
                "status": status,
                "clashWith": clash_with.get(a.id),
                "term": term.name,
            }
        )
    return out


def schedule_exam(db: Session, p: Principal, fields: dict[str, Any]) -> dict[str, Any]:
    """Schedule (or move) an exam sitting inside the term; invigilators are given by name."""
    p.require("exam.manage")
    term = _current_term_or_404(db, p)
    if term.status == "archived":
        raise Conflict("This term is archived and read-only.", code="TERM_ARCHIVED")
    rows = _exam_rows(db, term)
    if fields["assessment_id"]:
        row = next((r for r in rows if r["assessment"].id == fields["assessment_id"]), None)
    else:
        row = next((r for r in rows if r["course_code"] == fields["course_code"] and r["session"] is None), None)
    if row is None:
        raise ValidationFailed(
            "That course has no unscheduled exam this term. Ask the instructor to create one first.",
            code="NO_EXAM_ASSESSMENT",
        )
    tz = zone(institution_timezone(db, p.institution_id))
    try:
        starts = datetime.combine(
            date.fromisoformat(fields["date"]), time.fromisoformat(fields["start_time"]), tzinfo=tz
        )
    except ValueError as exc:
        raise ValidationFailed("Give a valid date and start time.") from exc
    if not term.start_date <= starts.date() <= term.end_date:
        raise ValidationFailed("The exam must be inside the term dates.", code="OUTSIDE_TERM")
    staff = []
    for name in fields["invigilators"]:
        person = db.scalar(
            select(User).where(
                User.institution_id == p.institution_id, func.lower(User.full_name) == name.strip().lower()
            )
        )
        if person is None:
            raise ValidationFailed(f"No staff member called {name!r}.", code="UNKNOWN_INVIGILATOR")
        staff.append(str(person.id))
    a = row["assessment"]
    session = db.scalar(select(ExamSession).where(ExamSession.assessment_id == a.id).with_for_update())
    before = session.starts_at.isoformat() if session else None
    if session is None:
        session = ExamSession(assessment_id=a.id, term_id=term.id)
        db.add(session)
    session.starts_at, session.duration_minutes, session.room = (
        starts,
        fields["duration_minutes"],
        fields["room"].strip(),
    )
    session.seats, session.invigilator_ids, session.scheduled_by = fields["seats"], staff, p.id
    db.flush()
    h.audit(
        db,
        p,
        "academic.exam_scheduled",
        "academic",
        f"Exam session scheduled for '{a.title}'",
        target_type="assessment",
        target_id=a.id,
        meta={"before": before, "after": starts.isoformat(), "room": session.room},
    )
    return next(x for x in exams(db, p) if x["id"] == str(a.id))


def publish_exam_timetable(db: Session, p: Principal, confirm: bool) -> dict[str, Any]:
    """Publish the term's timetable and notify every student with a scheduled exam. Overlapping clashes must be
    acknowledged (`confirm`)."""
    p.require("exam.manage")
    term = db.scalar(select(Term).where(Term.id == _current_term_or_404(db, p).id).with_for_update())
    assert term is not None
    rows = _exam_rows(db, term)
    if not any(r["session"] for r in rows):
        raise ValidationFailed("Schedule at least one exam before publishing.", code="NOTHING_TO_PUBLISH")
    overlaps = sum(
        1 for c in _exam_clashes(rows, institution_timezone(db, p.institution_id)) if c["severity"] == "overlap"
    )
    if overlaps and not confirm:
        raise AppError(
            f"{overlaps} exam clashes overlap in time for shared students. Resolve them or confirm.",
            code="EXAM_CLASHES",
            status_code=409,
            details={"overlap_clashes": overlaps},
        )
    now = utcnow()
    term.timetable_published_at, term.timetable_published_by = now, p.id
    students = load_users(db, set().union(*(r["students"] for r in rows if r["session"])))
    notified = h.notify_many(
        db,
        list(students.values()),
        "exam_timetable_published",
        {"term": term.name},
        f"exam-tt:{term.id}:{now.isoformat()}",
        data={"term_id": str(term.id)},
    )
    h.audit(
        db,
        p,
        "academic.exam_timetable_published",
        "academic",
        f"Exam timetable published for {term.code}",
        target_type="term",
        target_id=term.id,
        meta={"overlap_clashes": overlaps, "students": len(students)},
    )
    return {"ok": True, "publishedAt": iso(now), "notified": notified}


# ============================================================
# FEATURE 28: SUPPORT TICKETS
# ============================================================


def _ticket_cards(db: Session, p: Principal, tickets: list[SupportTicket]) -> list[dict[str, Any]]:
    agent = p.has("support.read")
    people = (
        {t.requester_id for t in tickets}
        | {t.assignee_id for t in tickets if t.assignee_id}
        | {e.actor_id for t in tickets for e in t.events if e.actor_id}
    )
    names = user_names(db, people)
    labels = h.role_labels(db, [t.requester_id for t in tickets])
    out = []
    for t in tickets:
        conversation: list[dict[str, Any]] = [
            {
                "author": names.get(t.requester_id, ""),
                "role": "requester",
                "text": t.description,
                "at": iso(t.created_at),
            }
        ]
        conversation += [
            {
                "author": names.get(e.actor_id, "System") if e.actor_id else "System",
                "role": "requester" if e.actor_id == t.requester_id else "support",
                "text": e.body,
                "at": iso(e.created_at),
                "internal": e.internal,
            }
            for e in t.events
            if e.kind == "comment" and (agent or not e.internal)
        ]
        escalated = t.priority == "urgent" and t.status in ("open", "in_progress")
        out.append(
            {
                "id": str(t.id),
                "userId": str(t.requester_id),
                "userName": names.get(t.requester_id, ""),
                "userRole": labels.get(t.requester_id, ""),
                "category": UI_TICKET_CATEGORY.get(t.category, "general"),
                "subject": t.subject,
                "description": t.description,
                "priority": UI_TICKET_PRIORITY.get(t.priority, "medium"),
                "status": "escalated" if escalated else UI_TICKET_STATUS.get(t.status, "open"),
                "assignee": names.get(t.assignee_id, "Unassigned") if t.assignee_id else "Unassigned",
                "createdAt": iso(t.created_at),
                "updatedAt": iso(t.updated_at),
                "version": t.version,
                "conversation": conversation,
            }
        )
    return out


def tickets(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Agents see the institution's queue; everyone else sees their own tickets."""
    stmt = (
        select(SupportTicket)
        .where(SupportTicket.institution_id == p.institution_id)
        .options(selectinload(SupportTicket.events))
    )
    if not p.has("support.read"):
        stmt = stmt.where(SupportTicket.requester_id == p.id)
    return _ticket_cards(db, p, list(db.scalars(stmt.order_by(SupportTicket.updated_at.desc()).limit(500))))


def _ticket(db: Session, p: Principal, ticket_id: uuid.UUID) -> SupportTicket:
    ticket = db.scalar(select(SupportTicket).where(SupportTicket.id == ticket_id).with_for_update(of=SupportTicket))
    if (
        ticket is None
        or ticket.institution_id != p.institution_id
        or not (ticket.requester_id == p.id or p.has("support.read"))
    ):
        raise NotFound()
    return ticket


def create_ticket(
    db: Session, p: Principal, subject: str, description: str, category: str, priority: str
) -> dict[str, Any]:
    open_count = (
        db.scalar(
            select(func.count()).where(SupportTicket.requester_id == p.id, SupportTicket.status.in_(OPEN_TICKET_STATES))
        )
        or 0
    )
    if open_count >= 10:
        raise TooManyRequests("You already have 10 open tickets. Add to an existing one instead.")
    ticket = SupportTicket(
        institution_id=p.institution_id,
        requester_id=p.id,
        subject=subject.strip(),
        description=description.strip(),
        category=UI_TICKET_CATEGORY_IN.get(category, "other"),
        priority=UI_TICKET_PRIORITY_IN.get(priority, "normal"),
    )
    ticket.events.append(TicketEvent(actor_id=p.id, kind="created", to_value="open"))
    db.add(ticket)
    db.flush()
    return _ticket_cards(db, p, [ticket])[0]


def reply_ticket(db: Session, p: Principal, ticket_id: uuid.UUID, text: str, internal: bool) -> dict[str, Any]:
    """A comment. Internal notes are for agents only; an agent's public reply notifies the requester."""
    ticket = _ticket(db, p, ticket_id)
    agent = p.has("support.manage")
    if internal and not agent:
        raise PermissionDenied("Only support staff can add internal notes.")
    if ticket.status == "closed" and not agent:
        raise Conflict("This ticket is closed. Open a new one if you still need help.", code="TICKET_CLOSED")
    ticket.events.append(TicketEvent(actor_id=p.id, kind="comment", body=text.strip(), internal=internal))
    if ticket.requester_id == p.id and ticket.status == "waiting":
        ticket.events.append(TicketEvent(actor_id=p.id, kind="status", from_value="waiting", to_value="open"))
        ticket.status = "open"
    ticket.version += 1
    db.flush()
    if agent and not internal and ticket.requester_id != p.id:
        _notify_requester(db, ticket)
    return _ticket_cards(db, p, [ticket])[0]


def _notify_requester(db: Session, ticket: SupportTicket) -> None:
    requester = db.get(User, ticket.requester_id)
    if requester is not None:
        h.notify(
            db,
            requester,
            "ticket_update",
            {"subject": ticket.subject, "status": ticket.status.replace("_", " ")},
            data={"ticket_id": str(ticket.id)},
            idempotency_key=f"ticket:{ticket.id}:v{ticket.version}",
        )


def set_ticket_status(db: Session, p: Principal, ticket_id: uuid.UUID, status: str) -> dict[str, Any]:
    """Agents change any status (escalated = urgent priority); requesters may only reopen or resolve their own."""
    ticket = _ticket(db, p, ticket_id)
    agent, own = p.has("support.manage"), ticket.requester_id == p.id
    if not agent and not (own and status in ("open", "resolved")):
        raise PermissionDenied()
    if status == "escalated" and ticket.priority != "urgent":
        ticket.events.append(TicketEvent(actor_id=p.id, kind="priority", from_value=ticket.priority, to_value="urgent"))
        ticket.priority = "urgent"
    new = UI_TICKET_STATUS_IN[status]
    changed = new != ticket.status
    if changed:
        ticket.events.append(TicketEvent(actor_id=p.id, kind="status", from_value=ticket.status, to_value=new))
        ticket.status = new
        ticket.resolved_at = utcnow() if new == "resolved" else None
    ticket.version += 1
    if changed and not own:
        _notify_requester(db, ticket)
    if agent:
        h.audit(
            db,
            p,
            "support.ticket_updated",
            "access",
            f"Ticket updated ({ticket.status})",
            target_type="support_ticket",
            target_id=ticket.id,
        )
    db.flush()
    return _ticket_cards(db, p, [ticket])[0]


def support_user_lookup(db: Session, p: Principal, q: str) -> list[dict[str, Any]]:
    """Agents find an account by name or email: identity and access only, no academic data. Audited."""
    p.require_any("support.read", "user.manage")
    term = q.strip().lower()
    if len(term) < 2:
        return []
    like = f"%{escape_like(term)}%"
    users = list(
        db.scalars(
            select(User)
            .where(
                User.institution_id == p.institution_id,
                or_(func.lower(User.full_name).like(like, escape="\\"), func.lower(User.email).like(like, escape="\\")),
            )
            .order_by(User.full_name)
            .limit(25)
        )
    )
    h.audit(db, p, "support.user_lookup", "read", f"Looked up accounts ({len(users)} found)", meta={"q_len": len(term)})
    with_mfa = set(
        db.scalars(
            select(MfaFactor.user_id).where(
                MfaFactor.user_id.in_([u.id for u in users]), MfaFactor.confirmed_at.is_not(None)
            )
        )
    )
    rows = h.users_public(db, users)
    for row, user in zip(rows, users, strict=True):
        flags = ui_flags(load_principal(db, user, None))
        row["permissions"] = sorted(k for k, on in flags.items() if on)
        row["mfaEnrolled"] = user.id in with_mfa
    return rows


# ============================================================
# FEATURE 29: ADVISING AND INTERVENTIONS
# ============================================================


def advisees(db: Session, p: Principal) -> list[dict[str, Any]]:
    """The advisor's students with early-warning detail (trends only where the student allows "detail")."""
    p.require("student.read_assigned")
    ids = list(
        db.scalars(
            select(AdvisorAssignment.student_id).where(
                AdvisorAssignment.advisor_id == p.id, AdvisorAssignment.active.is_(True)
            )
        )
    )
    students = list(load_users(db, ids).values())
    risks = h.risk_for_students(db, students)
    out = []
    for card, student in zip(_risk_cards(db, students, risks), students, strict=True):
        visibility = student.preferences.advisor_visibility if student.preferences else "aggregate"
        if visibility != "detail":
            card.update(gpaTrend=[], performanceTrend=[], workloadStatus="light")
        card["visibility"] = visibility
        card["successProbability"] = round(1 - card["riskScore"] / 100, 2)
        card["priorityScore"] = card["riskScore"] + (10 if card["interventionStatus"] in ("none", "monitoring") else 0)
        out.append(card)
    return sorted(out, key=lambda c: -c["priorityScore"])


def add_intervention(db: Session, p: Principal, student_id: uuid.UUID, fields: dict[str, Any]) -> dict[str, Any]:
    p.require("intervention.manage")
    student, _ = require_assigned(db, p, student_id)
    intervention = AdvisorIntervention(
        advisor_id=p.id,
        student_id=student.id,
        kind=fields["kind"],
        summary=fields["summary"].strip(),
        notes=fields["notes"].strip(),
        follow_up_on=fields["follow_up_on"],
        risk_level_at_time=student_risk(db, student)["level"],
    )
    db.add(intervention)
    db.flush()
    h.audit(
        db,
        p,
        "academic.intervention_recorded",
        "academic",
        f"Advisor intervention recorded ({fields['kind']})",
        target_type="user",
        target_id=student.id,
    )
    return {
        "id": str(intervention.id),
        "kind": intervention.kind,
        "summary": intervention.summary,
        "followUpOn": iso(intervention.follow_up_on),
    }


# ============================================================
# FEATURE 32: MACHINE-LEARNING MODELS
# ============================================================


def _provenance(db: Session, task: str) -> dict[str, Any]:
    version = db.scalar(
        select(ModelVersion)
        .where(ModelVersion.task == task, ModelVersion.status == "active")
        .order_by(ModelVersion.version.desc())
    )
    if version is None:
        return {
            "name": MODEL_TITLES[task] + " (rule fallback)",
            "task": task,
            "algorithm": "rules",
            "features": [],
            "metrics": {},
            "trainedAt": None,
            "version": None,
            "dataLabel": None,
            "method": "rule_fallback",
        }
    numbers = {
        k: v for k, v in (version.metrics or {}).items() if isinstance(v, int | float) and not isinstance(v, bool)
    }
    return {
        "name": MODEL_TITLES[task],
        "task": task,
        "algorithm": version.algorithm,
        "features": list(version.feature_names or []),
        "metrics": numbers,
        "trainedAt": iso(version.activated_at or version.created_at),
        "version": version.version,
        "dataLabel": version.data_label,
        "method": "ml",
    }


def _band3(p: float) -> str:
    return "high" if p >= 0.5 else "medium" if p >= 0.25 else "low"


def _predict_student(db: Session, p: Principal) -> dict[str, Any]:
    """Miss risk of each pending assignment, from time left, effort, load, overdue work, progress and attendance."""
    now, me = utcnow(), p.user
    cards = my_assignments(db, p)
    pending = [c for c in cards if c["status"] == "pending" and c["state"] == "published"]
    overdue = sum(1 for c in cards if c["status"] == "overdue")
    items = student_work_items(db, [me], now - timedelta(days=8), now + timedelta(days=8), include_submitted=False)[
        me.id
    ]
    week = h.week_summary(db, me, now.astimezone(zone(me.timezone)).date(), items)
    available = (me.preferences.available_hours_per_week if me.preferences else 0) or 20.0
    logged = dict(
        db.execute(
            select(TimeEntry.assessment_id, func.sum(TimeEntry.accumulated_seconds))
            .where(TimeEntry.student_id == me.id)
            .group_by(TimeEntry.assessment_id)
        )
        .tuples()
        .all()
    )
    present = func.count().filter(AttendanceRecord.status.in_(("present", "late", "excused")))
    attendance = {
        sid: 100.0 * ok / total
        for sid, total, ok in db.execute(
            select(AttendanceRecord.section_id, func.count(), present)
            .where(AttendanceRecord.student_id == me.id)
            .group_by(AttendanceRecord.section_id)
        )
        if total
    }
    kinds = (
        dict(
            db.execute(
                select(Assessment.id, Assessment.kind).where(Assessment.id.in_([uuid.UUID(c["id"]) for c in pending]))
            )
            .tuples()
            .all()
        )
        if pending
        else {}
    )
    features = [
        {
            "days_until": max(0.0, (datetime.fromisoformat(c["dueAt"]) - now).total_seconds() / 86400),
            "est_hours": c["estimatedHours"] or 1.0,
            "weekly_load": float(week["hours"]),
            "capacity": float(available),
            "overdue": float(overdue),
            "progress": min(1.0, (logged.get(uuid.UUID(c["id"])) or 0) / 3600 / (c["estimatedHours"] or 1.0)),
            "attendance": attendance.get(uuid.UUID(c["courseId"]), 85.0),
            "kind": kinds.get(uuid.UUID(c["id"]), "assignment"),
        }
        for c in pending
    ]
    risks = h.model_scores(db, "deadline_miss", features, lambda f: float(ml.deadline_miss_rule(pd.DataFrame([f]))[0]))
    at_risk = sorted(
        (
            {
                "assignmentId": c["id"],
                "title": c["title"],
                "courseCode": c["courseCode"],
                "dueAt": c["dueAt"],
                "missRisk": round(r, 3),
            }
            for c, r in zip(pending, risks, strict=True)
        ),
        key=lambda r: -r["missRisk"],
    )
    overall = round(max((r["missRisk"] for r in sorted(at_risk, key=lambda r: r["dueAt"])[:3]), default=0.0), 3)
    top = at_risk[0] if at_risk else None
    return {
        "overallMissRisk": overall,
        "riskBand": _band3(overall),
        "assignmentsAtRisk": at_risk[:8],
        "recommendedDailyHours": round(float(week["hours"]) / 7, 1),
        "summary": f"{top['title']} has the highest miss risk ({round(top['missRisk'] * 100)}%). Start it first."
        if top and top["missRisk"] >= 0.25
        else "No upcoming deadline looks likely to be missed.",
    }


def _predict_grader(db: Session, p: Principal) -> dict[str, Any]:
    queue = [g for g in grading_queue(db, p) if g["status"] == "ungraded"][:60]
    ids = [uuid.UUID(g["submissionId"]) for g in queue]
    rows = (
        {
            s.id: (s, a)
            for s, a in db.execute(
                select(Submission, Assessment)
                .join(Assessment, Assessment.id == Submission.assessment_id)
                .where(Submission.id.in_(ids))
            )
        }
        if ids
        else {}
    )
    minutes = h.model_scores(db, "grading", [h.grading_features(rows[i][1], rows[i][0]) for i in ids], h.grading_rule)
    items = sorted(
        ({**g, "predictedMinutes": round(m)} for g, m in zip(queue, minutes, strict=True)),
        key=lambda g: -g["predictedMinutes"],
    )
    risky = []
    if p.has("risk.read") or p.has("student.read_assigned"):
        risky = [
            {"id": r["id"], "name": r["name"], "riskLevel": r["riskLevel"]}
            for r in students_at_risk(db, p)
            if r["riskLevel"] in ("high", "critical")
        ]
    total = round(sum(minutes) / 60, 1)
    return {
        "gradingQueue": items,
        "totalGradingHours": total,
        "atRiskStudents": risky,
        "summary": f"About {total} h of marking for {len(items)} ungraded submissions."
        if items
        else "Nothing waiting to be graded.",
    }


def _predict_coordinator(db: Session, p: Principal) -> dict[str, Any]:
    """Chance each of the next 14 days becomes a clash day for the cohort."""
    sections = h.coordinated_sections(db, p)
    tz = zone(p.user.timezone)
    today = utcnow().astimezone(tz).date()
    term = current_term(db, p.institution_id)
    min_weight = float(get_setting(db, p.institution_id, "clash.major_weight_min"))
    start = h.local_midnight(today, tz)
    due = [a for a, _ in h.deadlines_in(db, sections, start - timedelta(days=1), start + timedelta(days=15))]
    days = [today + timedelta(days=k) for k in range(14)]
    features: list[dict[str, Any]] = []
    for d in days:
        same = [a for a in due if a.due_at.astimezone(tz).date() == d]
        near = [a for a in due if abs((a.due_at.astimezone(tz).date() - d).days) <= 1]
        features.append(
            {
                "due_count": float(len(same)),
                "majors_due": float(sum(float(a.weight) >= min_weight for a in same)),
                "exams_due": float(sum(a.kind == "exam" for a in same)),
                "total_hours": float(sum(a.estimated_effort_hours for a in near)),
                "week_of_term": float((d - term.start_date).days // 7 + 1) if term else 8.0,
                "weekday": ml.WEEKDAYS[d.weekday()],
            }
        )
    chances = h.model_scores(db, "clash_day", features, lambda f: float(ml.clash_day_rule(pd.DataFrame([f]))[0]))
    forecast = [
        {
            "date": d.isoformat(),
            "clashProbability": round(c, 3),
            "deadlines": int(f["due_count"]),
            "band": "critical" if c >= 0.75 else "high" if c >= 0.5 else "medium" if c >= 0.25 else "low",
        }
        for d, f, c in zip(days, features, chances, strict=True)
    ]
    high = [x for x in forecast if x["band"] in ("high", "critical")]
    return {
        "clashForecast": forecast,
        "highRiskDays": high,
        "summary": f"{len(high)} day(s) in the next two weeks are likely to overload the cohort."
        if high
        else "No high-risk clash days in the next two weeks.",
    }


def _predict_head(db: Session, p: Principal) -> dict[str, Any]:
    """End-of-term average per course in the department."""
    p.require("analytics.read")
    rows = department_performance(db, p)
    sections = {
        s.course.code: s
        for s in db.scalars(
            select(Section)
            .where(Section.id.in_(h.scoped_sections(db, p, "analytics.read")))
            .options(selectinload(Section.course))
        )
    }
    features = [
        {
            "prior_avg": r["avgScore"] or 70.0,
            "late_rate": 0.0,
            "missing_rate": 1 - r["completion"] / 100,
            "weekly_hours": 9.0,
            "attendance": 85.0,
            "class_size": float(len(h.section_students(db, sections[r["code"]].id))),
        }
        for r in rows
    ]
    predicted = h.model_scores(db, "course_performance", features, lambda f: f["prior_avg"])
    out = sorted(
        (
            {
                "courseCode": r["code"],
                "courseName": r["name"],
                "predictedAverage": round(v, 1),
                "currentAverage": round(f["prior_avg"], 1),
                "predictedCompletion": round(r["completion"]),
                "predictedAtRiskShare": round(r["atRisk"] / max(1, f["class_size"]), 3),
            }
            for r, f, v in zip(rows, features, predicted, strict=True)
        ),
        key=lambda c: c["predictedAverage"],
    )
    low = out[0] if out else None
    return {
        "courseForecasts": out,
        "summary": f"{low['courseCode']} is forecast lowest at {low['predictedAverage']}% "
        f"(now {low['currentAverage']}%)."
        if low
        else "No courses in scope.",
    }


def _predict_advisor(db: Session, p: Principal) -> dict[str, Any]:
    rows = [
        {
            "id": r["id"],
            "name": r["name"],
            "successProbability": r["successProbability"],
            "priorityScore": round(min(1.0, r["priorityScore"] / 100), 2),
            "riskLevel": r["riskLevel"],
            "reasons": r["reasons"],
        }
        for r in advisees(db, p)
    ]
    urgent = [r for r in rows if r["priorityScore"] >= 0.5]
    return {
        "interventionList": rows,
        "avgSuccessProbability": round(sum(r["successProbability"] for r in rows) / len(rows), 2) if rows else None,
        "summary": f"{len(urgent)} advisee(s) to contact first." if urgent else "No advisee needs urgent contact.",
    }


def _predict_parent(db: Session, p: Principal) -> dict[str, Any]:
    p.require("guardian.read_linked")
    student_id = db.scalar(
        select(GuardianLink.student_id).where(GuardianLink.guardian_id == p.id, GuardianLink.status == "active")
    )
    student = db.get(User, student_id) if student_id else None
    if student is None or "workload_level" not in (guardian_fields(db, p, student.id) or set()):
        return {
            "stressIndex": None,
            "band": "low",
            "drivers": {},
            "summary": "The student hasn't shared their workload level.",
        }
    features = h.week_pressure_features(db, student, week_start(utcnow().astimezone(zone(student.timezone)).date()))
    index = round(h.model_scores(db, "week_pressure", [features], h.week_pressure_rule)[0] * 100)
    return {
        "stressIndex": index,
        "band": "high" if index >= 66 else "medium" if index >= 40 else "low",
        "drivers": {
            "weeklyLoad": round(features["scheduled_hours"], 1),
            "overdue": 0,
            "upcomingExams": int(features["exams"]),
            "deadlines": int(features["deadlines"]),
        },
        "summary": "A heavy week: check in about planning." if index >= 66 else "A manageable week.",
    }


def _predict_registrar(db: Session, p: Principal) -> dict[str, Any]:
    p.require("exam.read")
    tz = zone(institution_timezone(db, p.institution_id))
    today = utcnow().astimezone(tz).date()
    calendar = h.exam_calendar(db, p.institution_id, tz, today - timedelta(days=7), today + timedelta(days=75))
    term = current_term(db, p.institution_id)
    upcoming = sorted((e for e in calendar if e["day"] >= today), key=lambda e: e["day"])[:12]
    risks = h.model_scores(
        db,
        "exam_slot",
        [h.exam_slot_features(e, calendar, term.end_date if term else None) for e in upcoming],
        lambda f: float(ml.exam_slot_rule(pd.DataFrame([f]))[0]),
    )
    codes = (
        dict(
            db.execute(
                select(Section.id, Course.code)
                .join(Course, Course.id == Section.course_id)
                .where(Section.id.in_({e["a"].section_id for e in upcoming}))
            )
            .tuples()
            .all()
        )
        if upcoming
        else {}
    )
    out = sorted(
        (
            {
                "examId": str(e["a"].id),
                "courseCode": codes.get(e["a"].section_id, ""),
                "date": e["day"].isoformat(),
                "startTime": f"{e['starts'].astimezone(tz):%H:%M}" if e["starts"] else "",
                "conflictRisk": round(r, 3),
                "sameDayExams": sum(
                    1
                    for o in calendar
                    if o["day"] == e["day"] and o["a"].id != e["a"].id and o["students"] & e["students"]
                ),
            }
            for e, r in zip(upcoming, risks, strict=True)
        ),
        key=lambda s: -s["conflictRisk"],
    )
    risky = [s for s in out if s["conflictRisk"] >= 0.5]
    return {
        "slotRisks": out,
        "summary": f"{len(risky)} exam(s) likely to clash for shared students."
        if risky
        else "No exam looks likely to clash.",
    }


def _predict_admin(db: Session, p: Principal) -> dict[str, Any]:
    """Support tickets per day for the next week (recursive one-step forecast) and today's anomaly score."""
    p.require("user.manage")
    tz = zone(p.user.timezone)
    today = utcnow().astimezone(tz).date()
    counts: dict[date, float] = defaultdict(float)
    for (created,) in db.execute(
        select(SupportTicket.created_at).where(
            SupportTicket.institution_id == p.institution_id,
            SupportTicket.created_at >= h.local_midnight(today - timedelta(days=14), tz),
        )
    ):
        counts[created.astimezone(tz).date()] += 1
    history = {today - timedelta(days=k): counts[today - timedelta(days=k)] for k in range(1, 15)}
    active = float(
        db.scalar(
            select(func.count()).where(
                User.institution_id == p.institution_id, User.last_active_at >= utcnow() - timedelta(days=1)
            )
        )
        or 0
    )
    sections = list(
        db.scalars(
            select(Section.id)
            .join(Course, Course.id == Section.course_id)
            .where(Course.institution_id == p.institution_id)
        )
    )
    upcoming = (
        [
            a.due_at.astimezone(tz).date()
            for a, _ in h.deadlines_in(
                db, sections, h.local_midnight(today, tz), h.local_midnight(today + timedelta(days=9), tz)
            )
        ]
        if sections
        else []
    )
    first = min(history)
    forecast: list[dict[str, Any]] = []
    for k in range(7):
        d = today + timedelta(days=k)
        features = {
            "day_index": float((d - first).days + 700),
            "deadlines_next_2d": float(sum(d <= x <= d + timedelta(days=1) for x in upcoming)),
            "exam_week": 0.0,
            "active_users": active,
            "lag_1": history.get(d - timedelta(days=1), 0.0),
            "lag_7": history.get(d - timedelta(days=7), 0.0),
            "weekday": ml.WEEKDAYS[d.weekday()],
        }
        history[d] = h.model_scores(db, "ticket_load", [features], lambda f: f["lag_7"])[0]
        forecast.append({"date": d.isoformat(), "predictedTickets": round(history[d], 1)})
    past = [history[today - timedelta(days=k)] for k in range(1, 15)]
    spread = statistics.pstdev(past) or 1.0
    z = round((counts[today] - statistics.fmean(past)) / spread, 2)
    total = round(sum(x["predictedTickets"] for x in forecast))
    return {
        "ticketForecast": forecast,
        "weeklyTotal": total,
        "anomalyZScore": z,
        "anomaly": abs(z) >= 2,
        "summary": f"About {total} tickets expected this week.",
    }


def _predict_support(db: Session, p: Principal) -> dict[str, Any]:
    p.require("support.read")
    open_tickets = list(
        db.scalars(
            select(SupportTicket)
            .where(SupportTicket.institution_id == p.institution_id, SupportTicket.status.in_(OPEN_TICKET_STATES))
            .limit(40)
        )
    )
    history = (
        dict(
            db.execute(
                select(SupportTicket.requester_id, func.count())
                .where(SupportTicket.requester_id.in_({t.requester_id for t in open_tickets}))
                .group_by(SupportTicket.requester_id)
            )
            .tuples()
            .all()
        )
        if open_tickets
        else {}
    )
    features = [
        {
            "words": float(len((t.description or "").split())),
            "attachments": 0.0,
            "prior_tickets": float(history.get(t.requester_id, 1) - 1),
            "open_queue": float(len(open_tickets)),
            "hour_created": float(t.created_at.hour),
            "category": t.category if t.category in ml.TRIAGE_CATEGORIES else "other",
            "priority": t.priority if t.priority in ml.TRIAGE_PRIORITIES else "normal",
        }
        for t in open_tickets
    ]
    base = {"account": 4, "access": 6, "extension_dispute": 30, "deadline": 18, "technical": 14, "other": 10}
    hours = h.model_scores(db, "resolution_time", features, lambda f: base.get(f["category"], 10))
    rows = []
    for t, hrs in zip(open_tickets, hours, strict=True):
        suggestion = h.triage_suggestion(db, t.subject, t.description)
        rows.append(
            {
                "ticketId": str(t.id),
                "subject": t.subject,
                "predictedResolutionHours": round(hrs, 1),
                "escalationProbability": {"urgent": 0.85, "high": 0.6, "normal": 0.3, "low": 0.1}.get(
                    suggestion["priority"] or t.priority, 0.3
                ),
                "suggestedPriority": suggestion["priority"],
                "suggestedCategory": suggestion["category"],
            }
        )
    rows.sort(key=lambda r: -r["escalationProbability"])
    return {
        "triage": rows,
        "summary": f"{len(rows)} open tickets; the slowest is expected to take ~{max(hours):.0f} h."
        if rows
        else "The queue is empty.",
    }


ROLE_PREDICTORS = {
    "student": _predict_student,
    "instructor": _predict_grader,
    "teaching_assistant": _predict_grader,
    "coordinator": _predict_coordinator,
    "department_head": _predict_head,
    "advisor": _predict_advisor,
    "parent": _predict_parent,
    "registrar": _predict_registrar,
    "admin": _predict_admin,
    "support": _predict_support,
}


def role_predictions(db: Session, p: Principal, role: str) -> dict[str, Any]:
    """A role's prediction card: the active model when one is validated and activated, otherwise its rules."""
    role = "admin" if role == "superadmin" else role
    if role not in ROLE_PREDICTORS:
        raise NotFound()
    held = p.role_keys | ({"admin"} if "superadmin" in p.role_keys else set())
    if role not in held and not p.has("ml.read"):
        raise PermissionDenied("This prediction belongs to a role you don't hold.")
    predictions = ROLE_PREDICTORS[role](db, p)
    model = _provenance(db, ROLE_MODEL_TASK[role])
    predictions["disclaimer"] = ML_DISCLAIMER if model["method"] == "ml" else RULE_DISCLAIMER
    return {"role": role, "generatedAt": iso(utcnow()), "model": model, "predictions": predictions}


def ml_models(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Every model: what it predicts, its active version (if any) and the latest candidate's gate results."""
    p.require("ml.read")
    latest = {v.task: v for v in db.scalars(select(ModelVersion).order_by(ModelVersion.task, ModelVersion.version))}
    out = []
    for task in ml.TRAINERS:
        model, newest, role = _provenance(db, task), latest.get(task), ml.ROLE_TASKS[task]
        out.append(
            {
                "role": role,
                "model": MODEL_TITLES[task],
                "task": task,
                "algorithm": model["algorithm"],
                "features": model["features"],
                "metrics": model["metrics"],
                "trainedAt": model["trainedAt"],
                "status": "active" if model["method"] == "ml" else "no active model",
                "activeVersion": model["version"],
                "latestVersion": newest.version if newest else None,
                "latestStatus": newest.status if newest else None,
                "gateFailures": list((newest.metrics or {}).get("gate_failures", [])) if newest else [],
                "dataLabel": model["dataLabel"],
                "endpoint": f"/api/v1/app/ml/{role}",
            }
        )
    return out


def request_retraining(db: Session, p: Principal) -> dict[str, Any]:
    """Queue a training run for every model (the worker trains; results arrive as candidate versions)."""
    p.require("ml.manage")
    now = utcnow()
    jobs = []
    for task in ml.TRAINERS:
        run = JobRun(
            job_name="train_model",
            run_key=f"{task}:{now:%Y%m%dT%H%M%S}",
            status="queued",
            started_at=now,
            detail={"task": task, "actor_id": str(p.id)},
        )
        db.add(run)
        db.flush()
        jobs.append({"task": task, "jobId": str(run.id), "status": "queued"})
    h.audit(db, p, "ml.training_requested", "config", "Model retraining requested", meta={"tasks": list(ml.TRAINERS)})
    return {"ok": True, "requestedAt": iso(now), "jobs": jobs}


def activate_models(db: Session, tasks: list[str] | None = None, actor_id: uuid.UUID | None = None) -> dict[str, int]:
    """Operator command (python -m app.seed activate-models): activate the newest candidate of each task that
    passed its gates and whose artifact still verifies. The previous active version is retired. Tasks without
    such a candidate are left alone, so their cards keep the rule fallback. Returns {task: activated version}."""
    out: dict[str, int] = {}
    for task in tasks or list(ml.TRAINERS):
        candidate = db.scalar(
            select(ModelVersion)
            .where(ModelVersion.task == task, ModelVersion.status == "candidate")
            .order_by(ModelVersion.version.desc())
            .limit(1)
        )
        if candidate is None or not (candidate.metrics or {}).get("gate_passed"):
            continue
        try:
            ml.load(candidate.artifact_path, candidate.artifact_sha256)
        except (ml.ArtifactIntegrityError, OSError):  # a missing or tampered artifact is never activated
            continue
        db.execute(
            update(ModelVersion)
            .where(ModelVersion.task == task, ModelVersion.status == "active")
            .values(status="retired")
        )
        db.flush()
        candidate.status, candidate.activated_at, candidate.activated_by = "active", utcnow(), actor_id
        out[task] = candidate.version
    db.flush()
    return out


def train_model(
    db: Session, task: str, actor_id: uuid.UUID | None, rows: int = 3000, seed: int = 7, fast: bool = False
) -> ModelVersion:
    """Train a candidate version on synthetic data (worker job). Activation is a separate, gated decision."""
    result = ml.TRAINERS[task](ml.SYNTHETIC_FRAMES[task](rows, seed), seed=seed, fast=fast)
    if task == "triage":
        importances: dict[str, float] = {}
        result.metrics["top_terms"] = {k: ml.top_terms(est) for k, est in result.estimator.items()}
    else:
        importances = ml.global_importance(result.estimator, result.X_test, result.y_test, ml.SCORING[task], seed)
    version = (db.scalar(select(func.max(ModelVersion.version)).where(ModelVersion.task == task)) or 0) + 1
    artifact = {
        "task": task,
        "estimator": result.estimator,
        "features": result.feature_names,
        "numeric": result.numeric,
        "categorical": result.categorical,
        "baseline_values": ml.baselines(result.X_train, result.numeric, result.categorical),
    }
    path, digest = ml.save(task, version, artifact)
    failures = ml.gate_failures(task, result.metrics)
    model = ModelVersion(
        task=task,
        version=version,
        algorithm=result.algorithm,
        params=result.params,
        metrics={**result.metrics, "gate_failures": failures, "gate_passed": not failures},
        cv=result.cv,
        feature_names=result.feature_names,
        importances=importances,
        baseline=ml.baseline(result.X_train, result.numeric),
        training_rows=result.train_rows,
        test_rows=result.test_rows,
        data_label=ml.DATA_LABEL,
        artifact_path=path,
        artifact_sha256=digest,
        status="candidate",
        trained_by=actor_id,
        notes=f"seed={seed} rows={rows} fast={fast}",
    )
    db.add(model)
    db.flush()
    return model


def model_chat_info(db: Session, p: Principal, role: str) -> dict[str, Any]:
    card = role_predictions(db, p, role)
    return {
        "role": card["role"],
        "model": card["model"]["name"],
        "suggestions": h.chat_suggestions(role, card),
        "engine": providers.chat_engine_status(),
        "disclaimer": card["predictions"].get("disclaimer"),
    }


def ask_model(db: Session, p: Principal, role: str, messages: list[dict[str, str]]) -> dict[str, Any]:
    """Answer the last question from the caller's own prediction card: the local model first, rules as fallback."""
    enforce("model-chat", str(p.id), get_settings().chat_per_minute, 60)
    card = role_predictions(db, p, role)
    source, reason, engine_model = "rules", None, None
    try:
        text = providers.chat(h.chat_system_prompt(card["role"], card), messages[-h.CHAT_HISTORY :])
        source = "open_source_model"
        engine_model = "test" if providers.chat_engine_override else get_settings().chat_model
    except providers.EngineUnavailable as exc:
        reason = str(exc) or "unavailable"
        text = h.rule_answer(card["role"], card, messages[-1]["content"])
    return {
        "answer": text[: h.CHAT_MAX_ANSWER],
        "source": source,
        "engineModel": engine_model,
        "fallbackReason": reason,
        "model": card["model"]["name"],
        "disclaimer": card["predictions"].get("disclaimer"),
    }
