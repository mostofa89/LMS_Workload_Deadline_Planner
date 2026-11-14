"""CONTROLLERS - all business logic and use cases (the C in MVC). One section per domain.

Sections are ordered by feature: SHARED first, then F1 … F25, then the extra features (F26–F31, ML).
"""

from __future__ import annotations

import csv
import io
import logging
import math
import re
import secrets
import statistics
import typing
import uuid
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pyotp
from email_validator import EmailNotValidError, validate_email
from pydantic import BaseModel, ValidationError
from sqlalchemy import Select, cast, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.controllers import ml as ml_mod
from app.controllers import actions, services, workload_math
from app.controllers.actions import sync_assignment
from app.controllers.access import (
    _check_caps_known,
    _manages_institution,
    _staff_on,
    can_export_student,
    can_manage,
    can_manage_late_policy,
    can_review_extension,
    can_view,
    can_view_student_risk,
    ensure_no_escalation,
    ensure_writable,
    is_agent,
    is_member,
    require_assigned,
    require_staff,
)
from app.controllers.constants import (
    ADMIN_ROLES,
    ANOMALY_ACTIONS,
    AVATAR_COLORS,
    CATEGORIES,
    DEMO_INSTITUTION_SLUG,
    DEMO_PERSONA_FALLBACKS,
    DEMO_PERSONAS,
    DISCLAIMER,
    EXTENSION_REVIEW_RECOMMENDATIONS,
    GROUP_PROJECT_KINDS,
    GUARDIAN_FIELD_CATALOG,
    GUARDIAN_INVITE_DAYS,
    HIGH_PRESSURE_PROB,
    LABELS,
    MANDATORY_KINDS,
    MAX_IMPORT_ROWS,
    MAX_OPEN_INVITES,
    MAX_OPEN_PER_USER,
    MAX_ROWS,
    MENTION,
    OAUTH_STATE_MINUTES,
    OPEN,
    OPEN_EXT,
    PER_TYPE,
    PERSONAL_FOR_ROLE,
    PERSONAL_MAX_AGE,
    PERSONAL_MIN_N,
    PERSONAL_TAU,
    PREDICT_ERRORS,
    PROTECTED_CAPS,
    RECORD_DEDUP,
    REGISTRY,
    REQUIRED_CAP,
    RISK_RULE_SCORE,
    RISK_UI,
    RULE_DISCLAIMER,
    RULE_TO_LEVEL,
    SCORING,
    SIGNUP_KEY_ROLES,
    SSO_SIGNUP_MINUTES,
    STATUS_LABEL,
    SUPPORT_ACTIONS,
    SYNTHETIC_FRAMES,
    TERMINAL,
    TICKET_TARGET_HOURS,
    TRIAGE_RULES,
    UI_EXT_STATUS,
    UI_KIND,
    UI_LATE_POLICIES,
    UI_NOTIFICATION_CATEGORY,
    UI_ROLE_TASK,
    UI_TASK_TITLES,
    UI_THRESHOLDS,
    UI_TICKET_CATEGORY,
    UI_TICKET_CATEGORY_IN,
    UI_TICKET_PRIORITY,
    UI_TICKET_STATUS,
    URGENT_RULES,
    VERIFY_CODE_MAX_ATTEMPTS,
    WEEKDAYS,
)
from app.controllers.data_types import ClashHit, Filters, LateResult, LoginOutcome, PolicyValues, TokenPair
from app.controllers.email_templates import LOCKED_TEMPLATE_KINDS, TEMPLATE_FIELDS, TEMPLATE_MAX_LEN, TEMPLATES
from app.controllers.errors import (
    _signup_rejected,
    _verify_code_rejected,
    invalid_code,
    invalid_credentials,
)
from app.controllers.formatting import (
    _anomaly_reasons,
    _band,
    _band3,
    _column_key,
    _difficulty,
    _event_status,
    _file_size,
    _gpa,
    _human_code,
    _iso,
    _late_text,
    _letter,
    _level,
    _log_ratio,
    _pairs,
    _parse_hhmm,
    _pct,
    _priority,
    _rate,
    _relative,
    _role_prefix,
    _suppress,
    _t,
    clashes,
    format_when,
    initials_of,
    is_major,
    normalize_code,
    normalize_code_text,
    normalize_email,
    template_placeholders,
    to_pdf,
    to_xlsx,
)
from app.controllers.queries import (
    _advisors,
    _assessments_course,
    _attendance_pct,
    _block,
    _card_and_board,
    _coordinator_sections,
    _current_term_or_404,
    _dashboards_activity,
    _estimate_rows,
    _exams_tz,
    _extensions_course,
    _inst_zone,
    _instructor_of,
    _instructor_sections,
    _member,
    _min_n,
    _notifications_prefs,
    _own_key,
    _own_notification,
    _privileged_grants,
    _risk_counts,
    _role_caps,
    _role_holders,
    _role_label,
    _section_labels,
    _section_or_404,
    _section_staff,
    _students,
    _students_in,
    _submission_stats,
    _term,
    _thread,
    _thread_assessment,
    _timer,
    _visible_sections,
    _workload_prefs,
    active_guardian_links,
    active_version,
    assigned_student_ids,
    audit_scope,
    confirmed_factors,
    current_term,
    enrolled_published_assessments,
    get,
    get_board,
    get_role,
    get_ticket,
    institution_timezone,
    interventions_for,
    is_student,
    join_section_course,
    latest_scores,
    logged_hours,
    overrides_for_student,
    reported_effort,
    section_students,
    section_user_role,
    student_assessments,
    template_overrides,
    ui_linked_student,
    user_in_institution_by_email,
    users_per_role,
)
from app.controllers.workload_math import WorkItem, percentile, week_start
from app.controllers.permissions import (
    ROLE_LABELS,
    ROLE_PRECEDENCE,
    STAFF_ONLY,
    SYSTEM_ROLES,
    UI_PERMISSIONS,
    Principal,
    advisor_level,
    can_on_section,
    guardian_fields,
    is_enrolled,
    load_principal,
    nav_for,
    primary_role,
    readable_section_ids_stmt,
    section_ctx,
    section_ids_stmt,
    ui_flags,
    ui_flags_for_caps,
)
from app.controllers.providers import calendar as calendar_provider
from app.controllers.providers import realtime, sso
from app.controllers.providers.email import ProviderError, email_provider, sms_provider
from app.controllers.providers.realtime import queue_event
from app.controllers.tasks import enqueue_after_commit
from app.models.constants import OPEN_STATES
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
    LatePolicy,
    LessonProgress,
    LoginThrottle,
    Message,
    MfaFactor,
    Milestone,
    MilestoneDependency,
    MLPrediction,
    ModelVersion,
    Notification,
    NotificationDelivery,
    OtpChallenge,
    PasswordResetToken,
    PermissionOverride,
    PersonalModel,
    Program,
    RecoveryCode,
    RefreshToken,
    RegistrationKey,
    ReportExport,
    Role,
    RoleCapability,
    Section,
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
    WorkloadEstimate,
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
    Conflict,
    NotAuthenticated,
    NotFound,
    PageParams,
    PermissionDenied,
    TooManyRequests,
    ValidationFailed,
    apply_sort,
    escape_like,
    paginate,
    redact,
    request_id_ctx,
    utcnow,
    zone,
)
from app.views.schemas import (
    AssessmentIn,
    AssessmentPatch,
    BoardIn,
    CardIn,
    CardPatch,
    ColumnsIn,
    HolidayIn,
    ImportReport,
    ImportRowError,
    InterventionIn,
    InterventionPatch,
    LatePolicyIn,
    MilestoneIn,
    TermIn,
    TermPatch,
    TicketIn,
    TicketPatch,
)

# ==================================================================================================
# SHARED — used by several features (routers, helpers, settings and base classes)
# ==================================================================================================


def comment(db: Session, p: Principal, t: SupportTicket, body: str, internal: bool) -> SupportTicket:
    agent = p.has("support.manage")
    if internal and not agent:
        raise PermissionDenied("Only support staff can add internal notes.")
    if t.status == "closed" and not agent:
        raise Conflict("This ticket is closed. Open a new one if you still need help.", code="TICKET_CLOSED")
    _support_event(t, p, "comment", body=body.strip(), internal=internal)
    if t.requester_id == p.id and t.status == "waiting":
        _support_event(t, p, "status", from_value="waiting", to_value="open")
        t.status = "open"
    t.version += 1
    db.flush()
    if agent and not internal and t.requester_id != p.id:
        _notify_requester(db, t, f"ticket:{t.id}:v{t.version}")
    return t


# ------------------------------------------------------------------- identity
def ui_user_public(db: Session, u: User, p: Principal | None = None) -> dict[str, Any]:
    """The `User` shape of the web UI (mirrors models.User.public_dict in the brief)."""
    keys = sorted({ur.role.key for ur in u.roles}) if p is None else sorted(p.role_keys)
    if p is not None:
        role = primary_role(p)
    else:
        role = next((k for k in ROLE_PRECEDENCE if k in keys), keys[0] if keys else "student")
    out: dict[str, Any] = {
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
        "lastActive": _iso(u.last_active_at or u.last_login_at),
        "created_at": _iso(u.created_at),
        "timezone": u.timezone,
    }
    if "student" in keys:
        out["studentId"] = u.external_id
        term = current_term(db, u.institution_id)
        if term is not None:
            out["semester"] = term.name
    elif u.external_id:
        out["employeeId"] = u.external_id
    if role == "parent":
        s = ui_linked_student(db, u)
        out["linkedStudentId"] = (s.external_id or str(s.id)) if s else None
    return out


def _score_pct(
    db: Session,
    section_id: uuid.UUID,
    student_id: uuid.UUID | None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> float | None:
    stmt = _avg_score_pct().where(Assessment.section_id == section_id)
    if student_id is not None:
        stmt = stmt.where(Submission.student_id == student_id)
    if since is not None:
        stmt = stmt.where(Grade.graded_at >= since)
    if until is not None:
        stmt = stmt.where(Grade.graded_at < until)
    v = db.scalar(stmt)
    return round(float(v), 1) if v is not None else None


# ------------------------------------------------------------------- workload
def _workload_students(db: Session, p: Principal) -> list[User]:
    if p.has_self("self.read") and "student" in p.role_keys:
        return [p.user]
    secs = list(db.scalars(section_ids_stmt(p, "workload.read")))
    if not secs:
        raise PermissionDenied()
    ids = list(
        db.scalars(
            select(Enrollment.student_id)
            .where(Enrollment.section_id.in_(secs), Enrollment.status == "active")
            .distinct()
            .limit(200)
        )
    )
    return [u for u in (db.get(User, i) for i in ids) if u is not None]


def _deadlines_in(
    db: Session, secs: list[uuid.UUID], start: datetime, end: datetime
) -> list[tuple[Assessment, Course]]:
    return list(
        db.execute(
            join_section_course(select(Assessment, Course)).where(
                Assessment.section_id.in_(secs),
                Assessment.state == "published",
                Assessment.canceled_at.is_(None),
                Assessment.due_at >= start,
                Assessment.due_at < end,
            )
        ).all()
    )


# ------------------------------------------------------------------- analytics
def _analytics_filters(days_back: int = 56) -> Filters:
    today = utcnow().date()
    return Filters(date_from=today - timedelta(days=days_back), date_to=today + timedelta(days=1))


# ==================================================================================================
# F1 / FR-01 — User Authentication
# ==================================================================================================


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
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


# ---------------------------------------------------------------- throttling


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


# ------------------------------------------------------------------ sessions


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


# --------------------------------------------------------------------- login


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
def mfa_required_for(db: Session, user: User) -> bool:
    keys = set(db.scalars(select(UserRole.role_id).where(UserRole.user_id == user.id)).all())
    if not keys:
        return False
    from app.models.models import Role

    role_keys = set(db.scalars(select(Role.key).where(Role.id.in_(keys))).all())
    return bool(role_keys & set(get_settings().mfa_required_roles))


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


# ---------------------------------------------------------------- enrollment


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


# ------------------------------------------------------------ password reset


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


# ------------------------------------------------------------ email verification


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


# ------------------------------------------------------------------- demo sign-in (development only)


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


_NO_USER = uuid.UUID(int=0)  # JWT subject for tokens issued before anyone is signed in


def oauth_state(use: str, provider: str, user_id: uuid.UUID | None = None) -> tuple[str, str, str]:
    """Start of an OAuth redirect. Returns (state, nonce, binder).

    `state` is a signed, short-lived token that travels through the provider and back. `binder` is a
    random value the caller stores in an HttpOnly cookie; only its digest is inside `state`, so a state
    value is useless in any browser other than the one that started the flow (login-CSRF protection)."""
    from app.security import create_jwt

    nonce, binder = new_token(16), new_token(24)
    state = create_jwt(
        user_id or _NO_USER,
        "oauth_state",
        timedelta(minutes=OAUTH_STATE_MINUTES),
        {"use": use, "prv": provider, "nonce": nonce, "bh": token_digest("oauth:" + binder)},
    )
    return state, nonce, binder


def check_oauth_state(
    state: str | None, binder: str | None, use: str, provider: str, user_id: uuid.UUID | None = None
) -> str:
    """Validates a returned `state` against the browser's binder cookie. Returns the nonce."""
    from app.security import constant_time_equals, decode_jwt

    claims = decode_jwt(state or "", "oauth_state")
    if (
        claims is None
        or not binder
        or claims.get("use") != use
        or claims.get("prv") != provider
        or claims.get("sub") != str(user_id or _NO_USER)
        or not constant_time_equals(str(claims.get("bh")), token_digest("oauth:" + binder))
    ):
        raise AppError(
            "That sign-in attempt expired or didn't start in this browser. Start again.",
            code="OAUTH_STATE_INVALID",
            status_code=400,
        )
    return str(claims["nonce"])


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


def _sso_session(db: Session, user: User, provider: str, ip: str | None, ua: str | None) -> LoginOutcome:
    """Same two-factor rules as a password sign-in."""
    from app.security import create_jwt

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
    from app.models.models import SsoIdentity
    from app.security import create_jwt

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


# ==================================================================================================
# F2 / FR-02 — Role-Based Access Control
# ==================================================================================================


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
# Feature F3 / FR-03 — Profile and Notification Preferences (Owner: Member 1)
# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
# User, role and grant use cases. Every access change is audited.


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
def ensure_system_roles(db: Session) -> dict[str, Role]:
    """Idempotently create/refresh the system roles (institution_id NULL)."""
    roles = {r.key: r for r in db.scalars(select(Role).where(Role.institution_id.is_(None)))}
    for key, spec in SYSTEM_ROLES.items():
        role = roles.get(key)
        if role is None:
            role = Role(key=key, name=str(spec["name"]), is_system=True, default_scope=str(spec["scope"]))
            db.add(role)
            roles[key] = role
        role.capabilities = [RoleCapability(capability=c) for c in typing.cast(list[str], spec["caps"])]
    db.flush()
    return roles


def create_user(db: Session, actor: Principal, email: str, full_name: str, tz: str, role_key: str | None) -> User:
    email = normalize_email(email)
    if db.scalar(select(User.id).where(User.email == email)):
        raise Conflict("An account with this email already exists.", code="EMAIL_TAKEN")
    user = User(institution_id=actor.institution_id, email=email, full_name=full_name, timezone=tz)
    db.add(user)
    db.flush()
    preferences(db, user.id)
    record(
        db,
        "access.user_created",
        category="access",
        actor_id=actor.id,
        institution_id=actor.institution_id,
        target_type="user",
        target_id=user.id,
        ip=actor.ip,
        summary="User account created",
    )
    if role_key:
        grant_role(db, actor, user, role_key, "self" if role_key == "student" else "institution", None, None)

    issue_email_verification(db, user)  # doubles as the invitation (sets the first password)
    return user


def create_custom_role(
    db: Session, actor: Principal, key: str, name: str, description: str, default_scope: str, caps: list[str]
) -> Role:
    _check_caps_known(caps)
    if key in SYSTEM_ROLES:
        raise Conflict("That key belongs to a built-in role. Choose another.", code="ROLE_KEY_RESERVED")
    if default_scope == "self" and set(caps) & STAFF_ONLY:
        raise ValidationFailed("Self-scoped roles may only hold student capabilities.")
    # No escalation: an admin can't create a role more powerful than themselves.
    if not set(caps) <= {c for g in actor.grants for c in g.caps}:
        raise PermissionDenied("You can only include capabilities you hold yourself.")
    if db.scalar(select(Role.id).where(Role.institution_id == actor.institution_id, Role.key == key)):
        raise Conflict("A role with this key already exists.", code="ROLE_EXISTS")
    role = Role(
        institution_id=actor.institution_id,
        key=key,
        name=name,
        description=description,
        default_scope=default_scope,
        is_system=False,
        capabilities=[RoleCapability(capability=c) for c in sorted(set(caps))],
    )
    db.add(role)
    db.flush()
    record(
        db,
        "access.role_created",
        category="access",
        actor_id=actor.id,
        institution_id=actor.institution_id,
        target_type="role",
        target_id=role.id,
        ip=actor.ip,
        summary=f"Custom role '{key}' created",
        meta={"capabilities": sorted(caps)},
    )
    return role


def set_role_caps(db: Session, actor: Principal, role: Role, caps: list[str]) -> Role:
    if role.is_system or role.institution_id != actor.institution_id:
        raise PermissionDenied("Built-in roles can't be edited. Create a custom role instead.")
    _check_caps_known(caps)
    if not set(caps) <= {c for g in actor.grants for c in g.caps}:
        raise PermissionDenied("You can only include capabilities you hold yourself.")
    before = sorted(c.capability for c in role.capabilities)
    role.capabilities = [RoleCapability(capability=c) for c in sorted(set(caps))]
    record(
        db,
        "access.role_capabilities_changed",
        category="access",
        actor_id=actor.id,
        institution_id=actor.institution_id,
        target_type="role",
        target_id=role.id,
        ip=actor.ip,
        summary=f"Capabilities of '{role.key}' changed",
        meta={"before": before, "after": sorted(caps)},
    )
    db.flush()
    return role


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
def grant_role(
    db: Session,
    actor: Principal,
    user: User,
    role_key: str,
    scope_type: str,
    scope_id: uuid.UUID | None,
    granted: list[str] | None,
) -> UserRole:
    if user.institution_id != actor.institution_id:
        raise NotFound()
    if user.id == actor.id:
        raise PermissionDenied("You can't change your own access. Ask another administrator.")
    role = get_role(db, actor.institution_id, role_key)
    if scope_type in ("department", "program", "section") and scope_id is None:
        raise ValidationFailed("Choose the department, program or section this role applies to.")
    if granted is not None:
        _check_caps_known(granted)
        role_caps = {c.capability for c in role.capabilities}
        if not set(granted) <= role_caps:
            raise ValidationFailed("Granted capabilities must be a subset of the role's capabilities.")
    ensure_no_escalation(
        actor, set(granted) if granted is not None else {c.capability for c in role.capabilities}, role.key
    )
    exists = db.scalar(
        select(UserRole).where(
            UserRole.user_id == user.id,
            UserRole.role_id == role.id,
            UserRole.scope_type == scope_type,
            UserRole.scope_id == scope_id,
        )
    )
    if exists:
        raise Conflict("This user already has that role for that scope.", code="GRANT_EXISTS")
    ur = UserRole(
        user_id=user.id,
        role_id=role.id,
        scope_type=scope_type,
        scope_id=scope_id,
        granted_capabilities=granted,
        created_by=actor.id,
    )
    db.add(ur)
    db.flush()

    sync_assignment(db, ur, role.key, actor.id)
    record(
        db,
        "access.role_granted",
        category="access",
        actor_id=actor.id,
        institution_id=actor.institution_id,
        target_type="user",
        target_id=user.id,
        ip=actor.ip,
        summary=f"Granted {role_key} ({scope_type})",
        meta={
            "role": role_key,
            "scope_type": scope_type,
            "scope_id": str(scope_id) if scope_id else None,
            "granted_capabilities": granted,
        },
    )
    return ur


def revoke_grant(db: Session, actor: Principal, grant: UserRole) -> None:
    if grant.user_id == actor.id:
        raise PermissionDenied("You can't change your own access. Ask another administrator.")
    if grant.role.key in ADMIN_ROLES and not actor.has("admin.manage"):
        raise PermissionDenied("Only a super administrator can remove administrator access.", code="ESCALATION_DENIED")
    record(
        db,
        "access.role_revoked",
        category="access",
        actor_id=actor.id,
        institution_id=actor.institution_id,
        target_type="user",
        target_id=grant.user_id,
        ip=actor.ip,
        summary=f"Revoked {grant.role.key} ({grant.scope_type})",
        meta={
            "role": grant.role.key,
            "scope_type": grant.scope_type,
            "scope_id": str(grant.scope_id) if grant.scope_id else None,
        },
    )

    drop_assignment(db, grant.user_id, grant.role.key, grant.scope_id if grant.scope_type == "section" else None)
    db.delete(grant)
    db.flush()


def set_status(db: Session, actor: Principal, user: User, status: str, reason: str) -> None:
    if user.id == actor.id:
        raise PermissionDenied("You can't disable your own account.")
    user.status = status
    if status == "disabled":
        revoke_all_sessions(db, user.id, "account_disabled")
    record(
        db,
        f"access.user_{status}",
        category="access",
        actor_id=actor.id,
        institution_id=actor.institution_id,
        target_type="user",
        target_id=user.id,
        ip=actor.ip,
        summary=f"Account {status}",
        meta={"reason": reason},
    )


def drop_assignment(db: Session, user_id: uuid.UUID, role_key: str, section_id: uuid.UUID | None) -> None:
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


def _cohort_forecast(db: Session, student_ids: list[uuid.UUID], weeks: int = 4, cap: int = 40) -> list[dict[str, Any]]:
    """Aggregate weekly forecast over (up to `cap`) students, without per-student output."""
    ids = sorted(student_ids)[:cap]
    users = list(db.scalars(select(User).where(User.id.in_(ids)))) if ids else []
    acc: dict[Any, dict[str, Any]] = {}
    for u in users:
        f = forecast_student(db, u, weeks, record=False)
        for w in f["weeks"]:
            a = acc.setdefault(w["week_start"], {"hours": [], "probs": [], "high": 0})
            a["hours"].append(w["predicted_hours"])
            if w["overload_probability"] is not None:
                a["probs"].append(w["overload_probability"])
            a["high"] += 1 if w["high_pressure"] else 0
    out = []
    for ws in sorted(acc):
        a = acc[ws]
        n = len(a["hours"])
        out.append(
            {
                "week_start": ws,
                "students": n,
                "mean_hours": round(float(np.mean(a["hours"])), 1) if n else None,
                "mean_overload_probability": round(float(np.mean(a["probs"])), 3) if a["probs"] else None,
                "high_pressure_share": round(a["high"] / n, 3) if n else None,
            }
        )
    return out


def ui_users(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require("user.manage")
    users = db.scalars(
        select(User).where(User.institution_id == p.institution_id).order_by(User.full_name).limit(2000)
    ).all()
    return [ui_user_public(db, u) for u in users]


# ------------------------------------------------------------------- roles and permission overrides


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
def ui_role_permissions(db: Session, p: Principal, role_key: str) -> dict[str, Any]:
    p.require("role.manage")
    if role_key not in SYSTEM_ROLES:
        raise NotFound()
    caps, ov = _role_caps(db, p.institution_id, role_key)
    return {
        "role": role_key,
        "roleName": ROLE_LABELS.get(role_key, role_key),
        "permissions": ui_flags_for_caps(caps),
        "keys": list(UI_PERMISSIONS),
        "capabilities": sorted(caps),
        "overrides": ov,
    }


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
def ui_role_permission_rows(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require("role.manage")
    return [
        {
            "role": k,
            "roleName": ROLE_LABELS.get(k, k),
            "permissions": ui_flags_for_caps(_role_caps(db, p.institution_id, k)[0]),
        }
        for k in SYSTEM_ROLES
    ]


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
def ui_update_role_permissions(db: Session, p: Principal, role_key: str, flags: dict[str, bool]) -> dict[str, Any]:
    """Turn web-UI permission switches into capability overrides on a built-in role.

    Switching a key on adds its `grants` capabilities; switching it off removes every capability that
    would keep it on. The escalation guard applies: you can't hand out administrative capabilities
    you don't hold, and only a super administrator may change the admin or superadmin roles."""
    p.require("role.manage")
    if role_key not in SYSTEM_ROLES:
        raise NotFound()
    unknown = set(flags) - set(UI_PERMISSIONS)
    if unknown:
        raise ValidationFailed("Unknown permission: " + ", ".join(sorted(unknown)), code="UNKNOWN_PERMISSION")
    base = set(SYSTEM_ROLES[role_key]["caps"])
    caps, ov = _role_caps(db, p.institution_id, role_key)
    before = set(caps)
    for key, on in flags.items():
        d = UI_PERMISSIONS[key]
        if d.get("always"):
            continue
        if on and not (caps & set(d["any"])):
            caps |= set(d["grants"])
        elif not on and caps & set(d["any"]):
            drop = caps & set(d["any"])
            if drop & PROTECTED_CAPS:
                raise ValidationFailed(
                    f"'{key}' is part of this role's core access and can't be switched off.", code="CORE_PERMISSION"
                )
            caps -= drop
    added, removed = caps - before, before - caps
    if not added and not removed:
        return ui_role_permissions(db, p, role_key)
    ensure_no_escalation(p, added, role_key)
    new_ov = dict.fromkeys(caps - base, True) | dict.fromkeys(base - caps, False)
    row = db.get(PermissionOverride, (p.institution_id, role_key))
    if row is None:
        row = PermissionOverride(institution_id=p.institution_id, role_key=role_key)
        db.add(row)
    row.overrides, row.updated_by = new_ov, p.id
    record(
        db,
        "access.role_permissions_changed",
        category="access",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="role",
        target_id=role_key,
        ip=p.ip,
        summary=f"Changed {ROLE_LABELS.get(role_key, role_key)} permissions",
        meta={"added": sorted(added), "removed": sorted(removed), "previous_overrides": ov},
    )
    db.commit()
    return ui_role_permissions(db, p, role_key)


# Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)
def ui_reset_role_permissions(db: Session, p: Principal, role_key: str) -> dict[str, Any]:
    p.require("role.manage")
    if role_key not in SYSTEM_ROLES:
        raise NotFound()
    row = db.get(PermissionOverride, (p.institution_id, role_key))
    if row is not None:
        ensure_no_escalation(p, {c for c, on in row.overrides.items() if not on}, role_key)
        record(
            db,
            "access.role_permissions_reset",
            category="access",
            actor_id=p.id,
            institution_id=p.institution_id,
            target_type="role",
            target_id=role_key,
            ip=p.ip,
            summary=f"Reset {ROLE_LABELS.get(role_key, role_key)} permissions",
            meta={"previous_overrides": dict(row.overrides)},
        )
        db.delete(row)
        db.commit()
    return ui_role_permissions(db, p, role_key)


# ------------------------------------------------------------------ super administrator console
def ui_super_overview(db: Session, p: Principal) -> dict[str, Any]:
    """Super administrators only (admin.manage): who holds administrator access, whether those accounts are
    protected by two-step sign-in, and the recent privileged changes."""
    p.require("admin.manage")
    rows = _privileged_grants(db, p.institution_id)
    admins = []
    for ur, u, r in rows:
        admins.append(
            {
                "userId": str(u.id),
                "name": u.full_name,
                "email": u.email,
                "role": r.key,
                "status": u.status,
                "mfa": bool(confirmed_factors(db, u.id)),
                "lastLoginAt": _iso(u.last_login_at),
                "grantedAt": _iso(ur.created_at),
                "isYou": u.id == p.id,
            }
        )
    since = utcnow() - timedelta(days=7)
    privileged = [
        e
        for e in db.scalars(
            select(AuditEvent)
            .where(
                AuditEvent.institution_id == p.institution_id,
                AuditEvent.at >= since,
                AuditEvent.category.in_(("access", "config", "security")),
            )
            .order_by(AuditEvent.at.desc())
            .limit(500)
        )
        if not e.action.startswith(("auth.login", "auth.refresh", "auth.logout", "security.demo_sign_in"))
    ]
    names = dict(db.execute(select(User.id, User.full_name).where(User.id.in_({e.actor_id for e in privileged}))).all())
    return {
        "kpis": {
            "superadmins": sum(1 for a in admins if a["role"] == "superadmin"),
            "admins": sum(1 for a in admins if a["role"] == "admin"),
            "withoutMfa": sum(1 for a in admins if not a["mfa"] and a["status"] == "active"),
            "privilegedChanges7d": len(privileged),
        },
        "administrators": admins,
        "recentChanges": [
            {
                "id": str(e.id),
                "at": _iso(e.at),
                "action": e.action,
                "category": e.category,
                "summary": e.summary,
                "actor": names.get(e.actor_id, "System") if e.actor_id else "System",
            }
            for e in privileged[:25]
        ],
    }


def ui_grant_admin(db: Session, p: Principal, email: str, role_key: str) -> dict[str, Any]:
    """Super administrators grant admin or superadmin access (institution scope). Audited by grant_role."""
    p.require("admin.manage")
    if role_key not in ADMIN_ROLES:
        raise ValidationFailed("Choose System Administrator or Super Administrator.", code="ROLE_NOT_ALLOWED")
    user = user_in_institution_by_email(db, p, email)
    if user.status != "active":
        raise Conflict("This account is disabled. Re-enable it first.", code="USER_DISABLED")
    grant_role(db, p, user, role_key, "institution", None, None)
    db.commit()
    return ui_super_overview(db, p)


def ui_revoke_admin(db: Session, p: Principal, user_id: uuid.UUID, role_key: str) -> dict[str, Any]:
    """Super administrators remove administrator access. The last super administrator can't be removed."""
    p.require("admin.manage")
    if role_key not in ADMIN_ROLES:
        raise ValidationFailed("Only administrator roles are managed here.", code="ROLE_NOT_ALLOWED")
    grant = db.scalar(
        select(UserRole)
        .join(Role, Role.id == UserRole.role_id)
        .join(User, User.id == UserRole.user_id)
        .where(UserRole.user_id == user_id, Role.key == role_key, User.institution_id == p.institution_id)
    )
    if grant is None:
        raise NotFound()
    if (
        role_key == "superadmin"
        and sum(1 for _, _, r in _privileged_grants(db, p.institution_id) if r.key == "superadmin") <= 1
    ):
        raise Conflict("You can't remove the last super administrator.", code="LAST_SUPERADMIN")
    revoke_grant(db, p, grant)
    db.commit()
    return ui_super_overview(db, p)


# ==================================================================================================
# F3 / FR-03 — Profile and Notification Preferences
# ==================================================================================================


# Feature F3 / FR-03 — Profile and Notification Preferences (Owner: Member 1)
# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
# Feature F18 / FR-18 — Escalation Alerts (Owner: Member 4)
# Localization-ready notification templates.
#
# Named placeholders only (no string concatenation), one entry per locale.
# Dates are pre-formatted by `format_when()` in the recipient's locale and time
# zone, with the zone shown.
#
# Notification use cases: create (in-app + channels), quiet hours, delivery
# with retries/backoff/idempotency, transactional email, guardian fan-out.
#
# Deadline reminders and escalations (run by scheduled jobs; idempotent).
#
# Reminders: for each student and published assessment, the reminder for the
# *smallest* configured offset whose time has come (effective_due - offset <=
# now < effective_due) is sent once. Keys include the effective due date, so an
# approved extension schedules fresh reminders for the new date. A student who
# enrolls late gets one reminder, not a burst of all missed offsets.
#
# Escalations (rule-based, explainable, human review only):
# - missed: a student missed an assessment (no submission after the effective
#   due date) -> the student is told.
# - repeated_missed: >= N misses within the window -> advisor and instructors.
# - at_risk: early-warning level >= configured minimum -> advisor.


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


# ==================================================================================================
# F4 / FR-04 — Course and Section Management
# ==================================================================================================


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def enrollment_user(db: Session, mfa_token: str) -> User:
    return _user_from_mfa_token(db, mfa_token, "mfa_enroll")


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
# Course, section and enrollment use cases (incl. validated CSV import).


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def enroll(db: Session, actor: Principal, section: Section, student_id: uuid.UUID, source: str = "staff") -> Enrollment:
    ensure_writable(db, section)
    student = db.get(User, student_id)
    if student is None or student.institution_id != actor.institution_id:
        raise NotFound("We couldn't find that student.")
    if not is_student(db, student_id):
        raise ValidationFailed("Only accounts with the Student role can be enrolled.", code="NOT_A_STUDENT")
    e = db.scalar(select(Enrollment).where(Enrollment.section_id == section.id, Enrollment.student_id == student_id))
    if e is None:
        e = Enrollment(section_id=section.id, student_id=student_id, source=source)
        db.add(e)
    elif e.status == "active":
        raise Conflict("This student is already enrolled.", code="ALREADY_ENROLLED")
    e.status = "active"
    db.flush()
    record(
        db,
        "academic.enrolled",
        category="academic",
        actor_id=actor.id,
        institution_id=actor.institution_id,
        target_type="section",
        target_id=section.id,
        ip=actor.ip,
        summary="Student enrolled",
        meta={"student_id": str(student_id), "source": source},
    )
    return e


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def drop(db: Session, actor: Principal, section: Section, student_id: uuid.UUID) -> None:
    ensure_writable(db, section)
    e = db.scalar(
        select(Enrollment).where(
            Enrollment.section_id == section.id, Enrollment.student_id == student_id, Enrollment.status == "active"
        )
    )
    if e is None:
        raise NotFound("This student isn't enrolled in the section.")
    e.status = "dropped"
    record(
        db,
        "academic.dropped",
        category="academic",
        actor_id=actor.id,
        institution_id=actor.institution_id,
        target_type="section",
        target_id=section.id,
        ip=actor.ip,
        summary="Student dropped",
        meta={"student_id": str(student_id)},
    )


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def import_csv(db: Session, actor: Principal, section: Section, content: bytes, dry_run: bool) -> ImportReport:
    """All-or-nothing: every row is validated first. If any row fails,
    nothing is written and the full row-level report is returned."""
    ensure_writable(db, section)
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValidationFailed("Save the file as UTF-8 CSV and upload it again.", code="CSV_ENCODING") from exc
    reader = csv.DictReader(io.StringIO(text))
    headers = [h.strip().lower() for h in (reader.fieldnames or [])]
    if "email" not in headers:
        raise ValidationFailed("The file needs an 'email' column header.", code="CSV_MISSING_COLUMN")
    errors: list[ImportRowError] = []
    to_enroll: list[uuid.UUID] = []
    already = 0
    seen: set[str] = set()
    rows = list(reader)
    if len(rows) > MAX_IMPORT_ROWS:
        raise ValidationFailed(f"Import at most {MAX_IMPORT_ROWS} rows per file.", code="CSV_TOO_LARGE")
    for i, raw in enumerate(rows, start=2):  # row 1 is the header
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items()}
        email = row.get("email", "")
        if not email:
            errors.append(ImportRowError(row=i, value="", error="Email is empty."))
            continue
        try:
            email = validate_email(email, check_deliverability=False).normalized.lower()
        except EmailNotValidError:
            errors.append(ImportRowError(row=i, value=email[:100], error="Not a valid email address."))
            continue
        if email in seen:
            errors.append(ImportRowError(row=i, value=email, error="Duplicate of an earlier row."))
            continue
        seen.add(email)
        user = db.scalar(select(User).where(User.email == email, User.institution_id == actor.institution_id))
        if user is None:
            errors.append(ImportRowError(row=i, value=email, error="No account with this email."))
            continue
        if not is_student(db, user.id):
            errors.append(ImportRowError(row=i, value=email, error="This account isn't a student."))
            continue
        existing = db.scalar(
            select(Enrollment).where(Enrollment.section_id == section.id, Enrollment.student_id == user.id)
        )
        if existing and existing.status == "active":
            already += 1
            continue
        to_enroll.append(user.id)
    applied = not errors and not dry_run
    if applied:
        for sid in to_enroll:
            e = db.scalar(select(Enrollment).where(Enrollment.section_id == section.id, Enrollment.student_id == sid))
            if e is None:
                db.add(Enrollment(section_id=section.id, student_id=sid, source="csv"))
            else:
                e.status, e.source = "active", "csv"
        record(
            db,
            "academic.roster_imported",
            category="academic",
            actor_id=actor.id,
            institution_id=actor.institution_id,
            target_type="section",
            target_id=section.id,
            ip=actor.ip,
            summary=f"CSV import: {len(to_enroll)} enrolled",
            meta={"rows": len(rows), "enrolled": len(to_enroll)},
        )
    return ImportReport(
        applied=applied,
        total_rows=len(rows),
        enrolled=len(to_enroll) if applied else 0,
        already_enrolled=already,
        errors=errors,
    )


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def set_staff(
    db: Session,
    actor: Principal,
    section: Section,
    user_id: uuid.UUID,
    role_key: str,
    granted: list[str] | None,
    actor_is_admin: bool,
) -> UserRole:
    if role_key == "instructor" and not actor_is_admin:
        raise PermissionDenied("Only administrators can assign instructors.")
    ta_caps = set(SYSTEM_ROLES["teaching_assistant"]["caps"])  # type: ignore[call-overload]
    if role_key == "teaching_assistant" and granted is not None and not set(granted) <= ta_caps:
        raise ValidationFailed("Teaching assistants can only receive TA capabilities.")
    user = db.get(User, user_id)
    if user is None or user.institution_id != actor.institution_id:
        raise NotFound()
    if user.id == actor.id:
        raise PermissionDenied("You can't change your own access.")
    role = get_role(db, actor.institution_id, role_key)
    ur = section_user_role(db, user_id, role.id, section.id)
    before = ur.granted_capabilities if ur else None
    if ur is None:
        ur = UserRole(user_id=user_id, role_id=role.id, scope_type="section", scope_id=section.id, created_by=actor.id)
        db.add(ur)
    ur.granted_capabilities = granted
    db.flush()
    sync_assignment(db, ur, role_key, actor.id)
    record(
        db,
        "access.section_staff_set",
        category="access",
        actor_id=actor.id,
        institution_id=actor.institution_id,
        target_type="user",
        target_id=user_id,
        ip=actor.ip,
        summary=f"{role_key} assigned to section",
        meta={"section_id": str(section.id), "before": before, "after": granted},
    )
    return ur


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def remove_staff(
    db: Session, actor: Principal, section: Section, user_id: uuid.UUID, role_key: str, actor_is_admin: bool
) -> None:
    if role_key == "instructor" and not actor_is_admin:
        raise PermissionDenied("Only administrators can remove instructors.")
    if user_id == actor.id:
        raise PermissionDenied("You can't change your own access.")
    role = get_role(db, actor.institution_id, role_key)
    ur = section_user_role(db, user_id, role.id, section.id)
    if ur is None:
        raise NotFound()
    db.delete(ur)
    drop_assignment(db, user_id, role_key, section.id)
    db.flush()
    record(
        db,
        "access.section_staff_removed",
        category="access",
        actor_id=actor.id,
        institution_id=actor.institution_id,
        target_type="user",
        target_id=user_id,
        ip=actor.ip,
        summary=f"{role_key} removed from section",
        meta={"section_id": str(section.id)},
    )


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def courses_in_scope(db: Session, p: Principal, include_archived: bool = False) -> list[tuple[Course, list[Section]]]:
    """Courses the caller manages (course.manage on the department: every section) or teaches/reads as staff
    (course.read on a section: those sections only), each with the sections they may see."""
    from app.controllers.permissions import can_on_department

    readable = set(db.scalars(section_ids_stmt(p, "course.read")))
    stmt = select(Course).where(Course.institution_id == p.institution_id)
    if not include_archived:
        stmt = stmt.where(Course.status == "active")
    out: list[tuple[Course, list[Section]]] = []
    for c in db.scalars(stmt.order_by(Course.code).limit(1000)):
        manages = can_on_department(p, "course.manage", c.department_id)
        secs = [s for s in c.sections if manages or s.id in readable]
        if manages or secs:
            out.append((c, sorted(secs, key=lambda x: x.code)))
    return out


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def archive_term(db: Session, actor: Principal, term: Term) -> int:
    if term.status == "archived":
        raise Conflict("This term is already archived.")
    term.status = "archived"
    n = db.execute(update(Course).where(Course.term_id == term.id).values(status="archived")).rowcount  # type: ignore[attr-defined]
    record(
        db,
        "academic.term_archived",
        category="academic",
        actor_id=actor.id,
        institution_id=actor.institution_id,
        target_type="term",
        target_id=term.id,
        ip=actor.ip,
        summary=f"Term {term.code} archived ({n} courses)",
    )
    return int(n or 0)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
def create_term(db: Session, actor: Principal, body: TermIn) -> Term:
    if db.scalar(select(Term.id).where(Term.institution_id == actor.institution_id, Term.code == body.code)):
        raise Conflict("A term with this code already exists.", code="TERM_EXISTS")
    t = Term(institution_id=actor.institution_id, **body.model_dump())
    db.add(t)
    db.flush()
    record(
        db,
        "academic.term_created",
        category="academic",
        actor_id=actor.id,
        institution_id=actor.institution_id,
        target_type="term",
        target_id=t.id,
        ip=actor.ip,
        summary=f"Term {t.code} created",
    )
    return t


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
def update_term(db: Session, actor: Principal, t: Term, body: TermPatch) -> Term:
    if t.status == "archived":
        raise Conflict("This term is archived and read-only.", code="TERM_ARCHIVED")
    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    start, end = changes.get("start_date", t.start_date), changes.get("end_date", t.end_date)
    if end <= start:
        raise ValidationFailed("The end date must be after the start date.")
    before = {k: str(getattr(t, k)) for k in changes}
    for k, val in changes.items():
        setattr(t, k, val)
    record(
        db,
        "academic.term_updated",
        category="academic",
        actor_id=actor.id,
        institution_id=actor.institution_id,
        target_type="term",
        target_id=t.id,
        ip=actor.ip,
        summary=f"Term {t.code} updated",
        meta={"before": before, "after": {k: str(val) for k, val in changes.items()}},
    )
    return t


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
def create_holiday(db: Session, actor: Principal, body: HolidayIn) -> Holiday:
    if db.scalar(select(Holiday.id).where(Holiday.institution_id == actor.institution_id, Holiday.day == body.day)):
        raise Conflict("There's already a holiday on that day.", code="HOLIDAY_EXISTS")
    h = Holiday(institution_id=actor.institution_id, **body.model_dump())
    db.add(h)
    db.flush()
    record(
        db,
        "config.holiday_added",
        category="config",
        actor_id=actor.id,
        institution_id=actor.institution_id,
        target_type="holiday",
        target_id=h.id,
        ip=actor.ip,
        summary=f"Holiday {h.day.isoformat()} ({h.name}) added",
    )
    return h


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def delete_holiday(db: Session, actor: Principal, h: Holiday) -> None:
    record(
        db,
        "config.holiday_removed",
        category="config",
        actor_id=actor.id,
        institution_id=actor.institution_id,
        target_type="holiday",
        target_id=h.id,
        ip=actor.ip,
        summary=f"Holiday {h.day.isoformat()} ({h.name}) removed",
    )
    db.delete(h)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
# Feature F21 / FR-21 — Submission and Progress Analytics (Owner: Member 4)
def scoped_sections(db: Session, p: Principal, f: Filters, cap: str = "analytics.read") -> list[uuid.UUID]:
    stmt = (
        select(Section.id)
        .join(Course, Course.id == Section.course_id)
        .outerjoin(Cohort, Cohort.id == Section.cohort_id)
        .where(Section.id.in_(section_ids_stmt(p, cap)), Course.institution_id == p.institution_id)
    )
    if f.term_id:
        stmt = stmt.where(Course.term_id == f.term_id)
    if f.department_id:
        stmt = stmt.where(Course.department_id == f.department_id)
    if f.course_id:
        stmt = stmt.where(Course.id == f.course_id)
    if f.section_id:
        stmt = stmt.where(Section.id == f.section_id)
    if f.cohort_id:
        stmt = stmt.where(Section.cohort_id == f.cohort_id)
    return list(db.scalars(stmt))


def score_institution(db: Session, institution_id: uuid.UUID, limit: int = 5000) -> dict[str, int]:
    """Nightly batch: refresh risk scores for actively enrolled students."""
    ids = list(
        db.scalars(
            select(Enrollment.student_id)
            .join(User, User.id == Enrollment.student_id)
            .where(Enrollment.status == "active", User.institution_id == institution_id, User.status == "active")
            .distinct()
            .limit(limit)
        )
    )
    counts: dict[str, int] = defaultdict(int)
    for sid in ids:
        u = db.get(User, sid)
        if u is None:
            continue
        counts[predict_risk(db, u)["level"]] += 1
    return dict(counts)


# ------------------------------------------------------------------- courses


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def _sections_for(db: Session, p: Principal, cap: str = "course.read") -> list[Section]:
    ids = list(db.scalars(readable_section_ids_stmt(p, cap)))
    if not ids:
        return []
    return list(
        db.scalars(
            select(Section)
            .join(Course, Course.id == Section.course_id)
            .where(Section.id.in_(ids), Course.institution_id == p.institution_id)
            .order_by(Course.code, Section.code)
        )
    )


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def _course_out(db: Session, p: Principal, sec: Section, now: datetime) -> dict[str, Any]:
    c = sec.course
    me_student = is_enrolled(db, p.id, sec.id)
    student_ids = [p.id] if me_student else list(section_students(db, sec.id))
    who = p.id if me_student else None
    inst = _instructor_of(db, sec.id)
    assessments = db.execute(
        select(Assessment.id, Assessment.title, Assessment.due_at).where(
            Assessment.section_id == sec.id, Assessment.state == "published", Assessment.canceled_at.is_(None)
        )
    ).all()
    upcoming = sorted((a for a in assessments if a.due_at > now), key=lambda a: a.due_at)
    if me_student:
        completed = (
            db.scalar(
                select(func.count()).where(
                    Submission.student_id == p.id, Submission.assessment_id.in_([a.id for a in assessments])
                )
            )
            if assessments
            else 0
        ) or 0
    else:
        completed = sum(1 for a in assessments if a.due_at <= now)
    modules, lessons, progress = _lesson_counts(db, c.id, student_ids)
    score = _score_pct(db, sec.id, who)
    recent = _score_pct(db, sec.id, who, since=now - timedelta(days=30))
    before = _score_pct(db, sec.id, who, since=now - timedelta(days=60), until=now - timedelta(days=30))
    t = c.term
    today = now.date()
    status = "upcoming" if t.start_date > today else "completed" if t.end_date < today else "active"
    remaining = round(lessons * (1 - progress / 100)) if lessons else 0
    return {
        "id": str(sec.id),
        "code": c.code,
        "section": sec.code,
        "name": c.title,
        "instructor": inst.full_name if inst else "Not assigned",
        "instructorEmail": inst.email if inst else "",
        "department": c.department.name,
        "semester": t.name,
        "credits": float(c.credits),
        "progress": progress,
        "totalModules": modules,
        "totalAssignments": len(assessments),
        "completedAssignments": completed,
        "nextDeadline": _iso(upcoming[0].due_at) if upcoming else None,
        "nextDeadlineTitle": upcoming[0].title if upcoming else None,
        "status": status,
        "color": c.color,
        "icon": c.icon,
        "description": c.description,
        "objectives": list(c.objectives or []),
        "enrolledStudents": db.scalar(
            select(func.count()).where(Enrollment.section_id == sec.id, Enrollment.status == "active")
        )
        or 0,
        "attendance": _attendance_pct(db, sec.id, who) or 0.0,
        "performanceScore": score or 0.0,
        "improvement": round(recent - before, 1) if recent is not None and before is not None else 0.0,
        "remainingLessons": remaining,
        "grade": _letter(score) if me_student else None,
        "schedule": list(sec.schedule or []),
    }


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def ui_courses(db: Session, p: Principal) -> list[dict[str, Any]]:
    now = utcnow()
    return [_course_out(db, p, s, now) for s in _sections_for(db, p)]


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def ui_course_catalog(db: Session, p: Principal) -> list[dict[str, Any]]:
    if not is_student(db, p.id):
        raise PermissionDenied("Only students can browse the enrollment catalog.")
    rows = db.scalars(
        select(Section)
        .join(Course, Course.id == Section.course_id)
        .join(Term, Term.id == Course.term_id)
        .where(
            Course.institution_id == p.institution_id,
            Course.status == "active",
            Term.status == "active",
        )
        .order_by(Course.code, Section.code)
    ).all()
    return [
        {
            **_course_out(db, p, section, utcnow()),
            "enrolled": is_enrolled(db, p.id, section.id),
        }
        for section in rows
    ]


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def ui_enroll_in_course(db: Session, p: Principal, section_id: uuid.UUID) -> dict[str, Any]:
    if not is_student(db, p.id):
        raise PermissionDenied("Only students can enroll in courses.")
    section = db.get(Section, section_id)
    if section is None or section.course.institution_id != p.institution_id:
        raise NotFound("We couldn't find that course.")
    enrollment = enroll(db, p, section, p.id, source="self")
    db.commit()
    return {"id": str(enrollment.id), "sectionId": str(section.id), "status": enrollment.status}


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def ui_course(db: Session, p: Principal, section_id: uuid.UUID) -> dict[str, Any]:
    return _course_out(db, p, _section_or_404(db, p, section_id), utcnow())


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def ui_course_modules(db: Session, p: Principal, section_id: uuid.UUID) -> list[dict[str, Any]]:
    sec = _section_or_404(db, p, section_id)
    done = set(db.scalars(select(LessonProgress.lesson_id).where(LessonProgress.student_id == p.id)))
    out = []
    for m in db.scalars(
        select(CourseModule).where(CourseModule.course_id == sec.course_id).order_by(CourseModule.position)
    ):
        lessons = [
            {
                "id": str(lsn.id),
                "title": lsn.title,
                "duration": f"{lsn.duration_minutes // 60}:{lsn.duration_minutes % 60:02d}:00"
                if lsn.duration_minutes >= 60
                else f"{lsn.duration_minutes}:00",
                "type": lsn.kind,
                "completed": lsn.id in done,
            }
            for lsn in m.lessons
        ]
        out.append(
            {
                "id": str(m.id),
                "title": m.title,
                "lessons": lessons,
                "completed": bool(lessons) and all(x["completed"] for x in lessons),
            }
        )
    return out


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
def ui_workload_by_course(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Estimated hours of the next four weeks by course, against hours actually logged (own time
    entries for a student; the reported effort of students for staff)."""
    students = _workload_students(db, p)
    now = utcnow()
    secs = {s.id: s for s in _sections_for(db, p)} if not (len(students) == 1 and students[0].id == p.id) else {}
    if not secs:
        secs = {
            s.id: s
            for s in db.scalars(
                select(Section)
                .join(Enrollment, Enrollment.section_id == Section.id)
                .where(Enrollment.student_id == p.id, Enrollment.status == "active")
            )
        }
    ids = [s.id for s in students]
    out = []
    for sec in secs.values():
        est = (
            db.scalar(
                select(func.coalesce(func.sum(Assessment.estimated_effort_hours), 0)).where(
                    Assessment.section_id == sec.id,
                    Assessment.state == "published",
                    Assessment.canceled_at.is_(None),
                    Assessment.due_at >= now - timedelta(days=28),
                    Assessment.due_at < now + timedelta(days=28),
                )
            )
            or 0
        )
        actual_secs = (
            db.scalar(
                select(func.coalesce(func.sum(TimeEntry.accumulated_seconds), 0))
                .join(Assessment, Assessment.id == TimeEntry.assessment_id)
                .where(Assessment.section_id == sec.id, TimeEntry.student_id.in_(ids))
            )
            or 0
        )
        logged = float(
            db.scalar(
                select(func.coalesce(func.sum(EffortLog.hours), 0))
                .join(Assessment, Assessment.id == EffortLog.assessment_id)
                .where(Assessment.section_id == sec.id, EffortLog.student_id.in_(ids))
            )
            or 0
        )
        actual = actual_secs / 3600 + logged
        out.append(
            {
                "courseId": str(sec.id),
                "courseCode": sec.course.code,
                "courseName": sec.course.title,
                "courseColor": sec.course.color,
                "estimatedHours": round(float(est), 1),
                "actualHours": round(actual / max(1, len(ids)), 1),
                "percentage": 0.0,
            }
        )
    total = sum(r["estimatedHours"] for r in out) or 1.0
    for r in out:
        r["percentage"] = round(100 * r["estimatedHours"] / total, 1)
    return sorted(out, key=lambda r: -r["estimatedHours"])


def create_department(db: Session, p: Principal, fields: dict[str, Any]) -> Department:
    if not _manages_institution(p):
        raise PermissionDenied()
    d = Department(institution_id=p.institution_id, **fields)
    db.add(d)
    db.flush()
    return d


def create_program(db: Session, p: Principal, fields: dict[str, Any]) -> Program:
    from app.controllers.permissions import can_on_department

    dept = db.get(Department, fields["department_id"])
    if dept is None or dept.institution_id != p.institution_id or not can_on_department(p, "course.manage", dept.id):
        raise PermissionDenied()
    pr = Program(institution_id=p.institution_id, **fields)
    db.add(pr)
    db.flush()
    return pr


def create_cohort(db: Session, p: Principal, fields: dict[str, Any]) -> Cohort:
    prog = db.get(Program, fields["program_id"])
    if prog is None or prog.institution_id != p.institution_id:
        raise NotFound()
    c = Cohort(institution_id=p.institution_id, **fields)
    db.add(c)
    db.flush()
    return c


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def create_course(db: Session, p: Principal, fields: dict[str, Any]) -> Course:
    """A course in a department the caller manages, in a term that isn't archived."""
    from app.controllers.permissions import can_on_department

    dept = db.get(Department, fields["department_id"])
    term = db.get(Term, fields["term_id"])
    if dept is None or term is None or dept.institution_id != p.institution_id:
        raise NotFound()
    if not can_on_department(p, "course.manage", dept.id):
        raise PermissionDenied()
    if term.status == "archived":
        raise ValidationFailed("You can't add courses to an archived term.")
    c = Course(institution_id=p.institution_id, **fields)
    db.add(c)
    db.flush()
    return c


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def create_section(
    db: Session,
    p: Principal,
    course_id: uuid.UUID,
    code: str,
    cohort_id: uuid.UUID | None,
    schedule: list[dict[str, Any]],
) -> Section:
    from app.controllers.permissions import can_on_department

    c = db.get(Course, course_id)
    if c is None or c.institution_id != p.institution_id:
        raise NotFound()
    if not can_on_department(p, "course.manage", c.department_id):
        raise PermissionDenied()
    s = Section(course_id=c.id, code=code, cohort_id=cohort_id, schedule=schedule)
    db.add(s)
    db.flush()
    return s


# ==================================================================================================
# F5 / FR-05 — Assessment and Deadline Creation
# ==================================================================================================


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
# Feature F9 / FR-09 — Project Milestones (Owner: Member 2)
# Feature F10 / FR-10 — Task Effort Estimation (Owner: Member 3)
# Academic rules: effective due date and late-penalty evaluation.
#
# Effective due date (per student)
#     effective_due = max(assessment.due_at, override.due_at) if an override
#     (approved extension or accommodation) exists, else assessment.due_at.
#     Taking the max means a later class-wide reschedule never makes an
#     extended student worse off.
#
# Late evaluation (delta = submitted_at - effective_due)
#     delta <= 0                      -> on time
#     0 < delta <= grace              -> on time (within grace), no penalty
#     mode no_late | grace_only       -> refused after grace
#     mode per_day:
#         hard_cutoff_hours set and delta > cutoff  -> refused
#         late_days = ceil((delta - grace) / 24h)
#         penalty   = min(late_days * percent_per_day, max_deduction_percent)
#     Hard cutoff is measured from the effective due date.
#
# Assessment use cases: create, edit/reschedule (confirmed), publish with
# pre-publish clash/workload warnings, scheduled publication, submissions,
# grading, penalty waivers, effort reporting, milestones.


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
def assessments_create(db: Session, p: Principal, body: AssessmentIn) -> Assessment:
    ctx = section_ctx(db, body.section_id)
    if ctx.institution_id != p.institution_id or not can_on_section(p, "assessment.create", ctx):
        raise PermissionDenied()
    section = db.get(Section, body.section_id)
    assert section is not None
    ensure_writable(db, section)
    data = body.model_dump(exclude={"late_policy"})
    a = Assessment(institution_id=p.institution_id, created_by=p.id, state="draft", **data)
    db.add(a)
    _apply_policy(db, a, body.late_policy)
    db.flush()
    db.add(WorkloadEstimate(assessment_id=a.id, source="instructor", hours=a.estimated_effort_hours, created_by=p.id))
    record(
        db,
        "academic.assessment_created",
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="assessment",
        target_id=a.id,
        ip=p.ip,
        summary=f"Assessment '{a.title}' created",
    )
    return a


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
def assessments_update(db: Session, p: Principal, a: Assessment, body: AssessmentPatch) -> dict[str, Any]:
    require_staff(db, p, a, "assessment.update")
    section = db.get(Section, a.section_id)
    assert section is not None
    ensure_writable(db, section)
    if body.expected_version != a.version:
        raise Conflict(
            "Someone else changed this assessment. Reload it and apply your edits again.", code="VERSION_CONFLICT"
        )
    changes = body.model_dump(
        exclude_unset=True, exclude={"expected_version", "confirm_reschedule", "confirm_warnings", "late_policy"}
    )
    new_due = changes.get("due_at")
    rescheduling = new_due is not None and new_due != a.due_at and a.state in ("published", "scheduled")
    release = changes.get("release_at", a.release_at)
    if release and release >= changes.get("due_at", a.due_at):
        raise ValidationFailed("The release date must be before the due date.")
    if rescheduling:
        assert new_due is not None
        if not body.confirm_reschedule:
            raise AppError(
                "Students will be notified of the new due date. Confirm to reschedule.",
                code="RESCHEDULE_CONFIRMATION_REQUIRED",
                status_code=409,
                details={"old_due_at": a.due_at.isoformat(), "new_due_at": new_due.isoformat()},
            )
        warnings = prepublish_warnings(db, a, new_due)
        if warnings and not body.confirm_warnings:
            raise AppError(
                "The new date clashes or overloads students. Review the warnings.",
                code="PUBLISH_WARNINGS",
                status_code=409,
                details={"warnings": warnings, "suggestions": suggest_dates(db, a)},
            )
    old_due = a.due_at
    if "estimated_effort_hours" in changes and changes["estimated_effort_hours"] != a.estimated_effort_hours:
        db.add(
            WorkloadEstimate(
                assessment_id=a.id, source="instructor", hours=changes["estimated_effort_hours"], created_by=p.id
            )
        )
    for k, v in changes.items():
        setattr(a, k, v)
    _apply_policy(db, a, body.late_policy)
    a.version += 1
    if rescheduling:
        course = _assessments_course(db, a)
        for st in _students(db, a.section_id):
            notify(
                db,
                st,
                "assessment_rescheduled",
                {
                    "title": a.title,
                    "course": course.code,
                    "old_when": format_when(old_due, st.timezone),
                    "when": format_when(a.due_at, st.timezone),
                },
                data={"assessment_id": str(a.id)},
                idempotency_key=f"resched:{a.id}:{a.version}:{st.id}",
            )
        record(
            db,
            "academic.assessment_rescheduled",
            category="academic",
            actor_id=p.id,
            institution_id=p.institution_id,
            target_type="assessment",
            target_id=a.id,
            ip=p.ip,
            summary=f"Due date changed for '{a.title}'",
            meta={"old_due_at": old_due.isoformat(), "new_due_at": a.due_at.isoformat()},
        )
    else:
        record(
            db,
            "academic.assessment_updated",
            category="academic",
            actor_id=p.id,
            institution_id=p.institution_id,
            target_type="assessment",
            target_id=a.id,
            ip=p.ip,
            summary=f"Assessment '{a.title}' edited",
            meta={"fields": sorted(changes)},
        )
    db.flush()
    return {"rescheduled": rescheduling}


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
def assessments_publish(
    db: Session, p: Principal, a: Assessment, publish_at: datetime | None, confirm: bool
) -> list[dict[str, Any]]:
    require_staff(db, p, a, "assessment.publish")
    section = db.get(Section, a.section_id)
    assert section is not None
    ensure_writable(db, section)
    if a.state in ("published", "canceled"):
        raise Conflict(f"This assessment is already {a.state}.", code="INVALID_STATE")
    warnings = prepublish_warnings(db, a)
    if warnings and not confirm:
        raise AppError(
            "Publishing this date clashes or overloads students. Review the warnings, "
            "pick another date, or publish anyway.",
            code="PUBLISH_WARNINGS",
            status_code=409,
            details={"warnings": warnings, "suggestions": suggest_dates(db, a)},
        )
    now = utcnow()
    if publish_at and publish_at > now:
        a.state, a.publish_at = "scheduled", publish_at
    else:
        _do_publish(db, a, now)
    record(
        db,
        "academic.assessment_published" if a.state == "published" else "academic.assessment_scheduled",
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="assessment",
        target_id=a.id,
        ip=p.ip,
        summary=f"'{a.title}' {a.state}",
        meta={"warnings_acknowledged": [w["code"] for w in warnings]},
    )
    db.flush()
    return warnings


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
def _do_publish(db: Session, a: Assessment, now: datetime) -> None:
    a.state, a.published_at = "published", now
    course = _assessments_course(db, a)
    for st in _students(db, a.section_id):
        notify(
            db,
            st,
            "assessment_published",
            {"title": a.title, "kind": a.kind, "course": course.code, "when": format_when(a.due_at, st.timezone)},
            data={"assessment_id": str(a.id)},
            idempotency_key=f"published:{a.id}:{st.id}",
        )


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
def publish_scheduled(db: Session, now: datetime | None = None) -> int:
    """Job: publish assessments whose publish_at has passed. Idempotent."""
    now = now or utcnow()
    rows = db.scalars(
        select(Assessment)
        .where(Assessment.state == "scheduled", Assessment.publish_at <= now)
        .with_for_update(skip_locked=True, of=Assessment)
    ).all()
    for a in rows:
        _do_publish(db, a, now)
    return len(rows)


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
def cancel(db: Session, p: Principal, a: Assessment, reason: str) -> None:
    require_staff(db, p, a, "assessment.update")
    if a.state == "canceled":
        return
    a.state, a.canceled_at = "canceled", utcnow()
    a.version += 1
    record(
        db,
        "academic.assessment_canceled",
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="assessment",
        target_id=a.id,
        ip=p.ip,
        summary=f"'{a.title}' canceled",
        meta={"reason": reason},
    )


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
# Feature F13 / FR-13 — Deadline Clash and Overload Detection (Owner: Member 3)
def prepublish_warnings(db: Session, a: Assessment, due_at: datetime | None = None) -> list[dict[str, Any]]:
    students = section_students(db, a.section_id)
    warnings: list[dict[str, Any]] = []
    for h in workload_find_clashes(db, a, due_at, students):
        warnings.append(
            {
                "code": "CLASH",
                "message": f"{h.affected_students} students also have {h.course_code} {h.title} due within a day.",
                "why": "A clash is two or more major assessments for the same students on one day or within 24 hours.",
                "assessment_id": str(h.assessment_id),
                "due_at": h.due_at.isoformat(),
                "affected_students": h.affected_students,
            }
        )
    over = overload_preview(db, a, due_at, students)
    if over["overloaded"]:
        warnings.append(
            {
                "code": "OVERLOAD",
                "message": f"{over['overloaded']} students would be overloaded that week.",
                "why": "Overloaded means estimated work is more than the hours a student has available.",
                "affected_students": over["overloaded"],
            }
        )
    return warnings


# Every function here returns the JSON shape one WorkloadHub screen renders (see
# frontend/src/types/index.ts). Reads are scoped with the same section/capability rules as the rest
# of this file, and every write delegates to the controller above that already owns the rule, so
# the web UI can't do anything the core API wouldn't allow. In these shapes a "course id" is a
# SECTION id: sections are what students enrol in and staff are assigned to.


# ------------------------------------------------------------------- assignments and submissions
def _assessment_rows(db: Session, p: Principal) -> list[tuple[Assessment, Section]]:
    ids = list(db.scalars(readable_section_ids_stmt(p, "assessment.read")))
    if not ids:
        return []
    staff = set(db.scalars(section_ids_stmt(p, "assessment.read")))
    rows = db.execute(
        select(Assessment, Section)
        .join(Section, Section.id == Assessment.section_id)
        .where(Assessment.section_id.in_(ids), Assessment.canceled_at.is_(None))
        .order_by(Assessment.due_at)
    ).all()
    # Students only ever see published work; staff see drafts and scheduled items too.
    return [(a, s) for a, s in rows if a.state == "published" or s.id in staff]


def _assignment_out(db: Session, p: Principal, a: Assessment, sec: Section, now: datetime) -> dict[str, Any]:
    c = sec.course
    sub = db.scalar(select(Submission).where(Submission.assessment_id == a.id, Submission.student_id == p.id))
    due = effective_due(db, a, p.id)
    ext = db.scalar(
        select(ExtensionRequest.approved_due_at).where(
            ExtensionRequest.assessment_id == a.id,
            ExtensionRequest.student_id == p.id,
            ExtensionRequest.status == "approved",
        )
    )
    lines = [ln.strip(" -•*\t") for ln in (a.description or "").splitlines() if ln.strip()]
    if sub is not None and sub.grade is not None:
        status = "graded"
    elif sub is not None:
        status = "submitted"
    elif due < now:
        status = "overdue"
    else:
        status = "pending"
    out: dict[str, Any] = {
        "id": str(a.id),
        "courseId": str(sec.id),
        "courseCode": c.code,
        "courseName": c.title,
        "courseColor": c.color,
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
        "publishedAt": _iso(a.published_at or a.release_at or a.created_at),
        "dueAt": _iso(due),
        "status": status,
        "priority": _priority(float(a.weight), due, sub is not None, now),
        "difficulty": _difficulty(a.difficulty, float(a.estimated_effort_hours)),
        "latePolicy": _late_text(a.late_policy),
        "submissionType": a.submission_type,
    }
    if ext is not None:
        out["extendedDeadline"] = _iso(ext)
    if sub is not None:
        out.update(
            submissionId=str(sub.id),
            submittedAt=_iso(sub.submitted_at),
            lateByHours=max(0, round((sub.submitted_at - sub.effective_due_at).total_seconds() / 3600, 1))
            if sub.is_late
            else 0,
            penaltyApplied=0 if sub.waived else float(sub.penalty_percent),
        )
        if sub.grade is not None:
            out.update(
                grade=float(sub.grade.raw_score),
                adjustedMarks=float(sub.grade.adjusted_score),
                feedback=sub.grade.feedback,
            )
    return out


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
def ui_assignments(db: Session, p: Principal) -> list[dict[str, Any]]:
    now = utcnow()
    return [_assignment_out(db, p, a, s, now) for a, s in _assessment_rows(db, p)]


def ui_assignment(db: Session, p: Principal, assessment_id: uuid.UUID) -> dict[str, Any]:
    a = get(db, assessment_id)
    if not can_view(db, p, a):
        raise NotFound()
    return _assignment_out(db, p, a, db.get(Section, a.section_id), utcnow())  # type: ignore[arg-type]


def _assessment_ui_out(db: Session, a: Assessment, sec: Section, now: datetime) -> dict[str, Any]:
    if a.state == "published":
        status = "closed" if a.due_at < now else "published"
    else:
        status = "scheduled" if a.state == "scheduled" else "draft"
    return {
        "id": str(a.id),
        "courseId": str(sec.id),
        "courseCode": sec.course.code,
        "title": a.title,
        "type": UI_KIND.get(a.kind, a.kind),
        "dueAt": _iso(a.due_at),
        "estimatedHours": float(a.estimated_effort_hours),
        "maxMarks": float(a.max_marks),
        "weightage": float(a.weight),
        "submissionsCount": db.scalar(select(func.count()).where(Submission.assessment_id == a.id)) or 0,
        "totalStudents": db.scalar(
            select(func.count()).where(Enrollment.section_id == sec.id, Enrollment.status == "active")
        )
        or 0,
        "status": status,
        "latePolicy": _late_text(a.late_policy),
    }


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
def ui_assessments(db: Session, p: Principal) -> list[dict[str, Any]]:
    secs = list(db.scalars(section_ids_stmt(p, "assessment.read")))
    if not secs:
        return []
    now = utcnow()
    rows = db.execute(
        select(Assessment, Section)
        .join(Section, Section.id == Assessment.section_id)
        .where(Assessment.section_id.in_(secs), Assessment.canceled_at.is_(None))
        .order_by(Assessment.due_at)
    ).all()
    return [_assessment_ui_out(db, a, s, now) for a, s in rows]


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
def ui_create_assessment(db: Session, p: Principal, body: dict[str, Any]) -> dict[str, Any]:
    kind = {"project_milestone": "project"}.get(body.get("type", "assignment"), body.get("type", "assignment"))
    a = assessments_create(
        db,
        p,
        AssessmentIn(
            section_id=body["courseId"],
            kind=kind,
            title=body["title"],
            description=body.get("description") or "",
            due_at=body["dueAt"],
            weight=body.get("weightage") or 0,
            max_marks=body.get("maxMarks") or 100,
            estimated_effort_hours=body.get("estimatedHours") or 0,
            late_policy=UI_LATE_POLICIES.get(body.get("latePolicy") or "default"),
        ),
    )
    warnings: list[dict[str, Any]] = []
    if body.get("publish", True):
        warnings = assessments_publish(db, p, a, None, confirm=True)
    db.commit()
    out = _assessment_ui_out(db, a, db.get(Section, a.section_id), utcnow())  # type: ignore[arg-type]
    out["warnings"] = warnings
    return out


# ==================================================================================================
# F6 / FR-06 — Unified Deadline Calendar
# ==================================================================================================


# Feature F6 / FR-06 — Unified Deadline Calendar (Owner: Member 2)
def effective_due(db: Session, a: Assessment, student_id: uuid.UUID) -> datetime:
    ov = db.scalar(
        select(DueDateOverride.due_at).where(
            DueDateOverride.assessment_id == a.id, DueDateOverride.student_id == student_id
        )
    )
    return max(a.due_at, ov) if ov is not None else a.due_at


_UNSET: Any = object()


def student_status(
    db: Session,
    a: Assessment,
    student_id: uuid.UUID,
    now: datetime | None = None,
    *,
    sub: Any = _UNSET,
    due: datetime | None = None,
) -> str:
    """Pass `sub` (Submission or None) and `due` when already batch-loaded."""
    now = now or utcnow()
    if sub is _UNSET:
        sub = db.scalar(select(Submission).where(Submission.assessment_id == a.id, Submission.student_id == student_id))
    if sub:
        return "late" if sub.is_late else "submitted"
    due = due or effective_due(db, a, student_id)
    if now <= due:
        return "pending"
    res = evaluate_late(policy_for(db, a), due, now)
    return "overdue" if res.accepted else "missing"


def major(db: Session, a: Assessment) -> bool:
    return is_major(
        a.kind,
        float(a.weight),
        float(get_setting(db, a.institution_id, "clash.major_weight_min")),
        list(get_setting(db, a.institution_id, "clash.major_types")),
    )


# ------------------------------------------------------------------- calendar


# Feature F6 / FR-06 — Unified Deadline Calendar (Owner: Member 2)
def ui_calendar(db: Session, p: Principal) -> list[dict[str, Any]]:
    now = utcnow()
    out = [
        {
            "id": f"a-{x['id']}",
            "title": x["title"],
            "type": x["type"] if x["type"] != "study_session" else "assignment",
            "courseId": x["courseId"],
            "courseCode": x["courseCode"],
            "courseColor": x["courseColor"],
            "start": x["dueAt"],
            "allDay": False,
            "status": _event_status(datetime.fromisoformat(x["dueAt"]), x["status"] in ("submitted", "graded"), now),
            "description": x["description"],
        }
        for x in ui_assignments(db, p)
        if x["state"] == "published"
    ]
    # Scheduled exam sittings the caller may see.
    sec_ids = set(db.scalars(readable_section_ids_stmt(p, "assessment.read")))
    if p.has("exam.read") or sec_ids:
        stmt = (
            select(ExamSession, Assessment, Section)
            .join(Assessment, Assessment.id == ExamSession.assessment_id)
            .join(Section, Section.id == Assessment.section_id)
            .where(Assessment.institution_id == p.institution_id)
        )
        if not p.has("exam.read"):
            stmt = stmt.where(Assessment.section_id.in_(sec_ids))
        for es, a, sec in db.execute(stmt).all():
            out.append(
                {
                    "id": f"x-{es.id}",
                    "title": f"{sec.course.code} {a.title}",
                    "type": "exam",
                    "courseId": str(sec.id),
                    "courseCode": sec.course.code,
                    "courseColor": sec.course.color,
                    "start": _iso(es.starts_at),
                    "end": _iso(es.starts_at + timedelta(minutes=es.duration_minutes)),
                    "allDay": False,
                    "status": "upcoming" if es.starts_at > now else "submitted",
                    "location": es.room,
                }
            )
    if p.has("studyplan.manage"):
        for b in db.scalars(
            select(StudyBlock).where(StudyBlock.student_id == p.id, StudyBlock.end_at >= now - timedelta(days=14))
        ):
            a = db.get(Assessment, b.assessment_id) if b.assessment_id else None
            sec = db.get(Section, a.section_id) if a else None
            out.append(
                {
                    "id": f"s-{b.id}",
                    "title": f"Study: {a.title}" if a else "Study block",
                    "type": "study_session",
                    "courseId": str(sec.id) if sec else "",
                    "courseCode": sec.course.code if sec else "",
                    "courseColor": sec.course.color if sec else "#64748b",
                    "start": _iso(b.start_at),
                    "end": _iso(b.end_at),
                    "allDay": False,
                    "status": "upcoming",
                }
            )
    # F6: a Parent/Guardian sees the linked student's deadlines (when the student shares them).
    out += guardian_calendar_events(db, p, now)
    out.sort(key=lambda e: e["start"] or "")
    return out


# Views keep HTTP concerns (parameters, paging, response schemas). The rules about *what* a caller may
# see and how lists are filtered live here, beside the rest of the business logic.


# Feature F6 / FR-06 — Unified Deadline Calendar (Owner: Member 2)
def calendar_events(
    db: Session,
    p: Principal,
    start: datetime,
    end: datetime,
    *,
    course_id: uuid.UUID | None = None,
    kind: str | None = None,
    status: str | None = None,
    priority: str | None = None,
) -> list[dict[str, Any]]:
    """Unified calendar (F6): assessments at each student's effective due date, milestones and study blocks.
    Students: published items in enrolled sections. Staff: any state in their sections. Registrar
    (exam.read): published exams across the institution."""
    from app.controllers.permissions import readable_section_ids_stmt

    if start.tzinfo is None or end.tzinfo is None:
        raise ValidationFailed("Include a time zone offset in start and end.")
    if end <= start or end - start > timedelta(days=100):
        raise ValidationFailed("Choose a range of up to 100 days.")
    stmt = join_section_course(select(Assessment, Course.code)).where(
        Assessment.canceled_at.is_(None),
        Assessment.due_at >= start - timedelta(days=30),
        Assessment.due_at < end,
    )
    visible = Assessment.section_id.in_(readable_section_ids_stmt(p, "assessment.read")) & (
        Assessment.section_id.in_(section_ids_stmt(p, "assessment.read")) | (Assessment.state == "published")
        if p.has("assessment.read")
        else Assessment.state == "published"
    )
    if p.has("exam.read"):
        visible = visible | (
            (Assessment.institution_id == p.institution_id)
            & (Assessment.kind == "exam")
            & (Assessment.state == "published")
        )
    stmt = stmt.where(visible)
    if course_id:
        stmt = stmt.where(Section.course_id == course_id)
    if kind:
        stmt = stmt.where(Assessment.kind == kind)
    events: list[dict[str, Any]] = []
    is_student = p.has_self("self.read")
    rows = db.execute(stmt).all()
    overrides = overrides_for_student(db, p.id, [a.id for a, _ in rows]) if is_student else {}
    subs = (
        {
            x.assessment_id: x
            for x in db.scalars(
                select(Submission).where(
                    Submission.student_id == p.id, Submission.assessment_id.in_([a.id for a, _ in rows])
                )
            )
        }
        if is_student and rows
        else {}
    )
    for a, code in rows:
        due = max(a.due_at, overrides[a.id]) if a.id in overrides else a.due_at
        if not (start <= due < end):
            continue
        st = student_status(db, a, p.id, sub=subs.get(a.id), due=due) if is_student else a.state
        prio = "high" if major(db, a) else "normal"
        if status and st != status:
            continue
        if priority and prio != priority:
            continue
        events.append(
            {
                "id": str(a.id),
                "source": "assessment",
                "title": a.title,
                "course_code": code,
                "kind": a.kind,
                "start": due,
                "end": None,
                "status": st,
                "priority": prio,
                "section_id": a.section_id,
            }
        )
        for m in a.milestones:
            if start <= m.due_at < end and not status:
                events.append(
                    {
                        "id": str(m.id),
                        "source": "milestone",
                        "title": m.title,
                        "course_code": code,
                        "kind": "milestone",
                        "start": m.due_at,
                        "end": None,
                        "status": None,
                        "priority": "normal",
                        "section_id": a.section_id,
                    }
                )
    if is_student and not (status or kind or priority):
        for b in db.scalars(
            select(StudyBlock).where(
                StudyBlock.student_id == p.id, StudyBlock.start_at < end, StudyBlock.end_at > start
            )
        ):
            events.append(
                {
                    "id": str(b.id),
                    "source": "study_block",
                    "title": "Study block",
                    "course_code": None,
                    "kind": "study",
                    "start": b.start_at,
                    "end": b.end_at,
                    "status": b.status,
                    "priority": "normal",
                }
            )
    return sorted(events, key=lambda e: e["start"])


# Closes the gaps between the agreed feature table (actors per feature) and the code, so every actor
# listed for a feature can complete its part of the workflow:
#
# - F6  Parent/Guardian sees the linked student's deadlines on the calendar (only the "deadlines" field).
# - F7  Academic Advisor (advisees) and Help Desk (disputed requests) add a *recorded review* to an
#       extension request. Deciding stays with instructors/coordinators (`extension.approve`).
# - F8  Course Coordinator configures an assessment's late policy (`latepolicy.manage`) and may waive.
# - F16 Academic Advisor compares an advisee's logged time with their estimates (consent: "detail").
# - F17 Registrar gets reminders for upcoming exam sittings; Help Desk for tickets nearing their target.
# - F18 Escalations also reach the section's TAs and linked guardians ("submission_status" field).
# - F23 Advisor and Parent/Guardian export one student's progress report (`report.export_student`).


# ---------------------------------------------------------------- F6: guardian calendar


# Feature F6 / FR-06 — Unified Deadline Calendar (Owner: Member 2)
def guardian_calendar_events(db: Session, p: Principal, now: datetime) -> list[dict[str, Any]]:
    """F6 — Unified Deadline Calendar for a Parent/Guardian: the linked students' published deadlines,
    only when the link (and the institution's ceiling) permits the "deadlines" field."""
    if not p.has("guardian.read_linked"):
        return []
    out: list[dict[str, Any]] = []
    links = db.scalars(active_guardian_links(p.id)).all()
    for link in links:
        fields = guardian_fields(db, p, link.student_id)
        if not fields or "deadlines" not in fields:
            continue
        student = db.get(User, link.student_id)
        if student is None:
            continue
        items = student_items(db, student, now - timedelta(days=30), now + timedelta(days=120))
        for it in items:
            if it.source != "assessment":
                continue
            a = db.get(Assessment, it.id)
            sec = db.get(Section, a.section_id) if a else None
            out.append(
                {
                    "id": f"g-{student.id.hex[:8]}-{it.id}",
                    "title": f"{student.full_name.split(' ')[0]}: {it.title}",
                    "type": it.kind if it.kind in ("assignment", "quiz", "exam", "project") else "assignment",
                    "courseId": str(sec.id) if sec else "",
                    "courseCode": it.course_code,
                    "courseColor": sec.course.color if sec else "#64748b",
                    "start": _iso(it.due_at),
                    "allDay": False,
                    # Submission status is a separate guardian field; without it the event stays neutral.
                    "status": _event_status(it.due_at, it.submitted, now)
                    if "submission_status" in fields
                    else ("upcoming" if it.due_at > now else "submitted"),
                    "description": f"Deadline for {student.full_name}",
                }
            )
    return out


# ==================================================================================================
# F7 / FR-07 — Deadline Extension Workflow
# ==================================================================================================


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
def extension_stats(db: Session, p: Principal, f: Filters) -> dict[str, Any]:
    tz = zone(institution_timezone(db, p.institution_id))
    sections = scoped_sections(db, p, f)
    min_n = int(get_setting(db, p.institution_id, "analytics.min_cohort_size"))
    if not sections:
        return {"suppressed": True, "cohort_size": 0}
    rows = db.scalars(
        select(ExtensionRequest)
        .join(Assessment, Assessment.id == ExtensionRequest.assessment_id)
        .where(
            Assessment.section_id.in_(sections),
            ExtensionRequest.created_at >= datetime.combine(f.date_from, time(0), tzinfo=tz),
            ExtensionRequest.created_at < datetime.combine(f.date_to, time(0), tzinfo=tz),
        )
    ).all()
    students = len({r.student_id for r in rows})
    by_status: dict[str, int] = defaultdict(int)
    for r in rows:
        by_status[r.status] += 1
    decided = [r for r in rows if r.status in ("approved", "rejected") and r.decided_at]
    turn = [(r.decided_at - r.created_at).total_seconds() / 3600 for r in decided if r.decided_at]
    sup = students < min_n
    approved = by_status.get("approved", 0)
    return {
        "suppressed": sup,
        "cohort_size": students,
        "total": None if sup else len(rows),
        "by_status": None if sup else dict(by_status),
        "approval_rate": None
        if sup
        else {"numerator": approved, "denominator": len(decided), "value": _rate(approved, len(decided))},
        "turnaround_hours": None
        if sup
        else {"median": percentile(turn, 50), "p90": percentile(turn, 90), "n": len(turn)},
    }


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
# Extension workflow.
#
# requested --instructor approve--> approved            (short requests)
# requested --instructor approve--> pending_coordinator (longer than
#           `extensions.coordinator_threshold_days`) --coordinator--> approved
# requested|pending_coordinator --reject--> rejected
# requested|pending_coordinator --counter--> countered --student accept--> approved
#                                                      --student decline--> rejected
# open states --student--> withdrawn
#
# Every decision needs a comment and is appended to the history. Approval
# writes a student-only DueDateOverride, which shifts reminders, workload and
# the late-penalty calculation for that student only.


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
def _extensions_event(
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


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
def request(
    db: Session, p: Principal, a: Assessment, reason: str, requested_due: datetime, file_ids: list[uuid.UUID]
) -> ExtensionRequest:
    if not (p.has_self("extension.request") and is_enrolled(db, p.id, a.section_id)):
        raise PermissionDenied()
    if a.state != "published" or a.canceled_at is not None:
        raise Conflict("You can only request extensions for published assessments.")
    if db.scalar(
        select(ExtensionRequest.id).where(
            ExtensionRequest.assessment_id == a.id,
            ExtensionRequest.student_id == p.id,
            ExtensionRequest.status.in_(OPEN_STATES),
        )
    ):
        raise Conflict("You already have an open extension request for this assessment.", code="EXTENSION_ALREADY_OPEN")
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
    _extensions_event(req, p, "student", "requested", "", requested_due)
    db.flush()
    course = _extensions_course(db, a)
    recipients = _section_staff(db, a.section_id, "instructor")
    if req.notify_advisor:
        recipients += list(
            db.scalars(
                select(User)
                .join(AdvisorAssignment, AdvisorAssignment.advisor_id == User.id)
                .where(AdvisorAssignment.student_id == p.id, AdvisorAssignment.active.is_(True))
            )
        )
    for r in recipients:
        notify(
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
    record(
        db,
        "academic.extension_requested",
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="extension",
        target_id=req.id,
        ip=p.ip,
        summary="Extension requested",
    )
    return req


def _finalize(db: Session, actor: Principal | None, req: ExtensionRequest, due: datetime) -> None:
    a = db.get(Assessment, req.assessment_id)
    assert a is not None
    req.status, req.approved_due_at, req.decided_at = "approved", due, utcnow()
    ov = db.scalar(
        select(DueDateOverride).where(
            DueDateOverride.assessment_id == a.id, DueDateOverride.student_id == req.student_id
        )
    )
    if ov is None:
        ov = DueDateOverride(assessment_id=a.id, student_id=req.student_id)
        db.add(ov)
    ov.due_at, ov.source, ov.extension_id = due, "extension", req.id
    ov.created_by = actor.id if actor else None


def _notify_student(db: Session, req: ExtensionRequest, comment: str) -> None:
    a = db.get(Assessment, req.assessment_id)
    student = db.get(User, req.student_id)
    assert a is not None and student is not None
    label = {"approved": "approved", "rejected": "not approved", "countered": "answered with a new date"}[req.status]
    notify(
        db,
        student,
        "extension_decision",
        {"title": a.title, "decision_label": label, "comment": comment},
        data={"extension_id": str(req.id)},
        idempotency_key=f"extdec:{req.id}:{len(req.events)}",
    )


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
def decide(
    db: Session, p: Principal, req: ExtensionRequest, action: str, comment: str, counter_due: datetime | None
) -> ExtensionRequest:
    # Row lock + re-read: two reviewers deciding at once are serialized and the
    # second sees the first decision (then gets INVALID_STATE), so conflicting
    # decisions can't both commit.
    db.refresh(req, with_for_update={"of": ExtensionRequest})
    a = db.get(Assessment, req.assessment_id)
    assert a is not None
    ctx = section_ctx(db, a.section_id)
    if req.status == "requested":
        if not can_on_section(p, "extension.approve", ctx):
            raise PermissionDenied()
        role = "instructor"
    elif req.status == "pending_coordinator":
        if not can_on_section(p, "extension.coordinate", ctx):
            raise PermissionDenied("This request needs a course coordinator's decision.")
        role = "coordinator"
    else:
        raise Conflict(f"This request is already {STATUS_LABEL[req.status].lower()}.", code="INVALID_STATE")
    if len(comment.strip()) < 5:
        raise ValidationFailed("Add a comment of at least 5 characters.", code="COMMENT_REQUIRED")
    if action == "counter":
        assert counter_due is not None
        if counter_due <= req.original_due_at:
            raise ValidationFailed("The offered date must be after the current due date.")
        req.status, req.counter_due_at = "countered", counter_due
        _extensions_event(req, p, role, "countered", comment, counter_due)
    elif action == "reject":
        req.status, req.decided_at = "rejected", utcnow()
        _extensions_event(req, p, role, "rejected", comment)
    elif action == "approve":
        if role == "instructor" and req.requires_coordinator:
            req.status = "pending_coordinator"
            _extensions_event(req, p, role, "approved_pending_coordinator", comment, req.requested_due_at)
        else:
            _finalize(db, p, req, req.requested_due_at)
            _extensions_event(req, p, role, "approved", comment, req.requested_due_at)
    if req.status in ("approved", "rejected", "countered"):
        _notify_student(db, req, comment)
    record(
        db,
        f"academic.extension_{action}",
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="extension",
        target_id=req.id,
        ip=p.ip,
        summary=f"Extension {req.status} by {role}",
        meta={"comment": comment[:300]},
    )
    db.flush()
    return req


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
def respond_counter(db: Session, p: Principal, req: ExtensionRequest, accept: bool, comment: str) -> ExtensionRequest:
    if req.student_id != p.id:
        raise PermissionDenied()
    db.refresh(req, with_for_update={"of": ExtensionRequest})
    if req.status != "countered":
        raise Conflict("There's no offered date to respond to.", code="INVALID_STATE")
    assert req.counter_due_at is not None
    if accept:
        _finalize(db, p, req, req.counter_due_at)
        _extensions_event(req, p, "student", "accepted_counter", comment, req.counter_due_at)
    else:
        req.status, req.decided_at = "rejected", utcnow()
        _extensions_event(req, p, "student", "declined_counter", comment)
    record(
        db,
        "academic.extension_counter_" + ("accepted" if accept else "declined"),
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="extension",
        target_id=req.id,
        ip=p.ip,
        summary="Student responded to offered date",
    )
    db.flush()
    return req


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
def withdraw(db: Session, p: Principal, req: ExtensionRequest) -> ExtensionRequest:
    if req.student_id != p.id:
        raise PermissionDenied()
    db.refresh(req, with_for_update={"of": ExtensionRequest})  # races with a reviewer's decision
    if req.status not in OPEN_STATES:
        raise Conflict("Only open requests can be withdrawn.", code="INVALID_STATE")
    req.status, req.decided_at = "withdrawn", utcnow()
    _extensions_event(req, p, "student", "withdrawn")
    record(
        db,
        "academic.extension_withdrawn",
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="extension",
        target_id=req.id,
        ip=p.ip,
        summary="Extension request withdrawn",
    )
    db.flush()
    return req


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
def dispute(db: Session, p: Principal, req: ExtensionRequest, comment: str) -> ExtensionRequest:
    if req.student_id != p.id:
        raise PermissionDenied()
    if req.status != "rejected":
        raise Conflict("You can only dispute a decision that wasn't approved.", code="INVALID_STATE")
    req.disputed = True
    _extensions_event(req, p, "student", "disputed", comment)
    record(
        db,
        "academic.extension_disputed",
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="extension",
        target_id=req.id,
        ip=p.ip,
        summary="Extension decision disputed",
    )
    db.flush()
    return req


# ---- model 7: extension demand (coordinator)


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
def extension_demand_features(
    db: Session, a: Assessment, tz: ZoneInfo, cache: dict[Any, Any]
) -> tuple[dict[str, Any], int]:
    students = sorted(_students_in(db, [a.section_id]))
    base = ml_mod.effort_features(db, a)
    due_local = a.due_at.astimezone(tz)
    ws = workload_math.week_start(due_local.date())
    start = datetime.combine(ws, datetime.min.time(), tzinfo=tz)
    end = start + timedelta(days=7)
    majors_total = 0
    if students:
        others = db.execute(
            select(Assessment, Enrollment.student_id)
            .join(Enrollment, Enrollment.section_id == Assessment.section_id)
            .where(
                Enrollment.student_id.in_(students),
                Enrollment.status == "active",
                Assessment.id != a.id,
                Assessment.state == "published",
                Assessment.due_at >= start,
                Assessment.due_at < end,
            )
        ).all()
        majors_total = sum(1 for o, _ in others if major(db, o))
    ratios = []
    for sid in students[:8]:
        key = (sid, ws)
        if key not in cache:
            u = db.get(User, sid)
            cache[key] = week_summary(db, u, ws)["ratio"] if u else None
        if cache[key] is not None:
            ratios.append(cache[key])
    feats = {
        "weight": base["weight"],
        "effort_hours": base["instructor_estimate"],
        "days_open": base["days_open"],
        "majors_same_week": majors_total / len(students) if students else 0.0,
        "load_ratio": float(np.mean(ratios)) if ratios else float("nan"),
        "due_weekend": 1.0 if due_local.weekday() >= 5 else 0.0,
        "kind": a.kind,
    }
    return feats, len(students)


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
def extension_demand_rule(f: dict[str, Any]) -> float:
    load = 0.0 if math.isnan(f["load_ratio"]) else f["load_ratio"]
    return 3.0 + 4.0 * f["majors_same_week"] + 6.0 * max(load - 1.0, 0.0)


# ------------------------------------------------------------------- extensions


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
def _extension_out(db: Session, r: ExtensionRequest) -> dict[str, Any]:
    a = db.get(Assessment, r.assessment_id)
    sec = db.get(Section, a.section_id) if a else None
    st = db.get(User, r.student_id)
    events = db.scalars(
        select(ExtensionEvent).where(ExtensionEvent.request_id == r.id).order_by(ExtensionEvent.at)
    ).all()
    names = {
        u.id: u.full_name
        for u in db.scalars(select(User).where(User.id.in_({e.actor_id for e in events if e.actor_id})))
    }
    files = [db.get(StoredFile, uuid.UUID(f)) for f in (r.file_ids or [])]
    doc = next((f for f in files if f is not None), None)
    reviewer = next(
        (
            e
            for e in reversed(events)
            if e.action in ("approve", "reject", "counter", "approved", "rejected", "countered")
        ),
        None,
    )
    return {
        "id": str(r.id),
        "assignmentId": str(r.assessment_id),
        "assignmentTitle": a.title if a else "",
        "courseId": str(sec.id) if sec else "",
        "courseCode": sec.course.code if sec else "",
        "studentId": str(r.student_id),
        "studentName": st.full_name if st else "",
        "originalDeadline": _iso(r.original_due_at),
        "requestedDeadline": _iso(r.requested_due_at),
        "approvedDeadline": _iso(r.approved_due_at or r.counter_due_at),
        "reason": r.reason,
        "supportingDocument": {"name": doc.original_name, "size": _file_size(doc.size_bytes)} if doc else None,
        "status": UI_EXT_STATUS.get(r.status, r.status),
        "stage": r.status,
        "submittedAt": _iso(r.created_at),
        "reviewedBy": names.get(reviewer.actor_id) if reviewer and reviewer.actor_id else None,
        "reviewedAt": _iso(r.decided_at),
        "comments": [
            {
                "author": names.get(e.actor_id, "System") if e.actor_id else "System",
                "role": e.actor_role,
                "text": e.comment,
                "at": _iso(e.at),
            }
            for e in events
            if e.comment
        ],
        "penaltyWaived": r.status == "approved",
        "history": [
            {
                "event": e.action.replace("_", " "),
                "at": _iso(e.at),
                "actor": names.get(e.actor_id, "System") if e.actor_id else "System",
            }
            for e in events
        ],
    }


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
def ui_extensions(db: Session, p: Principal) -> list[dict[str, Any]]:
    staff = list(db.scalars(section_ids_stmt(p, "extension.read")))
    if not staff and not p.has_self("extension.request"):
        raise PermissionDenied()
    cond = ExtensionRequest.student_id == p.id
    if staff:
        cond = or_(cond, Assessment.section_id.in_(staff))
    rows = db.scalars(
        select(ExtensionRequest)
        .join(Assessment, Assessment.id == ExtensionRequest.assessment_id)
        .where(cond, Assessment.institution_id == p.institution_id)
        .order_by(ExtensionRequest.created_at.desc())
        .limit(500)
    ).all()
    return [_extension_out(db, r) for r in rows]


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
def ui_advisee_extensions(db: Session, p: Principal) -> list[dict[str, Any]]:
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
    rows = db.scalars(
        select(ExtensionRequest)
        .where(
            ExtensionRequest.student_id.in_(ids),
            ExtensionRequest.status.in_(("requested", "pending_coordinator", "countered")),
        )
        .order_by(ExtensionRequest.created_at.desc())
    ).all()
    return [_extension_out(db, r) for r in rows if advisor_level(db, p, r.student_id) is not None]


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
def ui_create_extension(
    db: Session, p: Principal, assessment_id: uuid.UUID, reason: str, requested: datetime, file_ids: list[uuid.UUID]
) -> dict[str, Any]:
    a = get(db, assessment_id)
    r = request(db, p, a, reason, requested, file_ids)
    db.commit()
    return _extension_out(db, r)


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
def ui_review_extension(
    db: Session, p: Principal, request_id: uuid.UUID, decision: str, comment: str, approved: datetime | None
) -> dict[str, Any]:
    r = db.get(ExtensionRequest, request_id)
    if r is None:
        raise NotFound()
    action = {"approved": "approve", "rejected": "reject", "counter_offered": "counter"}[decision]
    r = decide(db, p, r, action, comment, approved if action == "counter" else None)
    db.commit()
    return _extension_out(db, r)


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
def ui_withdraw_extension(db: Session, p: Principal, request_id: uuid.UUID) -> dict[str, Any]:
    r = db.get(ExtensionRequest, request_id)
    if r is None:
        raise NotFound()
    r = withdraw(db, p, r)
    db.commit()
    return _extension_out(db, r)


# ---------------------------------------------------------------- F7: advisor / help-desk review


_REVIEW_LABEL = {"support": "supports the request", "oppose": "does not support the request", "info": "added context"}


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
def review_extension(
    db: Session, p: Principal, req: ExtensionRequest, recommendation: str, comment: str
) -> ExtensionRequest:
    """F7 — record an advisor/help-desk review on an extension request (event + audit) and tell the
    reviewing instructors and coordinators, who still make the decision."""
    if not can_review_extension(db, p, req):
        raise NotFound()
    if recommendation not in EXTENSION_REVIEW_RECOMMENDATIONS:
        raise ValidationFailed("Choose support, oppose or info.", code="INVALID_RECOMMENDATION")
    comment = comment.strip()
    if len(comment) < 5:
        raise ValidationFailed("Add a comment of at least 5 characters.", code="COMMENT_REQUIRED")
    role = "advisor" if advisor_level(db, p, req.student_id) is not None else "support"
    _extensions_event(req, p, role, "reviewed", f"[{recommendation}] {comment[:2000]}")
    record(
        db,
        "academic.extension_reviewed",
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="extension",
        target_id=req.id,
        ip=p.ip,
        summary=f"Extension request reviewed by {role}",
        meta={"recommendation": recommendation},
    )
    a = db.get(Assessment, req.assessment_id)
    if a is not None:
        sec = db.get(Section, a.section_id)
        student = db.get(User, req.student_id)
        reviewers = _section_staff(db, a.section_id, "instructor")
        if req.requires_coordinator or req.status == "pending_coordinator":
            reviewers += _section_staff(db, a.section_id, "coordinator")
        for r in {u.id: u for u in reviewers}.values():
            notify(
                db,
                r,
                "extension_reviewed",
                {
                    "title": a.title,
                    "course": sec.course.code if sec else "",
                    "student": student.full_name if student else "A student",
                    "reviewer": p.user.full_name,
                    "role": "Academic advisor" if role == "advisor" else "Help desk",
                    "recommendation": _REVIEW_LABEL[recommendation],
                },
                data={"extension_id": str(req.id)},
                idempotency_key=f"ext-review:{req.id}:{p.id}:{len(req.events)}",
            )
    db.flush()
    return req


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
def ui_advise_extension(db: Session, p: Principal, rid: uuid.UUID, recommendation: str, comment: str) -> dict[str, Any]:
    req = db.get(ExtensionRequest, rid)
    if req is None:
        raise NotFound()
    review_extension(db, p, req, recommendation, comment)
    db.commit()
    return _extension_out(db, req)


def ui_support_disputes(db: Session, p: Principal) -> list[dict[str, Any]]:
    """F7 — disputed extension decisions for the Help Desk workspace (institution only)."""
    p.require("extension.review")
    if not p.has("support.read"):
        raise PermissionDenied()
    rows = db.scalars(
        select(ExtensionRequest)
        .join(User, User.id == ExtensionRequest.student_id)
        .where(User.institution_id == p.institution_id, ExtensionRequest.disputed.is_(True))
        .order_by(ExtensionRequest.created_at.desc())
        .limit(100)
    ).all()
    return [_extension_out(db, r) for r in rows]


# ==================================================================================================
# F8 / FR-08 — Late Submission Policies
# ==================================================================================================


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
def evaluate_late(policy: PolicyValues, effective_due: datetime, submitted_at: datetime) -> LateResult:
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
    late_seconds = (delta - grace).total_seconds()
    days = max(1, math.ceil(late_seconds / 86400))
    penalty = min(days * policy.percent_per_day, policy.max_deduction_percent)
    return LateResult(True, True, days, round(penalty, 4), False)


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
def adjusted_score(raw: float | None, penalty_percent: float, waived: bool) -> float | None:
    if raw is None:
        return None
    if waived:
        return raw
    return round(raw * (1 - penalty_percent / 100.0), 4)


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
def policy_for(db: Session, a: Assessment) -> PolicyValues:
    if a.late_policy is not None:
        lp = a.late_policy
        return PolicyValues(
            lp.mode, lp.grace_minutes, lp.percent_per_day, lp.max_deduction_percent, lp.hard_cutoff_hours
        )
    from app.models.models import LatePolicy, Section

    section = db.get(Section, a.section_id)
    if section is not None:
        cache: dict[uuid.UUID, Any] = db.info.setdefault("course_policy_cache", {})
        if section.course_id not in cache:
            cache[section.course_id] = db.scalar(select(LatePolicy).where(LatePolicy.course_id == section.course_id))
        course_policy = cache[section.course_id]
        if course_policy is not None:
            return PolicyValues(
                course_policy.mode,
                course_policy.grace_minutes,
                course_policy.percent_per_day,
                course_policy.max_deduction_percent,
                course_policy.hard_cutoff_hours,
            )
    d: dict[str, Any] = get_setting(db, a.institution_id, "late.default_policy")
    return PolicyValues(
        d["mode"], d["grace_minutes"], d["percent_per_day"], d["max_deduction_percent"], d["hard_cutoff_hours"]
    )


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
def _apply_policy(db: Session, a: Assessment, lp: LatePolicyIn | None) -> None:
    if lp is None:
        return
    if a.late_policy is None:
        a.late_policy = LatePolicy(institution_id=a.institution_id, name=f"Policy for {a.title}"[:100])
    for k, v in lp.model_dump().items():
        setattr(a.late_policy, k, v)


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
def submit(db: Session, p: Principal, a: Assessment, body: str, file_id: uuid.UUID | None) -> Submission:
    if not (p.has_self("submission.create") and is_enrolled(db, p.id, a.section_id)):
        raise PermissionDenied()
    if a.state != "published" or a.canceled_at is not None:
        raise Conflict("This assessment isn't open for submissions.", code="NOT_OPEN")
    now = utcnow()
    if a.release_at and now < a.release_at:
        raise Conflict("This assessment hasn't been released yet.", code="NOT_RELEASED")
    if a.submission_type == "none":
        raise Conflict("This assessment doesn't take submissions here.", code="NO_SUBMISSION")
    due = effective_due(db, a, p.id)
    res = evaluate_late(policy_for(db, a), due, now)
    if not res.accepted:
        raise AppError(
            f"{res.reason} If you have a reason, request an extension.", code="LATE_NOT_ACCEPTED", status_code=409
        )
    sub = db.scalar(select(Submission).where(Submission.assessment_id == a.id, Submission.student_id == p.id))
    if sub is not None:
        if sub.graded_at is not None or now > due:
            raise Conflict("You've already submitted, and resubmission is closed.", code="RESUBMISSION_CLOSED")
    else:
        sub = Submission(assessment_id=a.id, student_id=p.id)
        db.add(sub)
    sub.submitted_at, sub.body, sub.file_id, sub.effective_due_at = now, body, file_id, due
    sub.is_late, sub.late_days, sub.penalty_percent = res.is_late, res.late_days, res.penalty_percent
    db.flush()
    record(
        db,
        "academic.submitted",
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="assessment",
        target_id=a.id,
        ip=p.ip,
        summary="Late submission" if res.is_late else "Submission received",
        meta={"late_days": res.late_days, "penalty_percent": res.penalty_percent},
    )
    return sub


def grade(db: Session, p: Principal, sub: Submission, raw: float, feedback: str = "") -> Submission:
    a = get(db, sub.assessment_id)
    require_staff(db, p, a, "submission.grade")
    if raw > a.max_marks:
        raise ValidationFailed(f"The score can't be more than {a.max_marks:g}.")
    # Serialize concurrent graders on the submission row; the unique
    # grades.submission_id constraint is the backstop.
    db.refresh(sub, with_for_update={"of": Submission})
    g = sub.grade
    first = g is None
    now = utcnow()
    adjusted = adjusted_score(raw, sub.penalty_percent, sub.waived)
    assert adjusted is not None
    if g is None:
        g = Grade(submission_id=sub.id, raw_score=raw, adjusted_score=adjusted, feedback=feedback, graded_at=now)
        sub.grade = g
    else:
        g.raw_score, g.adjusted_score, g.version = raw, adjusted, g.version + 1
        if feedback:
            g.feedback = feedback
        g.graded_at = now
    g.graded_by = p.id
    student = db.get(User, sub.student_id)
    assert student is not None
    if first:
        course = _assessments_course(db, a)
        notify(
            db,
            student,
            "grade_posted",
            {"title": a.title, "course": course.code},
            data={"assessment_id": str(a.id)},
            idempotency_key=f"grade:{sub.id}",
        )
        notify_guardians(
            db, student, "grade_posted", {"title": a.title, "course": course.code}, "grades", key=f"grade:{sub.id}"
        )
    record(
        db,
        "academic.graded",
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="submission",
        target_id=sub.id,
        ip=p.ip,
        summary="Grade recorded" if first else "Grade updated",
        meta={"raw": raw, "adjusted": adjusted},
    )
    db.flush()
    return sub


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
def waive(db: Session, p: Principal, sub: Submission, reason: str) -> Submission:
    a = get(db, sub.assessment_id)
    require_staff(db, p, a, "penalty.waive")
    if not sub.is_late:
        raise Conflict("This submission has no late penalty to waive.")
    if len(reason.strip()) < 5:
        raise ValidationFailed("Add a reason of at least 5 characters.", code="REASON_REQUIRED")
    sub.waived, sub.waiver_reason, sub.waived_by = True, reason.strip(), p.id
    if sub.grade is not None:
        new = adjusted_score(sub.grade.raw_score, sub.penalty_percent, True)
        assert new is not None
        sub.grade.adjusted_score = new
    record(
        db,
        "academic.penalty_waived",
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="submission",
        target_id=sub.id,
        ip=p.ip,
        summary="Late penalty waived",
        meta={"reason": reason, "penalty_percent": sub.penalty_percent},
    )
    db.flush()
    return sub


def _submission_out(db: Session, sub: Submission) -> dict[str, Any]:
    f = db.get(StoredFile, sub.file_id) if sub.file_id else None
    st = db.get(User, sub.student_id)
    status = "graded" if sub.grade is not None else "late" if sub.is_late else "submitted"
    return {
        "id": str(sub.id),
        "assignmentId": str(sub.assessment_id),
        "studentId": str(sub.student_id),
        "studentName": st.full_name if st else "",
        "submittedAt": _iso(sub.submitted_at),
        "fileName": f.original_name if f else "Text submission",
        "fileSize": _file_size(f.size_bytes) if f else "",
        "fileId": str(f.id) if f else None,
        "note": sub.body or None,
        "status": status,
        "grade": float(sub.grade.adjusted_score) if sub.grade is not None else None,
        "feedback": sub.grade.feedback if sub.grade is not None else None,
        "onTime": not sub.is_late,
    }


def ui_submissions(db: Session, p: Principal) -> list[dict[str, Any]]:
    staff = list(db.scalars(section_ids_stmt(p, "submission.read")))
    cond = Submission.student_id == p.id
    if staff:
        cond = or_(cond, Assessment.section_id.in_(staff))
    subs = db.scalars(
        select(Submission)
        .join(Assessment, Assessment.id == Submission.assessment_id)
        .where(cond, Assessment.institution_id == p.institution_id)
        .order_by(Submission.submitted_at.desc())
        .limit(1000)
    ).all()
    return [_submission_out(db, s) for s in subs]


def ui_submit(
    db: Session, p: Principal, assessment_id: uuid.UUID, note: str, file_id: uuid.UUID | None
) -> dict[str, Any]:
    a = get(db, assessment_id)
    if file_id is not None:
        f = db.get(StoredFile, file_id)
        if f is None or f.owner_id != p.id:
            raise ValidationFailed("Upload the file again, then submit.", code="FILE_NOT_FOUND")
    sub = submit(db, p, a, note, file_id)
    db.commit()
    return _submission_out(db, sub)


# ------------------------------------------------------------------- grading and assessments
def _queue_out(db: Session, sub: Submission, a: Assessment, code: str, can_grade: bool) -> dict[str, Any]:
    st = db.get(User, sub.student_id)
    f = db.get(StoredFile, sub.file_id) if sub.file_id else None
    return {
        "submissionId": str(sub.id),
        "assignmentId": str(a.id),
        "assignmentTitle": a.title,
        "courseCode": code,
        "studentId": str(sub.student_id),
        "studentName": st.full_name if st else "",
        "submittedAt": _iso(sub.submitted_at),
        "dueAt": _iso(sub.effective_due_at),
        "late": sub.is_late,
        "lateByHours": max(0, round((sub.submitted_at - sub.effective_due_at).total_seconds() / 3600, 1))
        if sub.is_late
        else 0,
        "penalty": 0 if sub.waived else float(sub.penalty_percent),
        "waived": bool(sub.waived),
        "waiverReason": sub.waiver_reason if sub.waived else None,
        "maxMarks": float(a.max_marks),
        "fileName": f.original_name if f else "Text submission",
        "fileId": str(f.id) if f else None,
        "note": sub.body or None,
        "status": "graded" if sub.grade is not None else "ungraded",
        "marks": float(sub.grade.raw_score) if sub.grade is not None else None,
        "adjustedMarks": float(sub.grade.adjusted_score) if sub.grade is not None else None,
        "feedback": sub.grade.feedback if sub.grade is not None else None,
        "gradedAt": _iso(sub.grade.graded_at) if sub.grade is not None else None,
        "canGrade": can_grade,
    }


def ui_grading_queue(db: Session, p: Principal) -> list[dict[str, Any]]:
    secs = list(db.scalars(section_ids_stmt(p, "submission.read")))
    if not secs:
        return []
    gradable = set(db.scalars(section_ids_stmt(p, "submission.grade")))
    rows = db.execute(
        join_section_course(
            select(Submission, Assessment, Course.code).join(Assessment, Assessment.id == Submission.assessment_id)
        )
        .where(Assessment.section_id.in_(secs))
        .order_by(Submission.submitted_at)
        .limit(1000)
    ).all()
    return [_queue_out(db, s, a, c, a.section_id in gradable) for s, a, c in rows]


def ui_grade(db: Session, p: Principal, submission_id: uuid.UUID, marks: float, feedback: str) -> dict[str, Any]:
    sub = db.get(Submission, submission_id)
    if sub is None:
        raise NotFound()
    grade(db, p, sub, marks, feedback)
    db.commit()
    db.refresh(sub)
    a = get(db, sub.assessment_id)
    return _queue_out(db, sub, a, db.get(Section, a.section_id).course.code, True)  # type: ignore[union-attr]


# ---------------------------------------------------------------- F8: coordinator late policy


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
def set_late_policy(db: Session, p: Principal, a: Assessment, lp: LatePolicyIn) -> Assessment:
    """F8 — configure the late-submission policy attached to an assessment. Instructors/TAs (assessment
    editors) and Course Coordinators (`latepolicy.manage`) may do this; before/after values are audited.
    Penalties of existing late submissions are recalculated by the normal grading path."""
    if not can_manage_late_policy(db, p, a):
        raise PermissionDenied()
    section = db.get(Section, a.section_id)
    assert section is not None
    ensure_writable(db, section)
    before = {k: getattr(a.late_policy, k) for k in LatePolicyIn.model_fields} if a.late_policy is not None else None
    _apply_policy(db, a, lp)
    a.version += 1
    record(
        db,
        "academic.late_policy_changed",
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="assessment",
        target_id=a.id,
        ip=p.ip,
        summary="Late policy changed",
        meta={"before": before, "after": lp.model_dump()},
    )
    db.flush()
    return a


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
def ui_late_submissions(db: Session, p: Principal, assessment_id: uuid.UUID) -> list[dict[str, Any]]:
    """F8 — late submissions of one assessment for staff who may waive (instructor, coordinator)."""
    a = get(db, assessment_id)
    require_staff(db, p, a, "penalty.waive")
    rows = db.execute(
        select(Submission, User.full_name)
        .join(User, User.id == Submission.student_id)
        .where(Submission.assessment_id == a.id, Submission.is_late.is_(True))
        .order_by(Submission.submitted_at)
    ).all()
    return [
        {
            "submissionId": str(s.id),
            "studentName": name,
            "submittedAt": _iso(s.submitted_at),
            "penaltyPercent": float(s.penalty_percent or 0),
            "waived": bool(s.waived),
            "waiverReason": s.waiver_reason or "",
        }
        for s, name in rows
    ]


# ==================================================================================================
# F9 / FR-09 — Project Milestones
# ==================================================================================================


# ---------------------------------------------------------------- milestones


# Feature F9 / FR-09 — Project Milestones (Owner: Member 2)
def _would_cycle(db: Session, milestone_id: uuid.UUID, deps: list[uuid.UUID]) -> bool:
    graph: dict[uuid.UUID, set[uuid.UUID]] = {}
    for m, d in db.execute(select(MilestoneDependency.milestone_id, MilestoneDependency.depends_on_id)):
        graph.setdefault(m, set()).add(d)
    graph[milestone_id] = set(deps)
    seen: set[uuid.UUID] = set()
    stack = list(deps)
    while stack:
        n = stack.pop()
        if n == milestone_id:
            return True
        if n in seen:
            continue
        seen.add(n)
        stack.extend(graph.get(n, ()))
    return False


# Feature F9 / FR-09 — Project Milestones (Owner: Member 2)
def upsert_milestone(
    db: Session, p: Principal, a: Assessment, body: MilestoneIn, milestone: Milestone | None = None
) -> Milestone:
    require_staff(db, p, a, "assessment.update")
    if a.kind != "project":
        raise ValidationFailed("Milestones are available for projects.")
    if body.due_at > a.due_at:
        raise ValidationFailed("A milestone must be due on or before the project's due date.")
    valid_ids = {m.id for m in a.milestones}
    if not set(body.depends_on) <= valid_ids:
        raise ValidationFailed("Dependencies must be milestones of the same project.")
    if milestone is None:
        milestone = Milestone(assessment_id=a.id, position=len(a.milestones))
        db.add(milestone)
    for k, v in body.model_dump(exclude={"depends_on"}).items():
        setattr(milestone, k, v)
    db.flush()
    if _would_cycle(db, milestone.id, body.depends_on):
        raise ValidationFailed("These dependencies would create a loop.", code="DEPENDENCY_CYCLE")
    db.query(MilestoneDependency).filter(MilestoneDependency.milestone_id == milestone.id).delete()
    for d in body.depends_on:
        db.add(MilestoneDependency(milestone_id=milestone.id, depends_on_id=d))
    db.flush()
    return milestone


# Feature F9 / FR-09 — Project Milestones (Owner: Member 2)
def milestone_timeline(db: Session, a: Assessment) -> list[dict[str, Any]]:
    deps: dict[uuid.UUID, list[uuid.UUID]] = {}
    ids = [m.id for m in a.milestones]
    if ids:
        for m, d in db.execute(
            select(MilestoneDependency.milestone_id, MilestoneDependency.depends_on_id).where(
                MilestoneDependency.milestone_id.in_(ids)
            )
        ):
            deps.setdefault(m, []).append(d)
    by_id = {m.id: m for m in a.milestones}
    out = []
    for m in sorted(a.milestones, key=lambda m: (m.due_at, m.position)):
        warnings = [
            f"Due before its dependency '{by_id[d].title}'."
            for d in deps.get(m.id, [])
            if d in by_id and by_id[d].due_at > m.due_at
        ]
        out.append(
            {
                "id": m.id,
                "title": m.title,
                "deliverable": m.deliverable,
                "due_at": m.due_at,
                "weight": m.weight,
                "progress": m.progress,
                "position": m.position,
                "depends_on": deps.get(m.id, []),
                "warnings": warnings,
            }
        )
    return out


# ==================================================================================================
# F10 / FR-10 — Task Effort Estimation
# ==================================================================================================


# Feature F10 / FR-10 — Task Effort Estimation (Owner: Member 3)
def report_effort(db: Session, p: Principal, sub: Submission, hours: float) -> Submission:
    if sub.student_id != p.id:
        raise PermissionDenied()
    log = db.scalar(select(EffortLog).where(EffortLog.student_id == p.id, EffortLog.assessment_id == sub.assessment_id))
    if log is None:
        db.add(EffortLog(student_id=p.id, assessment_id=sub.assessment_id, hours=hours, source="self_report"))
    else:
        log.hours = hours
    db.flush()
    return sub


# ---------------------------------------------------------------- student estimates (F10)


# Feature F10 / FR-10 — Task Effort Estimation (Owner: Member 3)
def my_estimate(db: Session, p: Principal, a: Assessment) -> dict[str, Any]:
    """The caller's own estimate for an assessment they're enrolled in, with history and the other sources."""
    if not (p.has_self("self.read") and is_enrolled(db, p.id, a.section_id)):
        raise PermissionDenied("Only students enrolled in this course have their own estimate.")
    rows = _estimate_rows(db, p.id, a.id)
    hist = [{"hours": r.hours, "note": r.note, "at": r.created_at} for r in rows]
    return {
        "assessment_id": a.id,
        "current": hist[0] if hist else None,
        "history": hist,
        "instructor_hours": float(a.estimated_effort_hours or 0),
        "reported_actual_hours": reported_effort(db, p.id, a.id),
        "timer_hours": round(logged_hours(db, p.id, a.id), 2),
    }


# Feature F10 / FR-10 — Task Effort Estimation (Owner: Member 3)
def set_my_estimate(db: Session, p: Principal, a: Assessment, hours: float, note: str) -> dict[str, Any]:
    """Records a new estimate or revision (history is kept). Advisory: the instructor's estimate and the
    workload engine are unchanged."""
    if not (p.has_self("self.read") and is_enrolled(db, p.id, a.section_id)):
        raise PermissionDenied("Only students enrolled in this course can estimate it.")
    if a.state != "published" or a.canceled_at is not None:
        raise Conflict("You can estimate published assessments only.", code="NOT_PUBLISHED")
    rows = _estimate_rows(db, p.id, a.id)
    if rows and rows[0].hours == hours and rows[0].note == note.strip():
        return my_estimate(db, p, a)  # unchanged: no new history row
    # Wall-clock time (not the transaction start), so revisions always sort newest first.
    db.add(
        StudentEstimate(assessment_id=a.id, student_id=p.id, hours=hours, note=note.strip()[:300], created_at=utcnow())
    )
    db.flush()
    return my_estimate(db, p, a)


# Feature F10 / FR-10 — Task Effort Estimation (Owner: Member 3)
def estimate_summary(db: Session, p: Principal, a: Assessment) -> dict[str, Any]:
    """Staff view: aggregate of students' current estimates, suppressed for small groups; no names."""
    require_staff(db, p, a, "assessment.read")
    latest = (
        select(
            StudentEstimate.student_id,
            StudentEstimate.hours,
            func.row_number()
            .over(partition_by=StudentEstimate.student_id, order_by=StudentEstimate.created_at.desc())
            .label("rn"),
        )
        .where(StudentEstimate.assessment_id == a.id)
        .subquery()
    )
    hours = [float(h) for h in db.scalars(select(latest.c.hours).where(latest.c.rn == 1))]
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


# Feature F10 / FR-10 — Task Effort Estimation (Owner: Member 3)
# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
# Feature F13 / FR-13 — Deadline Clash and Overload Detection (Owner: Member 3)
# Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)
# Workload use cases: a student's work items, weekly summary, heatmap,
# dashboard, and staff cohort views (aggregated, small-cohort suppressed).
#
# Clash detection, overload preview and alternative-date suggestions.
#
# Clash (configurable): two or more *major* assessments (weight >= 15% or type
# exam/project by default) for the same students that are due on the same
# local calendar day (institution time zone) OR within `clash.window_hours`
# (default 24; inclusive) of each other.
#
# Alternative-date rule (transparent, documented in-product):
#     candidates = same time of day, each day within +/- suggestion_range_days,
#     after now and after the release date, excluding weekends (configurable)
#     and institution holidays. Rank by: students with a clash (asc), students
#     who would be overloaded that week (asc), distance from the original date
#     (asc), then later-is-better (student-friendly) on ties. Top 3 returned with
#     the numbers behind each.


# Feature F6 / FR-06 — Unified Deadline Calendar (Owner: Member 2)
def student_items(
    db: Session,
    student: User,
    start: datetime,
    end: datetime,
    *,
    include_submitted: bool = True,
    extra: list[WorkItem] | None = None,
    exclude_ids: set[uuid.UUID] | None = None,
) -> list[WorkItem]:
    """Published, non-canceled assessments in the student's active sections
    with effective due date in [start, end), plus assigned Kanban cards."""
    inst = student.institution_id
    w_min = float(get_setting(db, inst, "clash.major_weight_min"))
    types = list(get_setting(db, inst, "clash.major_types"))
    spread = int(get_setting(db, inst, "workload.spread_days"))
    # Widen the window: an item due after `end` can still load days inside it.
    q_end = end + timedelta(days=spread)
    rows = db.execute(
        join_section_course(select(Assessment, Course.code))
        .join(
            Enrollment,
            (Enrollment.section_id == Section.id)
            & (Enrollment.student_id == student.id)
            & (Enrollment.status == "active"),
        )
        .where(
            Assessment.state == "published",
            Assessment.canceled_at.is_(None),
            Assessment.due_at < q_end + timedelta(days=60),
        )
    ).all()
    ids = [a.id for a, _ in rows]
    overrides = overrides_for_student(db, student.id, ids)
    submitted = (
        set(
            db.scalars(
                select(Submission.assessment_id).where(
                    Submission.student_id == student.id, Submission.assessment_id.in_(ids)
                )
            )
        )
        if ids
        else set()
    )
    items: list[WorkItem] = []
    for a, code in rows:
        due = max(a.due_at, overrides[a.id]) if a.id in overrides else a.due_at
        if not (start <= due < q_end):
            continue
        sub = a.id in submitted
        if exclude_ids and a.id in exclude_ids:
            continue
        if sub and not include_submitted:
            continue
        items.append(
            WorkItem(
                "assessment",
                a.id,
                a.title,
                code,
                a.kind,
                float(a.weight),
                due,
                a.release_at,
                a.estimated_effort_hours,
                sub,
                is_major(a.kind, float(a.weight), w_min, types),
            )
        )
    # Kanban card deadlines feed members' workload (assigned cards only).
    cards = db.execute(
        select(Card, Course.code)
        .join(Board, Board.id == Card.board_id)
        .join(BoardMember, (BoardMember.board_id == Board.id) & (BoardMember.user_id == student.id))
        .join(Section, Section.id == Board.section_id)
        .join(Course, Course.id == Section.course_id)
        .where(Card.due_at.is_not(None), Card.due_at >= start, Card.due_at < q_end)
    ).all()
    for card, code in cards:
        if str(student.id) in (card.assignee_ids or []):
            assert card.due_at is not None
            items.append(
                WorkItem("card", card.id, card.title, code, "task", 0.0, card.due_at, None, card.effort_hours, False)
            )
    if extra:
        items.extend(extra)
    return items


# Feature F10 / FR-10 — Task Effort Estimation (Owner: Member 3)
# Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
def _weekly_estimated_hours(
    db: Session, section_ids: list[uuid.UUID], tz_name: str, weeks: int = 6
) -> list[dict[str, Any]]:
    """Instructor-estimated hours of published work due per week, per course
    (by due date; the student engine spreads effort, this is the planning view)."""
    tz = zone(tz_name)
    ws0 = week_start(utcnow().astimezone(tz).date())
    start = datetime.combine(ws0, datetime.min.time(), tzinfo=tz)
    end = start + timedelta(weeks=weeks)
    rows = db.execute(
        join_section_course(
            select(
                Course.code, Assessment.due_at, Assessment.estimated_effort_hours, Assessment.kind, Assessment.weight
            )
        ).where(
            Assessment.section_id.in_(section_ids),
            Assessment.state == "published",
            Assessment.canceled_at.is_(None),
            Assessment.due_at >= start,
            Assessment.due_at < end,
        )
    ).all()
    out = []
    for i in range(weeks):
        w = ws0 + timedelta(weeks=i)
        by_course: dict[str, float] = defaultdict(float)
        majors = 0
        for code, due, hrs, kind, weight in rows:
            if week_start(due.astimezone(tz).date()) == w:
                by_course[code] += hrs
                majors += 1 if (float(weight) >= 15 or kind in ("exam", "project")) else 0
        out.append(
            {
                "week_start": w,
                "total_hours": round(sum(by_course.values()), 1),
                "by_course": {k: round(v, 1) for k, v in sorted(by_course.items())},
                "major_count": majors,
            }
        )
    return out


# ==================================================================================================
# F11 / FR-11 — Personal Workload Dashboard
# ==================================================================================================


# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
def week_summary(
    db: Session,
    student: User,
    week_of: date | None = None,
    extra: list[WorkItem] | None = None,
    include_submitted: bool = False,
    exclude_ids: set[uuid.UUID] | None = None,
    items: list[WorkItem] | None = None,
) -> dict[str, Any]:
    """`items` may be preloaded for a wider range (heatmap); otherwise loaded here."""
    tz = zone(student.timezone)
    inst = student.institution_id
    today = utcnow().astimezone(tz).date()
    ws = workload_math.week_start(week_of or today)
    we = ws + timedelta(days=7)
    start = datetime.combine(ws, datetime.min.time(), tzinfo=tz).astimezone(workload_math.WORKLOAD_CALC_UTC)
    end = datetime.combine(we, datetime.min.time(), tzinfo=tz).astimezone(workload_math.WORKLOAD_CALC_UTC)
    spread = int(get_setting(db, inst, "workload.spread_days"))
    if items is None:
        items = student_items(
            db,
            student,
            start - timedelta(days=1),
            end,
            include_submitted=include_submitted,
            extra=extra,
            exclude_ids=exclude_ids,
        )
    daily = services.daily_hours(items, spread, tz)
    prefs = _workload_prefs(db, student.id)
    thresholds = get_setting(db, inst, "workload.thresholds")
    dthresholds = get_setting(db, inst, "workload.daily_thresholds")
    hours = sum(h for d, h in daily.items() if ws <= d < we)
    ratio = hours / prefs.available_hours_per_week if prefs.available_hours_per_week else 0.0
    days = []
    for i in range(7):
        d = ws + timedelta(days=i)
        h = daily.get(d, 0.0)
        r = h / prefs.daily_available_hours if prefs.daily_available_hours else 0.0
        days.append(
            {"date": d, "hours": round(h, 2), "ratio": round(r, 3), "level": workload_math.level_for(r, dthresholds)}
        )
    majors_due = [it for it in items if it.major and start <= it.due_at < end]
    return {
        "week_start": ws,
        "hours": round(hours, 2),
        "available_hours": prefs.available_hours_per_week,
        "ratio": round(ratio, 4),
        "level": workload_math.level_for(ratio, thresholds),
        "by_course": {k: round(v, 2) for k, v in services.daily_by_course(items, spread, tz, ws, we).items()},
        "days": days,
        "major_due_count": len(majors_due),
        "stacked": len(majors_due) >= 2,
        "timezone": student.timezone,
    }


# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
def dashboard(db: Session, student: User) -> dict[str, Any]:
    tz = zone(student.timezone)
    now = utcnow()
    inst = student.institution_id
    upcoming = student_items(db, student, now - timedelta(days=60), now + timedelta(days=7), include_submitted=True)
    next7 = sorted(
        [it for it in upcoming if now <= it.due_at < now + timedelta(days=7) and it.source == "assessment"],
        key=lambda it: it.due_at,
    )
    overdue = sorted(
        [it for it in upcoming if it.due_at < now and not it.submitted and it.source == "assessment"],
        key=lambda it: it.due_at,
    )
    week = week_summary(db, student)
    # Progress: assessments due so far this term window (last 120 days) submitted vs due.
    term_items = student_items(db, student, now - timedelta(days=120), now, include_submitted=True)
    due_so_far = [it for it in term_items if it.source == "assessment" and it.due_at < now]
    done = sum(1 for it in due_so_far if it.submitted)
    actions = suggested_actions(week, next7, overdue, tz)
    return {
        "greeting_name": student.full_name.split(" ")[0],
        "timezone": student.timezone,
        "week": week,
        "next_7_days": [_item_out(it) for it in next7],
        "overdue": [_item_out(it) for it in overdue],
        "progress": {"submitted": done, "due": len(due_so_far)},
        "suggested_actions": actions,
        "leaderboards_enabled": bool(get_setting(db, inst, "features.leaderboards")),
    }


def _item_out(it: WorkItem) -> dict[str, Any]:
    return {
        "source": it.source,
        "id": str(it.id),
        "title": it.title,
        "course_code": it.course_code,
        "kind": it.kind,
        "weight": it.weight,
        "due_at": it.due_at,
        "effort_hours": it.effort_hours,
        "submitted": it.submitted,
        "major": it.major,
    }


def suggested_actions(
    week: dict[str, Any], next7: list[WorkItem], overdue: list[WorkItem], tz: ZoneInfo
) -> list[dict[str, str]]:
    """Rule-based and explainable. Each action carries its 'why'."""
    out: list[dict[str, str]] = []
    for it in overdue[:2]:
        out.append(
            {
                "action": f"Submit {it.title} or request an extension",
                "why": "It's past its due date and nothing has been submitted.",
            }
        )
    if week["level"] in ("heavy", "overloaded"):
        pending = [it for it in next7 if not it.submitted]
        if pending:
            big = max(pending, key=lambda it: it.effort_hours)
            out.append(
                {
                    "action": f"Start {big.title} today",
                    "why": f"Your week is {week['level']} and this is your largest task due soon.",
                }
            )
    if week.get("stacked"):
        out.append(
            {"action": "Check your study plan for this week", "why": "Two or more major assessments are due this week."}
        )
    if not out and next7:
        out.append({"action": f"Plan time for {next7[0].title}", "why": "It's your next deadline."})
    return out


# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
def _month_range(month: str | None, today: date) -> tuple[date, date]:
    """First day of a "YYYY-MM" month and of the month after it (the current month when not given)."""
    if month is None:
        first = today.replace(day=1)
    else:
        m = re.fullmatch(r"(\d{4})-(0[1-9]|1[0-2])", month)
        if m is None or abs(int(m.group(1)) - today.year) > 5:
            raise ValidationFailed("Choose a month like 2026-11.", code="BAD_MONTH")
        first = date(int(m.group(1)), int(m.group(2)), 1)
    return first, (first.replace(day=28) + timedelta(days=4)).replace(day=1)


def ui_workload_cells(db: Session, p: Principal, weeks: int = 4) -> list[dict[str, Any]]:
    """Per day for `weeks` weeks from this Monday: estimated study hours (the caller's own, or the mean
    over students in the caller's sections) and the deadlines falling on that day."""
    ws = workload_math.week_start(utcnow().astimezone(zone(p.user.timezone)).date())
    days = [ws + timedelta(days=i) for i in range(7 * weeks)]
    return _workload_day_rows(db, p, _workload_students(db, p), days)


def _workload_day_rows(db: Session, p: Principal, students: list[User], days: list[date]) -> list[dict[str, Any]]:
    tz = zone(p.user.timezone)
    ws = days[0]
    start = datetime.combine(ws, time(0), tzinfo=tz)
    end = datetime.combine(days[-1] + timedelta(days=1), time(0), tzinfo=tz)
    inst = p.institution_id
    spread = int(get_setting(db, inst, "workload.spread_days"))
    dth = get_setting(db, inst, "workload.daily_thresholds")
    hours: dict[date, float] = defaultdict(float)
    ratio: dict[date, float] = defaultdict(float)
    due: dict[date, dict[uuid.UUID, tuple[str, str]]] = defaultdict(dict)
    for s in students:
        items = student_items(db, s, start - timedelta(days=1), end, include_submitted=False)
        daily = services.daily_hours(items, spread, tz)
        avail = _workload_prefs(db, s.id).daily_available_hours or 4.0
        for d in days:
            hours[d] += daily.get(d, 0.0)
            ratio[d] += daily.get(d, 0.0) / avail
        for it in items:
            dd = it.due_at.astimezone(tz).date()
            if ws <= dd <= days[-1]:
                due[dd][it.id] = (it.title, it.course_code)
    n = max(1, len(students))
    return [
        {
            "date": d.isoformat(),
            "day": WEEKDAYS[d.weekday()],
            "hours": round(hours[d] / n, 1),
            "assignments": len(due[d]),
            "courses": sorted({c for _, c in due[d].values()}),
            "deadlines": [t for t, _ in due[d].values()],
            "level": workload_math.level_for(ratio[d] / n, dth),
        }
        for d in days
    ]


def _period_scores(db: Session, student_id: uuid.UUID, periods: int, days: int) -> list[float]:
    """Average grade % per period (oldest first), carrying the previous value through empty periods."""
    now = utcnow()
    out: list[float] = []
    last = 0.0
    for i in range(periods, 0, -1):
        v = db.scalar(
            _avg_score_pct().where(
                Submission.student_id == student_id,
                Grade.graded_at >= now - timedelta(days=days * i),
                Grade.graded_at < now - timedelta(days=days * (i - 1)),
            )
        )
        last = round(float(v), 1) if v is not None else last
        out.append(last)
    return out


def _avg_score_pct() -> Select[Any]:
    """Average grade as a percentage of the assessment's maximum marks (assessments with marks only)."""
    return (
        select(func.avg(Grade.adjusted_score * 100.0 / Assessment.max_marks))
        .select_from(Grade)
        .join(Submission, Submission.id == Grade.submission_id)
        .join(Assessment, Assessment.id == Submission.assessment_id)
        .where(Assessment.max_marks > 0)
    )


def _student_overall(db: Session, sid: uuid.UUID) -> tuple[float | None, float | None]:
    score = db.scalar(_avg_score_pct().where(Submission.student_id == sid))
    total, present = db.execute(
        select(func.count(), func.count().filter(AttendanceRecord.status.in_(("present", "late", "excused")))).where(
            AttendanceRecord.student_id == sid
        )
    ).one()
    return (round(float(score), 1) if score is not None else None, round(100.0 * present / total, 1) if total else None)


# ------------------------------------------------------------------- parent / guardian


# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
def ui_parent_summary(db: Session, p: Principal) -> dict[str, Any]:
    p.require("guardian.read_linked")
    link = db.scalar(active_guardian_links(p.id))
    if link is None:
        raise NotFound("No active link to a student yet. Ask the student for an invite code.")
    fields = guardian_fields(db, p, link.student_id) or set()
    s = db.get(User, link.student_id)
    assert s is not None
    term = current_term(db, s.institution_id)
    wd = dashboard(db, s)
    out: dict[str, Any] = {
        "student": {
            "name": s.full_name,
            "studentId": s.external_id or "",
            "program": s.department or "",
            "semester": term.name if term else "",
            "year": f"{term.start_date.year} / {term.start_date.year + 1}" if term else "",
            "avatarInitials": s.avatar_initials or initials_of(s.full_name),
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
        "workloadLevel": wd["week"]["level"] if "workload_level" in fields else None,
    }
    secs = list(
        db.scalars(
            select(Section)
            .join(Enrollment, Enrollment.section_id == Section.id)
            .where(Enrollment.student_id == s.id, Enrollment.status == "active")
        )
    )
    if "grades" in fields:
        overall, _ = _student_overall(db, s.id)
        out["gpa"] = _gpa(overall or 0)
        out["gpaTrend"] = [_gpa(x) for x in _period_scores(db, s.id, 6, 30)]
    if "submission_status" in fields:
        out["assignmentsCompleted"] = wd["progress"]["submitted"]
        out["assignmentsTotal"] = wd["progress"]["due"]
        for sec in secs:
            n = (
                db.scalar(
                    select(func.count()).where(
                        Assessment.section_id == sec.id,
                        Assessment.state == "published",
                        Assessment.canceled_at.is_(None),
                    )
                )
                or 0
            )
            done = (
                db.scalar(
                    select(func.count())
                    .select_from(Submission)
                    .join(Assessment, Assessment.id == Submission.assessment_id)
                    .where(Assessment.section_id == sec.id, Submission.student_id == s.id)
                )
                or 0
            )
            score = _score_pct(db, sec.id, s.id) if "grades" in fields else None
            out["courseProgress"].append(
                {
                    "code": sec.course.code,
                    "name": sec.course.title,
                    "color": sec.course.color,
                    "grade": _letter(score) or "—",
                    "progress": round(100 * done / n) if n else 0,
                }
            )
    if "deadlines" in fields:
        out["upcomingDeadlines"] = [
            {
                "title": i["title"],
                "course": i["course_code"],
                "dueAt": _iso(i["due_at"]),
                "submitted": bool(i["submitted"]),
            }
            for i in wd["next_7_days"]
        ]
        now = utcnow()
        sp = load_principal(db, s, None)
        out["announcements"] = [_announcement_out(db, x, now) for x in visible_announcements(db, sp)[:5]]
    return out


# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
def guardian_view(db: Session, p: Principal, student_id: uuid.UUID) -> dict[str, Any]:
    """What a guardian may see about one linked student: only fields on the link that are also within the
    institution's policy ceiling. Audited."""
    fields = guardian_fields(db, p, student_id)
    if fields is None:
        raise NotFound()
    student = db.get(User, student_id)
    if student is None:
        raise NotFound()
    out: dict[str, Any] = {"student_id": student.id, "student_name": student.full_name, "fields": sorted(fields)}
    dash = dashboard(db, student)
    if "deadlines" in fields:
        out["deadlines"] = [
            {"title": it["title"], "course_code": it["course_code"], "due_at": it["due_at"]}
            for it in dash["next_7_days"]
        ]
    if "workload_level" in fields:
        out["workload_level"] = dash["week"]["level"]
    if "submission_status" in fields:
        out["submission_status"] = {
            "submitted": dash["progress"]["submitted"],
            "due": dash["progress"]["due"],
            "overdue": len(dash["overdue"]),
        }
    record(
        db,
        "read.guardian_view",
        category="read",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="user",
        target_id=student_id,
        ip=p.ip,
        summary="Guardian viewed linked student",
        meta={"fields": sorted(fields)},
    )
    return out


# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
def ui_parent_summary_audited(db: Session, p: Principal) -> dict[str, Any]:
    out = ui_parent_summary(db, p)
    record(
        db,
        "guardian.viewed_summary",
        category="read",
        actor_id=p.id,
        institution_id=p.institution_id,
        ip=p.ip,
        summary="Guardian viewed linked student",
        meta={"fields": out["permittedFields"]},
    )
    return out


# ==================================================================================================
# F12 / FR-12 — Weekly Workload Heatmap
# ==================================================================================================


# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
def heatmap(db: Session, student: User, weeks: int = 6, start: date | None = None) -> dict[str, Any]:
    tz = zone(student.timezone)
    today = utcnow().astimezone(tz).date()
    ws = workload_math.week_start(start or today)
    # One item load for the whole range; each week is then computed in memory.
    start_dt = datetime.combine(ws, datetime.min.time(), tzinfo=tz).astimezone(
        workload_math.WORKLOAD_CALC_UTC
    ) - timedelta(days=1)
    end_dt = datetime.combine(ws + timedelta(weeks=weeks), datetime.min.time(), tzinfo=tz).astimezone(
        workload_math.WORKLOAD_CALC_UTC
    )
    items = student_items(db, student, start_dt, end_dt, include_submitted=False)
    out = [week_summary(db, student, ws + timedelta(weeks=i), items=items) for i in range(weeks)]
    return {
        "weeks": out,
        "timezone": student.timezone,
        "thresholds": get_setting(db, student.institution_id, "workload.thresholds"),
    }


# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
def cohort_heatmap(
    db: Session, section_ids: list[uuid.UUID], weeks: int, start: date, tz_name: str, inst: uuid.UUID
) -> dict[str, Any]:
    """Aggregated per-day load across students of the given sections.
    Groups smaller than `analytics.min_cohort_size` are suppressed."""
    min_n = int(get_setting(db, inst, "analytics.min_cohort_size"))
    student_ids = list(
        db.scalars(
            select(Enrollment.student_id)
            .where(Enrollment.section_id.in_(section_ids), Enrollment.status == "active")
            .distinct()
        )
    )
    n = len(student_ids)
    ws = workload_math.week_start(start)
    if n < min_n:
        return {
            "suppressed": True,
            "cohort_size": n,
            "min_cohort_size": min_n,
            "weeks": [],
            "reason": f"Fewer than {min_n} students; details are hidden to protect privacy.",
        }
    thresholds = get_setting(db, inst, "workload.thresholds")
    weeks_out: list[dict[str, Any]] = []
    per_week_levels: dict[int, dict[str, int]] = defaultdict(lambda: dict.fromkeys(workload_math.LEVELS, 0))
    per_week_hours: dict[int, list[float]] = defaultdict(list)
    per_day_hours: dict[date, list[float]] = defaultdict(list)
    for sid in student_ids:
        student = db.get(User, sid)
        if student is None:
            continue
        for i in range(weeks):
            s = week_summary(db, student, ws + timedelta(weeks=i), include_submitted=True)
            per_week_levels[i][s["level"]] += 1
            per_week_hours[i].append(s["hours"])
            for d in s["days"]:
                per_day_hours[d["date"]].append(d["hours"])
    for i in range(weeks):
        w0 = ws + timedelta(weeks=i)
        hrs = per_week_hours[i]
        weeks_out.append(
            {
                "week_start": w0,
                "median_hours": workload_math.percentile(hrs, 50),
                "p90_hours": workload_math.percentile(hrs, 90),
                "levels": per_week_levels[i],
                "overloaded_share": round(per_week_levels[i]["overloaded"] / n, 4) if n else 0,
                "days": [
                    {
                        "date": w0 + timedelta(days=k),
                        "mean_hours": round(sum(per_day_hours[w0 + timedelta(days=k)]) / n, 2),
                    }
                    for k in range(7)
                ],
            }
        )
    return {
        "suppressed": False,
        "cohort_size": n,
        "min_cohort_size": min_n,
        "weeks": weeks_out,
        "thresholds": thresholds,
        "timezone": tz_name,
    }


# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
def ui_workload_calendar(db: Session, p: Principal, month: str | None = None) -> dict[str, Any]:
    """One calendar month, day by day: estimated study hours and the deadlines on each day."""
    tz = zone(p.user.timezone)
    first, nxt = _month_range(month, utcnow().astimezone(tz).date())
    days = [first + timedelta(days=i) for i in range((nxt - first).days)]
    students = _workload_students(db, p)
    return {"month": f"{first:%Y-%m}", "students": len(students), "days": _workload_day_rows(db, p, students, days)}


def _week_start_of(raw: str | None, today: date) -> date:
    """Monday of the week holding `raw` (YYYY-MM-DD), or of this week when not given or empty."""
    if not raw:
        return workload_math.week_start(today)
    try:
        d = date.fromisoformat(raw)
    except ValueError as exc:
        raise ValidationFailed("Choose a week like 2026-11-09.", code="BAD_WEEK") from exc
    if abs((d - today).days) > 5 * 366:
        raise ValidationFailed("Choose a week within five years of today.", code="BAD_WEEK")
    return workload_math.week_start(d)


# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
def ui_workload_week(db: Session, p: Principal, week: str | None = None) -> dict[str, Any]:
    """Course x weekday (Mon..Sun) for one week: estimated study hours spread over the days before each
    deadline (the caller's own, or the mean over students in the caller's sections), and the deadlines
    falling on each day."""
    students = _workload_students(db, p)
    tz = zone(p.user.timezone)
    ws = _week_start_of(week, utcnow().astimezone(tz).date())
    days = [ws + timedelta(days=i) for i in range(7)]
    spread = int(get_setting(db, p.institution_id, "workload.spread_days"))
    start = datetime.combine(ws, time(0), tzinfo=tz)
    # Work due up to `spread` days after the week can already need hours inside it.
    end = datetime.combine(ws + timedelta(days=7 + max(spread, 0)), time(0), tzinfo=tz)
    hours: dict[str, list[float]] = defaultdict(lambda: [0.0] * 7)
    due: dict[str, list[set[Any]]] = defaultdict(lambda: [set() for _ in range(7)])
    for s in students:
        for it in student_items(db, s, start, end, include_submitted=False):
            for d, h in services.distribute(it.effort_hours, it.due_at, it.release_at, spread, tz).items():
                if ws <= d < ws + timedelta(days=7):
                    hours[it.course_code][(d - ws).days] += h
            dd = it.due_at.astimezone(tz).date()
            if ws <= dd < ws + timedelta(days=7):
                due[it.course_code][(dd - ws).days].add((it.id, it.title))
    n = max(1, len(students))
    codes = sorted(set(hours) | set(due))
    return {
        "weekStart": ws.isoformat(),
        "days": [d.isoformat() for d in days],
        "students": len(students),
        "rows": [
            {
                "course": c,
                "hours": [round(h / n, 1) for h in hours[c]],
                "deadlines": [sorted(t for _, t in x) for x in due[c]],
            }
            for c in codes
        ],
    }


# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
def ui_workload_monthly(db: Session, p: Principal) -> dict[str, Any]:
    """Course x month for the current calendar year: estimated study hours of the work due in each
    month (the caller's own, or the mean over students in the caller's sections) and how many
    deadlines fall in it."""
    students = _workload_students(db, p)
    tz = zone(p.user.timezone)
    year = utcnow().astimezone(tz).year
    start, end = datetime(year, 1, 1, tzinfo=tz), datetime(year + 1, 1, 1, tzinfo=tz)
    hours: dict[str, list[float]] = defaultdict(lambda: [0.0] * 12)
    due: dict[str, list[set[Any]]] = defaultdict(lambda: [set() for _ in range(12)])
    for s in students:
        for it in student_items(db, s, start, end, include_submitted=True):
            local = it.due_at.astimezone(tz)
            if local.year != year:
                continue
            hours[it.course_code][local.month - 1] += float(it.effort_hours or 0)
            due[it.course_code][local.month - 1].add(it.id)
    n = max(1, len(students))
    return {
        "year": year,
        "students": len(students),
        "rows": [
            {
                "course": code,
                "hours": [round(h / n, 1) for h in hours[code]],
                "deadlines": [len(x) for x in due[code]],
            }
            for code in sorted(hours)
        ],
    }


# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
def ui_coordinator_heatmap(db: Session, p: Principal, week: str | None = None) -> list[dict[str, Any]]:
    """Per course: deadlines on each day of one week (`days`, Mon..Sun; this week unless `week` is given,
    reported as `weekStart`) and in each month of that week's calendar year (`months`)."""
    secs = _coordinator_sections(db, p)
    tz = zone(p.user.timezone)
    ws = _week_start_of(week, utcnow().astimezone(tz).date())
    start = datetime.combine(ws, time(0), tzinfo=tz)
    rows: dict[str, dict[str, Any]] = {}
    for sec in db.scalars(select(Section).where(Section.id.in_(secs))):
        rows.setdefault(sec.course.code, {"course": sec.course.code, "color": sec.course.color, "days": [0] * 7})
    for a, c in _deadlines_in(db, secs, start, start + timedelta(days=7)):
        rows[c.code]["days"][(a.due_at.astimezone(tz).date() - ws).days] += 1
    # Month-by-month view of the calendar year (Jan..Dec), for the course x month heatmap.
    year = ws.year
    for r in rows.values():
        r["months"], r["year"], r["weekStart"] = [0] * 12, year, ws.isoformat()
    y0 = datetime(year, 1, 1, tzinfo=tz)
    for a, c in _deadlines_in(db, secs, y0, datetime(year + 1, 1, 1, tzinfo=tz)):
        rows[c.code]["months"][a.due_at.astimezone(tz).month - 1] += 1
    return sorted(rows.values(), key=lambda r: r["course"])


def ui_coordinator_calendar(db: Session, p: Principal, month: str | None = None) -> dict[str, Any]:
    """One calendar month, day by day: the deadlines of the caller's coordinated courses."""
    secs = _coordinator_sections(db, p)
    tz = zone(p.user.timezone)
    first, nxt = _month_range(month, utcnow().astimezone(tz).date())
    by_day: dict[date, list[dict[str, str]]] = defaultdict(list)
    start, end = datetime.combine(first, time(0), tzinfo=tz), datetime.combine(nxt, time(0), tzinfo=tz)
    for a, c in _deadlines_in(db, secs, start, end):
        by_day[a.due_at.astimezone(tz).date()].append({"course": c.code, "title": a.title, "kind": a.kind})
    return {
        "month": f"{first:%Y-%m}",
        "days": [
            {
                "date": (d := first + timedelta(days=i)).isoformat(),
                "count": len(by_day[d]),
                "items": sorted(by_day[d], key=lambda x: (x["course"], x["title"]))[:12],
            }
            for i in range((nxt - first).days)
        ],
    }


# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
def student_workload_heatmap(db: Session, p: Principal, student_id: uuid.UUID, weeks: int) -> dict[str, Any]:
    """One student's cross-course workload: the student, or their assigned advisor if the student allows
    detail. Viewing someone else's workload is audited. Staff see aggregates instead."""
    from app.controllers.permissions import require_student

    require_student(db, p, student_id, None, detail=True)
    student = db.get(User, student_id)
    assert student is not None
    if student_id != p.id:
        record(
            db,
            "read.student_workload",
            category="read",
            actor_id=p.id,
            institution_id=p.institution_id,
            target_type="user",
            target_id=student_id,
            ip=p.ip,
            summary="Viewed a student's workload",
        )
    return heatmap(db, student, weeks)


# ==================================================================================================
# F13 / FR-13 — Deadline Clash and Overload Detection
# ==================================================================================================


def _clash_settings(db: Session, inst: uuid.UUID) -> tuple[float, list[str], int, str]:
    """The institution's clash rules: minimum weight and types that count as major, window, time zone."""
    return (
        float(get_setting(db, inst, "clash.major_weight_min")),
        list(get_setting(db, inst, "clash.major_types")),
        int(get_setting(db, inst, "clash.window_hours")),
        institution_timezone(db, inst),
    )


def _overrides_and_submissions(
    db: Session, assessment_ids: set[uuid.UUID]
) -> tuple[dict[tuple[uuid.UUID, uuid.UUID], datetime], set[tuple[uuid.UUID, uuid.UUID]]]:
    """Per-student due-date overrides and (assessment, student) pairs that have a submission."""
    ids: set[uuid.UUID | None] = set(assessment_ids) or {None}  # IN () is invalid SQL
    overrides = {
        (o.assessment_id, o.student_id): o.due_at
        for o in db.scalars(select(DueDateOverride).where(DueDateOverride.assessment_id.in_(ids)))
    }
    submitted = {
        (aid, sid)
        for aid, sid in db.execute(
            select(Submission.assessment_id, Submission.student_id).where(Submission.assessment_id.in_(ids))
        ).all()
    }
    return overrides, submitted


def _last_six_months(today: date, tz: ZoneInfo) -> list[tuple[int, int, datetime, datetime]]:
    """(year, month, first instant, first instant of the next month) for this month and the five before it."""
    out = []
    for back in range(5, -1, -1):
        y, m = today.year, today.month - back
        while m <= 0:
            y, m = y - 1, m + 12
        out.append((y, m, datetime(y, m, 1, tzinfo=tz), datetime(y + (m == 12), m % 12 + 1, 1, tzinfo=tz)))
    return out


# Feature F13 / FR-13 — Deadline Clash and Overload Detection (Owner: Member 3)
def workload_find_clashes(
    db: Session, a: Assessment, due_at: datetime | None = None, students: set[uuid.UUID] | None = None
) -> list[ClashHit]:
    inst = a.institution_id
    w_min, types, window, tz_name = _clash_settings(db, inst)
    due = due_at or a.due_at
    if not is_major(a.kind, float(a.weight), w_min, types):
        return []
    students = students if students is not None else section_students(db, a.section_id)
    if not students:
        return []
    lo, hi = due - timedelta(hours=max(window, 48)), due + timedelta(hours=max(window, 48))
    rows = db.execute(
        join_section_course(select(Assessment, Course.code)).where(
            Assessment.id != a.id,
            Assessment.institution_id == inst,
            Assessment.state.in_(("published", "scheduled")),
            Assessment.canceled_at.is_(None),
            Assessment.due_at >= lo,
            Assessment.due_at <= hi,
        )
    ).all()
    hits = []
    for other, code in rows:
        if not is_major(other.kind, float(other.weight), w_min, types):
            continue
        if not clashes(due, other.due_at, window, tz_name):
            continue
        overlap = students & section_students(db, other.section_id)
        if overlap:
            hits.append(ClashHit(other.id, other.title, code, other.due_at, len(overlap)))
    return hits


# Feature F13 / FR-13 — Deadline Clash and Overload Detection (Owner: Member 3)
def overload_preview(
    db: Session, a: Assessment, due_at: datetime | None = None, students: set[uuid.UUID] | None = None
) -> dict[str, int]:
    """How many enrolled students would be heavy/overloaded in the due week
    if this assessment were due at `due_at`."""
    due = due_at or a.due_at
    students = students if students is not None else section_students(db, a.section_id)
    counts = {"heavy": 0, "overloaded": 0, "students": len(students)}
    for sid in students:
        u = db.get(User, sid)
        if u is None:
            continue
        extra = [
            WorkItem(
                "assessment",
                a.id,
                a.title,
                "",
                a.kind,
                float(a.weight),
                due,
                a.release_at,
                a.estimated_effort_hours,
                False,
            )
        ]
        tz = zone(u.timezone)
        s = _week_with_extra(db, u, due.astimezone(tz).date(), extra, a.id)
        if s["level"] in counts:
            counts[s["level"]] += 1
    return counts


def _week_with_extra(db: Session, u: User, d: Any, extra: list[WorkItem], exclude_id: uuid.UUID) -> dict[str, Any]:
    # Exclude the stored version of this assessment so it isn't double counted.
    return week_summary(db, u, d, extra=extra, include_submitted=True, exclude_ids={exclude_id})


# Feature F13 / FR-13 — Deadline Clash and Overload Detection (Owner: Member 3)
def suggest_dates(db: Session, a: Assessment, limit: int = 3) -> list[dict[str, Any]]:
    inst = a.institution_id
    rng = int(get_setting(db, inst, "clash.suggestion_range_days"))
    weekend = set(get_setting(db, inst, "calendar.weekend_days"))
    tz = zone(institution_timezone(db, inst))
    holidays = set(db.scalars(select(Holiday.day).where(Holiday.institution_id == inst)))
    students = section_students(db, a.section_id)
    now = utcnow()
    local_due = a.due_at.astimezone(tz)
    cands: list[dict[str, Any]] = []
    for offset in range(-rng, rng + 1):
        if offset == 0:
            continue
        local = (local_due + timedelta(days=offset)).replace(tzinfo=None)
        cand = local.replace(tzinfo=tz).astimezone(zone("UTC"))
        d = local.date()
        if cand <= now or (a.release_at and cand <= a.release_at):
            continue
        if d.weekday() in weekend or d in holidays:
            continue
        hits = workload_find_clashes(db, a, cand, students)
        clash_students = sum(h.affected_students for h in hits)
        over = overload_preview(db, a, cand, students)["overloaded"]
        cands.append(
            {
                "due_at": cand,
                "clashing_students": clash_students,
                "overloaded_students": over,
                "days_from_original": offset,
            }
        )
    cands.sort(
        key=lambda c: (
            c["clashing_students"],
            c["overloaded_students"],
            abs(c["days_from_original"]),
            -c["days_from_original"],
        )
    )
    for c in cands[:limit]:
        c["reason"] = (
            f"{c['clashing_students']} students with a clash, {c['overloaded_students']} "
            f"overloaded that week, {abs(c['days_from_original'])} days "
            f"{'later' if c['days_from_original'] > 0 else 'earlier'}"
        )
    return cands[:limit]


# Feature F13 / FR-13 — Deadline Clash and Overload Detection (Owner: Member 3)
def term_pass(db: Session, inst: uuid.UUID, run_key: str, now: datetime | None = None) -> int:
    """Scheduled term-wide pass: records every clashing pair of major,
    published assessments due in the next 120 days. Idempotent per run_key."""
    from app.models.models import ClashRecord

    now = now or utcnow()
    if db.scalar(select(ClashRecord.id).where(ClashRecord.run_key == run_key, ClashRecord.institution_id == inst)):
        return 0
    w_min, types, window, tz_name = _clash_settings(db, inst)
    majors = [
        a
        for a in db.scalars(
            select(Assessment)
            .where(
                Assessment.institution_id == inst,
                Assessment.state == "published",
                Assessment.canceled_at.is_(None),
                Assessment.due_at >= now - timedelta(days=1),
                Assessment.due_at < now + timedelta(days=120),
            )
            .order_by(Assessment.due_at)
        )
        if is_major(a.kind, float(a.weight), w_min, types)
    ]
    students = {a.section_id: section_students(db, a.section_id) for a in majors}
    n = 0
    for i, a in enumerate(majors):
        for b in majors[i + 1 :]:
            if b.due_at - a.due_at > timedelta(hours=max(window, 48)):
                break  # sorted by due: nothing later can clash with `a`
            if a.section_id == b.section_id or not clashes(a.due_at, b.due_at, window, tz_name):
                continue
            overlap = len(students[a.section_id] & students[b.section_id])
            if overlap:
                db.add(
                    ClashRecord(
                        institution_id=inst,
                        run_key=run_key,
                        assessment_a_id=a.id,
                        assessment_b_id=b.id,
                        affected_students=overlap,
                        detected_at=now,
                    )
                )
                n += 1
    db.flush()
    return n


# Feature F13 / FR-13 — Deadline Clash and Overload Detection (Owner: Member 3)
def clash_count(db: Session, sections: list[uuid.UUID]) -> dict[str, Any]:
    latest = db.scalar(select(func.max(ClashRecord.run_key)))
    if latest is None or not sections:
        return {"run_key": latest, "pairs": 0}
    n = (
        db.scalar(
            select(func.count())
            .select_from(ClashRecord)
            .join(Assessment, Assessment.id == ClashRecord.assessment_a_id)
            .where(ClashRecord.run_key == latest, Assessment.section_id.in_(sections))
        )
        or 0
    )
    return {"run_key": latest, "pairs": n}


# Feature F13 / FR-13 — Deadline Clash and Overload Detection (Owner: Member 3)
def ui_clashes(db: Session, p: Principal) -> list[dict[str, Any]]:
    tz = zone(p.user.timezone)
    window = int(get_setting(db, p.institution_id, "clash.window_hours"))
    if p.has_self("self.read") and "student" in p.role_keys:
        now = utcnow()
        items = sorted(
            (
                i
                for i in student_items(db, p.user, now, now + timedelta(days=42), include_submitted=False)
                if i.kind != "task"
            ),
            key=lambda i: i.due_at,
        )
        out: list[dict[str, Any]] = []
        for i, a in enumerate(items):
            for b in items[i + 1 :]:
                if (b.due_at - a.due_at).total_seconds() > window * 3600:
                    break
                if a.course_code == b.course_code:
                    continue
                exam = "exam" in (a.kind, b.kind)
                out.append(
                    {
                        "id": f"c-{a.id}-{b.id}",
                        "severity": "critical" if exam or (a.major and b.major) else "high",
                        "title": f"{a.course_code} and {b.course_code} due within {window} h",
                        "type": "exam_clash" if exam else "deadline_24h",
                        "affectedCourses": [a.course_code, b.course_code],
                        "conflictingDeadlines": [
                            {"title": a.title, "dueAt": _iso(a.due_at)},
                            {"title": b.title, "dueAt": _iso(b.due_at)},
                        ],
                        "combinedWorkloadHours": round(a.effort_hours + b.effort_hours, 1),
                        "recommendation": f"Start {a.title} early, or request an extension if both can't fit.",
                        "suggestedAlternativeDates": [],
                    }
                )
        ws = workload_math.week_start(now.astimezone(tz).date())
        for k in range(4):
            wk = week_summary(db, p.user, ws + timedelta(weeks=k))
            if wk["level"] == "overloaded" or wk["stacked"]:
                start = datetime.combine(wk["week_start"], time(0), tzinfo=tz)
                inweek = [i for i in items if start <= i.due_at < start + timedelta(days=7)]
                out.append(
                    {
                        "id": f"w-{wk['week_start']}",
                        "severity": "high" if wk["level"] == "overloaded" else "medium",
                        "title": f"Week of {wk['week_start']:%d %b}: {wk['hours']:.0f} h estimated "
                        f"({wk['major_due_count']} major deadlines)",
                        "type": "excessive_workload" if wk["level"] == "overloaded" else "major_assessments_week",
                        "affectedCourses": sorted({i.course_code for i in inweek}),
                        "conflictingDeadlines": [{"title": i.title, "dueAt": _iso(i.due_at)} for i in inweek],
                        "combinedWorkloadHours": wk["hours"],
                        "recommendation": "Spread the work across the week; your planner can schedule study blocks.",
                        "suggestedAlternativeDates": [],
                    }
                )
        return out
    secs = list(db.scalars(section_ids_stmt(p, "workload.read")))
    if not secs:
        raise PermissionDenied()
    out = []
    for r in db.scalars(
        select(ClashRecord)
        .where(ClashRecord.institution_id == p.institution_id)
        .order_by(ClashRecord.detected_at.desc())
        .limit(200)
    ):
        a, b = db.get(Assessment, r.assessment_a_id), db.get(Assessment, r.assessment_b_id)
        if a is None or b is None or not ({a.section_id, b.section_id} & set(secs)):
            continue
        ca, cb = db.get(Section, a.section_id).course, db.get(Section, b.section_id).course  # type: ignore[union-attr]
        exam = "exam" in (a.kind, b.kind)
        out.append(
            {
                "id": str(r.id),
                "severity": "critical"
                if exam or r.affected_students >= 20
                else "high"
                if r.affected_students >= 5
                else "medium",
                "title": f"{ca.code} {a.title} / {cb.code} {b.title}: {r.affected_students} students affected",
                "type": "exam_clash" if exam else "deadline_24h",
                "affectedCourses": sorted({ca.code, cb.code}),
                "conflictingDeadlines": [
                    {"title": a.title, "dueAt": _iso(a.due_at)},
                    {"title": b.title, "dueAt": _iso(b.due_at)},
                ],
                "combinedWorkloadHours": float(a.estimated_effort_hours + b.estimated_effort_hours),
                "recommendation": r.note or "Ask one instructor to move a deadline (deadline swap).",
                "suggestedAlternativeDates": [],
            }
        )
    return out


# ==================================================================================================
# F14 / FR-14 — Smart Study Planner
# ==================================================================================================


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
# Planner business logic: study plan persistence (generate / regenerate /
# accept / move / delete), task timer and manual time entries, weekly time
# summaries. Scheduling itself lives in app/controllers/services.py (STUDY SCHEDULER section).
def class_meetings(db: Session, student: User, start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
    """Timetable: weekly section meetings (institution time zone) as busy intervals."""
    from app.models.models import Institution

    inst = db.get(Institution, student.institution_id)
    tz = zone(inst.timezone if inst else "UTC")
    sections = db.scalars(
        select(Section)
        .join(Enrollment, Enrollment.section_id == Section.id)
        .where(Enrollment.student_id == student.id, Enrollment.status == "active")
    ).all()
    out = []
    d = start.astimezone(tz).date()
    last = end.astimezone(tz).date()
    while d <= last:
        for s in sections:
            for m in s.schedule or []:
                if int(m["weekday"]) == d.weekday():
                    st, en = _t(str(m["start"])), _t(str(m["end"]))
                    assert st and en
                    out.append((datetime.combine(d, st, tzinfo=tz), datetime.combine(d, en, tzinfo=tz)))
        d += timedelta(days=1)
    return out


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
def regenerate(db: Session, student: User, horizon_days: int = 28) -> dict[str, Any]:
    now = utcnow()
    tz = zone(student.timezone)
    prefs = db.get(UserPreferences, student.id) or UserPreferences(user_id=student.id)
    # Remove future suggestions that the student hasn't kept.
    db.execute(
        delete(StudyBlock).where(
            StudyBlock.student_id == student.id,
            StudyBlock.locked.is_(False),
            StudyBlock.status == "suggested",
            StudyBlock.start_at >= now,
        )
    )
    kept = db.scalars(select(StudyBlock).where(StudyBlock.student_id == student.id, StudyBlock.end_at > now)).all()
    kept_hours: dict[uuid.UUID, float] = defaultdict(float)
    for b in kept:
        if b.assessment_id:
            kept_hours[b.assessment_id] += (b.end_at - b.start_at).total_seconds() / 3600
    items = []
    for it in student_items(db, student, now, now + timedelta(days=horizon_days), include_submitted=False):
        if it.source != "assessment" or it.due_at <= now:
            continue
        remaining = it.effort_hours - logged_hours(db, student.id, it.id) - kept_hours.get(it.id, 0.0)
        if remaining > 0:
            items.append(workload_math.PlanItem(it.id, it.title, it.due_at, remaining))
    p = workload_math.PlanPrefs(
        block_minutes=prefs.study_block_minutes or 60,
        study_days=frozenset(prefs.study_days or range(7)),
        window_start=_t(prefs.study_window_start) or time(8),
        window_end=_t(prefs.study_window_end) or time(22),
        quiet_start=_t(prefs.quiet_hours_start),
        quiet_end=_t(prefs.quiet_hours_end),
        daily_max_hours=prefs.daily_available_hours or 4.0,
        buffer_hours=int(get_setting(db, student.institution_id, "studyplan.buffer_hours")),
    )
    busy = class_meetings(db, student, now, now + timedelta(days=horizon_days))
    res = services.plan(items, p, tz, now, busy, [(b.start_at, b.end_at) for b in kept])
    titles = {i.assessment_id: i.title for i in items}
    unscheduled = [
        {"assessment_id": str(k), "title": titles.get(k, ""), "hours": v} for k, v in res.unscheduled.items()
    ]
    # Each run is recorded as a study plan; the previous active plan is superseded.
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
        blocks_created=len(res.blocks),
        blocks_kept=len(kept),
        unscheduled=unscheduled,
        notes=list(res.notes),
    )
    db.add(plan)
    db.flush()
    for aid, s, e in res.blocks:
        db.add(
            StudyBlock(
                student_id=student.id, plan_id=plan.id, assessment_id=aid, start_at=s, end_at=e, status="suggested"
            )
        )
    db.flush()
    return {
        "plan_id": str(plan.id),
        "created": len(res.blocks),
        "kept": len(kept),
        "unscheduled": unscheduled,
        "notes": res.notes,
    }


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
def accept_block(db: Session, p: Principal, block_id: uuid.UUID) -> StudyBlock:
    b = _block(db, p, block_id)
    b.status, b.locked = "accepted", True
    return b


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
def move_block(db: Session, p: Principal, block_id: uuid.UUID, start: datetime, end: datetime) -> StudyBlock:
    b = _block(db, p, block_id)
    if end <= start or end - start > timedelta(hours=6):
        raise ValidationFailed("A study block must end after it starts and be at most 6 hours.")
    clash = db.scalar(
        select(StudyBlock.id).where(
            StudyBlock.student_id == p.id, StudyBlock.id != b.id, StudyBlock.start_at < end, StudyBlock.end_at > start
        )
    )
    if clash:
        raise Conflict("That time overlaps another study block. Choose a free time.", code="BLOCK_OVERLAP")
    b.start_at, b.end_at, b.locked = start, end, True
    return b


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
def delete_block(db: Session, p: Principal, block_id: uuid.UUID) -> None:
    db.delete(_block(db, p, block_id))


# ------------------------------------------------------------------- planner and timer
def _ui_block_out(db: Session, b: StudyBlock, tz: ZoneInfo, now: datetime) -> dict[str, Any]:
    a = db.get(Assessment, b.assessment_id) if b.assessment_id else None
    sec = db.get(Section, a.section_id) if a else None
    s, e = b.start_at.astimezone(tz), b.end_at.astimezone(tz)
    return {
        "id": str(b.id),
        "taskId": str(a.id) if a else "",
        "taskTitle": a.title if a else "Study block",
        "courseId": str(sec.id) if sec else "",
        "courseCode": sec.course.code if sec else "",
        "courseColor": sec.course.color if sec else "#64748b",
        "date": s.date().isoformat(),
        "startTime": f"{s:%H:%M}",
        "endTime": f"{e:%H:%M}",
        "type": "review" if a and a.kind in ("quiz", "exam") else "deep_work",
        "priority": _priority(float(a.weight), a.due_at, False, now) if a else "medium",
        "aiGenerated": b.plan_id is not None,
        "accepted": b.status == "accepted",
        "completed": b.status == "accepted" and b.end_at < now,
    }


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
def ui_study_blocks(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require("studyplan.manage")
    now, tz = utcnow(), zone(p.user.timezone)
    rows = db.scalars(
        select(StudyBlock)
        .where(StudyBlock.student_id == p.id, StudyBlock.end_at >= now - timedelta(days=7))
        .order_by(StudyBlock.start_at)
    )
    return [_ui_block_out(db, b, tz, now) for b in rows]


def ui_generate_plan(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require("studyplan.manage")
    regenerate(db, p.user)
    db.commit()
    return ui_study_blocks(db, p)


def ui_accept_block(db: Session, p: Principal, block_id: uuid.UUID) -> dict[str, Any]:
    b = accept_block(db, p, block_id)
    db.commit()
    return _ui_block_out(db, b, zone(p.user.timezone), utcnow())


def ui_move_block(db: Session, p: Principal, block_id: uuid.UUID, day: str, start: str, end: str) -> dict[str, Any]:
    tz = zone(p.user.timezone)
    try:
        d = date.fromisoformat(day)
        s_at = datetime.combine(d, time.fromisoformat(start), tzinfo=tz)
        e_at = datetime.combine(d, time.fromisoformat(end), tzinfo=tz)
    except ValueError as exc:
        raise ValidationFailed("Give a valid date and times.") from exc
    b = move_block(db, p, block_id, s_at, e_at)
    db.commit()
    return _ui_block_out(db, b, tz, utcnow())


def ui_delete_block(db: Session, p: Principal, block_id: uuid.UUID) -> dict[str, Any]:
    delete_block(db, p, block_id)
    db.commit()
    return {"deleted": True}


# ==================================================================================================
# F15 / FR-15 — Cross-Course Workload Balancing
# ==================================================================================================


# ------------------------------------------------------------- deadline swaps


# Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)
def request_swap(db: Session, p: Principal, a: Assessment, proposed: datetime, reason: str) -> DeadlineChangeRequest:
    ctx = section_ctx(db, a.section_id)
    student_ok = p.has_self("deadline_swap.request") and is_enrolled(db, p.id, a.section_id)
    if not (student_ok or can_on_section(p, "assessment.read", ctx)):
        raise PermissionDenied()
    if proposed.tzinfo is None:
        raise ValidationFailed("Include a time zone offset.")
    r = DeadlineChangeRequest(assessment_id=a.id, requested_by=p.id, proposed_due_at=proposed, reason=reason)
    db.add(r)
    db.flush()
    record(
        db,
        "academic.deadline_change_requested",
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="assessment",
        target_id=a.id,
        ip=p.ip,
        summary="Deadline change requested",
    )
    return r


# Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)
def decide_swap(
    db: Session, p: Principal, r: DeadlineChangeRequest, accept: bool, comment: str
) -> DeadlineChangeRequest:
    from app.views.schemas import AssessmentPatch

    a = db.get(Assessment, r.assessment_id)
    assert a is not None
    if not can_on_section(p, "deadline_swap.decide", section_ctx(db, a.section_id)):
        raise PermissionDenied()
    if r.status != "open":
        raise Conflict("This request was already decided.")
    if len(comment.strip()) < 5:
        raise ValidationFailed("Add a comment of at least 5 characters.", code="COMMENT_REQUIRED")
    if accept:
        assessments_update(
            db,
            p,
            a,
            AssessmentPatch(
                expected_version=a.version, due_at=r.proposed_due_at, confirm_reschedule=True, confirm_warnings=True
            ),
        )
    r.status, r.decided_by, r.decision_comment = ("accepted" if accept else "declined"), p.id, comment
    db.flush()
    return r


# Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)
def department_workload(db: Session, p: Principal, f: Filters) -> list[dict[str, Any]]:
    tz = zone(institution_timezone(db, p.institution_id))
    sections = scoped_sections(db, p, f, cap="workload.read") or scoped_sections(db, p, f)
    if not sections:
        return []
    w_min = float(get_setting(db, p.institution_id, "clash.major_weight_min"))
    types = list(get_setting(db, p.institution_id, "clash.major_types"))
    rows = db.execute(
        select(Course.code, Course.title, Assessment.kind, Assessment.weight, Assessment.estimated_effort_hours)
        .join(Section, Section.course_id == Course.id)
        .join(Assessment, Assessment.section_id == Section.id)
        .where(
            Section.id.in_(sections),
            Assessment.state == "published",
            Assessment.canceled_at.is_(None),
            Assessment.due_at >= datetime.combine(f.date_from, time(0), tzinfo=tz),
            Assessment.due_at < datetime.combine(f.date_to, time(0), tzinfo=tz),
        )
    ).all()
    agg: dict[str, dict[str, Any]] = {}
    for code, title, kind, weight, hours in rows:
        d = agg.setdefault(
            code, {"course_code": code, "course_title": title, "assessments": 0, "major": 0, "estimated_hours": 0.0}
        )
        d["assessments"] += 1
        d["estimated_hours"] = round(d["estimated_hours"] + hours, 2)
        if float(weight) >= w_min or kind in types:
            d["major"] += 1
    return sorted(agg.values(), key=lambda d: -d["estimated_hours"])


def ui_instructor_workload(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Estimated weekly hours per instructor: timetabled contact hours, 1.5 h preparation per section,
    and 15 minutes per ungraded submission. An estimate for planning, not a time record."""
    secs = set(db.scalars(section_ids_stmt(p, "workload.read"))) | set(
        db.scalars(section_ids_stmt(p, "analytics.read"))
    )
    if not secs:
        raise PermissionDenied()
    per: dict[uuid.UUID, dict[str, Any]] = {}
    for ia in db.scalars(select(InstructorAssignment).where(InstructorAssignment.section_id.in_(secs))):
        u = db.get(User, ia.instructor_id)
        sec = db.get(Section, ia.section_id)
        if u is None or sec is None:
            continue
        d = per.setdefault(
            u.id,
            {
                "instructor": u.full_name,
                "department": u.department or sec.course.department.name,
                "courses": 0,
                "students": 0,
                "pendingGrading": 0,
                "weeklyHours": 0.0,
            },
        )
        d["courses"] += 1
        d["students"] += (
            db.scalar(select(func.count()).where(Enrollment.section_id == sec.id, Enrollment.status == "active")) or 0
        )
        pending = (
            db.scalar(
                select(func.count())
                .select_from(Submission)
                .join(Assessment, Assessment.id == Submission.assessment_id)
                .outerjoin(Grade, Grade.submission_id == Submission.id)
                .where(Assessment.section_id == sec.id, Grade.id.is_(None))
            )
            or 0
        )
        d["pendingGrading"] += pending
        contact = 0.0
        for m in sec.schedule or []:
            try:
                h1, m1 = map(int, str(m["start"]).split(":"))
                h2, m2 = map(int, str(m["end"]).split(":"))
                contact += max(0, (h2 * 60 + m2) - (h1 * 60 + m1)) / 60
            except (KeyError, ValueError):
                continue
        d["weeklyHours"] += contact + 1.5 + pending * 0.25
    out = []
    for d in per.values():
        d["weeklyHours"] = round(d["weeklyHours"], 1)
        d["loadPercent"] = round(100 * d["weeklyHours"] / 40)
        out.append(d)
    return sorted(out, key=lambda d: -d["loadPercent"])


# ------------------------------------------------------------------- coordinator


# Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)
def ui_swaps(db: Session, p: Principal) -> list[dict[str, Any]]:
    secs = set(db.scalars(section_ids_stmt(p, "workload.read"))) | set(
        db.scalars(section_ids_stmt(p, "assessment.read"))
    )
    if not secs:
        return []
    window = int(get_setting(db, p.institution_id, "clash.window_hours"))
    out = []
    for r, a, sec in db.execute(
        select(DeadlineChangeRequest, Assessment, Section)
        .join(Assessment, Assessment.id == DeadlineChangeRequest.assessment_id)
        .join(Section, Section.id == Assessment.section_id)
        .where(Assessment.section_id.in_(secs))
        .order_by(DeadlineChangeRequest.created_at.desc())
    ).all():
        who = db.get(User, r.requested_by)
        near = (
            db.execute(
                select(Course.code)
                .join(Section, Section.course_id == Course.id)
                .join(Assessment, Assessment.section_id == Section.id)
                .where(
                    Section.cohort_id == sec.cohort_id,
                    Section.id != sec.id,
                    Assessment.state == "published",
                    Assessment.due_at > r.proposed_due_at - timedelta(hours=window),
                    Assessment.due_at < r.proposed_due_at + timedelta(hours=window),
                )
            )
            .scalars()
            .all()
            if sec.cohort_id
            else []
        )
        out.append(
            {
                "id": str(r.id),
                "courseId": str(sec.id),
                "courseCode": sec.course.code,
                "assessmentTitle": a.title,
                "instructor": who.full_name if who else "",
                "currentDeadline": _iso(a.due_at),
                "requestedDeadline": _iso(r.proposed_due_at),
                "reason": r.reason,
                "status": {"open": "pending", "accepted": "approved"}.get(r.status, "rejected"),
                "conflictsWith": sorted(set(near)),
                "at": _iso(r.created_at),
                "decisionComment": r.decision_comment,
            }
        )
    return out


# Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)
def ui_review_swap(db: Session, p: Principal, swap_id: uuid.UUID, decision: str, comment: str) -> dict[str, Any]:
    r = db.get(DeadlineChangeRequest, swap_id)
    if r is None:
        raise NotFound()
    decide_swap(db, p, r, decision == "approved", comment)
    db.commit()
    return next(x for x in ui_swaps(db, p) if x["id"] == str(swap_id))


def ui_deadline_distribution(db: Session, p: Principal, weeks: int = 8) -> list[dict[str, Any]]:
    secs = _coordinator_sections(db, p)
    tz = zone(p.user.timezone)
    ws = workload_math.week_start(utcnow().astimezone(tz).date())
    start = datetime.combine(ws, time(0), tzinfo=tz)
    out = [
        {
            "week": f"W{i + 1}",
            "weekStart": (ws + timedelta(weeks=i)).isoformat(),
            "assignments": 0,
            "quizzes": 0,
            "exams": 0,
            "projects": 0,
        }
        for i in range(weeks)
    ]
    bucket = {
        "assignment": "assignments",
        "lab": "assignments",
        "quiz": "quizzes",
        "exam": "exams",
        "project": "projects",
        "presentation": "projects",
    }
    for a, _c in _deadlines_in(db, secs, start, start + timedelta(weeks=weeks)):
        i = (a.due_at.astimezone(tz).date() - ws).days // 7
        out[i][bucket.get(a.kind, "assignments")] += 1
    return out


# ==================================================================================================
# F16 / FR-16 — Time Tracking per Task
# ==================================================================================================


# --------------------------------------------------------------- time tracking
def _assessment_for_student(db: Session, p: Principal, assessment_id: uuid.UUID | None) -> None:
    if assessment_id is None:
        return
    a = db.get(Assessment, assessment_id)
    if a is None or not is_enrolled(db, p.id, a.section_id):
        raise NotFound("We couldn't find that assessment in your courses.")


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
def start_timer(db: Session, p: Principal, assessment_id: uuid.UUID | None, note: str) -> TimeEntry:
    _assessment_for_student(db, p, assessment_id)
    now = utcnow()
    e = TimeEntry(
        student_id=p.id,
        assessment_id=assessment_id,
        started_at=now,
        last_resumed_at=now,
        state="running",
        source="timer",
        note=note,
    )
    try:
        with db.begin_nested():
            db.add(e)
            db.flush()
    except IntegrityError as exc:
        raise Conflict("A timer is already running. Stop it before starting another.", code="TIMER_RUNNING") from exc
    return e


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
def pause_timer(db: Session, p: Principal, entry_id: uuid.UUID) -> TimeEntry:
    e = _timer(db, p, entry_id)
    if e.state != "running":
        raise Conflict("This timer isn't running.", code="TIMER_STATE")
    now = utcnow()
    assert e.last_resumed_at is not None
    e.accumulated_seconds += int((now - e.last_resumed_at).total_seconds())
    e.state, e.last_resumed_at = "paused", None
    return e


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
def resume_timer(db: Session, p: Principal, entry_id: uuid.UUID) -> TimeEntry:
    e = _timer(db, p, entry_id)
    if e.state != "paused":
        raise Conflict("This timer isn't paused.", code="TIMER_STATE")
    e.state, e.last_resumed_at = "running", utcnow()
    return e


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
def stop_timer(db: Session, p: Principal, entry_id: uuid.UUID) -> TimeEntry:
    e = _timer(db, p, entry_id)
    if e.state == "stopped":
        raise Conflict("This timer is already stopped.", code="TIMER_STATE")
    now = utcnow()
    if e.state == "running" and e.last_resumed_at:
        e.accumulated_seconds += int((now - e.last_resumed_at).total_seconds())
    e.state, e.ended_at, e.last_resumed_at = "stopped", now, None
    return e


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
def manual_entry(
    db: Session, p: Principal, assessment_id: uuid.UUID | None, start: datetime, end: datetime, note: str
) -> TimeEntry:
    _assessment_for_student(db, p, assessment_id)
    if end <= start:
        raise ValidationFailed("The end time must be after the start time.")
    if end - start > timedelta(hours=16):
        raise ValidationFailed("Log at most 16 hours in one entry.")
    if end > utcnow() + timedelta(minutes=5):
        raise ValidationFailed("You can't log time in the future.")
    e = TimeEntry(
        student_id=p.id,
        assessment_id=assessment_id,
        started_at=start,
        ended_at=end,
        accumulated_seconds=int((end - start).total_seconds()),
        state="stopped",
        source="manual",
        note=note,
    )
    db.add(e)
    db.flush()
    return e


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
def weekly_time_summary(db: Session, student: User, week_of: date | None = None) -> dict[str, Any]:
    tz = zone(student.timezone)
    from app.controllers.workload_math import week_start

    ws = week_start(week_of or utcnow().astimezone(tz).date())
    s = datetime.combine(ws, time(0), tzinfo=tz)
    e = s + timedelta(days=7)
    rows = db.execute(
        select(TimeEntry, Course.code)
        .outerjoin(Assessment, Assessment.id == TimeEntry.assessment_id)
        .outerjoin(Section, Section.id == Assessment.section_id)
        .outerjoin(Course, Course.id == Section.course_id)
        .where(
            TimeEntry.student_id == student.id,
            TimeEntry.state == "stopped",
            TimeEntry.started_at >= s,
            TimeEntry.started_at < e,
        )
    ).all()
    by_course: dict[str, float] = defaultdict(float)
    by_day: dict[str, float] = defaultdict(float)
    for te, code in rows:
        h = te.accumulated_seconds / 3600
        by_course[code or "Unassigned"] += h
        by_day[te.started_at.astimezone(tz).date().isoformat()] += h
    return {
        "week_start": ws,
        "total_hours": round(sum(by_course.values()), 2),
        "by_course": {k: round(v, 2) for k, v in by_course.items()},
        "by_day": {k: round(v, 2) for k, v in sorted(by_day.items())},
        "timezone": student.timezone,
    }


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
def _timer_out(db: Session, t: TimeEntry, tz: ZoneInfo) -> dict[str, Any]:
    a = db.get(Assessment, t.assessment_id) if t.assessment_id else None
    sec = db.get(Section, a.section_id) if a else None
    return {
        "id": str(t.id),
        "taskId": str(a.id) if a else "",
        "taskTitle": a.title if a else (t.note or "General study"),
        "courseCode": sec.course.code if sec else "",
        "date": t.started_at.astimezone(tz).date().isoformat(),
        "minutes": round(t.accumulated_seconds / 60),
        "mode": "focus",
        "completed": t.state == "stopped",
    }


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
def ui_timer_sessions(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require("studyplan.manage")
    tz = zone(p.user.timezone)
    rows = db.scalars(
        select(TimeEntry).where(TimeEntry.student_id == p.id).order_by(TimeEntry.started_at.desc()).limit(200)
    )
    return [_timer_out(db, t, tz) for t in rows]


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
def ui_log_timer(
    db: Session, p: Principal, task_id: str, minutes: int, mode: str, note: str, when: datetime | None = None
) -> dict[str, Any]:
    """Records a finished focus session as a time entry. Break periods aren't study time and aren't stored."""
    p.require("studyplan.manage")
    if mode != "focus":
        return {"stored": False}
    try:
        aid: uuid.UUID | None = uuid.UUID(task_id)
    except (TypeError, ValueError):
        aid = None
    end = min(when, utcnow()) if when is not None else utcnow()
    t = manual_entry(db, p, aid, end - timedelta(minutes=max(1, minutes)), end, note or "Focus session")
    db.commit()
    return _timer_out(db, t, zone(p.user.timezone))


def ui_study_hours(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Hours logged per weekday this week and last week (own time entries and reported effort)."""
    tz = zone(p.user.timezone)
    ws = workload_math.week_start(utcnow().astimezone(tz).date())
    cur: dict[int, float] = defaultdict(float)
    prev: dict[int, float] = defaultdict(float)
    since = datetime.combine(ws - timedelta(days=7), time(0), tzinfo=tz)
    for t in db.scalars(select(TimeEntry).where(TimeEntry.student_id == p.id, TimeEntry.started_at >= since)):
        d = t.started_at.astimezone(tz).date()
        (cur if d >= ws else prev)[d.weekday()] += t.accumulated_seconds / 3600
    return [{"day": WEEKDAYS[i][:3], "hours": round(cur[i], 1), "prev": round(prev[i], 1)} for i in range(7)]


# ---------------------------------------------------------------- F16: advisor time tracking


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
def advisee_time_tracking(db: Session, p: Principal, student_id: uuid.UUID, days: int = 28) -> dict[str, Any]:
    """F16 — an Academic Advisor compares an advisee's logged time with the student's own estimates.
    Needs `timelog.read_assigned` and the student's "detail" advisor visibility; every read is audited."""
    p.require("timelog.read_assigned")
    if advisor_level(db, p, student_id) != "detail":
        raise NotFound("This student shares only aggregate information with advisors.")
    student = db.get(User, student_id)
    if student is None:
        raise NotFound()
    now = utcnow()
    since = now - timedelta(days=days)
    logged: dict[uuid.UUID | None, float] = defaultdict(float)
    for e in db.scalars(
        select(TimeEntry).where(
            TimeEntry.student_id == student_id, TimeEntry.state == "stopped", TimeEntry.started_at >= since
        )
    ):
        logged[e.assessment_id] += (e.accumulated_seconds or 0) / 3600
    items = student_items(db, student, since, now + timedelta(days=28))
    rows = []
    seen: set[uuid.UUID] = set()
    for it in items:
        if it.source != "assessment":
            continue
        seen.add(it.id)
        est = db.scalar(
            select(StudentEstimate.hours)
            .where(StudentEstimate.student_id == student_id, StudentEstimate.assessment_id == it.id)
            .order_by(StudentEstimate.created_at.desc())
            .limit(1)
        )
        estimated = float(est) if est is not None else float(it.effort_hours or 0)
        actual = round(logged.get(it.id, 0.0), 2)
        rows.append(
            {
                "assessmentId": str(it.id),
                "title": it.title,
                "courseCode": it.course_code,
                "dueAt": _iso(it.due_at),
                "estimatedHours": round(estimated, 2),
                "estimateSource": "student" if est is not None else "instructor",
                "loggedHours": actual,
                "varianceHours": round(actual - estimated, 2),
                "submitted": it.submitted,
            }
        )
    other = round(sum(v for k, v in logged.items() if k is None or k not in seen), 2)
    record(
        db,
        "read.advisee_time_logs",
        category="read",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="user",
        target_id=student_id,
        ip=p.ip,
        summary="Advisor viewed a student's time logs",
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


# ==================================================================================================
# F17 / FR-17 — Multi-Channel Reminders
# ==================================================================================================


class _SafeDict(dict[str, Any]):
    def __missing__(self, key: str) -> str:
        return ""


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
def render(
    kind: str, locale: str, ctx: dict[str, Any], overrides: dict[str, dict[str, str]] | None = None
) -> dict[str, str]:
    table = TEMPLATES.get(locale) or TEMPLATES["en"]
    tpl = dict(table.get(kind) or TEMPLATES["en"][kind])
    if overrides and kind not in LOCKED_TEMPLATE_KINDS:
        tpl.update({k: v for k, v in (overrides.get(kind) or {}).items() if k in TEMPLATE_FIELDS})
    safe = _SafeDict(ctx)
    return {k: v.format_map(safe) for k, v in tpl.items()}


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
def quiet_hours_end(prefs: UserPreferences | None, tz_name: str, now: datetime) -> datetime | None:
    """If `now` falls inside the user's quiet hours, return the UTC instant they
    end; otherwise None. Handles windows that cross midnight and DST changes
    (the end is computed as a local wall-clock time, then converted)."""
    if prefs is None or not prefs.quiet_hours_start or not prefs.quiet_hours_end:
        return None
    start, end = _parse_hhmm(prefs.quiet_hours_start), _parse_hhmm(prefs.quiet_hours_end)
    if start == end:
        return None
    tz = zone(tz_name)
    local = now.astimezone(tz)
    t = local.time()
    if start < end:
        inside = start <= t < end
        end_day = local.date()
    else:  # crosses midnight
        inside = t >= start or t < end
        end_day = local.date() if t < end else local.date() + timedelta(days=1)
    if not inside:
        return None
    end_local = datetime.combine(end_day, end, tzinfo=tz)
    # Normalize through UTC (handles a wall time that falls in a DST gap).
    return end_local.astimezone(zone("UTC"))


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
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
    """Create an in-app notification and queue channel deliveries.
    Returns None when the user opted out or the key was already used."""
    now = now or utcnow()
    if idempotency_key and db.scalar(select(Notification.id).where(Notification.idempotency_key == idempotency_key)):
        return None
    prefs = _notifications_prefs(db, user.id)
    if kind not in MANDATORY_KINDS and prefs and prefs.events.get(kind) is False:
        return None
    text = render(kind, user.locale, ctx, template_overrides(db, user.institution_id))
    n = Notification(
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
            db.add(n)
            db.flush()
    except IntegrityError:
        return None  # concurrent duplicate
    queue_event(
        db,
        user.id,
        {"type": "notification", "id": str(n.id), "kind": kind, "title": n.title, "data": n.data},
    )
    channels = (prefs.channels if prefs else None) or {"email": True}
    quiet_end = quiet_hours_end(prefs, user.timezone, now)
    for channel in ("email", "sms"):
        if not channels.get(channel):
            continue
        to = user.email if channel == "email" else user.phone
        provider = email_provider() if channel == "email" else sms_provider()
        d = NotificationDelivery(
            notification_id=n.id,
            user_id=user.id,
            channel=channel,
            provider=provider.name,
            simulated=provider.simulated,
            to_address=to or "",
            subject=text["title"][:200],
            body=text["body"] if provider.simulated and get_settings().env != "production" else None,
            idempotency_key=f"{idempotency_key or n.id}:{channel}",
        )
        if not to:
            d.status, d.last_error = "skipped", "No address on file for this channel"
        elif quiet_end is not None:
            d.status, d.next_attempt_at = "deferred", quiet_end
        else:
            d.status, d.next_attempt_at = "queued", now
            enqueue_after_commit(db, "lms.deliver_now")
        db.add(d)
    db.flush()
    return n


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
def notify_guardians(db: Session, student: User, kind: str, ctx: dict[str, Any], field: str, key: str) -> int:
    allowed = set(get_setting(db, student.institution_id, "guardian.allowed_fields"))
    if field not in allowed:
        return 0
    links = db.scalars(
        select(GuardianLink).where(
            GuardianLink.student_id == student.id,
            GuardianLink.status == "active",
            GuardianLink.verified_at.is_not(None),
            GuardianLink.notify.is_(True),
        )
    ).all()
    count = 0
    for link in links:
        if field not in link.permitted_fields:
            continue
        guardian = db.get(User, link.guardian_id)
        if guardian and notify(db, guardian, kind, ctx, idempotency_key=f"{key}:g:{guardian.id}"):
            count += 1
    return count


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
def send_transactional_email(db: Session, user: User, kind: str, ctx: dict[str, Any], key: str) -> NotificationDelivery:
    """Security emails (OTP, password reset): bypass preferences and quiet
    hours, send immediately, never create an in-app copy of the secret."""
    text = render(kind, user.locale, ctx)
    provider = email_provider()
    keep_body = provider.simulated and get_settings().env != "production"
    d = NotificationDelivery(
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
    db.add(d)
    db.flush()
    # The rendered text is passed directly: for a real provider it isn't stored (it may hold a code or link).
    deliver(db, d, content=text["body"])
    return d


def _delivery_content(db: Session, d: NotificationDelivery) -> str | None:
    """Message text for a delivery: the stored copy (simulated, non-production) or the in-app notification
    it belongs to. Security emails keep no copy, so a retry of one has nothing to send."""
    if d.body:
        return d.body
    if d.notification_id:
        n = db.get(Notification, d.notification_id)
        if n is not None:
            return n.body
    return None


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
def deliver(db: Session, d: NotificationDelivery, now: datetime | None = None, content: str | None = None) -> None:
    """One attempt. Idempotent: terminal deliveries are never re-sent."""
    if d.status in TERMINAL:
        return
    now = now or utcnow()
    text = content if content is not None else _delivery_content(db, d)
    if text is None:
        # Never send an empty message. Security emails aren't retained, so the user requests a new one.
        d.status, d.next_attempt_at = "failed", None
        d.last_error = "Message text not retained for retry; ask the user to request a new code or link"
        db.flush()
        return
    inst = None
    if d.user_id:
        u = db.get(User, d.user_id)
        inst = u.institution_id if u else None
    max_attempts = get_setting(db, inst, "notifications.retry_max_attempts") if inst else 5
    base = get_setting(db, inst, "notifications.retry_base_seconds") if inst else 60
    d.attempts += 1
    try:
        if d.channel == "email":
            res = email_provider().send(d.to_address, d.subject, text, d.idempotency_key)
        elif d.channel == "sms":
            res = sms_provider().send(d.to_address, text or d.subject, d.idempotency_key)
        else:
            d.status, d.last_error = "skipped", "No provider configured for this channel"
            return
        d.status, d.provider_message_id, d.provider, d.simulated = (
            res.status,
            res.provider_message_id,
            res.provider,
            res.simulated,
        )
        d.last_error = None
        d.next_attempt_at = None
    except ProviderError as exc:
        d.last_error = str(exc)[:300]
        if d.attempts >= max_attempts:
            d.status, d.next_attempt_at = "failed", None
        else:
            d.status = "queued"
            d.next_attempt_at = now + timedelta(seconds=base * 2 ** (d.attempts - 1))
    db.flush()


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
def process_due_deliveries(db: Session, now: datetime | None = None, limit: int = 200) -> int:
    now = now or utcnow()
    rows = db.scalars(
        select(NotificationDelivery)
        .where(
            NotificationDelivery.status.in_(("queued", "deferred")),
            NotificationDelivery.next_attempt_at <= now,
        )
        .order_by(NotificationDelivery.next_attempt_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    ).all()
    for d in rows:
        if d.status == "deferred":
            d.status = "queued"
        deliver(db, d, now)
    return len(rows)


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
def send_reminders(db: Session, now: datetime | None = None) -> int:
    now = now or utcnow()
    sent = 0
    for inst in db.scalars(select(Institution)):
        offsets = sorted(int(o) for o in get_setting(db, inst.id, "reminders.offsets_minutes"))
        if not offsets:
            continue
        horizon = now + timedelta(minutes=max(offsets))
        rows = db.execute(
            enrolled_published_assessments(inst.id).where(
                Assessment.due_at > now - timedelta(days=60),
                Assessment.due_at <= horizon + timedelta(days=60),
            )
        ).all()
        if not rows:
            continue
        overrides, submitted = _overrides_and_submissions(db, {a.id for a, _, _ in rows})
        for a, code, sid in rows:
            if (a.id, sid) in submitted:
                continue
            due = max(a.due_at, overrides.get((a.id, sid), a.due_at))
            if not (now < due <= horizon):
                continue
            applicable = [o for o in offsets if due - timedelta(minutes=o) <= now]
            if not applicable:
                continue
            offset = min(applicable)
            student = db.get(User, sid)
            if student is None:
                continue
            key = f"reminder:{a.id}:{sid}:{int(due.timestamp())}:{offset}"
            ctx = {
                "title": a.title,
                "course": code,
                "when": format_when(due, student.timezone),
                "relative": _relative(offset),
            }
            if notify(db, student, "reminder", ctx, data={"assessment_id": str(a.id)}, idempotency_key=key, now=now):
                sent += 1
                notify_guardians(db, student, "reminder", ctx, "deadlines", key)
    db.flush()
    return sent


# ------------------------------------------------------------------- notifications


def _notification_out(n: Notification) -> dict[str, Any]:
    d = n.data or {}
    link = None
    if d.get("assessment_id"):
        link = f"/assignments/{d['assessment_id']}"
    elif d.get("request_id") or d.get("extension_id"):
        link = "/extensions"
    elif d.get("ticket_id"):
        link = "/support"
    return {
        "id": str(n.id),
        "category": UI_NOTIFICATION_CATEGORY.get(n.kind, "system"),
        "kind": n.kind,
        "title": n.title,
        "body": n.body,
        "why": n.why,
        "at": _iso(n.created_at),
        "read": n.read_at is not None,
        "link": link,
        "courseCode": d.get("course_code"),
    }


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
def ui_notifications(db: Session, p: Principal) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(Notification).where(Notification.user_id == p.id).order_by(Notification.created_at.desc()).limit(200)
    )
    return [_notification_out(n) for n in rows]


def ui_notification_read(db: Session, p: Principal, nid: uuid.UUID) -> dict[str, Any]:
    n = _own_notification(db, p, nid)
    n.read_at = n.read_at or utcnow()
    db.commit()
    return {"ok": True}


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
def ui_notifications_read_all(db: Session, p: Principal) -> dict[str, Any]:
    db.execute(
        update(Notification)
        .where(Notification.user_id == p.id, Notification.read_at.is_(None))
        .values(read_at=utcnow())
    )
    db.commit()
    return {"ok": True}


def ui_notification_delete(db: Session, p: Principal, nid: uuid.UUID) -> dict[str, Any]:
    db.delete(_own_notification(db, p, nid))
    db.commit()
    return {"deleted": True}


# ---------------------------------------------------------------- F17: staff reminders


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
def send_staff_reminders(db: Session, now: datetime | None = None) -> int:
    """F17 — Multi-Channel Reminders for staff actors (in-app + the channels each user chose):
    - Registrar: an upcoming exam sitting in a published timetable, at the configured reminder offsets.
    - Help Desk: an open ticket assigned to them (or unassigned) that is nearing its target time.
    Idempotent: one reminder per item, recipient and offset."""
    now = now or utcnow()
    sent = 0
    for inst in db.scalars(select(Institution)):
        offsets = sorted(int(o) for o in get_setting(db, inst.id, "reminders.offsets_minutes"))
        if offsets:
            horizon = now + timedelta(minutes=max(offsets))
            registrars = _role_holders(db, inst.id, "registrar")
            if registrars:
                rows = db.execute(
                    join_section_course(
                        select(ExamSession, Assessment, Course.code).join(
                            Assessment, Assessment.id == ExamSession.assessment_id
                        )
                    )
                    .join(Term, Term.id == ExamSession.term_id)
                    .where(
                        Assessment.institution_id == inst.id,
                        Assessment.canceled_at.is_(None),
                        Term.timetable_published_at.is_not(None),
                        ExamSession.starts_at > now,
                        ExamSession.starts_at <= horizon,
                    )
                ).all()
                for es, a, code in rows:
                    applicable = [o for o in offsets if es.starts_at - timedelta(minutes=o) <= now]
                    if not applicable:
                        continue
                    offset = min(applicable)
                    for r in registrars:
                        ctx = {
                            "title": f"Exam sitting: {code} {a.title}",
                            "context": f"Room {es.room or 'TBA'}",
                            "when": format_when(es.starts_at, r.timezone),
                            "relative": _relative(offset),
                            "why": "You manage the exam timetable for your institution.",
                        }
                        if notify(
                            db,
                            r,
                            "staff_reminder",
                            ctx,
                            data={"exam_session_id": str(es.id)},
                            idempotency_key=f"reminder:exam:{es.id}:{r.id}:{offset}",
                            now=now,
                        ):
                            sent += 1
        agents = _role_holders(db, inst.id, "support")
        if not agents:
            continue
        tickets = db.scalars(
            select(SupportTicket).where(
                SupportTicket.institution_id == inst.id, SupportTicket.status.in_(("open", "in_progress", "waiting"))
            )
        ).all()
        for t in tickets:
            target = t.created_at + timedelta(hours=TICKET_TARGET_HOURS.get(t.priority, 72))
            left = target - now
            # Remind once when 25 % of the target window remains, and once when it is overdue.
            window = timedelta(hours=TICKET_TARGET_HOURS.get(t.priority, 72)) * 0.25
            stage = "overdue" if left <= timedelta(0) else ("due_soon" if left <= window else None)
            if stage is None:
                continue
            recipients = [a for a in agents if t.assignee_id in (None, a.id)]
            for r in recipients:
                ctx = {
                    "title": f"Ticket: {t.subject[:80]}",
                    "context": f"{t.priority.capitalize()} priority",
                    "when": format_when(target, r.timezone),
                    "relative": "overdue" if stage == "overdue" else "soon",
                    "why": "You work the help-desk queue and this ticket is nearing its target time.",
                }
                if notify(
                    db,
                    r,
                    "staff_reminder",
                    ctx,
                    data={"ticket_id": str(t.id)},
                    idempotency_key=f"reminder:ticket:{t.id}:{r.id}:{stage}",
                    now=now,
                ):
                    sent += 1
    db.flush()
    return sent


# ==================================================================================================
# F18 / FR-18 — Escalation Alerts
# ==================================================================================================


# Feature F18 / FR-18 — Escalation Alerts (Owner: Member 4)
def alerts_for(db: Session, p: Principal, limit: int = 200) -> list[tuple[EscalationAlert, str]]:
    """Escalation alerts addressed to the caller (and only those), newest first, with the student's name."""
    rows = db.scalars(
        select(EscalationAlert)
        .where(cast(EscalationAlert.recipient_ids, JSONB).contains([str(p.id)]))
        .order_by(EscalationAlert.created_at.desc())
        .limit(limit)
    ).all()
    names = dict(db.execute(select(User.id, User.full_name).where(User.id.in_({a.student_id for a in rows}))).all())
    return [(a, names.get(a.student_id, "")) for a in rows]


# Feature F18 / FR-18 — Escalation Alerts (Owner: Member 4)
def acknowledge_alert(db: Session, p: Principal, alert_id: uuid.UUID) -> tuple[EscalationAlert, str]:
    """Marks an alert as reviewed by one of its recipients (audited once). It changes nothing about the student."""
    a = db.get(EscalationAlert, alert_id)
    if a is None or str(p.id) not in a.recipient_ids:
        raise NotFound()
    if a.status != "acknowledged":
        a.status = "acknowledged"
        record(
            db,
            "academic.alert_acknowledged",
            category="academic",
            actor_id=p.id,
            institution_id=p.institution_id,
            target_type="escalation_alert",
            target_id=a.id,
            ip=p.ip,
            summary=f"Escalation alert ({a.rule_key}) acknowledged",
        )
    student = db.get(User, a.student_id)
    return a, student.full_name if student else ""


# Feature F18 / FR-18 — Escalation Alerts (Owner: Member 4)
def _alert(
    db: Session,
    student: User,
    rule: str,
    level: str,
    reasons: list[dict[str, str]],
    recipients: list[User],
    run_key: str,
    summary: str,
    why: str,
) -> bool:
    if db.scalar(select(EscalationAlert.id).where(EscalationAlert.run_key == run_key)):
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
        notify(
            db,
            r,
            "escalation",
            {"student_name": student.full_name if r.id != student.id else "You", "summary": summary, "why": why},
            data={"student_id": str(student.id), "rule": rule, "reasons": reasons},
            idempotency_key=f"{run_key}:{r.id}",
        )
    db.flush()
    return True


# Feature F18 / FR-18 — Escalation Alerts (Owner: Member 4)
def run_escalations(db: Session, now: datetime | None = None) -> int:
    now = now or utcnow()
    created = 0
    for inst in db.scalars(select(Institution)):
        rules = get_setting(db, inst.id, "escalation.rules")
        window = timedelta(days=int(rules["repeated_missed_window_days"]))
        rows = db.execute(
            enrolled_published_assessments(inst.id).where(
                Assessment.due_at < now,
                Assessment.due_at >= now - window,
            )
        ).all()
        overrides, submitted = _overrides_and_submissions(db, {a.id for a, _, _ in rows})
        misses: dict[uuid.UUID, list[tuple[Assessment, str]]] = {}
        for a, code, sid in rows:
            due = max(a.due_at, overrides.get((a.id, sid), a.due_at))
            if due < now and (a.id, sid) not in submitted:
                misses.setdefault(sid, []).append((a, code))
        for sid, items in misses.items():
            student = db.get(User, sid)
            if student is None:
                continue
            if rules["missed_enabled"]:
                for a, code in items:
                    if _alert(
                        db,
                        student,
                        "missed",
                        "watch",
                        [{"code": "MISSED", "text": f"No submission for {code} {a.title}."}],
                        [student],
                        f"esc:missed:{a.id}:{sid}",
                        f"You missed {code} {a.title}.",
                        "Nothing was submitted by the due date. You can contact your instructor.",
                    ):
                        created += 1
            if len(items) >= int(rules["repeated_missed_threshold"]):
                recipients: list[User] = []
                if rules["notify_advisor"]:
                    recipients += _advisors(db, sid)
                if rules["notify_instructor"]:
                    for sec in {a.section_id for a, _ in items}:
                        recipients += _section_staff(db, sec, "instructor")
                # F18: teaching assistants of the affected sections and linked guardians are told too.
                if rules.get("notify_ta", True):
                    for sec in {a.section_id for a, _ in items}:
                        recipients += _section_staff(db, sec, "teaching_assistant")
                if rules.get("notify_guardian", True):
                    recipients += _guardian_recipients(db, student, "submission_status")
                recipients = list({r.id: r for r in recipients}.values())
                bucket = now.date().isoformat()
                reasons = [
                    {
                        "code": "REPEATED_MISSED",
                        "text": f"{len(items)} missed assessments in the last {window.days} days.",
                    }
                ]
                if recipients and _alert(
                    db,
                    student,
                    "repeated_missed",
                    "elevated",
                    reasons,
                    recipients,
                    f"esc:repeat:{sid}:{bucket}",
                    f"{len(items)} missed assessments in {window.days} days.",
                    "You support this student, and the repeated-missed rule fired. Review before acting.",
                ):
                    created += 1
        # At-risk for advised students.
        order = ["none", "watch", "elevated", "high"]
        min_level = order.index(rules["at_risk_min_level"])
        for adv in db.scalars(select(AdvisorAssignment).where(AdvisorAssignment.active.is_(True))):
            student = db.get(User, adv.student_id)
            if student is None or student.institution_id != inst.id:
                continue
            risk = student_risk(db, student, now)
            if order.index(risk["level"]) >= min_level:
                advisor = db.get(User, adv.advisor_id)
                if advisor and _alert(
                    db,
                    student,
                    "at_risk",
                    risk["level"],
                    risk["reasons"],
                    [advisor],
                    f"esc:risk:{student.id}:{now.date().isocalendar()[1]}:{risk['level']}",
                    "Early-warning level: " + risk["level"] + ".",
                    "You're this student's advisor and the early-warning rule fired.",
                ):
                    created += 1
    return created


# ---------------------------------------------------------------- F18: escalation recipients


# Feature F18 / FR-18 — Escalation Alerts (Owner: Member 4)
def _guardian_recipients(db: Session, student: User, field: str = "submission_status") -> list[User]:
    """F18 — linked guardians who opted into notifications and may see `field` for this student."""
    allowed = set(get_setting(db, student.institution_id, "guardian.allowed_fields"))
    if field not in allowed:
        return []
    out = []
    for link in db.scalars(
        select(GuardianLink).where(
            GuardianLink.student_id == student.id,
            GuardianLink.status == "active",
            GuardianLink.verified_at.is_not(None),
            GuardianLink.revoked_at.is_(None),
            GuardianLink.notify.is_(True),
        )
    ):
        if field in (link.permitted_fields or []):
            g = db.get(User, link.guardian_id)
            if g is not None:
                out.append(g)
    return out


# ==================================================================================================
# F19 / FR-19 — Group Project Task Board
# ==================================================================================================


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
# Collaboration use cases: boards/cards (with activity history), announcements
# (scoped, pinned, scheduled), assignment discussions (mentions, accepted
# answers, moderation).


# ------------------------------------------------------------------- boards
def _collaboration_activity(db: Session, card: Card, p: Principal, action: str, **detail: object) -> None:
    db.add(
        CardActivity(
            card_id=card.id, actor_id=p.id, action=action, detail={k: str(v) for k, v in detail.items()}, at=utcnow()
        )
    )


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def create_board(db: Session, p: Principal, body: BoardIn) -> Board:
    ctx = section_ctx(db, body.section_id)
    staff = can_on_section(p, "board.manage", ctx)
    student = p.has_self("self.read") and is_enrolled(db, p.id, body.section_id)
    if not (staff or student):
        raise PermissionDenied()
    members = set(body.member_ids) | ({p.id} if student else set())
    for m in members:
        if not is_enrolled(db, m, body.section_id):
            raise ValidationFailed("Every member must be enrolled in this section.", code="MEMBER_NOT_ENROLLED")
    if body.role_requirements and not staff:
        raise PermissionDenied("Only course staff can define project roles.")
    b = Board(
        section_id=body.section_id,
        assessment_id=body.assessment_id,
        name=body.name,
        created_by=p.id,
        role_requirements=[x.strip()[:60] for x in body.role_requirements if x.strip()],
    )
    b.columns = [BoardColumn(name=n, position=i) for i, n in enumerate(body.columns)]
    db.add(b)
    db.flush()
    for m in members:
        db.add(BoardMember(board_id=b.id, user_id=m, role=body.member_roles.get(m, "Member")[:60]))
    db.flush()
    return b


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def set_columns(db: Session, p: Principal, b: Board, body: ColumnsIn) -> Board:
    existing = {c.id: c for c in b.columns}
    keep_ids = {c.id for c in body.columns if c.id}
    if not keep_ids <= set(existing):
        raise ValidationFailed("Unknown column.")
    removed = [c for cid, c in existing.items() if cid not in keep_ids]
    new_cols: list[BoardColumn] = []
    for i, c in enumerate(body.columns):
        col = existing[c.id] if c.id else BoardColumn(board_id=b.id, name=c.name, position=i)
        col.name, col.position = c.name, i
        if not c.id:
            db.add(col)
        new_cols.append(col)
    db.flush()
    for col in removed:
        n = db.scalar(select(func.count()).select_from(Card).where(Card.column_id == col.id)) or 0
        if n:
            target = body.move_cards_to
            if target is None or target not in {c.id for c in new_cols}:
                raise ValidationFailed(
                    f"Column '{col.name}' has cards. Choose a column to move them to.", code="COLUMN_NOT_EMPTY"
                )
            for card in db.scalars(select(Card).where(Card.column_id == col.id)):
                card.column_id = target
        db.delete(col)
    db.flush()
    db.refresh(b)
    return b


def _check_assignees(db: Session, b: Board, ids: list[uuid.UUID]) -> list[str]:
    for uid in ids:
        if not is_member(db, b.id, uid):
            raise ValidationFailed("Assignees must be members of this board.", code="ASSIGNEE_NOT_MEMBER")
    return [str(u) for u in ids]


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def create_card(db: Session, p: Principal, b: Board, body: CardIn) -> Card:
    if body.column_id not in {c.id for c in b.columns}:
        raise ValidationFailed("Choose a column on this board.")
    pos = db.scalar(select(func.coalesce(func.max(Card.position), -1)).where(Card.column_id == body.column_id)) or 0
    card = Card(
        board_id=b.id,
        column_id=body.column_id,
        title=body.title,
        description=body.description,
        due_at=body.due_at,
        effort_hours=body.effort_hours,
        labels=body.labels,
        assignee_ids=_check_assignees(db, b, body.assignee_ids),
        checklist=[c.model_dump() for c in body.checklist],
        position=int(pos) + 1,
    )
    db.add(card)
    db.flush()
    _collaboration_activity(db, card, p, "created", title=card.title)
    return card


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def update_card(db: Session, p: Principal, b: Board, card: Card, body: CardPatch) -> Card:
    changes = body.model_dump(exclude_unset=True)
    if "assignee_ids" in changes:
        changes["assignee_ids"] = _check_assignees(db, b, body.assignee_ids or [])
    if "checklist" in changes:
        changes["checklist"] = [c.model_dump() for c in body.checklist or []]
    if "file_ids" in changes:
        changes["file_ids"] = [str(f) for f in body.file_ids or []]
    for k, v in changes.items():
        setattr(card, k, v)
    _collaboration_activity(db, card, p, "updated", fields=",".join(sorted(changes)))
    db.flush()
    return card


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def move_card(db: Session, p: Principal, b: Board, card: Card, column_id: uuid.UUID, position: int) -> Card:
    """Used by both drag-and-drop and the 'Move to' menu (WCAG 2.5.7)."""
    if column_id not in {c.id for c in b.columns}:
        raise ValidationFailed("Choose a column on this board.")
    old_col = card.column_id
    siblings = list(
        db.scalars(select(Card).where(Card.column_id == column_id, Card.id != card.id).order_by(Card.position))
    )
    position = min(position, len(siblings))
    siblings.insert(position, card)
    card.column_id = column_id
    for i, c in enumerate(siblings):
        c.position = i
    _collaboration_activity(db, card, p, "moved", from_column=old_col, to_column=column_id, position=position)
    db.flush()
    return card


# ------------------------------------------------------- ML insight for every role


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def _ml_card(
    db: Session,
    role: str,
    title: str,
    summary: str,
    items: list[dict[str, Any]],
    *,
    task: str | None = None,
    personal: PersonalModel | None = None,
    method: str | None = None,
) -> dict[str, Any]:
    mv = active_version(db, task) if task else None
    if method is None:
        method = "personal" if personal is not None and task is None else "ml" if mv else "rule_fallback"
    return {
        "role": role,
        "title": title,
        "summary": summary,
        "method": method,
        "model": {"task": mv.task, "version": mv.version, "algorithm": mv.algorithm, "data_label": mv.data_label}
        if mv
        else None,
        "personal": personal_out(personal) if personal is not None else None,
        "items": items,
        "disclaimer": DISCLAIMER if (mv or personal) else RULE_DISCLAIMER,
        "generated_at": utcnow(),
    }


def _forecast_items(rows: list[dict[str, Any]], min_n: int) -> list[dict[str, Any]]:
    items = []
    for w in rows:
        if w["students"] < min_n:
            items.append(
                {
                    "label": f"Week of {w['week_start']:%d %b}",
                    "value": "Hidden",
                    "detail": f"Fewer than {min_n} students",
                    "level": "neutral",
                }
            )
            continue
        share = w["high_pressure_share"] or 0.0
        items.append(
            {
                "label": f"Week of {w['week_start']:%d %b}",
                "value": f"{_pct(share)} of students",
                "detail": f"likely overloaded · avg {w['mean_hours']} h predicted",
                "probability": w["mean_overload_probability"],
                "level": "high" if share >= 0.4 else "medium" if share >= 0.2 else "low",
            }
        )
    return items


# ------------------------------------------------------------------- project boards (Kanban)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def _boards_for(db: Session, p: Principal) -> list[Board]:
    member = set(db.scalars(select(BoardMember.board_id).where(BoardMember.user_id == p.id)))
    staff = list(db.scalars(section_ids_stmt(p, "board.manage")))
    cond = Board.id.in_(member) if member else None
    if staff:
        cond = or_(cond, Board.section_id.in_(staff)) if cond is not None else Board.section_id.in_(staff)
    if cond is None:
        return []
    return list(db.scalars(select(Board).where(cond).order_by(Board.created_at)))


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def _card_out(db: Session, c: Card, cols: dict[uuid.UUID, str], names: dict[str, str], now: datetime) -> dict[str, Any]:
    aid = (c.assignee_ids or [None])[0]
    name = names.get(aid or "", "Unassigned")
    comments = db.execute(
        select(CardComment, User.full_name)
        .join(User, User.id == CardComment.author_id)
        .where(CardComment.card_id == c.id)
        .order_by(CardComment.created_at)
    ).all()
    return {
        "id": str(c.id),
        "column": cols.get(c.column_id, "todo"),
        "title": c.title,
        "projectId": str(c.board_id),
        "assigneeId": aid or "",
        "assigneeName": name,
        "assigneeInitials": initials_of(name) if aid else "–",
        "dueDate": _iso(c.due_at),
        "estimatedHours": float(c.effort_hours),
        "priority": c.priority,
        "labels": list(c.labels or []),
        "checklist": [{"text": x.get("text", ""), "done": bool(x.get("done"))} for x in (c.checklist or [])],
        "comments": [{"author": n, "text": cm.body, "at": _iso(cm.created_at)} for cm, n in comments],
        "attachments": len(c.file_ids or []),
        "description": c.description,
    }


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def ui_kanban_tasks(db: Session, p: Principal) -> list[dict[str, Any]]:
    boards = _boards_for(db, p)
    if not boards:
        return []
    now = utcnow()
    cols = {col.id: _column_key(col.name) for b in boards for col in b.columns}
    cards = db.scalars(select(Card).where(Card.board_id.in_([b.id for b in boards])).order_by(Card.position)).all()
    ids = {a for c in cards for a in (c.assignee_ids or [])}
    names = (
        {str(u.id): u.full_name for u in db.scalars(select(User).where(User.id.in_([uuid.UUID(i) for i in ids])))}
        if ids
        else {}
    )
    return [_card_out(db, c, cols, names, now) for c in cards]


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def ui_kanban_projects(db: Session, p: Principal) -> list[dict[str, Any]]:
    out = []
    for b in _boards_for(db, p):
        members = db.execute(
            select(User.id, User.full_name, BoardMember.role)
            .join(BoardMember, BoardMember.user_id == User.id)
            .where(BoardMember.board_id == b.id)
        ).all()
        sec = db.get(Section, b.section_id)
        out.append(
            {
                "id": str(b.id),
                "name": b.name,
                "courseCode": sec.course.code if sec else "",
                "members": [{"id": str(i), "name": n, "initials": initials_of(n), "role": r} for i, n, r in members],
                "roleRequirements": list(b.role_requirements or []),
                "canManage": can_manage(db, p, b),
            }
        )
    return out


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def ui_project_chat(db: Session, p: Principal, board_id: uuid.UUID) -> dict[str, Any]:
    board = get_board(db, p, board_id)
    member_ids = {m.user_id for m in db.scalars(select(BoardMember).where(BoardMember.board_id == board.id))}
    if can_manage(db, p, board):
        member_ids.add(board.created_by)
    conversation = db.scalar(select(Conversation).where(Conversation.board_id == board.id))
    if conversation is None:
        conversation = Conversation(
            institution_id=p.institution_id,
            board_id=board.id,
            subject=f"{board.name} group chat",
            members=[ConversationMember(user_id=user_id) for user_id in member_ids],
        )
        db.add(conversation)
        db.commit()
        db.refresh(conversation)
    return next(x for x in ui_conversations(db, p) if x["id"] == str(conversation.id))


GROUP_SIZE_MIN, GROUP_SIZE_MAX = 2, 10


def _group_project(db: Session, p: Principal, assessment_id: uuid.UUID) -> Assessment:
    """A project the caller may form groups for: course staff with board.manage on its section."""
    a = db.get(Assessment, assessment_id)
    if a is None or a.kind not in GROUP_PROJECT_KINDS or a.canceled_at is not None:
        raise NotFound()
    if not can_on_section(p, "board.manage", section_ctx(db, a.section_id)):
        raise NotFound()  # don't reveal projects in sections the caller doesn't staff
    return a


def _sync_board_chat(db: Session, board: Board) -> None:
    """Keep an existing group chat's members in step with the group (chats are created on first open)."""
    conv = db.scalar(select(Conversation).where(Conversation.board_id == board.id))
    if conv is None:
        return
    want = set(db.scalars(select(BoardMember.user_id).where(BoardMember.board_id == board.id))) | {board.created_by}
    have = {
        m.user_id: m
        for m in db.scalars(select(ConversationMember).where(ConversationMember.conversation_id == conv.id))
    }
    for uid in want - set(have):
        db.add(ConversationMember(conversation_id=conv.id, user_id=uid))
    for uid in set(have) - want:
        db.delete(have[uid])


def _group_project_out(db: Session, a: Assessment) -> dict[str, Any]:
    sec = db.get(Section, a.section_id)
    students = dict(
        db.execute(
            select(User.id, User.full_name)
            .join(Enrollment, Enrollment.student_id == User.id)
            .where(Enrollment.section_id == a.section_id, Enrollment.status == "active")
            .order_by(User.full_name)
        ).all()
    )
    boards = list(db.scalars(select(Board).where(Board.assessment_id == a.id).order_by(Board.created_at, Board.name)))
    placed: set[uuid.UUID] = set()
    groups = []
    for b in boards:
        ids = [i for i in db.scalars(select(BoardMember.user_id).where(BoardMember.board_id == b.id)) if i in students]
        placed.update(ids)
        members = sorted(
            ({"id": str(i), "name": students[i], "initials": initials_of(students[i])} for i in ids),
            key=lambda m: m["name"],
        )
        groups.append({"id": str(b.id), "name": b.name, "members": members})
    return {
        "assessmentId": str(a.id),
        "title": a.title,
        "kind": a.kind,
        "courseCode": sec.course.code if sec else "",
        "dueAt": _iso(a.due_at),
        "students": len(students),
        "groups": groups,
        "unassigned": [
            {"id": str(i), "name": n, "initials": initials_of(n)} for i, n in students.items() if i not in placed
        ],
    }


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def ui_project_groups(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Group projects in the sections the caller staffs, with their groups and who isn't placed yet.
    Empty for anyone who doesn't staff a section (students see their own group on the board page)."""
    secs = list(db.scalars(section_ids_stmt(p, "board.manage")))
    if not secs:
        return []
    rows = db.scalars(
        select(Assessment)
        .where(
            Assessment.section_id.in_(secs),
            Assessment.kind.in_(GROUP_PROJECT_KINDS),
            Assessment.canceled_at.is_(None),
            Assessment.state != "archived",
        )
        .order_by(Assessment.due_at)
    )
    return [_group_project_out(db, a) for a in rows]


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def ui_assign_project_groups(db: Session, p: Principal, assessment_id: uuid.UUID, group_size: int) -> dict[str, Any]:
    """Place every enrolled student who has no group yet for this project into one, at random.

    Existing groups are kept: they're topped up to `group_size` first, then new groups are formed so
    sizes differ by at most one and nobody ends up alone. Each newly placed student is notified and
    each group gets its own task board (and, on first open, its own chat). Safe to run again after
    students join the section."""
    import random

    a = _group_project(db, p, assessment_id)
    if not GROUP_SIZE_MIN <= group_size <= GROUP_SIZE_MAX:
        raise ValidationFailed(f"Choose a group size from {GROUP_SIZE_MIN} to {GROUP_SIZE_MAX}.", code="BAD_GROUP_SIZE")
    enrolled = section_students(db, a.section_id)
    boards = list(db.scalars(select(Board).where(Board.assessment_id == a.id).order_by(Board.created_at, Board.name)))
    members: dict[uuid.UUID, list[uuid.UUID]] = {
        b.id: [i for i in db.scalars(select(BoardMember.user_id).where(BoardMember.board_id == b.id)) if i in enrolled]
        for b in boards
    }
    waiting = sorted(enrolled - {i for ids in members.values() for i in ids}, key=str)
    random.shuffle(waiting)
    placed: list[tuple[uuid.UUID, Board]] = []

    def put(student: uuid.UUID, board: Board) -> None:
        db.add(BoardMember(board_id=board.id, user_id=student, role="Member"))
        members[board.id].append(student)
        placed.append((student, board))

    # 1) top up existing groups that are below the chosen size, smallest first
    while waiting and (open_groups := [b for b in boards if len(members[b.id]) < group_size]):
        put(waiting.pop(), min(open_groups, key=lambda b: len(members[b.id])))
    # 2) a single leftover joins the smallest existing group rather than sitting alone
    if len(waiting) == 1 and boards:
        put(waiting.pop(), min(boards, key=lambda b: len(members[b.id])))
    # 3) form new groups, dealing students out so sizes differ by at most one
    if waiting:
        count = max(1, -(-len(waiting) // group_size))
        if len(waiting) > 1 and len(waiting) / count < GROUP_SIZE_MIN:
            count = max(1, len(waiting) // GROUP_SIZE_MIN)
        new = []
        for k in range(count):
            b = Board(
                section_id=a.section_id,
                assessment_id=a.id,
                name=f"{a.title[:100]} — Group {len(boards) + k + 1}",
                created_by=p.id,
                role_requirements=[],
            )
            b.columns = [
                BoardColumn(name=n, position=i) for i, n in enumerate(["To do", "In progress", "Review", "Done"])
            ]
            db.add(b)
            new.append(b)
        db.flush()
        for b in new:
            members[b.id] = []
        for i, student in enumerate(waiting):
            put(student, new[i % count])
        boards += new
    db.flush()

    sec = db.get(Section, a.section_id)
    course = sec.course.code if sec else ""
    touched = {b.id: b for _, b in placed}
    for b in touched.values():
        _sync_board_chat(db, b)
    for student, b in placed:
        u = db.get(User, student)
        if u is not None:
            notify(
                db,
                u,
                "group_assigned",
                {"group": b.name, "course": course, "title": a.title},
                data={"board_id": str(b.id), "assessment_id": str(a.id)},
                idempotency_key=f"group:{b.id}:{student}",
            )
    record(
        db,
        "collab.groups_assigned",
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="assessment",
        target_id=a.id,
        summary=f"{len(placed)} student(s) placed into {len(touched)} group(s) for {a.title}"[:300],
        meta={"group_size": group_size, "placed": len(placed), "groups": len(boards)},
    )
    db.commit()
    return {**_group_project_out(db, a), "placed": len(placed)}


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def ui_move_group_member(
    db: Session, p: Principal, assessment_id: uuid.UUID, student_id: uuid.UUID, board_id: uuid.UUID
) -> dict[str, Any]:
    """Move one student to another group of the same project (course staff)."""
    a = _group_project(db, p, assessment_id)
    target = db.get(Board, board_id)
    if target is None or target.assessment_id != a.id:
        raise NotFound()
    if not is_enrolled(db, student_id, a.section_id):
        raise ValidationFailed("That student isn't enrolled in this section.", code="MEMBER_NOT_ENROLLED")
    boards = {b.id: b for b in db.scalars(select(Board).where(Board.assessment_id == a.id))}
    current = list(
        db.scalars(select(BoardMember).where(BoardMember.user_id == student_id, BoardMember.board_id.in_(list(boards))))
    )
    if any(m.board_id == target.id for m in current) and len(current) == 1:
        return _group_project_out(db, a)  # already there
    left = {m.board_id for m in current if m.board_id != target.id}
    for m in current:
        if m.board_id != target.id:
            db.delete(m)
    if not any(m.board_id == target.id for m in current):
        db.add(BoardMember(board_id=target.id, user_id=student_id, role="Member"))
    db.flush()
    for bid in left | {target.id}:
        _sync_board_chat(db, boards[bid])
    u = db.get(User, student_id)
    sec = db.get(Section, a.section_id)
    if u is not None:
        notify(
            db,
            u,
            "group_assigned",
            {"group": target.name, "course": sec.course.code if sec else "", "title": a.title},
            data={"board_id": str(target.id), "assessment_id": str(a.id)},
        )
    record(
        db,
        "collab.group_member_moved",
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="board",
        target_id=target.id,
        summary=f"Student moved to {target.name}"[:300],
        meta={"student_id": str(student_id)},
    )
    db.commit()
    return _group_project_out(db, a)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def ui_kanban_update_roles(db: Session, p: Principal, board_id: uuid.UUID, body: dict[str, Any]) -> dict[str, Any]:
    board = get_board(db, p, board_id, write=True)
    if not can_on_section(p, "board.manage", section_ctx(db, board.section_id)):
        raise PermissionDenied("Only course staff can define project roles.")
    members = {m.user_id: m for m in db.scalars(select(BoardMember).where(BoardMember.board_id == board.id))}
    for user_id, role in body.get("member_roles", {}).items():
        member = members.get(uuid.UUID(str(user_id)))
        if member is None:
            raise ValidationFailed("Project roles can only be assigned to current members.")
        member.role = str(role).strip()[:60] or "Member"
    board.role_requirements = [str(x).strip()[:60] for x in body.get("role_requirements", []) if str(x).strip()]
    db.commit()
    return next(x for x in ui_kanban_projects(db, p) if x["id"] == str(board.id))


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def ui_kanban_activity(db: Session, p: Principal) -> list[dict[str, Any]]:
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
    ).all()
    return [
        {"id": str(a.id), "member": n, "action": a.action.replace("_", " "), "target": t, "at": _iso(a.at)}
        for a, t, n in rows
    ]


def _column_for(b: Board, key: str) -> uuid.UUID:
    for col in b.columns:
        if _column_key(col.name) == key:
            return col.id
    raise ValidationFailed("This board has no such column.", code="UNKNOWN_COLUMN")


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def _one_card(db: Session, p: Principal, c: Card) -> dict[str, Any]:
    return next(t for t in ui_kanban_tasks(db, p) if t["id"] == str(c.id))


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def ui_kanban_move(db: Session, p: Principal, card_id: uuid.UUID, column: str) -> dict[str, Any]:
    c, b = _card_and_board(db, p, card_id)
    move_card(db, p, b, c, _column_for(b, column), 10_000)
    db.commit()
    return {"ok": True}


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def ui_kanban_create(db: Session, p: Principal, body: dict[str, Any]) -> dict[str, Any]:
    b = get_board(db, p, uuid.UUID(str(body["projectId"])), write=True)
    assignee = [uuid.UUID(body["assigneeId"])] if body.get("assigneeId") else []
    c = create_card(
        db,
        p,
        b,
        CardIn(
            column_id=_column_for(b, body.get("column") or "todo"),
            title=body["title"],
            description=body.get("description") or "",
            due_at=body.get("dueDate") or None,
            effort_hours=body.get("estimatedHours") or 0,
            labels=body.get("labels") or [],
            assignee_ids=assignee,
            checklist=body.get("checklist") or [],
        ),
    )
    if body.get("priority") in ("critical", "high", "medium", "low"):
        c.priority = body["priority"]
    db.commit()
    return _one_card(db, p, c)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def ui_kanban_update(db: Session, p: Principal, card_id: uuid.UUID, body: dict[str, Any]) -> dict[str, Any]:
    c, b = _card_and_board(db, p, card_id)
    patch: dict[str, Any] = {}
    for src, dst in (
        ("title", "title"),
        ("description", "description"),
        ("dueDate", "due_at"),
        ("estimatedHours", "effort_hours"),
        ("labels", "labels"),
        ("checklist", "checklist"),
    ):
        if src in body:
            patch[dst] = body[src]
    if "assigneeId" in body:
        patch["assignee_ids"] = [body["assigneeId"]] if body["assigneeId"] else []
    if patch:
        update_card(db, p, b, c, CardPatch(**patch))
    if body.get("priority") in ("critical", "high", "medium", "low"):
        c.priority = body["priority"]
    if body.get("column"):
        move_card(db, p, b, c, _column_for(b, body["column"]), 10_000)
    if body.get("comment"):
        db.add(CardComment(card_id=c.id, author_id=p.id, body=str(body["comment"])[:5000]))
        _collaboration_activity(db, c, p, "commented")
    db.commit()
    return _one_card(db, p, c)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def ui_kanban_delete(db: Session, p: Principal, card_id: uuid.UUID) -> dict[str, Any]:
    c, b = _card_and_board(db, p, card_id)
    record(
        db,
        "collab.card_deleted",
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="card",
        target_id=c.id,
        summary=c.title,
    )
    db.delete(c)
    db.commit()
    return {"deleted": True}


# ==================================================================================================
# F20 / FR-20 — Announcements and Discussion Threads
# ==================================================================================================


# ----------------------------------------------------------- announcements


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
def _scope_check(db: Session, p: Principal, scope_type: str, scope_id: uuid.UUID) -> None:
    if scope_type == "section":
        ok = can_on_section(p, "announcement.manage", section_ctx(db, scope_id))
    elif scope_type == "course":
        sids = list(db.scalars(select(Section.id).where(Section.course_id == scope_id)))
        ok = bool(sids) and all(can_on_section(p, "announcement.manage", section_ctx(db, s)) for s in sids)
    else:
        prog = db.get(Program, scope_id)
        ok = prog is not None and (
            scope_id in p.scopes("announcement.manage").get("program", set())
            or prog.department_id in p.scopes("announcement.manage").get("department", set())
            or p.institution_id in p.scopes("announcement.manage").get("institution", set())
        )
    if not ok:
        raise PermissionDenied()


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
def _recipients(db: Session, a: Announcement) -> list[User]:
    if a.scope_type == "section":
        sections = [a.scope_id]
    elif a.scope_type == "course":
        sections = list(db.scalars(select(Section.id).where(Section.course_id == a.scope_id)))
    else:
        sections = list(
            db.scalars(
                select(Section.id).join(Cohort, Cohort.id == Section.cohort_id).where(Cohort.program_id == a.scope_id)
            )
        )
    if not sections:
        return []
    return list(
        db.scalars(
            select(User)
            .join(Enrollment, Enrollment.student_id == User.id)
            .where(Enrollment.section_id.in_(sections), Enrollment.status == "active")
            .distinct()
        )
    )


def _scope_name(db: Session, a: Announcement) -> str:
    if a.scope_type == "section":
        s = db.get(Section, a.scope_id)
        c = db.get(Course, s.course_id) if s else None
        return f"{c.code} section {s.code}" if s and c else "your section"
    if a.scope_type == "course":
        c = db.get(Course, a.scope_id)
        return c.code if c else "your course"
    pr = db.get(Program, a.scope_id)
    return pr.name if pr else "your program"


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
def notify_announcement(db: Session, a: Announcement) -> int:
    n = 0
    name = _scope_name(db, a)
    for u in _recipients(db, a):
        if notify(
            db,
            u,
            "announcement",
            {"title": a.title, "body": a.body[:500], "scope_name": name},
            data={"announcement_id": str(a.id)},
            idempotency_key=f"ann:{a.id}:{u.id}",
        ):
            n += 1
    return n


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
def create_announcement(
    db: Session,
    p: Principal,
    scope_type: str,
    scope_id: uuid.UUID,
    title: str,
    body: str,
    pinned: bool,
    publish_at: datetime | None,
) -> Announcement:
    _scope_check(db, p, scope_type, scope_id)
    a = Announcement(
        institution_id=p.institution_id,
        scope_type=scope_type,
        scope_id=scope_id,
        title=title,
        body=body,
        pinned=pinned,
        publish_at=publish_at or utcnow(),
        author_id=p.id,
    )
    db.add(a)
    db.flush()
    if a.publish_at <= utcnow():
        notify_announcement(db, a)
    return a


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
def visible_announcements(db: Session, p: Principal) -> list[Announcement]:
    now = utcnow()
    sections = list(
        db.scalars(select(Enrollment.section_id).where(Enrollment.student_id == p.id, Enrollment.status == "active"))
    )
    staff_sections = [g.scope_id for g in p.grants if g.scope_type == "section" and g.scope_id]
    all_sections = set(sections) | set(staff_sections)
    courses = set(db.scalars(select(Section.course_id).where(Section.id.in_(all_sections)))) if all_sections else set()
    programs = (
        set(
            db.scalars(
                select(Cohort.program_id)
                .join(Section, Section.cohort_id == Cohort.id)
                .where(Section.id.in_(all_sections))
            )
        )
        if all_sections
        else set()
    )
    conds = []
    from sqlalchemy import and_, or_

    if all_sections:
        conds.append(and_(Announcement.scope_type == "section", Announcement.scope_id.in_(all_sections)))
    if courses:
        conds.append(and_(Announcement.scope_type == "course", Announcement.scope_id.in_(courses)))
    if programs:
        conds.append(and_(Announcement.scope_type == "program", Announcement.scope_id.in_(programs)))
    stmt = select(Announcement).where(Announcement.institution_id == p.institution_id)
    if not conds:
        return list(db.scalars(stmt.where(Announcement.author_id == p.id)))
    stmt = stmt.where(or_(*conds, Announcement.author_id == p.id))
    rows = db.scalars(stmt.order_by(Announcement.pinned.desc(), Announcement.publish_at.desc()).limit(100)).all()
    return [a for a in rows if a.publish_at <= now or a.author_id == p.id]


# -------------------------------------------------------------- discussions


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
def add_post(
    db: Session, p: Principal, t: DiscussionThread, body: str, parent_id: uuid.UUID | None, file_ids: list[uuid.UUID]
) -> DiscussionPost:
    a = _thread_assessment(db, p, t)
    if parent_id is not None:
        parent = db.get(DiscussionPost, parent_id)
        if parent is None or parent.thread_id != t.id:
            raise ValidationFailed("You can only reply to posts in this thread.")
    mentioned: list[User] = []
    for email in set(MENTION.findall(body)):
        u = db.scalar(select(User).where(User.email == email.lower(), User.institution_id == p.institution_id))
        if u is not None and u.id != p.id:
            from app.controllers.permissions import load_principal

            if can_view(db, load_principal(db, u, None), a):  # only people who can see it
                mentioned.append(u)
    post = DiscussionPost(
        thread_id=t.id,
        parent_id=parent_id,
        author_id=p.id,
        body=body,
        mention_ids=[str(u.id) for u in mentioned],
        file_ids=[str(f) for f in file_ids],
    )
    db.add(post)
    db.flush()
    for u in mentioned:
        notify(
            db,
            u,
            "mention",
            {"author": p.user.full_name, "title": a.title},
            data={"thread_id": str(t.id), "post_id": str(post.id)},
            idempotency_key=f"mention:{post.id}:{u.id}",
        )
    return post


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
def accept_answer(db: Session, p: Principal, t: DiscussionThread, post_id: uuid.UUID) -> DiscussionThread:
    a = _thread_assessment(db, p, t)
    moderator = can_on_section(p, "discussion.moderate", section_ctx(db, a.section_id))
    if not (t.author_id == p.id or moderator):
        raise PermissionDenied("Only the person who asked or a moderator can accept an answer.")
    post = db.get(DiscussionPost, post_id)
    if post is None or post.thread_id != t.id or post.hidden:
        raise ValidationFailed("Choose a visible reply in this thread.")
    t.accepted_post_id = post.id
    db.flush()
    return t


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
def hide_post(db: Session, p: Principal, post: DiscussionPost, reason: str) -> DiscussionPost:
    t = db.get(DiscussionThread, post.thread_id)
    assert t is not None
    a = _thread_assessment(db, p, t)
    if not can_on_section(p, "discussion.moderate", section_ctx(db, a.section_id)):
        raise PermissionDenied()
    post.hidden, post.hidden_reason, post.hidden_by = True, reason, p.id
    record(
        db,
        "academic.post_hidden",
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="post",
        target_id=post.id,
        ip=p.ip,
        summary="Discussion post hidden",
        meta={"reason": reason},
    )
    db.flush()
    return post


# ------------------------------------------------------------------- discussions and announcements


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
def _discussion_out(db: Session, p: Principal, t: DiscussionThread, a: Assessment, sec: Section) -> dict[str, Any]:
    mod = can_on_section(p, "discussion.moderate", section_ctx(db, sec.id))
    posts = db.scalars(
        select(DiscussionPost).where(DiscussionPost.thread_id == t.id).order_by(DiscussionPost.created_at)
    ).all()
    people = {
        u.id: u.full_name
        for u in db.scalars(select(User).where(User.id.in_({t.author_id, *(x.author_id for x in posts)})))
    }
    likes = (
        dict(
            db.execute(
                select(DiscussionLike.post_id, func.count())
                .where(DiscussionLike.post_id.in_([x.id for x in posts]))
                .group_by(DiscussionLike.post_id)
            ).all()
        )
        if posts
        else {}
    )

    def role(uid: uuid.UUID) -> str:
        if not _staff_on(db, uid, sec.id):
            return "student"
        return (
            "instructor"
            if db.scalar(
                select(InstructorAssignment.id).where(
                    InstructorAssignment.section_id == sec.id, InstructorAssignment.instructor_id == uid
                )
            )
            else "teaching_assistant"
        )

    return {
        "id": str(t.id),
        "courseId": str(sec.id),
        "courseCode": sec.course.code,
        "assignmentId": str(a.id),
        "assignmentTitle": a.title,
        "title": t.title,
        "body": t.body,
        "author": people.get(t.author_id, ""),
        "authorRole": "student" if role(t.author_id) == "student" else "instructor",
        "at": _iso(t.created_at),
        "replies": [
            {
                "id": str(x.id),
                "author": people.get(x.author_id, ""),
                "role": role(x.author_id),
                "text": x.body if not x.hidden else "(hidden by a moderator)",
                "at": _iso(x.created_at),
                "likes": likes.get(x.id, 0),
                "accepted": t.accepted_post_id == x.id,
            }
            for x in posts
            if not x.hidden or mod
        ],
        "likes": db.scalar(select(func.count()).where(DiscussionLike.thread_id == t.id)) or 0,
        "liked": bool(
            db.scalar(select(DiscussionLike.id).where(DiscussionLike.thread_id == t.id, DiscussionLike.user_id == p.id))
        ),
        "views": t.view_count,
        "tags": list(t.tags or []),
        "pinned": t.pinned,
        "canAccept": t.author_id == p.id or mod,
    }


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
def ui_discussions(db: Session, p: Principal) -> list[dict[str, Any]]:
    secs = list(db.scalars(readable_section_ids_stmt(p, "assessment.read")))
    if not secs:
        return []
    rows = db.execute(
        select(DiscussionThread, Assessment, Section)
        .join(Assessment, Assessment.id == DiscussionThread.assessment_id)
        .join(Section, Section.id == Assessment.section_id)
        .where(Assessment.section_id.in_(secs), DiscussionThread.hidden.is_(False), Assessment.state == "published")
        .order_by(DiscussionThread.pinned.desc(), DiscussionThread.created_at.desc())
        .limit(200)
    ).all()
    return [_discussion_out(db, p, t, a, s) for t, a, s in rows]


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
def ui_create_discussion(
    db: Session, p: Principal, assessment_id: uuid.UUID, title: str, body: str, tags: list[str]
) -> dict[str, Any]:
    a = get(db, assessment_id)
    if not can_view(db, p, a):
        raise NotFound()
    t = DiscussionThread(
        assessment_id=a.id,
        author_id=p.id,
        title=title.strip()[:200],
        body=body,
        tags=[x.strip()[:30] for x in tags if x.strip()][:5],
    )
    db.add(t)
    db.commit()
    return _discussion_out(db, p, t, a, db.get(Section, a.section_id))  # type: ignore[arg-type]


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
def ui_reply_discussion(db: Session, p: Principal, thread_id: uuid.UUID, text: str) -> dict[str, Any]:
    t, a, sec = _thread(db, p, thread_id)
    if not text.strip():
        raise ValidationFailed("Write a reply first.")
    add_post(db, p, t, text.strip(), None, [])
    db.commit()
    return _discussion_out(db, p, t, a, sec)


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
def ui_like_discussion(db: Session, p: Principal, thread_id: uuid.UUID) -> dict[str, Any]:
    t, a, sec = _thread(db, p, thread_id)
    row = db.scalar(select(DiscussionLike).where(DiscussionLike.thread_id == t.id, DiscussionLike.user_id == p.id))
    if row is None:
        db.add(DiscussionLike(thread_id=t.id, user_id=p.id))
    else:
        db.delete(row)
    db.commit()
    return _discussion_out(db, p, t, a, sec)


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
def ui_view_discussion(db: Session, p: Principal, thread_id: uuid.UUID) -> dict[str, Any]:
    t, a, sec = _thread(db, p, thread_id)
    db.execute(
        update(DiscussionThread).where(DiscussionThread.id == t.id).values(view_count=DiscussionThread.view_count + 1)
    )
    db.commit()
    db.refresh(t)
    return _discussion_out(db, p, t, a, sec)


def ui_accept_reply(db: Session, p: Principal, thread_id: uuid.UUID, post_id: uuid.UUID) -> dict[str, Any]:
    t, a, sec = _thread(db, p, thread_id)
    accept_answer(db, p, t, post_id)
    db.commit()
    return _discussion_out(db, p, t, a, sec)


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
def _announcement_out(db: Session, x: Announcement, now: datetime) -> dict[str, Any]:
    author = db.get(User, x.author_id)
    code = None
    if x.scope_type == "section":
        sec = db.get(Section, x.scope_id)
        code = sec.course.code if sec else None
    elif x.scope_type == "course":
        c = db.get(Course, x.scope_id)
        code = c.code if c else None
    return {
        "id": str(x.id),
        "title": x.title,
        "body": x.body,
        "author": author.full_name if author else "",
        "scope": "course" if x.scope_type in ("section", "course") else "department",
        "courseCode": code,
        "at": _iso(x.publish_at),
        "priority": "important" if x.pinned else "normal",
        "pinned": x.pinned,
        "scheduledFor": _iso(x.publish_at) if x.publish_at > now else None,
    }


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
def ui_announcements(db: Session, p: Principal) -> list[dict[str, Any]]:
    now = utcnow()
    return [_announcement_out(db, x, now) for x in visible_announcements(db, p)]


# Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
def ui_create_announcement(
    db: Session, p: Principal, section_id: uuid.UUID, title: str, body: str, pinned: bool, publish_at: datetime | None
) -> dict[str, Any]:
    x = create_announcement(db, p, "section", section_id, title, body, pinned, publish_at)
    db.commit()
    return _announcement_out(db, x, utcnow())


# ------------------------------------------------------------------- direct messages


def ui_directory(db: Session, p: Principal, q: str = "") -> list[dict[str, Any]]:
    """People the caller may start a conversation with. Students see the staff of their sections and
    their advisor; staff see everyone in the institution."""
    stmt = select(User).where(User.institution_id == p.institution_id, User.status == "active", User.id != p.id)
    staffish = any(k not in ("student", "parent") for k in p.role_keys)
    if not staffish:
        secs = select(Enrollment.section_id).where(Enrollment.student_id == p.id, Enrollment.status == "active")
        from sqlalchemy import union

        ids = union(
            select(InstructorAssignment.instructor_id).where(InstructorAssignment.section_id.in_(secs)),
            select(TAAssignment.ta_id).where(TAAssignment.section_id.in_(secs)),
            select(AdvisorAssignment.advisor_id).where(AdvisorAssignment.student_id == p.id),
        )
        if "parent" in p.role_keys:
            ids = select(GuardianLink.student_id).where(
                GuardianLink.guardian_id == p.id, GuardianLink.status == "active"
            )
        stmt = stmt.where(User.id.in_(ids))
    if q.strip():
        like = f"%{escape_like(q.strip().lower())}%"
        stmt = stmt.where(
            or_(func.lower(User.full_name).like(like, escape="\\"), func.lower(User.email).like(like, escape="\\"))
        )
    return [
        {
            "id": str(u.id),
            "name": u.full_name,
            "email": u.email,
            "role": _role_label(db, u),
            "initials": initials_of(u.full_name),
        }
        for u in db.scalars(stmt.order_by(User.full_name).limit(50))
    ]


def ui_conversations(db: Session, p: Principal) -> list[dict[str, Any]]:
    out = []
    now = utcnow()
    for c, mine in db.execute(
        select(Conversation, ConversationMember)
        .join(ConversationMember, ConversationMember.conversation_id == Conversation.id)
        .where(ConversationMember.user_id == p.id)
        .order_by(Conversation.last_message_at.desc().nulls_last())
    ).all():
        others = [db.get(User, m.user_id) for m in c.members if m.user_id != p.id]
        others = [o for o in others if o is not None]
        last = db.scalar(select(Message).where(Message.conversation_id == c.id).order_by(Message.sent_at.desc()))
        unread_q = select(func.count()).where(Message.conversation_id == c.id, Message.sender_id != p.id)
        if mine.last_read_at is not None:
            unread_q = unread_q.where(Message.sent_at > mine.last_read_at)
        name = ", ".join(o.full_name for o in others) or "Just you"
        out.append(
            {
                "id": str(c.id),
                "withName": name,
                "subject": c.subject,
                "role": _role_label(db, others[0]) if others else "",
                "initials": initials_of(others[0].full_name) if others else "?",
                "color": AVATAR_COLORS[int(c.id.hex, 16) % len(AVATAR_COLORS)],
                "lastMessage": last.body[:140] if last else "",
                "lastAt": _iso(last.sent_at if last else c.created_at),
                "unread": db.scalar(unread_q) or 0,
                "online": any(o.last_active_at and now - o.last_active_at < timedelta(minutes=5) for o in others),
            }
        )
    return out


def ui_messages(db: Session, p: Principal, conversation_id: uuid.UUID) -> list[dict[str, Any]]:
    m = _member(db, p, conversation_id)
    rows = db.execute(
        select(Message, User.full_name)
        .outerjoin(User, User.id == Message.sender_id)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.sent_at)
        .limit(500)
    ).all()
    m.last_read_at = utcnow()
    db.commit()
    return [
        {
            "id": str(x.id),
            "senderId": str(x.sender_id) if x.sender_id else None,
            "sender": n or "Deleted user",
            "mine": x.sender_id == p.id,
            "body": x.body,
            "at": _iso(x.sent_at),
        }
        for x, n in rows
    ]


def ui_send_message(db: Session, p: Principal, conversation_id: uuid.UUID, body: str) -> dict[str, Any]:
    _member(db, p, conversation_id)
    text_ = body.strip()
    if not text_:
        raise ValidationFailed("Write a message first.")
    now = utcnow()
    msg = Message(conversation_id=conversation_id, sender_id=p.id, body=text_[:5000], sent_at=now)
    db.add(msg)
    c = db.get(Conversation, conversation_id)
    assert c is not None
    c.last_message_at = now
    db.get(ConversationMember, (conversation_id, p.id)).last_read_at = now  # type: ignore[union-attr]
    for mem in c.members:
        if mem.user_id != p.id:
            u = db.get(User, mem.user_id)
            if u is not None:
                realtime.queue_event(db, u.id, {"type": "message", "conversation_id": str(c.id)})
    db.commit()
    return {
        "id": str(msg.id),
        "senderId": str(p.id),
        "sender": p.user.full_name,
        "mine": True,
        "body": msg.body,
        "at": _iso(now),
    }


def ui_start_conversation(
    db: Session, p: Principal, recipient_ids: list[uuid.UUID], subject: str, body: str
) -> dict[str, Any]:
    allowed = {d["id"] for d in ui_directory(db, p)} if any(k in ("student", "parent") for k in p.role_keys) else None
    people = []
    for rid in dict.fromkeys(recipient_ids):
        u = db.get(User, rid)
        if u is None or u.institution_id != p.institution_id or (allowed is not None and str(rid) not in allowed):
            raise ValidationFailed("You can't message that person.", code="RECIPIENT_NOT_ALLOWED")
        people.append(u)
    if not people:
        raise ValidationFailed("Choose at least one recipient.")
    c = Conversation(institution_id=p.institution_id, subject=subject.strip()[:200])
    c.members = [ConversationMember(user_id=p.id)] + [ConversationMember(user_id=u.id) for u in people]
    db.add(c)
    db.flush()
    ui_send_message(db, p, c.id, body)
    return next(x for x in ui_conversations(db, p) if x["id"] == str(c.id))


# ==================================================================================================
# F21 / FR-21 — Submission and Progress Analytics
# ==================================================================================================


# Feature F21 / FR-21 — Submission and Progress Analytics (Owner: Member 4)
# Feature F22 / FR-22 — At-Risk Student Early Warning (Owner: Member 4)
# Feature F23 / FR-23 — Report Export (Owner: Member 4)
# The analytics layer: one documented definition per metric (ADR-0003).
#
# Dashboards, exports and AI explanations all read these definitions; numbers
# are computed in `service.py` from the same filtered row set. Nothing here is
# causal, and AI is never the source of a statistic.
#
# Shared conventions
# - Unit of analysis for submission metrics: a *due item* = (published,
#   non-canceled assessment, actively enrolled student) whose effective due
#   date (extension-aware) falls in the period and has passed `as_of`.
# - Period: [date_from, date_to) in the institution time zone, by effective
#   due date. Comparison period: the immediately preceding window of equal length.
# - Cohort size: distinct students contributing due items.
# - Exclusions: canceled assessments; drafts/scheduled; dropped enrollments.
#   Archived terms are included (historical reporting is preserved).
# - Small cohorts: if cohort size < `analytics.min_cohort_size` (default 10),
#   values are suppressed (null) and `suppressed=true`.
# - Low volume: denominators under 5 are flagged `low_volume=true`.
# - Skewed measures (effort hours, turnaround) report median and p90.
#
# Rule-based early-warning indicator. Explainable: every level carries the
# reasons that produced it and suggested support actions. It supports human
# review and never triggers disciplinary, grading or eligibility decisions.
#
# Level (thresholds in `risk.rules`, window = last `window_days`):
#     high      missing >= missing_high
#     elevated  missing >= missing_elevated, or (missing >= missing_watch and
#               late_rate >= late_rate_watch)
#     watch     missing >= missing_watch, or late_rate >= late_rate_watch, or
#               overloaded weeks in the next 2 >= overloaded_weeks_watch
#     none      otherwise
#
# Analytics queries. Scope is applied in SQL via section_ids_stmt(p,
# 'analytics.read'); every figure comes from `due_items()` + the definitions
# in metrics.py so charts, tables and exports agree.
#
# PDF and Excel report generation. Rows come from the same analytics service
# functions the dashboards use, so exported numbers match on-screen numbers.


# Feature F21 / FR-21 — Submission and Progress Analytics (Owner: Member 4)
def due_items(db: Session, p: Principal, f: Filters, now: datetime | None = None) -> list[dict[str, Any]]:
    now = now or utcnow()
    tz = zone(institution_timezone(db, p.institution_id))
    start = datetime.combine(f.date_from, time(0), tzinfo=tz)
    end = datetime.combine(f.date_to, time(0), tzinfo=tz)
    sections = scoped_sections(db, p, f)
    if not sections:
        return []
    stmt = (
        join_section_course(
            select(
                Assessment,
                Course.code,
                Section.code,
                Enrollment.student_id,
                DueDateOverride.due_at,
                Submission,
                EffortLog.hours,
            )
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
        .limit(MAX_ROWS)
    )
    if f.assessment_type:
        stmt = stmt.where(Assessment.kind == f.assessment_type)
    out = []
    for a, ccode, scode, sid, ov, sub, effort in db.execute(stmt).all():
        eff = max(a.due_at, ov) if ov else a.due_at
        if not (start <= eff < end) or eff > now:
            continue
        status = "missing" if sub is None else ("late" if sub.is_late else "on_time")
        if f.status and status != f.status:
            continue
        out.append(
            {
                "assessment_id": a.id,
                "assessment": a.title,
                "kind": a.kind,
                "course_code": ccode,
                "section_code": scode,
                "section_id": a.section_id,
                "student_id": sid,
                "effective_due_at": eff,
                "status": status,
                "submitted_at": sub.submitted_at if sub else None,
                "adjusted_score": sub.adjusted_score if sub else None,
                "max_marks": a.max_marks,
                "estimated_hours": a.estimated_effort_hours,
                "actual_hours": effort,
                "week": (eff.astimezone(tz).date() - timedelta(days=eff.astimezone(tz).weekday())),
            }
        )
    return out


# Feature F21 / FR-21 — Submission and Progress Analytics (Owner: Member 4)
def summarize(rows: list[dict[str, Any]], min_n: int) -> dict[str, Any]:
    cohort = len({r["student_id"] for r in rows})
    counts = {k: sum(1 for r in rows if r["status"] == k) for k in ("on_time", "late", "missing")}
    den = len(rows)
    suppressed = cohort < min_n
    rates: dict[str, Any] = {}
    for key, num in (
        ("on_time_rate", counts["on_time"]),
        ("late_rate", counts["late"]),
        ("missing_rate", counts["missing"]),
        ("submitted_rate", counts["on_time"] + counts["late"]),
    ):
        rates[key] = {
            "numerator": None if suppressed else num,
            "denominator": None if suppressed else den,
            "value": None if suppressed else _rate(num, den),
        }
    leads = [(r["effective_due_at"] - r["submitted_at"]).total_seconds() / 3600 for r in rows if r["submitted_at"]]
    return {
        "cohort_size": cohort,
        "due_items": None if suppressed else den,
        "suppressed": suppressed,
        "low_volume": den < 5,
        "counts": None if suppressed else counts,
        "rates": rates,
        "submission_lead_hours": None
        if suppressed
        else {"median": percentile(leads, 50), "p90": percentile(leads, 90), "n": len(leads)},
    }


def grade_distribution(rows: list[dict[str, Any]], min_n: int) -> dict[str, Any]:
    graded = [r for r in rows if r["adjusted_score"] is not None and r["max_marks"]]
    students = len({r["student_id"] for r in graded})
    bands = {f"{lo}-{lo + 9 if lo < 90 else 100}": 0 for lo in range(0, 100, 10)}
    for r in graded:
        pct = 100 * r["adjusted_score"] / r["max_marks"]
        lo = min(90, int(pct // 10) * 10)
        bands[f"{lo}-{lo + 9 if lo < 90 else 100}"] += 1
    sup = students < min_n
    return {
        "suppressed": sup,
        "cohort_size": students,
        "n": None if sup else len(graded),
        "bands": None if sup else bands,
    }


def effort(rows: list[dict[str, Any]], min_n: int) -> dict[str, Any]:
    reported = [r for r in rows if r["actual_hours"] is not None]
    students = len({r["student_id"] for r in reported})
    if students < min_n:
        return {"suppressed": True, "cohort_size": students, "by_assessment": None}
    by: dict[uuid.UUID, dict[str, Any]] = {}
    for r in reported:
        d = by.setdefault(
            r["assessment_id"],
            {
                "assessment": r["assessment"],
                "course_code": r["course_code"],
                "estimated_hours": r["estimated_hours"],
                "actual": [],
            },
        )
        d["actual"].append(r["actual_hours"])
    out = []
    for d in by.values():
        med = percentile(d["actual"], 50)
        out.append(
            {
                "assessment": d["assessment"],
                "course_code": d["course_code"],
                "estimated_hours": d["estimated_hours"],
                "actual_median": med,
                "actual_p90": percentile(d["actual"], 90),
                "n": len(d["actual"]),
                "ratio": round(med / d["estimated_hours"], 3) if med is not None and d["estimated_hours"] else None,
            }
        )
    return {"suppressed": False, "cohort_size": students, "by_assessment": out}


def breakdown(rows: list[dict[str, Any]], key: str, min_n: int) -> list[dict[str, Any]]:
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        groups[str(r[key])].append(r)
    return [{"group": g, **summarize(v, min_n)} for g, v in sorted(groups.items())]


def trend(rows: list[dict[str, Any]], min_n: int) -> list[dict[str, Any]]:
    groups: dict[date, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        groups[r["week"]].append(r)
    return [{"week_start": w, **summarize(v, min_n)} for w, v in sorted(groups.items())]


# Feature F21 / FR-21 — Submission and Progress Analytics (Owner: Member 4)
def analytics_overview(db: Session, p: Principal, f: Filters, now: datetime | None = None) -> dict[str, Any]:
    f.validate()
    now = now or utcnow()
    min_n = int(get_setting(db, p.institution_id, "analytics.min_cohort_size"))
    rows = due_items(db, p, f, now)
    prior_rows = due_items(db, p, f.prior(), now)
    cur, prev = summarize(rows, min_n), summarize(prior_rows, min_n)
    change = {}
    for k in cur["rates"]:
        a, b = cur["rates"][k]["value"], prev["rates"][k]["value"]
        change[k] = round(a - b, 4) if a is not None and b is not None else None
    sections = scoped_sections(db, p, f)
    return {
        "filters": f.as_dict(),
        "as_of": now,
        "freshness": "live",
        "timezone": institution_timezone(db, p.institution_id),
        "min_cohort_size": min_n,
        "current": cur,
        "prior": {"date_from": f.prior().date_from, "date_to": f.prior().date_to, **prev},
        "change_vs_prior": change,
        "by_course": breakdown(rows, "course_code", min_n),
        "by_section": breakdown(rows, "section_code", min_n),
        "trend": trend(rows, min_n),
        "grades": grade_distribution(rows, min_n),
        "effort": effort(rows, min_n),
        "extensions": extension_stats(db, p, f),
        "clashes": clash_count(db, sections),
        "sections_in_scope": len(sections),
    }


def ui_submission_analytics(db: Session, p: Principal) -> dict[str, Any]:
    if not (p.has("analytics.read") or p.has("risk.read")):
        raise PermissionDenied()
    f = _analytics_filters()
    min_n = int(get_setting(db, p.institution_id, "analytics.min_cohort_size"))
    rows = due_items(db, p, f)
    s = summarize(rows, min_n)
    g = grade_distribution(rows, min_n)
    e = effort(rows, min_n)

    def pct(k: str) -> float:
        v = s["rates"][k]["value"]
        return round(100 * v, 1) if v is not None else 0.0

    trend_rows = []
    for w in trend(rows, min_n):
        c = w["counts"] or {"on_time": 0, "late": 0, "missing": 0}
        trend_rows.append(
            {"week": f"{w['week_start']:%d %b}", "onTime": c["on_time"], "late": c["late"], "missing": c["missing"]}
        )
    lead = s["submission_lead_hours"]
    return {
        "suppressed": s["suppressed"],
        "cohortSize": s["cohort_size"],
        "onTimeRate": pct("on_time_rate"),
        "lateRate": pct("late_rate"),
        "missingRate": pct("missing_rate"),
        "avgCompletionHours": round(lead["median"], 1) if lead and lead["median"] is not None else 0.0,
        "gradeDistribution": [{"grade": k, "count": v} for k, v in (g["bands"] or {}).items()],
        "effortComparison": [
            {
                "week": x["course_code"] + " " + str(x["assessment"])[:18],
                "estimated": x["estimated_hours"],
                "actual": x["actual_median"] or 0,
            }
            for x in (e["by_assessment"] or [])
        ][:12],
        "submissionTrend": trend_rows,
    }


def ui_monthly_activity(db: Session, p: Principal) -> list[dict[str, Any]]:
    tz = zone(p.user.timezone)
    today = utcnow().astimezone(tz).date()
    out = []
    for _y, _m, start, end in _last_six_months(today, tz):
        secs = (
            db.scalar(
                select(func.coalesce(func.sum(TimeEntry.accumulated_seconds), 0)).where(
                    TimeEntry.student_id == p.id, TimeEntry.started_at >= start, TimeEntry.started_at < end
                )
            )
            or 0
        )
        tasks = (
            db.scalar(
                select(func.count()).where(
                    Submission.student_id == p.id, Submission.submitted_at >= start, Submission.submitted_at < end
                )
            )
            or 0
        )
        out.append({"month": f"{start:%b}", "hours": round(secs / 3600, 1), "tasks": tasks})
    return out


def ui_department_performance(db: Session, p: Principal) -> list[dict[str, Any]]:
    if not p.has("analytics.read"):
        raise PermissionDenied()
    secs = scoped_sections(db, p, _analytics_filters(120))
    if not secs:
        return []
    min_n = int(get_setting(db, p.institution_id, "analytics.min_cohort_size"))
    risk = risk_list(db, p, _analytics_filters(120), cap="analytics.read")
    at_risk_ids = {r["student_id"] for r in risk["students"] if r["level"] in ("elevated", "high")}
    out = []
    for sec in db.scalars(select(Section).where(Section.id.in_(secs))):
        enrolled = [str(i) for i in section_students(db, sec.id)]
        if len(enrolled) < min_n:
            continue
        published = (
            db.scalar(
                select(func.count()).where(
                    Assessment.section_id == sec.id, Assessment.state == "published", Assessment.due_at < utcnow()
                )
            )
            or 0
        )
        subs = (
            db.scalar(
                select(func.count())
                .select_from(Submission)
                .join(Assessment, Assessment.id == Submission.assessment_id)
                .where(Assessment.section_id == sec.id, Assessment.due_at < utcnow())
            )
            or 0
        )
        out.append(
            {
                "code": sec.course.code,
                "name": sec.course.title,
                "avgScore": _score_pct(db, sec.id, None) or 0.0,
                "completion": round(100 * subs / (published * len(enrolled)), 1) if published else 0.0,
                "atRisk": sum(1 for s in enrolled if s in at_risk_ids),
                "color": sec.course.color,
            }
        )
    return out


# ==================================================================================================
# F22 / FR-22 — At-Risk Student Early Warning
# ==================================================================================================


# Feature F22 / FR-22 — At-Risk Student Early Warning (Owner: Member 4)
def student_risk(db: Session, student: User, now: datetime | None = None) -> dict[str, Any]:
    now = now or utcnow()
    r = get_setting(db, student.institution_id, "risk.rules")
    since = now - timedelta(days=int(r["window_days"]))
    rows = db.execute(
        student_assessments(
            select(Assessment.id, Assessment.due_at, DueDateOverride.due_at, Submission.id, Submission.is_late),
            student.id,
        ).where(
            Assessment.due_at >= since - timedelta(days=60),
            Assessment.due_at < now + timedelta(days=60),
        )
    ).all()
    missing = late = submitted = 0
    for _aid, due, ov, sub_id, is_late in rows:
        eff = max(due, ov) if ov else due
        if not (since <= eff < now):
            continue
        if sub_id is None:
            missing += 1
        else:
            submitted += 1
            late += 1 if is_late else 0
    late_rate = late / submitted if submitted else 0.0
    tz = zone(student.timezone)
    ws = week_start(now.astimezone(tz).date())
    overloaded = sum(1 for i in range(2) if week_summary(db, student, ws + timedelta(weeks=i))["level"] == "overloaded")
    reasons: list[dict[str, str]] = []
    if missing >= r["missing_watch"]:
        reasons.append({"code": "MISSING", "text": f"{missing} missed in the last {r['window_days']} days"})
    if submitted and late_rate >= r["late_rate_watch"]:
        reasons.append({"code": "LATE_RATE", "text": f"{late} of {submitted} submissions late"})
    if overloaded >= r["overloaded_weeks_watch"]:
        reasons.append({"code": "OVERLOAD", "text": f"{overloaded} of the next 2 weeks overloaded"})
    if missing >= r["missing_high"]:
        level = "high"
    elif missing >= r["missing_elevated"] or (
        missing >= r["missing_watch"] and submitted and late_rate >= r["late_rate_watch"]
    ):
        level = "elevated"
    elif reasons:
        level = "watch"
    else:
        level = "none"
    return {
        "student_id": str(student.id),
        "level": level,
        "reasons": reasons,
        "support_actions": [SUPPORT_ACTIONS[x["code"]] for x in reasons],
        "inputs": {"missing": missing, "late": late, "submitted": submitted, "overloaded_weeks": overloaded},
        "disclaimer": "Indicator for human review only. It doesn't decide grades, discipline or eligibility.",
    }


# Feature F22 / FR-22 — At-Risk Student Early Warning (Owner: Member 4)
def risk_list(
    db: Session, p: Principal, f: Filters, now: datetime | None = None, cap: str = "risk.read"
) -> dict[str, Any]:
    """Early-warning levels for students in scope. `cap` picks the scoping capability: named lists use
    `risk.read`; aggregate-only callers (department views) pass `analytics.read` and must not expose
    the per-student rows."""
    from app.models.models import AdvisorAssignment, User

    sections = scoped_sections(db, p, f, cap=cap)
    ids = (
        set(
            db.scalars(
                select(Enrollment.student_id).where(Enrollment.section_id.in_(sections), Enrollment.status == "active")
            )
        )
        if sections
        else set()
    )
    if cap == "risk.read" and p.has("student.read_assigned"):
        ids |= set(
            db.scalars(
                select(AdvisorAssignment.student_id).where(
                    AdvisorAssignment.advisor_id == p.id, AdvisorAssignment.active.is_(True)
                )
            )
        )
    out = []
    counts: dict[str, int] = defaultdict(int)
    reasons: dict[str, int] = defaultdict(int)
    for sid in list(ids)[:2000]:
        u = db.get(User, sid)
        if u is None:
            continue
        r = student_risk(db, u, now)
        counts[r["level"]] += 1
        for x in r["reasons"]:
            reasons[x["code"]] += 1
        if r["level"] != "none":
            out.append({"student_id": str(u.id), "student_name": u.full_name, **r})
    order = {"high": 0, "elevated": 1, "watch": 2}
    out.sort(key=lambda r: (order.get(r["level"], 3), r["student_name"]))
    return {
        "students_in_scope": len(ids),
        "counts": dict(counts),
        "reason_counts": dict(reasons),
        "students": out,
        "disclaimer": "Rule-based indicators for human review only.",
    }


# ------------------------------------------------------------------- students at risk and advisees


# Feature F22 / FR-22 — At-Risk Student Early Warning (Owner: Member 4)
def _risk_out(db: Session, u: User, r: dict[str, Any], detail: bool = True) -> dict[str, Any]:
    ml = db.scalar(
        select(StudentRiskScore)
        .where(StudentRiskScore.student_id == u.id)
        .order_by(StudentRiskScore.computed_at.desc())
    )
    score = round(100 * ml.probability_high) if ml and ml.probability_high is not None else RISK_RULE_SCORE[r["level"]]
    last = db.scalar(
        select(AdvisorIntervention)
        .where(AdvisorIntervention.student_id == u.id)
        .order_by(AdvisorIntervention.created_at.desc())
    )
    if last is None:
        status = "monitoring" if r["level"] != "none" else "none"
    elif last.follow_up_on and last.follow_up_on >= utcnow().date():
        status = "meeting_scheduled"
    else:
        status = "contacted"
    _, attendance = _student_overall(db, u.id)
    prog = db.scalar(
        select(Program.name)
        .join(Cohort, Cohort.program_id == Program.id)
        .join(Section, Section.cohort_id == Cohort.id)
        .join(Enrollment, Enrollment.section_id == Section.id)
        .where(Enrollment.student_id == u.id)
    )
    return {
        "id": str(u.id),
        "name": u.full_name,
        "studentId": u.external_id or "",
        "department": u.department,
        "program": prog,
        "riskScore": score,
        "riskSource": "ml" if ml and ml.probability_high is not None else "rules",
        "riskLevel": RISK_UI[r["level"]],
        "reasons": [x["text"] for x in r["reasons"]],
        "missedDeadlines": r["inputs"]["missing"],
        "lateSubmissions": r["inputs"]["late"],
        "gpaTrend": [_gpa(x) for x in _period_scores(db, u.id, 6, 30)] if detail else [],
        "attendance": attendance or 0.0,
        "workloadStatus": week_summary(db, u)["level"] if detail else "light",
        "performanceTrend": _period_scores(db, u.id, 8, 7) if detail else [],
        "lastIntervention": _iso(last.created_at) if last else None,
        "interventionStatus": status,
    }


# Feature F22 / FR-22 — At-Risk Student Early Warning (Owner: Member 4)
def ui_students_at_risk(db: Session, p: Principal) -> list[dict[str, Any]]:
    if not (p.has("risk.read") or p.has("student.read_assigned")):
        raise PermissionDenied(
            "Individual early-warning details aren't available at your scope; you can see aggregates only.",
            code="AGGREGATE_ONLY",
        )
    today = utcnow().date()
    data = risk_list(db, p, Filters(date_from=today - timedelta(days=120), date_to=today + timedelta(days=1)))
    out = []
    for r in data["students"]:
        u = db.get(User, uuid.UUID(r["student_id"]))
        if u is not None:
            out.append(_risk_out(db, u, r))
    return sorted(out, key=lambda x: -x["riskScore"])


# Feature F22 / FR-22 — At-Risk Student Early Warning (Owner: Member 4)
def ui_risk_distribution(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Counts per early-warning level. Holders of `analytics.read` without individual risk access
    (department heads) get the same counts over their analytics scope, suppressed below the minimum
    cohort size."""
    if p.has("risk.read") or p.has("student.read_assigned"):
        data = risk_list(db, p, _analytics_filters(120))
    elif p.has("analytics.read"):
        data = risk_list(db, p, _analytics_filters(120), cap="analytics.read")
        if sum(data["counts"].values()) < _min_n(db, p):
            return []
    else:
        raise PermissionDenied()
    counts = data["counts"]
    colors = {"low": "#10b981", "medium": "#f59e0b", "high": "#f97316", "critical": "#ef4444"}
    return [
        {"level": RISK_UI[k].title(), "count": counts.get(k, 0), "color": colors[RISK_UI[k]]}
        for k in ("none", "watch", "elevated", "high")
    ]


# ------------------------------------------------------------------ writes moved out of the views


# Feature F22 / FR-22 — At-Risk Student Early Warning (Owner: Member 4)
def risk_list_audited(db: Session, p: Principal, f: Filters) -> dict[str, Any]:
    """The named early-warning list (risk.read or assigned advisees); every view is audited."""
    if not (p.has("risk.read") or p.has("student.read_assigned")):
        raise PermissionDenied()
    out = risk_list(db, p, f)
    record(
        db,
        "read.risk_list",
        category="read",
        actor_id=p.id,
        institution_id=p.institution_id,
        ip=p.ip,
        summary="Viewed early-warning list",
        meta={"students": len(out["students"])},
    )
    return out


# ==================================================================================================
# F23 / FR-23 — Report Export
# ==================================================================================================


# Feature F23 / FR-23 — Report Export (Owner: Member 4)
def build_rows(db: Session, p: Principal, kind: str, f: Filters) -> tuple[list[str], list[list[Any]], dict[str, Any]]:
    if kind == "student_progress":  # F23: authorization is per student (advisee / linked / staff in scope)
        f.validate()
        return progress_rows(db, p, f)
    cap = REQUIRED_CAP[kind]
    if not (p.has(cap) or (kind == "risk_list" and p.has("student.read_assigned"))):
        raise PermissionDenied("You don't have access to this report.")
    f.validate()
    if kind in ("workload", "department_workload"):
        data = department_workload(db, p, f)
        return (
            ["Course", "Title", "Assessments", "Major", "Estimated hours"],
            [[d["course_code"], d["course_title"], d["assessments"], d["major"], d["estimated_hours"]] for d in data],
            {"rows": len(data)},
        )
    if kind == "deadlines":
        sections = scoped_sections(db, p, f)
        rows = (
            db.execute(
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
            if sections
            else []
        )
        return (
            ["Course", "Assessment", "Type", "Due (UTC)", "Weight %", "Estimated hours", "State"],
            [[c, t, k, d.strftime("%Y-%m-%d %H:%M"), float(w), e, s] for c, t, k, d, w, e, s in rows],
            {"rows": len(rows)},
        )
    if kind == "extension_history":
        sections = scoped_sections(db, p, f, cap="extension.read")
        ext_rows = (
            db.execute(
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
            if sections
            else []
        )

        def fmt(d: datetime | None) -> str:
            return d.strftime("%Y-%m-%d %H:%M") if d else ""

        # Reasons are deliberately excluded (data minimization).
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
            [[c, t, n, s, fmt(o), fmt(r), fmt(a), fmt(cr), fmt(de)] for c, t, n, s, o, r, a, cr, de in ext_rows],
            {"rows": len(ext_rows)},
        )
    if kind == "late_submissions":
        f.status = "late"
        allowed = set(scoped_sections(db, p, f, cap="submission.read"))
        items = [r for r in due_items(db, p, f) if r["section_id"] in allowed]
        names = (
            {u.id: u.full_name for u in db.scalars(select(User).where(User.id.in_({r["student_id"] for r in items})))}
            if items
            else {}
        )
        return (
            ["Course", "Section", "Assessment", "Student", "Effective due", "Submitted"],
            [
                [
                    r["course_code"],
                    r["section_code"],
                    r["assessment"],
                    names.get(r["student_id"], ""),
                    r["effective_due_at"].strftime("%Y-%m-%d %H:%M"),
                    r["submitted_at"].strftime("%Y-%m-%d %H:%M"),
                ]
                for r in items
            ],
            {"rows": len(items)},
        )
    if kind == "risk_list":
        risk = risk_list(db, p, f)
        return (
            ["Student", "Level", "Reasons", "Suggested support"],
            [
                [
                    s["student_name"],
                    s["level"],
                    "; ".join(x["text"] for x in s["reasons"]),
                    " ".join(s["support_actions"]),
                ]
                for s in risk["students"]
            ],
            {"rows": len(risk["students"]), "disclaimer": risk["disclaimer"]},
        )
    raise PermissionDenied("Unknown report.")


# Feature F23 / FR-23 — Report Export (Owner: Member 4)
def generate(db: Session, export_id: uuid.UUID) -> ReportExport:
    """Job body. Idempotent: a ready export is not regenerated."""
    ex = db.get(ReportExport, export_id)
    assert ex is not None
    if ex.status == "ready":
        return ex
    user = db.get(User, ex.requested_by)
    assert user is not None
    p = load_principal(db, user, None)  # authorization re-checked inside the job
    try:
        fl = {k: v for k, v in ex.filters.items() if v is not None}
        f = Filters(
            **{
                **fl,
                "date_from": datetime.fromisoformat(fl["date_from"]).date(),
                "date_to": datetime.fromisoformat(fl["date_to"]).date(),
                **{k: uuid.UUID(v) for k, v in fl.items() if k.endswith("_id")},
            }
        )
        cols, rows, meta = build_rows(db, p, ex.kind, f)
        meta = {"Generated (UTC)": utcnow().strftime("%Y-%m-%d %H:%M"), "Filters": ex.filters, **meta}
        title = ex.kind.replace("_", " ").capitalize() + " report"
        data = to_xlsx(title, cols, rows, meta) if ex.file_format == "xlsx" else to_pdf(title, cols, rows, meta)
        root = Path(get_settings().report_dir)
        root.mkdir(parents=True, exist_ok=True)
        key = f"{ex.id.hex}.{ex.file_format}"
        (root / key).write_bytes(data)
        ex.status, ex.storage_key, ex.row_count, ex.finished_at = "ready", key, len(rows), utcnow()
    except PermissionDenied:
        ex.status, ex.error, ex.finished_at = "failed", "Access no longer permitted", utcnow()
    except Exception as exc:
        log.exception("report_generation_failed", extra={"export_id": str(export_id), "kind": ex.kind})
        ex.status = "failed"
        ex.error = f"{type(exc).__name__}: {exc}"[:500]
        ex.finished_at = utcnow()
    db.flush()
    return ex


# Feature F23 / FR-23 — Report Export (Owner: Member 4)
def request_report(db: Session, p: Principal, body: Any) -> ReportExport:
    """Validates scope and filters, records the export request (audited). The caller commits and queues it."""
    if body.kind == "student_progress":  # F23
        if body.student_id is None:
            raise ValidationFailed("Choose a student for this report.", code="STUDENT_REQUIRED")
        if not can_export_student(db, p, body.student_id):
            raise PermissionDenied("You don't have access to this student's report.")
    elif not (p.has(REQUIRED_CAP[body.kind]) or (body.kind == "risk_list" and p.has("student.read_assigned"))):
        raise PermissionDenied("You don't have access to this report.")
    f = Filters(
        body.date_from,
        body.date_to,
        body.term_id,
        body.department_id,
        body.course_id,
        body.section_id,
        body.cohort_id,
        body.assessment_type,
        student_id=getattr(body, "student_id", None),
    )
    f.validate()
    ex = ReportExport(requested_by=p.id, kind=body.kind, file_format=body.file_format, filters=f.as_dict())
    db.add(ex)
    db.flush()
    record(
        db,
        "export.report_requested",
        category="export",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="report",
        target_id=ex.id,
        ip=p.ip,
        summary=f"{body.kind} report requested",
        meta={"format": body.file_format, "filters": f.as_dict()},
    )
    return ex


# Feature F23 / FR-23 — Report Export (Owner: Member 4)
def create_report_schedule(db: Session, p: Principal, body: Any) -> Any:
    """A recurring report for the caller (audited). Delivery by email is simulated unless SMTP is set."""
    from app.models.models import ReportSchedule

    if body.kind == "student_progress":
        raise ValidationFailed("Student progress reports are exported on demand, not scheduled.")
    if not p.has(REQUIRED_CAP[body.kind]):
        raise PermissionDenied("You don't have access to this report.")
    sched = ReportSchedule(
        owner_id=p.id,
        kind=body.kind,
        file_format=body.file_format,
        frequency=body.frequency,
        filters={
            "days": body.days,
            "department_id": str(body.department_id) if body.department_id else None,
            "course_id": str(body.course_id) if body.course_id else None,
            "section_id": str(body.section_id) if body.section_id else None,
        },
    )
    db.add(sched)
    record(
        db,
        "export.schedule_created",
        category="export",
        actor_id=p.id,
        institution_id=p.institution_id,
        ip=p.ip,
        summary=f"Scheduled {body.frequency} {body.kind} report",
    )
    return sched


# Feature F23 / FR-23 — Report Export (Owner: Member 4)
def report_for_download(db: Session, p: Principal, report_id: uuid.UUID) -> tuple[ReportExport, Path]:
    """The caller's own finished report file (audited download)."""
    ex = db.get(ReportExport, report_id)
    if ex is None or ex.requested_by != p.id or ex.status != "ready" or not ex.storage_key:
        raise NotFound()
    path = Path(get_settings().report_dir) / ex.storage_key
    if not path.exists():
        raise NotFound("The report file has expired. Generate it again.")
    record(
        db,
        "export.report_downloaded",
        category="export",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="report",
        target_id=ex.id,
        ip=p.ip,
        summary=f"{ex.kind} report downloaded",
    )
    return ex, path


# ---------------------------------------------------------------- F23: single-student progress report


# Feature F23 / FR-23 — Report Export (Owner: Member 4)
def progress_rows(db: Session, p: Principal, f: Filters) -> tuple[list[str], list[list[Any]], dict[str, Any]]:
    """F23 — rows of a student progress report. Guardians get only the fields their link permits and
    never study logs; advisors and staff also see estimated vs logged hours."""
    if f.student_id is None:
        raise ValidationFailed("Choose a student for this report.", code="STUDENT_REQUIRED")
    if not can_export_student(db, p, f.student_id):
        raise PermissionDenied("You don't have access to this student's report.")
    student = db.get(User, f.student_id)
    assert student is not None
    gfields = guardian_fields(db, p, f.student_id)
    is_guardian = bool(gfields) and advisor_level(db, p, f.student_id) is None and not p.has("report.export")
    tz = ZoneInfo(student.timezone or "UTC")
    start = datetime.combine(f.date_from, time.min, tz)
    end = datetime.combine(f.date_to, time.min, tz)
    now = utcnow()
    items = [it for it in student_items(db, student, start, end) if it.source == "assessment" and it.due_at < end]
    logged: dict[uuid.UUID | None, float] = defaultdict(float)
    if not is_guardian:
        for e in db.scalars(select(TimeEntry).where(TimeEntry.student_id == student.id, TimeEntry.state == "stopped")):
            logged[e.assessment_id] += (e.accumulated_seconds or 0) / 3600
    cols = ["Course", "Assessment", "Type", "Due"]
    show_status = not is_guardian or "submission_status" in (gfields or set())
    if show_status:
        cols.append("Status")
    if not is_guardian:
        cols += ["Estimated hours", "Logged hours"]
    rows: list[list[Any]] = []
    for it in sorted(items, key=lambda x: x.due_at):
        row: list[Any] = [it.course_code, it.title, it.kind, it.due_at.astimezone(tz).strftime("%Y-%m-%d %H:%M")]
        if show_status:
            row.append("Submitted" if it.submitted else ("Missing" if it.due_at < now else "Upcoming"))
        if not is_guardian:
            row += [round(float(it.effort_hours or 0), 1), round(logged.get(it.id, 0.0), 1)]
        rows.append(row)
    if is_guardian and "deadlines" not in (gfields or set()):
        raise PermissionDenied("The student hasn't shared deadlines with you.")
    record(
        db,
        "read.student_progress_report",
        category="read",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="user",
        target_id=student.id,
        ip=p.ip,
        summary="Student progress report built",
    )
    return cols, rows, {"rows": len(rows), "Student": student.full_name}


# Feature F23 / FR-23 — Report Export (Owner: Member 4)
def exportable_students(db: Session, p: Principal) -> list[dict[str, Any]]:
    """F23 — students the caller may export a progress report for (advisees with detail / linked)."""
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
    out = []
    for sid in ids:
        if can_export_student(db, p, sid):
            u = db.get(User, sid)
            if u is not None:
                out.append({"id": str(u.id), "name": u.full_name, "studentId": u.external_id or ""})
    return sorted(out, key=lambda x: x["name"])


# ==================================================================================================
# F24 / FR-24 — Calendar Synchronization
# ==================================================================================================


# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
# Integration use cases shared by controllers (file access authorization).


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
# ML business logic: training runs, the validation/activation gate,
# predictions with rule-based fallback, prediction history, risk scores,
# effort-estimation analysis and drift monitoring.
#
# Safety rules enforced here
# - A version serves predictions only after a human activates it, and only if
#   it passed the metric gate on its held-out split. Versions trained on
#   synthetic data additionally need an explicit acknowledgement.
# - If no active version exists, or loading/predicting fails, the documented
#   rule-based method answers instead and the response says so (`method`).
# - Outputs are advisory. Nothing here changes grades, deadlines, estimates or
#   eligibility; instructors apply an effort suggestion explicitly.
log = logging.getLogger(__name__)


# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
def calendar_connect_start(p: Principal, provider: str) -> tuple[str, str]:
    """Where to send the browser to grant calendar access. Returns (url, binder for the cookie)."""
    if provider != "google" or not sso.google_configured():
        raise AppError(
            "This calendar provider isn't set up for live sync.", code="CALENDAR_NOT_CONFIGURED", status_code=501
        )
    state, _nonce, binder = oauth_state("calendar", provider, p.id)
    return calendar_provider.google_calendar_authorization_url(state), binder


def calendar_connect(db: Session, p: Principal, provider: str, code: str, state: str | None, binder: str | None) -> Any:
    """Connect a calendar. Google is live once its credentials are set (the code comes from Google's
    consent screen and is checked against this browser's state); otherwise the simulated adapter
    records a connection without contacting anyone. The caller commits."""
    if provider == "google" and sso.google_configured():
        check_oauth_state(state, binder, "calendar", provider, p.id)
        try:
            return services.connect_google(db, p.user, code)
        except calendar_provider.CalendarProviderError as exc:
            raise AppError(str(exc), code="CALENDAR_CONNECT_FAILED", status_code=400) from exc
    return services.connect(db, p.user, provider, code)


# ==================================================================================================
# F25 / FR-25 — Audit Logs and System Configuration
# ==================================================================================================


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
# Institution configuration registry.
#
# Every institution-specific policy value lives here with a documented default.
# Overrides are stored per institution in `institution_settings`, validated
# against the key's type, and audited on change.


def _validate(key: str, value: Any) -> Any:
    d = REGISTRY[key]
    try:
        if isinstance(d.type_, type) and issubclass(d.type_, BaseModel):
            return d.type_.model_validate(value).model_dump()
        return d.type_.validate_python(value)
    except ValidationError as exc:
        raise ValidationFailed(
            f"That value isn't valid for '{key}'. {d.description}",
            code="INVALID_SETTING",
            details={"errors": [e["msg"] for e in exc.errors()]},
        ) from exc


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
def get_setting(db: Session, institution_id: uuid.UUID, key: str) -> Any:
    if key not in REGISTRY:
        raise NotFound(f"There's no setting called '{key}'.")
    # Request-scoped cache: one query per institution per request, not per call.
    cache: dict[uuid.UUID, dict[str, Any]] = db.info.setdefault("settings_cache", {})
    if institution_id not in cache:
        cache[institution_id] = {
            r.key: r.value
            for r in db.scalars(select(InstitutionSetting).where(InstitutionSetting.institution_id == institution_id))
        }
    return cache[institution_id].get(key, REGISTRY[key].default)


def all_settings(db: Session, institution_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = {
        r.key: r
        for r in db.scalars(select(InstitutionSetting).where(InstitutionSetting.institution_id == institution_id))
    }
    return [
        {
            "key": k,
            "value": rows[k].value if k in rows else d.default,
            "default": d.default,
            "description": d.description,
            "overridden": k in rows,
        }
        for k, d in REGISTRY.items()
    ]


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
def set_setting(db: Session, institution_id: uuid.UUID, key: str, value: Any, actor_id: uuid.UUID) -> tuple[Any, Any]:
    """Returns (old, new). Caller audits and commits."""
    if key not in REGISTRY:
        raise NotFound(f"There's no setting called '{key}'.")
    new = _validate(key, value)
    if key in ("workload.thresholds", "workload.daily_thresholds") and not (
        new["light_max"] < new["moderate_max"] <= new["heavy_max"]
    ):
        raise ValidationFailed("Thresholds must increase: light < moderate <= heavy.", code="INVALID_SETTING")
    if key == "guardian.allowed_fields" and not set(new) <= GUARDIAN_FIELD_CATALOG:
        raise ValidationFailed(
            "Allowed guardian fields must come from: " + ", ".join(sorted(GUARDIAN_FIELD_CATALOG)),
            code="INVALID_SETTING",
        )
    if key == "notifications.templates":
        new = validate_template_overrides(new)
    old = get_setting(db, institution_id, key)
    db.info.pop("settings_cache", None)
    row = db.scalar(
        select(InstitutionSetting).where(
            InstitutionSetting.institution_id == institution_id, InstitutionSetting.key == key
        )
    )
    if row is None:
        row = InstitutionSetting(institution_id=institution_id, key=key, value=new)
        db.add(row)
    else:
        row.value = new
    row.updated_by = actor_id
    db.flush()
    return old, new


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
# Audit service. Writes happen inside the caller's transaction so an action
# and its audit record commit (or roll back) together.


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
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
    assert category in CATEGORIES, category
    ev = AuditEvent(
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
    db.add(ev)
    return ev


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
def validate_template_overrides(value: dict[str, dict[str, str]]) -> dict[str, dict[str, str]]:
    """Each override must name a known, unlocked kind, use only title/body/why, stay within length
    limits and use only the placeholders the built-in template provides."""
    out: dict[str, dict[str, str]] = {}
    base = TEMPLATES["en"]
    for kind, fields in value.items():
        if kind not in base:
            raise ValidationFailed(f"There's no notification template called '{kind}'.", code="INVALID_TEMPLATE")
        if kind in LOCKED_TEMPLATE_KINDS:
            raise ValidationFailed(
                "Security message templates ship with the release and can't be changed.", code="TEMPLATE_LOCKED"
            )
        unknown = set(fields) - set(TEMPLATE_FIELDS)
        if unknown:
            raise ValidationFailed("Templates have only a title, body and reason (why).", code="INVALID_TEMPLATE")
        allowed: set[str] = set()
        for f in TEMPLATE_FIELDS:
            allowed |= template_placeholders(base[kind][f])
        clean: dict[str, str] = {}
        for f, text in fields.items():
            text = text.strip()
            if not text:
                raise ValidationFailed(f"The {f} can't be empty.", code="INVALID_TEMPLATE")
            if len(text) > TEMPLATE_MAX_LEN[f]:
                raise ValidationFailed(
                    f"The {f} can be at most {TEMPLATE_MAX_LEN[f]} characters.", code="INVALID_TEMPLATE"
                )
            try:
                used = template_placeholders(text)
            except ValueError as exc:
                raise ValidationFailed(str(exc), code="INVALID_TEMPLATE") from exc
            extra = used - allowed
            if extra:
                raise ValidationFailed(
                    "Unknown placeholder(s): "
                    + ", ".join("{" + x + "}" for x in sorted(extra))
                    + ". Available: "
                    + ", ".join("{" + x + "}" for x in sorted(allowed)),
                    code="INVALID_TEMPLATE",
                    details={"unknown": sorted(extra), "allowed": sorted(allowed)},
                )
            clean[f] = text
        if clean:
            out[kind] = clean
    return out


# ------------------------------------------------------------------- administration


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
def ui_audit_logs(db: Session, p: Principal, limit: int = 300) -> list[dict[str, Any]]:
    stmt, full = audit_scope(p, minimal_categories=("security", "access"))
    rows = db.scalars(stmt.order_by(AuditEvent.at.desc()).limit(limit)).all()
    actors = {u.id: u for u in db.scalars(select(User).where(User.id.in_({r.actor_id for r in rows if r.actor_id})))}
    from app.controllers.permissions import ROLE_PRECEDENCE

    held: dict[uuid.UUID, set[str]] = defaultdict(set)
    for uid, key in db.execute(
        select(UserRole.user_id, Role.key)
        .join(Role, Role.id == UserRole.role_id)
        .where(UserRole.user_id.in_(list(actors)))
    ):
        held[uid].add(key)
    roles = {uid: next((k for k in ROLE_PRECEDENCE if k in keys), sorted(keys)[0]) for uid, keys in held.items()}
    out = []
    for r in rows:
        bad = any(w in r.action for w in ("fail", "denied", "locked", "rejected", "reuse"))
        warn = any(w in r.action for w in ("reset", "revoke", "escalat", "disable"))
        out.append(
            {
                "id": str(r.id),
                "timestamp": _iso(r.at),
                "user": actors[r.actor_id].full_name if r.actor_id in actors else "System",
                "role": roles.get(r.actor_id, "system") if r.actor_id else "system",
                "action": r.action,
                "category": r.category,
                "resource": f"{r.target_type}:{r.target_id}" if r.target_type else "",
                "ip": (r.ip or "") if full else "",
                "status": "failed" if bad else "warning" if warn else "success",
                "details": r.summary,
            }
        )
    return out


def ui_thresholds(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require("config.manage")
    out = []
    for tid, key, sub, name, unit, cat in UI_THRESHOLDS:
        v = get_setting(db, p.institution_id, key)
        if sub is not None:
            v = v.get(sub) if isinstance(v, dict) else None
        out.append(
            {
                "id": tid,
                "name": name,
                "description": REGISTRY[key].description,
                "value": "" if v is None else str(v),
                "unit": unit,
                "category": cat,
            }
        )
    return out


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
def ui_update_threshold(db: Session, p: Principal, tid: str, value: str) -> dict[str, Any]:
    p.require("config.manage")
    spec = next((t for t in UI_THRESHOLDS if t[0] == tid), None)
    if spec is None:
        raise NotFound()
    _, key, sub, *_ = spec
    raw = value.strip()
    try:
        parsed: Any = None if raw == "" else float(raw) if "." in raw else int(raw)
    except ValueError as exc:
        raise ValidationFailed("Enter a number.") from exc
    if sub is not None:
        cur = dict(get_setting(db, p.institution_id, key))
        cur[sub] = parsed
        parsed = cur
    actions.change_setting(db, p, key, parsed)
    db.commit()
    return next(t for t in ui_thresholds(db, p) if t["id"] == tid)


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
def reset_setting(db: Session, p: Principal, key: str) -> dict[str, Any]:
    """Removes the institution's value so the built-in default applies again. Audited."""
    p.require("config.manage")
    if key not in REGISTRY:
        raise NotFound(f"There's no setting called '{key}'.")
    row = db.scalar(
        select(InstitutionSetting).where(
            InstitutionSetting.institution_id == p.institution_id, InstitutionSetting.key == key
        )
    )
    d = REGISTRY[key]
    if row is not None:
        old = row.value
        db.delete(row)
        db.flush()
        db.info.pop("settings_cache", None)
        record(
            db,
            "config.setting_reset",
            category="config",
            actor_id=p.id,
            institution_id=p.institution_id,
            target_type="setting",
            target_id=key,
            ip=p.ip,
            summary=f"Setting {key} reset to default",
            meta={"before": old, "after": d.default},
        )
    db.commit()
    return {"key": key, "value": d.default, "default": d.default, "description": d.description, "overridden": False}


def _template_out(kind: str, overrides: dict[str, dict[str, str]]) -> dict[str, Any]:
    base = TEMPLATES["en"][kind]
    ov = overrides.get(kind) or {}
    placeholders: set[str] = set()
    for f in TEMPLATE_FIELDS:
        placeholders |= template_placeholders(base[f])
    return {
        "kind": kind,
        "title": ov.get("title", base["title"]),
        "body": ov.get("body", base["body"]),
        "why": ov.get("why", base["why"]),
        "default": {f: base[f] for f in TEMPLATE_FIELDS},
        "placeholders": sorted(placeholders),
        "customized": bool(ov),
        "locked": kind in LOCKED_TEMPLATE_KINDS,
        "maxLength": dict(TEMPLATE_MAX_LEN),
    }


def ui_notification_templates(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require("config.manage")
    ov = template_overrides(db, p.institution_id)
    return [_template_out(k, ov) for k in TEMPLATES["en"]]


def _save_template_overrides(
    db: Session, p: Principal, kind: str, new_all: dict[str, dict[str, str]], action: str, summary: str
) -> dict[str, Any]:
    old_all = template_overrides(db, p.institution_id)
    if new_all:
        set_setting(db, p.institution_id, "notifications.templates", new_all, p.id)
    else:
        row = db.scalar(
            select(InstitutionSetting).where(
                InstitutionSetting.institution_id == p.institution_id,
                InstitutionSetting.key == "notifications.templates",
            )
        )
        if row is not None:
            db.delete(row)
            db.flush()
        db.info.pop("settings_cache", None)
    base = TEMPLATES["en"][kind]
    record(
        db,
        action,
        category="config",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="notification_template",
        target_id=kind,
        ip=p.ip,
        summary=summary,
        meta={"before": old_all.get(kind) or base, "after": new_all.get(kind) or base},
    )
    db.commit()
    return _template_out(kind, template_overrides(db, p.institution_id))


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
def ui_update_notification_template(db: Session, p: Principal, kind: str, fields: dict[str, str]) -> dict[str, Any]:
    p.require("config.manage")
    if kind not in TEMPLATES["en"]:
        raise NotFound()
    base = TEMPLATES["en"][kind]
    current = template_overrides(db, p.institution_id)
    # Store only the fields that differ from the built-in wording.
    merged = {**base, **(current.get(kind) or {}), **{k: v for k, v in fields.items() if v is not None}}
    changed = {f: merged[f].strip() for f in TEMPLATE_FIELDS if merged[f].strip() != base[f]}
    new_all = {k: v for k, v in current.items() if k != kind}
    if changed:
        new_all[kind] = changed
    # Validate even an unchanged edit so a locked kind is always refused.
    validate_template_overrides({kind: {f: merged[f] for f in TEMPLATE_FIELDS}})
    return _save_template_overrides(db, p, kind, new_all, "config.template_updated", f"Template {kind} updated")


def ui_reset_notification_template(db: Session, p: Principal, kind: str) -> dict[str, Any]:
    p.require("config.manage")
    if kind not in TEMPLATES["en"]:
        raise NotFound()
    current = template_overrides(db, p.institution_id)
    if kind not in current:
        return _template_out(kind, current)
    new_all = {k: v for k, v in current.items() if k != kind}
    return _save_template_overrides(db, p, kind, new_all, "config.template_reset", f"Template {kind} reset")


def ui_semester(db: Session, p: Principal) -> dict[str, Any]:
    t = current_term(db, p.institution_id)
    if t is None:
        return {"current": "No current term", "academicYear": "", "weeksElapsed": 0, "weeksTotal": 0}
    today = utcnow().date()
    total = max(1, round((t.end_date - t.start_date).days / 7))
    return {
        "current": t.name,
        "academicYear": f"{t.start_date.year} / {t.start_date.year + 1}",
        "weeksElapsed": max(0, min(total, (today - t.start_date).days // 7 + 1)),
        "weeksTotal": total,
        "startDate": t.start_date.isoformat(),
        "endDate": t.end_date.isoformat(),
    }


def ui_terms(db: Session, p: Principal) -> dict[str, Any]:
    if not (p.has("term.manage") or p.has("exam.read")):
        raise PermissionDenied()
    cur = current_term(db, p.institution_id)
    today = utcnow().date()
    terms = db.scalars(
        select(Term).where(Term.institution_id == p.institution_id).order_by(Term.start_date.desc())
    ).all()
    hols = db.scalars(select(Holiday).where(Holiday.institution_id == p.institution_id).order_by(Holiday.day)).all()
    return {
        "currentTerm": cur.name if cur else "",
        "terms": [
            {
                "id": str(t.id),
                "code": t.code,
                "name": t.name,
                "start": t.start_date.isoformat(),
                "end": t.end_date.isoformat(),
                "weeks": round((t.end_date - t.start_date).days / 7),
                "status": "archived"
                if t.status == "archived"
                else "current"
                if t.start_date <= today <= t.end_date
                else "upcoming"
                if t.start_date > today
                else "past",
            }
            for t in terms
        ],
        "holidays": [
            {"id": str(h.id), "name": h.name, "start": h.day.isoformat(), "end": h.day.isoformat(), "days": 1}
            for h in hols
        ],
    }


# ==================================================================================================
# EXTRA FEATURES — implemented in the code but outside the agreed F1–F25 list
# ==================================================================================================


# ==================================================================================================
# F26 / FR-26 — Role Dashboards   [extra feature, outside F1–F25]
# ==================================================================================================


def my_recent(db: Session, p: Principal, limit: int = 20) -> list[AdvisorIntervention]:
    ids = assigned_student_ids(db, p.id)
    if not ids:
        return []
    return list(
        db.scalars(
            select(AdvisorIntervention)
            .where(AdvisorIntervention.student_id.in_(ids))
            .order_by(AdvisorIntervention.created_at.desc())
            .limit(limit)
        )
    )


# Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
# Role dashboards. Every figure is computed from live data on request; there
# are no stored or hard-coded numbers. Each builder enforces its own scope:
# the caller only sees sections, students and records their grants cover, and
# aggregate panels apply small-cohort suppression where individuals could be
# identified.


def _pending_grading(db: Session, section_ids: list[uuid.UUID], limit: int = 10) -> tuple[int, list[dict[str, Any]]]:
    if not section_ids:
        return 0, []
    base = (
        join_section_course(
            select(
                Submission.id,
                Submission.submitted_at,
                Submission.is_late,
                Assessment.id,
                Assessment.title,
                Course.code,
                User.full_name,
            ).join(Assessment, Assessment.id == Submission.assessment_id)
        )
        .join(User, User.id == Submission.student_id)
        .outerjoin(Grade, Grade.submission_id == Submission.id)
        .where(Assessment.section_id.in_(section_ids), Grade.id.is_(None), Assessment.canceled_at.is_(None))
    )
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = db.execute(base.order_by(Submission.submitted_at).limit(limit)).all()
    return int(total), [
        {
            "submission_id": sid,
            "submitted_at": at,
            "is_late": late,
            "assessment_id": aid,
            "assessment": t,
            "course_code": cc,
            "student_name": name,
        }
        for sid, at, late, aid, t, cc, name in rows
    ]


# -------------------------------------------------------------------- student


# Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
def student(db: Session, p: Principal) -> dict[str, Any]:
    if not p.has_self("self.read"):
        raise PermissionDenied()

    u = p.user
    now = utcnow()
    tz = zone(u.timezone)
    wd = dashboard(db, u)
    # Per-course progress & performance over enrolled sections.
    secs = list(
        db.scalars(select(Enrollment.section_id).where(Enrollment.student_id == u.id, Enrollment.status == "active"))
    )
    labels = _section_labels(db, secs)
    rows = db.execute(
        select(Assessment, DueDateOverride.due_at, Submission)
        .outerjoin(
            DueDateOverride, (DueDateOverride.assessment_id == Assessment.id) & (DueDateOverride.student_id == u.id)
        )
        .outerjoin(Submission, (Submission.assessment_id == Assessment.id) & (Submission.student_id == u.id))
        .where(Assessment.section_id.in_(secs), Assessment.state == "published", Assessment.canceled_at.is_(None))
    ).all()
    per: dict[uuid.UUID, dict[str, Any]] = {}
    status: Counter[str] = Counter()
    grades: list[dict[str, Any]] = []
    for a, ov, sub in rows:
        lab = labels.get(a.section_id)
        if lab is None:
            continue
        d = per.setdefault(
            a.section_id,
            {
                **lab,
                "assessments": 0,
                "due": 0,
                "submitted": 0,
                "graded": 0,
                "weight_done": 0.0,
                "weight_total": 0.0,
                "grade_points": [],
            },
        )
        eff = max(a.due_at, ov) if ov else a.due_at
        d["assessments"] += 1
        d["weight_total"] += float(a.weight)
        if eff < now and a.submission_type != "none":
            d["due"] += 1
            status["missing" if sub is None else ("late" if sub.is_late else "on_time")] += 1
        if sub is not None:
            d["submitted"] += 1
            if sub.adjusted_score is not None and a.max_marks:
                pct = 100 * sub.adjusted_score / a.max_marks
                d["graded"] += 1
                d["weight_done"] += float(a.weight)
                d["grade_points"].append(pct)
                grades.append(
                    {"at": sub.graded_at, "title": a.title, "course_code": lab["course_code"], "percent": round(pct, 1)}
                )
    courses = []
    for d in per.values():
        gp = d.pop("grade_points")
        d["average_percent"] = round(statistics.mean(gp), 1) if gp else None
        d["progress_percent"] = round(100 * d["weight_done"] / d["weight_total"], 1) if d["weight_total"] else None
        courses.append(d)
    courses.sort(key=lambda d: d["course_code"])
    grades.sort(key=lambda g: g["at"] or now)
    # Study time: last 4 weeks of timer/manual entries.
    ws0 = week_start(now.astimezone(tz).date())
    since = datetime.combine(ws0 - timedelta(weeks=3), datetime.min.time(), tzinfo=tz)
    entries = db.execute(
        select(TimeEntry.started_at, TimeEntry.accumulated_seconds, TimeEntry.assessment_id).where(
            TimeEntry.student_id == u.id, TimeEntry.started_at >= since
        )
    ).all()
    weeks_hours = {ws0 - timedelta(weeks=i): 0.0 for i in range(3, -1, -1)}
    for at, secs_, _aid in entries:
        w = week_start(at.astimezone(tz).date())
        if w in weeks_hours:
            weeks_hours[w] += secs_ / 3600
    blocks = db.scalars(
        select(StudyBlock)
        .where(StudyBlock.student_id == u.id, StudyBlock.end_at > now)
        .order_by(StudyBlock.start_at)
        .limit(5)
    )
    unread = db.scalar(select(func.count()).where(Notification.user_id == u.id, Notification.read_at.is_(None))) or 0
    latest = db.scalars(
        select(Notification).where(Notification.user_id == u.id).order_by(Notification.created_at.desc()).limit(5)
    )
    total_due = sum(status.values())
    return {
        "welcome": {"name": wd["greeting_name"], "term": _term(db, p), "timezone": u.timezone},
        "kpis": {
            "due_next_7_days": len(wd["next_7_days"]),
            "overdue": len(wd["overdue"]),
            "week_hours": wd["week"]["hours"],
            "week_level": wd["week"]["level"],
            "available_hours": wd["week"]["available_hours"],
            "completion_rate": round((status["on_time"] + status["late"]) / total_due, 3) if total_due else None,
            "average_percent": round(statistics.mean(g["percent"] for g in grades), 1) if grades else None,
            "study_hours_this_week": round(weeks_hours.get(ws0, 0.0), 1),
        },
        "upcoming": wd["next_7_days"],
        "overdue": wd["overdue"],
        "suggested_actions": wd["suggested_actions"],
        "study_plan": [
            {
                "id": b.id,
                "assessment_id": b.assessment_id,
                "start_at": b.start_at,
                "end_at": b.end_at,
                "status": b.status,
            }
            for b in blocks
        ],
        "courses": courses,
        "study_time": [{"week_start": w, "hours": round(h, 1)} for w, h in weeks_hours.items()],
        "completion": {"on_time": status["on_time"], "late": status["late"], "missing": status["missing"]},
        "performance": grades[-12:],
        "notifications": {
            "unread": unread,
            "latest": [
                {
                    "id": n.id,
                    "title": n.title,
                    "kind": n.kind,
                    "created_at": n.created_at,
                    "read": n.read_at is not None,
                }
                for n in latest
            ],
        },
        "activity": _dashboards_activity(db, u.id),
    }


# ----------------------------------------------------------------- instructor


# Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
def instructor(db: Session, p: Principal) -> dict[str, Any]:
    secs = _instructor_sections(db, p)
    if not secs and not p.has("assessment.create"):
        raise PermissionDenied()
    labels = _section_labels(db, secs)
    now = utcnow()
    students = _students_in(db, secs)
    assessments = list(
        db.scalars(
            select(Assessment)
            .where(Assessment.section_id.in_(secs), Assessment.canceled_at.is_(None))
            .order_by(Assessment.due_at.desc())
        )
    )
    published = [a for a in assessments if a.state == "published"]
    stats = _submission_stats(db, [a.id for a in published])
    enrolled_by_sec = Counter(
        sid
        for (sid,) in db.execute(
            select(Enrollment.section_id).where(Enrollment.section_id.in_(secs), Enrollment.status == "active")
        )
    )
    sub_rows = []
    for a in [a for a in published if a.due_at < now][:10]:
        st = stats[a.id]
        n = enrolled_by_sec.get(a.section_id, 0)
        sub_rows.append(
            {
                "assessment_id": a.id,
                "title": a.title,
                "course_code": labels[a.section_id]["course_code"],
                "due_at": a.due_at,
                "enrolled": n,
                "submitted": st["submitted"],
                "late": st["late"],
                "missing": max(n - st["submitted"], 0),
                "graded": st["graded"],
            }
        )
    pending_n, pending = _pending_grading(db, secs)
    ext = db.execute(
        select(ExtensionRequest, Assessment.title, User.full_name)
        .join(Assessment, Assessment.id == ExtensionRequest.assessment_id)
        .join(User, User.id == ExtensionRequest.student_id)
        .where(Assessment.section_id.in_(secs), ExtensionRequest.status.in_(OPEN_EXT))
        .order_by(ExtensionRequest.created_at)
    ).all()
    aids = [a.id for a in assessments]
    clashes = db.scalars(
        select(ClashRecord)
        .where(or_(ClashRecord.assessment_a_id.in_(aids), ClashRecord.assessment_b_id.in_(aids)))
        .order_by(ClashRecord.detected_at.desc())
        .limit(20)
    ).all()
    seen: set[tuple[uuid.UUID, uuid.UUID]] = set()
    clash_rows = []
    titles = {a.id: a.title for a in assessments}
    for c in clashes:
        k = (c.assessment_a_id, c.assessment_b_id)
        if k in seen:
            continue
        seen.add(k)
        clash_rows.append(
            {
                "a": titles.get(c.assessment_a_id, "Another course's assessment"),
                "b": titles.get(c.assessment_b_id, "Another course's assessment"),
                "affected_students": c.affected_students,
                "detected_at": c.detected_at,
            }
        )
    # Grade distribution across graded work in these sections.
    bands: Counter[int] = Counter()
    for adj, mx in db.execute(
        select(Grade.adjusted_score, Assessment.max_marks)
        .join(Submission, Submission.id == Grade.submission_id)
        .join(Assessment, Assessment.id == Submission.assessment_id)
        .where(Assessment.section_id.in_(secs))
    ):
        if mx:
            bands[min(int(100 * adj / mx) // 10 * 10, 90)] += 1
    min_n = _min_n(db, p)
    risk = _risk_counts(db, students) if p.has("risk.read") else None
    return {
        "term": _term(db, p),
        "kpis": {
            "sections": len(secs),
            "students": len(students),
            "assessments": len(published),
            "drafts": sum(1 for a in assessments if a.state in ("draft", "scheduled")),
            "pending_grading": pending_n,
            "open_extensions": len(ext),
            "deadline_conflicts": len(clash_rows),
            "high_risk_students": risk["high"] if risk and len(students) >= min_n else None,
        },
        "courses": [{**labels[s], "students": enrolled_by_sec.get(s, 0)} for s in secs],
        "submission_stats": sub_rows,
        "pending_grading": pending,
        "extension_requests": [
            {
                "id": r.id,
                "assessment": t,
                "student_name": n,
                "status": r.status,
                "requested_due_at": r.requested_due_at,
                "created_at": r.created_at,
            }
            for r, t, n in ext[:8]
        ],
        "conflicts": clash_rows[:8],
        "course_workload": _weekly_estimated_hours(db, secs, institution_timezone(db, p.institution_id)),
        "risk_summary": _suppress(risk, len(students), min_n) if risk else None,
        "grade_distribution": [
            {"band": f"{b}-{b + 9 if b < 90 else 100}", "count": bands.get(b, 0)} for b in range(0, 100, 10)
        ],
        "assessments": [
            {
                "id": a.id,
                "title": a.title,
                "kind": a.kind,
                "state": a.state,
                "due_at": a.due_at,
                "course_code": labels[a.section_id]["course_code"],
                "weight": float(a.weight),
            }
            for a in assessments[:15]
        ],
    }


# ------------------------------------------------------------------------- TA


# Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
def ta(db: Session, p: Principal) -> dict[str, Any]:
    rows = db.execute(select(TAAssignment.section_id, TAAssignment.can_grade).where(TAAssignment.ta_id == p.id)).all()
    if not rows:
        raise PermissionDenied()
    secs = [s for s, _ in rows]
    grading_secs = [s for s, g in rows if g]
    labels = _section_labels(db, secs)
    now = utcnow()
    pending_n, pending = _pending_grading(db, grading_secs)
    late = db.execute(
        join_section_course(
            select(
                Submission.id,
                Submission.submitted_at,
                Submission.late_days,
                Assessment.title,
                Course.code,
                User.full_name,
            ).join(Assessment, Assessment.id == Submission.assessment_id)
        )
        .join(User, User.id == Submission.student_id)
        .where(
            Assessment.section_id.in_(secs),
            Submission.is_late.is_(True),
            Submission.submitted_at >= now - timedelta(days=21),
        )
        .order_by(Submission.submitted_at.desc())
        .limit(10)
    ).all()
    # A question is open if nobody but its author has replied and no answer is accepted.
    answered = (
        select(DiscussionPost.thread_id)
        .join(DiscussionThread, DiscussionThread.id == DiscussionPost.thread_id)
        .where(DiscussionPost.author_id != DiscussionThread.author_id, DiscussionPost.hidden.is_(False))
    )
    questions = db.execute(
        join_section_course(
            select(
                DiscussionThread.id, DiscussionThread.title, DiscussionThread.created_at, Assessment.title, Course.code
            ).join(Assessment, Assessment.id == DiscussionThread.assessment_id)
        )
        .where(
            Assessment.section_id.in_(secs),
            DiscussionThread.hidden.is_(False),
            DiscussionThread.accepted_post_id.is_(None),
            DiscussionThread.id.not_in(answered),
        )
        .order_by(DiscussionThread.created_at.desc())
        .limit(10)
    ).all()
    milestones = db.execute(
        join_section_course(
            select(
                Milestone.id, Milestone.title, Milestone.due_at, Milestone.progress, Assessment.title, Course.code
            ).join(Assessment, Assessment.id == Milestone.assessment_id)
        )
        .where(
            Assessment.section_id.in_(secs),
            Milestone.due_at >= now - timedelta(days=7),
            Milestone.due_at < now + timedelta(days=14),
        )
        .order_by(Milestone.due_at)
    ).all()
    recent = db.execute(
        join_section_course(
            select(Grade.graded_at, Grade.adjusted_score, Assessment.title, Assessment.max_marks, Course.code)
            .join(Submission, Submission.id == Grade.submission_id)
            .join(Assessment, Assessment.id == Submission.assessment_id)
        )
        .where(Grade.graded_by == p.id)
        .order_by(Grade.graded_at.desc())
        .limit(10)
    ).all()
    week_ago = now - timedelta(days=7)
    return {
        "term": _term(db, p),
        "kpis": {
            "assigned_sections": len(secs),
            "pending_grading": pending_n,
            "late_submissions_21d": len(late),
            "open_questions": len(questions),
            "milestones_upcoming": sum(1 for m in milestones if m[2] >= now),
            "graded_7d": sum(1 for r in recent if r[0] >= week_ago),
        },
        "courses": [{**labels[s], "can_grade": g} for s, g in rows],
        "pending_grading": pending,
        "late_submissions": [
            {
                "submission_id": i,
                "submitted_at": at,
                "late_days": d,
                "assessment": t,
                "course_code": c,
                "student_name": n,
            }
            for i, at, d, t, c, n in late
        ],
        "questions": [
            {"thread_id": i, "title": t, "created_at": at, "assessment": a, "course_code": c}
            for i, t, at, a, c in questions
        ],
        "milestones": [
            {"id": i, "title": t, "due_at": d, "progress": pr, "assessment": a, "course_code": c}
            for i, t, d, pr, a, c in milestones
        ],
        "recent_grading": [
            {"graded_at": at, "assessment": t, "course_code": c, "percent": round(100 * s / mx, 1) if mx else None}
            for at, s, t, mx, c in recent
        ],
    }


# ---------------------------------------------------------------- coordinator


# Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
def coordinator(db: Session, p: Principal) -> dict[str, Any]:
    if not (p.has("extension.coordinate") or p.has("deadline_swap.decide")) or not p.has("workload.read"):
        raise PermissionDenied()
    secs = list(db.scalars(section_ids_stmt(p, "workload.read")))
    labels = _section_labels(db, secs)
    tz_name = institution_timezone(db, p.institution_id)
    now = utcnow()
    weekly = _weekly_estimated_hours(db, secs, tz_name, weeks=8)
    peaks = sorted(weekly, key=lambda w: (-w["total_hours"], -w["major_count"]))[:3]
    upcoming = db.execute(
        select(
            Assessment.id,
            Assessment.title,
            Assessment.kind,
            Assessment.due_at,
            Assessment.weight,
            Assessment.section_id,
        )
        .where(
            Assessment.section_id.in_(secs),
            Assessment.state == "published",
            Assessment.canceled_at.is_(None),
            Assessment.due_at >= now,
            Assessment.due_at < now + timedelta(days=30),
        )
        .order_by(Assessment.due_at)
    ).all()
    aids = [r[0] for r in db.execute(select(Assessment.id).where(Assessment.section_id.in_(secs)))]
    clashes = db.execute(
        select(
            ClashRecord.detected_at,
            ClashRecord.affected_students,
            ClashRecord.assessment_a_id,
            ClashRecord.assessment_b_id,
        ).where(ClashRecord.assessment_a_id.in_(aids), ClashRecord.detected_at >= now - timedelta(days=14))
    ).all()
    uniq: dict[tuple[uuid.UUID, uuid.UUID], int] = {}
    for _at, n, a, b in clashes:
        uniq[(a, b)] = max(uniq.get((a, b), 0), n)
    titles = _pairs(
        db.execute(select(Assessment.id, Assessment.title).where(Assessment.id.in_({x for k in uniq for x in k}))).all()
    )
    # Course comparison.
    per_course: dict[str, dict[str, Any]] = {}
    stats = _submission_stats(db, aids)
    for aid, sec, est, state in db.execute(
        select(
            Assessment.id,
            Assessment.section_id,
            Assessment.estimated_effort_hours,
            Assessment.state,
        ).where(Assessment.section_id.in_(secs), Assessment.canceled_at.is_(None))
    ):
        lab = labels[sec]
        d = per_course.setdefault(
            lab["course_code"],
            {
                "course_code": lab["course_code"],
                "course_title": lab["course_title"],
                "assessments": 0,
                "estimated_hours": 0.0,
                "submitted": 0,
                "late": 0,
            },
        )
        if state != "published":
            continue
        d["assessments"] += 1
        d["estimated_hours"] = round(d["estimated_hours"] + est, 1)
        d["submitted"] += stats[aid]["submitted"]
        d["late"] += stats[aid]["late"]
    for d in per_course.values():
        d["late_rate"] = round(d["late"] / d["submitted"], 3) if d["submitted"] else None
    # Instructor workload.
    inst_rows = db.execute(
        select(User.id, User.full_name, InstructorAssignment.section_id)
        .join(InstructorAssignment, InstructorAssignment.instructor_id == User.id)
        .where(InstructorAssignment.section_id.in_(secs))
    ).all()
    by_inst: dict[uuid.UUID, dict[str, Any]] = {}
    for uid, name, sec in inst_rows:
        d = by_inst.setdefault(uid, {"instructor_id": uid, "name": name, "sections": []})
        d["sections"].append(sec)
    inst_out = []
    for d in by_inst.values():
        s_ = d.pop("sections")
        pend, _ = _pending_grading(db, s_, limit=0)
        upcoming_n = db.scalar(
            select(func.count()).where(
                Assessment.section_id.in_(s_),
                Assessment.state == "published",
                Assessment.due_at >= now,
                Assessment.due_at < now + timedelta(days=14),
            )
        )
        inst_out.append(
            {
                **d,
                "sections": len(s_),
                "students": len(_students_in(db, s_)),
                "pending_grading": pend,
                "assessments_next_14d": upcoming_n or 0,
            }
        )
    swaps = db.execute(
        select(DeadlineChangeRequest, Assessment.title, User.full_name)
        .join(Assessment, Assessment.id == DeadlineChangeRequest.assessment_id)
        .join(User, User.id == DeadlineChangeRequest.requested_by)
        .where(Assessment.section_id.in_(secs), DeadlineChangeRequest.status == "open")
        .order_by(DeadlineChangeRequest.created_at)
    ).all()
    pending_coord = (
        db.scalar(
            select(func.count())
            .select_from(ExtensionRequest)
            .join(Assessment, Assessment.id == ExtensionRequest.assessment_id)
            .where(Assessment.section_id.in_(secs), ExtensionRequest.status == "pending_coordinator")
        )
        or 0
    )
    return {
        "term": _term(db, p),
        "kpis": {
            "courses": len(per_course),
            "students": len(_students_in(db, secs)),
            "conflicts_14d": len(uniq),
            "open_swap_requests": len(swaps),
            "extensions_awaiting_you": pending_coord,
            "peak_week_hours": peaks[0]["total_hours"] if peaks else 0,
        },
        "cross_course_workload": weekly,
        "peak_weeks": peaks,
        "calendar": [
            {
                "assessment_id": i,
                "title": t,
                "kind": k,
                "due_at": d,
                "weight": float(w),
                "course_code": labels[s]["course_code"],
            }
            for i, t, k, d, w, s in upcoming
        ],
        "conflicts": [
            {"a": titles.get(a), "b": titles.get(b), "affected_students": n}
            for (a, b), n in sorted(uniq.items(), key=lambda kv: -kv[1])
        ][:10],
        "course_comparison": sorted(per_course.values(), key=lambda d: d["course_code"]),
        "instructor_workload": sorted(inst_out, key=lambda d: -d["pending_grading"]),
        "swap_requests": [
            {
                "id": r.id,
                "assessment": t,
                "requested_by": n,
                "proposed_due_at": r.proposed_due_at,
                "reason": r.reason,
                "created_at": r.created_at,
            }
            for r, t, n in swaps
        ],
    }


def _per_student_weekly_hours(db: Session, section_ids: list[uuid.UUID], tz_name: str, weeks: int = 6) -> float | None:
    """Average instructor-estimated hours per enrolled student per week:
    sum over assessments of (hours x students enrolled in its section),
    divided by distinct students and by weeks."""
    tz = zone(tz_name)
    start = datetime.combine(week_start(utcnow().astimezone(tz).date()), datetime.min.time(), tzinfo=tz)
    end = start + timedelta(weeks=weeks)
    enrolled = Counter(
        sid
        for (sid,) in db.execute(
            select(Enrollment.section_id).where(Enrollment.section_id.in_(section_ids), Enrollment.status == "active")
        )
    )
    students = len(_students_in(db, section_ids))
    if not students:
        return None
    total = 0.0
    for sec, hrs in db.execute(
        select(Assessment.section_id, Assessment.estimated_effort_hours).where(
            Assessment.section_id.in_(section_ids),
            Assessment.state == "published",
            Assessment.canceled_at.is_(None),
            Assessment.due_at >= start,
            Assessment.due_at < end,
        )
    ):
        total += hrs * enrolled.get(sec, 0)
    return round(total / students / weeks, 2)


# ------------------------------------------------------------ department head


# Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
def department_head(db: Session, p: Principal) -> dict[str, Any]:
    depts = p.scopes("analytics.read").get("department", set())
    if not depts:
        raise PermissionDenied()

    secs = list(db.scalars(section_ids_stmt(p, "analytics.read")))
    labels = _section_labels(db, secs)
    min_n = _min_n(db, p)
    tz_name = institution_timezone(db, p.institution_id)
    students = _students_in(db, secs)
    today = utcnow().astimezone(zone(tz_name)).date()
    f = Filters(date_from=today - timedelta(days=56), date_to=today + timedelta(days=1))
    rows = due_items(db, p, f)
    summary = summarize(rows, min_n)

    scores = latest_scores(db, list(students))
    course_students: dict[str, set[uuid.UUID]] = defaultdict(set)
    for sid, stu in db.execute(
        select(Enrollment.section_id, Enrollment.student_id).where(
            Enrollment.section_id.in_(secs), Enrollment.status == "active"
        )
    ):
        course_students[labels[sid]["course_code"]].add(stu)
    per: dict[str, dict[str, Any]] = {}
    for r in rows:
        d = per.setdefault(r["course_code"], {"due": 0, "missing": 0, "late": 0, "pcts": []})
        d["due"] += 1
        d["missing"] += r["status"] == "missing"
        d["late"] += r["status"] == "late"
        if r["adjusted_score"] is not None and r["max_marks"]:
            d["pcts"].append(100 * r["adjusted_score"] / r["max_marks"])
    courses = []
    register = []
    weekly = _weekly_estimated_hours(db, secs, tz_name, weeks=6)
    overloaded_weeks = sum(1 for w in weekly if w["major_count"] >= 3)
    for code, stu in sorted(course_students.items()):
        d = per.get(code, {"due": 0, "missing": 0, "late": 0, "pcts": []})
        n = len(stu)
        dist = Counter(scores[s].level for s in stu if s in scores)
        small = n < min_n
        row = {
            "course_code": code,
            "students": n,
            "suppressed": small,
            "completion_rate": None if small or not d["due"] else round(1 - d["missing"] / d["due"], 3),
            "late_rate": None if small or not d["due"] else round(d["late"] / d["due"], 3),
            "average_percent": None if small or len(d["pcts"]) < min_n else round(statistics.mean(d["pcts"]), 1),
            "risk": None
            if small
            else {"low": dist.get("low", 0), "medium": dist.get("medium", 0), "high": dist.get("high", 0)},
        }
        courses.append(row)
        if not small:
            high_share = dist.get("high", 0) / n if n else 0
            miss = d["missing"] / d["due"] if d["due"] else 0
            sev = (
                "critical"
                if high_share >= 0.2 or miss >= 0.2
                else "warning"
                if high_share >= 0.1 or miss >= 0.1
                else None
            )
            if sev:
                register.append(
                    {
                        "course_code": code,
                        "severity": sev,
                        "issue": f"{round(high_share * 100)}% high-risk students; "
                        f"{round(miss * 100)}% missed submissions",
                        "high_risk_share": round(high_share, 3),
                        "missing_rate": round(miss, 3),
                    }
                )
    score = _per_student_weekly_hours(db, secs, tz_name, weeks=6) if students else None
    risk_total = Counter(s.level for s in scores.values())
    dept_names = [d.name for d in db.scalars(select(Department).where(Department.id.in_(depts)))]
    return {
        "term": _term(db, p),
        "departments": dept_names,
        "kpis": {
            "courses": len(course_students),
            "students": len(students),
            "workload_score": score,
            "at_risk_students": risk_total.get("high", 0) if len(students) >= min_n else None,
            "on_time_rate": summary["rates"]["on_time_rate"]["value"],
            "missing_rate": summary["rates"]["missing_rate"]["value"],
            "risk_register_items": len(register),
        },
        "workload_score_definition": (
            "Average instructor-estimated hours of work due per enrolled student per week over the next 6 weeks."
        ),
        "risk_distribution": _suppress(
            {"low": risk_total.get("low", 0), "medium": risk_total.get("medium", 0), "high": risk_total.get("high", 0)},
            len(students),
            min_n,
        ),
        "courses": courses,
        "weekly_workload": weekly,
        "completion": summary,
        "risk_register": sorted(register, key=lambda r: (r["severity"] != "critical", -r["high_risk_share"])),
        "stacked_weeks": overloaded_weeks,
    }


# --------------------------------------------------------------------- advisor


# Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
def advisor(db: Session, p: Principal) -> dict[str, Any]:
    if not p.has("student.read_assigned"):
        raise PermissionDenied()
    from app.controllers.permissions import advisor_level

    ids = assigned_student_ids(db, p.id)
    scores = latest_scores(db, ids)
    users = {u.id: u for u in db.scalars(select(User).where(User.id.in_(ids)))} if ids else {}
    rows: list[dict[str, Any]] = []
    for sid in ids:
        u = users.get(sid)
        if u is None:
            continue
        sc = scores.get(sid)
        missed = len(missed_assessments(db, u, days=28))
        rows.append(
            {
                "student_id": sid,
                "name": u.full_name,
                "visibility": advisor_level(db, p, sid),
                "level": sc.level if sc else None,
                "probability_high": sc.probability_high if sc else None,
                "method": sc.method if sc else None,
                "reasons": sc.reasons if sc else [],
                "reason_summary": " · ".join(ml_mod.plain_risk_reasons(sc.reasons)) if sc else "",
                "computed_at": sc.computed_at if sc else None,
                "missed_28d": missed,
            }
        )
    order: dict[Any, int] = {"high": 0, "medium": 1, "low": 2, None: 3}
    rows.sort(key=lambda r: (order[r["level"]], -r["missed_28d"]))
    recent = my_recent(db, p, limit=10)
    today = utcnow().date()
    follow = [
        intervention_out(db, iv)
        for iv in recent
        if iv.follow_up_on and iv.follow_up_on <= today + timedelta(days=7) and iv.outcome == "pending"
    ]
    dist = Counter(r["level"] for r in rows)
    return {
        "kpis": {
            "assigned_students": len(rows),
            "high_risk": dist.get("high", 0),
            "medium_risk": dist.get("medium", 0),
            "missed_28d": sum(r["missed_28d"] for r in rows),
            "follow_ups_due": len(follow),
        },
        "risk_distribution": {
            "low": dist.get("low", 0),
            "medium": dist.get("medium", 0),
            "high": dist.get("high", 0),
            "unscored": dist.get(None, 0),
        },
        "students": rows,
        "high_risk": [r for r in rows if r["level"] == "high"],
        "interventions": [intervention_out(db, iv) for iv in recent],
        "follow_ups": follow,
        "note": "Risk levels support conversations; they don't decide grades, discipline or eligibility.",
    }


# -------------------------------------------------------------------- guardian


# Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
def guardian(db: Session, p: Principal) -> dict[str, Any]:
    if not p.has("guardian.read_linked"):
        raise PermissionDenied()

    out = []
    for link in db.scalars(active_guardian_links(p.id)):
        fields = guardian_fields(db, p, link.student_id)
        if fields is None:
            continue
        s = db.get(User, link.student_id)
        if s is None:
            continue
        wd = dashboard(db, s)
        item: dict[str, Any] = {"student_id": s.id, "name": s.full_name, "fields": sorted(fields)}
        if "deadlines" in fields:
            item["upcoming"] = [
                {"title": i["title"], "course_code": i["course_code"], "due_at": i["due_at"]} for i in wd["next_7_days"]
            ]
        if "workload_level" in fields:
            item["workload_level"] = wd["week"]["level"]
        if "submission_status" in fields:
            item["assignment_status"] = {
                "submitted": wd["progress"]["submitted"],
                "due": wd["progress"]["due"],
                "overdue": len(wd["overdue"]),
            }
            secs = list(
                db.scalars(
                    select(Enrollment.section_id).where(Enrollment.student_id == s.id, Enrollment.status == "active")
                )
            )
            labels = _section_labels(db, secs)
            prog = []
            for sec in secs:
                aid_rows = db.execute(
                    select(Assessment.id, Assessment.due_at).where(
                        Assessment.section_id == sec, Assessment.state == "published", Assessment.canceled_at.is_(None)
                    )
                ).all()
                done = (
                    db.scalar(
                        select(func.count()).where(
                            Submission.student_id == s.id, Submission.assessment_id.in_([a for a, _ in aid_rows])
                        )
                    )
                    or 0
                )
                prog.append(
                    {
                        "course_code": labels[sec]["course_code"],
                        "course_title": labels[sec]["course_title"],
                        "assessments": len(aid_rows),
                        "submitted": done,
                    }
                )
            item["course_progress"] = prog
        if "grades" in fields:
            g = db.execute(
                select(Assessment.title, Grade.adjusted_score, Assessment.max_marks)
                .join(Submission, Submission.id == Grade.submission_id)
                .join(Assessment, Assessment.id == Submission.assessment_id)
                .where(Submission.student_id == s.id)
                .order_by(Grade.graded_at.desc())
                .limit(10)
            ).all()
            item["grades"] = [{"title": t, "percent": round(100 * sc / mx, 1) if mx else None} for t, sc, mx in g]
        out.append(item)
    notes = db.scalars(
        select(Notification).where(Notification.user_id == p.id).order_by(Notification.created_at.desc()).limit(8)
    )
    return {
        "students": out,
        "notifications": [
            {"id": n.id, "title": n.title, "created_at": n.created_at, "read": n.read_at is not None} for n in notes
        ],
        "privacy_note": "You see only what the student and the institution have authorized. Study logs and risk "
        "information are never shared with guardians.",
    }


# ------------------------------------------------------------------- registrar


# Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
def registrar(db: Session, p: Principal) -> dict[str, Any]:
    if not p.has("exam.read"):
        raise PermissionDenied()

    t = current_term(db, p.institution_id)
    ov = exams_overview(db, p, t) if t else None
    now = utcnow()
    terms = db.scalars(select(Term).where(Term.institution_id == p.institution_id).order_by(Term.start_date.desc()))
    holidays = db.scalars(
        select(Holiday)
        .where(Holiday.institution_id == p.institution_id, Holiday.day >= now.date())
        .order_by(Holiday.day)
        .limit(10)
    )
    upcoming = [e for e in (ov["exams"] if ov else []) if e["starts_at"] and e["starts_at"] >= now][:10]
    return {
        "term": _term(db, p),
        "kpis": {
            "exams": len(ov["exams"]) if ov else 0,
            "scheduled": ov["scheduled"] if ov else 0,
            "unscheduled": ov["unscheduled"] if ov else 0,
            "overlap_clashes": ov["overlap_clashes"] if ov else 0,
            "same_day_clashes": ov["same_day_clashes"] if ov else 0,
            "timetable_published": bool(ov and ov["published_at"]),
        },
        "exam_overview": ov,
        "upcoming_exams": upcoming,
        "terms": [
            {
                "id": x.id,
                "code": x.code,
                "name": x.name,
                "start_date": x.start_date,
                "end_date": x.end_date,
                "status": x.status,
                "timetable_published_at": x.timetable_published_at,
            }
            for x in terms
        ],
        "holidays": [{"id": h.id, "day": h.day, "name": h.name} for h in holidays],
    }


# ----------------------------------------------------------------------- admin


# Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
def admin(db: Session, p: Principal) -> dict[str, Any]:
    if not (p.has("config.manage") or p.has("user.manage")):
        raise PermissionDenied()

    now = utcnow()
    day = now - timedelta(days=1)
    inst = p.institution_id
    users_by_status = _pairs(
        db.execute(select(User.status, func.count()).where(User.institution_id == inst).group_by(User.status)).all()
    )
    by_role = _pairs(db.execute(users_per_role(inst)).all())
    sessions = (
        db.scalar(
            select(func.count())
            .select_from(AuthSession)
            .join(User, User.id == AuthSession.user_id)
            .where(User.institution_id == inst, AuthSession.revoked_at.is_(None), AuthSession.expires_at > now)
        )
        or 0
    )
    failed_logins = (
        db.scalar(
            select(func.count()).where(
                AuditEvent.action == "auth.login_failed",
                AuditEvent.at >= day,
                or_(AuditEvent.institution_id == inst, AuditEvent.institution_id.is_(None)),
            )
        )
        or 0
    )
    jobs = _pairs(
        db.execute(select(JobRun.status, func.count()).where(JobRun.started_at >= day).group_by(JobRun.status)).all()
    )
    deliveries = _pairs(
        db.execute(
            select(NotificationDelivery.status, func.count())
            .where(NotificationDelivery.created_at >= day)
            .group_by(NotificationDelivery.status)
        ).all()
    )
    security = db.scalars(
        select(AuditEvent)
        .where(
            AuditEvent.category.in_(("security", "access", "config")),
            or_(AuditEvent.institution_id == inst, AuditEvent.institution_id.is_(None)),
        )
        .order_by(AuditEvent.at.desc())
        .limit(10)
    )
    counts = {
        "departments": db.scalar(select(func.count()).where(Department.institution_id == inst)) or 0,
        "courses": db.scalar(select(func.count()).where(Course.institution_id == inst)) or 0,
        "sections": db.scalar(
            select(func.count())
            .select_from(Section)
            .join(Course, Course.id == Section.course_id)
            .where(Course.institution_id == inst)
        )
        or 0,
    }
    ml = monitoring(db) if p.has("ml.read") else []
    return {
        "kpis": {
            "users": sum(users_by_status.values()),
            "active_users": users_by_status.get("active", 0),
            "active_sessions": sessions,
            "failed_logins_24h": failed_logins,
            "failed_jobs_24h": jobs.get("failed", 0),
            "failed_deliveries_24h": deliveries.get("failed", 0),
            **counts,
        },
        "users_by_role": by_role,
        "users_by_status": users_by_status,
        "jobs_24h": jobs,
        "deliveries_24h": deliveries,
        "workload_thresholds": get_setting(db, inst, "workload.thresholds"),
        "ml_models": [
            {
                "task": m["task"],
                "active_version": m["active"]["version"] if m["active"] else None,
                "algorithm": m["active"]["algorithm"] if m["active"] else None,
                "data_label": m["active"]["data_label"] if m["active"] else None,
                "drift": (m["drift"] or {}).get("status"),
                "predictions_7d": m["predictions_7d"],
                "fallback_share_7d": m["fallback_share_7d"],
                "candidates": m["candidates"],
            }
            for m in ml
        ],
        "recent_security_events": [
            {"at": e.at, "action": e.action, "category": e.category, "summary": e.summary} for e in security
        ],
    }


# --------------------------------------------------------------------- support


# Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
def support(db: Session, p: Principal) -> dict[str, Any]:
    if not p.has("support.read"):
        raise PermissionDenied()
    from app.models.models import SupportTicket

    st = stats(db, p)
    tickets = db.scalars(
        select(SupportTicket)
        .where(
            SupportTicket.institution_id == p.institution_id,
            SupportTicket.status.in_(("open", "in_progress", "waiting")),
        )
        .order_by(SupportTicket.updated_at.desc())
        .limit(10)
    )
    disputes = (
        db.scalar(
            select(func.count())
            .select_from(ExtensionRequest)
            .join(User, User.id == ExtensionRequest.student_id)
            .where(User.institution_id == p.institution_id, ExtensionRequest.disputed.is_(True))
        )
        or 0
    )
    audit_rows = db.scalars(
        select(AuditEvent)
        .where(
            AuditEvent.category.in_(("security", "access", "academic")),
            or_(AuditEvent.institution_id == p.institution_id, AuditEvent.institution_id.is_(None)),
        )
        .order_by(AuditEvent.at.desc())
        .limit(10)
    )
    return {
        "kpis": {**{k: v for k, v in st.items() if k != "by_category"}, "extension_disputes": disputes},
        "by_category": st["by_category"],
        "open_tickets": [
            {
                "id": t.id,
                "subject": t.subject,
                "status": t.status,
                "priority": t.priority,
                "category": t.category,
                "updated_at": t.updated_at,
                "assignee_id": t.assignee_id,
            }
            for t in tickets
        ],
        "recent_audit": [{"at": e.at, "action": e.action, "summary": e.summary} for e in audit_rows],
    }


BUILDERS = {
    "student": student,
    "instructor": instructor,
    "teaching_assistant": ta,
    "coordinator": coordinator,
    "department_head": department_head,
    "advisor": advisor,
    "parent": guardian,
    "registrar": registrar,
    "admin": admin,
    "support": support,
}


def available(p: Principal) -> list[str]:
    """Dashboards this principal may open, by the role keys they hold."""
    keys = {g.role_key for g in p.grants}
    if "superadmin" in keys:  # super administrators get the administrator views
        keys.add("admin")
    return [k for k in BUILDERS if k in keys]


def stats(db: Session, p: Principal) -> dict[str, Any]:
    if not is_agent(p):
        raise PermissionDenied()
    base = select(SupportTicket).where(SupportTicket.institution_id == p.institution_id)
    rows = list(db.scalars(base))
    since = utcnow() - timedelta(days=7)
    by_cat: dict[str, int] = {}
    for t in rows:
        if t.status in OPEN:
            by_cat[t.category] = by_cat.get(t.category, 0) + 1
    durations = [
        (t.resolved_at - t.created_at).total_seconds() / 3600
        for t in rows
        if t.resolved_at is not None and t.resolved_at >= utcnow() - timedelta(days=30)
    ]
    return {
        "open": sum(1 for t in rows if t.status == "open"),
        "in_progress": sum(1 for t in rows if t.status == "in_progress"),
        "waiting": sum(1 for t in rows if t.status == "waiting"),
        "resolved_7d": sum(1 for t in rows if t.resolved_at is not None and t.resolved_at >= since),
        "unassigned": sum(1 for t in rows if t.status in OPEN and t.assignee_id is None),
        "by_category": by_cat,
        "median_resolution_hours": round(statistics.median(durations), 1) if durations else None,
    }


def ui_recent_activity(db: Session, p: Principal) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for sub, a, code in db.execute(
        join_section_course(
            select(Submission, Assessment, Course.code).join(Assessment, Assessment.id == Submission.assessment_id)
        )
        .where(Submission.student_id == p.id)
        .order_by(Submission.submitted_at.desc())
        .limit(10)
    ).all():
        items.append(
            {
                "id": f"s-{sub.id}",
                "type": "submission",
                "title": f"Submitted {a.title}",
                "course": code,
                "at": _iso(sub.submitted_at),
            }
        )
        if sub.grade is not None:
            items.append(
                {
                    "id": f"g-{sub.id}",
                    "type": "grade",
                    "title": f"Graded: {a.title}",
                    "course": code,
                    "at": _iso(sub.grade.graded_at),
                }
            )
    now = utcnow()
    for x in visible_announcements(db, p)[:5]:
        o = _announcement_out(db, x, now)
        items.append(
            {
                "id": f"n-{x.id}",
                "type": "announcement",
                "title": x.title,
                "course": o["courseCode"] or "",
                "at": o["at"],
            }
        )
    items.sort(key=lambda i: i["at"] or "", reverse=True)
    return items[:12]


# ------------------------------------------------------------------- admin overview


# Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
def ui_admin_overview(db: Session, p: Principal) -> dict[str, Any]:
    p.require("user.manage")
    tz = zone(p.user.timezone)
    today = utcnow().astimezone(tz).date()
    growth = []
    for y, m, _start, end in _last_six_months(today, tz):
        n = db.scalar(select(func.count()).where(User.institution_id == p.institution_id, User.created_at < end)) or 0
        growth.append({"month": f"{datetime(y, m, 1):%b}", "users": n})
    colors = [
        "#6366f1",
        "#0ea5e9",
        "#10b981",
        "#f59e0b",
        "#ef4444",
        "#8b5cf6",
        "#14b8a6",
        "#ec4899",
        "#64748b",
        "#84cc16",
        "#a855f7",
    ]
    dist = db.execute(users_per_role(p.institution_id)).all()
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
    return {
        "userGrowth": growth,
        "roleDistribution": [
            {"name": ROLE_LABELS.get(k, k), "value": n, "color": colors[i % len(colors)]}
            for i, (k, n) in enumerate(sorted(dist))
        ],
        "activeNow": active,
        "totalUsers": growth[-1]["users"] if growth else 0,
        "openTickets": db.scalar(
            select(func.count()).where(
                SupportTicket.institution_id == p.institution_id,
                SupportTicket.status.in_(("open", "in_progress", "waiting")),
            )
        )
        or 0,
        "jobs": [{"job": j, "lastFinishedAt": _iso(t)} for j, t in jobs],
        "notificationTemplates": [
            {"kind": t["kind"], "title": t["title"], "body": t["body"]}
            for t in (_template_out(k, template_overrides(db, p.institution_id)) for k in TEMPLATES["en"])
        ],
    }


# ==================================================================================================
# F27 / FR-27 — Exam Timetable   [extra feature, outside F1–F25]
# ==================================================================================================


# Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]
# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
# Exam scheduling business logic (registrar).
#
# Exam clash rule (documented in-product):
#     Two scheduled sessions clash when at least one actively enrolled student
#     sits both. Severity `overlap`: their time ranges intersect (a student
#     cannot attend both - must be resolved before publication unless the
#     registrar explicitly confirms). Severity `same_day`: same local calendar
#     day in the institution time zone (a warning).
def _exam_rows(db: Session, term: Term) -> list[dict[str, Any]]:
    rows = db.execute(
        join_section_course(select(Assessment, Course.code, Section.code, ExamSession))
        .outerjoin(ExamSession, ExamSession.assessment_id == Assessment.id)
        .where(
            Course.term_id == term.id,
            Assessment.kind == "exam",
            Assessment.canceled_at.is_(None),
            Assessment.state != "canceled",
        )
        .order_by(Assessment.due_at)
    ).all()
    section_ids = {a.section_id for a, *_ in rows}
    members: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    if section_ids:
        for sid, stu in db.execute(
            select(Enrollment.section_id, Enrollment.student_id).where(
                Enrollment.section_id.in_(section_ids), Enrollment.status == "active"
            )
        ):
            members[sid].add(stu)
    out = []
    for a, ccode, scode, sess in rows:
        out.append(
            {
                "assessment": a,
                "course_code": ccode,
                "section_code": scode,
                "session": sess,
                "students": members[a.section_id],
            }
        )
    return out


# Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]
def exams_find_clashes(rows: list[dict[str, Any]], tz_name: str) -> list[dict[str, Any]]:
    tz = zone(tz_name)
    sched = [r for r in rows if r["session"] is not None]
    out = []
    for i in range(len(sched)):
        for j in range(i + 1, len(sched)):
            a, b = sched[i], sched[j]
            shared = a["students"] & b["students"]
            if not shared:
                continue
            sa, sb = a["session"], b["session"]
            ea = sa.starts_at + timedelta(minutes=sa.duration_minutes)
            eb = sb.starts_at + timedelta(minutes=sb.duration_minutes)
            if sa.starts_at < eb and sb.starts_at < ea:
                sev = "overlap"
            elif sa.starts_at.astimezone(tz).date() == sb.starts_at.astimezone(tz).date():
                sev = "same_day"
            else:
                continue
            out.append(
                {
                    "severity": sev,
                    "a_assessment_id": a["assessment"].id,
                    "a_title": a["assessment"].title,
                    "a_course": a["course_code"],
                    "b_assessment_id": b["assessment"].id,
                    "b_title": b["assessment"].title,
                    "b_course": b["course_code"],
                    "shared_students": len(shared),
                    "a_starts_at": sa.starts_at,
                    "b_starts_at": sb.starts_at,
                }
            )
    out.sort(key=lambda c: (c["severity"] != "overlap", -c["shared_students"]))
    return out


# Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]
def exams_overview(db: Session, p: Principal, term: Term) -> dict[str, Any]:
    if not p.has("exam.read"):
        raise PermissionDenied()
    tz_name = _exams_tz(db, term.institution_id)
    rows = _exam_rows(db, term)
    clashes = exams_find_clashes(rows, tz_name)
    per: dict[uuid.UUID, int] = defaultdict(int)
    for c in clashes:
        per[c["a_assessment_id"]] += 1
        per[c["b_assessment_id"]] += 1
    exams = []
    for r in rows:
        a, s = r["assessment"], r["session"]
        exams.append(
            {
                "assessment_id": a.id,
                "title": a.title,
                "course_code": r["course_code"],
                "section_code": r["section_code"],
                "students": len(r["students"]),
                "due_at": a.due_at,
                "session_id": s.id if s else None,
                "starts_at": s.starts_at if s else None,
                "ends_at": s.starts_at + timedelta(minutes=s.duration_minutes) if s else None,
                "room": s.room if s else None,
                "clash_count": per.get(a.id, 0),
            }
        )
    return {
        "term_id": term.id,
        "term_name": term.name,
        "timezone": tz_name,
        "published_at": term.timetable_published_at,
        "exams": exams,
        "scheduled": sum(1 for e in exams if e["session_id"]),
        "unscheduled": sum(1 for e in exams if not e["session_id"]),
        "clashes": clashes,
        "overlap_clashes": sum(1 for c in clashes if c["severity"] == "overlap"),
        "same_day_clashes": sum(1 for c in clashes if c["severity"] == "same_day"),
    }


def _exam_assessment(db: Session, p: Principal, assessment_id: uuid.UUID) -> tuple[Assessment, Term]:
    a = db.get(Assessment, assessment_id)
    if a is None or a.institution_id != p.institution_id:
        raise NotFound()
    if a.kind != "exam":
        raise ValidationFailed("Only exam-type assessments can be scheduled as exam sessions.", code="NOT_AN_EXAM")
    term = db.scalar(
        select(Term)
        .join(Course, Course.term_id == Term.id)
        .join(Section, Section.course_id == Course.id)
        .where(Section.id == a.section_id)
    )
    assert term is not None
    if term.status == "archived":
        raise AppError("This term is archived and read-only.", code="TERM_ARCHIVED", status_code=409)
    return a, term


def schedule(
    db: Session, p: Principal, assessment_id: uuid.UUID, starts_at: datetime, duration: int, room: str
) -> ExamSession:
    p.require("exam.manage")
    a, term = _exam_assessment(db, p, assessment_id)
    tz = zone(_exams_tz(db, term.institution_id))
    local = starts_at.astimezone(tz).date()
    if not (term.start_date <= local <= term.end_date):
        raise ValidationFailed("The exam must be inside the term dates.", code="OUTSIDE_TERM")
    sess = db.scalar(select(ExamSession).where(ExamSession.assessment_id == a.id).with_for_update())
    before = sess.starts_at.isoformat() if sess else None
    if sess is None:
        sess = ExamSession(assessment_id=a.id, term_id=term.id)
        db.add(sess)
    sess.starts_at, sess.duration_minutes, sess.room, sess.scheduled_by = starts_at, duration, room.strip(), p.id
    db.flush()
    record(
        db,
        "academic.exam_scheduled",
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="assessment",
        target_id=a.id,
        ip=p.ip,
        summary=f"Exam session scheduled for '{a.title}'",
        meta={"before": before, "after": starts_at.isoformat(), "room": room},
    )
    return sess


def unschedule(db: Session, p: Principal, assessment_id: uuid.UUID) -> None:
    p.require("exam.manage")
    a, _ = _exam_assessment(db, p, assessment_id)
    sess = db.scalar(select(ExamSession).where(ExamSession.assessment_id == a.id))
    if sess is None:
        raise NotFound()
    db.delete(sess)
    record(
        db,
        "academic.exam_unscheduled",
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="assessment",
        target_id=a.id,
        ip=p.ip,
        summary=f"Exam session removed for '{a.title}'",
    )


# Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]
def exams_publish(db: Session, p: Principal, term: Term, confirm_clashes: bool) -> tuple[datetime, int]:
    p.require("exam.manage")
    db.refresh(term, with_for_update=True)
    data = exams_overview(db, p, term)
    if data["scheduled"] == 0:
        raise ValidationFailed("Schedule at least one exam before publishing.", code="NOTHING_TO_PUBLISH")
    if data["overlap_clashes"] and not confirm_clashes:
        raise AppError(
            f"{data['overlap_clashes']} exam clashes overlap in time for shared students. Resolve them or confirm.",
            code="EXAM_CLASHES",
            status_code=409,
            details={"overlap_clashes": data["overlap_clashes"]},
        )
    now = utcnow()
    term.timetable_published_at, term.timetable_published_by = now, p.id
    rows = _exam_rows(db, term)
    students = set().union(*(r["students"] for r in rows if r["session"] is not None))
    for sid in students:
        u = db.get(User, sid)
        if u is not None:
            notify(
                db,
                u,
                "exam_timetable_published",
                {"term": term.name},
                data={"term_id": str(term.id)},
                idempotency_key=f"exam-tt:{term.id}:{now.isoformat()}:{sid}",
            )
    record(
        db,
        "academic.exam_timetable_published",
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="term",
        target_id=term.id,
        ip=p.ip,
        summary=f"Exam timetable published for {term.code}",
        meta={"overlap_clashes": data["overlap_clashes"], "students": len(students)},
    )
    return now, len(students)


def student_exam_sessions(db: Session, student_id: uuid.UUID) -> list[dict[str, Any]]:
    """Published exam sessions for a student's active sections."""
    rows = db.execute(
        join_section_course(
            select(ExamSession, Assessment.title, Course.code).join(
                Assessment, Assessment.id == ExamSession.assessment_id
            )
        )
        .join(Term, Term.id == ExamSession.term_id)
        .join(Enrollment, (Enrollment.section_id == Section.id) & (Enrollment.status == "active"))
        .where(Enrollment.student_id == student_id, Term.timetable_published_at.is_not(None))
        .order_by(ExamSession.starts_at)
    ).all()
    return [
        {
            "assessment_id": s.assessment_id,
            "title": t,
            "course_code": c,
            "starts_at": s.starts_at,
            "ends_at": s.starts_at + timedelta(minutes=s.duration_minutes),
            "room": s.room,
        }
        for s, t, c in rows
    ]


# ---- model 9: exam slot conflict (registrar)


# Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]
def _exam_calendar(db: Session, institution_id: uuid.UUID, tz: ZoneInfo, lo: date, hi: date) -> list[dict[str, Any]]:
    """Exams (scheduled session time, else due date) between lo and hi with their students."""
    from app.models.models import ExamSession

    rows = db.execute(
        join_section_course(
            select(Assessment, ExamSession.starts_at).outerjoin(ExamSession, ExamSession.assessment_id == Assessment.id)
        ).where(
            Course.institution_id == institution_id,
            Assessment.kind == "exam",
            Assessment.state != "canceled",
            Assessment.canceled_at.is_(None),
        )
    ).all()
    out = []
    for a, starts in rows:
        d = (starts or a.due_at).astimezone(tz).date()
        if lo <= d <= hi:
            out.append({"a": a, "day": d, "students": _students_in(db, [a.section_id])})
    return out


# Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]
def exam_slot_features(
    exam: dict[str, Any], day: date, calendar: list[dict[str, Any]], term_end: date | None, hours: float
) -> dict[str, Any]:
    st = exam["students"]
    n = len(st) or 1
    others = [e for e in calendar if e["a"].id != exam["a"].id and e["students"] & st]
    same = set().union(*[e["students"] & st for e in others if e["day"] == day]) if others else set()
    adj = set().union(*[e["students"] & st for e in others if abs((e["day"] - day).days) == 1]) if others else set()
    ws = workload_math.week_start(day)
    week_count = sum(len(e["students"] & st) for e in others if workload_math.week_start(e["day"]) == ws)
    return {
        "same_day_overlap": len(same) / n,
        "adjacent_day_overlap": len(adj) / n,
        "week_exams": 1 + week_count / n,
        "week_hours": hours,
        "days_to_term_end": float((term_end - day).days) if term_end else float("nan"),
        "weekday": ml_mod.WEEKDAYS[day.weekday()],
    }


# Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]
def exam_slot_rule(f: dict[str, Any]) -> float:
    return float(ml_mod.exam_slot_rule(pd.DataFrame([f]))[0])


# ------------------------------------------------------------------- examinations


# Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]
def ui_exams(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require("exam.read")
    term = _current_term_or_404(db, p)
    tzname = _exams_tz(db, p.institution_id)
    tz = zone(tzname)
    rows = _exam_rows(db, term)
    clash_with: dict[uuid.UUID, str] = {}
    for c in exams_find_clashes(rows, tzname):
        clash_with.setdefault(c["a_assessment_id"], c["b_course"])
        clash_with.setdefault(c["b_assessment_id"], c["a_course"])
    out = []
    for r in rows:
        a, s = r["assessment"], r["session"]
        sec = db.get(Section, a.section_id)
        start = (s.starts_at if s else a.due_at).astimezone(tz)
        names = [
            u.full_name
            for u in db.scalars(
                select(User).where(User.id.in_([uuid.UUID(i) for i in (s.invigilator_ids if s else [])]))
            )
        ]
        if s is None:
            status = "draft"
        elif a.id in clash_with:
            status = "clash"
        else:
            status = "published" if term.timetable_published_at else "scheduled"
        out.append(
            {
                "id": str(a.id),
                "assessmentId": str(a.id),
                "courseCode": r["course_code"],
                "courseName": sec.course.title if sec else "",
                "title": a.title,
                "date": start.date().isoformat(),
                "startTime": f"{start:%H:%M}",
                "durationMinutes": s.duration_minutes if s else 120,
                "room": s.room if s else "",
                "seats": (s.seats if s and s.seats else len(r["students"])),
                "enrolled": len(r["students"]),
                "invigilators": names,
                "status": status,
                "clashWith": clash_with.get(a.id),
                "term": term.name,
            }
        )
    return out


def ui_schedule_exam(db: Session, p: Principal, body: dict[str, Any]) -> dict[str, Any]:
    p.require("exam.manage")
    term = _current_term_or_404(db, p)
    tz = zone(_exams_tz(db, p.institution_id))
    if body.get("assessmentId"):
        aid = uuid.UUID(str(body["assessmentId"]))
    else:
        aid = next(
            (
                r["assessment"].id
                for r in _exam_rows(db, term)
                if r["course_code"] == body.get("courseCode") and r["session"] is None
            ),
            None,
        )
        if aid is None:
            raise ValidationFailed(
                "That course has no unscheduled exam. Ask the instructor to create one first.",
                code="NO_EXAM_ASSESSMENT",
            )
    try:
        starts = datetime.combine(date.fromisoformat(body["date"]), time.fromisoformat(body["startTime"]), tzinfo=tz)
    except (KeyError, ValueError) as exc:
        raise ValidationFailed("Give a valid date and start time.") from exc
    s = schedule(db, p, aid, starts, int(body.get("durationMinutes") or 120), str(body.get("room") or "").strip())
    staff: list[str] = []
    for name in body.get("invigilators") or []:
        u = db.scalar(
            select(User).where(
                User.institution_id == p.institution_id, func.lower(User.full_name) == str(name).strip().lower()
            )
        )
        if u is None:
            raise ValidationFailed(f"No staff member called {name!r}.", code="UNKNOWN_INVIGILATOR")
        staff.append(str(u.id))
    s.invigilator_ids = staff
    s.seats = int(body["seats"]) if body.get("seats") else None
    db.commit()
    return next(x for x in ui_exams(db, p) if x["id"] == str(aid))


def ui_publish_exams(db: Session, p: Principal, confirm: bool) -> dict[str, Any]:
    at, n = exams_publish(db, p, _current_term_or_404(db, p), confirm)
    db.commit()
    return {"ok": True, "publishedAt": _iso(at), "notified": n}


# ==================================================================================================
# F28 / FR-28 — Support Tickets   [extra feature, outside F1–F25]
# ==================================================================================================


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
# Support ticket business logic.
#
# Access rules
# - Any signed-in user may open a ticket about their own account and read,
#   comment on, or close their own tickets. They never see internal notes.
# - `support.read` lists and reads every ticket in the institution.
# - `support.manage` assigns, changes status/priority and adds internal notes.


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
def support_create(db: Session, p: Principal, body: TicketIn) -> SupportTicket:
    n_open = db.scalar(select(func.count()).where(SupportTicket.requester_id == p.id, SupportTicket.status.in_(OPEN)))
    if (n_open or 0) >= MAX_OPEN_PER_USER:
        raise TooManyRequests(
            f"You already have {MAX_OPEN_PER_USER} open tickets. Add to an existing one instead.",
        )
    if body.extension_id is not None:
        ext = db.get(ExtensionRequest, body.extension_id)
        if ext is None or ext.student_id != p.id:
            raise ValidationFailed("You can only link your own extension requests.", code="INVALID_EXTENSION")
    t = SupportTicket(
        institution_id=p.institution_id,
        requester_id=p.id,
        subject=body.subject.strip(),
        description=body.description.strip(),
        category=body.category,
        priority=body.priority,
        extension_id=body.extension_id,
    )
    t.events.append(TicketEvent(actor_id=p.id, kind="created", to_value="open"))
    db.add(t)
    db.flush()
    return t


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
def list_tickets(
    db: Session,
    p: Principal,
    params: PageParams,
    *,
    status: str | None,
    category: str | None,
    mine_only: bool,
    assigned_to_me: bool,
) -> tuple[list[SupportTicket], int]:
    stmt = select(SupportTicket).where(SupportTicket.institution_id == p.institution_id)
    if mine_only or not is_agent(p):
        stmt = stmt.where(SupportTicket.requester_id == p.id)
    if assigned_to_me:
        stmt = stmt.where(SupportTicket.assignee_id == p.id)
    if status == "active":
        stmt = stmt.where(SupportTicket.status.in_(OPEN))
    elif status:
        stmt = stmt.where(SupportTicket.status == status)
    if category:
        stmt = stmt.where(SupportTicket.category == category)
    if params.q:
        term = f"%{escape_like(params.q)}%"
        stmt = stmt.where(
            or_(SupportTicket.subject.ilike(term, escape="\\"), SupportTicket.description.ilike(term, escape="\\"))
        )
    stmt = apply_sort(
        stmt,
        params.sort,
        {"created": SupportTicket.created_at, "updated": SupportTicket.updated_at, "priority": SupportTicket.priority},
        SupportTicket.updated_at.desc(),
    )
    return paginate(db, stmt, params)


def _support_event(t: SupportTicket, p: Principal, kind: str, **kw: Any) -> None:
    t.events.append(TicketEvent(actor_id=p.id, kind=kind, **kw))


def _notify_requester(db: Session, t: SupportTicket, key: str) -> None:
    u = db.get(User, t.requester_id)
    if u is not None:
        notify(
            db,
            u,
            "ticket_update",
            {"subject": t.subject, "status": t.status.replace("_", " ")},
            data={"ticket_id": str(t.id)},
            idempotency_key=key,
        )


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
def support_update(db: Session, p: Principal, t: SupportTicket, body: TicketPatch) -> SupportTicket:
    db.refresh(t, with_for_update={"of": SupportTicket})
    if body.expected_version != t.version:
        raise Conflict("Someone else updated this ticket. Reload it and try again.", code="VERSION_CONFLICT")
    agent = p.has("support.manage")
    own = t.requester_id == p.id
    # Requesters may only close or reopen their own ticket.
    requester_ok = (
        own and not (body.priority or body.assignee_id or body.unassign) and body.status in ("closed", "open")
    )
    if not agent and not requester_ok:
        raise PermissionDenied()
    changed = False
    if body.status and body.status != t.status:
        _support_event(t, p, "status", from_value=t.status, to_value=body.status)
        t.status = body.status
        t.resolved_at = utcnow() if body.status in ("resolved", "closed") else None
        changed = True
    if body.priority and body.priority != t.priority:
        _support_event(t, p, "priority", from_value=t.priority, to_value=body.priority)
        t.priority = body.priority
    if body.unassign and t.assignee_id is not None:
        _support_event(t, p, "assigned", from_value=str(t.assignee_id), to_value=None)
        t.assignee_id = None
    elif body.assignee_id and body.assignee_id != t.assignee_id:
        target = db.get(User, body.assignee_id)
        if target is None or target.institution_id != p.institution_id:
            raise ValidationFailed("Choose a member of the support team.", code="INVALID_ASSIGNEE")
        from app.controllers.permissions import load_principal

        if not load_principal(db, target, None).has("support.manage"):
            raise ValidationFailed("That person can't work support tickets.", code="INVALID_ASSIGNEE")
        _support_event(
            t, p, "assigned", from_value=str(t.assignee_id) if t.assignee_id else None, to_value=str(target.id)
        )
        t.assignee_id = target.id
    t.version += 1
    db.flush()
    if changed and not own:
        _notify_requester(db, t, f"ticket:{t.id}:v{t.version}")
    if agent:
        record(
            db,
            "support.ticket_updated",
            category="access",
            actor_id=p.id,
            institution_id=p.institution_id,
            target_type="support_ticket",
            target_id=t.id,
            ip=p.ip,
            summary=f"Ticket updated ({t.status})",
        )
    return t


def visible_events(p: Principal, t: SupportTicket) -> list[TicketEvent]:
    return [e for e in t.events if is_agent(p) or not e.internal]


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
def _ticket_out(db: Session, p: Principal, t: SupportTicket) -> dict[str, Any]:
    req = db.get(User, t.requester_id)
    asg = db.get(User, t.assignee_id) if t.assignee_id else None
    agent = is_agent(p)
    events = db.scalars(select(TicketEvent).where(TicketEvent.ticket_id == t.id).order_by(TicketEvent.created_at)).all()
    people = {u.id: u for u in db.scalars(select(User).where(User.id.in_({e.actor_id for e in events if e.actor_id})))}
    conv = [
        {"author": req.full_name if req else "", "role": "requester", "text": t.description, "at": _iso(t.created_at)}
    ]
    for e in events:
        if e.kind != "comment" or (e.internal and not agent):
            continue
        u = people.get(e.actor_id) if e.actor_id else None
        conv.append(
            {
                "author": u.full_name if u else "System",
                "role": "support" if e.actor_id != t.requester_id else "requester",
                "text": e.body,
                "at": _iso(e.created_at),
                "internal": e.internal,
            }
        )
    return {
        "id": str(t.id),
        "userId": str(t.requester_id),
        "userName": req.full_name if req else "",
        "userRole": _role_label(db, req) if req else "",
        "category": UI_TICKET_CATEGORY.get(t.category, "general"),
        "subject": t.subject,
        "description": t.description,
        "priority": UI_TICKET_PRIORITY.get(t.priority, "medium"),
        "status": "escalated"
        if t.priority == "urgent" and t.status in ("open", "in_progress")
        else UI_TICKET_STATUS.get(t.status, "open"),
        "assignee": asg.full_name if asg else "Unassigned",
        "createdAt": _iso(t.created_at),
        "updatedAt": _iso(t.updated_at),
        "version": t.version,
        "conversation": conv,
    }


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
def ui_tickets(db: Session, p: Principal) -> list[dict[str, Any]]:
    stmt = select(SupportTicket).where(SupportTicket.institution_id == p.institution_id)
    if not is_agent(p):
        stmt = stmt.where(SupportTicket.requester_id == p.id)
    return [_ticket_out(db, p, t) for t in db.scalars(stmt.order_by(SupportTicket.updated_at.desc()).limit(500))]


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
def ui_create_ticket(
    db: Session, p: Principal, subject: str, description: str, category: str, priority: str
) -> dict[str, Any]:
    pr = {"critical": "urgent", "medium": "normal"}.get(priority, priority if priority in ("low", "high") else "normal")
    t = support_create(
        db,
        p,
        TicketIn(
            subject=subject, description=description, category=UI_TICKET_CATEGORY_IN.get(category, "other"), priority=pr
        ),
    )
    db.commit()
    return _ticket_out(db, p, t)


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
def ui_reply_ticket(
    db: Session, p: Principal, ticket_id: uuid.UUID, text: str, internal: bool = False
) -> dict[str, Any]:
    t = get_ticket(db, p, ticket_id)
    comment(db, p, t, text, internal)
    db.commit()
    return _ticket_out(db, p, t)


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
def ui_ticket_status(db: Session, p: Principal, ticket_id: uuid.UUID, status: str) -> dict[str, Any]:
    t = get_ticket(db, p, ticket_id)
    patch: dict[str, Any] = {"expected_version": t.version}
    if status == "escalated":
        patch.update(priority="urgent", status="in_progress")
    else:
        patch["status"] = {"pending": "in_progress"}.get(status, status)
    support_update(db, p, t, TicketPatch(**patch))
    db.commit()
    return _ticket_out(db, p, t)


def ui_support_lookup(db: Session, p: Principal, q: str) -> list[dict[str, Any]]:
    """Support agents find an account by name or email (identity and access only: no academic data)."""
    if not (p.has("support.read") or p.has("user.manage")):
        raise PermissionDenied()
    term = q.strip().lower()
    if len(term) < 2:
        return []
    like = f"%{escape_like(term)}%"
    users = db.scalars(
        select(User)
        .where(
            User.institution_id == p.institution_id,
            or_(func.lower(User.full_name).like(like, escape="\\"), func.lower(User.email).like(like, escape="\\")),
        )
        .order_by(User.full_name)
        .limit(25)
    ).all()
    record(
        db,
        "support.user_lookup",
        category="read",
        actor_id=p.id,
        institution_id=p.institution_id,
        ip=p.ip,
        summary=f"Looked up accounts ({len(users)} found)",
    )
    db.commit()
    out = []
    for u in users:
        row = ui_user_public(db, u)
        up = load_principal(db, u, None)
        row["permissions"] = sorted(k for k, v in ui_flags(up).items() if v)
        row["mfaEnrolled"] = bool(confirmed_factors(db, u.id))
        out.append(row)
    return out


# ==================================================================================================
# F29 / FR-29 — Advising and Interventions   [extra feature, outside F1–F25]
# ==================================================================================================


# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
# Feature F22 / FR-22 — At-Risk Student Early Warning (Owner: Member 4)
# Advising business logic.
#
# Visibility follows the student's own `advisor_visibility` setting:
# - aggregate: risk level and reasons, missed-deadline *count*, weekly
#   workload *levels*, enrolled course codes.
# - detail: additionally the missed assessments by name and weekly hours.
# Interventions are the advisor's own records and are always visible to the
# student's assigned advisors; never to guardians or instructors.
def missed_assessments(db: Session, student: User, days: int = 60) -> list[dict[str, Any]]:
    now = utcnow()
    since = now - timedelta(days=days)
    rows = db.execute(
        student_assessments(
            join_section_course(
                select(Assessment.id, Assessment.title, Course.code, Assessment.due_at, DueDateOverride.due_at)
            ),
            student.id,
        ).where(
            Assessment.submission_type != "none",
            Submission.id.is_(None),
            Assessment.due_at >= since - timedelta(days=30),
            Assessment.due_at < now,
        )
    ).all()
    out = []
    for aid, title, code, due, ov in rows:
        eff = max(due, ov) if ov else due
        if since <= eff < now:
            out.append({"assessment_id": aid, "title": title, "course_code": code, "effective_due_at": eff})
    return sorted(out, key=lambda r: r["effective_due_at"], reverse=True)


def workload_trend(db: Session, student: User, past: int = 4, ahead: int = 4) -> list[dict[str, Any]]:
    ws = week_start(utcnow().astimezone(zone(student.timezone)).date())
    out = []
    for i in range(-past, ahead):
        s = week_summary(db, student, ws + timedelta(weeks=i))
        out.append({"week_start": s["week_start"], "hours": s["hours"], "level": s["level"]})
    return out


# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
def intervention_out(db: Session, iv: AdvisorIntervention) -> dict[str, Any]:
    adv = db.get(User, iv.advisor_id) if iv.advisor_id else None
    stu = db.get(User, iv.student_id)
    return {
        "id": iv.id,
        "student_id": iv.student_id,
        "student_name": stu.full_name if stu else None,
        "advisor_id": iv.advisor_id,
        "advisor_name": adv.full_name if adv else None,
        "kind": iv.kind,
        "summary": iv.summary,
        "notes": iv.notes,
        "outcome": iv.outcome,
        "follow_up_on": iv.follow_up_on,
        "risk_level_at_time": iv.risk_level_at_time,
        "created_at": iv.created_at,
    }


def student_detail(db: Session, p: Principal, student_id: uuid.UUID) -> dict[str, Any]:
    u, level = require_assigned(db, p, student_id)
    missed = missed_assessments(db, u)
    trend = workload_trend(db, u)
    rule = student_risk(db, u)
    if level != "detail":
        rule = {k: rule[k] for k in ("level", "reasons", "support_actions", "disclaimer")}
        trend = [{**w, "hours": None} for w in trend]
    courses = [
        {"course_code": c, "course_title": t, "section_code": s}
        for c, t, s in db.execute(
            select(Course.code, Course.title, Section.code)
            .join(Section, Section.course_id == Course.id)
            .join(Enrollment, (Enrollment.section_id == Section.id) & (Enrollment.status == "active"))
            .where(Enrollment.student_id == u.id)
            .order_by(Course.code)
        )
    ]
    record(
        db,
        "read.advisor_student_detail",
        category="read",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="user",
        target_id=u.id,
        ip=p.ip,
        summary="Advisor viewed student detail",
        meta={"visibility": level},
    )
    return {
        "student_id": u.id,
        "full_name": u.full_name,
        "email": u.email,
        "visibility": level,
        "rule_risk": rule,
        "ml_risk": latest_risk_public(db, u.id),
        "missed_count": len(missed),
        "missed": missed if level == "detail" else [],
        "workload_trend": trend,
        "courses": courses,
        "interventions": [intervention_out(db, iv) for iv in interventions_for(db, u.id)],
        "note": "Indicators support a conversation; they don't decide grades, discipline or eligibility.",
    }


# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
def create_intervention(db: Session, p: Principal, student_id: uuid.UUID, body: InterventionIn) -> AdvisorIntervention:
    p.require("intervention.manage")
    u, _ = require_assigned(db, p, student_id)
    iv = AdvisorIntervention(
        advisor_id=p.id,
        student_id=u.id,
        kind=body.kind,
        summary=body.summary.strip(),
        notes=body.notes.strip(),
        follow_up_on=body.follow_up_on,
        risk_level_at_time=student_risk(db, u)["level"],
    )
    db.add(iv)
    db.flush()
    record(
        db,
        "academic.intervention_recorded",
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="user",
        target_id=u.id,
        ip=p.ip,
        summary=f"Advisor intervention recorded ({body.kind})",
    )
    return iv


# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
def update_intervention(
    db: Session, p: Principal, intervention_id: uuid.UUID, body: InterventionPatch
) -> AdvisorIntervention:
    p.require("intervention.manage")
    iv = db.get(AdvisorIntervention, intervention_id)
    if iv is None:
        raise NotFound()
    require_assigned(db, p, iv.student_id)
    if iv.advisor_id != p.id:
        raise PermissionDenied("Only the advisor who recorded this intervention can change it.")
    for k, val in body.model_dump(exclude_unset=True).items():
        setattr(iv, k, val)
    db.flush()
    return iv


def assign_advisor(db: Session, actor: Principal, advisor_id: uuid.UUID, student_id: uuid.UUID) -> AdvisorAssignment:
    for uid in (advisor_id, student_id):
        u = db.get(User, uid)
        if u is None or u.institution_id != actor.institution_id:
            raise NotFound()
    a = db.scalar(
        select(AdvisorAssignment).where(
            AdvisorAssignment.advisor_id == advisor_id, AdvisorAssignment.student_id == student_id
        )
    )
    if a is None:
        a = AdvisorAssignment(advisor_id=advisor_id, student_id=student_id)
        db.add(a)
    a.active = True
    db.flush()
    record(
        db,
        "access.advisor_assigned",
        category="access",
        actor_id=actor.id,
        institution_id=actor.institution_id,
        target_type="user",
        target_id=student_id,
        ip=actor.ip,
        summary="Advisor assigned",
        meta={"advisor_id": str(advisor_id)},
    )
    return a


# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
def ui_add_intervention(db: Session, p: Principal, student_id: uuid.UUID, body: Any) -> dict[str, Any]:
    iv = create_intervention(db, p, student_id, InterventionIn(**body))
    db.commit()
    return {"id": str(iv.id), "kind": iv.kind, "summary": iv.summary, "followUpOn": _iso(iv.follow_up_on)}


# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
def ui_advisees(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require("student.read_assigned")
    ids = db.scalars(
        select(AdvisorAssignment.student_id).where(
            AdvisorAssignment.advisor_id == p.id, AdvisorAssignment.active.is_(True)
        )
    ).all()
    out = []
    for sid in ids:
        level = advisor_level(db, p, sid)
        u = db.get(User, sid)
        if level is None or u is None:
            continue
        row = _risk_out(db, u, student_risk(db, u), detail=level == "detail")
        row["visibility"] = level
        row["successProbability"] = round(1 - row["riskScore"] / 100, 2)
        row["priorityScore"] = row["riskScore"] + (10 if row["interventionStatus"] in ("none", "monitoring") else 0)
        out.append(row)
    return sorted(out, key=lambda x: -x["priorityScore"])


# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
def advisor_students(db: Session, p: Principal) -> list[dict[str, Any]]:
    """An advisor's active advisees with risk level and reasons; inputs only where the student allows
    detail. Audited."""
    out = []
    for a in db.scalars(
        select(AdvisorAssignment).where(AdvisorAssignment.advisor_id == p.id, AdvisorAssignment.active.is_(True))
    ):
        u = db.get(User, a.student_id)
        if u is None:
            continue
        level = advisor_level(db, p, u.id)
        r = student_risk(db, u)
        row: dict[str, Any] = {
            "student_id": str(u.id),
            "student_name": u.full_name,
            "visibility": level,
            "level": r["level"],
            "reasons": r["reasons"],
            "support_actions": r["support_actions"],
        }
        if level == "detail":
            row["inputs"] = r["inputs"]
        out.append(row)
    record(
        db,
        "read.advisor_students",
        category="read",
        actor_id=p.id,
        institution_id=p.institution_id,
        ip=p.ip,
        summary="Advisor viewed assigned students",
        meta={"count": len(out)},
    )
    return out


# ==================================================================================================
# F30 / FR-30 — Global Search   [extra feature, outside F1–F25]
# ==================================================================================================


# Feature F30 / FR-30 — Global Search [extra feature, no owner in the team table]
# Global search across what the caller may already see.
#
# Scope rules mirror the list endpoints: students search their enrolled
# courses and published assessments; staff search sections in scope; people
# search is limited to user managers and support staff (and is audited for
# support). LIKE metacharacters in the query are escaped.


# Feature F30 / FR-30 — Global Search [extra feature, no owner in the team table]
def search(db: Session, p: Principal, q: str) -> list[dict[str, Any]]:
    term = f"%{escape_like(q.strip())}%"
    secs, is_staff = _visible_sections(db, p)
    hits: list[dict[str, Any]] = []
    if secs:
        for c, s in db.execute(
            select(Course, Section)
            .join(Section, Section.course_id == Course.id)
            .where(
                Section.id.in_(secs),
                or_(Course.code.ilike(term, escape="\\"), Course.title.ilike(term, escape="\\")),
            )
            .limit(PER_TYPE)
        ):
            hits.append({"type": "course", "id": s.id, "title": f"{c.code} {c.title}", "subtitle": f"Section {s.code}"})
        stmt = (
            join_section_course(select(Assessment, Course.code))
            .where(Assessment.section_id.in_(secs), Assessment.title.ilike(term, escape="\\"))
            .order_by(Assessment.due_at.desc())
            .limit(PER_TYPE)
        )
        if not is_staff:
            stmt = stmt.where(Assessment.state == "published")
        for a, code in db.execute(stmt):
            hits.append(
                {"type": "assessment", "id": a.id, "title": a.title, "subtitle": f"{code} · {a.kind}", "at": a.due_at}
            )
    if p.has("user.manage") or p.has("support.read"):
        users = list(
            db.scalars(
                select(User)
                .where(
                    User.institution_id == p.institution_id,
                    or_(User.full_name.ilike(term, escape="\\"), User.email.ilike(term, escape="\\")),
                )
                .limit(PER_TYPE)
            )
        )
        hits += [{"type": "user", "id": u.id, "title": u.full_name, "subtitle": u.email} for u in users]
        if users and not p.has("user.manage"):
            record(
                db,
                "read.user_search",
                category="read",
                actor_id=p.id,
                institution_id=p.institution_id,
                ip=p.ip,
                summary="Support global search matched users",
                meta={"q_len": len(q), "results": len(users)},
            )
    return hits


# ==================================================================================================
# F31 / FR-31 — Self Sign-up   [extra feature, outside F1–F25]
# ==================================================================================================


# ------------------------------------------------------------ self sign-up
#
# Who can sign up (all accounts confirm their email before they can sign in):
#   student          open when the institution allows it (signup.students_open)
#   parent/guardian  only with a code a student created (links them to that student)
#   any staff role   only with an administrator-issued registration key; the key fixes
#                    the institution, role and scope, so sign-up can never grant more
#                    than the administrator handed out.
# Responses never reveal whether an email address already has an account.


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
def issue_registration_key(
    db: Session,
    *,
    institution_id: uuid.UUID,
    role_key: str,
    scope_type: str,
    scope_id: uuid.UUID | None,
    label: str,
    max_uses: int,
    expires_in_days: int,
    actor_id: uuid.UUID | None,
    ip: str | None = None,
    actor: Principal | None = None,
) -> tuple[RegistrationKey, str]:
    """Create a key; returns (row, raw key). The raw key is never stored.

    `actor` is None only for the trusted bootstrap CLI; API callers always pass it.
    """
    if role_key not in SIGNUP_KEY_ROLES:
        raise ValidationFailed("That role cannot be used for self-signup.", code="ROLE_NOT_ALLOWED")
    role = get_role(db, institution_id, role_key)
    if actor is not None:
        ensure_no_escalation(actor, {c.capability for c in role.capabilities}, role.key)
    if scope_type not in ("institution", "department", "program", "section"):
        raise ValidationFailed("Choose a valid scope.", code="INVALID_SCOPE")
    if scope_type != "institution" and scope_id is None:
        raise ValidationFailed("Choose the department, program or section this key applies to.")
    if scope_type == "institution":
        scope_id = None
    if not 1 <= max_uses <= 500 or not 1 <= expires_in_days <= 90:
        raise ValidationFailed("Uses must be 1-500 and validity 1-90 days.")
    raw = _role_prefix(role_key) + "-" + _human_code(6)  # role prefix + 30 symbols → 150 bits entropy
    norm = normalize_code_text(raw)
    k = RegistrationKey(
        institution_id=institution_id,
        role_key=role.key,
        scope_type=scope_type,
        scope_id=scope_id,
        label=label.strip()[:200],
        key_hash=token_digest("regkey:" + norm),
        key_hint=raw[-4:],
        max_uses=max_uses,
        expires_at=utcnow() + timedelta(days=expires_in_days),
        created_by=actor_id,
    )
    db.add(k)
    db.flush()
    record(
        db,
        "access.registration_key_issued",
        category="access",
        actor_id=actor_id,
        institution_id=institution_id,
        target_type="registration_key",
        target_id=k.id,
        ip=ip,
        summary=f"Registration key issued for {role.key} ({scope_type})",
        meta={"role": role.key, "scope_type": scope_type, "max_uses": max_uses, "days": expires_in_days},
    )
    return k, raw


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
def revoke_registration_key(db: Session, key: RegistrationKey, actor_id: uuid.UUID, ip: str | None) -> None:
    if key.revoked_at is None:
        key.revoked_at = utcnow()
        record(
            db,
            "access.registration_key_revoked",
            category="access",
            actor_id=actor_id,
            institution_id=key.institution_id,
            target_type="registration_key",
            target_id=key.id,
            ip=ip,
            summary="Registration key revoked",
        )


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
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
    """Create an unverified account and send the confirmation link.

    Always ends with the same response for the caller. Codes and keys are checked
    first (wrong codes count as failures for throttling); an email that already
    has an account gets a notice instead of a second account.

    With `sso=(provider, subject)` the account is created for an identity the provider has already
    verified: there is no password, the email counts as verified, and the new user is returned so the
    caller can sign them in. The signup key or guardian code is still required.
    """
    now = utcnow()
    email = normalize_email(email)
    full_name = " ".join(full_name.split())
    if sso is None:
        problems = password_problems(password or "", email)
        if problems:
            raise ValidationFailed(" ".join(problems), code="WEAK_PASSWORD")
    guess_keys = [("signupcode:" + (ip or "unknown"), 50)]
    check_throttle(db, guess_keys, now)

    key_row: RegistrationKey | None = None
    invite = None
    if account_type in ("staff", "student"):
        if not registration_key:
            raise ValidationFailed("Enter the signup key from your administrator.", code="KEY_REQUIRED")
        key_row = db.scalar(
            select(RegistrationKey)
            .where(RegistrationKey.key_hash == token_digest("regkey:" + normalize_code_text(registration_key)))
            .with_for_update()
        )
        if (
            key_row is None
            or key_row.revoked_at is not None
            or key_row.expires_at <= now
            or key_row.uses >= key_row.max_uses
        ):
            register_failure(db, guess_keys, now)
            db.commit()
            raise _signup_rejected()
        expected_role = role_key or ("student" if account_type == "student" else None)
        if expected_role is None or key_row.role_key != expected_role:
            raise ValidationFailed("That signup key is for a different role.", code="ROLE_KEY_MISMATCH")
        inst_id = key_row.institution_id
        if account_type == "student":
            if institution_id is None:
                raise ValidationFailed("Choose your institution.", code="INSTITUTION_REQUIRED")
            if institution_id != inst_id or not get_setting(db, inst_id, "signup.students_open"):
                raise PermissionDenied(
                    "This student signup key is not valid for the selected institution.", code="SIGNUP_CLOSED"
                )
            domains = [d.lower().lstrip("@") for d in get_setting(db, inst_id, "signup.allowed_email_domains")]
            if domains and email.rsplit("@", 1)[-1] not in domains:
                raise ValidationFailed(
                    "Use your institution email address (" + ", ".join("@" + d for d in domains) + ").",
                    code="EMAIL_DOMAIN_NOT_ALLOWED",
                )
    elif account_type == "parent":
        from app.models.models import GuardianInvite

        if not guardian_code:
            raise ValidationFailed("Enter the code your student gave you.", code="CODE_REQUIRED")
        invite = db.scalar(
            select(GuardianInvite)
            .where(GuardianInvite.code_hash == token_digest("guardian:" + normalize_code_text(guardian_code)))
            .with_for_update()
        )
        student = db.get(User, invite.student_id) if invite else None
        if (
            invite is None
            or student is None
            or invite.used_at is not None
            or invite.revoked_at is not None
            or invite.expires_at <= now
        ):
            register_failure(db, guess_keys, now)
            db.commit()
            raise _signup_rejected()
        inst_id = student.institution_id
        if not get_setting(db, inst_id, "signup.guardians_open"):
            raise PermissionDenied("Guardian sign-up is turned off. Ask the school.")
    else:
        raise ValidationFailed("Choose an account type.")

    existing = db.scalar(select(User).where(User.email == email))
    if existing is not None and sso is not None:
        # The provider proved this person owns the address, so saying the account exists reveals nothing.
        raise ValidationFailed("An account with this email already exists. Sign in instead.", code="ACCOUNT_EXISTS")
    if existing is not None:
        # Same response as a new sign-up; tell the real owner instead.
        send_transactional_email(
            db,
            existing,
            "signup_existing_account",
            {"app": "LMS Workload & Deadline Planner", "link": get_settings().public_app_url + "/login"},
            key=f"signup-existing:{existing.id}:{now:%Y%m%d%H}",
        )
        db.commit()
        return None

    user = User(institution_id=inst_id, email=email, full_name=full_name[:200], timezone=timezone or "UTC")
    if sso is None:
        user.password_hash = hash_password(password or "")
        user.password_changed_at = now
    else:
        user.email_verified_at = now  # verified by the sign-in provider
    db.add(user)
    db.flush()
    if sso is not None:
        from app.models.models import SsoIdentity

        db.add(SsoIdentity(user_id=user.id, provider=sso[0], subject=sso[1]))
    preferences(db, user.id)
    _grant_self_service(db, user, account_type, key_row, now, ip)
    if invite is not None:
        _link_from_invite(db, user, invite, now)
    record(
        db,
        "access.self_signup",
        category="access",
        actor_id=user.id,
        institution_id=inst_id,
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
        issue_email_verification(db, user)
    db.commit()
    return user


def _grant_self_service(
    db: Session, user: User, account_type: str, key_row: RegistrationKey | None, now: datetime, ip: str | None
) -> None:
    if key_row is not None:
        role_key, scope_type, scope_id = key_row.role_key, key_row.scope_type, key_row.scope_id
        key_row.uses += 1
        key_row.last_used_at = now
        if account_type == "student":
            scope_type, scope_id = "self", None
    elif account_type == "parent":
        role_key, scope_type, scope_id = "parent", "institution", None
    else:
        role_key, scope_type, scope_id = "student", "self", None
    role = get_role(db, user.institution_id, role_key)
    ur = UserRole(user_id=user.id, role_id=role.id, scope_type=scope_type, scope_id=scope_id)
    db.add(ur)
    db.flush()
    sync_assignment(db, ur, role.key, None)


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
def _link_from_invite(db: Session, guardian: User, invite: Any, now: datetime) -> None:
    from app.models.models import GuardianLink

    invite.used_at, invite.used_by = now, guardian.id
    exists = db.scalar(
        select(GuardianLink).where(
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


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
def activate_invited_guardian_links(db: Session, user: User) -> int:
    """After a guardian confirms their email, links that came from a student's code
    count as verified (the student vouched by creating the code; the guardian proved
    the address)."""
    from app.models.models import GuardianLink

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


def create_guardian_link(
    db: Session, actor: Principal, guardian_id: uuid.UUID, student_id: uuid.UUID, fields: list[str], notify: bool
) -> GuardianLink:
    ceiling = set(get_setting(db, actor.institution_id, "guardian.allowed_fields"))
    if not set(fields) <= ceiling:
        raise ValidationFailed(
            "Guardians may only see: " + ", ".join(sorted(ceiling)) + ".", code="FIELD_NOT_PERMITTED"
        )
    for uid in (guardian_id, student_id):
        u = db.get(User, uid)
        if u is None or u.institution_id != actor.institution_id:
            raise NotFound()
    if db.scalar(
        select(GuardianLink.id).where(GuardianLink.guardian_id == guardian_id, GuardianLink.student_id == student_id)
    ):
        raise Conflict("A link between these accounts already exists.")
    link = GuardianLink(
        guardian_id=guardian_id,
        student_id=student_id,
        permitted_fields=sorted(set(fields)),
        notify=notify,
        status="pending",
    )
    db.add(link)
    db.flush()
    record(
        db,
        "access.guardian_link_created",
        category="access",
        actor_id=actor.id,
        institution_id=actor.institution_id,
        target_type="guardian_link",
        target_id=link.id,
        ip=actor.ip,
        summary="Guardian link created (pending)",
    )
    return link


def _maybe_activate(db: Session, link: GuardianLink, institution_id: uuid.UUID) -> None:
    need_consent = get_setting(db, institution_id, "guardian.require_student_consent")
    if link.verified_at and (link.student_consented_at or not need_consent) and link.status == "pending":
        link.status = "active"


def consent_guardian_link(db: Session, actor: Principal, link: GuardianLink) -> None:
    if link.student_id != actor.id:
        raise PermissionDenied()
    if link.status == "revoked":
        raise Conflict("This link was revoked.")
    link.student_consented_at = utcnow()
    _maybe_activate(db, link, actor.institution_id)
    record(
        db,
        "access.guardian_link_consented",
        category="access",
        actor_id=actor.id,
        institution_id=actor.institution_id,
        target_type="guardian_link",
        target_id=link.id,
        ip=actor.ip,
        summary="Student consented to guardian link",
    )


def verify_guardian_link(db: Session, actor: Principal, link: GuardianLink) -> None:
    if link.status == "revoked":
        raise Conflict("This link was revoked.")
    link.verified_at, link.verified_by = utcnow(), actor.id
    _maybe_activate(db, link, actor.institution_id)
    record(
        db,
        "access.guardian_link_verified",
        category="access",
        actor_id=actor.id,
        institution_id=actor.institution_id,
        target_type="guardian_link",
        target_id=link.id,
        ip=actor.ip,
        summary="Guardian identity verified",
    )


def revoke_guardian_link(db: Session, actor: Principal, link: GuardianLink) -> None:
    if not (actor.has("user.manage") or link.student_id == actor.id):
        raise PermissionDenied()
    link.status, link.revoked_at = "revoked", utcnow()
    record(
        db,
        "access.guardian_link_revoked",
        category="access",
        actor_id=actor.id,
        institution_id=actor.institution_id,
        target_type="guardian_link",
        target_id=link.id,
        ip=actor.ip,
        summary="Guardian link revoked",
    )


# ------------------------------------------------------------ guardian invite codes


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
def create_guardian_invite(
    db: Session, actor: Principal, fields: list[str], notify: bool
) -> tuple[GuardianInvite, str]:
    """A student creates a single-use code for a parent/guardian. Returns (row, raw code)."""
    from app.security import token_digest

    if "student" not in actor.role_keys:
        raise PermissionDenied("Only students can invite a parent or guardian.")
    ceiling = set(get_setting(db, actor.institution_id, "guardian.allowed_fields"))
    if not fields or not set(fields) <= ceiling:
        raise ValidationFailed(
            "Choose what they may see from: " + ", ".join(sorted(ceiling)) + ".", code="FIELD_NOT_PERMITTED"
        )
    now = utcnow()
    open_n = len(
        db.scalars(
            select(GuardianInvite.id).where(
                GuardianInvite.student_id == actor.id,
                GuardianInvite.used_at.is_(None),
                GuardianInvite.revoked_at.is_(None),
                GuardianInvite.expires_at > now,
            )
        ).all()
    )
    if open_n >= MAX_OPEN_INVITES:
        raise Conflict(f"You already have {MAX_OPEN_INVITES} unused codes. Revoke one first.", code="TOO_MANY_INVITES")
    raw = _human_code(3)  # e.g. K7QM-2XRT-PW9H (60 bits; redemption is throttled and single use)
    inv = GuardianInvite(
        student_id=actor.id,
        code_hash=token_digest("guardian:" + normalize_code_text(raw)),
        code_hint=raw[-4:],
        permitted_fields=sorted(set(fields)),
        notify=notify,
        expires_at=now + timedelta(days=GUARDIAN_INVITE_DAYS),
    )
    db.add(inv)
    db.flush()
    record(
        db,
        "access.guardian_invite_created",
        category="access",
        actor_id=actor.id,
        institution_id=actor.institution_id,
        target_type="guardian_invite",
        target_id=inv.id,
        ip=actor.ip,
        summary="Student created a guardian invite code",
        meta={"fields": inv.permitted_fields},
    )
    return inv, raw


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
def revoke_guardian_invite(db: Session, actor: Principal, inv: GuardianInvite) -> None:
    if inv.student_id != actor.id:
        raise NotFound()
    if inv.used_at is None and inv.revoked_at is None:
        inv.revoked_at = utcnow()


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
def redeem_guardian_invite(db: Session, actor: Principal, code: str) -> GuardianLink:
    """A signed-in guardian (email already confirmed) adds another student."""
    from app.security import token_digest

    if "parent" not in actor.role_keys:
        raise PermissionDenied("Only parent/guardian accounts can use this code.")
    now = utcnow()
    keys = [("signupcode:" + (actor.ip or str(actor.id)), 50)]
    check_throttle(db, keys, now)
    inv = db.scalar(
        select(GuardianInvite)
        .where(GuardianInvite.code_hash == token_digest("guardian:" + normalize_code_text(code)))
        .with_for_update()
    )
    student = db.get(User, inv.student_id) if inv else None
    if (
        inv is None
        or student is None
        or student.institution_id != actor.institution_id
        or inv.used_at is not None
        or inv.revoked_at is not None
        or inv.expires_at <= now
    ):
        register_failure(db, keys, now)
        db.commit()
        raise ValidationFailed(
            "That code isn't valid. Check it with the person who gave it to you.", code="SIGNUP_CODE_INVALID"
        )
    guardian = db.get(User, actor.id)
    assert guardian is not None
    _link_from_invite(db, guardian, inv, now)
    activate_invited_guardian_links(db, guardian)
    link = db.scalar(
        select(GuardianLink).where(GuardianLink.guardian_id == actor.id, GuardianLink.student_id == inv.student_id)
    )
    assert link is not None
    record(
        db,
        "access.guardian_invite_redeemed",
        category="access",
        actor_id=actor.id,
        institution_id=actor.institution_id,
        target_type="guardian_link",
        target_id=link.id,
        ip=actor.ip,
        summary="Guardian linked with a student's code",
    )
    return link


def _ui_key_out(db: Session, k: RegistrationKey, raw: str | None = None) -> dict[str, Any]:
    now = utcnow()
    if k.revoked_at is not None or k.expires_at <= now:
        status = "revoked"
    elif k.uses >= k.max_uses:
        status = "used"
    else:
        status = "unused"
    by = db.get(User, k.created_by) if k.created_by else None
    return {
        "id": str(k.id),
        "key": raw or f"••••{k.key_hint}",
        "role": k.role_key,
        "note": k.label,
        "createdAt": _iso(k.created_at),
        "expiresAt": _iso(k.expires_at),
        "status": status,
        "uses": k.uses,
        "maxUses": k.max_uses,
        "createdBy": by.full_name if by else None,
        "shownOnce": raw is not None,
    }


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
def ui_registration_keys(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require("user.manage")
    rows = db.scalars(
        select(RegistrationKey)
        .where(RegistrationKey.institution_id == p.institution_id)
        .order_by(RegistrationKey.created_at.desc())
    )
    return [_ui_key_out(db, k) for k in rows]


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
def ui_create_registration_key(
    db: Session, p: Principal, role: str, note: str, max_uses: int = 1, expires_in_days: int = 14
) -> dict[str, Any]:
    p.require("user.manage")
    k, raw = issue_registration_key(
        db,
        institution_id=p.institution_id,
        role_key=role,
        scope_type="institution",
        scope_id=None,
        label=note.strip()[:120] or f"{ROLE_LABELS.get(role, role)} sign-up",
        max_uses=max_uses,
        expires_in_days=expires_in_days,
        actor_id=p.id,
        ip=p.ip,
        actor=p,
    )
    db.commit()
    return _ui_key_out(db, k, raw)


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
def ui_revoke_registration_key(db: Session, p: Principal, key_id: uuid.UUID) -> dict[str, Any]:
    k = _own_key(db, p, key_id)
    revoke_registration_key(db, k, p.id, p.ip)
    db.commit()
    return _ui_key_out(db, k)


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
def ui_delete_registration_key(db: Session, p: Principal, key_id: uuid.UUID) -> dict[str, Any]:
    k = _own_key(db, p, key_id)
    if _ui_key_out(db, k)["status"] == "unused":
        raise Conflict("Revoke the key before deleting it.", code="KEY_ACTIVE")
    record(
        db,
        "access.registration_key_deleted",
        category="access",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="registration_key",
        target_id=k.id,
        ip=p.ip,
        summary=f"Deleted key ••••{k.key_hint}",
    )
    db.delete(k)
    db.commit()
    return {"deleted": True}


# ------------------------------------------------------------------- family invites (student side)
def _ui_invite_out(db: Session, inv: GuardianInvite, s: User, raw: str | None = None) -> dict[str, Any]:
    status = (
        "revoked"
        if inv.revoked_at
        else "accepted"
        if inv.used_at
        else "expired"
        if inv.expires_at <= utcnow()
        else "sent"
    )
    return {
        "id": str(inv.id),
        "guardianEmail": inv.guardian_email,
        "studentName": s.full_name,
        "relation": inv.relation,
        "code": raw or f"••••{inv.code_hint}",
        "status": status,
        "invitedAt": _iso(inv.created_at),
        "expiresAt": _iso(inv.expires_at),
        "permittedFields": list(inv.permitted_fields),
        "shownOnce": raw is not None,
    }


def ui_family_invites(db: Session, p: Principal) -> list[dict[str, Any]]:
    if "student" not in p.role_keys:
        return []
    rows = db.scalars(
        select(GuardianInvite).where(GuardianInvite.student_id == p.id).order_by(GuardianInvite.created_at.desc())
    )
    return [_ui_invite_out(db, i, p.user) for i in rows]


def ui_create_family_invite(
    db: Session, p: Principal, email: str, relation: str, fields: list[str] | None
) -> dict[str, Any]:
    ceiling = list(get_setting(db, p.institution_id, "guardian.allowed_fields"))
    inv, raw = create_guardian_invite(db, p, fields or ceiling, notify=True)
    inv.guardian_email = normalize_email(email) if email.strip() else ""
    inv.relation = relation.strip()[:40]
    db.commit()
    return _ui_invite_out(db, inv, p.user, raw)


def ui_revoke_family_invite(db: Session, p: Principal, invite_id: uuid.UUID) -> dict[str, Any]:
    inv = db.get(GuardianInvite, invite_id)
    if inv is None:
        raise NotFound()
    revoke_guardian_invite(db, p, inv)
    db.commit()
    return _ui_invite_out(db, inv, p.user)


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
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
) -> LoginOutcome:
    """Finish signing up with a provider identity (Google, Apple). The signup key or guardian code is
    checked exactly as for a password signup; the email comes from the provider, not from the form."""
    from app.security import decode_jwt

    claims = decode_jwt(signup_token, "sso_signup")
    if claims is None or not claims.get("email") or not claims.get("sid") or not claims.get("prv"):
        raise AppError(
            "That sign-up link has expired. Start again with Google or Apple.",
            code="SSO_SIGNUP_EXPIRED",
            status_code=400,
        )
    provider, subject = str(claims["prv"]), str(claims["sid"])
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
        sso=(provider, subject),
    )
    assert user is not None  # the SSO path either creates the user or raises
    out = _sso_session(db, user, provider, ip, ua)
    db.commit()
    return out


# ==================================================================================================
# ML — Machine-Learning Models ML01–ML09   [extra feature, outside F1–F25]
# ==================================================================================================


# ------------------------------------------------------------------ training


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
def train(
    db: Session, task: str, *, actor_id: uuid.UUID | None = None, rows: int = 3000, seed: int = 7, fast: bool = False
) -> ModelVersion:
    if task not in ml_mod.TRAINERS:
        raise ValidationFailed("Unknown ML task.", code="UNKNOWN_TASK")
    df = SYNTHETIC_FRAMES[task](rows, seed)
    res = ml_mod.TRAINERS[task](df, seed=seed, fast=fast)
    if task == "forecast":
        reg = res.estimator["regressor"]
        imp = ml_mod.global_importance(reg, res.X_test, res.y_test, "neg_mean_absolute_error", seed)
    elif task == "triage":
        imp = {}  # text model: explained by the words that drive each class (stored in metrics)
        res.metrics["top_terms"] = {k: ml_mod.top_terms(est) for k, est in res.estimator.items()}
    else:
        imp = ml_mod.global_importance(res.estimator, res.X_test, res.y_test, SCORING[task], seed)
    base = ml_mod.baselines(res.X_train, res.numeric, res.categorical)
    version = (db.scalar(select(func.max(ModelVersion.version)).where(ModelVersion.task == task)) or 0) + 1
    artifact = {
        "task": task,
        "estimator": res.estimator,
        "features": res.feature_names,
        "numeric": res.numeric,
        "categorical": res.categorical,
        "baseline_values": base,
    }
    rel, sha = ml_mod.save(task, version, artifact)
    failures = ml_mod.gate_failures(task, res.metrics)
    mv = ModelVersion(
        task=task,
        version=version,
        algorithm=res.algorithm,
        params=res.params,
        metrics={**res.metrics, "gate_failures": failures, "gate_passed": not failures},
        cv=res.cv,
        feature_names=res.feature_names,
        importances=imp,
        baseline=ml_mod.baseline(res.X_train, res.numeric),
        training_rows=res.train_rows,
        test_rows=res.test_rows,
        data_label=ml_mod.DATA_LABEL,
        artifact_path=rel,
        artifact_sha256=sha,
        status="candidate",
        trained_by=actor_id,
        notes=f"seed={seed} rows={rows} fast={fast}",
    )
    db.add(mv)
    db.flush()
    return mv


def activate(db: Session, p: Principal, mv: ModelVersion, acknowledge_synthetic: bool) -> ModelVersion:
    p.require("ml.manage")
    if mv.status == "active":
        raise Conflict("This version is already active.")
    if mv.status == "retired":
        raise Conflict("Retired versions can't be reactivated. Train a new version.", code="RETIRED")
    failures = mv.metrics.get("gate_failures") or ml_mod.gate_failures(mv.task, mv.metrics)
    if failures:
        raise AppError(
            "This version did not pass validation and can't be activated.",
            code="VALIDATION_GATE_FAILED",
            status_code=409,
            details={"failures": failures},
        )
    if mv.data_label == "synthetic" and not acknowledge_synthetic:
        raise AppError(
            "This version was trained on synthetic data. Confirm you understand its metrics don't reflect real "
            "students before activating it.",
            code="SYNTHETIC_ACK_REQUIRED",
            status_code=409,
        )
    ml_mod.load(mv.artifact_path, mv.artifact_sha256)  # integrity check before serving
    for old in db.scalars(
        select(ModelVersion).where(ModelVersion.task == mv.task, ModelVersion.status == "active").with_for_update()
    ):
        old.status = "retired"
    db.flush()
    mv.status, mv.activated_by, mv.activated_at = "active", p.id, utcnow()
    db.flush()
    record(
        db,
        "config.ml_model_activated",
        category="config",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="model_version",
        target_id=mv.id,
        ip=p.ip,
        summary=f"ML model {mv.task} v{mv.version} activated",
        meta={"algorithm": mv.algorithm, "data_label": mv.data_label},
    )
    return mv


def retire(db: Session, p: Principal, mv: ModelVersion) -> ModelVersion:
    p.require("ml.manage")
    if mv.status == "retired":
        raise Conflict("This version is already retired.")
    mv.status = "retired"
    record(
        db,
        "config.ml_model_retired",
        category="config",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="model_version",
        target_id=mv.id,
        ip=p.ip,
        summary=f"ML model {mv.task} v{mv.version} retired (rule-based fallback until another is active)",
    )
    return mv


def _load_active(db: Session, task: str) -> tuple[ModelVersion, dict[str, Any]] | None:
    mv = active_version(db, task)
    if mv is None:
        return None
    try:
        return mv, ml_mod.load(mv.artifact_path, mv.artifact_sha256)
    except (OSError, ml_mod.ArtifactIntegrityError) as exc:
        log.warning("ml_artifact_unavailable task=%s version=%s error=%s", task, mv.version, type(exc).__name__)
        return None


def _frame(art: dict[str, Any], feats: dict[str, Any]) -> pd.DataFrame:
    row = {c: feats.get(c, np.nan) for c in art["features"]}
    df = pd.DataFrame([row])
    for c in art["numeric"]:
        df[c] = pd.to_numeric(df[c], errors="coerce").astype(float)
    return df


def _record(
    db: Session,
    task: str,
    mv: ModelVersion | None,
    subject_type: str,
    subject_id: uuid.UUID,
    feats: dict[str, Any],
    output: dict[str, Any],
    explanation: list[dict[str, Any]],
    requested_by: uuid.UUID | None,
) -> MLPrediction:
    pr = MLPrediction(
        task=task,
        model_version_id=mv.id if mv else None,
        method="ml" if mv else "rule_fallback",
        subject_type=subject_type,
        subject_id=subject_id,
        features=ml_mod.jsonable(feats),
        output=output,
        explanation=explanation,
        requested_by=requested_by,
    )
    db.add(pr)
    db.flush()
    return pr


# ---------------------------------------------------------------- model 1: risk


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
def predict_risk(db: Session, student: User, *, requested_by: uuid.UUID | None = None) -> dict[str, Any]:
    feats = ml_mod.risk_features(db, student)
    loaded = _load_active(db, "risk")
    rule = student_risk(db, student)
    if loaded is not None:
        mv, art = loaded
        try:
            est = art["estimator"]
            X = _frame(art, feats)
            classes = list(est.classes_)
            proba = est.predict_proba(X)[0]
            level = classes[int(np.argmax(proba))]
            hi = classes.index("high")
            expl = ml_mod.local_contributions(lambda d: est.predict_proba(d)[:, hi], X, art["baseline_values"], LABELS)
            out = {
                "level": level,
                "probabilities": {c: round(float(p), 4) for c, p in zip(classes, proba, strict=True)},
                "method": "ml",
                "model": {
                    "task": "risk",
                    "version": mv.version,
                    "algorithm": mv.algorithm,
                    "data_label": mv.data_label,
                },
                "disclaimer": DISCLAIMER,
            }
            pr = _record(db, "risk", mv, "student", student.id, feats, out, expl, requested_by)
            _store_score(db, student, out, mv, pr, expl)
            return {**out, "explanation": expl, "features": ml_mod.jsonable(feats), "rule_based": rule}
        except PREDICT_ERRORS as exc:  # pragma: no cover - defensive: fall back, never fail the caller
            log.warning("ml_predict_failed task=risk error=%s", type(exc).__name__)
    out = {
        "level": RULE_TO_LEVEL[rule["level"]],
        "probabilities": None,
        "method": "rule_fallback",
        "model": None,
        "disclaimer": RULE_DISCLAIMER,
    }
    expl = [{"feature": r["code"], "label": r["text"], "direction": "raises"} for r in rule["reasons"]]
    pr = _record(db, "risk", None, "student", student.id, feats, out, expl, requested_by)
    _store_score(db, student, out, None, pr, expl)
    return {**out, "explanation": expl, "features": ml_mod.jsonable(feats), "rule_based": rule}


def _store_score(
    db: Session,
    student: User,
    out: dict[str, Any],
    mv: ModelVersion | None,
    pr: MLPrediction,
    expl: list[dict[str, Any]],
) -> None:
    db.add(
        StudentRiskScore(
            student_id=student.id,
            institution_id=student.institution_id,
            level=out["level"],
            probability_high=(out["probabilities"] or {}).get("high"),
            method=out["method"],
            model_version_id=mv.id if mv else None,
            prediction_id=pr.id,
            reasons=expl,
            computed_at=utcnow(),
        )
    )
    db.flush()


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
def latest_risk_public(db: Session, student_id: uuid.UUID) -> dict[str, Any] | None:
    s = db.scalar(
        select(StudentRiskScore)
        .where(StudentRiskScore.student_id == student_id)
        .order_by(StudentRiskScore.computed_at.desc())
        .limit(1)
    )
    if s is None:
        return None
    return {
        "level": s.level,
        "probability_high": s.probability_high,
        "method": s.method,
        "reasons": s.reasons,
        "computed_at": s.computed_at.isoformat(),
        "disclaimer": DISCLAIMER if s.method == "ml" else RULE_DISCLAIMER,
    }


# -------------------------------------------------------------- model 2: effort
def _rule_effort(db: Session, a: Assessment) -> tuple[float, str]:
    """Fallback: instructor estimate scaled by the median actual/estimate ratio
    for this assessment type in this course (>= 5 reports), else unchanged."""
    section = db.get(Section, a.section_id)
    assert section is not None
    ratios = [
        h / e
        for h, e in db.execute(
            select(EffortLog.hours, Assessment.estimated_effort_hours)
            .join(Assessment, Assessment.id == EffortLog.assessment_id)
            .join(Section, Section.id == Assessment.section_id)
            .where(
                Section.course_id == section.course_id, Assessment.kind == a.kind, Assessment.estimated_effort_hours > 0
            )
        )
        if e
    ]
    if len(ratios) >= 5:
        r = statistics.median(ratios)
        return round(
            a.estimated_effort_hours * r * 2
        ) / 2, f"Instructor estimate x median actual/estimate ({r:.2f}) for this course's {a.kind}s"
    return a.estimated_effort_hours, "Instructor estimate (not enough reported effort to adjust it)"


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
def predict_effort(db: Session, p: Principal, a: Assessment) -> dict[str, Any]:
    if not can_on_section(p, "assessment.update", section_ctx(db, a.section_id)):
        raise PermissionDenied()
    feats = ml_mod.effort_features(db, a)
    loaded = _load_active(db, "effort")
    hours = None
    mv: ModelVersion | None = None
    expl: list[dict[str, Any]] = []
    if loaded is not None:
        mv, art = loaded
        est = art["estimator"]
        X = _frame(art, feats)
        try:
            hours = max(float(est.predict(X)[0]), 0.25)
            expl = ml_mod.local_contributions(lambda d: est.predict(d), X, art["baseline_values"], LABELS)
        except PREDICT_ERRORS as exc:  # pragma: no cover
            log.warning("ml_predict_failed task=effort error=%s", type(exc).__name__)
    if mv is not None and hours is not None:
        mae = mv.metrics.get("mae")
        out = {
            "hours": round(hours, 1),
            "range": [round(max(hours - mae, 0.25), 1), round(hours + mae, 1)] if mae else None,
            "instructor_estimate": a.estimated_effort_hours,
            "method": "ml",
            "model": {"task": "effort", "version": mv.version, "algorithm": mv.algorithm, "data_label": mv.data_label},
            "basis": "Model prediction from assessment attributes",
            "disclaimer": DISCLAIMER,
        }
    else:
        mv = None
        hours, basis = _rule_effort(db, a)
        expl = []
        out = {
            "hours": hours,
            "range": None,
            "instructor_estimate": a.estimated_effort_hours,
            "method": "rule_fallback",
            "model": None,
            "basis": basis,
            "disclaimer": RULE_DISCLAIMER,
        }
    _record(db, "effort", mv, "assessment", a.id, feats, out, expl, p.id)
    db.add(
        WorkloadEstimate(
            assessment_id=a.id,
            source="ml" if mv else "rule",
            hours=out["hours"],
            model_version_id=mv.id if mv else None,
            created_by=p.id,
        )
    )
    db.flush()
    return {**out, "explanation": expl}


# ------------------------------------------------------------ model 3: forecast
def forecast_student(db: Session, student: User, weeks: int = 4, *, record: bool = True) -> dict[str, Any]:
    tz = zone(student.timezone)
    ws0 = week_start(utcnow().astimezone(tz).date())
    loaded = _load_active(db, "forecast")
    out_weeks = []
    for i in range(weeks):
        ws = ws0 + timedelta(weeks=i)
        feats = ml_mod.forecast_features(db, student, ws)
        s = week_summary(db, student, ws)
        if loaded is not None:
            mv, art = loaded
            X = _frame(art, feats)
            hours = max(float(art["estimator"]["regressor"].predict(X)[0]), 0.0)
            prob: float | None = float(art["estimator"]["classifier"].predict_proba(X)[0, 1])
            method = "ml"
        else:
            hours = feats["scheduled_hours"]
            avail = feats["available_hours"] or 1.0
            prob = None  # the rule method gives a level, not a probability
            method = "rule_fallback"
        sched = sum(d["hours"] for d in s["days"]) or 0.0
        daily = [
            {
                "date": d["date"],
                "hours": round(hours * (d["hours"] / sched), 2) if sched else round(hours / 7, 2),
            }
            for d in s["days"]
        ]
        avail = feats["available_hours"] or 1.0
        level = s["level"] if method == "rule_fallback" else _level(hours / avail)
        if record:
            _record(
                db,
                "forecast",
                loaded[0] if loaded else None,
                "student",
                student.id,
                feats,
                {"week_start": ws.isoformat(), "hours": round(hours, 2), "overload_probability": prob},
                [],
                None,
            )
        high = (prob is not None and prob >= HIGH_PRESSURE_PROB) or (prob is None and level == "overloaded")
        out_weeks.append(
            {
                "week_start": ws,
                "predicted_hours": round(hours, 1),
                "scheduled_hours": round(feats["scheduled_hours"], 1),
                "available_hours": feats["available_hours"],
                "overload_probability": round(prob, 3) if prob is not None else None,
                "level": level,
                "high_pressure": high,
                "daily": daily,
            }
        )
    active = loaded[0] if loaded else None
    return {
        "student_id": student.id,
        "method": "ml" if active else "rule_fallback",
        "model": {
            "task": "forecast",
            "version": active.version,
            "algorithm": active.algorithm,
            "data_label": active.data_label,
        }
        if active
        else None,
        "weeks": out_weeks,
        "high_pressure_weeks": [w["week_start"] for w in out_weeks if w["high_pressure"]],
        "disclaimer": DISCLAIMER if active else RULE_DISCLAIMER,
    }


# ------------------------------------------------------ model 4: estimate analysis
def estimation_analysis(
    db: Session, p: Principal, section_ids: list[uuid.UUID], min_n: int, term_id: uuid.UUID | None = None
) -> dict[str, Any]:
    """Compare instructor estimates with reported actual hours per course and
    assessment type. Groups below the small-cohort threshold are suppressed."""
    if not section_ids:
        return {"groups": [], "overall": None, "min_group_size": min_n, "calibration": None}
    stmt = (
        join_section_course(
            select(Course.code, Assessment.kind, Assessment.id, Assessment.estimated_effort_hours, EffortLog.hours)
        )
        .join(EffortLog, EffortLog.assessment_id == Assessment.id)
        .where(Section.id.in_(section_ids), Assessment.estimated_effort_hours > 0)
    )
    if term_id:
        stmt = stmt.where(Course.term_id == term_id)
    groups: dict[tuple[str, str], list[tuple[float, float]]] = defaultdict(list)
    for code, kind, _aid, est, act in db.execute(stmt):
        groups[(code, kind)].append((float(est), float(act)))
    loaded = _load_active(db, "estimation")
    out = []
    all_pairs: list[tuple[float, float]] = []
    for (code, kind), pairs in sorted(groups.items()):
        all_pairs += pairs
        n = len(pairs)
        if n < min_n:
            out.append({"course_code": code, "kind": kind, "n": n, "suppressed": True})
            continue
        ratios = [a / e for e, a in pairs]
        med_ratio = statistics.median(ratios)
        under = sum(1 for r in ratios if r > 1.1) / n
        med_est = statistics.median(e for e, _ in pairs)
        flag = med_ratio >= 1.2 and under >= 0.6
        over = med_ratio <= 0.8 and sum(1 for r in ratios if r < 0.9) / n >= 0.6
        rec = None
        if flag:
            pct = round((med_ratio - 1) * 100)
            rec = (
                f"Students report about {pct}% more time than estimated for {kind}s in {code}. "
                f"Consider estimating about {round(med_est * med_ratio * 2) / 2:g} h instead of {med_est:g} h."
            )
        elif over:
            pct = round((1 - med_ratio) * 100)
            rec = f"Estimates for {kind}s in {code} look generous; students report about {pct}% less."
        out.append(
            {
                "course_code": code,
                "kind": kind,
                "n": n,
                "suppressed": False,
                "median_estimate": round(med_est, 2),
                "median_actual": round(statistics.median(a for _, a in pairs), 2),
                "median_ratio": round(med_ratio, 3),
                "underestimated_share": round(under, 3),
                "systematic_underestimation": flag,
                "recommendation": rec,
            }
        )
    overall = None
    if len(all_pairs) >= min_n:
        r = [a / e for e, a in all_pairs]
        overall = {
            "n": len(all_pairs),
            "median_ratio": round(statistics.median(r), 3),
            "underestimated_share": round(sum(1 for x in r if x > 1.1) / len(r), 3),
        }
    calib = None
    if loaded is not None:
        mv, _ = loaded
        calib = {
            "version": mv.version,
            "data_label": mv.data_label,
            "median_actual_over_estimate_by_kind": mv.metrics.get("median_actual_over_estimate_by_kind"),
            "note": "Reference pattern learned from synthetic data; the table above uses your institution's reports.",
        }
    return {"groups": out, "overall": overall, "min_group_size": min_n, "calibration": calib}


# ------------------------------------------------------------------ monitoring


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
def drift_for(db: Session, mv: ModelVersion, days: int = 30) -> dict[str, Any]:
    since = utcnow() - timedelta(days=days)
    rows = [
        f
        for (f,) in db.execute(
            select(MLPrediction.features)
            .where(
                MLPrediction.task == mv.task,
                MLPrediction.model_version_id == mv.id,
                MLPrediction.created_at >= since,
            )
            .limit(20000)
        )
    ]
    return ml_mod.report(mv.baseline, rows)


def monitoring(db: Session) -> list[dict[str, Any]]:
    since = utcnow() - timedelta(days=7)
    out = []
    for task in ml_mod.TRAINERS:
        mv = active_version(db, task)
        counts: dict[str, int] = dict(
            db.execute(  # type: ignore[arg-type]
                select(MLPrediction.method, func.count())
                .where(MLPrediction.task == task, MLPrediction.created_at >= since)
                .group_by(MLPrediction.method)
            ).all()
        )
        total = sum(counts.values())
        out.append(
            {
                "task": task,
                "active": version_summary(mv) if mv else None,
                "predictions_7d": total,
                "fallback_share_7d": round(counts.get("rule_fallback", 0) / total, 3) if total else None,
                "drift": drift_for(db, mv) if mv else None,
                "candidates": db.scalar(
                    select(func.count()).where(ModelVersion.task == task, ModelVersion.status == "candidate")
                ),
            }
        )
    return out


def version_summary(mv: ModelVersion) -> dict[str, Any]:
    return {
        "id": mv.id,
        "task": mv.task,
        "version": mv.version,
        "algorithm": mv.algorithm,
        "status": mv.status,
        "data_label": mv.data_label,
        "metrics": mv.metrics,
        "cv": mv.cv,
        "params": mv.params,
        "importances": mv.importances,
        "feature_names": mv.feature_names,
        "training_rows": mv.training_rows,
        "test_rows": mv.test_rows,
        "artifact_sha256": mv.artifact_sha256,
        "created_at": mv.created_at,
        "activated_at": mv.activated_at,
        "notes": mv.notes,
    }


# ------------------------------------------------------- model 5: ticket triage


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
def predict_triage(
    db: Session, subject: str, description: str, *, ticket_id: uuid.UUID | None = None
) -> dict[str, Any]:
    """Suggest a category and priority for a support ticket. Staff decide; nothing changes automatically."""
    text = f"{subject} {description}".strip()
    feats = {"text": text[:2000], "length": float(len(text))}
    loaded = _load_active(db, "triage")
    out: dict[str, Any]
    if loaded is not None:
        mv, art = loaded
        try:
            X = pd.DataFrame([{"text": feats["text"], "length": feats["length"]}])
            res = {}
            for name in ("category", "priority"):
                est = art["estimator"][name]
                proba = est.predict_proba(X)[0]
                i = int(np.argmax(proba))
                res[name] = (str(est.classes_[i]), round(float(proba[i]), 3))
            out = {
                "category": res["category"][0],
                "category_confidence": res["category"][1],
                "priority": res["priority"][0],
                "priority_confidence": res["priority"][1],
                "method": "ml",
            }
        except PREDICT_ERRORS as exc:
            log.warning("ml_predict_failed task=triage error=%s", type(exc).__name__)
            loaded = None
    if loaded is None:
        low = text.lower()
        scores = {c: sum(w in low for w in words) for c, words in TRIAGE_RULES.items()}
        cat = max(scores, key=lambda c: scores[c]) if max(scores.values()) else "other"
        out = {
            "category": cat,
            "category_confidence": None,
            "priority": "urgent" if any(w in low for w in URGENT_RULES) else "normal",
            "priority_confidence": None,
            "method": "rule_fallback",
        }
    if ticket_id is not None:
        _record(
            db, "triage", loaded[0] if loaded else None, "ticket", ticket_id, {"length": feats["length"]}, out, [], None
        )
    out["disclaimer"] = DISCLAIMER if loaded else RULE_DISCLAIMER
    return out


# ------------------------------------------------------- personal models (one per user)


def _pooled(obs: list[tuple[str, float]], prior: dict[str, float], prior_all: float, tau: float) -> dict[str, Any]:
    """Partial pooling: overall person effect shrunk to the population, then each
    assessment kind shrunk to (person effect + population kind offset)."""
    n = len(obs)
    mean_all = float(np.mean([r for _, r in obs])) if obs else prior_all
    person = (n * mean_all + tau * prior_all) / (n + tau)
    by_kind: dict[str, list[float]] = defaultdict(list)
    for k, r in obs:
        by_kind[k].append(r)
    kinds = sorted(set(prior) | set(by_kind))
    out = {}
    for k in kinds:
        rs = by_kind.get(k, [])
        target = person + (prior.get(k, prior_all) - prior_all)
        mu = (len(rs) * (float(np.mean(rs)) if rs else 0.0) + tau * target) / (len(rs) + tau)
        out[k] = {"factor": round(float(np.exp(mu)), 3), "n": len(rs)}
    return {"person_factor": round(float(np.exp(person)), 3), "by_kind": out}


def _population_prior(rows: list[tuple[str, float]]) -> tuple[dict[str, float], float]:
    if not rows:
        return {}, 0.0
    allr = [r for _, r in rows]
    by: dict[str, list[float]] = defaultdict(list)
    for k, r in rows:
        by[k].append(r)
    overall = float(np.mean(allr))
    # Population kind means are themselves lightly pooled to the overall mean.
    return {k: (sum(v) + 5 * overall) / (len(v) + 5) for k, v in by.items()}, overall


def _loo(points: list[tuple[str, float, float]], prior: dict[str, float], prior_all: float) -> dict[str, Any]:
    """Leave-one-out error in hours of the personal model vs the raw estimate."""
    if len(points) < PERSONAL_MIN_N:
        return {"loo_mae_hours": None, "baseline_mae_hours": None}
    errs, base = [], []
    for i, (k, est, act) in enumerate(points):
        rest = [(kk, _log_ratio(a, e)) for j, (kk, e, a) in enumerate(points) if j != i]
        m = _pooled(rest, prior, prior_all, PERSONAL_TAU)
        f = m["by_kind"].get(k, {"factor": m["person_factor"]})["factor"]
        errs.append(abs(est * f - act))
        base.append(abs(est - act))
    return {"loo_mae_hours": round(float(np.mean(errs)), 2), "baseline_mae_hours": round(float(np.mean(base)), 2)}


def _student_points(
    db: Session, student_ids: list[uuid.UUID] | None, institution_id: uuid.UUID
) -> list[tuple[uuid.UUID, str, float, float]]:
    stmt = (
        select(EffortLog.student_id, Assessment.kind, Assessment.estimated_effort_hours, EffortLog.hours)
        .join(Assessment, Assessment.id == EffortLog.assessment_id)
        .join(User, User.id == EffortLog.student_id)
        .where(User.institution_id == institution_id, Assessment.estimated_effort_hours > 0, EffortLog.hours > 0)
    )
    if student_ids is not None:
        stmt = stmt.where(EffortLog.student_id.in_(student_ids))
    return [(sid, k, float(e), float(a)) for sid, k, e, a in db.execute(stmt.limit(50000))]


def _save_personal(
    db: Session, user: User, kind: str, n: int, params: dict[str, Any], metrics: dict[str, Any]
) -> PersonalModel:
    pm = db.scalar(select(PersonalModel).where(PersonalModel.user_id == user.id, PersonalModel.kind == kind))
    if pm is None:
        pm = PersonalModel(user_id=user.id, kind=kind, version=0)
        db.add(pm)
    pm.version = (pm.version or 0) + 1
    pm.status = "personalised" if n >= PERSONAL_MIN_N else "population_only"
    pm.n_obs, pm.params, pm.metrics, pm.trained_at = n, params, metrics, utcnow()
    db.flush()
    return pm


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
def train_personal_student(db: Session, student: User) -> PersonalModel:
    pop = _student_points(db, None, student.institution_id)
    prior, prior_all = _population_prior([(k, _log_ratio(a, e)) for sid, k, e, a in pop if sid != student.id])
    mine = [(k, e, a) for sid, k, e, a in pop if sid == student.id]
    params = _pooled([(k, _log_ratio(a, e)) for k, e, a in mine], prior, prior_all, PERSONAL_TAU)
    return _save_personal(db, student, "student_effort", len(mine), params, _loo(mine, prior, prior_all))


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
def train_personal_instructor(db: Session, instructor: User) -> PersonalModel:
    """One observation per assessment: median reported hours / the instructor's estimate."""
    from app.models.models import InstructorAssignment

    rows = db.execute(
        select(
            InstructorAssignment.instructor_id,
            Assessment.id,
            Assessment.kind,
            Assessment.estimated_effort_hours,
            EffortLog.hours,
        )
        .join(Assessment, Assessment.section_id == InstructorAssignment.section_id)
        .join(EffortLog, EffortLog.assessment_id == Assessment.id)
        .join(User, User.id == InstructorAssignment.instructor_id)
        .where(User.institution_id == instructor.institution_id, Assessment.estimated_effort_hours > 0)
        .limit(50000)
    ).all()
    per: dict[tuple[uuid.UUID, uuid.UUID], dict[str, Any]] = {}
    for iid, aid, kind, est, act in rows:
        d = per.setdefault((iid, aid), {"kind": kind, "est": float(est), "acts": []})
        d["acts"].append(float(act))
    points = [
        (iid, d["kind"], d["est"], float(statistics.median(d["acts"])))
        for (iid, _), d in per.items()
        if len(d["acts"]) >= 2
    ]
    prior, prior_all = _population_prior([(k, _log_ratio(a, e)) for iid, k, e, a in points if iid != instructor.id])
    mine = [(k, e, a) for iid, k, e, a in points if iid == instructor.id]
    params = _pooled([(k, _log_ratio(a, e)) for k, e, a in mine], prior, prior_all, PERSONAL_TAU)
    return _save_personal(db, instructor, "instructor_estimate", len(mine), params, _loo(mine, prior, prior_all))


PERSONAL_TRAINERS = {"student_effort": train_personal_student, "instructor_estimate": train_personal_instructor}


def personal_model(db: Session, user: User, kind: str, *, refresh: bool = False) -> PersonalModel:
    pm = db.scalar(select(PersonalModel).where(PersonalModel.user_id == user.id, PersonalModel.kind == kind))
    if refresh or pm is None or pm.trained_at < utcnow() - PERSONAL_MAX_AGE:
        pm = PERSONAL_TRAINERS[kind](db, user)
    return pm


def personal_out(pm: PersonalModel) -> dict[str, Any]:
    return {
        "kind": pm.kind,
        "version": pm.version,
        "status": pm.status,
        "n_obs": pm.n_obs,
        "params": pm.params,
        "metrics": pm.metrics,
        "trained_at": pm.trained_at,
        "note": (
            f"Fitted to your own history ({pm.n_obs} data points), "
            "pulled towards everyone else's where you have little data."
            if pm.status == "personalised"
            else f"Not enough of your own history yet ({pm.n_obs} of {PERSONAL_MIN_N} needed): "
            "showing the population pattern."
        ),
    }


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
def train_all_personal(db: Session, institution_id: uuid.UUID | None = None) -> dict[str, int]:
    """Nightly: refit every active student's and instructor's personal model."""
    from app.models.models import Role, UserRole

    counts = dict.fromkeys(PERSONAL_TRAINERS, 0)
    for role_key, kind in PERSONAL_FOR_ROLE.items():
        stmt = (
            select(User)
            .join(UserRole, UserRole.user_id == User.id)
            .join(Role, Role.id == UserRole.role_id)
            .where(Role.key == role_key, User.status == "active")
            .distinct()
        )
        if institution_id:
            stmt = stmt.where(User.institution_id == institution_id)
        for u in db.scalars(stmt.limit(20000)):
            PERSONAL_TRAINERS[kind](db, u)
            counts[kind] += 1
    return counts


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
def _insight_student(db: Session, p: Principal) -> dict[str, Any]:
    me = p.user
    fc = forecast_student(db, me, 3, record=False)
    pm = personal_model(db, me, "student_effort")
    items: list[dict[str, Any]] = [
        {
            "label": f"Week of {w['week_start']:%d %b}",
            "value": f"{w['predicted_hours']} h",
            "detail": f"overload chance {_pct(w['overload_probability'])}"
            if w["overload_probability"] is not None
            else f"level: {w['level']}",
            "probability": w["overload_probability"],
            "level": "high" if w["high_pressure"] else "low",
        }
        for w in fc["weeks"]
    ]
    upcoming = dashboard(db, me)["next_7_days"][:4]
    whose = "your" if pm.status == "personalised" else "typical"
    for it in upcoming:
        a = db.get(Assessment, uuid.UUID(it["id"])) if it.get("source") == "assessment" else None
        est = float(a.estimated_effort_hours) if a and a.estimated_effort_hours else None
        if est is None or a is None:
            continue
        f = pm.params["by_kind"].get(a.kind, {"factor": pm.params["person_factor"]})["factor"]
        items.append(
            {
                "label": a.title,
                "value": f"~{round(est * f, 1)} h for you",
                "detail": f"estimate {est:g} h × {whose} {a.kind} factor {f:.2f}",
                "level": "medium" if f > 1.15 else "low",
            }
        )
    high = [w for w in fc["weeks"] if w["high_pressure"]]
    summary = (
        f"Week of {high[0]['week_start']:%d %b} looks heavy. Start early on the items below."
        if high
        else "No overloaded week predicted in the next three weeks."
    )
    card = _ml_card(
        db,
        "student",
        "Your forecast and personal estimates",
        summary,
        items,
        task="forecast",
        personal=pm,
        method="mixed",
    )
    return card


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
def _insight_instructor(db: Session, p: Principal) -> dict[str, Any]:
    pm = personal_model(db, p.user, "instructor_estimate")
    items = [
        {
            "label": f"Your {kind} estimates",
            "value": f"× {v['factor']:.2f}",
            "detail": f"students report {'more' if v['factor'] > 1 else 'less'} time than estimated "
            f"({v['n']} of your assessments)",
            "level": "high"
            if v["factor"] >= 1.3 or v["factor"] <= 0.7
            else "medium"
            if abs(v["factor"] - 1) >= 0.15
            else "low",
        }
        for kind, v in sorted(pm.params.get("by_kind", {}).items(), key=lambda kv: -abs(kv[1]["factor"] - 1))[:4]
    ]
    secs = _instructor_sections(db, p)
    students = _students_in(db, secs)
    risk = _suppress(_risk_counts(db, students), len(students), _min_n(db, p))
    if not risk.get("suppressed"):
        counts = risk
        items.append(
            {
                "label": "Students in your sections at high risk",
                "value": str(counts.get("high", 0)),
                "detail": f"{counts.get('medium', 0)} medium · {counts.get('low', 0)} low (aggregate only)",
                "level": "high" if counts.get("high", 0) else "low",
            }
        )
    worst = max(pm.params.get("by_kind", {}).items(), key=lambda kv: kv[1]["factor"], default=None)
    summary = (
        f"Students report about {worst[1]['factor']:.2f}× your estimate for {worst[0]}s; "
        "consider raising those estimates."
        if worst and worst[1]["factor"] >= 1.15
        else "Your estimates are close to what students report."
    )
    return _ml_card(
        db,
        "instructor",
        "Estimate calibration and section risk",
        summary,
        items,
        task="risk",
        personal=pm,
        method="mixed",
    )


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
def _insight_head(db: Session, p: Principal) -> dict[str, Any]:
    from app.controllers.permissions import section_ids_stmt

    secs = list(db.scalars(section_ids_stmt(p, "analytics.read")))
    min_n = _min_n(db, p)
    est = estimation_analysis(db, p, secs, min_n)
    items = [
        {
            "label": f"{g['course_code']} {g['kind']}s",
            "value": f"× {g['median_ratio']:.2f}",
            "detail": f"reported / estimated hours (n={g['n']})",
            "level": "high" if g["median_ratio"] >= 1.3 else "medium" if g["median_ratio"] >= 1.15 else "low",
        }
        for g in sorted(
            [g for g in est["groups"] if not g.get("suppressed") and g.get("median_ratio")],
            key=lambda g: -g["median_ratio"],
        )[:4]
    ]
    students = _students_in(db, secs)
    risk = _suppress(_risk_counts(db, students), len(students), min_n)
    if not risk.get("suppressed"):
        c = {k: int(risk.get(k, 0)) for k in ("low", "medium", "high")}
        total = max(sum(c.values()), 1)
        items.append(
            {
                "label": "Department students at high risk",
                "value": _pct(c.get("high", 0) / total),
                "detail": f"{c.get('high', 0)} of {total} (aggregate)",
                "level": "medium",
            }
        )
    summary = (
        f"{items[0]['label']} take about {items[0]['value'].lstrip('× ')}× the estimate."
        if items and items[0]["value"].startswith("×")
        else "Not enough reported effort yet to compare with estimates."
    )
    return _ml_card(db, "department_head", "Estimate accuracy and risk (department)", summary, items, task="estimation")


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
def _insight_advisor(db: Session, p: Principal) -> dict[str, Any]:
    ids = assigned_student_ids(db, p.id)
    scores = latest_scores(db, ids)
    users = {u.id: u for u in db.scalars(select(User).where(User.id.in_(ids)))} if ids else {}
    ranked = sorted(
        scores.items(),
        key=lambda kv: -(kv[1].probability_high or {"high": 3, "medium": 2, "low": 1}.get(kv[1].level, 0) / 3),
    )
    items = []
    for sid, sc in ranked[:5]:
        u = users.get(sid)
        if u is None:
            continue
        reasons = ml_mod.plain_risk_reasons(sc.reasons)
        items.append(
            {
                "label": u.full_name,
                "value": sc.level,
                "detail": " · ".join(reasons) or "No single factor stands out",
                "probability": sc.probability_high,
                "level": sc.level,
                "link": f"/advising/{sid}",
            }
        )
    n_high = sum(1 for sc in scores.values() if sc.level == "high")
    summary = f"{n_high} of your {len(ids)} advisees are at high risk." if ids else "You have no assigned advisees."
    return _ml_card(db, "advisor", "Who to check in with", summary, items, task="risk")


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
def _insight_helpdesk(db: Session, p: Principal) -> dict[str, Any]:
    from app.models.models import SupportTicket

    tickets = db.scalars(
        select(SupportTicket)
        .where(
            SupportTicket.institution_id == p.institution_id,
            SupportTicket.status.in_(("open", "in_progress", "waiting")),
        )
        .order_by(SupportTicket.created_at.desc())
        .limit(25)
    ).all()
    order = {"low": 0, "normal": 1, "high": 2, "urgent": 3}
    items = []
    for t in tickets:
        sug = predict_triage(db, t.subject, t.description)
        bump = order[sug["priority"]] > order.get(t.priority, 1)
        recat = sug["category"] != t.category and t.category == "other"
        if bump or recat:
            items.append(
                {
                    "label": t.subject[:80],
                    "value": f"{sug['priority']} · {sug['category']}",
                    "detail": f"currently {t.priority} · {t.category}"
                    + (f" · confidence {_pct(sug['priority_confidence'])}" if sug["priority_confidence"] else ""),
                    "level": "high" if sug["priority"] == "urgent" else "medium",
                    "link": f"/support/{t.id}",
                }
            )
    summary = (
        f"{len(items)} of {len(tickets)} open tickets may need a different priority or category."
        if tickets
        else "No open tickets."
    )
    return _ml_card(db, "support", "Ticket triage suggestions", summary, items[:8], task="triage")


# ------------------------------------------------------- role models 6-10 (one per role)
# Each role card below uses its own dedicated model. With no active (validated) version, the documented
# rule in ml.py answers and the card says "Rules". Outputs are suggestions for people; nothing changes
# automatically (no grade, deadline, exam date or account is altered by a prediction).


def ml_scores(db: Session, task: str, rows: list[dict[str, Any]]) -> tuple[list[float] | None, ModelVersion | None]:
    """Score many feature rows with the active model for `task`.

    Returns (scores, version), or (None, None) when no validated model is active or the artifact
    is refused. Regression tasks return predictions, classifiers P(positive), the anomaly task a
    score where higher means more unusual."""
    if not rows:
        return [], None
    loaded = _load_active(db, task)
    if loaded is None:
        return None, None
    mv, art = loaded
    est = art["estimator"]
    X = pd.concat([_frame(art, r) for r in rows], ignore_index=True)
    try:
        if task == "login_anomaly":
            vals = (-est.decision_function(X)).tolist()
        elif hasattr(est, "predict_proba"):
            vals = est.predict_proba(X)[:, 1].tolist()
        else:
            vals = np.clip(est.predict(X), 0, None).tolist()
    except PREDICT_ERRORS as exc:
        log.warning("ml_predict_failed task=%s error=%s", task, type(exc).__name__)
        return None, None
    return [float(v) for v in vals], mv


def _record_recent(
    db: Session,
    task: str,
    mv: ModelVersion | None,
    subject_type: str,
    subject_id: uuid.UUID,
    feats: dict[str, Any],
    output: dict[str, Any],
) -> None:
    """Record a card prediction for monitoring/drift at most once per subject every few hours,
    so dashboard refreshes don't flood the prediction log."""
    since = utcnow() - RECORD_DEDUP
    exists = db.scalar(
        select(MLPrediction.id)
        .where(MLPrediction.task == task, MLPrediction.subject_id == subject_id, MLPrediction.created_at >= since)
        .limit(1)
    )
    if exists is None:
        _record(db, task, mv, subject_type, subject_id, feats, output, [], None)


# ---- model 6: grading time (TA)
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
    return ml_mod.GRADING_BASE_MIN.get(str(f["kind"]), 12.0) * (0.5 + f["max_marks"] / 100) + 6 * f["has_file"]


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
def _insight_ta(db: Session, p: Principal) -> dict[str, Any]:
    from app.controllers.permissions import section_ids_stmt

    secs = list(db.scalars(section_ids_stmt(p, "submission.read")))
    rows = (
        db.execute(
            select(Submission, Assessment)
            .join(Assessment, Assessment.id == Submission.assessment_id)
            .outerjoin(Grade, Grade.submission_id == Submission.id)
            .where(Assessment.section_id.in_(secs), Grade.id.is_(None))
            .order_by(Assessment.due_at)
            .limit(500)
        ).all()
        if secs
        else []
    )
    feats = [grading_features(a, s) for s, a in rows]
    scores, mv = ml_scores(db, "grading", feats)
    minutes = scores if scores is not None else [grading_rule(f) for f in feats]
    by_a: dict[uuid.UUID, dict[str, Any]] = {}
    for i, ((s, a), f, m) in enumerate(zip(rows, feats, minutes, strict=True)):
        g = by_a.setdefault(a.id, {"a": a, "n": 0, "min": 0.0})
        g["n"] += 1
        g["min"] += m
        if i < 20:  # a sample is enough for monitoring and drift
            _record_recent(db, "grading", mv, "submission", s.id, f, {"minutes": round(m, 1)})
    items = []
    for g in list(by_a.values())[:8]:
        a = g["a"]
        each = g["min"] / g["n"]
        items.append(
            {
                "label": a.title,
                "value": f"~{g['min'] / 60:.1f} h",
                "detail": f"{g['n']} to mark · ~{each:.0f} min each · due {a.due_at:%d %b}",
                "level": _band(g["min"] / 60, 3, 1),
                "link": f"/assessments/{a.id}",
            }
        )
    total = sum(minutes) / 60
    summary = (
        f"About {total:.1f} hours of marking waiting across {len(rows)} submissions."
        if rows
        else "Nothing waiting to be marked."
    )
    return _ml_card(db, "teaching_assistant", "Your grading queue", summary, items, task="grading")


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
def _insight_coordinator(db: Session, p: Principal) -> dict[str, Any]:
    from app.controllers.permissions import section_ids_stmt

    secs = list(db.scalars(section_ids_stmt(p, "workload.read")))
    now = utcnow()
    upcoming = (
        list(
            db.scalars(
                select(Assessment)
                .where(
                    Assessment.section_id.in_(secs),
                    Assessment.state == "published",
                    Assessment.due_at >= now,
                    Assessment.due_at < now + timedelta(days=28),
                )
                .order_by(Assessment.due_at)
                .limit(15)
            )
        )
        if secs
        else []
    )
    tz = _inst_zone(db, p.institution_id)
    cache: dict[Any, Any] = {}
    pairs = [extension_demand_features(db, a, tz, cache) for a in upcoming]
    feats = [f for f, _ in pairs]
    scores, mv = ml_scores(db, "extension_demand", feats)
    rates = scores if scores is not None else [extension_demand_rule(f) for f in feats]
    ranked = sorted(zip(upcoming, pairs, rates, strict=True), key=lambda t: -t[2] * t[1][1])
    items = []
    for a, (f, n), rate in ranked[:8]:
        expected = rate * n / 100
        _record_recent(db, "extension_demand", mv, "assessment", a.id, f, {"rate_per_100": round(rate, 2)})
        items.append(
            {
                "label": a.title,
                "value": "<1 request"
                if expected < 0.5
                else f"~{expected:.0f} request{'s' if round(expected) != 1 else ''}",
                "detail": f"{rate:.0f} per 100 students · {n} enrolled · due {a.due_at.astimezone(tz):%d %b}"
                + (f" · {f['majors_same_week']:.1f} other majors that week" if f["majors_same_week"] >= 0.5 else ""),
                "level": _band(rate, 10, 5),
                "link": f"/assessments/{a.id}",
            }
        )
    busiest = ranked[0] if ranked else None
    summary = (
        f"Most extension requests expected for {busiest[0].title} (~{busiest[2] * busiest[1][1] / 100:.0f}). "
        "Consider moving deadlines out of crowded weeks."
        if busiest and busiest[2] >= 5
        else "No unusual extension demand expected in the next four weeks."
        if upcoming
        else "No published deadlines in the next four weeks."
    )
    return _ml_card(db, "coordinator", "Expected extension requests", summary, items, task="extension_demand")


# ---- model 8: week pressure (guardian), guardian-visible fields only
def week_pressure_features(db: Session, student: User, week: date) -> dict[str, Any]:
    tz = zone(student.timezone)
    start = datetime.combine(week, datetime.min.time(), tzinfo=tz)
    end = start + timedelta(days=7)
    items = [i for i in student_items(db, student, start, end) if start <= i.due_at < end]
    s = week_summary(db, student, week)
    return {
        "deadlines": float(len(items)),
        "majors": float(sum(1 for i in items if i.major)),
        "exams": float(sum(1 for i in items if i.kind == "exam")),
        "scheduled_hours": float(s["hours"]),
        "courses_with_work": float(len({i.course_code for i in items})),
        "busy_days": float(len({i.due_at.astimezone(tz).date() for i in items})),
    }


def week_pressure_rule(f: dict[str, Any]) -> float:
    return min(1.0, f["scheduled_hours"] / 30 + 0.1 * f["exams"])


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
def _insight_guardian(db: Session, p: Principal) -> dict[str, Any]:
    from app.controllers.permissions import guardian_fields

    items = []
    mv_used: ModelVersion | None = None
    for link in db.scalars(active_guardian_links(p.id)):
        fields = guardian_fields(db, p, link.student_id) or set()
        s = db.get(User, link.student_id)
        if s is None or "workload_level" not in fields:
            continue
        today = utcnow().astimezone(zone(s.timezone)).date()
        weeks = [workload_math.week_start(today) + timedelta(days=7 * i) for i in range(4)]
        feats = [week_pressure_features(db, s, w) for w in weeks]
        scores, mv = ml_scores(db, "week_pressure", feats)
        probs = scores if scores is not None else [week_pressure_rule(f) for f in feats]
        mv_used = mv_used or mv
        _record_recent(db, "week_pressure", mv, "student", s.id, feats[0], {"p_high": round(probs[0], 3)})
        busy = [(w, pr) for w, pr in zip(weeks, probs, strict=True) if pr >= 0.5]
        label = {"high": "very busy", "medium": "busy", "low": "calm"}
        nxt = busy[0] if busy else None
        items.append(
            {
                "label": s.full_name,
                "value": f"{len(busy)} busy week{'s' if len(busy) != 1 else ''}",
                "detail": (
                    f"next: week of {nxt[0]:%d %b} ({label[_band(nxt[1], 0.75, 0.5)]})"
                    if nxt
                    else f"next four weeks look {label[_band(max(probs), 0.75, 0.5)]}"
                ),
                "level": _band(max(probs), 0.75, 0.5),
            }
        )
    summary = (
        "How busy the coming weeks look, from deadlines and workload your student shares. "
        "Grades and risk are never used or shown."
        if items
        else "Your student hasn't shared their workload level."
    )
    return _ml_card(db, "parent", "Busy weeks ahead", summary, items, task="week_pressure")


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
def _insight_registrar(db: Session, p: Principal) -> dict[str, Any]:
    from app.models.models import Holiday, Term

    tz = _inst_zone(db, p.institution_id)
    today = utcnow().astimezone(tz).date()
    calendar = _exam_calendar(db, p.institution_id, tz, today - timedelta(days=7), today + timedelta(days=75))
    upcoming = sorted([e for e in calendar if e["day"] >= today], key=lambda e: e["day"])[:10]
    holidays = set(db.scalars(select(Holiday.day).where(Holiday.institution_id == p.institution_id)))
    term = db.scalar(
        select(Term)
        .where(Term.institution_id == p.institution_id, Term.start_date <= today, Term.end_date >= today)
        .limit(1)
    )
    term_end = term.end_date if term else None
    hours_cache: dict[Any, float] = {}

    def week_hours(students: set[uuid.UUID], day: date) -> float:
        ws = workload_math.week_start(day)
        vals = []
        for sid in sorted(students)[:6]:
            if (sid, ws) not in hours_cache:
                u = db.get(User, sid)
                hours_cache[(sid, ws)] = float(week_summary(db, u, ws)["hours"]) if u else 0.0
            vals.append(hours_cache[(sid, ws)])
        return float(np.mean(vals)) if vals else 0.0

    items = []
    flagged = 0
    for e in upcoming:
        options = [e["day"]] + [
            e["day"] + timedelta(days=k)
            for k in (-3, -2, -1, 1, 2, 3, 4)
            if (e["day"] + timedelta(days=k)).weekday() < 5
            and e["day"] + timedelta(days=k) > today
            and e["day"] + timedelta(days=k) not in holidays
        ]
        feats = [exam_slot_features(e, d, calendar, term_end, week_hours(e["students"], d)) for d in options]
        scores, mv = ml_scores(db, "exam_slot", feats)
        probs = scores if scores is not None else [exam_slot_rule(f) for f in feats]
        _record_recent(db, "exam_slot", mv, "assessment", e["a"].id, feats[0], {"p_conflict": round(probs[0], 3)})
        best_i = int(np.argmin(probs))
        cur = probs[0]
        flagged += cur >= 0.5
        better = best_i != 0 and probs[best_i] <= cur - 0.1
        items.append(
            {
                "label": f"{e['a'].title} · {e['day']:%a %d %b}",
                "value": f"{round(cur * 100)}% clash risk",
                "detail": (
                    f"better: {options[best_i]:%a %d %b} ({round(probs[best_i] * 100)}%)"
                    if better
                    else f"{round(feats[0]['same_day_overlap'] * 100)}% of its students have another exam that day"
                    if feats[0]["same_day_overlap"] > 0
                    else "no better nearby day"
                ),
                "level": _band(cur, 0.6, 0.35),
                "link": "/exams",
            }
        )
    items.sort(key=lambda it: {"high": 0, "medium": 1, "low": 2}[it["level"]])
    summary = (
        f"{flagged} of {len(upcoming)} upcoming exams are likely to cause clashes; suggested days are shown."
        if flagged
        else f"None of the {len(upcoming)} upcoming exams looks likely to cause clashes."
        if upcoming
        else "No exams in the next ten weeks."
    )
    return _ml_card(db, "registrar", "Exam slot advisor", summary, items[:8], task="exam_slot")


# ---- model 10: unusual sign-in activity (admin)


def login_activity_rows(db: Session, institution_id: uuid.UUID, days: int = 7) -> list[dict[str, Any]]:
    """Per account-day sign-in features from the audit log (accounts only; unknown emails have no account)."""
    tz = _inst_zone(db, institution_id)
    now = utcnow()
    since = now - timedelta(days=days)
    history_since = since - timedelta(days=30)
    events = db.execute(
        select(AuditEvent.actor_id, AuditEvent.action, AuditEvent.ip, AuditEvent.at)
        .where(
            AuditEvent.institution_id == institution_id,
            AuditEvent.actor_id.is_not(None),
            AuditEvent.action.in_(ANOMALY_ACTIONS),
            AuditEvent.at >= history_since,
        )
        .order_by(AuditEvent.at)
        .limit(200000)
    ).all()
    known: dict[Any, dict[str, datetime]] = defaultdict(dict)  # user -> ip -> last successful sign-in
    acc: dict[tuple[Any, date], dict[str, Any]] = {}
    for uid, action, ip, at in events:
        if at >= since:
            day = at.astimezone(tz).date()
            r = acc.setdefault(
                (uid, day),
                {"failed": 0, "ok": 0, "mfa": 0, "reset": 0, "ips": set(), "new": set(), "night": 0, "n": 0},
            )
            r["n"] += 1
            r["night"] += at.astimezone(tz).hour < 5
            if ip:
                r["ips"].add(ip)
                last = known[uid].get(ip)
                if last is None or last < at - timedelta(days=30):
                    r["new"].add(ip)
            r["failed"] += action == "auth.login_failed"
            r["ok"] += action == "auth.login_succeeded"
            r["mfa"] += action == "auth.mfa_failed"
            r["reset"] += action == "auth.password_reset_requested"
        if action == "auth.login_succeeded" and ip:
            known[uid][ip] = at
    out = []
    for (uid, day), r in acc.items():
        out.append(
            {
                "user_id": uid,
                "day": day,
                "features": {
                    "failed_logins": float(r["failed"]),
                    "successful_logins": float(r["ok"]),
                    "distinct_ips": float(len(r["ips"])),
                    "new_ips": float(len(r["new"])),
                    "night_share": r["night"] / r["n"] if r["n"] else 0.0,
                    "mfa_failures": float(r["mfa"]),
                    "reset_requests": float(r["reset"]),
                },
            }
        )
    return out


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
def _insight_admin(db: Session, p: Principal) -> dict[str, Any]:
    rows = login_activity_rows(db, p.institution_id)
    feats = [r["features"] for r in rows]
    scores, mv = ml_scores(db, "login_anomaly", feats)
    if scores is not None and mv is not None:
        # score = -decision_function: above 0 means the model's alert threshold (chosen in training) is crossed
        flagged = [(r, s) for r, s in zip(rows, scores, strict=True) if s > 0]
    else:
        rule = ml_mod.anomaly_rule(pd.DataFrame(feats)) if feats else []
        flagged = [(r, float(s)) for r, s in zip(rows, rule, strict=True) if s >= 0.5]
    flagged.sort(key=lambda t: -t[1])
    names = (
        {u.id: u.full_name for u in db.scalars(select(User).where(User.id.in_([r["user_id"] for r, _ in flagged])))}
        if flagged
        else {}
    )
    items = []
    for r, s in flagged[:8]:
        _record_recent(db, "login_anomaly", mv, "user", r["user_id"], r["features"], {"score": round(s, 4)})
        items.append(
            {
                "label": f"{names.get(r['user_id'], 'Account')} · {r['day']:%a %d %b}",
                "value": "review",
                "detail": _anomaly_reasons(r["features"]),
                "level": "high",
                "link": "/admin/audit",
            }
        )
    health = monitoring(db)
    active = sum(1 for h in health if h["active"])
    summary = (
        f"{len(flagged)} unusual account-day{'s' if len(flagged) != 1 else ''} in the last 7 days "
        f"({len(rows)} checked). Review them in the audit log; nothing is locked automatically. "
        if rows
        else "No sign-in activity in the last 7 days. "
    ) + f"Models: {active} of {len(health)} active."
    return _ml_card(db, "admin", "Unusual sign-in activity", summary, items, task="login_anomaly")


INSIGHT_BUILDERS = {
    "student": _insight_student,
    "instructor": _insight_instructor,
    "teaching_assistant": _insight_ta,
    "coordinator": _insight_coordinator,
    "department_head": _insight_head,
    "advisor": _insight_advisor,
    "parent": _insight_guardian,
    "registrar": _insight_registrar,
    "admin": _insight_admin,
    "support": _insight_helpdesk,
}


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
def insights(db: Session, p: Principal, role: str) -> dict[str, Any]:
    if role not in available(p):
        raise PermissionDenied("This insight belongs to a role you don't hold.")
    return INSIGHT_BUILDERS[role](db, p)


# ------------------------------------------------------------------- per-role ML predictions (web UI)


def _provenance(db: Session, task: str) -> dict[str, Any]:
    mv = active_version(db, task)
    if mv is None:
        return {
            "name": UI_TASK_TITLES.get(task, task) + " (rule fallback)",
            "task": task,
            "algorithm": "rules",
            "features": [],
            "metrics": {},
            "trainedAt": None,
            "version": None,
            "dataLabel": None,
            "method": "rule_fallback",
        }
    flat = {k: v for k, v in (mv.metrics or {}).items() if isinstance(v, int | float) and not isinstance(v, bool)}
    return {
        "name": UI_TASK_TITLES.get(task, task),
        "task": task,
        "algorithm": mv.algorithm,
        "features": list(mv.feature_names or []),
        "metrics": flat,
        "trainedAt": _iso(mv.activated_at or mv.created_at),
        "version": mv.version,
        "dataLabel": mv.data_label,
        "method": "ml",
    }


def _scores(db: Session, task: str, feats: list[dict[str, Any]], rule: Any) -> list[float]:
    vals, _mv = ml_scores(db, task, feats)
    return vals if vals is not None else [float(rule(f)) for f in feats]


def _pred_student(db: Session, p: Principal) -> dict[str, Any]:
    me, now = p.user, utcnow()
    prefs = _workload_prefs(db, me.id)
    week = week_summary(db, me)
    overdue = sum(1 for x in ui_assignments(db, p) if x["status"] == "overdue")
    rows, feats = [], []
    for x in ui_assignments(db, p):
        if x["status"] != "pending":
            continue
        a = db.get(Assessment, uuid.UUID(x["id"]))
        if a is None:
            continue
        logged = (
            float(
                db.scalar(
                    select(func.coalesce(func.sum(TimeEntry.accumulated_seconds), 0)).where(
                        TimeEntry.student_id == me.id, TimeEntry.assessment_id == a.id
                    )
                )
                or 0
            )
            / 3600
        )
        est = float(a.estimated_effort_hours) or 1.0
        feats.append(
            {
                "days_until": max(0.0, (datetime.fromisoformat(x["dueAt"]) - now).total_seconds() / 86400),
                "est_hours": est,
                "weekly_load": float(week["hours"]),
                "capacity": float(prefs.available_hours_per_week),
                "overdue": float(overdue),
                "progress": min(1.0, logged / est),
                "attendance": _attendance_pct(db, a.section_id, me.id) or 85.0,
                "kind": a.kind,
            }
        )
        rows.append(x)
    probs = _scores(db, "deadline_miss", feats, lambda f: ml_mod.deadline_miss_rule(pd.DataFrame([f]))[0])
    at_risk = sorted(
        [
            {
                "assignmentId": r["id"],
                "title": r["title"],
                "courseCode": r["courseCode"],
                "dueAt": r["dueAt"],
                "missRisk": round(pr, 3),
            }
            for r, pr in zip(rows, probs, strict=True)
        ],
        key=lambda r: -r["missRisk"],
    )
    nxt = sorted(at_risk, key=lambda r: r["dueAt"])[:3]
    overall = round(max((r["missRisk"] for r in nxt), default=0.0), 3)
    fc = forecast_student(db, me, 1, record=False)["weeks"]
    daily = round(float(fc[0]["predicted_hours"]) / 7, 1) if fc else round(float(week["hours"]) / 7, 1)
    top = at_risk[0] if at_risk else None
    return {
        "overallMissRisk": overall,
        "riskBand": _band3(overall),
        "assignmentsAtRisk": at_risk[:8],
        "recommendedDailyHours": daily,
        "summary": f"{top['title']} has the highest miss risk ({round(top['missRisk'] * 100)}%). Start it first."
        if top and top["missRisk"] >= 0.25
        else "No upcoming deadline looks likely to be missed.",
    }


def _pred_grader(db: Session, p: Principal) -> dict[str, Any]:
    queue = [g for g in ui_grading_queue(db, p) if g["status"] == "ungraded"][:60]
    feats = []
    for g in queue:
        a, s = db.get(Assessment, uuid.UUID(g["assignmentId"])), db.get(Submission, uuid.UUID(g["submissionId"]))
        feats.append(grading_features(a, s))  # type: ignore[arg-type]
    mins = _scores(db, "grading", feats, grading_rule)
    items = [{**g, "predictedMinutes": round(m)} for g, m in zip(queue, mins, strict=True)]
    # Teaching assistants grade but hold neither risk.read nor student.read_assigned: they still get the
    # grading-time forecast, just without the named at-risk list (which would otherwise 403 the whole call).
    can_see_risk = p.has("risk.read") or p.has("student.read_assigned")
    risk = [r for r in ui_students_at_risk(db, p) if r["riskLevel"] in ("high", "critical")] if can_see_risk else []
    total = round(sum(mins) / 60, 1)
    return {
        "gradingQueue": sorted(items, key=lambda g: -g["predictedMinutes"]),
        "totalGradingHours": total,
        "atRiskStudents": [{"id": r["id"], "name": r["name"], "riskLevel": r["riskLevel"]} for r in risk],
        "summary": f"About {total} h of marking for {len(items)} ungraded submissions."
        if items
        else "Nothing waiting to be graded.",
    }


def _pred_coordinator(db: Session, p: Principal) -> dict[str, Any]:
    secs = _coordinator_sections(db, p)
    tz = zone(p.user.timezone)
    today = utcnow().astimezone(tz).date()
    term = current_term(db, p.institution_id)
    w_min = float(get_setting(db, p.institution_id, "clash.major_weight_min"))
    start = datetime.combine(today, time(0), tzinfo=tz)
    due = _deadlines_in(db, secs, start - timedelta(days=1), start + timedelta(days=15))
    feats, days = [], []
    for k in range(14):
        d = today + timedelta(days=k)
        same = [a for a, _ in due if a.due_at.astimezone(tz).date() == d]
        near = [a for a, _ in due if abs((a.due_at.astimezone(tz).date() - d).days) <= 1]
        feats.append(
            {
                "due_count": float(len(same)),
                "majors_due": float(sum(float(a.weight) >= w_min for a in same)),
                "exams_due": float(sum(a.kind == "exam" for a in same)),
                "total_hours": float(sum(a.estimated_effort_hours for a in near)),
                "week_of_term": float((d - term.start_date).days // 7 + 1) if term else 8.0,
                "weekday": ml_mod.WEEKDAYS[d.weekday()],
            }
        )
        days.append(d)
    probs = _scores(db, "clash_day", feats, lambda f: ml_mod.clash_day_rule(pd.DataFrame([f]))[0])
    out = [
        {
            "date": d.isoformat(),
            "clashProbability": round(pr, 3),
            "deadlines": int(f["due_count"]),
            "band": "critical" if pr >= 0.75 else "high" if pr >= 0.5 else "medium" if pr >= 0.25 else "low",
        }
        for d, f, pr in zip(days, feats, probs, strict=True)
    ]
    high = [x for x in out if x["band"] in ("high", "critical")]
    return {
        "clashForecast": out,
        "highRiskDays": high,
        "summary": f"{len(high)} day(s) in the next two weeks are likely to overload the cohort."
        if high
        else "No high-risk clash days in the next two weeks.",
    }


def _pred_head(db: Session, p: Principal) -> dict[str, Any]:
    if not p.has("analytics.read"):
        raise PermissionDenied()
    f = _analytics_filters(120)
    secs = scoped_sections(db, p, f)
    risk = risk_list(db, p, f, cap="analytics.read")
    at_risk = {r["student_id"] for r in risk["students"] if r["level"] in ("elevated", "high")}
    rows, feats = [], []
    now = utcnow()
    for sec in db.scalars(select(Section).where(Section.id.in_(secs))):
        enrolled = [str(i) for i in section_students(db, sec.id)]
        if not enrolled:
            continue
        past = db.execute(
            select(Assessment.id, Assessment.estimated_effort_hours).where(
                Assessment.section_id == sec.id, Assessment.state == "published", Assessment.due_at < now
            )
        ).all()
        subs = (
            db.execute(
                select(Submission.is_late)
                .join(Assessment, Assessment.id == Submission.assessment_id)
                .where(Assessment.section_id == sec.id, Assessment.due_at < now)
            )
            .scalars()
            .all()
        )
        expected = len(past) * len(enrolled)
        missing = max(0, expected - len(subs)) / expected if expected else 0.0
        weeks = max(1.0, ((sec.course.term.end_date - sec.course.term.start_date).days) / 7)
        total_h = float(
            db.scalar(
                select(func.coalesce(func.sum(Assessment.estimated_effort_hours), 0)).where(
                    Assessment.section_id == sec.id, Assessment.state == "published"
                )
            )
            or 0
        )
        feats.append(
            {
                "prior_avg": _score_pct(db, sec.id, None) or 70.0,
                "late_rate": (sum(subs) / len(subs)) if subs else 0.0,
                "missing_rate": missing,
                "weekly_hours": total_h / weeks,
                "attendance": _attendance_pct(db, sec.id, None) or 85.0,
                "class_size": float(len(enrolled)),
            }
        )
        rows.append((sec, enrolled, missing))
    preds = _scores(db, "course_performance", feats, lambda f: f["prior_avg"])
    out = [
        {
            "courseCode": sec.course.code,
            "courseName": sec.course.title,
            "predictedAverage": round(pr, 1),
            "currentAverage": round(f["prior_avg"], 1),
            "predictedCompletion": round(100 * (1 - miss)),
            "predictedAtRiskShare": round(sum(1 for s in enr if s in at_risk) / len(enr), 3),
        }
        for (sec, enr, miss), f, pr in zip(rows, feats, preds, strict=True)
    ]
    out.sort(key=lambda c: c["predictedAverage"])
    low = out[0] if out else None
    return {
        "courseForecasts": out,
        "summary": f"{low['courseCode']} is forecast lowest at {low['predictedAverage']}% "
        f"(now {low['currentAverage']}%)."
        if low
        else "No courses in scope.",
    }


def _pred_advisor(db: Session, p: Principal) -> dict[str, Any]:
    rows = ui_advisees(db, p)
    out = [
        {
            "id": r["id"],
            "name": r["name"],
            "successProbability": r["successProbability"],
            "priorityScore": round(min(1.0, r["priorityScore"] / 100), 2),
            "riskLevel": r["riskLevel"],
            "reasons": r["reasons"],
        }
        for r in rows
    ]
    avg = round(sum(r["successProbability"] for r in out) / len(out), 2) if out else None
    urgent = [r for r in out if r["priorityScore"] >= 0.5]
    return {
        "interventionList": out,
        "avgSuccessProbability": avg,
        "summary": f"{len(urgent)} advisee(s) to contact first." if urgent else "No advisee needs urgent contact.",
    }


def _pred_parent(db: Session, p: Principal) -> dict[str, Any]:
    p.require("guardian.read_linked")
    link = db.scalar(active_guardian_links(p.id))
    if link is None or "workload_level" not in (guardian_fields(db, p, link.student_id) or set()):
        return {
            "stressIndex": None,
            "band": "low",
            "drivers": {},
            "summary": "The student hasn't shared their workload level.",
        }
    s = db.get(User, link.student_id)
    assert s is not None
    tz = zone(s.timezone)
    f = week_pressure_features(db, s, workload_math.week_start(utcnow().astimezone(tz).date()))
    pr = _scores(db, "week_pressure", [f], week_pressure_rule)[0]
    idx = round(pr * 100)
    return {
        "stressIndex": idx,
        "band": "high" if idx >= 66 else "medium" if idx >= 40 else "low",
        "drivers": {
            "weeklyLoad": round(f["scheduled_hours"], 1),
            "overdue": 0,
            "upcomingExams": int(f["exams"]),
            "deadlines": int(f["deadlines"]),
        },
        "summary": "A heavy week: check in about planning." if idx >= 66 else "A manageable week.",
    }


def _pred_registrar(db: Session, p: Principal) -> dict[str, Any]:
    p.require("exam.read")
    tz = _inst_zone(db, p.institution_id)
    today = utcnow().astimezone(tz).date()
    cal = _exam_calendar(db, p.institution_id, tz, today - timedelta(days=7), today + timedelta(days=75))
    term = current_term(db, p.institution_id)
    upcoming = sorted([e for e in cal if e["day"] >= today], key=lambda e: e["day"])[:12]
    feats = [exam_slot_features(e, e["day"], cal, term.end_date if term else None, 0.0) for e in upcoming]
    probs = _scores(db, "exam_slot", feats, exam_slot_rule)
    sessions = (
        {
            es.assessment_id: es
            for es in db.scalars(
                select(ExamSession).where(ExamSession.assessment_id.in_([e["a"].id for e in upcoming]))
            )
        }
        if upcoming
        else {}
    )
    out = []
    for e, pr in zip(upcoming, probs, strict=True):
        es = sessions.get(e["a"].id)
        sec = db.get(Section, e["a"].section_id)
        out.append(
            {
                "examId": str(e["a"].id),
                "courseCode": sec.course.code if sec else "",
                "date": e["day"].isoformat(),
                "startTime": f"{es.starts_at.astimezone(tz):%H:%M}" if es else "",
                "conflictRisk": round(pr, 3),
                "sameDayExams": sum(
                    1 for o in cal if o["day"] == e["day"] and o["a"].id != e["a"].id and o["students"] & e["students"]
                ),
            }
        )
    out.sort(key=lambda s: -s["conflictRisk"])
    risky = [s for s in out if s["conflictRisk"] >= 0.5]
    return {
        "slotRisks": out,
        "summary": f"{len(risky)} exam(s) likely to clash for shared students."
        if risky
        else "No exam looks likely to clash.",
    }


def _pred_admin(db: Session, p: Principal) -> dict[str, Any]:
    p.require("user.manage")
    tz = zone(p.user.timezone)
    today = utcnow().astimezone(tz).date()

    def count(d: date) -> float:
        lo = datetime.combine(d, time(0), tzinfo=tz)
        return float(
            db.scalar(
                select(func.count()).where(
                    SupportTicket.institution_id == p.institution_id,
                    SupportTicket.created_at >= lo,
                    SupportTicket.created_at < lo + timedelta(days=1),
                )
            )
            or 0
        )

    history = {today - timedelta(days=k): count(today - timedelta(days=k)) for k in range(1, 15)}
    active = float(
        db.scalar(
            select(func.count()).where(
                User.institution_id == p.institution_id, User.last_active_at >= utcnow() - timedelta(days=1)
            )
        )
        or 0
    )
    secs = list(
        db.scalars(
            select(Section.id)
            .join(Course, Course.id == Section.course_id)
            .where(Course.institution_id == p.institution_id)
        )
    )
    out = []
    first = min(history)
    for k in range(7):
        d = today + timedelta(days=k)
        lo = datetime.combine(d, time(0), tzinfo=tz)
        dl = float(len(_deadlines_in(db, secs, lo, lo + timedelta(days=2)))) if secs else 0.0
        f = {
            "day_index": float((d - first).days + 700),
            "deadlines_next_2d": dl,
            "exam_week": 0.0,
            "active_users": active,
            "lag_1": history.get(d - timedelta(days=1), 0.0),
            "lag_7": history.get(d - timedelta(days=7), 0.0),
            "weekday": ml_mod.WEEKDAYS[d.weekday()],
        }
        pred = _scores(db, "ticket_load", [f], lambda x: x["lag_7"])[0]
        history[d] = pred  # recursive multi-step forecast
        out.append({"date": d.isoformat(), "predictedTickets": round(pred, 1)})
    past = [history[today - timedelta(days=k)] for k in range(1, 15)]
    mean = float(np.mean(past)) if past else 0.0
    sd = float(np.std(past)) or 1.0
    z = round((count(today) - mean) / sd, 2)
    return {
        "ticketForecast": out,
        "weeklyTotal": round(sum(x["predictedTickets"] for x in out)),
        "anomalyZScore": z,
        "anomaly": abs(z) >= 2,
        "summary": f"About {round(sum(x['predictedTickets'] for x in out))} tickets expected this week.",
    }


def _pred_support(db: Session, p: Principal) -> dict[str, Any]:
    if not is_agent(p):
        raise PermissionDenied()
    open_ = db.scalars(
        select(SupportTicket)
        .where(
            SupportTicket.institution_id == p.institution_id,
            SupportTicket.status.in_(("open", "in_progress", "waiting")),
        )
        .limit(40)
    ).all()
    queue = float(len(open_))
    feats = []
    for t in open_:
        prior = float(
            db.scalar(
                select(func.count()).where(SupportTicket.requester_id == t.requester_id, SupportTicket.id != t.id)
            )
            or 0
        )
        feats.append(
            {
                "words": float(len((t.description or "").split())),
                "attachments": 0.0,
                "prior_tickets": prior,
                "open_queue": queue,
                "hour_created": float(t.created_at.hour),
                "category": t.category if t.category in ml_mod.TRIAGE_CATEGORIES else "other",
                "priority": t.priority if t.priority in ml_mod.TRIAGE_PRIORITIES else "normal",
            }
        )
    base = {"account": 4, "access": 6, "extension_dispute": 30, "deadline": 18, "technical": 14, "other": 10}
    hours = _scores(db, "resolution_time", feats, lambda f: base.get(f["category"], 10))
    out = []
    for t, h in zip(open_, hours, strict=True):
        tri = predict_triage(db, t.subject, t.description)
        esc = {"urgent": 0.85, "high": 0.6, "normal": 0.3, "low": 0.1}.get(tri.get("priority") or t.priority, 0.3)
        out.append(
            {
                "ticketId": str(t.id),
                "subject": t.subject,
                "predictedResolutionHours": round(h, 1),
                "escalationProbability": esc,
                "suggestedPriority": tri.get("priority"),
                "suggestedCategory": tri.get("category"),
            }
        )
    out.sort(key=lambda x: -x["escalationProbability"])
    return {
        "triage": out,
        "summary": f"{len(out)} open tickets; the slowest is expected to take ~{max(hours):.0f} h."
        if out
        else "The queue is empty.",
    }


UI_PREDICTORS = {
    "student": _pred_student,
    "instructor": _pred_grader,
    "teaching_assistant": _pred_grader,
    "coordinator": _pred_coordinator,
    "department_head": _pred_head,
    "advisor": _pred_advisor,
    "parent": _pred_parent,
    "registrar": _pred_registrar,
    "admin": _pred_admin,
    "support": _pred_support,
}


def ui_ml_predictions(db: Session, p: Principal, role: str) -> dict[str, Any]:
    role = "admin" if role == "superadmin" else role
    if role not in UI_PREDICTORS:
        raise NotFound()
    if role not in available(p) and not p.has("ml.read"):
        raise PermissionDenied("This prediction belongs to a role you don't hold.")
    preds = UI_PREDICTORS[role](db, p)
    prov = _provenance(db, UI_ROLE_TASK[role])
    preds["disclaimer"] = DISCLAIMER if prov["method"] == "ml" else RULE_DISCLAIMER
    return {"role": role, "generatedAt": _iso(utcnow()), "model": prov, "predictions": preds}


def ui_ml_models(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require("ml.read")
    owner = {
        **dict(ml_mod.ROLE_TASKS),
        "risk": "advisor",
        "effort": "instructor",
        "forecast": "student",
        "estimation": "instructor",
        "triage": "support",
    }
    out = []
    for task in ml_mod.TRAINERS:
        prov = _provenance(db, task)
        latest = db.scalar(select(ModelVersion).where(ModelVersion.task == task).order_by(ModelVersion.version.desc()))
        out.append(
            {
                "role": owner.get(task, "admin"),
                "model": UI_TASK_TITLES.get(task, task),
                "task": task,
                "algorithm": prov["algorithm"],
                "features": prov["features"],
                "metrics": prov["metrics"],
                "trainedAt": prov["trainedAt"],
                "status": "active" if prov["method"] == "ml" else "no active model",
                "activeVersion": prov["version"],
                "latestVersion": latest.version if latest else None,
                "latestStatus": latest.status if latest else None,
                "gateFailures": ml_mod.gate_failures(task, latest.metrics) if latest and latest.metrics else [],
                "dataLabel": prov["dataLabel"],
                "endpoint": f"/api/v1/app/ml/{owner.get(task, 'admin')}",
            }
        )
    return out


def estimation_analysis_in_scope(
    db: Session,
    p: Principal,
    term_id: uuid.UUID | None = None,
    course_id: uuid.UUID | None = None,
    department_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    """Estimate-vs-actual analysis over the caller's analytics sections, optionally narrowed."""
    ids = set(db.scalars(section_ids_stmt(p, "analytics.read")))
    if course_id or department_id:
        q = select(Section.id).join(Course, Course.id == Section.course_id).where(Section.id.in_(ids))
        if course_id:
            q = q.where(Course.id == course_id)
        if department_id:
            q = q.where(Course.department_id == department_id)
        ids = set(db.scalars(q))
    min_n = int(get_setting(db, p.institution_id, "analytics.min_cohort_size"))
    return estimation_analysis(db, p, list(ids), min_n, term_id)


# ------------------------------------------------------------------ reads moved out of the views
def student_risk_assessment(db: Session, p: Principal, student_id: uuid.UUID) -> dict[str, Any]:
    """ML risk for one student, for those allowed to see it; advisors limited to aggregate information don't
    get the feature values. Audited."""
    from app.controllers.permissions import advisor_level

    u = db.get(User, student_id)
    if u is None or u.institution_id != p.institution_id or not can_view_student_risk(db, p, student_id):
        raise NotFound()
    out = predict_risk(db, u, requested_by=p.id)
    if advisor_level(db, p, student_id) == "aggregate" and not p.has("ml.read"):
        out["features"] = {}
    record(
        db,
        "read.ml_risk",
        category="read",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="user",
        target_id=student_id,
        ip=p.ip,
        summary="Viewed ML risk assessment",
    )
    return out
