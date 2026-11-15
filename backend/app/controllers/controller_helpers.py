"""Supporting business logic shared by the controllers: audit records, sign-in throttling, sessions and second
factors, OAuth state, notifications and their delivery, institution settings and guardian links.

Sections follow the feature registry. Functions here flush but never commit; the one exception is
`commit_then_raise`, used where failure bookkeeping must survive the error response.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import logging
import math
import re
import secrets
import uuid
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, NoReturn
from urllib.parse import urlsplit

import numpy as np
import pandas as pd
from pydantic import BaseModel, ValidationError
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.config import get_settings
from app.constants import (
    AUDIT_CATEGORIES,
    GUARDIAN_FIELD_CATALOG,
    LOCKED_TEMPLATE_KINDS,
    MANDATORY_NOTIFICATION_KINDS,
    OAUTH_STATE_MINUTES,
    RECOVERY_CODE_ALPHABET,
    RECOVERY_CODE_COUNT,
    REPORT_MAX_ROWS,
    SETTINGS_REGISTRY,
    TEMPLATE_FIELDS,
    TEMPLATE_MAX_LEN,
    TEMPLATES,
    TERMINAL_DELIVERY_STATES,
    TRIAGE_RULES,
    URGENT_WORDS,
    WEBAUTHN_CHALLENGE_MINUTES,
    WEEKDAYS,
)
from app.controllers import ml, providers
from app.controllers.formatting import (
    deadlines_clash,
    initials_of,
    is_major,
    iso,
    late_policy_text,
    letter_grade,
    normalize_email,
    priority_of,
    template_placeholders,
)
from app.controllers.permissions import (
    ROLE_LABELS,
    ROLE_PRECEDENCE,
    SYSTEM_ROLES,
    Principal,
    can_read_section,
    can_view_assessment,
    ensure_no_escalation,
    readable_section_ids_stmt,
    section_ctx,
    section_ids_stmt,
)
from app.controllers.queries import (
    confirmed_factors,
    current_term,
    get_setting,
    institution_timezone,
    join_section_course,
    linked_student,
    load_users,
    role_keys_by_user,
    student_work_items,
    students_in_sections,
)
from app.controllers.workload_math import WorkItem, daily_hours, level_for, parse_hhmm, week_start
from app.database import new_session
from app.exceptions import AppError, Conflict, NotFound, PermissionDenied, TooManyRequests, ValidationFailed
from app.models.models import (
    AdvisorAssignment,
    Assessment,
    AttendanceRecord,
    AuditEvent,
    AuthSession,
    Course,
    CourseLesson,
    CourseModule,
    DueDateOverride,
    EffortLog,
    EmailVerificationToken,
    Enrollment,
    ExamSession,
    Grade,
    GuardianInvite,
    GuardianLink,
    Holiday,
    InstitutionSetting,
    InstructorAssignment,
    JobRun,
    LatePolicy,
    LessonProgress,
    LoginThrottle,
    MfaFactor,
    ModelVersion,
    Notification,
    NotificationDelivery,
    OtpChallenge,
    RecoveryCode,
    RefreshToken,
    Role,
    RoleCapability,
    Section,
    StoredFile,
    StudyBlock,
    Submission,
    TAAssignment,
    TimeEntry,
    User,
    UserPreferences,
    UserRole,
    WebauthnChallenge,
)
from app.security import (
    constant_time_equals,
    create_jwt,
    decode_jwt,
    decrypt,
    new_numeric_code,
    new_token,
    token_digest,
    totp_matching_step,
)
from app.utils import redact, request_id_ctx, utcnow, zone

log = logging.getLogger("app.controllers")
NO_USER = uuid.UUID(int=0)  # JWT subject for tokens issued before anyone is signed in

# ============================================================
# COMMON HELPERS
# ============================================================


def commit_then_raise(db: Session, exc: Exception) -> NoReturn:
    """Persist failure bookkeeping (throttle counters, failed-attempt audit) before answering with `exc`."""
    db.commit()
    raise exc


def record(
    db: Session,
    action: str,
    *,
    category: str,
    actor_id: uuid.UUID | None = None,
    institution_id: uuid.UUID | None = None,
    target_type: str | None = None,
    target_id: Any = None,
    ip: str | None = None,
    summary: str = "",
    meta: dict[str, Any] | None = None,
) -> AuditEvent:
    """Append an audit event (metadata is redacted before insert)."""
    if category not in AUDIT_CATEGORIES:
        raise ValueError(f"unknown audit category {category!r}")
    event = AuditEvent(
        action=action,
        category=category,
        actor_id=actor_id,
        institution_id=institution_id,
        target_type=target_type,
        target_id=str(target_id) if target_id is not None else None,
        ip=ip,
        request_id=request_id_ctx.get(),
        summary=summary[:300],
        meta=redact(meta or {}),
    )
    db.add(event)
    return event


def audit(db: Session, p: Principal, action: str, category: str, summary: str, **kwargs: Any) -> AuditEvent:
    """`record` for an action taken by the signed-in principal."""
    return record(
        db,
        action,
        category=category,
        actor_id=p.id,
        institution_id=p.institution_id,
        ip=p.ip,
        summary=summary,
        **kwargs,
    )


def run_once(job_name: str, run_key: str, body: Callable[[Session], Any]) -> dict[str, Any]:
    """Run a background job body at most once per (job, period) using the job_runs ledger. A failed run
    is retried on the next tick; a running or finished one is skipped."""
    with new_session() as db:
        run = db.scalar(select(JobRun).where(JobRun.job_name == job_name, JobRun.run_key == run_key))
        if run is not None and run.status in ("succeeded", "running"):
            return {"skipped": True, "status": run.status}
        if run is None:
            run = JobRun(job_name=job_name, run_key=run_key, status="running", started_at=utcnow())
            try:
                with db.begin_nested():
                    db.add(run)
            except IntegrityError:
                return {"skipped": True, "status": "concurrent"}
        else:
            run.status, run.started_at, run.error = "running", utcnow(), None
        db.commit()
        try:
            result = body(db)
            run.status, run.finished_at, run.detail = "succeeded", utcnow(), {"result": result}
            db.commit()
            return {"skipped": False, "result": result}
        except Exception as exc:
            db.rollback()
            run.status, run.finished_at, run.error = "failed", utcnow(), type(exc).__name__
            db.commit()
            log.exception("job_failed", extra={"job": job_name, "run_key": run_key})
            raise


# ============================================================
# FEATURE 01: USER AUTHENTICATION - HELPERS
# ============================================================


@dataclass
class TokenPair:
    access_token: str
    refresh_token: str
    session_id: uuid.UUID
    expires_in: int


@dataclass
class LoginOutcome:
    """What a sign-in step produced: tokens, a second-factor step, or (SSO only) a sign-up step."""

    tokens: TokenPair | None = None
    mfa_token: str | None = None
    mfa_methods: list[str] | None = None
    enrollment_required: bool = False
    signup_token: str | None = None
    signup_email: str | None = None
    signup_name: str | None = None


def invalid_credentials() -> AppError:
    return AppError(
        "Email or password is incorrect. Check them and try again.", code="INVALID_CREDENTIALS", status_code=401
    )


def invalid_code() -> AppError:
    message = "That code didn't work. Check it and try again, or use a recovery code."
    return AppError(message, code="INVALID_MFA_CODE", status_code=401)


ThrottleKeys = list[tuple[str, int]]  # (key, lockout threshold)


def login_throttle_keys(email: str, ip: str | None) -> ThrottleKeys:
    threshold = get_settings().login_lockout_threshold
    keys = [("email:" + token_digest(normalize_email(email))[:60], threshold)]
    if ip:
        keys.append(("ip:" + ip[:60], threshold * 5))  # campus NAT tolerates many more failures per IP
    return keys


def check_throttle(db: Session, keys: ThrottleKeys, now: datetime) -> None:
    for key, _ in keys:
        row = db.get(LoginThrottle, key)
        if row is None:
            continue
        blocked_until = max((t for t in (row.locked_until, row.next_allowed_at) if t is not None), default=None)
        if blocked_until and blocked_until > now:
            wait = int((blocked_until - now).total_seconds()) + 1
            locked = row.locked_until is not None and row.locked_until > now
            pause = f"{max(1, wait // 60)} minutes" if locked else f"{wait} seconds"
            raise TooManyRequests(
                f"Too many sign-in attempts. Wait {pause} and try again, or reset your password.",
                code="ACCOUNT_TEMPORARILY_LOCKED" if locked else "SLOW_DOWN",
                headers={"Retry-After": str(wait)},
            )


def register_failure(db: Session, keys: ThrottleKeys, now: datetime) -> None:
    """Progressive delay after the free attempts, lockout at the threshold; old failures are forgotten."""
    s = get_settings()
    for key, threshold in keys:
        row = db.get(LoginThrottle, key)
        if row is None:
            row = LoginThrottle(key=key, failures=0)
            db.add(row)
        if row.last_failure_at and now - row.last_failure_at > timedelta(minutes=s.login_lockout_minutes):
            row.failures = 0
        row.failures += 1
        row.last_failure_at = now
        over = row.failures - s.login_free_attempts
        if over > 0:
            row.next_allowed_at = now + timedelta(seconds=min(2 ** (over - 1), s.login_max_delay_seconds))
        if row.failures >= threshold:
            row.locked_until = now + timedelta(minutes=s.login_lockout_minutes)
    db.flush()


def clear_throttle(db: Session, keys: ThrottleKeys) -> None:
    """Only the account key resets on success; the IP counter keeps decaying."""
    db.execute(delete(LoginThrottle).where(LoginThrottle.key == keys[0][0]))


def _access_token(user: User, session: AuthSession) -> str:
    minutes = get_settings().access_token_minutes
    return create_jwt(user.id, "access", timedelta(minutes=minutes), {"sid": str(session.id)})


def new_refresh_token(db: Session, session: AuthSession, now: datetime) -> tuple[str, RefreshToken]:
    raw = new_token(32)
    expires = min(session.expires_at, now + timedelta(days=get_settings().refresh_token_days))
    row = RefreshToken(session_id=session.id, token_hash=token_digest(raw), issued_at=now, expires_at=expires)
    db.add(row)
    db.flush()
    return raw, row


def token_pair(user: User, session: AuthSession, refresh: str) -> TokenPair:
    return TokenPair(_access_token(user, session), refresh, session.id, get_settings().access_token_minutes * 60)


def create_session(
    db: Session, user: User, *, method: str, mfa_verified: bool, ip: str | None, ua: str | None
) -> TokenPair:
    """One sign-in = one session = one refresh-token family."""
    now = utcnow()
    session = AuthSession(
        user_id=user.id,
        auth_method=method,
        mfa_verified=mfa_verified,
        ip=ip,
        user_agent=(ua or "")[:200],
        last_seen_at=now,
        expires_at=now + timedelta(days=get_settings().refresh_token_days),
    )
    db.add(session)
    db.flush()
    raw, _ = new_refresh_token(db, session, now)
    user.last_login_at = now
    record(
        db,
        "auth.login_succeeded",
        category="security",
        actor_id=user.id,
        institution_id=user.institution_id,
        target_type="session",
        target_id=session.id,
        ip=ip,
        summary=f"Signed in ({method}{', 2FA' if mfa_verified else ''})",
    )
    return token_pair(user, session, raw)


def revoke_session(session: AuthSession, reason: str) -> None:
    if session.revoked_at is None:
        session.revoked_at, session.revoked_reason = utcnow(), reason


def revoke_all_sessions(db: Session, user_id: uuid.UUID, reason: str, except_id: uuid.UUID | None = None) -> int:
    stmt = (
        update(AuthSession)
        .where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
        .values(revoked_at=utcnow(), revoked_reason=reason)
    )
    if except_id is not None:
        stmt = stmt.where(AuthSession.id != except_id)
    return db.execute(stmt).rowcount or 0  # type: ignore[attr-defined]


def mfa_methods(db: Session, user: User) -> list[str]:
    kinds = {f.kind for f in confirmed_factors(db, user.id)}
    if not kinds:
        return []
    methods = ["totp"] if "totp" in kinds else []
    if get_settings().mfa_email_otp_enabled:
        methods.append("email")
    return [*methods, "recovery_code"]


def mfa_step(user: User, enrollment: bool) -> str:
    """Short-lived token that carries a half-finished sign-in to the second-factor step."""
    minutes = get_settings().mfa_token_minutes
    return create_jwt(
        user.id, "mfa_enroll" if enrollment else "mfa", timedelta(minutes=minutes * (2 if enrollment else 1))
    )


def verify_totp(factor: MfaFactor, code: str, now: datetime) -> bool:
    """A valid code for the current +/- 1 step that hasn't been used before (replay protection)."""
    secret = decrypt(factor.secret_encrypted or "")
    step = totp_matching_step(secret, code, now) if secret else None
    if step is None or (factor.last_used_step is not None and step <= factor.last_used_step):
        return False
    factor.last_used_step = step
    return True


def verify_recovery_code(db: Session, user_id: uuid.UUID, code: str, now: datetime) -> bool:
    row = db.scalar(
        select(RecoveryCode).where(
            RecoveryCode.user_id == user_id,
            RecoveryCode.code_hash == token_digest(code),
            RecoveryCode.used_at.is_(None),
        )
    )
    if row is None:
        return False
    row.used_at = now
    return True


def verify_email_otp(db: Session, user_id: uuid.UUID, code: str, now: datetime) -> bool:
    """The latest unexpired emailed code; each challenge allows five tries."""
    challenge = db.scalar(
        select(OtpChallenge)
        .where(OtpChallenge.user_id == user_id, OtpChallenge.consumed_at.is_(None), OtpChallenge.expires_at > now)
        .order_by(OtpChallenge.created_at.desc())
    )
    if challenge is None or challenge.attempts >= 5:
        return False
    challenge.attempts += 1
    if constant_time_equals(challenge.code_hash, token_digest(f"{challenge.id}:{code}")):
        challenge.consumed_at = now
        return True
    return False


def new_recovery_codes(db: Session, user_id: uuid.UUID) -> list[str]:
    """Replace the user's recovery codes; the plaintext is returned once and never stored."""
    db.execute(delete(RecoveryCode).where(RecoveryCode.user_id == user_id))
    codes = []
    for _ in range(RECOVERY_CODE_COUNT):
        raw = "".join(secrets.choice(RECOVERY_CODE_ALPHABET) for _ in range(10))
        codes.append(f"{raw[:5]}-{raw[5:]}")
        db.add(RecoveryCode(user_id=user_id, code_hash=token_digest(raw)))
    return codes


def email_verify_code_digest(token_id: uuid.UUID, code: str) -> str:
    return token_digest(f"verifycode:{token_id}:{code}")


def issue_email_verification(db: Session, user: User) -> None:
    """Send a single-use link and a 6-digit code (hashed, expiring); older unused ones stop working."""
    s = get_settings()
    now = utcnow()
    db.execute(
        update(EmailVerificationToken)
        .where(EmailVerificationToken.user_id == user.id, EmailVerificationToken.used_at.is_(None))
        .values(used_at=now)
    )
    raw = new_token(32)
    token = EmailVerificationToken(
        user_id=user.id,
        email=user.email,
        token_hash=token_digest(raw),
        expires_at=now + timedelta(hours=s.email_verification_hours),
    )
    db.add(token)
    db.flush()
    code = new_numeric_code()
    token.code_hash = email_verify_code_digest(token.id, code)
    link = f"{s.public_app_url}/verify-email#token={raw}"  # fragment: never sent in Referer or logs
    ctx = {"link": link, "code": code, "hours": s.email_verification_hours, "app": s.app_name}
    send_transactional_email(db, user, "email_verification", ctx, key=f"verify:{token.id}")


def public_email_request(db: Session, prefix: str, email: str, now: datetime) -> tuple[bool, User | None]:
    """Throttle a public "email me" request per address (every request counts) and find the account.
    Callers answer identically whether or not the account exists."""
    keys = [(prefix + token_digest(normalize_email(email))[:58], 5)]
    try:
        check_throttle(db, keys, now)
    except TooManyRequests:
        return False, None
    register_failure(db, keys, now)
    return True, db.scalar(select(User).where(User.email == normalize_email(email)))


def oauth_state(use: str, provider: str, user_id: uuid.UUID | None = None) -> tuple[str, str, str]:
    """Start of an OAuth redirect: (signed state, nonce, browser binder). Only the binder's digest is inside the
    state, so a state value is useless in any browser other than the one that started (login-CSRF protection)."""
    nonce, binder = new_token(16), new_token(24)
    claims = {"use": use, "prv": provider, "nonce": nonce, "bh": token_digest("oauth:" + binder)}
    state = create_jwt(user_id or NO_USER, "oauth_state", timedelta(minutes=OAUTH_STATE_MINUTES), claims)
    return state, nonce, binder


def check_oauth_state(
    state: str | None, binder: str | None, use: str, provider: str, user_id: uuid.UUID | None = None
) -> str:
    """Validate a returned state against the browser's binder cookie; returns the nonce."""
    claims = decode_jwt(state or "", "oauth_state")
    valid = (
        claims is not None
        and binder is not None
        and claims.get("use") == use
        and claims.get("prv") == provider
        and claims.get("sub") == str(user_id or NO_USER)
        and constant_time_equals(str(claims.get("bh")), token_digest("oauth:" + binder))
    )
    if not valid or claims is None:
        message = "That sign-in attempt expired or didn't start in this browser. Start again."
        raise AppError(message, code="OAUTH_STATE_INVALID", status_code=400)
    return str(claims["nonce"])


def webauthn_relying_party() -> tuple[str, list[str]]:
    """(RP ID, accepted origins). The RP ID is the app's host unless configured; origins are scheme://host[:port]."""
    s = get_settings()
    rp_id = s.webauthn_rp_id or urlsplit(s.public_app_url).hostname or "localhost"

    def origin(url: str) -> str:
        parts = urlsplit(url)
        return f"{parts.scheme}://{parts.netloc}"

    return rp_id, sorted({origin(s.public_app_url), *(origin(o) for o in s.allowed_origins if o != "*")})


def new_webauthn_challenge(db: Session, purpose: str, user_id: uuid.UUID | None) -> WebauthnChallenge:
    challenge = WebauthnChallenge(
        user_id=user_id,
        purpose=purpose,
        challenge=secrets.token_bytes(32),
        expires_at=utcnow() + timedelta(minutes=WEBAUTHN_CHALLENGE_MINUTES),
    )
    db.add(challenge)
    db.flush()
    return challenge


def take_webauthn_challenge(
    db: Session, challenge_id: uuid.UUID, purpose: str, user_id: uuid.UUID | None
) -> WebauthnChallenge | None:
    """Consume a challenge exactly once (row lock). None when it is unknown, used, expired or someone else's."""
    row = db.scalar(select(WebauthnChallenge).where(WebauthnChallenge.id == challenge_id).with_for_update())
    if (
        row is None
        or row.used_at is not None
        or row.expires_at <= utcnow()
        or row.purpose != purpose
        or row.user_id != user_id
    ):
        return None
    row.used_at = utcnow()
    return row


def passkey_failed() -> AppError:
    return AppError(
        "That passkey couldn't be verified. Try again or sign in with your password.",
        code="PASSKEY_INVALID",
        status_code=401,
    )


# ============================================================
# FEATURE 02: ROLE-BASED ACCESS CONTROL - HELPERS
# ============================================================


def ensure_system_roles(db: Session) -> dict[str, Role]:
    """Create or refresh the built-in roles (institution_id NULL). Idempotent; used by the seed command."""
    roles = {r.key: r for r in db.scalars(select(Role).where(Role.institution_id.is_(None)))}
    for key, (name, scope, caps) in SYSTEM_ROLES.items():
        role = roles.get(key)
        if role is None:
            role = roles[key] = Role(key=key, name=name, is_system=True, default_scope=scope)
            db.add(role)
        role.capabilities = [RoleCapability(capability=c) for c in caps]
    db.flush()
    return roles


def get_role(db: Session, institution_id: uuid.UUID, key: str) -> Role:
    """An institution's custom role of that key, else the built-in one."""
    role = db.scalar(
        select(Role)
        .where(Role.key == key, (Role.institution_id == institution_id) | Role.institution_id.is_(None))
        .order_by(Role.institution_id.is_(None))
    )
    if role is None:
        raise NotFound(f"There's no role called '{key}'.")
    return role


def sync_teaching_assignment(db: Session, grant: UserRole, role_key: str, actor_id: uuid.UUID | None) -> None:
    """Keep instructor/TA assignment rows in step with section-scoped grants (who teaches vs what they may do)."""
    if grant.scope_type != "section" or grant.scope_id is None:
        return
    if role_key == "instructor":
        exists = db.scalar(
            select(InstructorAssignment.id).where(
                InstructorAssignment.section_id == grant.scope_id, InstructorAssignment.instructor_id == grant.user_id
            )
        )
        if exists is None:
            db.add(InstructorAssignment(section_id=grant.scope_id, instructor_id=grant.user_id, assigned_by=actor_id))
    elif role_key == "teaching_assistant":
        can_grade = grant.granted_capabilities is None or "submission.grade" in grant.granted_capabilities
        ta = db.scalar(
            select(TAAssignment).where(TAAssignment.section_id == grant.scope_id, TAAssignment.ta_id == grant.user_id)
        )
        if ta is None:
            db.add(
                TAAssignment(section_id=grant.scope_id, ta_id=grant.user_id, can_grade=can_grade, assigned_by=actor_id)
            )
        else:
            ta.can_grade = can_grade
    db.flush()


def drop_teaching_assignment(db: Session, user_id: uuid.UUID, role_key: str, section_id: uuid.UUID | None) -> None:
    if section_id is None:
        return
    if role_key == "instructor":
        db.execute(
            delete(InstructorAssignment).where(
                InstructorAssignment.section_id == section_id, InstructorAssignment.instructor_id == user_id
            )
        )
    elif role_key == "teaching_assistant":
        db.execute(delete(TAAssignment).where(TAAssignment.section_id == section_id, TAAssignment.ta_id == user_id))


def grant_role(
    db: Session,
    actor: Principal,
    user: User,
    role_key: str,
    scope_type: str,
    scope_id: uuid.UUID | None,
    granted: list[str] | None = None,
) -> UserRole:
    """Give `user` a role over a scope, with the escalation guard. Audited."""
    if user.institution_id != actor.institution_id:
        raise NotFound()
    if user.id == actor.id:
        raise PermissionDenied("You can't change your own access. Ask another administrator.")
    role = get_role(db, actor.institution_id, role_key)
    role_caps = {c.capability for c in role.capabilities}
    if granted is not None and not set(granted) <= role_caps:
        raise ValidationFailed("Granted capabilities must be a subset of the role's capabilities.")
    ensure_no_escalation(actor, set(granted) if granted is not None else role_caps, role.key)
    exists = db.scalar(
        select(UserRole.id).where(
            UserRole.user_id == user.id,
            UserRole.role_id == role.id,
            UserRole.scope_type == scope_type,
            UserRole.scope_id == scope_id,
        )
    )
    if exists:
        raise Conflict("This user already has that role for that scope.", code="GRANT_EXISTS")
    grant = UserRole(
        user_id=user.id,
        role_id=role.id,
        scope_type=scope_type,
        scope_id=scope_id,
        granted_capabilities=granted,
        created_by=actor.id,
    )
    db.add(grant)
    db.flush()
    sync_teaching_assignment(db, grant, role.key, actor.id)
    audit(
        db,
        actor,
        "access.role_granted",
        "access",
        f"Granted {role_key} ({scope_type})",
        target_type="user",
        target_id=user.id,
        meta={
            "role": role_key,
            "scope_type": scope_type,
            "scope_id": str(scope_id) if scope_id else None,
            "granted_capabilities": granted,
        },
    )
    return grant


def users_public(db: Session, users: list[User], principal: Principal | None = None) -> list[dict[str, Any]]:
    """The web UI's `User` / `UserRow` shape for many users, with batched role and term lookups."""
    keys_by_user = role_keys_by_user(db, [u.id for u in users])
    terms: dict[uuid.UUID, Any] = {}
    out = []
    for u in users:
        keys = sorted(principal.role_keys if principal and principal.id == u.id else keys_by_user.get(u.id, set()))
        role = next((k for k in ROLE_PRECEDENCE if k in keys), keys[0] if keys else "student")
        row: dict[str, Any] = {
            "id": str(u.id),
            "name": u.full_name,
            "email": u.email,
            "role": role,
            "roleName": ROLE_LABELS.get(role, role.replace("_", " ").title()),
            "roles": keys,
            "department": u.department or None,
            "avatarInitials": u.avatar_initials or initials_of(u.full_name),
            "title": u.title or ROLE_LABELS.get(role, ""),
            "status": u.status,
            "lastActive": iso(u.last_active_at or u.last_login_at),
            "created_at": iso(u.created_at),
            "timezone": u.timezone,
        }
        if "student" in keys:
            if u.institution_id not in terms:
                terms[u.institution_id] = current_term(db, u.institution_id)
            term = terms[u.institution_id]
            row["studentId"] = u.external_id
            if term is not None:
                row["semester"] = term.name
        elif u.external_id:
            row["employeeId"] = u.external_id
        if role == "parent":
            student = linked_student(db, u.id)
            row["linkedStudentId"] = (student.external_id or str(student.id)) if student else None
        out.append(row)
    return out


def revoke_grant(db: Session, actor: Principal, grant: UserRole) -> None:
    if grant.user_id == actor.id:
        raise PermissionDenied("You can't change your own access. Ask another administrator.")
    if grant.role.key in ("admin", "superadmin") and not actor.has("admin.manage"):
        raise PermissionDenied("Only a super administrator can remove administrator access.", code="ESCALATION_DENIED")
    audit(
        db,
        actor,
        "access.role_revoked",
        "access",
        f"Revoked {grant.role.key} ({grant.scope_type})",
        target_type="user",
        target_id=grant.user_id,
        meta={
            "role": grant.role.key,
            "scope_type": grant.scope_type,
            "scope_id": str(grant.scope_id) if grant.scope_id else None,
        },
    )
    drop_teaching_assignment(
        db, grant.user_id, grant.role.key, grant.scope_id if grant.scope_type == "section" else None
    )
    db.delete(grant)
    db.flush()


# ============================================================
# FEATURE 03: PROFILE AND NOTIFICATION PREFERENCES - HELPERS
# ============================================================


def preferences_for(db: Session, user_id: uuid.UUID) -> UserPreferences:
    """The user's preferences, created with defaults on first use."""
    pref = db.get(UserPreferences, user_id)
    if pref is None:
        pref = UserPreferences(user_id=user_id)
        db.add(pref)
        db.flush()
    return pref


# ============================================================
# FEATURE 08: LATE SUBMISSION POLICIES - FILE STORAGE HELPERS
# ============================================================


def save_upload(db: Session, owner_id: uuid.UUID, purpose: str, filename: str, data: bytes) -> StoredFile:
    """Validate (allowlisted extension, size, magic bytes) and store an upload."""
    s = get_settings()
    name = filename.replace("\\", "/").rsplit("/", 1)[-1][:255] or "upload"
    ext = ("." + name.rsplit(".", 1)[-1].lower()) if "." in name else ""
    if ext not in providers.ALLOWED_TYPES:
        message = "This file type isn't allowed. Upload PDF, Office, text, image or ZIP files."
        raise ValidationFailed(message, code="FILE_TYPE_NOT_ALLOWED")
    if not data:
        raise ValidationFailed("The file is empty.", code="FILE_EMPTY")
    if len(data) > s.max_upload_mb * 1024 * 1024:
        raise ValidationFailed(f"Files must be under {s.max_upload_mb} MB.", code="FILE_TOO_LARGE")
    magic = providers.MAGIC_BYTES.get(ext)
    if magic and not data.startswith(magic):
        raise ValidationFailed("The file content doesn't match its extension.", code="FILE_CONTENT_MISMATCH")
    stored = StoredFile(
        owner_id=owner_id,
        purpose=purpose,
        original_name=name,
        content_type=providers.ALLOWED_TYPES[ext],
        size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        storage_key=providers.store_bytes(data),
    )
    db.add(stored)
    db.flush()
    return stored


def read_upload(stored: StoredFile) -> bytes:
    try:
        return providers.load_bytes(stored.storage_key)
    except FileNotFoundError as exc:
        raise NotFound("The file is no longer available.") from exc


# ============================================================
# FEATURE 17: MULTI-CHANNEL REMINDERS - HELPERS
# ============================================================


class _BlankMissing(dict[str, Any]):
    def __missing__(self, key: str) -> str:
        return ""


def render_template(
    kind: str, ctx: dict[str, Any], overrides: dict[str, dict[str, str]] | None = None
) -> dict[str, str]:
    template = dict(TEMPLATES[kind])
    if overrides and kind not in LOCKED_TEMPLATE_KINDS:
        template.update({k: v for k, v in (overrides.get(kind) or {}).items() if k in TEMPLATE_FIELDS})
    values = _BlankMissing(ctx)
    return {k: v.format_map(values) for k, v in template.items()}


def template_overrides(db: Session, institution_id: uuid.UUID | None) -> dict[str, dict[str, str]]:
    return dict(get_setting(db, institution_id, "notifications.templates") or {}) if institution_id else {}


def quiet_hours_end(prefs: UserPreferences | None, tz_name: str, now: datetime) -> datetime | None:
    """When `now` is inside the user's quiet hours, the UTC instant they end; else None.
    Handles windows crossing midnight; the end is a local wall-clock time converted through UTC (DST-safe)."""
    if prefs is None:
        return None
    start, end = parse_hhmm(prefs.quiet_hours_start), parse_hhmm(prefs.quiet_hours_end)
    if start is None or end is None or start == end:
        return None
    tz = zone(tz_name)
    local = now.astimezone(tz)
    t = local.time()
    if start < end:
        inside, end_day = start <= t < end, local.date()
    else:
        inside = t >= start or t < end
        end_day = local.date() if t < end else local.date() + timedelta(days=1)
    if not inside:
        return None
    return datetime.combine(end_day, end, tzinfo=tz).astimezone(zone("UTC"))


def notify(
    db: Session,
    user: User,
    kind: str,
    ctx: dict[str, Any],
    *,
    data: dict[str, Any] | None = None,
    idempotency_key: str | None = None,
    now: datetime | None = None,
) -> Notification | None:
    """In-app notification plus an email delivery (queued, or deferred to the end of quiet hours).
    Returns None when the user opted out of this kind or the idempotency key was already used."""
    now = now or utcnow()
    if idempotency_key and db.scalar(select(Notification.id).where(Notification.idempotency_key == idempotency_key)):
        return None
    prefs = db.get(UserPreferences, user.id)
    if kind not in MANDATORY_NOTIFICATION_KINDS and prefs and prefs.events.get(kind) is False:
        return None
    text = render_template(kind, ctx, template_overrides(db, user.institution_id))
    note = Notification(
        user_id=user.id,
        kind=kind,
        title=text["title"][:200],
        body=text["body"],
        why=text["why"][:300],
        data=data or {},
        idempotency_key=idempotency_key,
    )
    try:
        with db.begin_nested():
            db.add(note)
    except IntegrityError:
        return None  # a concurrent request created the same notification
    channels = (prefs.channels if prefs else None) or {"email": True}
    if channels.get("email"):
        provider = providers.email_provider()
        keep_body = provider.simulated and get_settings().env != "production"
        delivery = NotificationDelivery(
            notification_id=note.id,
            user_id=user.id,
            channel="email",
            provider=provider.name,
            simulated=provider.simulated,
            to_address=user.email,
            subject=text["title"][:200],
            body=text["body"] if keep_body else None,
            idempotency_key=f"{idempotency_key or note.id}:email",
        )
        deferred_until = quiet_hours_end(prefs, user.timezone, now)
        delivery.status = "deferred" if deferred_until else "queued"
        delivery.next_attempt_at = deferred_until or now
        db.add(delivery)
    db.flush()
    return note


def notify_many(db: Session, users: list[User], kind: str, ctx: dict[str, Any], key: str, **kwargs: Any) -> int:
    """Notify each user once for the logical event `key`. Returns how many were created."""
    return sum(1 for u in users if notify(db, u, kind, ctx, idempotency_key=f"{key}:{u.id}", **kwargs))


def notify_guardians(db: Session, student: User, kind: str, ctx: dict[str, Any], field: str, key: str) -> int:
    """Tell linked guardians who may see `field` and asked for notifications."""
    if field not in set(get_setting(db, student.institution_id, "guardian.allowed_fields")):
        return 0
    links = db.scalars(
        select(GuardianLink).where(
            GuardianLink.student_id == student.id,
            GuardianLink.status == "active",
            GuardianLink.verified_at.is_not(None),
            GuardianLink.notify.is_(True),
        )
    ).all()
    guardian_ids = [link.guardian_id for link in links if field in link.permitted_fields]
    guardians = list(db.scalars(select(User).where(User.id.in_(guardian_ids)))) if guardian_ids else []
    return notify_many(db, guardians, kind, ctx, f"{key}:g")


def send_transactional_email(db: Session, user: User, kind: str, ctx: dict[str, Any], key: str) -> NotificationDelivery:
    """Security email (codes, links): bypasses preferences and quiet hours, is sent at once, and never gets an
    in-app copy. With a real provider the text isn't stored (it holds a secret)."""
    text = render_template(kind, ctx)
    provider = providers.email_provider()
    keep_body = provider.simulated and get_settings().env != "production"
    delivery = NotificationDelivery(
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
    db.add(delivery)
    db.flush()
    deliver(db, delivery, content=text["body"])
    return delivery


def deliver(db: Session, d: NotificationDelivery, now: datetime | None = None, content: str | None = None) -> None:
    """One delivery attempt with exponential backoff on transient failure. Terminal deliveries are never re-sent."""
    if d.status in TERMINAL_DELIVERY_STATES:
        return
    now = now or utcnow()
    text = content if content is not None else d.body
    if text is None and d.notification_id:
        note = db.get(Notification, d.notification_id)
        text = note.body if note else None
    if text is None:  # security emails keep no copy, so a retry has nothing to send
        d.status, d.next_attempt_at = "failed", None
        d.last_error = "Message text not retained for retry; ask the user to request a new code or link"
        return
    if d.channel != "email":
        d.status, d.last_error, d.next_attempt_at = "skipped", "No provider configured for this channel", None
        return
    user = db.get(User, d.user_id) if d.user_id else None
    institution_id = user.institution_id if user else None
    max_attempts = int(get_setting(db, institution_id, "notifications.retry_max_attempts")) if institution_id else 5
    base = int(get_setting(db, institution_id, "notifications.retry_base_seconds")) if institution_id else 60
    d.attempts += 1
    try:
        result = providers.email_provider().send(d.to_address, d.subject, text, d.idempotency_key)
    except providers.ProviderError as exc:
        d.last_error = str(exc)[:300]
        if d.attempts >= max_attempts:
            d.status, d.next_attempt_at = "failed", None
        else:
            d.status, d.next_attempt_at = "queued", now + timedelta(seconds=base * 2 ** (d.attempts - 1))
        return
    d.status, d.provider_message_id, d.provider, d.simulated = (
        result.status,
        result.provider_message_id,
        result.provider,
        result.simulated,
    )
    d.last_error, d.next_attempt_at = None, None


# ============================================================
# FEATURE 25: AUDIT LOGS AND SYSTEM CONFIGURATION - HELPERS
# ============================================================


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


def validate_template_overrides(value: dict[str, dict[str, str]]) -> dict[str, dict[str, str]]:
    """Each override names a known, unlocked kind, uses only title/body/why within length limits, and only the
    placeholders the built-in template provides."""
    out: dict[str, dict[str, str]] = {}
    for kind, fields in value.items():
        if kind not in TEMPLATES:
            raise ValidationFailed(f"There's no notification template called '{kind}'.", code="INVALID_TEMPLATE")
        if kind in LOCKED_TEMPLATE_KINDS:
            raise ValidationFailed("Security message templates can't be changed.", code="TEMPLATE_LOCKED")
        if set(fields) - set(TEMPLATE_FIELDS):
            raise ValidationFailed("Templates have only a title, body and reason (why).", code="INVALID_TEMPLATE")
        allowed = set().union(*(template_placeholders(TEMPLATES[kind][f]) for f in TEMPLATE_FIELDS))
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
    row = db.scalar(
        select(InstitutionSetting).where(
            InstitutionSetting.institution_id == p.institution_id, InstitutionSetting.key == key
        )
    )
    if row is None:
        row = InstitutionSetting(institution_id=p.institution_id, key=key, value=new)
        db.add(row)
    row.value, row.updated_by = new, p.id
    db.info.pop("settings_cache", None)
    db.flush()
    audit(
        db,
        p,
        "config.setting_changed",
        "config",
        f"Setting '{key}' changed",
        target_type="setting",
        target_id=key,
        meta={"before": old, "after": new},
    )
    return new


def reset_setting(db: Session, p: Principal, key: str) -> Any:
    """Back to the registry default. Returns the default."""
    if key not in SETTINGS_REGISTRY:
        raise NotFound(f"There's no setting called '{key}'.")
    old = get_setting(db, p.institution_id, key)
    db.execute(
        delete(InstitutionSetting).where(
            InstitutionSetting.institution_id == p.institution_id, InstitutionSetting.key == key
        )
    )
    db.info.pop("settings_cache", None)
    audit(
        db,
        p,
        "config.setting_reset",
        "config",
        f"Setting '{key}' reset to default",
        target_type="setting",
        target_id=key,
        meta={"before": old},
    )
    return SETTINGS_REGISTRY[key].default


# ============================================================
# FEATURE 31: SELF SIGN-UP - HELPERS
# ============================================================


def maybe_activate_guardian_link(db: Session, link: GuardianLink, institution_id: uuid.UUID) -> None:
    need_consent = get_setting(db, institution_id, "guardian.require_student_consent")
    if link.status == "pending" and link.verified_at and (link.student_consented_at or not need_consent):
        link.status = "active"


def link_from_invite(db: Session, guardian: User, invite: GuardianInvite, now: datetime) -> None:
    """Redeem a student's invite: the student consented by creating it."""
    invite.used_at, invite.used_by = now, guardian.id
    exists = db.scalar(
        select(GuardianLink.id).where(
            GuardianLink.guardian_id == guardian.id, GuardianLink.student_id == invite.student_id
        )
    )
    if exists is None:
        db.add(
            GuardianLink(
                guardian_id=guardian.id,
                student_id=invite.student_id,
                permitted_fields=list(invite.permitted_fields),
                notify=invite.notify,
                status="pending",
                student_consented_at=invite.created_at,
                invite_id=invite.id,
            )
        )
        db.flush()


def activate_invited_guardian_links(db: Session, user: User) -> int:
    """Once a guardian confirms their email, links from a student's code count as verified."""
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
        maybe_activate_guardian_link(db, link, user.institution_id)
        student = db.get(User, link.student_id)
        if student is not None and link.status == "active":
            notify(db, student, "guardian_linked", {"guardian": user.full_name}, idempotency_key=f"glink:{link.id}")
    return len(links)


# ============================================================
# FEATURE 04: COURSE AND SECTION MANAGEMENT - HELPERS
# ============================================================


def readable_sections(db: Session, p: Principal, cap: str = "course.read", active_only: bool = False) -> list[Section]:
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
        .where(Assessment.max_marks > 0, Assessment.section_id.in_(section_ids))
        .group_by(Assessment.section_id)
    )
    if student_id is not None:
        stmt = stmt.where(Submission.student_id == student_id)
    return {sid: (a, r, o) for sid, a, r, o in db.execute(stmt)}


def _attendance_rows(db: Session, section_ids: list[uuid.UUID], student_id: uuid.UUID | None) -> dict[uuid.UUID, float]:
    if not section_ids:
        return {}
    present = func.count().filter(AttendanceRecord.status.in_(("present", "late", "excused")))
    stmt = (
        select(AttendanceRecord.section_id, func.count(), present)
        .where(AttendanceRecord.section_id.in_(section_ids))
        .group_by(AttendanceRecord.section_id)
    )
    if student_id is not None:
        stmt = stmt.where(AttendanceRecord.student_id == student_id)
    return {sid: round(100.0 * ok / total, 1) for sid, total, ok in db.execute(stmt) if total}


def course_cards(db: Session, p: Principal, sections: list[Section], now: datetime) -> list[dict[str, Any]]:
    """The web UI's `Course` card for each section, seen by `p`: as the enrolled student (own progress, grade
    and attendance) or as staff (section averages). A fixed number of grouped queries for any number of cards."""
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
    staff_ids = [i for i in ids if i not in mine]
    instructors: dict[uuid.UUID, tuple[str, str]] = {}
    for sid, name, email in db.execute(
        select(InstructorAssignment.section_id, User.full_name, User.email)
        .join(User, User.id == InstructorAssignment.instructor_id)
        .where(InstructorAssignment.section_id.in_(ids))
        .order_by(InstructorAssignment.is_primary.asc())  # primary last, so it wins
    ):
        instructors[sid] = (name, email)
    assessments: dict[uuid.UUID, list[tuple[uuid.UUID, str, datetime]]] = defaultdict(list)
    for aid, sid, title, due in db.execute(
        select(Assessment.id, Assessment.section_id, Assessment.title, Assessment.due_at).where(
            Assessment.section_id.in_(ids), Assessment.state == "published", Assessment.canceled_at.is_(None)
        )
    ):
        assessments[sid].append((aid, title, due))
    all_assessment_ids = [a[0] for rows in assessments.values() for a in rows]
    submitted = (
        set(
            db.scalars(
                select(Submission.assessment_id).where(
                    Submission.student_id == p.id, Submission.assessment_id.in_(all_assessment_ids)
                )
            )
        )
        if mine
        else set()
    )
    enrolled_counts = dict(
        db.execute(
            select(Enrollment.section_id, func.count())
            .where(Enrollment.section_id.in_(ids), Enrollment.status == "active")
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
                    Enrollment, (Enrollment.student_id == LessonProgress.student_id) & (Enrollment.status == "active")
                )
                .join(Section, (Section.id == Enrollment.section_id) & (Section.course_id == CourseModule.course_id))
                .where(Enrollment.section_id.in_(staff_ids))
                .group_by(Enrollment.section_id)
            )
            .tuples()
            .all()
        )
        if staff_ids
        else {}
    )
    scores = {**_score_rows(db, staff_ids, None, now), **_score_rows(db, list(mine), p.id, now)}
    attendance = {**_attendance_rows(db, staff_ids, None), **_attendance_rows(db, list(mine), p.id)}
    today = now.date()
    cards = []
    for s in sections:
        course, term = s.course, s.course.term
        is_mine = s.id in mine
        rows = assessments.get(s.id, [])
        upcoming = sorted((r for r in rows if r[2] > now), key=lambda r: r[2])
        lessons = lesson_counts.get(course.id, 0)
        if is_mine:
            completed = sum(1 for aid, _, _ in rows if aid in submitted)
            progress = round(100.0 * my_done.get(course.id, 0) / lessons, 1) if lessons else 0.0
        else:
            completed = sum(1 for _, _, due in rows if due <= now)
            students = enrolled_counts.get(s.id, 0)
            progress = (
                round(100.0 * section_done.get(s.id, 0) / (lessons * students), 1) if lessons and students else 0.0
            )
        score, recent, older = scores.get(s.id, (None, None, None))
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
                "nextDeadline": iso(upcoming[0][2]) if upcoming else None,
                "nextDeadlineTitle": upcoming[0][1] if upcoming else None,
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
                "remainingLessons": round(lessons * (1 - progress / 100)) if lessons else 0,
                "grade": letter_grade(float(score)) if is_mine and score is not None else None,
                "schedule": list(s.schedule or []),
            }
        )
    return cards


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


# ============================================================
# FEATURE 05: ASSESSMENT AND DEADLINE CREATION - HELPERS
# ============================================================


def assessment_or_404(db: Session, p: Principal, assessment_id: uuid.UUID) -> Assessment:
    """An assessment the caller can see; 404 otherwise, so existence isn't revealed across scopes."""
    a = db.get(Assessment, assessment_id)
    if a is None or not can_view_assessment(db, p, a):
        raise NotFound()
    return a


def section_students(db: Session, section_id: uuid.UUID) -> set[uuid.UUID]:
    return students_in_sections(db, [section_id])


def active_students(db: Session, section_id: uuid.UUID) -> list[User]:
    return list(
        db.scalars(
            select(User)
            .join(Enrollment, Enrollment.student_id == User.id)
            .where(Enrollment.section_id == section_id, Enrollment.status == "active", User.status == "active")
        )
    )


def assessment_course(db: Session, a: Assessment) -> Course:
    course = db.scalar(select(Course).join(Section, Section.course_id == Course.id).where(Section.id == a.section_id))
    assert course is not None
    return course


def section_instructors(db: Session, section_id: uuid.UUID) -> list[User]:
    return list(
        db.scalars(
            select(User)
            .join(InstructorAssignment, InstructorAssignment.instructor_id == User.id)
            .where(InstructorAssignment.section_id == section_id)
        )
    )


def section_coordinators(db: Session, section_id: uuid.UUID) -> list[User]:
    """Coordinators whose program (or institution) scope covers the section."""
    ctx = section_ctx(db, section_id)
    scope = UserRole.scope_type == "institution"
    if ctx.program_id is not None:
        scope = scope | ((UserRole.scope_type == "program") & (UserRole.scope_id == ctx.program_id))
    return list(
        db.scalars(
            select(User)
            .join(UserRole, UserRole.user_id == User.id)
            .join(Role, Role.id == UserRole.role_id)
            .where(Role.key == "coordinator", User.institution_id == ctx.institution_id, scope)
            .distinct()
        )
    )


# ============================================================
# FEATURE 08: LATE SUBMISSION POLICIES - HELPERS
# ============================================================


@dataclass(frozen=True)
class PolicyValues:
    mode: str
    grace_minutes: int
    percent_per_day: float
    max_deduction_percent: float
    hard_cutoff_hours: int | None


@dataclass(frozen=True)
class LateResult:
    accepted: bool
    is_late: bool
    late_days: int
    penalty_percent: float
    within_grace: bool
    reason: str | None = None


# The web UI's named policies (create-assessment form) -> values. "default" = institution default.
UI_LATE_POLICIES: dict[str, dict[str, Any] | None] = {
    "default": None,
    "no_late": {
        "mode": "no_late",
        "grace_minutes": 0,
        "percent_per_day": 0,
        "max_deduction_percent": 0,
        "hard_cutoff_hours": None,
    },
    "grace_24h": {
        "mode": "grace_only",
        "grace_minutes": 1440,
        "percent_per_day": 0,
        "max_deduction_percent": 0,
        "hard_cutoff_hours": None,
    },
    "per_day_10": {
        "mode": "per_day",
        "grace_minutes": 0,
        "percent_per_day": 10,
        "max_deduction_percent": 50,
        "hard_cutoff_hours": None,
    },
    "per_day_5": {
        "mode": "per_day",
        "grace_minutes": 0,
        "percent_per_day": 5,
        "max_deduction_percent": 30,
        "hard_cutoff_hours": None,
    },
}
LATE_POLICY_FIELDS = ("mode", "grace_minutes", "percent_per_day", "max_deduction_percent", "hard_cutoff_hours")


def evaluate_late(policy: PolicyValues, effective_due: datetime, submitted_at: datetime) -> LateResult:
    """Grace first; then refuse (no_late / grace_only / past the hard cutoff) or deduct per started day."""
    delta = submitted_at - effective_due
    if delta <= timedelta(0):
        return LateResult(True, False, 0, 0.0, False)
    grace = timedelta(minutes=policy.grace_minutes)
    if delta <= grace:
        return LateResult(True, False, 0, 0.0, True)
    if policy.mode in ("no_late", "grace_only"):
        return LateResult(False, True, 0, 0.0, False, "Late work isn't accepted for this assessment.")
    if policy.hard_cutoff_hours is not None and delta > timedelta(hours=policy.hard_cutoff_hours):
        return LateResult(False, True, 0, 0.0, False, "The late-submission cutoff has passed.")
    days = max(1, math.ceil((delta - grace).total_seconds() / 86400))
    penalty = min(days * policy.percent_per_day, policy.max_deduction_percent)
    return LateResult(True, True, days, round(penalty, 4), False)


def adjusted_score(raw: float, penalty_percent: float, waived: bool) -> float:
    return raw if waived else round(raw * (1 - penalty_percent / 100.0), 4)


def policy_for(db: Session, a: Assessment) -> PolicyValues:
    """The assessment's own policy, else its course's, else the institution default."""
    policy: Any = a.late_policy
    if policy is None:
        cache: dict[uuid.UUID | None, Any] = db.info.setdefault("course_policy_cache", {})
        course_id = db.scalar(select(Section.course_id).where(Section.id == a.section_id))
        if course_id not in cache:
            cache[course_id] = db.scalar(select(LatePolicy).where(LatePolicy.course_id == course_id))
        policy = cache[course_id]
    if policy is not None:
        return PolicyValues(*(getattr(policy, f) for f in LATE_POLICY_FIELDS))
    default = get_setting(db, a.institution_id, "late.default_policy")
    return PolicyValues(*(default[f] for f in LATE_POLICY_FIELDS))


def late_policy_dict(a: Assessment) -> dict[str, Any] | None:
    return {f: getattr(a.late_policy, f) for f in LATE_POLICY_FIELDS} if a.late_policy is not None else None


def late_policy_label(a: Assessment) -> str:
    lp = a.late_policy
    if lp is None:
        return late_policy_text(None)
    return late_policy_text(
        lp.mode, lp.grace_minutes, lp.percent_per_day, lp.max_deduction_percent, lp.hard_cutoff_hours
    )


def apply_late_policy(a: Assessment, values: dict[str, Any] | None) -> None:
    if values is None:
        return
    if a.late_policy is None:
        a.late_policy = LatePolicy(institution_id=a.institution_id, name=f"Policy for {a.title}"[:100])
    for key in LATE_POLICY_FIELDS:
        setattr(a.late_policy, key, values[key])


# ============================================================
# FEATURE 13: DEADLINE CLASH AND OVERLOAD DETECTION - HELPERS
# ============================================================


@dataclass
class ClashHit:
    assessment_id: uuid.UUID
    title: str
    course_code: str
    due_at: datetime
    affected_students: int


@dataclass
class DateCheck:
    """Everything needed to test candidate due dates for one assessment, loaded once."""

    a: Assessment
    students: set[uuid.UUID]
    others: list[tuple[Assessment, str, set[uuid.UUID]]]
    window_hours: int
    tz_name: str
    users: dict[uuid.UUID, User]
    items: dict[uuid.UUID, list[WorkItem]]
    thresholds: dict[str, float]
    spread_days: int


def clash_settings(db: Session, institution_id: uuid.UUID) -> tuple[float, list[str], int, str]:
    return (
        float(get_setting(db, institution_id, "clash.major_weight_min")),
        list(get_setting(db, institution_id, "clash.major_types")),
        int(get_setting(db, institution_id, "clash.window_hours")),
        institution_timezone(db, institution_id),
    )


def date_check(db: Session, a: Assessment, lo: datetime, hi: datetime) -> DateCheck:
    """Load the other major assessments due in [lo, hi] (with their students) and every affected student's
    work, so any number of candidate dates in that range can be evaluated without more queries."""
    min_weight, major_kinds, window, tz_name = clash_settings(db, a.institution_id)
    students = section_students(db, a.section_id)
    pad = timedelta(hours=max(window, 48))
    rows = db.execute(
        join_section_course(select(Assessment, Course.code)).where(
            Assessment.id != a.id,
            Assessment.institution_id == a.institution_id,
            Assessment.state.in_(("published", "scheduled")),
            Assessment.canceled_at.is_(None),
            Assessment.due_at >= lo - pad,
            Assessment.due_at <= hi + pad,
        )
    ).all()
    majors = [(o, code) for o, code in rows if is_major(o.kind, float(o.weight), min_weight, major_kinds)]
    members: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    if majors:
        for sid, student in db.execute(
            select(Enrollment.section_id, Enrollment.student_id).where(
                Enrollment.section_id.in_({o.section_id for o, _ in majors}), Enrollment.status == "active"
            )
        ):
            members[sid].add(student)
    users = load_users(db, students)
    items = student_work_items(
        db, list(users.values()), lo - timedelta(days=8), hi + timedelta(days=8), include_submitted=False
    )
    return DateCheck(
        a=a,
        students=students,
        others=[(o, code, members[o.section_id]) for o, code in majors],
        window_hours=window,
        tz_name=tz_name,
        users=users,
        items={k: [i for i in v if i.id != a.id] for k, v in items.items()},
        thresholds=get_setting(db, a.institution_id, "workload.thresholds"),
        spread_days=int(get_setting(db, a.institution_id, "workload.spread_days")),
    )


def clashes_at(check: DateCheck, due: datetime, is_major_item: bool) -> list[ClashHit]:
    if not is_major_item or not check.students:
        return []
    hits = []
    for other, code, members in check.others:
        if deadlines_clash(due, other.due_at, check.window_hours, check.tz_name):
            overlap = check.students & members
            if overlap:
                hits.append(ClashHit(other.id, other.title, code, other.due_at, len(overlap)))
    return hits


def overloaded_at(check: DateCheck, due: datetime) -> int:
    """How many students would be overloaded in the week `due` falls in, if the assessment were due then."""
    a, count = check.a, 0
    for sid, user in check.users.items():
        tz = zone(user.timezone)
        start = week_start(due.astimezone(tz).date())
        extra = WorkItem(
            "assessment", a.id, a.title, "", a.kind, float(a.weight), due, a.release_at, a.estimated_effort_hours, False
        )
        daily = daily_hours([*check.items.get(sid, []), extra], check.spread_days, tz)
        hours = sum(h for d, h in daily.items() if start <= d < start + timedelta(days=7))
        available = user.preferences.available_hours_per_week if user.preferences else 20.0
        if level_for(hours / available if available else 0.0, check.thresholds) == "overloaded":
            count += 1
    return count


def prepublish_warnings(
    db: Session, a: Assessment, due: datetime | None = None, check: DateCheck | None = None
) -> list[dict[str, Any]]:
    """Clash and overload warnings for publishing (or moving) `a` to `due`."""
    due = due or a.due_at
    check = check or date_check(db, a, due, due)
    min_weight, major_kinds, _, _ = clash_settings(db, a.institution_id)
    warnings = [
        {
            "code": "CLASH",
            "message": f"{h.affected_students} students also have {h.course_code} {h.title} due within a day.",
            "why": "A clash is two or more major assessments for the same students on one day or within the clash window.",
            "assessment_id": str(h.assessment_id),
            "due_at": h.due_at.isoformat(),
            "affected_students": h.affected_students,
        }
        for h in clashes_at(check, due, is_major(a.kind, float(a.weight), min_weight, major_kinds))
    ]
    overloaded = overloaded_at(check, due)
    if overloaded:
        warnings.append(
            {
                "code": "OVERLOAD",
                "message": f"{overloaded} students would be overloaded that week.",
                "why": "Overloaded means estimated work is more than the hours a student has available.",
                "affected_students": overloaded,
            }
        )
    return warnings


def suggest_dates(db: Session, a: Assessment, limit: int = 3) -> list[dict[str, Any]]:
    """Nearby dates (skipping weekends, holidays and the past) ranked by fewest clashing, then fewest
    overloaded students, then closeness to the original date."""
    institution = a.institution_id
    span = int(get_setting(db, institution, "clash.suggestion_range_days"))
    weekend = set(get_setting(db, institution, "calendar.weekend_days"))
    tz = zone(institution_timezone(db, institution))
    holidays = set(db.scalars(select(Holiday.day).where(Holiday.institution_id == institution)))
    check = date_check(db, a, a.due_at - timedelta(days=span), a.due_at + timedelta(days=span))
    min_weight, major_kinds, _, _ = clash_settings(db, institution)
    major_item = is_major(a.kind, float(a.weight), min_weight, major_kinds)
    now, local_due = utcnow(), a.due_at.astimezone(tz)
    candidates: list[dict[str, Any]] = []
    for offset in range(-span, span + 1):
        local = (local_due + timedelta(days=offset)).replace(tzinfo=None)
        due = local.replace(tzinfo=tz).astimezone(zone("UTC"))
        if offset == 0 or due <= now or (a.release_at and due <= a.release_at):
            continue
        if local.date().weekday() in weekend or local.date() in holidays:
            continue
        candidates.append(
            {
                "due_at": due,
                "clashing_students": sum(h.affected_students for h in clashes_at(check, due, major_item)),
                "overloaded_students": overloaded_at(check, due),
                "days_from_original": offset,
            }
        )
    candidates.sort(
        key=lambda c: (
            c["clashing_students"],
            c["overloaded_students"],
            abs(c["days_from_original"]),
            -c["days_from_original"],
        )
    )
    for c in candidates[:limit]:
        direction = "later" if c["days_from_original"] > 0 else "earlier"
        c["reason"] = (
            f"{c['clashing_students']} students with a clash, {c['overloaded_students']} overloaded that "
            f"week, {abs(c['days_from_original'])} days {direction}"
        )
    return candidates[:limit]


# ============================================================
# FEATURE 11: PERSONAL WORKLOAD DASHBOARD - HELPERS
# ============================================================

WORKLOAD_STAFF_SAMPLE = 200  # staff views average over at most this many students


def workload_students(db: Session, p: Principal) -> list[User]:
    """A student sees their own workload; staff see students of the sections they read workload for."""
    if p.has_self("self.read") and "student" in p.role_keys:
        return [p.user]
    sections = list(db.scalars(section_ids_stmt(p, "workload.read")))
    if not sections:
        raise PermissionDenied()
    ids = list(
        db.scalars(
            select(Enrollment.student_id)
            .where(Enrollment.section_id.in_(sections), Enrollment.status == "active")
            .distinct()
            .limit(WORKLOAD_STAFF_SAMPLE)
        )
    )
    return list(load_users(db, ids).values())


def week_start_of(raw: str | None, today: date) -> date:
    """Monday of the week holding `raw` (YYYY-MM-DD), or of this week when not given."""
    if not raw:
        return week_start(today)
    try:
        day = date.fromisoformat(raw)
    except ValueError as exc:
        raise ValidationFailed("Choose a week like 2026-11-09.", code="BAD_WEEK") from exc
    if abs((day - today).days) > 5 * 366:
        raise ValidationFailed("Choose a week within five years of today.", code="BAD_WEEK")
    return week_start(day)


def month_range(raw: str | None, today: date) -> tuple[date, date]:
    """First day of a "YYYY-MM" month (this month when not given) and of the month after it."""
    if not raw:
        first = today.replace(day=1)
    else:
        match = re.fullmatch(r"(\d{4})-(0[1-9]|1[0-2])", raw)
        if match is None or abs(int(match.group(1)) - today.year) > 5:
            raise ValidationFailed("Choose a month like 2026-11.", code="BAD_MONTH")
        first = date(int(match.group(1)), int(match.group(2)), 1)
    return first, (first.replace(day=28) + timedelta(days=4)).replace(day=1)


def local_midnight(day: date, tz: Any) -> datetime:
    return datetime.combine(day, datetime.min.time(), tzinfo=tz)


def workload_day_rows(db: Session, p: Principal, students: list[User], days: list[date]) -> list[dict[str, Any]]:
    """Per day: estimated study hours (mean over `students`), deadlines due, and the daily load level."""
    tz = zone(p.user.timezone)
    spread = int(get_setting(db, p.institution_id, "workload.spread_days"))
    thresholds = get_setting(db, p.institution_id, "workload.daily_thresholds")
    start, end = local_midnight(days[0], tz), local_midnight(days[-1] + timedelta(days=1), tz)
    hours: dict[date, float] = defaultdict(float)
    ratio: dict[date, float] = defaultdict(float)
    due: dict[date, dict[Any, tuple[str, str]]] = defaultdict(dict)
    items_by_student = student_work_items(db, students, start - timedelta(days=1), end, include_submitted=False)
    for s in students:
        items = items_by_student[s.id]
        daily = daily_hours(items, spread, tz)
        available = (s.preferences.daily_available_hours if s.preferences else 0) or 4.0
        for d in days:
            hours[d] += daily.get(d, 0.0)
            ratio[d] += daily.get(d, 0.0) / available
        for it in items:
            due_day = it.due_at.astimezone(tz).date()
            if days[0] <= due_day <= days[-1]:
                due[due_day][it.id] = (it.title, it.course_code)
    n = max(1, len(students))
    return [
        {
            "date": d.isoformat(),
            "day": WEEKDAYS[d.weekday()],
            "hours": round(hours[d] / n, 1),
            "assignments": len(due[d]),
            "courses": sorted({code for _, code in due[d].values()}),
            "deadlines": [t for t, _ in due[d].values()],
            "level": level_for(ratio[d] / n, thresholds),
        }
        for d in days
    ]


def week_summary(db: Session, student: User, week_of: date, items: list[WorkItem]) -> dict[str, Any]:
    """One student's week: hours, ratio to available hours, level, and whether major deadlines stack up."""
    tz = zone(student.timezone)
    start_day = week_start(week_of)
    spread = int(get_setting(db, student.institution_id, "workload.spread_days"))
    daily = daily_hours(items, spread, tz)
    hours = sum(h for d, h in daily.items() if start_day <= d < start_day + timedelta(days=7))
    available = (student.preferences.available_hours_per_week if student.preferences else 0) or 20.0
    start = local_midnight(start_day, tz)
    majors = [it for it in items if it.major and start <= it.due_at < start + timedelta(days=7)]
    ratio = hours / available
    return {
        "week_start": start_day,
        "hours": round(hours, 2),
        "ratio": round(ratio, 4),
        "level": level_for(ratio, get_setting(db, student.institution_id, "workload.thresholds")),
        "major_due_count": len(majors),
        "stacked": len(majors) >= 2,
    }


def deadlines_in(
    db: Session, sections: list[uuid.UUID], start: datetime, end: datetime
) -> list[tuple[Assessment, Course]]:
    return [
        tuple(r)
        for r in db.execute(  # type: ignore[misc]
            join_section_course(select(Assessment, Course)).where(
                Assessment.section_id.in_(sections),
                Assessment.state == "published",
                Assessment.canceled_at.is_(None),
                Assessment.due_at >= start,
                Assessment.due_at < end,
            )
        )
    ]


def coordinated_sections(db: Session, p: Principal) -> list[uuid.UUID]:
    sections = list(db.scalars(section_ids_stmt(p, "workload.read")))
    if not sections:
        raise PermissionDenied()
    return sections


# ============================================================
# FEATURE 14: SMART STUDY PLANNER - HELPERS
# ============================================================


def class_meetings(db: Session, student: User, start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
    """Weekly section meetings (institution time zone) as busy intervals."""
    tz = zone(institution_timezone(db, student.institution_id))
    sections = db.scalars(
        select(Section)
        .join(Enrollment, Enrollment.section_id == Section.id)
        .where(Enrollment.student_id == student.id, Enrollment.status == "active")
    ).all()
    meetings = [m for s in sections for m in (s.schedule or [])]
    out = []
    day, last = start.astimezone(tz).date(), end.astimezone(tz).date()
    while day <= last:
        for m in meetings:
            begin, finish = parse_hhmm(str(m["start"])), parse_hhmm(str(m["end"]))
            if int(m["weekday"]) == day.weekday() and begin and finish:
                out.append((datetime.combine(day, begin, tzinfo=tz), datetime.combine(day, finish, tzinfo=tz)))
        day += timedelta(days=1)
    return out


def block_cards(db: Session, blocks: list[StudyBlock], tz: Any, now: datetime) -> list[dict[str, Any]]:
    """The web UI's `StudyBlock` shape, with assessments and courses loaded in two queries."""
    ids = {b.assessment_id for b in blocks if b.assessment_id}
    rows = (
        {
            a.id: (a, s)
            for a, s in db.execute(
                select(Assessment, Section)
                .join(Section, Section.id == Assessment.section_id)
                .where(Assessment.id.in_(ids))
                .options(selectinload(Section.course))
            )
        }
        if ids
        else {}
    )
    out = []
    for b in blocks:
        a, section = rows.get(b.assessment_id, (None, None)) if b.assessment_id else (None, None)
        start, end = b.start_at.astimezone(tz), b.end_at.astimezone(tz)
        out.append(
            {
                "id": str(b.id),
                "taskId": str(a.id) if a else "",
                "taskTitle": a.title if a else "Study block",
                "courseId": str(section.id) if section else "",
                "courseCode": section.course.code if section else "",
                "courseColor": section.course.color if section else "#64748b",
                "date": start.date().isoformat(),
                "startTime": f"{start:%H:%M}",
                "endTime": f"{end:%H:%M}",
                "type": "review" if a and a.kind in ("quiz", "exam") else "deep_work",
                "priority": priority_of(float(a.weight), a.due_at, False, now) if a else "medium",
                "aiGenerated": b.plan_id is not None,
                "accepted": b.status == "accepted",
                "completed": b.status == "accepted" and b.end_at < now,
            }
        )
    return out


def own_block(db: Session, p: Principal, block_id: uuid.UUID) -> StudyBlock:
    p.require("studyplan.manage")
    block = db.get(StudyBlock, block_id)
    if block is None or block.student_id != p.id:
        raise NotFound()
    return block


# ============================================================
# FEATURE 16: TIME TRACKING PER TASK - HELPERS
# ============================================================


def timer_cards(db: Session, entries: list[TimeEntry], tz: Any) -> list[dict[str, Any]]:
    ids = {e.assessment_id for e in entries if e.assessment_id}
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
    for e in entries:
        a, code = rows.get(e.assessment_id, (None, "")) if e.assessment_id else (None, "")
        out.append(
            {
                "id": str(e.id),
                "taskId": str(a.id) if a else "",
                "taskTitle": a.title if a else (e.note or "General study"),
                "courseCode": code,
                "date": e.started_at.astimezone(tz).date().isoformat(),
                "minutes": round(e.accumulated_seconds / 60),
                "mode": "focus",
                "completed": e.state == "stopped",
            }
        )
    return out


# ============================================================
# FEATURE 18: ESCALATION ALERTS - HELPERS
# ============================================================


def guardian_recipients(db: Session, student: User, field: str) -> list[User]:
    """Linked guardians who opted into notifications and may see `field` for this student."""
    if field not in set(get_setting(db, student.institution_id, "guardian.allowed_fields")):
        return []
    links = db.scalars(
        select(GuardianLink).where(
            GuardianLink.student_id == student.id,
            GuardianLink.status == "active",
            GuardianLink.verified_at.is_not(None),
            GuardianLink.revoked_at.is_(None),
            GuardianLink.notify.is_(True),
        )
    )
    ids = [link.guardian_id for link in links if field in (link.permitted_fields or [])]
    return list(load_users(db, ids).values())


# ============================================================
# FEATURE 20: ANNOUNCEMENTS AND DISCUSSION THREADS - HELPERS
# ============================================================


def role_labels(db: Session, user_ids: list[uuid.UUID]) -> dict[uuid.UUID, str]:
    """Each user's primary role, as a display label."""
    out = {}
    for uid, keys in role_keys_by_user(db, user_ids).items():
        key = next((k for k in ROLE_PRECEDENCE if k in keys), "student")
        out[uid] = ROLE_LABELS.get(key, key)
    return out


# ============================================================
# FEATURE 21: SUBMISSION AND PROGRESS ANALYTICS - HELPERS
# ============================================================


@dataclass
class AnalyticsScope:
    """Which due items an analytics or report query covers: [date_from, date_to) by effective due date."""

    date_from: date
    date_to: date
    section_id: uuid.UUID | None = None
    student_id: uuid.UUID | None = None
    kind: str | None = None

    @classmethod
    def recent(cls, days_back: int = 56) -> AnalyticsScope:
        today = utcnow().date()
        return cls(today - timedelta(days=days_back), today + timedelta(days=1))

    def check(self) -> None:
        if self.date_to <= self.date_from:
            raise ValidationFailed("The end date must be after the start date.")
        if (self.date_to - self.date_from).days > 400:
            raise ValidationFailed("Choose a range of up to 400 days.")


def scoped_sections(db: Session, p: Principal, cap: str, section_id: uuid.UUID | None = None) -> list[uuid.UUID]:
    stmt = section_ids_stmt(p, cap).where(Course.institution_id == p.institution_id)
    if section_id is not None:
        stmt = stmt.where(Section.id == section_id)
    return list(db.scalars(stmt))


def due_items(
    db: Session, p: Principal, scope: AnalyticsScope, sections: list[uuid.UUID], now: datetime | None = None
) -> list[dict[str, Any]]:
    """One row per (enrolled student, published assessment) whose effective due date is inside the scope and has
    passed: on_time, late or missing, with grade and reported effort. One query."""
    if not sections:
        return []
    now = now or utcnow()
    tz = zone(institution_timezone(db, p.institution_id))
    start, end = local_midnight(scope.date_from, tz), local_midnight(scope.date_to, tz)
    stmt = (
        join_section_course(
            select(Assessment, Course.code, Enrollment.student_id, DueDateOverride.due_at, Submission, EffortLog.hours)
        )
        .join(Enrollment, (Enrollment.section_id == Section.id) & (Enrollment.status == "active"))
        .outerjoin(
            DueDateOverride,
            (DueDateOverride.assessment_id == Assessment.id) & (DueDateOverride.student_id == Enrollment.student_id),
        )
        .outerjoin(
            Submission, (Submission.assessment_id == Assessment.id) & (Submission.student_id == Enrollment.student_id)
        )
        .outerjoin(
            EffortLog, (EffortLog.assessment_id == Assessment.id) & (EffortLog.student_id == Enrollment.student_id)
        )
        .where(
            Section.id.in_(sections),
            Assessment.state == "published",
            Assessment.canceled_at.is_(None),
            Assessment.due_at >= start - timedelta(days=60),
            Assessment.due_at < end,
        )
        .limit(REPORT_MAX_ROWS)
    )
    if scope.kind:
        stmt = stmt.where(Assessment.kind == scope.kind)
    if scope.student_id:
        stmt = stmt.where(Enrollment.student_id == scope.student_id)
    out = []
    for a, code, sid, override, sub, hours in db.execute(stmt):
        due = max(a.due_at, override) if override else a.due_at
        if not (start <= due < end) or due > now:
            continue
        local = due.astimezone(tz).date()
        out.append(
            {
                "assessment_id": a.id,
                "assessment": a.title,
                "kind": a.kind,
                "course_code": code,
                "section_id": a.section_id,
                "student_id": sid,
                "effective_due_at": due,
                "status": "missing" if sub is None else "late" if sub.is_late else "on_time",
                "submitted_at": sub.submitted_at if sub else None,
                "adjusted_score": sub.adjusted_score if sub else None,
                "max_marks": a.max_marks,
                "estimated_hours": a.estimated_effort_hours,
                "actual_hours": hours,
                "week": local - timedelta(days=local.weekday()),
            }
        )
    return out


def period_scores(db: Session, student_ids: list[uuid.UUID], periods: int, days: int) -> dict[uuid.UUID, list[float]]:
    """Average grade % per period (oldest first) for each student, carrying the last value through empty periods."""
    now = utcnow()
    rows: Any = (
        db.execute(
            select(Submission.student_id, Grade.graded_at, Grade.adjusted_score * 100.0 / Assessment.max_marks)
            .join(Submission, Submission.id == Grade.submission_id)
            .join(Assessment, Assessment.id == Submission.assessment_id)
            .where(
                Submission.student_id.in_(student_ids),
                Assessment.max_marks > 0,
                Grade.graded_at >= now - timedelta(days=periods * days),
            )
        )
        if student_ids
        else []
    )
    buckets: dict[uuid.UUID, dict[int, list[float]]] = defaultdict(lambda: defaultdict(list))
    for sid, graded_at, value in rows:
        index = periods - 1 - int((now - graded_at).total_seconds() // (days * 86400))
        if 0 <= index < periods:
            buckets[sid][index].append(float(value))
    out = {}
    for sid in student_ids:
        last, series = 0.0, []
        for i in range(periods):
            values = buckets[sid].get(i)
            last = round(sum(values) / len(values), 1) if values else last
            series.append(last)
        out[sid] = series
    return out


# ============================================================
# FEATURE 22: AT-RISK STUDENT EARLY WARNING - HELPERS
# ============================================================

SUPPORT_ACTIONS = {
    "MISSING": "Check in with the student about missed work.",
    "LATE_RATE": "Talk through planning and time management resources.",
    "OVERLOAD": "Look at upcoming deadlines together; consider whether an extension discussion helps.",
}


def risk_for_students(
    db: Session, students: list[User], now: datetime | None = None
) -> dict[uuid.UUID, dict[str, Any]]:
    """Rule-based early-warning level for each student: missed and late work in the window, and overloaded weeks
    ahead. A fixed number of queries for any number of students."""
    now = now or utcnow()
    if not students:
        return {}
    ids = [s.id for s in students]
    institution = students[0].institution_id
    rules = get_setting(db, institution, "risk.rules")
    since = now - timedelta(days=int(rules["window_days"]))
    rows = db.execute(
        select(Enrollment.student_id, Assessment.due_at, DueDateOverride.due_at, Submission.id, Submission.is_late)
        .join(Assessment, Assessment.section_id == Enrollment.section_id)
        .outerjoin(
            DueDateOverride,
            (DueDateOverride.assessment_id == Assessment.id) & (DueDateOverride.student_id == Enrollment.student_id),
        )
        .outerjoin(
            Submission, (Submission.assessment_id == Assessment.id) & (Submission.student_id == Enrollment.student_id)
        )
        .where(
            Enrollment.student_id.in_(ids),
            Enrollment.status == "active",
            Assessment.state == "published",
            Assessment.canceled_at.is_(None),
            Assessment.due_at >= since - timedelta(days=60),
            Assessment.due_at < now,
        )
    )
    counts: dict[uuid.UUID, list[int]] = defaultdict(lambda: [0, 0, 0])  # missing, late, submitted
    for sid, due, override, sub_id, is_late in rows:
        effective = max(due, override) if override else due
        if since <= effective < now:
            c = counts[sid]
            if sub_id is None:
                c[0] += 1
            else:
                c[2] += 1
                c[1] += 1 if is_late else 0
    items = student_work_items(db, students, now - timedelta(days=9), now + timedelta(days=16), include_submitted=False)
    out = {}
    for student in students:
        missing, late, submitted = counts[student.id]
        late_rate = late / submitted if submitted else 0.0
        first = week_start(now.astimezone(zone(student.timezone)).date())
        overloaded = sum(
            1
            for k in range(2)
            if week_summary(db, student, first + timedelta(weeks=k), items[student.id])["level"] == "overloaded"
        )
        reasons = []
        if missing >= rules["missing_watch"]:
            reasons.append({"code": "MISSING", "text": f"{missing} missed in the last {rules['window_days']} days"})
        if submitted and late_rate >= rules["late_rate_watch"]:
            reasons.append({"code": "LATE_RATE", "text": f"{late} of {submitted} submissions late"})
        if overloaded >= rules["overloaded_weeks_watch"]:
            reasons.append({"code": "OVERLOAD", "text": f"{overloaded} of the next 2 weeks overloaded"})
        if missing >= rules["missing_high"]:
            level = "high"
        elif missing >= rules["missing_elevated"] or (
            missing >= rules["missing_watch"] and submitted and late_rate >= rules["late_rate_watch"]
        ):
            level = "elevated"
        else:
            level = "watch" if reasons else "none"
        out[student.id] = {
            "student_id": str(student.id),
            "level": level,
            "reasons": reasons,
            "support_actions": [SUPPORT_ACTIONS[r["code"]] for r in reasons],
            "inputs": {"missing": missing, "late": late, "submitted": submitted, "overloaded_weeks": overloaded},
            "current_week_level": week_summary(db, student, first, items[student.id])["level"],
        }
    return out


def risk_population(db: Session, p: Principal, cap: str = "risk.read") -> list[User]:
    """Students in sections where the caller holds `cap`, plus (for named lists) their assigned advisees."""
    sections = scoped_sections(db, p, cap)
    ids = students_in_sections(db, sections)
    if cap == "risk.read" and p.has("student.read_assigned"):
        ids |= set(
            db.scalars(
                select(AdvisorAssignment.student_id).where(
                    AdvisorAssignment.advisor_id == p.id, AdvisorAssignment.active.is_(True)
                )
            )
        )
    return list(load_users(db, list(ids)[:2000]).values())


# ============================================================
# FEATURE 32: MACHINE-LEARNING MODELS - HELPERS
# ============================================================

PREDICT_ERRORS = (ValueError, KeyError, TypeError, AttributeError, IndexError)


def active_model(db: Session, task: str) -> tuple[ModelVersion, dict[str, Any]] | None:
    """The active version of `task` and its integrity-checked artifact, or None (rule fallback)."""
    version = db.scalar(
        select(ModelVersion)
        .where(ModelVersion.task == task, ModelVersion.status == "active")
        .order_by(ModelVersion.version.desc())
    )
    if version is None:
        return None
    try:
        return version, ml.load(version.artifact_path, version.artifact_sha256)
    except (OSError, ml.ArtifactIntegrityError) as exc:
        log.warning(
            "ml_artifact_unavailable",
            extra={"task": task, "version": version.version, "error_type": type(exc).__name__},
        )
        return None


def model_scores(
    db: Session, task: str, rows: list[dict[str, Any]], rule: Callable[[dict[str, Any]], float]
) -> list[float]:
    """Scores from the active model (P(positive) for classifiers, predictions for regressors); the rule otherwise."""
    if not rows:
        return []
    loaded = active_model(db, task)
    if loaded is not None:
        artifact = loaded[1]
        frame = pd.DataFrame([{c: r.get(c, np.nan) for c in artifact["features"]} for r in rows])
        for column in artifact["numeric"]:
            frame[column] = pd.to_numeric(frame[column], errors="coerce").astype(float)
        try:
            estimator = artifact["estimator"]
            values = (
                estimator.predict_proba(frame)[:, 1]
                if hasattr(estimator, "predict_proba")
                else np.clip(estimator.predict(frame), 0, None)
            )
            return [float(v) for v in values]
        except PREDICT_ERRORS as exc:
            log.warning("ml_predict_failed", extra={"task": task, "error_type": type(exc).__name__})
    return [float(rule(r)) for r in rows]


def grading_features(a: Assessment, s: Submission) -> dict[str, Any]:
    return {
        "max_marks": float(a.max_marks),
        "weight": float(a.weight),
        "answer_length": math.log1p(len(s.body or "")),
        "has_file": 1.0 if s.file_id else 0.0,
        "is_late": 1.0 if s.is_late else 0.0,
        "effort_hours": float(a.estimated_effort_hours),
        "kind": a.kind,
        "submission_type": a.submission_type,
    }


def grading_rule(f: dict[str, Any]) -> float:
    return ml.GRADING_BASE_MIN.get(str(f["kind"]), 12.0) * (0.5 + f["max_marks"] / 100) + 6 * f["has_file"]


def week_pressure_features(db: Session, student: User, week: date) -> dict[str, Any]:
    tz = zone(student.timezone)
    start = local_midnight(week, tz)
    items = student_work_items(db, [student], start - timedelta(days=1), start + timedelta(days=7))[student.id]
    in_week = [i for i in items if start <= i.due_at < start + timedelta(days=7)]
    return {
        "deadlines": float(len(in_week)),
        "majors": float(sum(i.major for i in in_week)),
        "exams": float(sum(i.kind == "exam" for i in in_week)),
        "scheduled_hours": float(week_summary(db, student, week, items)["hours"]),
        "courses_with_work": float(len({i.course_code for i in in_week})),
        "busy_days": float(len({i.due_at.astimezone(tz).date() for i in in_week})),
    }


def week_pressure_rule(f: dict[str, Any]) -> float:
    return min(1.0, f["scheduled_hours"] / 30 + 0.1 * f["exams"])


def exam_calendar(db: Session, institution_id: uuid.UUID, tz: Any, first: date, last: date) -> list[dict[str, Any]]:
    """Exams between two local dates (scheduled sitting time, else due date) with their enrolled students."""
    rows = db.execute(
        join_section_course(
            select(Assessment, ExamSession.starts_at).outerjoin(ExamSession, ExamSession.assessment_id == Assessment.id)
        ).where(Course.institution_id == institution_id, Assessment.kind == "exam", Assessment.canceled_at.is_(None))
    ).all()
    members: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    if rows:
        for sid, student in db.execute(
            select(Enrollment.section_id, Enrollment.student_id).where(
                Enrollment.section_id.in_({a.section_id for a, _ in rows}), Enrollment.status == "active"
            )
        ):
            members[sid].add(student)
    out = []
    for a, starts in rows:
        day = (starts or a.due_at).astimezone(tz).date()
        if first <= day <= last:
            out.append({"a": a, "day": day, "starts": starts, "students": members[a.section_id]})
    return out


def exam_slot_features(exam: dict[str, Any], calendar: list[dict[str, Any]], term_end: date | None) -> dict[str, Any]:
    students, day = exam["students"], exam["day"]
    n = len(students) or 1
    others = [e for e in calendar if e["a"].id != exam["a"].id and e["students"] & students]
    same = set().union(*[e["students"] & students for e in others if e["day"] == day]) if others else set()
    near = (
        set().union(*[e["students"] & students for e in others if abs((e["day"] - day).days) == 1]) if others else set()
    )
    week_count = sum(len(e["students"] & students) for e in others if week_start(e["day"]) == week_start(day))
    return {
        "same_day_overlap": len(same) / n,
        "adjacent_day_overlap": len(near) / n,
        "week_exams": 1 + week_count / n,
        "week_hours": 0.0,
        "days_to_term_end": float((term_end - day).days) if term_end else float("nan"),
        "weekday": ml.WEEKDAYS[day.weekday()],
    }


def triage_suggestion(db: Session, subject: str, description: str) -> dict[str, Any]:
    """Suggested category and priority for a ticket (staff decide; nothing changes automatically)."""
    text = f"{subject} {description}".strip()
    loaded = active_model(db, "triage")
    if loaded is not None:
        try:
            frame = pd.DataFrame([{"text": text[:2000], "length": float(len(text))}])
            out: dict[str, Any] = {"method": "ml"}
            for name in ("category", "priority"):
                estimator = loaded[1]["estimator"][name]
                proba = estimator.predict_proba(frame)[0]
                out[name] = str(estimator.classes_[int(np.argmax(proba))])
            return out
        except PREDICT_ERRORS:
            log.warning("ml_predict_failed", extra={"task": "triage"})
    low = text.lower()
    scores = {category: sum(w in low for w in words) for category, words in TRIAGE_RULES.items()}
    category = max(scores, key=lambda c: scores[c]) if max(scores.values()) else "other"
    return {
        "category": category,
        "priority": "urgent" if any(w in low for w in URGENT_WORDS) else "normal",
        "method": "rule_fallback",
    }


# ---- Model chat: answers questions about a role's prediction card from that card's own data ----

CHAT_MAX_ANSWER = 2400
CHAT_MAX_LIST = 15
CHAT_HISTORY = 10
_CHAT_DROP = {
    "assignmentId",
    "submissionId",
    "studentId",
    "examId",
    "ticketId",
    "fileId",
    "id",
    "canGrade",
    "disclaimer",
    "waiverReason",
    "note",
    "feedback",
    "marks",
    "adjustedMarks",
    "gradedAt",
}
_EXPLAIN = re.compile(
    r"\b(why|how|explain|work|works|model|method|accura\w*|trust|calculat\w*|estimat\w*|drive\w*|based)\b", re.I
)
_TOP = re.compile(
    r"\b(first|priorit\w*|top|most|highest|lowest|worst|longest|busiest|urgent|focus|start|riskiest|contact)\b", re.I
)
_AMOUNT = re.compile(r"\bhow (long|many|much|busy|bad|stressful)\b|\b(total|expect\w*)\b", re.I)
_LIST = re.compile(r"\b(list|all|show|which|compare|every|any)\b", re.I)


def _pct(x: Any) -> str:
    return f"{round(float(x or 0) * 100)}%"


def _day(value: Any) -> str:
    try:
        return datetime.fromisoformat(str(value)).strftime("%a %d %b")
    except ValueError:
        return str(value)


@dataclass(frozen=True)
class ChatSpec:
    """How to read one role's prediction payload for rule-based answers and suggested questions."""

    items: str | None
    sort: Callable[[dict[str, Any]], Any]
    line: Callable[[dict[str, Any]], str]
    noun: str
    questions: list[str]
    note: Callable[[dict[str, Any]], str] | None = None
    key: Callable[[dict[str, Any]], str] | None = None  # the row's name, so a question can ask about one item
    personal: Callable[[dict[str, Any]], str] | None = None  # a suggested question about the top item


CHAT_SPECS: dict[str, ChatSpec] = {
    "student": ChatSpec(
        "assignmentsAtRisk",
        lambda r: -float(r.get("missRisk") or 0),
        lambda r: f"{r['title']} ({r['courseCode']}): {_pct(r.get('missRisk'))} miss risk, due {_day(r.get('dueAt'))}",
        "assignments",
        ["Which assignment should I start first?", "Why is my miss risk high?", "How many hours a day should I study?"],
        lambda p: f"Suggested study time: about {p.get('recommendedDailyHours')} h a day.",
    ),
    "instructor": ChatSpec(
        "gradingQueue",
        lambda r: (0 if r.get("late") else 1, str(r.get("submittedAt") or "")),
        lambda r: f"{r['assignmentTitle']} by {r.get('studentName', 'a student')} ({r['courseCode']}): about "
        f"{r.get('predictedMinutes')} min{', submitted late' if r.get('late') else ''}",
        "submissions",
        [
            "How long will my grading queue take?",
            "Which submissions should I mark first?",
            "How is grading time estimated?",
        ],
        lambda p: f"Total estimated marking time: about {p.get('totalGradingHours')} h.",
    ),
    "coordinator": ChatSpec(
        "clashForecast",
        lambda r: -float(r.get("clashProbability") or 0),
        lambda r: f"{_day(r.get('date'))}: {_pct(r.get('clashProbability'))} clash chance, {r.get('deadlines')} deadline(s)",
        "days",
        [
            "Which days are most likely to have clashes?",
            "Are there any high-risk days?",
            "How does the clash forecast work?",
        ],
    ),
    "department_head": ChatSpec(
        "courseForecasts",
        lambda r: float(r.get("predictedAverage") or 0),
        lambda r: f"{r['courseCode']} {r.get('courseName', '')}: forecast average {r.get('predictedAverage')}% (now "
        f"{r.get('currentAverage')}%), completion {r.get('predictedCompletion')}%",
        "courses",
        ["Which course is forecast to do worst?", "Compare the course forecasts", "What drives the forecast?"],
    ),
    "advisor": ChatSpec(
        "interventionList",
        lambda r: -float(r.get("priorityScore") or 0),
        lambda r: f"{r.get('name', 'An advisee')}: {_pct(r.get('successProbability'))} success chance, {r.get('riskLevel')}"
        + (f" ({'; '.join(r.get('reasons') or [])})" if r.get("reasons") else ""),
        "advisees",
        ["Who should I contact first?", "Why is this advisee flagged?", "How is the success probability worked out?"],
        lambda p: f"Average success probability across the list: {_pct(p.get('avgSuccessProbability'))}.",
    ),
    "parent": ChatSpec(
        None,
        lambda r: 0.0,
        lambda r: "",
        "drivers",
        ["Is this a stressful week?", "What is driving the stress index?", "How can I help this week?"],
        lambda p: f"Stress index {p.get('stressIndex')}/100 ({p.get('band')}). Drivers: {(p.get('drivers') or {}).get('weeklyLoad')} h "
        f"of planned work, {(p.get('drivers') or {}).get('deadlines')} deadline(s), "
        f"{(p.get('drivers') or {}).get('upcomingExams')} upcoming exam(s).",
    ),
    "registrar": ChatSpec(
        "slotRisks",
        lambda r: -float(r.get("conflictRisk") or 0),
        lambda r: f"{r['courseCode']} exam on {_day(r.get('date'))} at {r.get('startTime')}: {_pct(r.get('conflictRisk'))} conflict risk",
        "exam slots",
        ["Which exam slot is most at risk?", "Are any exams likely to clash?", "How is conflict risk calculated?"],
    ),
    "admin": ChatSpec(
        "ticketForecast",
        lambda r: -float(r.get("predictedTickets") or 0),
        lambda r: f"{_day(r.get('date'))}: about {r.get('predictedTickets')} ticket(s)",
        "days",
        ["How many support tickets should we expect?", "Which day will be busiest?", "Is the ticket volume unusual?"],
        lambda p: f"About {p.get('weeklyTotal')} tickets expected this week"
        + (" — unusually high." if p.get("anomaly") else ", within the normal range."),
    ),
    "support": ChatSpec(
        "triage",
        lambda r: -float(r.get("predictedResolutionHours") or 0),
        lambda r: f"{r.get('subject')}: about {r.get('predictedResolutionHours')} h to resolve, "
        f"{_pct(r.get('escalationProbability'))} escalation chance, suggested priority {r.get('suggestedPriority')}",
        "tickets",
        ["Which ticket will take longest?", "Which tickets might escalate?", "How are resolution times estimated?"],
    ),
}

_CHAT_ITEMS: dict[str, tuple[Callable[[dict[str, Any]], str], Callable[[dict[str, Any]], str]]] = {
    # role: (the row's name, a question about the top row)
    "student": (lambda r: str(r.get("title") or ""), lambda r: f"How risky is {r['title']}?"),
    "instructor": (
        lambda r: str(r.get("studentName") or ""),
        lambda r: f"How long will {r['studentName']}'s {r['assignmentTitle']} take to mark?",
    ),
    "coordinator": (lambda r: _day(r.get("date")), lambda r: f"What's happening on {_day(r.get('date'))}?"),
    "department_head": (lambda r: str(r.get("courseCode") or ""), lambda r: f"How is {r['courseCode']} doing?"),
    "advisor": (lambda r: str(r.get("name") or ""), lambda r: f"How is {r['name']} doing?"),
    "registrar": (lambda r: str(r.get("courseCode") or ""), lambda r: f"Is the {r['courseCode']} exam slot safe?"),
    "admin": (lambda r: _day(r.get("date")), lambda r: f"What should we expect on {_day(r.get('date'))}?"),
    "support": (lambda r: str(r.get("subject") or ""), lambda r: f'What should I know about "{r["subject"]}"?'),
}
for _role, (_key, _personal) in _CHAT_ITEMS.items():
    CHAT_SPECS[_role] = dataclasses.replace(CHAT_SPECS[_role], key=_key, personal=_personal)
CHAT_SPECS["teaching_assistant"] = CHAT_SPECS["instructor"]
CHAT_SPECS["superadmin"] = CHAT_SPECS["admin"]

# Suggested questions per role (each phrased so the built-in answers handle it). The teaching assistant and the
# super administrator read the instructor's and the administrator's forecasts, but ask their own questions.
CHAT_QUESTIONS: dict[str, list[str]] = {
    "student": [
        "Which assignment should I start first?",
        "How much should I study each day?",
        "List everything at risk",
        "How does the miss-risk model work?",
    ],
    "instructor": [
        "Which submissions should I mark first?",
        "How long will my grading queue take?",
        "Show the late submissions",
        "How is grading time estimated?",
    ],
    "teaching_assistant": [
        "What should I grade first today?",
        "How many hours of marking are waiting?",
        "Show my whole grading queue",
        "How are marking times predicted?",
    ],
    "coordinator": [
        "Which day is the riskiest for clashes?",
        "Show every day in the forecast",
        "How many clash days should we expect?",
        "How does the clash forecast work?",
    ],
    "department_head": [
        "Which course is forecast to do worst?",
        "Compare all course forecasts",
        "What drives the forecast?",
    ],
    "advisor": [
        "Who should I contact first?",
        "List my advisees by priority",
        "How is the success probability worked out?",
    ],
    "parent": ["How stressful is this week?", "Is this a heavy week?", "What is driving the stress index?"],
    "registrar": [
        "Which exam slot is most at risk?",
        "Are any exams likely to clash?",
        "How is conflict risk calculated?",
    ],
    "admin": [
        "How many support tickets should we expect?",
        "Which day will be busiest?",
        "Is the ticket volume unusual?",
    ],
    "superadmin": [
        "Will the support queue need more help this week?",
        "What's the busiest day ahead?",
        "Show the ticket forecast for every day",
        "How trustworthy is this forecast?",
    ],
    "support": [
        "Which ticket will take longest?",
        "Which tickets might escalate?",
        "How are resolution times estimated?",
    ],
}


def chat_suggestions(role: str, card: dict[str, Any]) -> list[str]:
    """The role's own questions, led by one about the caller's top item when there is one (max four)."""
    spec = CHAT_SPECS[card["role"]]
    rows = _chat_rows(card["role"], card["predictions"])
    personal = [spec.personal(rows[0])] if spec.personal and rows else []
    return [*personal, *CHAT_QUESTIONS.get(role, spec.questions)][:4]


def _chat_rows(role: str, predictions: dict[str, Any]) -> list[dict[str, Any]]:
    spec = CHAT_SPECS[role]
    rows = predictions.get(spec.items) if spec.items else None
    return sorted((r for r in rows or [] if isinstance(r, dict)), key=spec.sort)


def rule_answer(role: str, card: dict[str, Any], question: str) -> str:
    """A plain-language answer built only from the card's own data (no AI)."""
    spec, predictions, model = CHAT_SPECS[role], card["predictions"], card["model"]
    rows = _chat_rows(role, predictions)
    summary = str(predictions.get("summary") or "").strip()
    note = spec.note(predictions) if spec.note else ""
    name = re.sub(r" \(rule fallback\)$", "", str(model.get("name") or "prediction"))
    asked = question.lower()
    item = next((r for r in rows if spec.key and len(spec.key(r)) > 2 and spec.key(r).lower() in asked), None)
    if item is not None:  # a question about one item: answer with that item, then where it ranks
        rank = rows.index(item) + 1
        position = "the top of the list" if rank == 1 else f"number {rank} of {len(rows)}"
        return " ".join([f"{spec.line(item)}.", f"It's {position} in this forecast.", *([note] if note else [])])
    if _AMOUNT.search(question):
        lines = [x for x in (summary, note) if x] + ([f"Biggest item: {spec.line(rows[0])}."] if rows else [])
        return " ".join(lines) or f"The {name} model has no forecast for you right now."
    if _EXPLAIN.search(question) and not _TOP.search(question):
        method = (
            f"a trained {model.get('algorithm')} model (version {model.get('version')})"
            if model.get("method") == "ml"
            else "transparent rules, because no validated trained model is active yet"
        )
        features = ", ".join(str(f).replace("_", " ") for f in (model.get("features") or [])[:8])
        parts = [f"These numbers come from the {name} model, which currently uses {method}."]
        parts += [f"It looks at: {features}."] if features else []
        parts += [f"Right now: {summary}"] if summary else []
        parts += [note] if note else []
        return " ".join([*parts, "It's advisory only and never decides grades, deadlines or eligibility."])
    if not rows:
        return (
            " ".join(x for x in (summary, note) if x) or "There's nothing in this model's forecast for you right now."
        )
    if _TOP.search(question):
        lines = [f"Top of the list: {spec.line(rows[0])}."]
        if len(rows) > 1:
            lines.append("Next: " + "; ".join(spec.line(r) for r in rows[1:3]) + ".")
        return " ".join([*lines, *([note] if note else [])])
    shown = rows[:5] if _LIST.search(question) else rows[:3]
    lead = "Here they are:" if len(shown) == len(rows) else f"The top {len(shown)}:"
    out = ([summary] if summary else []) + [f"{len(rows)} {spec.noun} in this forecast. {lead}"]
    out += [f"• {spec.line(r)}" for r in shown] + ([note] if note else [])
    return "\n".join([*out, "Ask which to do first, or how the model works, for more."])


def _chat_clean(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _chat_clean(v) for k, v in value.items() if k not in _CHAT_DROP and v not in (None, "", [], {})}
    if isinstance(value, list):
        return [_chat_clean(v) for v in value[:CHAT_MAX_LIST]]
    return value


def chat_system_prompt(role: str, card: dict[str, Any]) -> str:
    """Grounding prompt: the card's data first, then short numbered rules (small local models follow these best)."""
    model = card["model"]
    name = re.sub(r" \(rule fallback\)$", "", str(model.get("name") or "prediction"))
    predictions = dict(card["predictions"])
    spec = CHAT_SPECS[role]
    if spec.items and isinstance(predictions.get(spec.items), list):
        predictions[spec.items] = [{"rank": i + 1, **r} for i, r in enumerate(_chat_rows(role, predictions))]
    payload = {
        "model": {k: model.get(k) for k in ("name", "algorithm", "method", "version", "features", "metrics")},
        "predictions": _chat_clean(predictions),
        "total_rows": {k: len(v) for k, v in predictions.items() if isinstance(v, list)},
    }
    return (
        f"You are the assistant for the '{name}' prediction model in WorkloadHub, a university workload planner. "
        f"The user's role is {role.replace('_', ' ')}. Here is their data:\n\nDATA:\n{json.dumps(payload, default=str)}\n\n"
        "RULES (follow all of them):\n"
        "1. Answer only from DATA. If the answer isn't in DATA, say you don't have that information. Never invent numbers, "
        "names, dates or causes.\n"
        f'2. Only talk about this {name} forecast. For anything else reply exactly: "I can only answer questions about '
        f'your {name} forecast."\n'
        '3. Speak to the user as "you", never "I should".\n'
        "4. Values named probability, risk or share are 0-1 fractions: write them as percents (0.05 is 5%).\n"
        "5. 'rank' 1 is the top priority, then 2, then 3. For \"what next\", give the next rank.\n"
        "6. You can't change anything (deadlines, grades, tickets, plans). If asked, suggest making a request in "
        "WorkloadHub (for example an extension request).\n"
        "7. The forecast is advisory and never decides grades, deadlines, discipline or eligibility. If method is "
        "'rule_fallback', the numbers come from simple rules, not a trained model.\n"
        "8. Keep it short: at most 5 sentences or a short list, plain and friendly."
    )
