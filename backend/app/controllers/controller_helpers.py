"""Supporting business logic shared by the controllers: audit records, sign-in throttling, sessions and second
factors, OAuth state, notifications and their delivery, institution settings and guardian links.

Sections follow the feature registry. Functions here flush but never commit; the one exception is
`commit_then_raise`, used where failure bookkeeping must survive the error response.
"""

from __future__ import annotations

import hashlib
import logging
import secrets
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, NoReturn

from pydantic import BaseModel, ValidationError
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.constants import (
    AUDIT_CATEGORIES,
    GUARDIAN_FIELD_CATALOG,
    LOCKED_TEMPLATE_KINDS,
    MANDATORY_NOTIFICATION_KINDS,
    OAUTH_STATE_MINUTES,
    RECOVERY_CODE_ALPHABET,
    RECOVERY_CODE_COUNT,
    SETTINGS_REGISTRY,
    TEMPLATE_FIELDS,
    TEMPLATE_MAX_LEN,
    TEMPLATES,
    TERMINAL_DELIVERY_STATES,
)
from app.controllers import providers
from app.controllers.formatting import initials_of, iso, normalize_email, template_placeholders
from app.controllers.permissions import ROLE_LABELS, ROLE_PRECEDENCE, SYSTEM_ROLES, Principal, ensure_no_escalation
from app.controllers.queries import confirmed_factors, current_term, get_setting, linked_student, role_keys_by_user
from app.controllers.workload_math import parse_hhmm
from app.database import new_session
from app.exceptions import AppError, Conflict, NotFound, PermissionDenied, TooManyRequests, ValidationFailed
from app.models.models import (
    AuditEvent,
    AuthSession,
    EmailVerificationToken,
    GuardianInvite,
    GuardianLink,
    InstitutionSetting,
    InstructorAssignment,
    JobRun,
    LoginThrottle,
    MfaFactor,
    Notification,
    NotificationDelivery,
    OtpChallenge,
    RecoveryCode,
    RefreshToken,
    Role,
    RoleCapability,
    StoredFile,
    TAAssignment,
    User,
    UserPreferences,
    UserRole,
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
        db, action, category=category, actor_id=p.id, institution_id=p.institution_id, ip=p.ip, summary=summary, **kwargs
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
    return AppError("Email or password is incorrect. Check them and try again.", code="INVALID_CREDENTIALS", status_code=401)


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


def create_session(db: Session, user: User, *, method: str, mfa_verified: bool, ip: str | None, ua: str | None) -> TokenPair:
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
        db, "auth.login_succeeded", category="security", actor_id=user.id, institution_id=user.institution_id,
        target_type="session", target_id=session.id, ip=ip,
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
    return create_jwt(user.id, "mfa_enroll" if enrollment else "mfa", timedelta(minutes=minutes * (2 if enrollment else 1)))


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
            RecoveryCode.user_id == user_id, RecoveryCode.code_hash == token_digest(code), RecoveryCode.used_at.is_(None)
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
        user_id=user.id, email=user.email, token_hash=token_digest(raw),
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


def check_oauth_state(state: str | None, binder: str | None, use: str, provider: str, user_id: uuid.UUID | None = None) -> str:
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
        ta = db.scalar(select(TAAssignment).where(TAAssignment.section_id == grant.scope_id, TAAssignment.ta_id == grant.user_id))
        if ta is None:
            db.add(TAAssignment(section_id=grant.scope_id, ta_id=grant.user_id, can_grade=can_grade, assigned_by=actor_id))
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
    db: Session, actor: Principal, user: User, role_key: str, scope_type: str, scope_id: uuid.UUID | None,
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
            UserRole.user_id == user.id, UserRole.role_id == role.id,
            UserRole.scope_type == scope_type, UserRole.scope_id == scope_id,
        )
    )
    if exists:
        raise Conflict("This user already has that role for that scope.", code="GRANT_EXISTS")
    grant = UserRole(
        user_id=user.id, role_id=role.id, scope_type=scope_type, scope_id=scope_id,
        granted_capabilities=granted, created_by=actor.id,
    )
    db.add(grant)
    db.flush()
    sync_teaching_assignment(db, grant, role.key, actor.id)
    audit(
        db, actor, "access.role_granted", "access", f"Granted {role_key} ({scope_type})",
        target_type="user", target_id=user.id,
        meta={"role": role_key, "scope_type": scope_type, "scope_id": str(scope_id) if scope_id else None,
              "granted_capabilities": granted},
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
        db, actor, "access.role_revoked", "access", f"Revoked {grant.role.key} ({grant.scope_type})",
        target_type="user", target_id=grant.user_id,
        meta={"role": grant.role.key, "scope_type": grant.scope_type, "scope_id": str(grant.scope_id) if grant.scope_id else None},
    )
    drop_teaching_assignment(db, grant.user_id, grant.role.key, grant.scope_id if grant.scope_type == "section" else None)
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
        owner_id=owner_id, purpose=purpose, original_name=name, content_type=providers.ALLOWED_TYPES[ext],
        size_bytes=len(data), sha256=hashlib.sha256(data).hexdigest(), storage_key=providers.store_bytes(data),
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


def render_template(kind: str, ctx: dict[str, Any], overrides: dict[str, dict[str, str]] | None = None) -> dict[str, str]:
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
        user_id=user.id, kind=kind, title=text["title"][:200], body=text["body"], why=text["why"][:300],
        data=data or {}, idempotency_key=idempotency_key,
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
            notification_id=note.id, user_id=user.id, channel="email", provider=provider.name,
            simulated=provider.simulated, to_address=user.email, subject=text["title"][:200],
            body=text["body"] if keep_body else None, idempotency_key=f"{idempotency_key or note.id}:email",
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
            GuardianLink.student_id == student.id, GuardianLink.status == "active",
            GuardianLink.verified_at.is_not(None), GuardianLink.notify.is_(True),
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
        user_id=user.id, channel="email", provider=provider.name, simulated=provider.simulated,
        to_address=user.email, subject=text["title"], body=text["body"] if keep_body else None,
        status="queued", next_attempt_at=utcnow(), idempotency_key=key,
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
        result.status, result.provider_message_id, result.provider, result.simulated,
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
                raise ValidationFailed(f"The {name} can be at most {TEMPLATE_MAX_LEN[name]} characters.", code="INVALID_TEMPLATE")
            try:
                extra = template_placeholders(text) - allowed
            except ValueError as exc:
                raise ValidationFailed(str(exc), code="INVALID_TEMPLATE") from exc
            if extra:
                raise ValidationFailed(
                    "Unknown placeholder(s): " + ", ".join("{" + x + "}" for x in sorted(extra))
                    + ". Available: " + ", ".join("{" + x + "}" for x in sorted(allowed)),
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
        select(InstitutionSetting).where(InstitutionSetting.institution_id == p.institution_id, InstitutionSetting.key == key)
    )
    if row is None:
        row = InstitutionSetting(institution_id=p.institution_id, key=key, value=new)
        db.add(row)
    row.value, row.updated_by = new, p.id
    db.info.pop("settings_cache", None)
    db.flush()
    audit(db, p, "config.setting_changed", "config", f"Setting '{key}' changed", target_type="setting",
          target_id=key, meta={"before": old, "after": new})
    return new


def reset_setting(db: Session, p: Principal, key: str) -> Any:
    """Back to the registry default. Returns the default."""
    if key not in SETTINGS_REGISTRY:
        raise NotFound(f"There's no setting called '{key}'.")
    old = get_setting(db, p.institution_id, key)
    db.execute(
        delete(InstitutionSetting).where(InstitutionSetting.institution_id == p.institution_id, InstitutionSetting.key == key)
    )
    db.info.pop("settings_cache", None)
    audit(db, p, "config.setting_reset", "config", f"Setting '{key}' reset to default", target_type="setting",
          target_id=key, meta={"before": old})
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
        select(GuardianLink.id).where(GuardianLink.guardian_id == guardian.id, GuardianLink.student_id == invite.student_id)
    )
    if exists is None:
        db.add(
            GuardianLink(
                guardian_id=guardian.id, student_id=invite.student_id, permitted_fields=list(invite.permitted_fields),
                notify=invite.notify, status="pending", student_consented_at=invite.created_at, invite_id=invite.id,
            )
        )
        db.flush()


def activate_invited_guardian_links(db: Session, user: User) -> int:
    """Once a guardian confirms their email, links from a student's code count as verified."""
    links = db.scalars(
        select(GuardianLink).where(
            GuardianLink.guardian_id == user.id, GuardianLink.invite_id.is_not(None),
            GuardianLink.verified_at.is_(None), GuardianLink.status == "pending",
        )
    ).all()
    for link in links:
        link.verified_at = utcnow()
        maybe_activate_guardian_link(db, link, user.institution_id)
        student = db.get(User, link.student_id)
        if student is not None and link.status == "active":
            notify(db, student, "guardian_linked", {"guardian": user.full_name}, idempotency_key=f"glink:{link.id}")
    return len(links)
