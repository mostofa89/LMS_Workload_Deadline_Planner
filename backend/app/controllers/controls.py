"""The main logic of the project: accounts and sign-in (feature 1), administration of accounts and roles (feature 2),
the weekly heatmap (feature 12), clash and overload checks (feature 13), group project boards (feature 19), early
warning (feature 22) and sign-up (feature 31). views.py calls these functions; models.py holds the data.
"""

from __future__ import annotations

import csv
import json
import logging
import os
import secrets
import uuid
from collections import Counter, defaultdict
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone, tzinfo
from functools import lru_cache
from itertools import product
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import numpy as np
import pyotp
from sqlalchemy import ColumnElement, Select, and_, delete, func, or_, select, update
from sqlalchemy.orm import Session, contains_eager, selectinload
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
from app.controllers import security
from app.controllers.security import (
    INSTITUTION_SETTING_DEFAULTS,
    KEY_ALPHABET,
    KNOWN_CAPABILITIES,
    SIGNUP_KEY_ROLES,
    STAFF_ONLY,
    SYSTEM_ROLES,
    AppError,
    Conflict,
    NotAuthenticated,
    NotFound,
    PermissionDenied,
    TooManyRequests,
    ValidationFailed,
    check_caps_known,
    constant_time_equals,
    create_jwt_token,
    decode_jwt_token,
    decrypt,
    encrypt,
    ensure_may_assign,
    ensure_no_escalation,
    ensure_roles_stay_manageable,
    get_role,
    grant_role,
    hash_password,
    human_code,
    institution_setting,
    institution_settings,
    invalid_code,
    invalid_credentials,
    is_admin,
    needs_rehash,
    new_numeric_code,
    new_token,
    normalize_code,
    normalize_email,
    password_problems,
    record_audit,
    role_prefix,
    send_transactional_email,
    session_ended,
    setting_value,
    signup_rejected,
    term_not_found,
    token_digest,
    user_not_found,
    user_role_keys,
    verify_password,
)
from app.database import as_utc, utcnow
from app.models import (
    AdvisorAssignment,
    Assessment,
    AssessmentProgress,
    AuthSession,
    BoardActivity,
    BoardMember,
    CardAttachment,
    Course,
    DeadlineScan,
    Department,
    EmailVerificationToken,
    Enrollment,
    GuardianInvite,
    GuardianLink,
    Institution,
    LoginThrottle,
    MfaFactor,
    OtpChallenge,
    PasskeyCredential,
    PasswordResetToken,
    PermissionOverride,
    Program,
    ProjectBoard,
    ProjectCard,
    RecoveryCode,
    RefreshToken,
    RegistrationKey,
    Role,
    RoleCapability,
    RoleWorkload,
    Section,
    SsoIdentity,
    Term,
    User,
    UserPreferences,
    UserRole,
    WarningShare,
    WebauthnChallenge,
)


# ==================================================================================================
# Feature 22 XGBoost training and inference. Inputs contain no student identifiers.
# ==================================================================================================


RISK_SIGNALS = ("missed_deadlines", "late_frequency", "low_tracking", "grade_decline", "extension_requests")
RISK_POLICY = Path(__file__).resolve().parents[1] / "models" / "risk_policy.ubj"
WORKLOAD_RISK_POLICY = RISK_POLICY.with_name("workload_policy.ubj")
WORKLOAD_SIGNALS = ("overdue", "late_frequency", "capacity_excess", "blocked", "urgent")
POLICY_METHOD, OUTCOMES_METHOD = "xgboost_policy", "xgboost_outcomes"
OUTCOME_WINDOW_DAYS = 42  # an institution's own model only fits observations over this many days
risk_log = logging.getLogger(__name__)


def policy_points(values: Sequence[float]) -> tuple:
    missed, late, low, decline, requests = values
    return (min(30, 15 * missed), max(1, round(20 * late)) if late else 0,
            15 * low, 20 * decline, 15 if requests >= 2 else 0)


def _risk_outcome_row(row: dict[str, str], line: int) -> tuple[list[float], int]:
    """The checked signals and the outcome label from one line of the CSV file."""
    values = [float(row[key]) for key in RISK_SIGNALS]
    missed, late, low, decline, requests = values
    if not (np.isfinite(values).all() and min(values) >= 0 and missed.is_integer()
            and late <= 1 and low in (0, 1) and decline in (0, 1) and requests.is_integer()
            and row["missed_next_14d"] in ("0", "1")):
        raise ValueError(f"Invalid input on line {line}")
    return values, int(row["missed_next_14d"])


def _risk_training_data(source: Path | None) -> tuple[list, list]:
    if source is None:
        # Full grid of policy examples, never presented as observed student outcomes.
        rows: list = list(product(range(4), [i / 100 for i in range(101)], (0, 1), (0, 1), range(4)))
        return rows, [sum(policy_points(row)) for row in rows]
    with source.open(encoding="utf-8-sig", newline="") as stream:
        examples = [_risk_outcome_row(row, line) for line, row in enumerate(csv.DictReader(stream), 2)]
    rows, labels = [values for values, _ in examples], [label for _, label in examples]
    if len(set(labels)) != 2:
        raise ValueError("Outcome training requires both positive and negative labels.")
    return rows, labels


def workload_points(values: Sequence[float]) -> tuple:
    overdue, late, excess, blocked, urgent = values
    return (min(30, 10 * overdue), round(20 * late), min(25, round(25 * excess)),
            min(15, 5 * blocked), min(10, 2 * urgent))


def _workload_training_data() -> tuple[list, list]:
    """Full grid of examples of the personal workload policy."""
    rows = list(product(range(4), [i / 20 for i in range(21)], [i / 25 for i in range(26)], range(4), range(6)))
    return rows, [sum(workload_points(row)) for row in rows]


def train_risk_policy(source: Path | None, destination: Path, *, workload: bool = False) -> None:
    import xgboost as xgb

    if workload:
        rows, labels = _workload_training_data()
    else:
        rows, labels = _risk_training_data(source)
    names = WORKLOAD_SIGNALS if workload else RISK_SIGNALS
    data = xgb.DMatrix(np.asarray(rows, dtype=np.float32), label=labels, feature_names=list(names), nthread=1)
    policy = source is None
    model = xgb.train({
        "objective": "reg:squarederror" if policy else "binary:logistic",
        "max_depth": 1 if policy else 3, "eta": 0.2 if policy else 0.05,
        "monotone_constraints": "(1,1,1,1,1)", "seed": 22, "nthread": 1,
    }, data, num_boost_round=400 if policy else 100)
    model.set_attr(scoring_method=POLICY_METHOD if policy else OUTCOMES_METHOD)
    destination.parent.mkdir(parents=True, exist_ok=True)
    model.save_model(destination)
    print(f"Saved {model.attr('scoring_method')} from {len(rows)} rows to {destination}")


@lru_cache(maxsize=16)
def _load_risk_model(path: Path, method: str, signals: tuple[str, ...] = RISK_SIGNALS) -> Any:
    try:
        import xgboost as xgb

        model = xgb.Booster(params={"nthread": 1})
        model.load_model(path)
        if model.feature_names != list(signals) or model.attr("scoring_method") != method:
            raise ValueError("Unexpected risk model format")
        return model
    except (ImportError, OSError, ValueError, RuntimeError):
        risk_log.exception("Risk model unavailable. Using the documented rule fallback.")
        return None


def predict_risk(
    values: Sequence[float], institution_id: uuid.UUID, days: int, *, complete: bool
) -> tuple[int, str, Sequence]:
    """Return score, method and the independent score drop from neutralizing each signal."""
    directory = os.getenv("RISK_MODEL_DIR")
    outcome = Path(directory) / f"{institution_id}.ubj" if directory else None
    if complete and days == OUTCOME_WINDOW_DAYS and outcome and outcome.is_file():
        model = _load_risk_model(outcome, OUTCOMES_METHOD)
    else:
        model = _load_risk_model(RISK_POLICY, POLICY_METHOD)
    if model is None:
        points = policy_points(values)
        return sum(points), "rules", points
    return _risk_model_score(model, values)


def predict_workload_risk(values: Sequence[float]) -> tuple[int, str, Sequence]:
    model = _load_risk_model(WORKLOAD_RISK_POLICY, POLICY_METHOD, WORKLOAD_SIGNALS)
    if model is None:
        points = workload_points(values)
        return sum(points), "rules", points
    return _risk_model_score(model, values)


def _risk_model_score(model: Any, values: Sequence[float]) -> tuple[int, str, list[int]]:
    matrix = np.tile(np.asarray(values, dtype=np.float32), (len(values) + 1, 1))
    np.fill_diagonal(matrix[1:], 0)
    scores = model.inplace_predict(matrix)
    method = model.attr("scoring_method")
    if method == OUTCOMES_METHOD:
        scores = scores * 100
    scores = np.clip(np.rint(scores), 0, 100).astype(int)
    return int(scores[0]), method, (scores[0] - scores[1:]).tolist()


# ==================================================================================================
# CONTROLLERS: the rules of the application (the C in MVC). Routes call these functions; models hold
# the data. The functions raise the errors in exceptions.py and return rows or plain dictionaries.
# In this order: sign-up, sign-in and account recovery, roles and administration, the workload
# heatmap (feature 12), deadline clashes (13) and the LMS import, project boards (19), and early
# warnings (22). `actor` is the signed-in caller (`views.schemas.Principal`), and `body` the checked
# request body.
# ==================================================================================================


ASSESSMENT_TYPES = ("exam", "project", "presentation", "assignment", "quiz", "lab")
DEFAULT_DAILY_HOURS, DEFAULT_WEEKLY_HOURS = 4.0, 20.0  # for students who haven't set their available hours
LOAD_LEVELS = ("light", "moderate", "heavy", "overloaded")
MAX_HEATMAP_WEEKS = 16
MAX_START_DISTANCE_DAYS = 5 * 366
MAX_INTENSITY = 1.5  # where the heatmap's colour scale ends
SAME_DAY_HOURS = 48  # deadlines further apart are never on the same local day
HOURS_TOLERANCE = 1e-9  # hours are sums of fractions, so allow for rounding
CLASH_WEIGHT, DAILY_PEAK_WEIGHT = 100_000, 100  # one clash outweighs any overload when scoring a date
RECOVERY_CODE_COUNT = 10
KEY_MAX_USES, KEY_MAX_DAYS, INVITE_MAX_DAYS = 500, 90, 30
TOTP_STEP_SECONDS = 30
OTP_RESEND_SECONDS = 30
GUESSES_PER_IP = 50  # wrong sign-up or confirmation codes before a lockout
OPEN_SIGNUPS_PER_EMAIL = 5  # sign-ups without a key for one address before a lockout
OPEN_SIGNUPS_PER_HOUR = 100  # new accounts in one institution before sign-ups without a key have to wait
GUESSES_PER_EMAIL = 10
EMAIL_REQUEST_LIMIT = 5  # emails per address before a wait


@dataclass
class TokenPair:
    access_token: str
    refresh_token: str
    expires_in: int


@dataclass
class LoginOutcome:
    """Exactly one of: `tokens` (signed in), `mfa_token` + `mfa_methods` (enter a second factor),
    `mfa_token` + `enrollment_required` (set up an authenticator app, or use one of `mfa_methods`), or `signup_token`
    (a Google/Apple identity with no account yet: finish with `sso_signup`)."""

    tokens: TokenPair | None = None
    mfa_token: str | None = None
    mfa_methods: list[str] = field(default_factory=list)
    enrollment_required: bool = False
    signup_token: str | None = None
    signup_email: str | None = None
    signup_name: str | None = None


@dataclass(frozen=True)
class SignupProfile:
    """What both sign-up forms ask for (email and password, or Google/Apple)."""

    account_type: str
    full_name: str
    timezone: str
    institution_id: uuid.UUID | None
    registration_key: str | None
    role_key: str | None
    guardian_code: str | None


@dataclass(frozen=True)
class ClientInfo:
    """Where a sign-in request comes from. Kept with the session and in the audit log."""

    ip: str | None
    user_agent: str | None


@dataclass(frozen=True)
class OAuthReturn:
    """What the browser brings back from Google/Apple. `binder` comes from its own cookie."""

    code: str
    state: str | None
    binder: str | None


def _expired(value: datetime | None, now: datetime) -> bool:
    value = as_utc(value)
    return value is not None and value <= now


def _require_strong_password(password: str, email: str) -> None:
    problems = password_problems(password, email)
    if problems:
        raise ValidationFailed(" ".join(problems), code="WEAK_PASSWORD")


def _set_password(user: User, password: str, now: datetime) -> None:
    user.password_hash = hash_password(password)
    user.password_changed_at = now


def _user_by_email(db: Session, email: str) -> User | None:
    """`email` must already be normalized."""
    return db.scalar(select(User).where(User.email == email))


def _own_row(db: Session, user: User, model: Any, row_id: uuid.UUID, missing: NotFound) -> Any:
    """The row, if it belongs to the user. Otherwise raises `missing`."""
    row = db.get(model, row_id)
    if row is None or row.user_id != user.id:
        raise missing
    return row


def _record_security(db: Session, user: User, ip: str | None, action: str, summary: str, **details: Any) -> None:
    """Audit something a user did to their own account. `details` are further fields of `record`."""
    record_audit(db, action, category="security", actor_id=user.id, institution_id=user.institution_id, ip=ip,
           summary=summary, **details)


def _record_admin(
    db: Session, actor: Any, action: str, summary: str, *, category: str = "access", **details: Any
) -> None:
    """Audit something an administrator did in their institution. `details` are further fields of `record`."""
    record_audit(db, action, category=category, actor_id=actor.id, institution_id=actor.institution_id, ip=actor.ip,
           summary=summary, **details)


# ==================================================================================================
# SIGN-UP                                                                                         ||
# ==================================================================================================
# Self Sign-up (Owner: Member 1).
#
# Who can sign up (everyone confirms their email before they can sign in):
#   student          with a student registration key, if the institution allows student sign-up; without one if
#                    the institution turned `signup.student_key_required` off
#   staff roles      with a registration key for that role; the key fixes institution, role and scope
#   parent/guardian  with a code a student created (links them to that student)
#
# The response never reveals whether an email already has an account: the existing owner gets an
# email instead, and the caller sees the same answer as for a new account.


def registration_key_digest(raw: str) -> str:
    return token_digest("regkey:" + normalize_code(raw))


def guardian_code_digest(raw: str) -> str:
    return token_digest("guardian:" + normalize_code(raw))


def _key_scope_id(scope_type: str, scope_id: uuid.UUID | None) -> uuid.UUID | None:
    """The checked scope ID; None for a key that covers the whole institution."""
    if scope_type not in ("institution", "department", "program", "section"):
        raise ValidationFailed("Choose a valid scope.", code="INVALID_SCOPE")
    if scope_type != "institution" and scope_id is None:
        raise ValidationFailed("Choose the department, program or section this key applies to.",
                               code="SCOPE_ID_REQUIRED")
    return None if scope_type == "institution" else scope_id


def signup_options(db: Session) -> dict[str, Any]:
    """What the sign-up form offers: active institutions, who may join them, and the staff roles."""
    institutions = db.scalars(
        select(Institution).where(Institution.status == "active").order_by(Institution.name).limit(100)
    )
    return {
        "institutions": [
            {
                "id": str(inst.id),
                "name": inst.name,
                "students_open": bool(institution_setting(db, inst.id, "signup.student_open")),
                "student_key_required": bool(institution_setting(db, inst.id, "signup.student_key_required")),
                "guardians_open": bool(institution_setting(db, inst.id, "signup.parent_open")),
                "email_domains": list(institution_setting(db, inst.id, "signup.student_email_domains") or []),
            }
            for inst in institutions
        ],
        "staff_roles": sorted(role for role in SIGNUP_KEY_ROLES if role != "student"),
        "email_confirmation": get_settings().require_email_verification,
    }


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
    actor: object | None = None,
) -> tuple[RegistrationKey, str]:
    """Creates a key and returns (row, raw key). Only a digest is stored, so the raw key is shown
    once. `actor` is None only for trusted scripts; API callers pass their principal."""
    if role_key not in SIGNUP_KEY_ROLES:
        raise ValidationFailed("That role cannot be used for self-signup.", code="ROLE_NOT_ALLOWED")
    role = get_role(db, institution_id, role_key)
    if actor is not None:
        ensure_no_escalation(actor, {c.capability for c in role.capabilities})
        ensure_may_assign(actor, role.key)
    scope_id = _key_scope_id(scope_type, scope_id)
    if not (1 <= max_uses <= KEY_MAX_USES and 1 <= expires_in_days <= KEY_MAX_DAYS):
        raise ValidationFailed(f"Uses must be 1-{KEY_MAX_USES} and validity 1-{KEY_MAX_DAYS} days.",
                               code="INVALID_MAX_USES_OR_EXPIRES")
    raw = role_prefix(role_key) + "-" + human_code(6)  # 24 random characters, ~118 bits
    key_row = RegistrationKey(
        institution_id=institution_id,
        role_key=role_key,
        scope_type=scope_type,
        scope_id=scope_id,
        label=label.strip()[:200],
        key_hash=registration_key_digest(raw),
        key_hint=raw[-4:],
        max_uses=max_uses,
        expires_at=utcnow() + timedelta(days=expires_in_days),
        created_by=actor_id,
    )
    db.add(key_row)
    db.flush()
    record_audit(
        db,
        "access.registration_key_issued",
        category="access",
        actor_id=actor_id,
        institution_id=institution_id,
        target_type="registration_key",
        target_id=key_row.id,
        ip=ip,
        summary=f"Registration key ••••{key_row.key_hint} issued for {role_key} ({scope_type})",
        meta={"role": role_key, "scope_type": scope_type, "max_uses": max_uses, "days": expires_in_days},
    )
    return key_row, raw


def _require_signup_delivery(db: Session, accepted: bool) -> None:
    settings = get_settings()
    if settings.env == "production" and settings.require_email_verification and not accepted:
        # Preserve the invitation and remove the pending account on delivery failure.
        db.rollback()
        raise security.AppError(
            "We couldn't send the confirmation email. Registration was cancelled. Try again later.",
            code="VERIFICATION_UNAVAILABLE", status_code=503,
        )


def signup(
    db: Session,
    profile: SignupProfile,
    *,
    email: str,
    password: str | None,
    ip: str | None = None,
    identity: security.ProviderIdentity | None = None,
) -> User | None:
    """Creates the account. Returns None if the address already has one; its owner is told by email."""
    now = utcnow()
    email = normalize_email(email)
    full_name = " ".join(profile.full_name.split())
    if not full_name:
        raise ValidationFailed("Enter your name.", code="NAME_REQUIRED")
    if identity is None:
        _require_strong_password(password or "", email)

    key_row, invite, inst_id = _redeem_signup_code(db, profile, email, ip, now)

    existing = _user_by_email(db, email)
    if existing is not None and identity is not None:
        # The provider proved this person owns the address, so saying so reveals nothing.
        raise Conflict("An account with this email already exists. Sign in instead.", code="ACCOUNT_EXISTS")
    if existing is not None:
        _require_signup_delivery(db, _email_existing_account(db, existing, now))
        db.commit()
        return None

    user = User(
        institution_id=inst_id,
        email=email,
        full_name=full_name[:200],
        timezone=profile.timezone or "UTC",
    )
    _create_account(db, user, password, identity, now)
    _grant_signup_role(db, user, profile.account_type, key_row)
    if invite is not None:
        _link_from_invite(db, user, invite, now)
    record_audit(db, "access.self_signup", category="access", actor_id=user.id, institution_id=inst_id, target_type="user",
           target_id=user.id, ip=ip, summary=f"Self sign-up ({profile.account_type})",
           meta=_signup_details(profile.account_type, key_row, invite, identity))
    if identity is None:
        accepted = issue_email_verification(db, user)
        _require_signup_delivery(db, accepted)
    db.commit()
    return user


def _signup_details(
    account_type: str, key_row: RegistrationKey | None, invite: GuardianInvite | None, identity: security.ProviderIdentity | None
) -> dict[str, Any]:
    """What the audit record of a sign-up keeps besides who and when."""
    return {
        "account_type": account_type,
        "role": key_row.role_key if key_row else account_type,
        "registration_key_id": str(key_row.id) if key_row else None,
        "guardian_invite_id": str(invite.id) if invite else None,
        "sso_provider": identity.provider if identity else None,
    }


def _redeem_signup_code(
    db: Session, profile: SignupProfile, email: str, ip: str | None, now: datetime
) -> tuple[RegistrationKey | None, GuardianInvite | None, uuid.UUID | None]:
    """The registration key or the guardian invite (the other is None), and the institution it is for.
    Both are None for a student who may join without a key."""
    if profile.account_type == "student" and not profile.registration_key:
        return None, None, _join_without_key(db, profile.institution_id, email, now)
    guess_keys = [("signupcode:" + (ip or "unknown")[:60], GUESSES_PER_IP)]
    security.check_throttle(db, guess_keys, now)
    if profile.account_type in ("student", "staff"):
        key_row = _redeem_registration_key(db, profile, email, guess_keys, now)
        return key_row, None, key_row.institution_id
    if profile.account_type == "parent":
        invite, inst_id = _redeem_guardian_invite(db, profile.guardian_code, guess_keys, now)
        return None, invite, inst_id
    raise ValidationFailed("Choose a valid account type.", code="INVALID_ACCOUNT_TYPE")


def _check_key_role(profile: SignupProfile, key_role: str) -> None:
    if profile.account_type == "student":
        if key_role != "student":
            raise ValidationFailed("That key is for a staff role. Choose the staff account type.",
                                   code="ROLE_KEY_MISMATCH")
    elif key_role == "student" or (profile.role_key is not None and profile.role_key != key_role):
        raise ValidationFailed("That signup key is for a different role.", code="ROLE_KEY_MISMATCH")


def _check_student_signup(db: Session, inst_id: uuid.UUID, email: str) -> None:
    """Student sign-up must be open, and the email in one of the institution's domains if it lists any."""
    if not institution_setting(db, inst_id, "signup.student_open"):
        raise PermissionDenied("Student sign-up is closed for this institution.",
                               code="STUDENT_SIGNUP_CLOSED")
    domains = [d.lower().strip().lstrip("@")
               for d in institution_setting(db, inst_id, "signup.student_email_domains") or []]
    if domains and email.rsplit("@", 1)[-1] not in domains:
        raise ValidationFailed(
            "Use your institution email address (" + ", ".join("@" + d for d in domains) + ").",
            code="EMAIL_DOMAIN_NOT_ALLOWED",
        )


def _join_without_key(db: Session, inst_id: uuid.UUID | None, email: str, now: datetime) -> uuid.UUID:
    """The institution, if anyone may join it as a student. Limited for each address, because every try sends it an
    email, and for the whole institution, because nothing else stops a script."""
    inst = db.get(Institution, inst_id) if inst_id else None
    if inst is None or inst.status != "active" or institution_setting(db, inst.id, "signup.student_key_required"):
        raise ValidationFailed("Enter the registration key from your institution.",
                               code="REGISTRATION_KEY_REQUIRED")
    _check_student_signup(db, inst.id, email)
    tries = [("opensignup:" + token_digest(email)[:60], OPEN_SIGNUPS_PER_EMAIL)]
    security.check_throttle(db, tries, now)
    security.register_failure(db, tries, now)
    recent = db.scalar(select(func.count()).select_from(User).where(
        User.institution_id == inst.id, User.created_at > now - timedelta(hours=1)))
    if recent >= OPEN_SIGNUPS_PER_HOUR:
        raise TooManyRequests("Too many people are signing up right now. Try again in an hour.")
    return inst.id


def _redeem_registration_key(
    db: Session, profile: SignupProfile, email: str, guess_keys: security.ThrottleKeys, now: datetime
) -> RegistrationKey:
    """The student or staff key, locked and checked against the form and the institution's sign-up
    settings. A key that doesn't work counts as a guess."""
    if not profile.registration_key:
        raise ValidationFailed("Enter the registration key from your institution.",
                               code="REGISTRATION_KEY_REQUIRED")
    key_row = db.scalar(
        select(RegistrationKey)
        .where(RegistrationKey.key_hash == registration_key_digest(profile.registration_key))
        .with_for_update()
    )
    if (
        key_row is None
        or key_row.revoked_at is not None
        or _expired(key_row.expires_at, now)
        or key_row.uses >= key_row.max_uses
    ):
        security.register_failure(db, guess_keys, now)
        db.commit()
        raise signup_rejected()
    _check_key_role(profile, key_row.role_key)
    inst_id = key_row.institution_id
    if profile.institution_id is not None and profile.institution_id != inst_id:
        raise PermissionDenied("This key isn't valid for the selected institution.", code="INSTITUTION_MISMATCH")
    if profile.account_type == "student":
        _check_student_signup(db, inst_id, email)
    return key_row


def _redeem_guardian_invite(
    db: Session, guardian_code: str | None, guess_keys: security.ThrottleKeys, now: datetime
) -> tuple[GuardianInvite, uuid.UUID | None]:
    """The student's invite, locked and checked, and the student's institution. A code that doesn't
    work counts as a guess."""
    if not guardian_code:
        raise ValidationFailed("Enter the code your student gave you.", code="GUARDIAN_CODE_REQUIRED")
    invite = db.scalar(
        select(GuardianInvite).where(GuardianInvite.code_hash == guardian_code_digest(guardian_code))
        .with_for_update()
    )
    student = db.get(User, invite.student_id) if invite else None
    if (
        invite is None
        or student is None
        or invite.used_at is not None
        or invite.revoked_at is not None
        or _expired(invite.expires_at, now)
    ):
        security.register_failure(db, guess_keys, now)
        db.commit()
        raise signup_rejected()
    inst_id = student.institution_id
    if not institution_setting(db, inst_id, "signup.parent_open"):
        raise PermissionDenied("Parent sign-up is closed for this institution.", code="PARENT_SIGNUP_CLOSED")
    return invite, inst_id


def _email_existing_account(db: Session, user: User, now: datetime) -> bool:
    return send_transactional_email(
        db,
        user,
        "signup_existing_account",
        {"link": get_settings().public_app_url + "/login"},
        key=f"signup-existing:{user.id}:{now:%Y%m%d%H}",
    )


def _create_account(
    db: Session, user: User, password: str | None, identity: security.ProviderIdentity | None, now: datetime
) -> None:
    """Saves the new user with a password or a Google/Apple identity, and default preferences."""
    if identity is None:
        _set_password(user, password or "", now)
    else:
        user.email_verified_at = now  # verified by the provider
    db.add(user)
    db.flush()
    if identity is not None:
        db.add(SsoIdentity(user_id=user.id, provider=identity.provider, subject=identity.subject, email=user.email))
    db.add(UserPreferences(user_id=user.id))


def _grant_signup_role(db: Session, user: User, account_type: str, key_row: RegistrationKey | None) -> None:
    if key_row is not None:
        key_row.uses += 1
        role_key = key_row.role_key
        scope_type, scope_id = (
            ("self", None) if account_type == "student" else (key_row.scope_type, key_row.scope_id)
        )
    else:
        role_key, scope_id = account_type, None
        scope_type = "self" if account_type == "student" else "institution"
    role = get_role(db, user.institution_id, role_key)
    db.add(UserRole(user_id=user.id, role_id=role.id, scope_type=scope_type, scope_id=scope_id))
    db.flush()


def _link_from_invite(db: Session, guardian: User, invite: GuardianInvite, now: datetime) -> None:
    """The student vouched by creating the code; the link becomes usable once the guardian confirms
    their email (until then they can't sign in anyway)."""
    invite.used_at, invite.used_by = now, guardian.id
    db.add(GuardianLink(
        guardian_id=guardian.id,
        student_id=invite.student_id,
        status="active",
        student_consented_at=invite.created_at,
        verified_at=now,
        permitted_fields=list(invite.permitted_fields or []),
        notify=invite.notify,
        invite_id=invite.id,
    ))
    db.flush()


# ==================================================================================================
# AUTHENTICATION
# ==================================================================================================
# Feature F1 / FR-01 — User Authentication (Owner: Member 1).
#
# - Sign-in: email + password. A wrong email, a wrong password and a disabled account all get the
#   same answer and take about the same time. Failures are throttled per account and per IP.
# - Sessions: one sign-in creates a server-side session. The browser gets a short-lived access JWT
#   (carries the session id) and an opaque refresh token (only its digest is stored). Refresh tokens
#   are single-use and rotated on every refresh; presenting a used one revokes the whole session.
# - Two-step verification: authenticator app (TOTP, with replay protection), emailed one-time codes and
#   one-use recovery codes. Required for the roles in `mfa_required_roles`.
# - Email verification (link or 6-digit code), password reset by email, password change. Resetting or
#   changing a password signs the other sessions out.
# - Sign in with Google / Apple, and account recovery by administrators.

#=============================================================================================
# Sessions & Tokens                                                                         ||
#=============================================================================================

def _refresh_digest(raw: str) -> str:
    return token_digest("refresh:" + raw)


def _issue_access(user: User, session: AuthSession) -> str:
    return create_jwt_token(
        user.id,
        "access",
        timedelta(minutes=get_settings().access_token_minutes),
        {"sid": str(session.id), "email": user.email,
         "inst": str(user.institution_id) if user.institution_id else None},
    )


def _token_pair(user: User, session: AuthSession, refresh_token: str) -> TokenPair:
    return TokenPair(_issue_access(user, session), refresh_token, get_settings().access_token_minutes * 60)


def _new_refresh(db: Session, session: AuthSession, now: datetime) -> tuple[str, RefreshToken]:
    raw = new_token(48)
    token = RefreshToken(
        user_id=session.user_id,
        session_id=session.id,
        token_hash=_refresh_digest(raw),
        expires_at=min(as_utc(session.expires_at), now + timedelta(days=get_settings().refresh_token_days)),
    )
    db.add(token)
    db.flush()
    return raw, token


def create_session(
    db: Session, user: User, *, method: str, mfa_verified: bool, ip: str | None, ua: str | None
) -> TokenPair:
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
    raw, _ = _new_refresh(db, session, now)
    user.last_login_at = user.last_active_at = now
    _record_security(db, user, ip, "auth.login_succeeded", f"Signed in ({method}{', 2FA' if mfa_verified else ''})",
                     target_type="session", target_id=session.id)
    return _token_pair(user, session, raw)


def session_is_active(session: AuthSession | None, now: datetime) -> bool:
    return session is not None and session.revoked_at is None and not _expired(session.expires_at, now)


def revoke_session(session: AuthSession, reason: str) -> None:
    if session.revoked_at is None:
        session.revoked_at = utcnow()
        session.revoked_reason = reason


def revoke_all_sessions(db: Session, user_id: uuid.UUID, reason: str, except_id: uuid.UUID | None = None) -> int:
    stmt = (
        update(AuthSession)
        .where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
        .values(revoked_at=utcnow(), revoked_reason=reason)
    )
    if except_id is not None:
        stmt = stmt.where(AuthSession.id != except_id)
    return db.execute(stmt).rowcount or 0


def _end_reused_session(db: Session, session: AuthSession, user: User | None, ip: str | None) -> None:
    """Someone holds an old copy of this session's refresh token: end the session for both of them."""
    revoke_session(session, "refresh_reuse")
    record_audit(
        db,
        "auth.refresh_reuse_detected",
        category="security",
        actor_id=session.user_id,
        institution_id=user.institution_id if user else None,
        target_type="session",
        target_id=session.id,
        ip=ip,
        summary="Refresh token reused; session revoked",
    )
    db.commit()


def refresh(db: Session, raw: str, ip: str | None) -> TokenPair:
    """Rotate: the presented refresh token is used up and a new one issued for the same session."""
    now = utcnow()
    token = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == _refresh_digest(raw)).with_for_update())
    session = db.get(AuthSession, token.session_id) if token is not None and token.session_id else None
    if token is None or session is None:  # unknown, or issued before sessions existed: sign in again
        raise session_ended()
    user = db.get(User, session.user_id)
    if token.used_at is not None:
        _end_reused_session(db, session, user, ip)
        raise session_ended()
    if token.revoked_at is not None or _expired(token.expires_at, now) or not session_is_active(session, now):
        raise session_ended()
    if user is None or user.status != "active":
        raise session_ended()
    new_raw, successor = _new_refresh(db, session, now)
    token.used_at = now
    token.replaced_by_id = successor.id
    session.last_seen_at = user.last_active_at = now
    db.commit()
    return _token_pair(user, session, new_raw)


def logout(db: Session, raw: str, ip: str | None) -> None:
    """Ends the session the refresh token belongs to. Unknown tokens are ignored."""
    token = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == _refresh_digest(raw)))
    session = db.get(AuthSession, token.session_id) if token is not None and token.session_id else None
    if token is not None and token.session_id is None and token.revoked_at is None:
        token.revoked_at = utcnow()  # legacy token without a session
    if session is not None and session.revoked_at is None:
        revoke_session(session, "logout")
        record_audit(db, "auth.logout", category="security", actor_id=session.user_id, target_type="session",
               target_id=session.id, ip=ip, summary="Signed out")
    db.commit()


def logout_everywhere(db: Session, user: User, ip: str | None) -> int:
    count = revoke_all_sessions(db, user.id, "logout_all")
    _record_security(db, user, ip, "auth.logout_all", f"Signed out of {count} sessions")
    db.commit()
    return count


def list_sessions(db: Session, user_id: uuid.UUID) -> list[AuthSession]:
    now = utcnow()
    rows = db.scalars(
        select(AuthSession)
        .where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
        .order_by(AuthSession.last_seen_at.desc())
    ).all()
    return [r for r in rows if session_is_active(r, now)]


def revoke_own_session(db: Session, user: User, session_id: uuid.UUID, ip: str | None) -> None:
    session = _own_row(db, user, AuthSession, session_id, NotFound("We couldn't find that session."))
    revoke_session(session, "revoked_by_user")
    _record_security(db, user, ip, "auth.session_revoked", "Session signed out", target_type="session",
                     target_id=session.id)
    db.commit()


#=============================================================================================
# Sign-in                                                                                   ||
#=============================================================================================


def confirmed_factors(db: Session, user_id: uuid.UUID) -> list[MfaFactor]:
    return list(db.scalars(select(MfaFactor).where(MfaFactor.user_id == user_id, MfaFactor.confirmed_at.is_not(None))))


def _totp_factor(db: Session, user_id: uuid.UUID) -> MfaFactor | None:
    """The user's authenticator app, once its setup is confirmed."""
    return next((f for f in confirmed_factors(db, user_id) if f.kind == "totp"), None)


def mfa_methods(db: Session, user: User) -> list[str]:
    """Second-factor methods of a user with an authenticator; empty without one. Email codes and recovery codes
    are its backups. People who must use two steps but have no authenticator: see `_methods_without_app`."""
    kinds = {f.kind for f in confirmed_factors(db, user.id)}
    if not kinds:
        return []
    methods = ["totp"] if "totp" in kinds else []
    if get_settings().mfa_email_otp_enabled:
        methods.append("email")
    methods.append("recovery_code")
    return methods


def _methods_without_app() -> list[str]:
    """What someone may use instead of setting up the authenticator app that their role requires."""
    return ["email"] if get_settings().mfa_email_otp_enabled else []


def mfa_exempt(user: User) -> bool:
    """Whether the user signs in without a second factor. A superadmin never does."""
    roles = user_role_keys(user)
    return "superadmin" not in roles and not roles.isdisjoint(get_settings().mfa_exempt_roles)


def mfa_required_for(user: User) -> bool:
    return not mfa_exempt(user) and bool(user_role_keys(user) & set(get_settings().mfa_required_roles))


def _record_failed_login(db: Session, user: User | None, ip: str | None) -> None:
    record_audit(
        db,
        "auth.login_failed",
        category="security",
        actor_id=user.id if user else None,
        institution_id=user.institution_id if user else None,
        ip=ip,
        summary="Failed sign-in attempt",
    )


def login(db: Session, email: str, password: str, client: ClientInfo) -> LoginOutcome:
    settings = get_settings()
    now = utcnow()
    keys = security.login_keys(email, client.ip)
    security.check_throttle(db, keys, now)
    user = _user_by_email(db, normalize_email(email))
    password_ok = verify_password(password, user.password_hash if user else None)
    if not password_ok or user is None or user.status != "active":
        security.register_failure(db, keys, now)
        _record_failed_login(db, user, client.ip)
        db.commit()
        raise invalid_credentials()
    security.clear_throttle(db, keys)
    if user.password_hash and needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    if settings.require_email_verification and user.email_verified_at is None:
        db.commit()  # only reached with the right password, so this reveals nothing
        raise AppError(
            "Confirm your email address first. We can send you a new confirmation code.",
            code="EMAIL_NOT_VERIFIED",
            status_code=403,
        )
    outcome = _finish_sign_in(db, user, "password", client)
    db.commit()
    return outcome


def _finish_sign_in(db: Session, user: User, method: str, client: ClientInfo) -> LoginOutcome:
    """After the first factor (password or Google/Apple): ask for the second factor, require 2FA
    setup, or start the session. The caller commits."""
    token_life = timedelta(minutes=get_settings().mfa_token_minutes)
    exempt = mfa_exempt(user)
    if exempt:
        _record_security(db, user, client.ip, "auth.mfa_skipped", "Signed in without a second factor (exempt role)")
    methods = [] if exempt else mfa_methods(db, user)
    if methods:
        token = create_jwt_token(user.id, "mfa", token_life, {"amr": method})
        return LoginOutcome(mfa_token=token, mfa_methods=methods)
    if mfa_required_for(user):
        token = create_jwt_token(user.id, "mfa_enroll", token_life * 2, {"amr": method})
        return LoginOutcome(mfa_token=token, mfa_methods=_methods_without_app(), enrollment_required=True)
    return LoginOutcome(
        tokens=create_session(db, user, method=method, mfa_verified=False, ip=client.ip, ua=client.user_agent)
    )


#=============================================================================================
# Two-step verification                                                                     ||
#=============================================================================================

def _first_factor(token: str, purpose: str) -> str:
    """How the user passed the first step ("password", "sso:google", ...), carried in the 2FA token."""
    claims = decode_jwt_token(token, purpose) or {}
    return str(claims.get("amr", "password"))


def _user_from_mfa_token(db: Session, token: str, purpose: str) -> User:
    claims = decode_jwt_token(token, purpose)
    if claims is None:
        raise AppError("Your sign-in step expired. Sign in again.", code="MFA_TOKEN_EXPIRED", status_code=401)
    user = db.get(User, uuid.UUID(claims["sub"]))
    if user is None or user.status != "active":
        raise NotAuthenticated()
    return user


def _second_step(db: Session, token: str) -> tuple[User, list[str], str]:
    """The user behind a sign-in that waits for the second factor, the methods they may use, and the token's purpose."""
    if decode_jwt_token(token, "mfa_enroll") is not None:
        return enrollment_user(db, token), _methods_without_app(), "mfa_enroll"
    user = _user_from_mfa_token(db, token, "mfa")
    return user, mfa_methods(db, user), "mfa"


def _verify_totp(factor: MfaFactor, code: str, now: datetime) -> bool:
    """Accepts the previous, current and next 30 s step; a step can be used only once."""
    secret = decrypt(factor.secret_encrypted or "")
    if not secret or not code.isdigit() or len(code) != 6:
        return False
    totp = pyotp.TOTP(secret)
    current = int(now.timestamp()) // TOTP_STEP_SECONDS
    steps = (current - 1, current, current + 1)
    step = next((s for s in steps if constant_time_equals(totp.at(s * TOTP_STEP_SECONDS), code)), None)
    if step is None or (factor.last_used_step is not None and step <= factor.last_used_step):
        return False  # wrong, or a replay of an already-used code
    factor.last_used_step = step
    return True


def _recovery_digest(code: str) -> str:
    return token_digest("recovery:" + normalize_code(code))


def _verify_recovery(db: Session, user_id: uuid.UUID, code: str, now: datetime) -> bool:
    recovery_code = db.scalar(
        select(RecoveryCode).where(
            RecoveryCode.user_id == user_id,
            RecoveryCode.code_hash == _recovery_digest(code),
            RecoveryCode.used_at.is_(None),
        )
    )
    if recovery_code is None:
        return False
    recovery_code.used_at = now
    return True


def _otp_digest(challenge_id: uuid.UUID, code: str) -> str:
    return token_digest(f"otp:{challenge_id}:{code}")


def _verify_otp(db: Session, user_id: uuid.UUID, code: str, now: datetime) -> bool:
    challenge = db.scalar(
        select(OtpChallenge)
        .where(OtpChallenge.user_id == user_id, OtpChallenge.consumed_at.is_(None))
        .order_by(OtpChallenge.created_at.desc())
        .limit(1)
    )
    if challenge is None or _expired(challenge.expires_at, now) or challenge.attempts >= OtpChallenge.MAX_ATTEMPTS:
        return False
    challenge.attempts += 1
    if constant_time_equals(challenge.code_hash, _otp_digest(challenge.id, code)):
        challenge.consumed_at = now
        return True
    return False


def _check_second_factor(
    db: Session, user: User, methods: list[str], method: str, code: str, now: datetime
) -> bool:
    if method not in methods:
        return False
    code = normalize_code(code)
    if method == "totp":
        factor = _totp_factor(db, user.id)
        return factor is not None and _verify_totp(factor, code, now)
    if method == "email":
        return _verify_otp(db, user.id, code, now)
    return _verify_recovery(db, user.id, code, now)  # "recovery_code", the only other method


def verify_mfa(db: Session, mfa_token: str, method: str, code: str, client: ClientInfo) -> TokenPair:
    now = utcnow()
    user, methods, purpose = _second_step(db, mfa_token)
    keys = [(security.mfa_key(user.id), get_settings().login_lockout_threshold)]
    security.check_throttle(db, keys, now)
    if not _check_second_factor(db, user, methods, method, code, now):
        security.register_failure(db, keys, now)
        _record_security(db, user, client.ip, "auth.mfa_failed", f"2FA failed ({method})")
        db.commit()
        raise invalid_code()
    if method == "recovery_code":
        _record_security(db, user, client.ip, "auth.recovery_code_used", "Recovery code used")
    security.clear_throttle(db, keys)
    pair = create_session(db, user, method=_first_factor(mfa_token, purpose), mfa_verified=True,
                          ip=client.ip, ua=client.user_agent)
    db.commit()
    return pair


def send_otp(db: Session, mfa_token: str, channel: str) -> None:
    """Emails a 6-digit sign-in code (valid 10 minutes) during the second sign-in step."""
    user, methods, _ = _second_step(db, mfa_token)
    if channel != "email" or "email" not in methods:
        raise ValidationFailed("Email codes aren't available. Use your authenticator app.", code="OTP_UNAVAILABLE")
    now = utcnow()
    recent = db.scalar(
        select(OtpChallenge.id).where(
            OtpChallenge.user_id == user.id, OtpChallenge.created_at > now - timedelta(seconds=OTP_RESEND_SECONDS)
        )
    )
    if recent:
        raise TooManyRequests(f"A code was just sent. Wait {OTP_RESEND_SECONDS} seconds before asking for another.",
                              headers={"Retry-After": str(OTP_RESEND_SECONDS)})
    code = new_numeric_code()
    challenge = OtpChallenge(user_id=user.id, channel=channel, code_hash="", created_at=now,
                             expires_at=now + timedelta(minutes=OtpChallenge.EXPIRY_MINUTES))
    db.add(challenge)
    db.flush()
    challenge.code_hash = _otp_digest(challenge.id, code)
    sent = send_transactional_email(db, user, "otp_email", {"code": code, "minutes": OtpChallenge.EXPIRY_MINUTES},
                                    key=f"otp:{challenge.id}")
    if not sent:
        db.delete(challenge)  # so the next try doesn't have to wait
    db.commit()
    if not sent:
        raise AppError("We couldn't email you a code. Try again later, or use an authenticator app.",
                       code="EMAIL_NOT_SENT", status_code=503)


def enrollment_user(db: Session, mfa_token: str) -> User:
    """The user behind an `mfa_enroll` token (2FA required for their role, not yet set up)."""
    return _user_from_mfa_token(db, mfa_token, "mfa_enroll")


def complete_enrollment(db: Session, mfa_token: str, code: str, client: ClientInfo) -> tuple[list[str], TokenPair]:
    """Finishes the required 2FA setup during sign-in and signs the user in.
    Returns (recovery codes, tokens)."""
    user = enrollment_user(db, mfa_token)
    codes = totp_confirm(db, user, code, client.ip)
    pair = create_session(db, user, method=_first_factor(mfa_token, "mfa_enroll"), mfa_verified=True,
                          ip=client.ip, ua=client.user_agent)
    db.commit()
    return codes, pair


def _authenticator_row(db: Session, user_id: uuid.UUID) -> MfaFactor | None:
    """The user's authenticator app, whether or not its setup is confirmed."""
    return db.scalar(select(MfaFactor).where(MfaFactor.user_id == user_id, MfaFactor.kind == "totp"))


def totp_begin(db: Session, user: User) -> dict[str, str]:
    """Starts authenticator setup: returns the secret and an otpauth:// URI for a QR code."""
    factor = _authenticator_row(db, user.id)
    if factor is not None and factor.confirmed_at is not None:
        raise Conflict("An authenticator app is already set up. Remove it before adding a new one.",
                       code="MFA_ALREADY_ENROLLED")
    if factor is None:
        factor = MfaFactor(user_id=user.id, kind="totp")
        db.add(factor)
    secret = pyotp.random_base32()
    factor.secret_encrypted = encrypt(secret)
    factor.last_used_step = None
    db.commit()
    uri = pyotp.TOTP(secret).provisioning_uri(name=user.email, issuer_name=get_settings().app_name)
    return {"secret": secret, "otpauth_uri": uri}


def _new_recovery_codes(db: Session, user_id: uuid.UUID) -> list[str]:
    """Replaces any existing recovery codes. The raw codes are returned once, never stored."""
    db.execute(delete(RecoveryCode).where(RecoveryCode.user_id == user_id))
    codes = []
    for _ in range(RECOVERY_CODE_COUNT):
        raw = "".join(secrets.choice(KEY_ALPHABET) for _ in range(10))
        codes.append(f"{raw[:5]}-{raw[5:]}")
        db.add(RecoveryCode(user_id=user_id, code_hash=_recovery_digest(raw)))
    return codes


def totp_confirm(db: Session, user: User, code: str, ip: str | None) -> list[str]:
    """Finishes setup with a code from the app. Returns fresh recovery codes."""
    factor = _authenticator_row(db, user.id)
    if factor is None or factor.confirmed_at is not None:
        raise ValidationFailed("Start authenticator setup first.", code="MFA_SETUP_NOT_STARTED")
    if not _verify_totp(factor, normalize_code(code), utcnow()):
        raise invalid_code()
    factor.confirmed_at = utcnow()
    codes = _new_recovery_codes(db, user.id)
    _record_security(db, user, ip, "auth.mfa_enrolled", "Authenticator app added")
    db.commit()
    return codes


def regenerate_recovery_codes(db: Session, user: User, totp_code: str, ip: str | None) -> list[str]:
    factor = _totp_factor(db, user.id)
    if factor is None or not _verify_totp(factor, normalize_code(totp_code), utcnow()):
        db.commit()  # keep the replay-protection step
        raise invalid_code()
    codes = _new_recovery_codes(db, user.id)
    _record_security(db, user, ip, "auth.recovery_codes_regenerated", "Recovery codes replaced")
    db.commit()
    return codes


def remove_own_factor(db: Session, user: User, password: str, code: str, ip: str | None) -> None:
    """Needs the password and a current code (or a recovery code). Refused where 2FA is mandatory."""
    if mfa_required_for(user):
        raise PermissionDenied("Two-step verification is required for your role. Ask an administrator to reset "
                               "it if you lost your device.", code="MFA_REQUIRED_FOR_ROLE")
    if user.password_hash is not None and not verify_password(password, user.password_hash):
        raise invalid_credentials()  # accounts that only use Google/Apple have no password to check
    factor = _totp_factor(db, user.id)
    if factor is None:
        raise ValidationFailed("There's no authenticator app to remove.", code="MFA_NOT_ENROLLED")
    now = utcnow()
    code = normalize_code(code)
    if not (_verify_totp(factor, code, now) or _verify_recovery(db, user.id, code, now)):
        db.commit()
        raise invalid_code()
    db.delete(factor)
    db.execute(delete(RecoveryCode).where(RecoveryCode.user_id == user.id))
    _record_security(db, user, ip, "auth.mfa_removed", "Authenticator app removed")
    db.commit()


def mfa_status(db: Session, user: User) -> dict[str, Any]:
    unused_codes = db.scalars(
        select(RecoveryCode.id).where(RecoveryCode.user_id == user.id, RecoveryCode.used_at.is_(None))
    )
    return {
        "enrolled": bool(confirmed_factors(db, user.id)),
        "methods": mfa_methods(db, user),
        "required_for_role": mfa_required_for(user),
        "exempt": mfa_exempt(user),
        "recovery_codes_left": len(unused_codes.all()),
    }


#=============================================================================================
# Email verification                                                                        ||
#=============================================================================================

def _verify_code_digest(token_id: uuid.UUID, code: str) -> str:
    return token_digest(f"verifycode:{token_id}:{code}")


def _use_up_tokens(db: Session, model: Any, user_id: uuid.UUID, now: datetime) -> None:
    """The links already emailed to this user stop working. `model`: the confirmation or the reset token."""
    db.execute(update(model).where(model.user_id == user_id, model.used_at.is_(None)).values(used_at=now))


def _open_link(db: Session, model: Any, digest: str, now: datetime) -> tuple[Any, User] | tuple[None, None]:
    """The token behind an emailed link, locked, and its user. Nothing if it is unknown, used or expired."""
    token = db.scalar(select(model).where(model.token_hash == digest).with_for_update())
    user = db.get(User, token.user_id) if token is not None else None
    if token is None or user is None or token.used_at is not None or _expired(token.expires_at, now):
        return None, None
    return token, user


def issue_email_verification(db: Session, user: User) -> bool:
    """Sends a single-use link and a 6-digit code (both hashed at rest, expiring). Earlier unused ones
    stop working. The caller commits."""
    settings = get_settings()
    now = utcnow()
    _use_up_tokens(db, EmailVerificationToken, user.id, now)
    raw = new_token(32)
    token = EmailVerificationToken(
        user_id=user.id,
        email=user.email,
        token_hash=token_digest("verify:" + raw),
        created_at=now,
        expires_at=now + timedelta(hours=settings.email_verification_hours),
    )
    db.add(token)
    db.flush()
    code = new_numeric_code()
    token.code_hash = _verify_code_digest(token.id, code)
    link = f"{settings.public_app_url}/verify-email#token={raw}"  # fragment: never sent to servers or logs
    return send_transactional_email(db, user, "email_verification",
                             {"link": link, "code": code, "hours": settings.email_verification_hours},
                             key=f"verify:{token.id}")


def _limit_email_requests(db: Session, purpose: str, email: str, now: datetime) -> None:
    """Counts every request, not only failures, whether or not the account exists."""
    keys = [(f"{purpose}:" + token_digest(normalize_email(email))[:60], EMAIL_REQUEST_LIMIT)]
    security.check_throttle(db, keys, now, advice=" before asking for another email.")
    security.register_failure(db, keys, now)


def resend_email_verification(db: Session, email: str) -> None:
    """Public. Doesn't reveal whether the account exists: unknown emails are throttled the same way."""
    now = utcnow()
    _limit_email_requests(db, "verify", email, now)
    user = _user_by_email(db, normalize_email(email))
    if user is not None and user.status == "active" and user.email_verified_at is None:
        issue_email_verification(db, user)
    db.commit()


def _complete_email_verification(db: Session, token: EmailVerificationToken, user: User, ip: str | None) -> User:
    now = utcnow()
    token.used_at = now
    user.email_verified_at = now
    _record_security(db, user, ip, "auth.email_verified", "Email address confirmed")
    db.commit()
    return user


def confirm_email_verification(db: Session, raw: str, ip: str | None) -> User:
    """Confirms with the link token."""
    token, user = _open_link(db, EmailVerificationToken, token_digest("verify:" + raw), utcnow())
    if token is None or user is None or user.email != token.email:
        raise AppError("This confirmation link is invalid or has expired. Request a new one.",
                       code="VERIFY_LINK_INVALID", status_code=400)
    return _complete_email_verification(db, token, user, ip)


def _emailed_code(db: Session, user_id: uuid.UUID, email: str) -> EmailVerificationToken | None:
    """The newest unused code sent to this address, locked."""
    return db.scalar(
        select(EmailVerificationToken)
        .where(
            EmailVerificationToken.user_id == user_id,
            EmailVerificationToken.email == email,
            EmailVerificationToken.used_at.is_(None),
            EmailVerificationToken.code_hash.is_not(None),
        )
        .order_by(EmailVerificationToken.created_at.desc())
        .limit(1)
        .with_for_update()
    )


def _code_accepted(token: EmailVerificationToken, code: str, now: datetime) -> bool:
    return (
        not _expired(token.expires_at, now)
        and token.code_attempts < EmailVerificationToken.MAX_CODE_ATTEMPTS
        and constant_time_equals(token.code_hash or "", _verify_code_digest(token.id, code.strip()))
    )


def confirm_email_verification_code(db: Session, email: str, code: str, ip: str | None) -> User:
    """Confirms with the emailed 6-digit code. Unknown emails and wrong codes get the same answer;
    throttled per email and per IP, and each code allows five wrong tries."""
    now = utcnow()
    email = normalize_email(email)
    keys = [("verifycode:" + token_digest(email)[:60], GUESSES_PER_EMAIL),
            ("verifycode-ip:" + (ip or "unknown")[:60], GUESSES_PER_IP)]
    security.check_throttle(db, keys, now)
    user = _user_by_email(db, email)
    token = _emailed_code(db, user.id, email) if user is not None else None
    if user is None or token is None or not _code_accepted(token, code, now):
        if token is not None:
            token.code_attempts += 1
        security.register_failure(db, keys, now)
        db.commit()
        raise invalid_code()
    security.clear_throttle(db, keys)
    return _complete_email_verification(db, token, user, ip)


#=============================================================================================
# Password reset                                                                            ||
#=============================================================================================

def request_password_reset(db: Session, email: str, ip: str | None) -> None:
    """Public. Doesn't reveal whether the account exists: unknown emails are throttled the same way."""
    settings = get_settings()
    now = utcnow()
    _limit_email_requests(db, "reset", email, now)
    user = _user_by_email(db, normalize_email(email))
    if user is None or user.status != "active":
        db.commit()
        return
    raw = new_token(32)
    token = PasswordResetToken(user_id=user.id, token_hash=token_digest("reset:" + raw),
                           expires_at=now + timedelta(minutes=settings.password_reset_minutes))
    db.add(token)
    db.flush()
    link = f"{settings.public_app_url}/reset-password#token={raw}"
    send_transactional_email(db, user, "password_reset", {"link": link, "minutes": settings.password_reset_minutes},
                             key=f"reset:{token.id}")
    _record_security(db, user, ip, "auth.password_reset_requested", "Password reset requested")
    db.commit()


def confirm_password_reset(db: Session, raw: str, new_password: str, ip: str | None) -> None:
    now = utcnow()
    _, user = _open_link(db, PasswordResetToken, token_digest("reset:" + raw), now)
    if user is None:
        raise AppError("This reset link is invalid or has expired. Request a new one.",
                       code="RESET_LINK_INVALID", status_code=400)
    _require_strong_password(new_password, user.email)
    # Every outstanding reset link for this user stops working.
    _use_up_tokens(db, PasswordResetToken, user.id, now)
    _set_password(user, new_password, now)
    user.email_verified_at = user.email_verified_at or now  # the link arrived in their inbox
    revoke_all_sessions(db, user.id, "password_reset")
    _record_security(db, user, ip, "auth.password_reset_completed", "Password reset; all sessions signed out")
    db.commit()


def change_password(db: Session, user: User, body: Any, caller: Any) -> None:
    if not verify_password(body.current_password, user.password_hash):
        raise AppError("Your current password is incorrect.", code="INVALID_CREDENTIALS", status_code=400)
    _require_strong_password(body.new_password, user.email)
    _set_password(user, body.new_password, utcnow())
    revoke_all_sessions(db, user.id, "password_changed", except_id=caller.session_id)
    _record_security(db, user, caller.ip, "auth.password_changed", "Password changed; other sessions signed out")
    db.commit()


# ============================================================================================
# Single Sign-On                                                                            ||
#=============================================================================================

OAUTH_STATE_MINUTES = 10
_NO_USER = uuid.UUID(int=0)  # JWT subject for tokens issued before anyone is signed in


def _provider(key: str) -> Any:
    adapter = security.get_sso_provider(key)
    if adapter is None:
        raise NotFound("That sign-in provider isn't available.", code="SSO_UNKNOWN_PROVIDER")
    if not adapter.configured():
        raise AppError("Sign-in with this provider isn't set up yet. Use your email and password.",
                       code="SSO_NOT_CONFIGURED", status_code=501)
    return adapter


def sso_start(provider: str) -> tuple[str, str]:
    """Returns (the provider's consent URL, the binder to store in the browser's cookie)."""
    adapter = _provider(provider)
    nonce, binder = new_token(16), new_token(24)
    state = create_jwt_token(
        _NO_USER, "oauth_state", timedelta(minutes=OAUTH_STATE_MINUTES),
        {"prv": provider, "nonce": nonce, "bh": token_digest("oauth:" + binder)},
    )
    return adapter.authorization_url(state, nonce), binder


def _check_state(returned: OAuthReturn, provider: str) -> str:
    """Validates the returned state against this browser's binder. Returns the nonce."""
    claims = decode_jwt_token(returned.state or "", "oauth_state")
    if (
        claims is None
        or not returned.binder
        or claims.get("prv") != provider
        or not constant_time_equals(str(claims.get("bh", "")), token_digest("oauth:" + returned.binder))
    ):
        raise AppError("That sign-in attempt expired or didn't start in this browser. Start again.",
                       code="OAUTH_STATE_INVALID", status_code=400)
    return str(claims["nonce"])


def _user_for_identity(db: Session, identity: security.ProviderIdentity, email: str, ip: str | None) -> User | None:
    """The account this identity signs in to, if any. An account with the same address is linked to it
    when the provider has confirmed that address."""
    link = db.scalar(
        select(SsoIdentity).where(SsoIdentity.provider == identity.provider, SsoIdentity.subject == identity.subject)
    )
    user = db.get(User, link.user_id) if link is not None else None
    if user is not None or not (identity.email_verified and email):
        return user
    user = _user_by_email(db, email)
    if user is None:
        return None
    if user.email_verified_at is None:
        # Whoever created this account never proved they own the address; the provider just did.
        # Their password must not keep working on the real owner's account.
        user.password_hash = None
        revoke_all_sessions(db, user.id, "unverified_account_claimed")
    db.add(SsoIdentity(user_id=user.id, provider=identity.provider, subject=identity.subject, email=email))
    _record_security(db, user, ip, "auth.sso_linked", f"{identity.provider} account linked by verified email")
    return user


def _provider_identity(db: Session, provider: str, returned: OAuthReturn, ip: str | None) -> security.ProviderIdentity:
    adapter = _provider(provider)
    nonce = _check_state(returned, provider)
    try:
        return adapter.exchange(returned.code[:2000], nonce)
    except security.SsoFailed as exc:
        record_audit(db, "auth.sso_failed", category="security", ip=ip, summary=f"{provider} sign-in failed",
               meta={"reason": str(exc)[:100]})
        db.commit()
        raise AppError("That sign-in couldn't be completed. Start again.", code="SSO_FAILED", status_code=400) from exc


def _offer_signup(identity: security.ProviderIdentity, email: str) -> LoginOutcome:
    """No account yet: the signed token carries the confirmed identity to `sso_signup`."""
    if not (identity.email_verified and email):
        raise AppError("Your account with this provider has no confirmed email address.",
                       code="SSO_EMAIL_UNVERIFIED", status_code=400)
    token = create_jwt_token(
        _NO_USER, "sso_signup", timedelta(minutes=get_settings().sso_signup_minutes),
        {"prv": identity.provider, "sid": identity.subject, "email": email, "name": identity.name},
    )
    return LoginOutcome(signup_token=token, signup_email=email, signup_name=identity.name or None)


def sso_sign_in(db: Session, provider: str, returned: OAuthReturn, client: ClientInfo) -> LoginOutcome:
    identity = _provider_identity(db, provider, returned, client.ip)
    email = normalize_email(identity.email)
    user = _user_for_identity(db, identity, email, client.ip)
    if user is None:
        return _offer_signup(identity, email)
    if user.status != "active":
        db.commit()
        raise AppError("This account is disabled. Contact your institution.", code="ACCOUNT_DISABLED",
                       status_code=403)
    if user.email_verified_at is None and identity.email_verified and email == user.email:
        user.email_verified_at = utcnow()
    outcome = _finish_sign_in(db, user, f"sso:{provider}", client)
    db.commit()
    return outcome


def sso_signup(db: Session, profile: SignupProfile, *, signup_token: str, client: ClientInfo) -> LoginOutcome:
    """Creates the account for a Google/Apple identity, then signs in. The email comes from the
    provider (inside the signed token), never from the form."""
    claims = decode_jwt_token(signup_token, "sso_signup")
    if claims is None:
        raise AppError("That sign-up link has expired. Start again with Google or Apple.",
                       code="SSO_SIGNUP_EXPIRED", status_code=400)
    provider, subject = str(claims["prv"]), str(claims["sid"])
    if db.scalar(select(SsoIdentity.id).where(SsoIdentity.provider == provider, SsoIdentity.subject == subject)):
        raise Conflict("This account is already set up. Sign in instead.", code="ACCOUNT_EXISTS")
    user = signup(
        db,
        profile,
        email=str(claims["email"]),
        password=None,
        ip=client.ip,
        identity=security.ProviderIdentity(provider, subject, str(claims["email"]), True, str(claims.get("name", ""))),
    )
    assert user is not None  # with an SSO identity, signup either creates the user or raises
    outcome = _finish_sign_in(db, user, f"sso:{provider}", client)
    db.commit()
    return outcome


def linked_identities(db: Session, user_id: uuid.UUID) -> list[SsoIdentity]:
    return list(db.scalars(select(SsoIdentity).where(SsoIdentity.user_id == user_id).order_by(SsoIdentity.created_at)))


def unlink_identity(db: Session, user: User, identity_id: uuid.UUID, ip: str | None) -> None:
    """Refused when it's the only way left to sign in (no password and no other linked account)."""
    identity = _own_row(db, user, SsoIdentity, identity_id, NotFound("We couldn't find that linked account."))
    if user.password_hash is None and len(linked_identities(db, user.id)) <= 1:
        raise Conflict("Set a password first (use 'Forgot password'), or you won't be able to sign in.",
                       code="LAST_SIGN_IN_METHOD")
    db.delete(identity)
    _record_security(db, user, ip, "auth.sso_unlinked", f"{identity.provider} account unlinked")
    db.commit()

#=============================================================================================
# Account recovery by administrators                                                                     ||
#=============================================================================================


def _institution_row(db: Session, actor: Any, model: Any, row_id: uuid.UUID, missing: NotFound) -> Any:
    """The row, if it belongs to the actor's institution. Otherwise raises `missing`."""
    row = db.get(model, row_id)
    if row is None or row.institution_id != actor.institution_id:
        raise missing
    return row


def user_in_institution(db: Session, actor: Any, user_id: uuid.UUID) -> User:
    return _institution_row(db, actor, User, user_id, user_not_found())


def _recovery_target(db: Session, actor: Any, user_id: uuid.UUID) -> User:
    target = user_in_institution(db, actor, user_id)
    if target.id == actor.id:
        raise PermissionDenied("You can't do this to your own account. Ask another administrator.",
                               code="SELF_ACTION_DENIED")
    if "superadmin" in user_role_keys(target) and "superadmin" not in actor.roles:
        raise PermissionDenied("Only a super administrator can do this for a super administrator.",
                               code="ESCALATION_DENIED")
    if "admin" in user_role_keys(target) and not is_admin(actor):
        raise PermissionDenied("Only an administrator can do this for an administrator.", code="ESCALATION_DENIED")
    return target


def _require_reason(reason: str) -> str:
    reason = reason.strip()
    if len(reason) < 5:
        raise ValidationFailed("Add a reason of at least 5 characters.", code="REASON_REQUIRED")
    return reason[:300]


def _locked(db: Session, user: User, now: datetime) -> bool:
    rows = db.scalars(select(LoginThrottle).where(LoginThrottle.key.in_(security.account_keys(user))))
    locks = [as_utc(row.locked_until) for row in rows]
    return any(until is not None and until > now for until in locks)


def admin_account_status(db: Session, actor: Any, email: str) -> dict[str, Any]:
    """What an administrator needs to help someone sign in. No secrets, no academic data."""
    user = db.scalar(select(User).where(User.email == normalize_email(email),
                                        User.institution_id == actor.institution_id))
    if user is None:
        raise user_not_found()
    now = utcnow()
    return {
        "user_id": user.id,
        "email": user.email,
        "full_name": user.full_name,
        "status": user.status,
        "roles": sorted(user_role_keys(user)),
        "email_verified": user.email_verified_at is not None,
        "has_password": user.password_hash is not None,
        "mfa_enrolled": bool(confirmed_factors(db, user.id)),
        "linked_providers": sorted({i.provider for i in linked_identities(db, user.id)}),
        "active_sessions": len(list_sessions(db, user.id)),
        "locked": _locked(db, user, now),
        "last_login_at": user.last_login_at,
    }


def admin_reset_mfa(db: Session, actor: Any, user_id: uuid.UUID, reason: str) -> None:
    """Removes the user's authenticator app and recovery codes and signs them out everywhere. If 2FA
    is required for their role, they set it up again at their next sign-in."""
    target = _recovery_target(db, actor, user_id)
    reason = _require_reason(reason)
    db.execute(delete(MfaFactor).where(MfaFactor.user_id == target.id))
    db.execute(delete(RecoveryCode).where(RecoveryCode.user_id == target.id))
    count = revoke_all_sessions(db, target.id, "mfa_reset")
    _record_admin(db, actor, "auth.mfa_reset_by_admin", "Two-step verification reset by administrator",
                  target_type="user", target_id=target.id, meta={"reason": reason, "sessions_revoked": count},
                  category="security")
    db.commit()


def admin_sign_out_user(db: Session, actor: Any, user_id: uuid.UUID, reason: str) -> int:
    target = _recovery_target(db, actor, user_id)
    reason = _require_reason(reason)
    count = revoke_all_sessions(db, target.id, "revoked_by_admin")
    _record_admin(db, actor, "auth.sessions_revoked_by_admin", f"Signed out of {count} sessions by administrator",
                  target_type="user", target_id=target.id, meta={"reason": reason}, category="security")
    db.commit()
    return count


def admin_unlock_user(db: Session, actor: Any, user_id: uuid.UUID, reason: str) -> None:
    """Clears the account's sign-in and 2FA lockouts (not the per-IP ones)."""
    target = _recovery_target(db, actor, user_id)
    reason = _require_reason(reason)
    db.execute(delete(LoginThrottle).where(LoginThrottle.key.in_(security.account_keys(target))))
    _record_admin(db, actor, "auth.unlocked_by_admin", "Sign-in lockout cleared by administrator", target_type="user",
                  target_id=target.id, meta={"reason": reason}, category="security")
    db.commit()


# ==================================================================================================
# ROLES, USERS & REGISTRATION KEYS (ADMIN & RBAC)                                                 ||
# ==================================================================================================


def ensure_system_roles(db: Session) -> dict[str, Role]:
    """Ensure all built-in system roles and their default capabilities exist in the database."""
    roles = {
        r.key: r
        for r in db.scalars(select(Role).where(Role.is_system.is_(True), Role.institution_id.is_(None)))
    }
    for key, spec in SYSTEM_ROLES.items():
        role = roles.get(key)
        if role is None:
            role = Role(
                key=key,
                name=str(spec["name"]),
                is_system=True,
                default_scope=str(spec["scope"]),
                institution_id=None,
            )
            db.add(role)
            db.flush()
            roles[key] = role
        role.capabilities = [RoleCapability(capability=c) for c in spec["caps"]]
    db.flush()
    return roles


def list_roles(db: Session, institution_id: uuid.UUID | None) -> list[Role]:
    stmt = select(Role).where(
        (Role.institution_id == institution_id) | (Role.institution_id.is_(None))
    ).order_by(Role.is_system.desc(), Role.key.asc())
    return list(db.scalars(stmt).all())


def _check_role_scope(default_scope: str, caps: list[str]) -> None:
    if default_scope == "self" and (set(caps) & STAFF_ONLY):
        raise ValidationFailed(
            "Staff-only capabilities can't be granted to self-scoped roles.",
            code="ROLE_SCOPE_INVALID",
        )


def create_custom_role(db: Session, actor: Any, body: Any) -> Role:
    check_caps_known(body.capabilities)
    caps = sorted(set(body.capabilities))
    if body.key in SYSTEM_ROLES:
        raise Conflict("That role key is reserved for system use.", code="ROLE_KEY_RESERVED")
    _check_role_scope(body.default_scope, caps)
    ensure_no_escalation(actor, set(caps))
    if db.scalar(select(Role.id).where(Role.institution_id == actor.institution_id, Role.key == body.key)):
        raise Conflict("A role with that key already exists.", code="ROLE_KEY_EXISTS")

    role = Role(
        institution_id=actor.institution_id,
        key=body.key,
        name=body.name.strip(),
        description=(body.description or "").strip()[:500],
        default_scope=body.default_scope,
        is_system=False,
        capabilities=[RoleCapability(capability=c) for c in caps],
    )
    db.add(role)
    db.flush()
    _record_admin(db, actor, "access.role_created", f"Custom role '{role.key}' created by administrator",
                  target_type="role", target_id=role.id, meta={"capabilities": caps})
    db.commit()
    return role


def update_role_capabilities(db: Session, actor: Any, role_id: uuid.UUID, caps: list[str]) -> Role:
    role = _institution_row(db, actor, Role, role_id, NotFound("We couldn't find that custom role."))
    if role.is_system:
        raise PermissionDenied("System role capabilities cannot be modified directly.", code="SYSTEM_ROLE_READONLY")
    check_caps_known(caps)
    _check_role_scope(role.default_scope, caps)
    ensure_no_escalation(actor, set(caps))
    role.capabilities = [RoleCapability(capability=c) for c in sorted(set(caps))]
    _record_admin(db, actor, "access.role_updated", f"Capabilities updated for role '{role.key}'", target_type="role",
                  target_id=role.id, meta={"capabilities": sorted(set(caps))})
    db.commit()
    return role


def list_permission_overrides(db: Session, institution_id: uuid.UUID | None) -> dict[str, dict[str, bool]]:
    rows = db.scalars(select(PermissionOverride).where(PermissionOverride.institution_id == institution_id))
    return {row.role_key: {cap: on for cap, on in (row.overrides or {}).items() if cap in KNOWN_CAPABILITIES}
            for row in rows}


def _override_row(db: Session, actor: Any, role_key: str) -> PermissionOverride | None:
    """The institution's overrides for a role, if it has any. The role must be one that this
    institution (or the platform) actually defines."""
    if actor.institution_id is None:
        raise ValidationFailed("An institution is required to manage permission overrides.",
                               code="INSTITUTION_REQUIRED")
    role_exists = db.scalar(
        select(Role.id).where(
            Role.key == role_key,
            (Role.institution_id == actor.institution_id) | (Role.institution_id.is_(None)),
        )
    )
    if role_exists is None:
        raise NotFound("We couldn't find that role.", code="ROLE_NOT_FOUND")
    return db.scalar(
        select(PermissionOverride).where(
            PermissionOverride.institution_id == actor.institution_id,
            PermissionOverride.role_key == role_key,
        )
    )


def reset_permission_override(db: Session, actor: Any, role_key: str) -> None:
    row = _override_row(db, actor, role_key)
    if row is None:
        return
    db.delete(row)
    _record_admin(db, actor, "access.permission_override_reset", f"Permission overrides reset for role '{role_key}'")
    db.commit()


def update_permission_override(db: Session, actor: Any, role_key: str, overrides: dict[str, bool]) -> None:
    row = _override_row(db, actor, role_key)
    check_caps_known(set(overrides))
    ensure_no_escalation(actor, {cap for cap, allowed in overrides.items() if allowed})
    ensure_roles_stay_manageable(role_key, overrides)
    if row is None:
        row = PermissionOverride(institution_id=actor.institution_id, role_key=role_key)
        db.add(row)
    # The finer permissions, which the web page of `role_permissions.py` switches, stay as they are.
    finer = {cap: on for cap, on in (row.overrides or {}).items() if cap not in KNOWN_CAPABILITIES}
    row.overrides = finer | overrides
    row.updated_by = actor.id
    _record_admin(db, actor, "access.permission_override_updated",
                  f"Permission overrides updated for role '{role_key}'", meta={"overrides": dict(overrides)})
    db.commit()


def list_role_grants(db: Session, actor: Any, user_id: uuid.UUID) -> list[UserRole]:
    target = user_in_institution(db, actor, user_id)
    return sorted(target.roles, key=lambda grant: (grant.role.key, grant.created_at))


def list_scopes(db: Session, institution_id: uuid.UUID | None) -> dict[str, list[dict[str, Any]]]:
    """The departments, programs and sections that a role or registration key can be limited to."""
    departments = db.execute(select(Department.id, Department.code, Department.name)
                             .where(Department.institution_id == institution_id).order_by(Department.code))
    programs = db.execute(select(Program.id, Program.code, Program.name)
                          .where(Program.institution_id == institution_id).order_by(Program.code))
    sections = db.execute(
        select(Section.id, Section.code, Course.code, Term.code).select_from(Section)
        .join(Course, Course.id == Section.course_id).join(Term, Term.id == Course.term_id)
        .where(Course.institution_id == institution_id)
        .order_by(Term.start_date.desc(), Course.code, Section.code)
    )
    return {
        "departments": [{"id": row_id, "name": f"{code} · {name}"} for row_id, code, name in departments],
        "programs": [{"id": row_id, "name": f"{code} · {name}"} for row_id, code, name in programs],
        "sections": [{"id": row_id, "name": f"{course} · section {code} · {term}"}
                     for row_id, code, course, term in sections],
    }


def revoke_role(db: Session, actor: Any, user_id: uuid.UUID, grant_id: uuid.UUID) -> None:
    target = user_in_institution(db, actor, user_id)
    grant = db.get(UserRole, grant_id)
    if grant is None or grant.user_id != target.id:
        raise NotFound("We couldn't find that role assignment.")
    if grant.role.key == "superadmin" and "superadmin" not in getattr(actor, "roles", []):
        raise PermissionDenied("Only a super administrator can revoke a superadmin role.", code="ESCALATION_DENIED")
    role_key = grant.role.key
    db.delete(grant)
    _record_admin(db, actor, "access.role_revoked", f"Revoked role '{role_key}' from user", target_type="user",
                  target_id=target.id, meta={"role": role_key, "grant_id": str(grant_id)})
    db.commit()


def list_users(db: Session, institution_id: uuid.UUID | None) -> list[User]:
    if institution_id is None:
        return []
    return list(
        db.scalars(
            select(User)
            .where(User.institution_id == institution_id)
            .options(selectinload(User.roles))
            .order_by(User.full_name, User.email)
        ).all()
    )


def _add_user(db: Session, actor: Any, email: str, full_name: str, user_timezone: str) -> User:
    user = User(
        institution_id=actor.institution_id,
        email=email,
        full_name=full_name[:200],
        timezone=user_timezone or "UTC",
    )
    db.add(user)
    db.flush()
    db.add(UserPreferences(user_id=user.id))
    _record_admin(db, actor, "access.user_created", "User account created by administrator", target_type="user",
                  target_id=user.id)
    return user


def create_user(db: Session, actor: Any, body: Any) -> User:
    email = normalize_email(body.email)
    full_name = " ".join(body.full_name.split())
    if not full_name:
        raise ValidationFailed("Enter a full name.", code="NAME_REQUIRED")
    if _user_by_email(db, email):
        raise Conflict("A user with that email already exists.", code="EMAIL_EXISTS")

    user = _add_user(db, actor, email, full_name, body.timezone)
    if body.role_key:
        scope_type = "self" if body.role_key == "student" else "institution"
        grant_role(db, actor, user, body.role_key, scope_type, None)
    issue_email_verification(db, user)
    db.commit()
    return user


def administrators(db: Session, institution_id: uuid.UUID) -> list[User]:
    """Everyone with administrator access, disabled accounts included."""
    return list(db.scalars(
        select(User).where(User.institution_id == institution_id, User.roles.any(
            UserRole.role.has(Role.key.in_(("admin", "superadmin")))))
    ))


def recover_admin(db: Session, institution_id: uuid.UUID, email: str, password: str) -> User:
    """Creates the administrator of an institution that has none. It checks nobody's permissions, so only
    `app/recover_admin.py` may call it, never a request. The caller commits."""
    # The lock makes a second run wait, so that it sees the administrator of the first.
    institution = db.scalar(select(Institution).where(Institution.id == institution_id).with_for_update())
    if institution is None:
        raise NotFound("We couldn't find that institution.")
    if administrators(db, institution.id):
        raise Conflict("This institution already has an administrator.", code="ADMIN_EXISTS")
    email = normalize_email(email)
    _require_strong_password(password, email)
    if _user_by_email(db, email):
        raise Conflict("A user with that email already exists.", code="EMAIL_EXISTS")

    now = utcnow()
    user = User(institution_id=institution.id, email=email, full_name="Administrator", email_verified_at=now)
    _create_account(db, user, password, None, now)
    operator = SimpleNamespace(id=None, institution_id=institution.id, ip=None, roles=["superadmin"])
    grant_role(db, operator, user, "admin", "institution", None)
    _record_admin(db, operator, "access.admin_recovered", "Administrator created on the server's command line",
                  target_type="user", target_id=user.id)
    return user


def admin_set_user_status(db: Session, actor: Any, user_id: uuid.UUID, status: str, reason: str) -> User:
    if status not in ("active", "disabled"):
        raise ValidationFailed("Status must be 'active' or 'disabled'.", code="INVALID_STATUS")
    target = _recovery_target(db, actor, user_id)
    reason = _require_reason(reason)
    target.status = status
    revoked = 0
    if status == "disabled":
        revoked = revoke_all_sessions(db, target.id, "account_disabled")
    _record_admin(db, actor, f"access.user_{status}", f"Account set to '{status}' by administrator", target_type="user",
                  target_id=target.id, meta={"reason": reason, "sessions_revoked": revoked}, category="security")
    db.commit()
    return target


def list_registration_keys(db: Session, institution_id: uuid.UUID | None) -> list[RegistrationKey]:
    if institution_id is None:
        return []
    return list(
        db.scalars(
            select(RegistrationKey)
            .where(RegistrationKey.institution_id == institution_id)
            .order_by(RegistrationKey.created_at.desc())
        ).all()
    )


def revoke_registration_key(db: Session, actor: Any, key_id: uuid.UUID, reason: str) -> None:
    key_row = _institution_row(db, actor, RegistrationKey, key_id,
                               NotFound("We couldn't find that registration key."))
    if key_row.revoked_at is not None:
        return
    reason = _require_reason(reason)
    key_row.revoked_at = utcnow()
    _record_admin(db, actor, "access.registration_key_revoked", f"Registration key ••••{key_row.key_hint} revoked",
                  target_type="registration_key", target_id=key_row.id, meta={"reason": reason})
    db.commit()


def issue_guardian_invite(db: Session, student: User, body: Any, ip: str | None) -> tuple[GuardianInvite, str]:
    if not (1 <= body.expires_in_days <= INVITE_MAX_DAYS):
        raise ValidationFailed(f"Guardian invite validity must be 1-{INVITE_MAX_DAYS} days.", code="INVALID_EXPIRES")
    raw = "GRD-" + human_code(3)
    invite = GuardianInvite(
        student_id=student.id,
        code_hash=guardian_code_digest(raw),
        code_hint=raw[-4:],
        guardian_email=normalize_email(body.guardian_email) if body.guardian_email else "",
        relation=body.relation.strip()[:40],
        permitted_fields=list(body.permitted_fields),
        notify=body.notify,
        expires_at=utcnow() + timedelta(days=body.expires_in_days),
    )
    db.add(invite)
    db.flush()
    record_audit(
        db,
        "access.guardian_invite_issued",
        category="access",
        actor_id=student.id,
        institution_id=student.institution_id,
        target_type="guardian_invite",
        target_id=invite.id,
        ip=ip,
        summary=f"Guardian invite ••••{invite.code_hint} created",
    )
    db.commit()
    return invite, raw


def list_guardian_links(db: Session, student_id: uuid.UUID) -> list[GuardianLink]:
    return list(
        db.scalars(
            select(GuardianLink)
            .where(GuardianLink.student_id == student_id, GuardianLink.revoked_at.is_(None))
            .order_by(GuardianLink.created_at.desc())
        ).all()
    )


def list_family(db: Session, user: User) -> list[dict[str, Any]]:
    """The user's active guardian links, from either side, with the other person's name."""
    rows = db.execute(
        select(GuardianLink, User.full_name, GuardianInvite.relation)
        .join(User, or_(
            and_(GuardianLink.student_id == user.id, User.id == GuardianLink.guardian_id),
            and_(GuardianLink.guardian_id == user.id, User.id == GuardianLink.student_id),
        ))
        .outerjoin(GuardianInvite, GuardianInvite.id == GuardianLink.invite_id)
        .where(GuardianLink.status == "active", GuardianLink.revoked_at.is_(None))
        .order_by(User.full_name)
    )
    return [{"id": link.id, "name": name, "person_is": "guardian" if link.student_id == user.id else "student",
             "relation": relation or "", "permitted_fields": list(link.permitted_fields or []),
             "created_at": link.created_at} for link, name, relation in rows]


def revoke_guardian_link(db: Session, actor_user: User, link_id: uuid.UUID, ip: str | None = None) -> None:
    link = db.get(GuardianLink, link_id)
    if link is None or (link.student_id != actor_user.id and link.guardian_id != actor_user.id):
        raise NotFound("We couldn't find that guardian link.")
    if link.revoked_at is None:
        link.revoked_at = utcnow()
        link.status = "revoked"
        record_audit(
            db,
            "access.guardian_link_revoked",
            category="access",
            actor_id=actor_user.id,
            institution_id=actor_user.institution_id,
            target_type="guardian_link",
            target_id=link.id,
            ip=ip,
            summary="Guardian link revoked",
        )
        db.commit()


def _check_daily_ratios(ratios: Any) -> None:
    known = INSTITUTION_SETTING_DEFAULTS["workload.daily_thresholds"].keys()
    if not isinstance(ratios, dict) or set(ratios) - known or any(
        type(v) not in (float, int) or not 0 < v < float("inf") for v in ratios.values()
    ):
        raise ValidationFailed("Invalid daily workload ratios.")


def _check_major_types(kinds: Any) -> None:
    if not isinstance(kinds, list) or not kinds or any(k not in ASSESSMENT_TYPES for k in kinds):
        raise ValidationFailed("Choose valid major assessment types.")


def _check_timezone(name: Any) -> None:
    try:
        ZoneInfo(name)
    except (TypeError, ValueError, ZoneInfoNotFoundError) as exc:
        raise ValidationFailed("Choose a valid time zone.") from exc


def _check_settings(settings_patch: dict[str, Any]) -> None:
    for key, high in (("workload.spread_days", 30), ("clash.window_hours", 168), ("clash.suggestion_days", 30)):
        value = settings_patch.get(key, 1)
        if type(value) is not int or not 1 <= value <= high:
            raise ValidationFailed(f"{key} must be an integer between 1 and {high}.")
    for key in ("workload.daily_threshold_hours", "workload.weekly_threshold_hours"):
        value = settings_patch.get(key, 1)
        if type(value) not in (float, int) or not 0 < value <= 168:
            raise ValidationFailed(f"{key} must be positive and at most 168.")
    for key, check in (
        ("workload.daily_thresholds", _check_daily_ratios),
        ("clash.major_types", _check_major_types),
        ("timezone", _check_timezone),
    ):
        if key in settings_patch:
            check(settings_patch[key])
    unknown = set(settings_patch) - set(INSTITUTION_SETTING_DEFAULTS) - {"timezone"}
    if unknown:
        raise ValidationFailed("Unknown setting(s): " + ", ".join(sorted(unknown)), code="UNKNOWN_SETTING")


def read_institution_settings(db: Session, institution_id: uuid.UUID | None) -> dict[str, Any]:
    """Every setting with the value in use: the stored one, or else the default."""
    return {"timezone": "UTC", **INSTITUTION_SETTING_DEFAULTS, **institution_settings(db, institution_id)}


def update_institution_settings(db: Session, actor: Any, settings_patch: dict[str, Any]) -> Institution:
    if actor.institution_id is None:
        raise ValidationFailed("An institution is required.", code="INSTITUTION_REQUIRED")
    inst = db.get(Institution, actor.institution_id)
    if inst is None:
        raise NotFound("We couldn't find that institution.")
    _check_settings(settings_patch)
    current = dict(inst.settings or {})
    current.update(settings_patch)
    inst.settings = current
    record_audit(
        db,
        "institution.settings_updated",
        category="access",
        actor_id=actor.id,
        institution_id=inst.id,
        target_type="institution",
        target_id=inst.id,
        ip=getattr(actor, "ip", None),
        summary="Institution settings updated",
        meta={"keys": sorted(settings_patch.keys())},
    )
    db.commit()
    return inst


# ==================================================================================================
# FEATURE 12: WEEKLY WORKLOAD HEATMAP
# ==================================================================================================

def _caller(db: Session, actor: Any) -> User:
    user = db.get(User, actor.id)
    if user is None:
        raise PermissionDenied()
    return user


def _zone(user: User) -> tzinfo:
    try:
        return ZoneInfo(user.timezone or "UTC")
    except ZoneInfoNotFoundError:
        return timezone.utc


def _day_start(day: date, tz: tzinfo) -> datetime:
    """Local midnight, in UTC."""
    return datetime.combine(day, time.min, tzinfo=tz).astimezone(timezone.utc)


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _institution_sections(institution_id: uuid.UUID) -> Select:
    return (
        select(Section.id)
        .join(Course, Course.id == Section.course_id)
        .where(Course.institution_id == institution_id)
    )


def _enrolled_sections(actor: Any) -> Select:
    return select(Enrollment.section_id).where(
        Enrollment.student_id == actor.id, Enrollment.status == "active"
    )


def _granted_sections(db: Session, actor: Any) -> set[uuid.UUID]:
    """The institution's sections that the caller's role grants reach."""
    scopes: dict[str, set[uuid.UUID]] = defaultdict(set)
    for scope_type, scope_id in db.execute(
        select(UserRole.scope_type, UserRole.scope_id)
        .join(Role, Role.id == UserRole.role_id)
        .where(UserRole.user_id == actor.id)
    ):
        scopes[scope_type].add(scope_id)
    institution_wide = "institution" in scopes or bool(set(actor.roles) & {"admin", "superadmin", "registrar"})
    section_ids, program_ids, department_ids = (scopes[kind] - {None} for kind in ("section", "program", "department"))
    if department_ids:
        program_ids.update(
            db.scalars(select(Program.id).where(Program.department_id.in_(department_ids)))
        )
    if program_ids:
        section_ids.update(
            db.scalars(_institution_sections(actor.institution_id).where(Course.program_id.in_(program_ids)))
        )
    if institution_wide:
        section_ids.update(db.scalars(_institution_sections(actor.institution_id)))
    if section_ids:
        section_ids = set(
            db.scalars(_institution_sections(actor.institution_id).where(Section.id.in_(section_ids)))
        )
    return section_ids


def _published_assessments(institution_id: uuid.UUID) -> Select:
    """Each published assessment with its course and section, in order of deadline."""
    return (
        select(Assessment, Course, Assessment.section_id)
        .join(Section, Section.id == Assessment.section_id)
        .join(Course, Course.id == Section.course_id)
        .where(Course.institution_id == institution_id, Assessment.state == "published")
        .order_by(Assessment.due_at)
    )


def _visible_sections(db: Session, actor: Any) -> tuple[set[uuid.UUID], bool]:
    """Return readable section IDs and whether the caller is a student looking at self."""
    if actor.institution_id is None:
        raise PermissionDenied()
    if "student" in actor.roles:
        return set(db.scalars(_enrolled_sections(actor))), True
    if "courses.read" not in actor.capabilities:
        raise PermissionDenied()
    section_ids = _granted_sections(db, actor)
    if not section_ids:
        raise PermissionDenied()
    return section_ids, False


def _spread_days(settings: dict) -> int:
    return max(1, min(int(setting_value(settings, "workload.spread_days")), 30))


def _study_days(due_day: date, spread_days: int, first: date, last: date) -> list[date]:
    """The days a task's hours are spread over: its due day and those before it, from `first` to `last`."""
    days = (due_day - timedelta(days=offset) for offset in range(spread_days))
    return [day for day in days if first <= day <= last]


def _daily_ratio(settings: dict, name: str) -> float:
    """One of the daily workload ratios. An institution may have stored only some of them."""
    default = INSTITUTION_SETTING_DEFAULTS["workload.daily_thresholds"][name]
    return float(settings.get("workload.daily_thresholds", {}).get(name, default))


def _heavy_limit(settings: dict) -> float:
    return _daily_ratio(settings, "heavy_max") or 1.0


def _load_level(ratio: float, settings: dict) -> str:
    if ratio > _heavy_limit(settings):
        return "overloaded"
    if ratio >= _daily_ratio(settings, "moderate_max"):
        return "heavy"
    if ratio >= _daily_ratio(settings, "light_max"):
        return "moderate"
    return "light"


def _section_members(
    db: Session, institution_id: uuid.UUID, section_ids: set[uuid.UUID], self_id: uuid.UUID | None
) -> tuple[dict[uuid.UUID, set[uuid.UUID]], dict[uuid.UUID, UserPreferences | None]]:
    """The active students of each section, and every student's preferences. Only `self_id`, if given."""
    enrollments = db.execute(
        select(Enrollment.student_id, Enrollment.section_id, UserPreferences)
        .join(User, User.id == Enrollment.student_id)
        .outerjoin(UserPreferences, UserPreferences.user_id == User.id)
        .where(Enrollment.section_id.in_(section_ids), Enrollment.status == "active",
               User.institution_id == institution_id)
    ).all()
    members_by_section: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    prefs_by_student: dict[uuid.UUID, UserPreferences | None] = {}
    for student_id, section_id, prefs in enrollments:
        if self_id is not None and student_id != self_id:
            continue
        members_by_section[section_id].add(student_id)
        prefs_by_student[student_id] = prefs
    return members_by_section, prefs_by_student


@dataclass(frozen=True)
class Cohort:
    """Whose workload a heatmap shows, and the settings it is measured with."""

    members_by_section: dict[uuid.UUID, set[uuid.UUID]]
    prefs_by_student: dict[uuid.UUID, UserPreferences | None]
    self_only: bool
    settings: dict
    tz: tzinfo


@dataclass(frozen=True)
class DailyEffort:
    """Hours per day and student, and the tasks of each day."""

    hours: dict[date, dict[uuid.UUID, float]] = field(default_factory=lambda: defaultdict(lambda: defaultdict(float)))
    tasks: dict[date, dict[uuid.UUID, dict]] = field(default_factory=lambda: defaultdict(dict))


def _spread_effort(rows: Any, days: list[date], cohort: Cohort) -> DailyEffort:
    """Spreads each assessment's estimated hours over the study days before its deadline."""
    spread = _spread_days(cohort.settings)
    effort = DailyEffort()
    task_students: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    task_rows: dict[uuid.UUID, tuple[Assessment, Course]] = {}
    for assessment, course, section_id in rows:
        task_rows[assessment.id] = (assessment, course)
        task_students[assessment.id].update(cohort.members_by_section.get(section_id, set()))

    for assessment_id, (assessment, course) in task_rows.items():
        members = task_students[assessment_id]
        due = as_utc(assessment.due_at)
        daily_each = max(0.0, float(assessment.estimated_effort_hours or 0.0)) / spread
        task = {
            "id": str(assessment.id),
            "title": assessment.title,
            "course_code": course.code,
            "course_title": course.title,
            "hours": round(daily_each * max(1, len(members)), 2),
            "hours_per_student": round(daily_each, 2),
            "due_at": due.isoformat(),
        }
        for day in _study_days(due.astimezone(cohort.tz).date(), spread, days[0], days[-1]):
            for student_id in members:
                effort.hours[day][student_id] += daily_each
            effort.tasks[day][assessment_id] = task
    return effort


def _add_cards(effort: DailyEffort, cards: Any, cohort: Cohort) -> None:
    """Cards contribute once on their deadline. Other team members see the milestone
    without inheriting the assignee's estimated hours."""
    for card, board, course in cards:
        due = as_utc(card.due_at)
        day = due.astimezone(cohort.tz).date()
        assigned = card.assignee_id in cohort.members_by_section[board.section_id]
        hours = card.estimated_hours if assigned else 0.0
        if assigned:
            effort.hours[day][card.assignee_id] += hours
        effort.tasks[day][card.id] = {
            "id": str(card.id), "type": "project_card", "board_id": str(board.id),
            "title": card.title, "course_code": course.code, "course_title": course.title,
            "hours": hours, "hours_per_student": hours, "due_at": due.isoformat(),
        }


def _day_summary(day: date, effort: DailyEffort, cohort: Cohort) -> dict:
    tasks = sorted(effort.tasks[day].values(), key=lambda task: (task["course_code"], task["title"]))
    total = sum(effort.hours[day].values())
    student_count = len(cohort.prefs_by_student)
    available = sum(
        max(0.0, float(prefs.daily_available_hours or 0.0)) if prefs else DEFAULT_DAILY_HOURS
        for prefs in cohort.prefs_by_student.values()
    ) or (DEFAULT_DAILY_HOURS if cohort.self_only else 0.0)
    ratio = total / available if available else 0.0
    mean = total / max(1, student_count)
    return {
        "date": day.isoformat(),
        "day": day.strftime("%A"),
        "hours": round(total if cohort.self_only else mean, 2),
        "combined_hours": round(total, 2),
        "assignments": len(tasks),
        "deadlines": [task["title"] for task in tasks],
        "courses": sorted({task["course_code"] for task in tasks}),
        "tasks": tasks,
        "students": student_count,
        "ratio": round(ratio, 3),
        "intensity": round(min(ratio / _heavy_limit(cohort.settings), MAX_INTENSITY), 3),
        "level": _load_level(ratio, cohort.settings),
    }


def _cells(db: Session, actor: Any, days: list[date], sections: set[uuid.UUID], self_only: bool) -> list[dict]:
    if not days:
        return []
    user = _caller(db, actor)
    tz = _zone(user)
    settings = institution_settings(db, actor.institution_id)
    members, prefs = _section_members(db, actor.institution_id, sections, actor.id if self_only else None)
    if self_only and user.id not in prefs:
        prefs[user.id] = user.preferences
    cohort = Cohort(members, prefs, self_only, settings, tz)

    first, end = _day_start(days[0], tz), _day_start(days[-1] + timedelta(days=1), tz)
    # Effort spreads backward, so later deadlines can contribute to the visible days.
    effort_end = _day_start(days[-1] + timedelta(days=_spread_days(settings)), tz)
    assessments = db.execute(
        _published_assessments(actor.institution_id).where(
            Assessment.section_id.in_(sections), Assessment.due_at >= first, Assessment.due_at < effort_end
        )
    ).all()
    effort = _spread_effort(assessments, days, cohort)
    cards = _scheduled_cards(db, actor, first, end)
    _add_cards(effort, [(card, board, course) for card, board, course, done in cards
                        if board.section_id in sections and not done], cohort)
    return [_day_summary(day, effort, cohort) for day in days]


def heatmap_cells(db: Session, actor: Any, weeks: int = 4, start: date | None = None) -> dict:
    if not 1 <= weeks <= MAX_HEATMAP_WEEKS:
        raise ValidationFailed(f"Choose between 1 and {MAX_HEATMAP_WEEKS} weeks.", code="BAD_WEEKS")
    sections, self_only = _visible_sections(db, actor)
    user = _caller(db, actor)
    today = utcnow().astimezone(_zone(user)).date()
    if start is not None and start.weekday() != 0:
        raise ValidationFailed("The heatmap start date must be a Monday.", code="BAD_WEEK_START")
    if start is not None and abs((start - today).days) > MAX_START_DISTANCE_DAYS:
        raise ValidationFailed("Choose a start date within five years of today.", code="BAD_WEEK_START")
    week_start = start or _monday(today)
    days = [week_start + timedelta(days=i) for i in range(weeks * 7)]
    cells = _cells(db, actor, days, sections, self_only)
    return {"week_start": week_start.isoformat(), "weeks": weeks,
            "students": cells[0]["students"] if cells else 0, "days": cells}


def _current_term(db: Session, institution_id: uuid.UUID) -> Term:
    """The active term today falls in, or else the next one to start."""
    today = utcnow().date()
    terms = list(
        db.scalars(
            select(Term)
            .where(Term.institution_id == institution_id, Term.status == "active")
            .order_by(Term.start_date)
        )
    )
    current = next((term for term in terms if term.start_date <= today <= term.end_date), None)
    term = current or next((term for term in terms if term.start_date > today), None)
    if term is None:
        raise term_not_found()
    return term


def _week_summary(monday: date, days: list[dict]) -> dict:
    hours = round(sum(cell["combined_hours"] for cell in days), 2)
    return {
        "week_start": monday.isoformat(),
        "hours": hours,
        "level": max((cell["level"] for cell in days), default="light", key=LOAD_LEVELS.index),
        "deadlines": [task for cell in days for task in cell["tasks"]],
    }


def term_heatmap(db: Session, actor: Any) -> dict:
    sections, self_only = _visible_sections(db, actor)
    if actor.institution_id is None:
        raise PermissionDenied()
    term = _current_term(db, actor.institution_id)
    first = _monday(term.start_date)
    week_count = ((term.end_date - first).days // 7) + 1
    all_days = [first + timedelta(days=i) for i in range((term.end_date - first).days + 1)]
    cells = _cells(db, actor, all_days, sections, self_only)
    by_week: dict[date, list[dict]] = defaultdict(list)
    for cell in cells:
        by_week[_monday(date.fromisoformat(cell["date"]))].append(cell)
    mondays = [first + timedelta(weeks=index) for index in range(week_count)]
    weeks = [_week_summary(monday, by_week[monday]) for monday in mondays]
    peak = max(range(len(weeks)), key=lambda index: weeks[index]["hours"]) if weeks else None
    return {
        "term": {"id": str(term.id), "code": term.code, "name": term.name,
                 "start_date": term.start_date.isoformat(), "end_date": term.end_date.isoformat()},
        "students": cells[0]["students"] if cells else 0,
        "weeks": weeks,
        "peak_week_start": weeks[peak]["week_start"] if peak is not None else None,
    }


# FEATURE 13: DEADLINE CLASHES AND OVERLOADS

@dataclass(frozen=True)
class ClashRules:
    """An institution's settings for clashes, overloads and suggested dates."""

    major_types: set[str]
    window_hours: int
    spread_days: int
    suggestion_days: int
    heavy_limit: float
    daily_hours: float
    weekly_hours: float
    tz: tzinfo

    @classmethod
    def from_settings(cls, settings: dict) -> ClashRules:
        try:
            tz: tzinfo = ZoneInfo(str(settings.get("timezone", "UTC")))
        except (ZoneInfoNotFoundError, ValueError):
            tz = timezone.utc
        return cls(
            major_types={str(kind).casefold() for kind in setting_value(settings, "clash.major_types")},
            window_hours=max(1, min(int(setting_value(settings, "clash.window_hours")), 168)),
            spread_days=_spread_days(settings),
            suggestion_days=max(1, min(int(setting_value(settings, "clash.suggestion_days")), 30)),
            heavy_limit=_heavy_limit(settings),
            daily_hours=settings.get("workload.daily_threshold_hours", float("inf")),
            weekly_hours=float(setting_value(settings, "workload.weekly_threshold_hours")),
            tz=tz,
        )

    def limits_for(self, prefs: UserPreferences | None) -> tuple[float, float]:
        """The hours a student can take on per day and per week."""
        daily = prefs.daily_available_hours if prefs else DEFAULT_DAILY_HOURS
        weekly = prefs.available_hours_per_week if prefs else DEFAULT_WEEKLY_HOURS
        return min(daily * self.heavy_limit, self.daily_hours), min(weekly, self.weekly_hours)

    def clash(self, a: datetime, b: datetime) -> bool:
        return (abs(a - b) <= timedelta(hours=self.window_hours)
                or a.astimezone(self.tz).date() == b.astimezone(self.tz).date())


def _load_tasks(
    db: Session,
    institution_id: uuid.UUID,
    term: Term,
    section_scope: set[uuid.UUID] | None,
    self_id: uuid.UUID | None,
) -> tuple[list[dict], dict[uuid.UUID, UserPreferences | None]]:
    """The published assessments that have students, and those students' preferences."""
    stmt = _published_assessments(institution_id).where(Course.term_id == term.id)
    if section_scope is not None:
        stmt = stmt.where(Assessment.section_id.in_(section_scope))
    rows = db.execute(stmt).all()
    if not rows:
        return [], {}

    section_ids = {section_id for _, _, section_id in rows}
    members_by_section, prefs_by_student = _section_members(db, institution_id, section_ids, self_id)

    task_data: dict[uuid.UUID, dict] = {}
    for assessment, course, section_id in rows:
        entry = task_data.setdefault(assessment.id, {
            "id": str(assessment.id), "title": assessment.title, "type": assessment.kind,
            "course_code": course.code, "due_at": as_utc(assessment.due_at).astimezone(timezone.utc),
            "release_at": as_utc(assessment.release_at),
            "hours": max(0.0, float(assessment.estimated_effort_hours or 0)),
            "members": set(),
        })
        entry["members"].update(members_by_section.get(section_id, set()))

    return [t for t in task_data.values() if t["members"]], prefs_by_student


def _described_tasks(items: list[dict]) -> list[dict]:
    return [{"id": t["id"], "title": t["title"], "course_code": t["course_code"], "due_at": t["due_at"].isoformat()}
            for t in sorted({t["id"]: t for t in items}.values(), key=lambda t: (t["due_at"], t["title"]))]


def _clash_alert(left: dict, right: dict, delta_hours: float) -> dict:
    return {
        "type": "deadline_clash", "severity": "high", "assessment_ids": [left["id"], right["id"]],
        "titles": [left["title"], right["title"]], "course_codes": [left["course_code"], right["course_code"]],
        "due_at": [left["due_at"].isoformat(), right["due_at"].isoformat()],
        "affected_students": len(left["members"] & right["members"]), "within_hours": round(delta_hours, 2),
        "assessments": _described_tasks([left, right]),
    }


def _find_clashes(major: list[dict], rules: ClashRules) -> list[dict]:
    """`major` is in order of deadline, so the search for a task ends at the first one too far away."""
    alerts: list[dict] = []
    for index, left in enumerate(major):
        for right in major[index + 1:]:
            delta_hours = abs((right["due_at"] - left["due_at"]).total_seconds()) / 3600
            if delta_hours > max(rules.window_hours, SAME_DAY_HOURS):
                break
            if left["members"] & right["members"] and rules.clash(left["due_at"], right["due_at"]):
                alerts.append(_clash_alert(left, right, delta_hours))
    return alerts


def _daily_load(
    tasks: list[dict], term: Term, rules: ClashRules
) -> tuple[dict[tuple[uuid.UUID, date], float], dict[date, list[dict]]]:
    """Hours per student and day, and the tasks of each day."""
    # Spread estimated effort over the configured study days preceding each deadline.
    daily_load: dict[tuple[uuid.UUID, date], float] = defaultdict(float)
    tasks_by_day: dict[date, list[dict]] = defaultdict(list)
    for task in tasks:
        due_day = task["due_at"].astimezone(rules.tz).date()
        daily_hours = task["hours"] / rules.spread_days
        for day in _study_days(due_day, rules.spread_days, term.start_date, term.end_date):
            tasks_by_day[day].append(task)
            for student_id in task["members"]:
                daily_load[(student_id, day)] += daily_hours
    return daily_load, tasks_by_day


def _overloaded_students(
    load: dict[tuple[uuid.UUID, date], float], limits: dict[uuid.UUID, float]
) -> list[tuple[date, list[tuple[uuid.UUID, float, float]]]]:
    """Each day (or Monday) with the students over their limit: their ID, hours and limit."""
    over: dict[date, list[tuple[uuid.UUID, float, float]]] = defaultdict(list)
    for (student_id, day), hours in load.items():
        if hours > limits[student_id] + HOURS_TOLERANCE:
            over[day].append((student_id, hours, limits[student_id]))
    return sorted(over.items())


OVERLOAD_DATE_FIELDS = {"daily_overload": "date", "weekly_overload": "week_start"}


def _overload_alert(
    kind: str, day: date, students: list[tuple[uuid.UUID, float, float]], candidates: list[dict]
) -> dict:
    """`students` holds each overloaded student's ID, hours and limit."""
    affected = {student_id for student_id, _, _ in students}
    contributing = [t for t in candidates if t["hours"] and t["members"] & affected]
    return {
        "type": kind, "severity": "high", OVERLOAD_DATE_FIELDS[kind]: day.isoformat(),
        "affected_students": len(students), "hours": round(sum(value for _, value, _ in students), 2),
        "threshold_hours": round(sum(limit for _, _, limit in students), 2),
        "assessment_ids": sorted({task["id"] for task in contributing}),
        "titles": sorted({task["title"] for task in contributing}),
        "assessments": _described_tasks(contributing),
    }


@dataclass(frozen=True)
class TermLoad:
    """What a proposed date is compared with: the term's deadlines, and every student's limits and hours
    (per day, and per week by its Monday)."""

    term: Term
    rules: ClashRules
    major: list[dict]
    limits: dict[uuid.UUID, tuple[float, float]]
    daily: dict[tuple[uuid.UUID, date], float]
    weekly: dict[tuple[uuid.UUID, date], float]


def _clash_count(task: dict, moved_to: datetime, load: TermLoad) -> int:
    """With how many other major assessments the task would clash on that date."""
    if task["type"].casefold() not in load.rules.major_types:
        return 0
    return sum(
        1 for other in load.major
        if other["id"] != task["id"] and task["members"] & other["members"]
        and load.rules.clash(moved_to, other["due_at"])
    )


def _peak_ratios(task: dict, moved_to: date, load: TermLoad) -> tuple[float, float]:
    """The hours of the busiest student on the busiest day and in the busiest week that the task
    touches, as a share of that student's limits."""
    rules, term = load.rules, load.term
    daily_hours = task["hours"] / rules.spread_days
    due_day = task["due_at"].astimezone(rules.tz).date()
    current_days = _study_days(due_day, rules.spread_days, term.start_date, term.end_date)
    proposed_days = _study_days(moved_to, rules.spread_days, term.start_date, term.end_date)
    weekly_change: dict[date, float] = defaultdict(float)
    for day in current_days:
        weekly_change[_monday(day)] -= daily_hours
    for day in proposed_days:
        weekly_change[_monday(day)] += daily_hours

    daily_peak = weekly_peak = 0.0
    for student_id in task["members"]:
        daily_limit, weekly_limit = load.limits[student_id]
        for day in proposed_days if daily_limit > 0 else ():
            # Remove this task's current contribution before placing its proposed date.
            other_hours = load.daily.get((student_id, day), 0.0) - (daily_hours if day in current_days else 0.0)
            daily_peak = max(daily_peak, (other_hours + daily_hours) / daily_limit)
        for monday, change in weekly_change.items() if weekly_limit > 0 else ():
            weekly_peak = max(weekly_peak, (load.weekly.get((student_id, monday), 0.0) + change) / weekly_limit)
    return daily_peak, weekly_peak


def _date_score(task: dict, candidate_at: datetime, load: TermLoad) -> float:
    """How bad a date is: clashes first, then the busiest day, then the busiest week."""
    daily_peak, weekly_peak = _peak_ratios(task, candidate_at.astimezone(load.rules.tz).date(), load)
    return _clash_count(task, candidate_at, load) * CLASH_WEIGHT + daily_peak * DAILY_PEAK_WEIGHT + weekly_peak


def _suggest_date(task: dict, load: TermLoad) -> str | None:
    """The best date within the allowed days, or None if none is better than the current one."""
    alternatives = []
    original = task["due_at"]
    baseline = _date_score(task, original, load)
    for offset in range(-load.rules.suggestion_days, load.rules.suggestion_days + 1):
        if offset == 0:
            continue
        candidate = (original.astimezone(load.rules.tz) + timedelta(days=offset)).astimezone(timezone.utc)
        if candidate <= utcnow() or (task["release_at"] and candidate <= task["release_at"]):
            continue
        candidate_day = candidate.astimezone(load.rules.tz).date()
        if not load.term.start_date <= candidate_day <= load.term.end_date:
            continue
        alternatives.append((_date_score(task, candidate, load), abs(offset), candidate))
    alternatives.sort(key=lambda item: (item[0], item[1], item[2]))
    return alternatives[0][2].isoformat() if alternatives and alternatives[0][0] < baseline else None


def _overload_alerts(load: TermLoad, tasks_by_day: dict[date, list[dict]]) -> list[dict]:
    alerts = []
    daily_limits = {student_id: daily for student_id, (daily, _) in load.limits.items()}
    for day, students in _overloaded_students(load.daily, daily_limits):
        alerts.append(_overload_alert("daily_overload", day, students, tasks_by_day[day]))
    weekly_limits = {student_id: weekly for student_id, (_, weekly) in load.limits.items()}
    for monday, students in _overloaded_students(load.weekly, weekly_limits):
        week_tasks = [t for i in range(7) for t in tasks_by_day.get(monday + timedelta(days=i), ())]
        alerts.append(_overload_alert("weekly_overload", monday, students, week_tasks))
    return alerts


def _add_suggestions(alerts: list[dict], tasks: list[dict], load: TermLoad) -> None:
    """Gives clashes and overloaded tasks concrete lower-load dates within the configured window."""
    for task in tasks:
        task_alerts = [alert for alert in alerts if task["id"] in alert["assessment_ids"]]
        if not task_alerts:
            continue
        suggestion = _suggest_date(task, load)
        for alert in task_alerts:
            alert.setdefault("suggestions", {})[task["id"]] = suggestion


def _deadline_analysis(
    db: Session,
    institution_id: uuid.UUID,
    term: Term,
    section_scope: set[uuid.UUID] | None = None,
    self_id: uuid.UUID | None = None,
) -> list[dict]:
    """Rule-based clash and overload analysis for one term and its enrolled students."""
    rules = ClashRules.from_settings(institution_settings(db, institution_id))
    tasks, prefs_by_student = _load_tasks(db, institution_id, term, section_scope, self_id)

    major = [task for task in tasks if task["type"].casefold() in rules.major_types]
    daily, tasks_by_day = _daily_load(tasks, term, rules)
    weekly: dict[tuple[uuid.UUID, date], float] = defaultdict(float)
    for (student_id, day), hours in daily.items():
        weekly[(student_id, _monday(day))] += hours
    limits = {student_id: rules.limits_for(prefs) for student_id, prefs in prefs_by_student.items()}
    load = TermLoad(term, rules, major, limits, daily, weekly)

    alerts = _find_clashes(major, rules) + _overload_alerts(load, tasks_by_day)
    _add_suggestions(alerts, tasks, load)
    return alerts


def _open_terms(institution_id: uuid.UUID, today: date) -> Select:
    return select(Term).where(
        Term.institution_id == institution_id, Term.status == "active", Term.end_date >= today
    ).order_by(Term.start_date)


def workload_deadline_checks(db: Session, actor: Any, term_id: uuid.UUID | None = None) -> dict:
    if actor.institution_id is None:
        raise PermissionDenied()
    sections, self_only = _visible_sections(db, actor)
    if term_id:
        terms = select(Term).where(Term.institution_id == actor.institution_id, Term.id == term_id)
    else:
        terms = _open_terms(actor.institution_id, utcnow().date())
    selected = list(db.scalars(terms))
    if not selected:
        raise term_not_found()
    self_id = actor.id if self_only else None
    return {"terms": [
        {"id": str(term.id), "code": term.code,
         "alerts": _deadline_analysis(db, actor.institution_id, term, sections, self_id)}
        for term in selected
    ]}


def scan_institution_deadlines(db: Session, institution_id: uuid.UUID) -> dict:
    today = utcnow().date()
    terms = list(db.scalars(_open_terms(institution_id, today)))
    scanned_at = utcnow()
    results = []
    for term in terms:
        alerts = _deadline_analysis(db, institution_id, term)
        run = db.scalar(select(DeadlineScan).where(DeadlineScan.term_id == term.id, DeadlineScan.scan_date == today))
        if run is None:
            run = DeadlineScan(term_id=term.id, scan_date=today, results=alerts)
            db.add(run)
        else:
            run.results = alerts
            run.updated_at = scanned_at
        results.append({"id": str(term.id), "code": term.code, "alerts": alerts})
    db.flush()
    return {"institution_id": str(institution_id), "scanned_at": scanned_at.isoformat(), "terms": results}


def _require_admin(actor: Any, capability: str) -> None:
    """For work on the institution's records: an administrator who holds the capability."""
    if not (actor.institution_id and capability in actor.capabilities and is_admin(actor)):
        raise PermissionDenied()


def _academic_code(raw: str) -> str:
    """Term, department, program, course and section codes are stored in capitals."""
    return raw.strip().upper()


def _upsert(db: Session, model: Any, keys: dict[str, Any], values: dict[str, Any]) -> Any:
    """The row with these keys, created or updated to hold these values."""
    row = db.scalar(select(model).filter_by(**keys))
    if row is None:
        row = model(**keys, **values)
        db.add(row)
        db.flush()
    else:
        for name, value in values.items():
            setattr(row, name, value)
    return row


def _upsert_term(db: Session, actor: Any, data: Any) -> Term:
    return _upsert(db, Term, {"institution_id": actor.institution_id, "code": _academic_code(data.code)},
                   {"name": data.name, "start_date": data.start_date, "end_date": data.end_date})


def _upsert_program(db: Session, actor: Any, batch: Any) -> Program:
    department = _upsert(
        db, Department,
        {"institution_id": actor.institution_id, "code": _academic_code(batch.department_code)},
        {"name": batch.department_name},
    )
    program = _upsert(
        db, Program,
        {"institution_id": actor.institution_id, "code": _academic_code(batch.program_code)},
        {"department_id": department.id, "name": batch.program_name},
    )
    # A program that moves to another department takes its courses along.
    db.execute(update(Course).where(Course.program_id == program.id, Course.department_id != department.id)
               .values(department_id=department.id))
    return program


def _students_by_email(db: Session, actor: Any, courses: list) -> dict[str, User]:
    emails = {
        normalize_email(str(email))
        for course in courses
        for section in course.sections
        for email in section.student_emails
    }
    users = {
        user.email: user
        for user in db.scalars(
            select(User).where(User.institution_id == actor.institution_id, User.status == "active",
                               User.email.in_(emails))
        )
    } if emails else {}
    missing_emails = sorted(emails - set(users))
    if missing_emails:
        raise ValidationFailed(
            "Some imported student emails do not belong to active accounts in this institution.",
            code="UNKNOWN_STUDENTS",
            details={"emails": missing_emails[:20]},
        )
    return users


def _enroll(db: Session, section: Section, student: User) -> bool:
    """True if the enrollment is new or active again."""
    enrollment = db.scalar(
        select(Enrollment).where(Enrollment.section_id == section.id, Enrollment.student_id == student.id)
    )
    if enrollment is None:
        db.add(Enrollment(section_id=section.id, student_id=student.id, source="sis"))
        return True
    if enrollment.status != "active":
        enrollment.status = "active"
        return True
    return False


def _upsert_sections(
    db: Session, course: Course, sections: list, users: dict[str, User]
) -> tuple[dict[str, Section], int]:
    """The sections by code, and how many enrollments were added or made active again."""
    section_by_code: dict[str, Section] = {}
    enrolled = 0
    for section_data in sections:
        code = _academic_code(section_data.code)
        section = _upsert(db, Section, {"course_id": course.id, "code": code},
                          {"cohort_code": section_data.cohort_code, "institution_id": course.institution_id})
        section_by_code[code] = section
        for raw_email in section_data.student_emails:
            student = users[normalize_email(str(raw_email))]
            enrolled += _enroll(db, section, student)
    return section_by_code, enrolled


def _requested_sections(assessment_data: Any, section_by_code: dict[str, Section]) -> list[Section]:
    """The sections an assessment is set for. All of them must be in the same course batch."""
    requested_codes = {_academic_code(code) for code in assessment_data.section_codes}
    unknown = requested_codes - set(section_by_code)
    if unknown:
        raise ValidationFailed(
            f"Assessment {assessment_data.external_id} references sections outside this course batch.",
            code="UNKNOWN_SECTIONS",
            details={"section_codes": sorted(unknown)},
        )
    return [section_by_code[code] for code in sorted(requested_codes)]


def _upsert_assessments(
    db: Session, course: Course, assessments: list, section_by_code: dict[str, Section]
) -> None:
    for assessment_data in assessments:
        due_at = assessment_data.due_at.astimezone(timezone.utc)
        release_at = assessment_data.release_at.astimezone(timezone.utc) if assessment_data.release_at else None
        sections = _requested_sections(assessment_data, section_by_code)
        for section in sections:
            _upsert(
                db, Assessment,
                {"section_id": section.id, "external_id": assessment_data.external_id},
                {
                    "title": assessment_data.title,
                    "kind": assessment_data.type,
                    "due_at": due_at,
                    "release_at": release_at,
                    "estimated_effort_hours": assessment_data.estimated_hours,
                    "state": "published",
                },
            )
        # A section it was taken off keeps its copy, no longer published, with any work handed in.
        db.execute(update(Assessment).where(
            Assessment.external_id == assessment_data.external_id,
            Assessment.section_id.in_(select(Section.id).where(Section.course_id == course.id)),
            Assessment.section_id.not_in([section.id for section in sections]),
        ).values(state="draft"))


def _import_course(
    db: Session, program: Program, term: Term, course_data: Any, users: dict[str, User]
) -> dict[str, int]:
    """Imports one course with its sections, enrollments and assessments. Returns how many of each."""
    section_codes = [_academic_code(section.code) for section in course_data.sections]
    if len(section_codes) != len(set(section_codes)):
        raise ValidationFailed(f"Section codes in {course_data.code} must be unique.", code="DUPLICATE_SECTION")
    course_code = _academic_code(course_data.code)
    course = db.scalar(select(Course).where(Course.term_id == term.id, Course.code == course_code))
    if course is None:
        course = Course(institution_id=term.institution_id, term_id=term.id, department_id=program.department_id,
                        program_id=program.id, code=course_code, title=course_data.title,
                        color=course_data.color)
        db.add(course)
        db.flush()
    else:
        course.department_id, course.program_id = program.department_id, program.id
        course.title, course.color = course_data.title, course_data.color
    section_by_code, enrolled = _upsert_sections(db, course, course_data.sections, users)
    _upsert_assessments(db, course, course_data.assessments, section_by_code)
    return {"courses": 1, "sections": len(section_by_code), "enrollments": enrolled,
            "assessments": len(course_data.assessments)}


def import_workload(db: Session, actor: Any, batch: Any) -> dict:
    """Idempotently upsert one term/program snapshot supplied by a trusted LMS sync."""
    _require_admin(actor, "courses.write")
    course_codes = [_academic_code(course.code) for course in batch.courses]
    if len(course_codes) != len(set(course_codes)):
        raise ValidationFailed("Course codes must be unique within an import batch.", code="DUPLICATE_COURSE")

    term = _upsert_term(db, actor, batch.term)
    program = _upsert_program(db, actor, batch)
    users = _students_by_email(db, actor, batch.courses)

    counts = Counter(courses=0, sections=0, enrollments=0, assessments=0)
    for course_data in batch.courses:
        counts.update(_import_course(db, program, term, course_data, users))

    record_audit(
        db,
        "academic.workload_imported",
        category="academic",
        actor_id=actor.id,
        institution_id=actor.institution_id,
        target_type="term",
        target_id=term.id,
        summary=f"Imported workload records for {term.code}",
        meta=dict(counts),
    )
    db.flush()
    return {"term_id": term.id, **counts, "deadline_checks": _deadline_analysis(db, actor.institution_id, term)}


# FEATURE 19: GROUP PROJECT TASK BOARD

MAX_ATTACHMENT_BYTES = 5 * 1024 * 1024


def _monitor_sections(db: Session, actor: Any) -> set[uuid.UUID]:
    """Only teaching grants can authorize monitoring, even for users with other roles."""
    staff = {"instructor", "teaching_assistant"} & set(actor.roles)
    if not staff or "courses.read" not in actor.capabilities:
        return set()
    grants = db.execute(
        select(UserRole.scope_type, UserRole.scope_id, UserRole.granted_capabilities)
        .join(Role, Role.id == UserRole.role_id)
        .where(UserRole.user_id == actor.id, Role.key.in_(staff))
    )
    scopes = defaultdict(set)
    for kind, key, caps in grants:
        if caps is None or "courses.read" in caps:
            scopes[kind].add(key)
    stmt = (select(Section.id).join(Course, Course.id == Section.course_id)
            .outerjoin(Program, Program.id == Course.program_id)
            .where(Course.institution_id == actor.institution_id))
    if not scopes["institution"]:
        stmt = stmt.where(
            Section.id.in_(scopes["section"]) | Course.program_id.in_(scopes["program"])
            | Program.department_id.in_(scopes["department"])
        )
    return set(db.scalars(stmt))


def _institution_boards(actor: Any) -> Select:
    if not actor.institution_id:
        raise PermissionDenied()
    return (select(ProjectBoard).join(Section, Section.id == ProjectBoard.section_id)
            .join(Course, Course.id == Section.course_id).where(Course.institution_id == actor.institution_id))


def _on_team(actor: Any) -> ColumnElement[bool]:
    """The SQL condition for boards the caller is a member of, while still enrolled in the section."""
    membership = select(BoardMember.board_id).where(BoardMember.user_id == actor.id)
    return ProjectBoard.id.in_(membership) & ProjectBoard.section_id.in_(_enrolled_sections(actor))


def _visible_boards(db: Session, actor: Any) -> Select:
    """The caller's own boards, and those of the sections they teach."""
    stmt = _institution_boards(actor)
    scope: ColumnElement[bool] = ProjectBoard.section_id.in_(_monitor_sections(db, actor))
    if "student" in actor.roles:
        scope = scope | _on_team(actor)
    return stmt.where(scope)


def _one_board(db: Session, stmt: Select) -> ProjectBoard:
    board = db.scalar(stmt)
    if board is None:
        raise NotFound("Board not found.")
    return board


def _board(db: Session, actor: Any, board_id: uuid.UUID) -> ProjectBoard:
    return _one_board(db, _visible_boards(db, actor).where(ProjectBoard.id == board_id))


def _editable_board(db: Session, actor: Any, board_id: uuid.UUID) -> ProjectBoard:
    """One of the caller's own boards, locked. Teaching staff can look at a board but not change it."""
    stmt = _institution_boards(actor)
    if "student" not in actor.roles:
        raise PermissionDenied()
    return _one_board(db, stmt.where(_on_team(actor), ProjectBoard.id == board_id).with_for_update(of=ProjectBoard))


def _members(db: Session, board: ProjectBoard) -> Sequence[Any]:
    return db.execute(
        select(User.id, User.full_name).join(BoardMember, BoardMember.user_id == User.id)
        .join(Enrollment, Enrollment.student_id == User.id)
        .where(BoardMember.board_id == board.id, Enrollment.section_id == board.section_id,
               Enrollment.status == "active", User.status == "active").order_by(User.full_name)
    ).all()


def _board_summary(board: ProjectBoard) -> dict[str, Any]:
    return {"id": board.id, "section_id": board.section_id, "title": board.title, "columns": board.columns}


def _activity(
    db: Session, actor: Any, board: ProjectBoard, action: str, card: ProjectCard | None = None, **details: Any
) -> BoardActivity:
    if card:
        details["card_title"] = card.title
    event = BoardActivity(board_id=board.id, actor_id=actor.id, action=action, details=details,
                          card_id=card.id if card else None)
    db.add(event)
    board.updated_at = utcnow()
    db.flush()
    return event


def board_sections(db: Session, actor: Any) -> list[dict[str, Any]]:
    if "student" not in actor.roles or not actor.institution_id:
        raise PermissionDenied()
    rows = db.execute(
        select(Section.id, Section.code, Course.code, Term.code).select_from(Section)
        .join(Course, Course.id == Section.course_id).join(Term, Term.id == Course.term_id)
        .where(Section.id.in_(_enrolled_sections(actor)), Course.institution_id == actor.institution_id)
    )
    return [{"id": sid, "section": section, "course": course, "term": term}
            for sid, section, course, term in rows]


def create_board(db: Session, actor: Any, body: Any) -> dict[str, Any]:
    if body.section_id not in {section["id"] for section in board_sections(db, actor)}:
        raise PermissionDenied()
    emails = {normalize_email(str(email)) for email in body.member_emails} | {normalize_email(actor.email)}
    ids = set(db.scalars(
        select(User.id).join(Enrollment, Enrollment.student_id == User.id)
        .join(UserRole, UserRole.user_id == User.id).join(Role, Role.id == UserRole.role_id)
        .where(User.institution_id == actor.institution_id, User.status == "active", User.email.in_(emails),
               Enrollment.section_id == body.section_id, Enrollment.status == "active", Role.key == "student")
    ))
    if len(ids) != len(emails) or actor.id not in ids:
        raise ValidationFailed("All members must be active students enrolled in this section.")
    columns = [{"id": str(uuid.uuid4()), "name": name, "done": name == "Done"}
               for name in ("To Do", "In Progress", "Review", "Done")]
    board = ProjectBoard(section_id=body.section_id, title=body.title, columns=columns)
    db.add(board)
    db.flush()
    db.add_all(BoardMember(board_id=board.id, user_id=uid) for uid in ids)
    _activity(db, actor, board, "board_created", members=sorted(map(str, ids)))
    return board_detail(db, actor, board.id)


def list_boards(db: Session, actor: Any) -> list[dict[str, Any]]:
    return [_board_summary(b) for b in db.scalars(_visible_boards(db, actor).order_by(ProjectBoard.updated_at.desc()))]


def update_columns(db: Session, actor: Any, board_id: uuid.UUID, body: Any) -> dict[str, Any]:
    board = _editable_board(db, actor, board_id)
    existing = {c["id"] for c in board.columns}
    columns = []
    for col in body.columns:
        if col.id and str(col.id) not in existing:
            raise ValidationFailed("Unknown column ID.")
        columns.append({"id": str(col.id or uuid.uuid4()), "name": col.name, "done": col.done})
    keys = {c["id"] for c in columns}
    if len(keys) != len(columns) or len({c["name"].casefold() for c in columns}) != len(columns):
        raise ValidationFailed("Column names and IDs must be unique.")
    if db.scalar(select(ProjectCard.id).where(ProjectCard.board_id == board.id,
                                               ProjectCard.column_id.not_in(keys)).limit(1)):
        raise Conflict("Move all cards out of a column before removing it.")
    board.columns = columns
    _activity(db, actor, board, "columns_updated", columns=columns)
    return _board_summary(board)


def _card_data(card: ProjectCard) -> dict[str, Any]:
    return {"id": card.id, "board_id": card.board_id, "title": card.title, "column_id": card.column_id,
            "assignee_id": card.assignee_id, "due_at": as_utc(card.due_at),
            "estimated_hours": card.estimated_hours, "labels": card.labels, "checklist": card.checklist}


def board_detail(db: Session, actor: Any, board_id: uuid.UUID) -> dict[str, Any]:
    board = _board(db, actor, board_id)
    rows = db.scalars(select(ProjectCard).where(ProjectCard.board_id == board.id).order_by(ProjectCard.created_at))
    cards: dict[uuid.UUID, dict[str, Any]] = {
        card.id: dict(_card_data(card), comments=[], attachments=[]) for card in rows
    }
    for event in db.scalars(select(BoardActivity).where(
        BoardActivity.board_id == board.id, BoardActivity.action == "comment_added"
    ).order_by(BoardActivity.created_at)):
        if event.card_id in cards:
            cards[event.card_id]["comments"].append(
                {"id": event.id, "actor_id": event.actor_id, "text": event.details["text"],
                 "created_at": as_utc(event.created_at)}
            )
    for file in db.scalars(select(CardAttachment).join(ProjectCard).where(ProjectCard.board_id == board.id)):
        cards[file.card_id]["attachments"].append({"id": file.id, "filename": file.filename})
    return {**_board_summary(board), "members": [{"id": uid, "name": name} for uid, name in _members(db, board)],
            "cards": list(cards.values())}


def board_activity(db: Session, actor: Any, board_id: uuid.UUID, offset: int, limit: int) -> list[dict[str, Any]]:
    board = _board(db, actor, board_id)
    rows = db.execute(
        select(BoardActivity, User.full_name).outerjoin(User, User.id == BoardActivity.actor_id)
        .where(BoardActivity.board_id == board.id)
        .order_by(BoardActivity.created_at.desc(), BoardActivity.id.desc()).offset(offset).limit(limit)
    )
    return [{"id": event.id, "actor_id": event.actor_id, "actor": name, "action": event.action,
             "card_id": event.card_id, "details": event.details, "created_at": as_utc(event.created_at)}
            for event, name in rows]


def _card(db: Session, board: ProjectBoard, card_id: uuid.UUID) -> ProjectCard:
    card = db.scalar(select(ProjectCard).where(ProjectCard.board_id == board.id, ProjectCard.id == card_id))
    if card is None:
        raise NotFound("Card not found.")
    return card


def _checked_card_values(db: Session, board: ProjectBoard, body: Any, values: dict[str, Any]) -> dict[str, Any]:
    """`values` (the fields of `body` to store), checked and in the form the table keeps them."""
    if body.assignee_id and body.assignee_id not in {uid for uid, _ in _members(db, board)}:
        raise ValidationFailed("Choose an active team member.")
    if body.column_id and str(body.column_id) not in {c["id"] for c in board.columns}:
        raise ValidationFailed("Unknown column.")
    if "checklist" in values:
        values["checklist"] = [item.model_dump() for item in body.checklist]
    if "column_id" in values:
        values["column_id"] = str(body.column_id or board.columns[0]["id"])
    if body.due_at:
        values["due_at"] = body.due_at.astimezone(timezone.utc)
    return values


def _apply_card_changes(card: ProjectCard, body: Any, values: dict[str, Any]) -> dict[str, Any]:
    """Stores the values that differ. Returns them with the old ones, for the activity log."""
    changes = {}
    encoded = body.model_dump(mode="json")
    for key, value in values.items():
        previous = getattr(card, key)
        if key == "due_at":
            previous = as_utc(previous)
        if previous == value:
            continue
        if isinstance(previous, (uuid.UUID, datetime)):
            previous = str(previous)
        changes[key] = {"from": previous, "to": encoded[key]}
        setattr(card, key, value)
    return changes


def create_card(db: Session, actor: Any, board_id: uuid.UUID, body: Any) -> dict[str, Any]:
    board = _editable_board(db, actor, board_id)
    card = ProjectCard(board_id=board.id, **_checked_card_values(db, board, body, body.model_dump()))
    db.add(card)
    db.flush()
    _activity(db, actor, board, "card_created", card, column_id=card.column_id)
    return _card_data(card)


def update_card(db: Session, actor: Any, board_id: uuid.UUID, card_id: uuid.UUID, body: Any) -> dict[str, Any]:
    """Fields that weren't sent keep their value."""
    board = _editable_board(db, actor, board_id)
    values = _checked_card_values(db, board, body, body.model_dump(exclude_unset=True))
    card = _card(db, board, card_id)
    changes = _apply_card_changes(card, body, values)
    if changes:
        action = "card_moved" if "column_id" in changes else "card_updated"
        _activity(db, actor, board, action, card, changes=changes)
    return _card_data(card)


def _editable_card(
    db: Session, actor: Any, board_id: uuid.UUID, card_id: uuid.UUID
) -> tuple[ProjectBoard, ProjectCard]:
    board = _editable_board(db, actor, board_id)
    return board, _card(db, board, card_id)


def delete_card(db: Session, actor: Any, board_id: uuid.UUID, card_id: uuid.UUID) -> None:
    board, card = _editable_card(db, actor, board_id, card_id)
    _activity(db, actor, board, "card_deleted", card)
    db.execute(delete(CardAttachment).where(CardAttachment.card_id == card.id))
    db.delete(card)


def comment_card(db: Session, actor: Any, board_id: uuid.UUID, card_id: uuid.UUID, body: Any) -> dict[str, Any]:
    board, card = _editable_card(db, actor, board_id, card_id)
    event = _activity(db, actor, board, "comment_added", card, text=body.text)
    return {"id": event.id, "actor_id": actor.id, "text": body.text, "created_at": event.created_at}


def attach_file(db: Session, actor: Any, board_id: uuid.UUID, card_id: uuid.UUID, upload: Any) -> dict[str, Any]:
    board, card = _editable_card(db, actor, board_id, card_id)
    name = (upload.filename or "").strip()
    if not name or len(name) > 255 or not name.isprintable() or "/" in name or "\\" in name:
        raise ValidationFailed("Invalid filename.")
    data = upload.file.read(MAX_ATTACHMENT_BYTES + 1)
    if not data or len(data) > MAX_ATTACHMENT_BYTES:
        raise ValidationFailed("Upload a nonempty file of at most 5 MiB.")
    file = CardAttachment(card_id=card.id, filename=name, content=data)
    db.add(file)
    db.flush()
    _activity(db, actor, board, "file_attached", card, filename=name, attachment_id=str(file.id))
    return {"id": file.id, "filename": name}


def _attachment(db: Session, card: ProjectCard, attachment_id: uuid.UUID) -> CardAttachment:
    file = db.scalar(select(CardAttachment).where(
        CardAttachment.id == attachment_id, CardAttachment.card_id == card.id
    ))
    if file is None:
        raise NotFound("Attachment not found.")
    return file


def card_file(
    db: Session, actor: Any, board_id: uuid.UUID, card_id: uuid.UUID, attachment_id: uuid.UUID
) -> CardAttachment:
    card = _card(db, _board(db, actor, board_id), card_id)
    return _attachment(db, card, attachment_id)


def remove_card_file(
    db: Session, actor: Any, board_id: uuid.UUID, card_id: uuid.UUID, attachment_id: uuid.UUID
) -> None:
    board, card = _editable_card(db, actor, board_id, card_id)
    file = _attachment(db, card, attachment_id)
    _activity(db, actor, board, "file_removed", card, filename=file.filename, attachment_id=str(file.id))
    db.delete(file)


def _scheduled_cards(
    db: Session, actor: Any, start: datetime | None, end: datetime | None
) -> Iterator[tuple[ProjectCard, ProjectBoard, Course, bool]]:
    visible = _visible_boards(db, actor).with_only_columns(ProjectBoard.id)
    stmt = (select(ProjectCard, ProjectBoard, Course).select_from(ProjectCard)
            .join(ProjectBoard, ProjectBoard.id == ProjectCard.board_id)
            .join(Section, Section.id == ProjectBoard.section_id).join(Course, Course.id == Section.course_id)
            .where(ProjectCard.board_id.in_(visible), ProjectCard.due_at.is_not(None)))
    if start:
        stmt = stmt.where(ProjectCard.due_at >= start)
    if end:
        stmt = stmt.where(ProjectCard.due_at < end)
    for card, board, course in db.execute(stmt.order_by(ProjectCard.due_at, ProjectCard.id)):
        done = any(c["done"] and c["id"] == card.column_id for c in board.columns)
        yield card, board, course, done


def project_calendar(db: Session, actor: Any, start: datetime | None, end: datetime | None) -> list[dict[str, Any]]:
    if start and end and start >= end:
        raise ValidationFailed("Choose an end date after the start date.")
    return [{"id": card.id, "title": card.title, "board_id": board.id, "board": board.title,
             "course_code": course.code, "assignee_id": card.assignee_id, "done": done,
             "due_at": as_utc(card.due_at), "estimated_hours": card.estimated_hours}
            for card, board, course, done in _scheduled_cards(db, actor, start, end)]


# FEATURE 22: AT-RISK STUDENT EARLY WARNING

def _role_users(institution_id: uuid.UUID, key: str) -> Select:
    return (select(UserRole.user_id).join(Role, Role.id == UserRole.role_id)
            .where(Role.key == key, or_(Role.institution_id.is_(None), Role.institution_id == institution_id)))


def set_advisor_link(db: Session, actor: Any, body: Any) -> dict:
    _require_admin(actor, "roles.write")
    link = db.scalar(select(AdvisorAssignment).where(
        AdvisorAssignment.advisor_id == body.advisor_id, AdvisorAssignment.student_id == body.student_id
    ))
    for user_id, key in ((body.student_id, "student"), (body.advisor_id, "advisor")):
        stmt = select(User.id).where(User.id == user_id, User.institution_id == actor.institution_id)
        if body.active:
            stmt = stmt.where(User.status == "active", User.id.in_(_role_users(actor.institution_id, key)))
        if not db.scalar(stmt) or body.student_id == body.advisor_id:
            raise ValidationFailed("Invalid advisor or student.")
    if link is None:
        if not body.active:
            raise NotFound("Advisor assignment not found.")
        link = AdvisorAssignment(advisor_id=body.advisor_id, student_id=body.student_id)
        db.add(link)
    link.active = body.active
    db.flush()
    record_audit(db, "advising.assignment_updated", category="access", actor_id=actor.id,
           institution_id=actor.institution_id, target_type="advisor_assignment", target_id=link.id,
           meta={"active": body.active})
    return {"id": link.id, "active": link.active}


def list_advisor_links(db: Session, actor: Any) -> list[dict[str, Any]]:
    _require_admin(actor, "roles.write")
    links = db.scalars(
        select(AdvisorAssignment).join(User, User.id == AdvisorAssignment.student_id)
        .where(AdvisorAssignment.active, User.institution_id == actor.institution_id)
    )
    return [{"advisor_id": link.advisor_id, "student_id": link.student_id} for link in links]


def _warning_roster(institution_id: uuid.UUID, term_id: uuid.UUID | None) -> Select:
    stmt = (
        select(User.id, User.full_name, Enrollment.section_id)
        .select_from(User).join(Enrollment, Enrollment.student_id == User.id)
        .join(Section, Section.id == Enrollment.section_id).join(Course, Course.id == Section.course_id)
        .outerjoin(Program, Program.id == Course.program_id)
        .where(User.institution_id == institution_id, Course.institution_id == institution_id,
               User.status == "active", Enrollment.status == "active",
               User.id.in_(_role_users(institution_id, "student")))
    )
    if term_id:
        stmt = stmt.where(Course.term_id == term_id)
    return stmt


def _roster_assessments(stmt: Select) -> Select:
    return stmt.join(Assessment, Assessment.section_id == Section.id).where(Assessment.state == "published")


def _new_observations(observations: list) -> dict[tuple[str, str, str], Any]:
    """The observations by student email, course code and external ID."""
    incoming = {}
    now = utcnow()
    for item in observations:
        key = (normalize_email(str(item.student_email)), item.course_code.upper(), item.external_id)
        if key in incoming or item.observed_at > now:
            raise ValidationFailed("Duplicate observation or future observation time.")
        incoming[key] = item
    return incoming


def _match_observations(db: Session, actor: Any, term_id: uuid.UUID, incoming: dict) -> dict[tuple, tuple]:
    """Each observation's student ID, assessment ID and deadline."""
    emails, courses, external_ids = map(set, zip(*incoming))
    stmt = _roster_assessments(_warning_roster(actor.institution_id, term_id)).with_only_columns(
        User.id, User.email, Course.code, Assessment.id, Assessment.external_id, Assessment.due_at
    ).where(User.email.in_(emails), Course.code.in_(courses), Assessment.external_id.in_(external_ids))
    matches = {(email, code, external_id): (student_id, assessment_id, due)
               for student_id, email, code, assessment_id, external_id, due in db.execute(stmt)}
    if incoming.keys() - matches.keys():
        raise ValidationFailed("Check term, student enrollment and published assessment identifiers.")
    return matches


def _store_observation(row: AssessmentProgress, item: Any) -> None:
    for name in ("observed_at", "submitted_at", "extended_due_at"):
        value = getattr(item, name)
        setattr(row, name, value.astimezone(timezone.utc) if value else None)
    row.submission_status = item.submission_status
    row.grade_percent = item.grade_percent
    row.tracked_hours = item.tracked_hours
    row.extension_requests = item.extension_requests


def import_progress(db: Session, actor: Any, body: Any) -> dict:
    """Replace complete observations atomically. Older snapshots cannot roll back corrections."""
    _require_admin(actor, "courses.write")
    incoming = _new_observations(body.observations)
    matches = _match_observations(db, actor, body.term_id, incoming)
    existing = {(row.student_id, row.assessment_id): row for row in db.scalars(
        select(AssessmentProgress).where(
            AssessmentProgress.student_id.in_({v[0] for v in matches.values()}),
            AssessmentProgress.assessment_id.in_({v[1] for v in matches.values()})
        ).with_for_update()
    )}
    for key, item in incoming.items():
        student_id, assessment_id, due = matches[key]
        if item.extended_due_at and item.extended_due_at < as_utc(due):
            raise ValidationFailed("An extended deadline cannot precede the original deadline.")
        row = existing.get((student_id, assessment_id))
        if row is None:
            row = AssessmentProgress(student_id=student_id, assessment_id=assessment_id)
            db.add(row)
        elif as_utc(row.observed_at) > item.observed_at:
            raise Conflict("A newer observation already exists.", code="STALE_PROGRESS")
        _store_observation(row, item)
    record_audit(db, "advising.progress_imported", category="academic", actor_id=actor.id,
           institution_id=actor.institution_id, target_type="term", target_id=body.term_id,
           meta={"count": len(incoming)})
    db.flush()
    return {"term_id": body.term_id, "observations": len(incoming)}


MIN_TRACKING_SAMPLES = 2
LOW_TRACKING_SHARE = 0.25  # of the estimated hours
GRADE_DROP_POINTS = 10
REPEATED_REQUESTS = 2  # extension requests before they count against the student
HIGH_RISK_SCORE, MEDIUM_RISK_SCORE = 60, 30

# Capabilities a role needs to see warnings. The other roles need courses.read and users.read.
_WARNING_CAPS = {
    "advisor": {"advising.read"},
    "parent": {"guardian.read"},
    "student": {"workload.self"},
    "teaching_assistant": {"courses.read"},
    "exam_controller": {"courses.read"},
    "support": {"users.read"},
    "registrar": {"users.read"},
    "admin": {"users.read"},
    "superadmin": {"users.read"},
}


# The scope a teaching role must be granted, and the column that scope is matched with.
_TEACHING_SCOPES = {
    "instructor": ("section", Section.id),
    "teaching_assistant": ("section", Section.id),
    "coordinator": ("program", Course.program_id),
    "department_head": ("department", Program.department_id),
}


def _access_rule(db: Session, actor: Any, grant: Any) -> ColumnElement[bool] | None:
    """The SQL condition for the students this grant shows, or None if it shows nobody."""
    role, scope = grant.key, grant.scope_type
    if role == "student":
        return User.id == actor.id
    if role == "parent":
        links = db.scalars(select(GuardianLink).where(
            GuardianLink.guardian_id == actor.id, GuardianLink.status == "active",
            GuardianLink.student_consented_at.is_not(None), GuardianLink.verified_at.is_not(None),
            GuardianLink.revoked_at.is_(None)))
        return User.id.in_([link.student_id for link in links
                            if "early_warning" in link.permitted_fields])
    if role in {"exam_controller", "support", "registrar", "admin", "superadmin"} and scope == "institution":
        return User.id.in_(select(WarningShare.student_id).where(
            WarningShare.institution_id == actor.institution_id, WarningShare.grant_id == grant.id,
            WarningShare.expires_at > utcnow()))
    if role == "advisor" and scope == "institution":
        assigned = select(AdvisorAssignment.student_id).where(
            AdvisorAssignment.advisor_id == actor.id, AdvisorAssignment.active.is_(True))
        hidden = select(UserPreferences.user_id).where(
            UserPreferences.advisor_visibility.not_in(("aggregate", "full")))
        return and_(User.id.in_(assigned), User.id.not_in(hidden))
    if role in _TEACHING_SCOPES and grant.scope_id and scope == _TEACHING_SCOPES[role][0]:
        return _TEACHING_SCOPES[role][1] == grant.scope_id
    return None


def _authorized_roster(db: Session, actor: Any, term_id: uuid.UUID | None) -> Select:
    """Match each role to its own grant. An advisor's institution scope never widens teaching access."""
    if not actor.institution_id:
        raise PermissionDenied()
    grants = db.execute(
        select(Role.key, UserRole.scope_type, UserRole.scope_id, UserRole.granted_capabilities, UserRole.id,
               PermissionOverride.overrides)
        .select_from(UserRole).join(Role, Role.id == UserRole.role_id)
        .outerjoin(PermissionOverride, and_(PermissionOverride.role_key == Role.key,
                                           PermissionOverride.institution_id == actor.institution_id))
        .where(UserRole.user_id == actor.id, Role.is_system.is_(True), Role.institution_id.is_(None))
    )
    access = []
    for grant in grants:
        required = _WARNING_CAPS.get(grant.key, {"courses.read", "users.read"})
        granted = grant.granted_capabilities
        if not required.issubset(actor.capabilities) or (granted is not None and not required.issubset(granted)):
            continue
        if any((grant.overrides or {}).get(cap) is False for cap in required):
            continue
        rule = _access_rule(db, actor, grant)
        if rule is not None:
            access.append(rule)
    if not access:
        raise PermissionDenied()
    return _warning_roster(actor.institution_id, term_id).where(or_(*access))


@dataclass(frozen=True)
class WarningPeriod:
    """Deadlines from `since` up to `now` count."""

    since: datetime
    now: datetime


@dataclass
class WarningSignals:
    """What the observations of one student add up to."""

    missed: int = 0
    submitted: int = 0
    late: int = 0
    requests: int = 0
    tracked: float = 0.0
    estimated: float = 0.0
    tracking_samples: int = 0
    low_tracking: bool = False
    grades: dict[uuid.UUID, list[tuple[datetime, float]]] = field(default_factory=lambda: defaultdict(list))
    grade_declines: int | None = None
    available: set[str] = field(default_factory=set)
    latest: datetime | None = None


def _effective_due(assessment: Assessment, progress: AssessmentProgress) -> datetime:
    """The deadline, or a later one if an extension was approved."""
    due = as_utc(assessment.due_at)
    return max(due, as_utc(progress.extended_due_at)) if progress.extended_due_at else due


def _count_observation(
    signals: WarningSignals, assessment: Assessment, progress: AssessmentProgress, due: datetime
) -> None:
    observed = as_utc(progress.observed_at)
    signals.latest = max(signals.latest, observed) if signals.latest else observed
    if progress.submission_status == "submitted":
        signals.available.update(("missed_deadlines", "late_frequency"))
        signals.submitted += 1
        signals.late += int(as_utc(progress.submitted_at) > due)
    elif progress.submission_status == "not_submitted" and observed > due:
        signals.available.add("missed_deadlines")
        signals.missed += 1
    if progress.tracked_hours is not None and assessment.estimated_effort_hours > 0 and observed >= due:
        signals.tracking_samples += 1
        signals.tracked += progress.tracked_hours
        signals.estimated += assessment.estimated_effort_hours
    if progress.grade_percent is not None:
        signals.grades[assessment.section.course_id].append((due, progress.grade_percent))
    if progress.extension_requests is not None:
        signals.available.add("extension_requests")
        signals.requests += progress.extension_requests


def _count_signals(observations: list, period: WarningPeriod) -> WarningSignals:
    signals = WarningSignals()
    for assessment, progress in observations:
        due = _effective_due(assessment, progress)
        if period.since <= due <= period.now:
            _count_observation(signals, assessment, progress, due)
    if signals.tracking_samples >= MIN_TRACKING_SAMPLES:
        signals.available.add("low_tracking")
        signals.low_tracking = signals.tracked < signals.estimated * LOW_TRACKING_SHARE
    signals.grade_declines = _grade_declines(signals.grades)
    if signals.grade_declines is not None:
        signals.available.add("grade_decline")
    return signals


def _grade_declines(grades: dict[uuid.UUID, list[tuple[datetime, float]]]) -> int | None:
    """In how many courses grades fell, or None if no course has two deadlines to compare."""
    compared = declines = 0
    for samples in grades.values():
        # Compare averages for distinct due times so tied deadlines never imply a trend.
        by_due = defaultdict(list)
        for due, grade in samples:
            by_due[due].append(grade)
        if len(by_due) < 2:
            continue
        compared += 1
        scores = [sum(values) / len(values) for _, values in sorted(by_due.items())]
        size = len(scores) // 2
        if sum(scores[:size]) / size - sum(scores[-size:]) / size >= GRADE_DROP_POINTS:
            declines += 1
    return declines if compared else None


def _suggested_actions(level: str | None, signals: WarningSignals) -> list[str]:
    actions = []
    if level in ("Medium", "High"):
        actions.append("Arrange a private check-in to discuss barriers and agree on next steps.")
    if signals.missed or signals.late or signals.requests >= REPEATED_REQUESTS:
        actions.append("Review upcoming deadlines together and consider reducing or redistributing workload.")
    if signals.grade_declines or level == "High":
        actions.append("Offer a referral to tutoring or student support with the student's agreement.")
    if signals.low_tracking:
        actions.append("Check whether the student studies offline before interpreting low recorded activity.")
    if level is None:
        actions.append("Check LMS data coverage before assessing risk.")
    return actions


def _explanations(signals: WarningSignals) -> dict[str, str]:
    """Why each signal counts against the student, by signal."""
    explanations = {}
    if signals.missed:
        explanations["missed_deadlines"] = (
            "Missed one deadline." if signals.missed == 1 else f"Missed {signals.missed} deadlines.")
    if signals.late:
        explanations["late_frequency"] = (
            f"{signals.late} of {signals.submitted} submissions arrived after the deadline.")
    if signals.low_tracking:
        explanations["low_tracking"] = (
            f"Logged less than {LOW_TRACKING_SHARE:.0%} of estimated hours across tracked assessments.")
    if signals.grade_declines:
        explanations["grade_decline"] = (
            f"Average grades fell by at least {GRADE_DROP_POINTS} percentage points within a course.")
    if signals.requests >= REPEATED_REQUESTS:
        explanations["extension_requests"] = f"Recorded {signals.requests} extension requests."
    return explanations


def _score_signals(
    signals: WarningSignals, period: WarningPeriod, institution_id: uuid.UUID
) -> tuple[int, str, list[dict]]:
    """The score, how it was worked out, and the reasons for it."""
    values = (signals.missed, signals.late / signals.submitted if signals.submitted else 0,
              int(signals.low_tracking), int(bool(signals.grade_declines)), signals.requests)
    score, method, impacts = predict_risk(
        values, institution_id, (period.now - period.since).days,
        complete=signals.available.issuperset(RISK_SIGNALS),
    )
    explanations = _explanations(signals)
    trained = method == OUTCOMES_METHOD
    if trained and signals.requests == 1 and impacts[-1] > 0:
        explanations["extension_requests"] = "Recorded one extension request."
    reasons = [{"signal": key, "points": impact, "explanation": explanations[key]}
               for key, impact in zip(RISK_SIGNALS, impacts) if key in explanations]
    if trained and not reasons and score:
        reasons.append({"signal": "baseline", "points": score,
                        "explanation": "The model estimated baseline risk without an elevated signal."})
    return score, method, reasons


def _student_warning(observations: list, period: WarningPeriod, institution_id: uuid.UUID) -> dict:
    """Score distinct assessments by effective deadline, including approved extensions."""
    signals = _count_signals(observations, period)
    score: int | None = None
    method = "unscored"
    reasons: list[dict] = []
    if signals.available:
        score, method, reasons = _score_signals(signals, period, institution_id)
    level = _warning_level(score)
    return {"score": score, "level": level, "scoring_method": method, "reasons": reasons,
            "available_signals": sorted(signals.available), "last_observed_at": signals.latest,
            "suggested_actions": _suggested_actions(level, signals)}


@dataclass(frozen=True)
class WarningFilter:
    """Which students' warnings to show: everyone the caller may see, unless narrowed down."""

    term_id: uuid.UUID | None = None
    student_id: uuid.UUID | None = None
    days: int = OUTCOME_WINDOW_DAYS
    level: str | None = None
    offset: int = 0
    limit: int = 50


def _roster_observations(db: Session, roster: Select, period: WarningPeriod) -> dict[uuid.UUID, list]:
    """Each student's assessments with a deadline, or an extended one, since the start of the period."""
    rows = _roster_assessments(roster).join(AssessmentProgress, and_(
        AssessmentProgress.student_id == User.id, AssessmentProgress.assessment_id == Assessment.id
    )).with_only_columns(Assessment, AssessmentProgress).where(
        Assessment.due_at <= period.now,
        or_(Assessment.due_at >= period.since, AssessmentProgress.extended_due_at >= period.since),
    ).options(contains_eager(Assessment.section))
    observations = defaultdict(list)
    for assessment, progress in db.execute(rows).unique():
        observations[progress.student_id].append((assessment, progress))
    return observations


def early_warnings(db: Session, actor: Any, wanted: WarningFilter) -> dict:
    now = utcnow()
    period = WarningPeriod(now - timedelta(days=wanted.days), now)
    roster = _authorized_roster(db, actor, wanted.term_id)
    if wanted.student_id:
        roster = roster.where(User.id == wanted.student_id)
    names = db.execute(roster.with_only_columns(User.id, User.full_name).distinct())
    students: dict[uuid.UUID, str] = {student_id: name for student_id, name in names}
    if wanted.student_id and not students:
        raise NotFound("Student not found.")
    observations = _roster_observations(db, roster, period)
    warnings = [
        {"student_id": student_id, "name": name,
         **_student_warning(observations[student_id], period, actor.institution_id)}
        for student_id, name in students.items()
    ]
    if wanted.level:
        warnings = [item for item in warnings if (item["level"] or "Unscored") == wanted.level]
    warnings.sort(key=lambda item: (item["score"] is None, -(item["score"] or 0),
                                    item["name"].casefold(), str(item["student_id"])))
    record_audit(db, "advising.warnings_viewed", category="access", actor_id=actor.id, institution_id=actor.institution_id,
           target_type="student" if wanted.student_id else "term", target_id=wanted.student_id or wanted.term_id)
    return {"as_of": now, "since": period.since, "total": len(warnings),
            "students": warnings[wanted.offset:wanted.offset + wanted.limit]}


# Personal workload uses the same scale for every role, with separate inputs per duty.
_WORK_TYPES = {
    "student": "coursework and project tasks",
    "parent": "guardian follow-ups and school commitments",
    "instructor": "teaching preparation and grading",
    "teaching_assistant": "lab preparation and marking",
    "coordinator": "program reviews and scheduling",
    "department_head": "department decisions and approvals",
    "advisor": "advising meetings and follow-ups",
    "exam_controller": "exam scheduling and results processing",
    "registrar": "registration and records requests",
    "support": "support tickets",
    "admin": "administrative requests",
    "superadmin": "system changes and incident response",
}


# An explanation and a suggested action for each of `risk_model.WORKLOAD_SIGNALS`.
_WORKLOAD_ADVICE = (
    ("Some tasks are overdue.", "Reprioritize overdue work for {work}."),
    ("Some completed tasks were late.", "Reserve time before the next deadline."),
    ("Planned hours exceed available time.", "Reduce planned hours or request help."),
    ("Tasks are waiting on dependencies.", "Follow up on blocked work."),
    ("Deadlines are due within 48 hours.", "Schedule the most urgent tasks first."),
)
SNAPSHOT_DAYS = 7  # how long a saved workload counts


def _warning_level(score: int | None) -> str | None:
    if score is None:
        return None
    return "High" if score >= HIGH_RISK_SCORE else "Medium" if score >= MEDIUM_RISK_SCORE else "Low"


def _workload_values(snapshot: dict) -> tuple:
    """One value for each of `risk_model.WORKLOAD_SIGNALS`."""
    planned, capacity = snapshot["planned_hours"], snapshot["available_hours"]
    excess = max(0, planned / capacity - 1) if capacity else int(planned > 0)
    late = snapshot["completed_late"] / max(1, snapshot["completed"])
    return snapshot["overdue"], late, excess, snapshot["blocked"], snapshot["due_in_48h"]


def _personal_result(role: str, row: RoleWorkload | None, now: datetime) -> dict[str, Any]:
    work = _WORK_TYPES.get(role, "assigned tasks")
    result: dict[str, Any] = {"role": role, "work_type": work, "snapshot": None, "updated_at": None, "score": None,
              "level": None, "scoring_method": "unscored", "reasons": [], "suggested_actions": []}
    if row is not None:
        result.update(snapshot=row.snapshot, updated_at=as_utc(row.updated_at))
    if row is None or as_utc(row.updated_at) <= now - timedelta(days=SNAPSHOT_DAYS):
        result["suggested_actions"] = [f"Update your weekly workload for {work}."]
        return result
    values = _workload_values(row.snapshot)
    score, method, impacts = predict_workload_risk(values)
    for signal, value, impact, (explanation, action) in zip(
        WORKLOAD_SIGNALS, values, impacts, _WORKLOAD_ADVICE
    ):
        if value:
            result["reasons"].append({"signal": signal, "points": impact, "explanation": explanation})
            result["suggested_actions"].append(action.format(work=work))
    result.update(score=score, level=_warning_level(score), scoring_method=method)
    return result


def _save_snapshot(db: Session, actor: Any, role: Role, body: Any, now: datetime) -> RoleWorkload:
    row = db.get(RoleWorkload, (actor.id, role.id))
    if row is None:
        row = RoleWorkload(user_id=actor.id, role_id=role.id)
        db.add(row)
    row.institution_id, row.snapshot, row.updated_at = actor.institution_id, body.model_dump(), now
    db.flush()
    return row


def _assigned_roles(actor: Any) -> Select:
    return select(Role).join(UserRole, UserRole.role_id == Role.id).where(
        UserRole.user_id == actor.id, or_(Role.institution_id.is_(None), Role.institution_id == actor.institution_id))


def personal_warnings(db: Session, actor: Any) -> list[dict[str, Any]]:
    now = utcnow()
    roles = db.scalars(_assigned_roles(actor).order_by(Role.key)).unique().all()
    snapshots = {row.role_id: row for row in db.scalars(select(RoleWorkload).where(
        RoleWorkload.user_id == actor.id, RoleWorkload.institution_id == actor.institution_id))}
    return [_personal_result(role.key, snapshots.get(role.id), now) for role in roles]


def save_personal_warning(db: Session, actor: Any, role_key: str, body: Any) -> dict[str, Any]:
    now = utcnow()
    roles = db.scalars(_assigned_roles(actor).where(Role.key == role_key)).unique().all()
    if len(roles) != 1:
        raise PermissionDenied()
    return _personal_result(role_key, _save_snapshot(db, actor, roles[0], body, now), now)


def _require_share_owner(actor: Any) -> None:
    """Only the student can grant, inspect or withdraw their optional staff shares."""
    if not actor.institution_id or "student" not in actor.roles or "workload.self" not in actor.capabilities:
        raise PermissionDenied()


def _own_shares(actor: Any) -> Select:
    return select(WarningShare).where(WarningShare.student_id == actor.id,
                                      WarningShare.institution_id == actor.institution_id)


def _active_shares(db: Session, actor: Any, now: datetime) -> list[dict[str, Any]]:
    rows = db.execute(_own_shares(actor).join(UserRole, UserRole.id == WarningShare.grant_id)
                      .join(Role, Role.id == UserRole.role_id).join(User, User.id == UserRole.user_id)
                      .where(WarningShare.expires_at > now, User.institution_id == actor.institution_id)
                      .add_columns(User.email, Role.key))
    return [{"grant_id": share.grant_id, "viewer_email": email, "role": role,
             "expires_at": as_utc(share.expires_at)} for share, email, role in rows]


def list_warning_shares(db: Session, actor: Any) -> list[dict[str, Any]]:
    _require_share_owner(actor)
    return _active_shares(db, actor, utcnow())


def share_warning(db: Session, actor: Any, body: Any) -> list[dict[str, Any]]:
    _require_share_owner(actor)
    now = utcnow()
    grant = db.scalar(select(UserRole).join(Role, Role.id == UserRole.role_id)
                      .join(User, User.id == UserRole.user_id).where(
                          User.email == normalize_email(str(body.viewer_email)),
                          User.institution_id == actor.institution_id, User.status == "active", User.id != actor.id,
                          Role.key == body.role, Role.is_system.is_(True), Role.institution_id.is_(None),
                          UserRole.scope_type == "institution").order_by(UserRole.id))
    if grant is None:
        raise ValidationFailed("No eligible recipient found.")
    row = db.get(WarningShare, (actor.id, grant.id))
    if row is None:
        row = WarningShare(student_id=actor.id, grant_id=grant.id)
        db.add(row)
    row.institution_id = actor.institution_id
    row.expires_at = now + timedelta(days=body.days)
    record_audit(db, "advising.share_granted", category="access", actor_id=actor.id,
           institution_id=actor.institution_id, target_type="user_role", target_id=grant.id)
    db.flush()
    return _active_shares(db, actor, now)


def revoke_warning_share(db: Session, actor: Any, grant_id: uuid.UUID) -> list[dict[str, Any]]:
    _require_share_owner(actor)
    now = utcnow()
    row = db.scalar(_own_shares(actor).where(WarningShare.grant_id == grant_id))
    if row is None:
        raise NotFound("Share not found.")
    db.delete(row)
    record_audit(db, "advising.share_revoked", category="access", actor_id=actor.id,
           institution_id=actor.institution_id, target_type="user_role", target_id=grant_id)
    db.flush()
    return _active_shares(db, actor, now)


# ==================================================================================================
# Passkeys: sign in with the fingerprint, face or PIN of a device (feature 1). The device checks the
# person and holds the private key; only the public key is stored here. That makes a passkey two
# factors in one, so this sign-in skips the second step and the session counts as verified with two
# factors.
# ==================================================================================================


MAX_PASSKEYS_PER_USER = 10
PASSKEY_CHALLENGE_MINUTES = 5
PASSKEY_TIMEOUT_MS = 120_000
PASSKEY_REAUTH_MINUTES = 15  # accounts without a password prove control with a recent sign-in instead
PASSKEY_FAILURES_PER_IP = 30
PASSKEY_TRANSPORTS = {t.value for t in AuthenticatorTransport}
PASSKEY_REJECTED = (WebAuthnException, ValueError, KeyError, TypeError)


def _relying_party() -> tuple[str, str]:
    """The website's host, which each passkey belongs to, and its full origin."""
    url = urlsplit(get_settings().public_app_url)
    return url.hostname or "localhost", f"{url.scheme}://{url.netloc}"


def _new_passkey_challenge(db: Session, purpose: str, user_id: uuid.UUID | None) -> WebauthnChallenge:
    challenge = WebauthnChallenge(
        user_id=user_id,
        purpose=purpose,
        challenge=secrets.token_bytes(32),
        expires_at=utcnow() + timedelta(minutes=PASSKEY_CHALLENGE_MINUTES),
    )
    db.add(challenge)
    db.flush()
    return challenge


def _use_passkey_challenge(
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


def _passkey_options(challenge: WebauthnChallenge, options: Any) -> dict[str, Any]:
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
    if session is None or utcnow() - as_utc(session.created_at) > timedelta(minutes=PASSKEY_REAUTH_MINUTES):
        message = "Sign out and sign in again, then add the passkey within a few minutes."
        raise AppError(message, code="REAUTH_REQUIRED", status_code=403)


def start_passkey_registration(db: Session, user: User, session_id: uuid.UUID, password: str | None) -> dict[str, Any]:
    _check_it_is_them(db, user, session_id, password)
    existing = passkeys(db, user.id)
    if len(existing) >= MAX_PASSKEYS_PER_USER:
        message = f"You can have up to {MAX_PASSKEYS_PER_USER} passkeys. Remove one first."
        raise Conflict(message, code="TOO_MANY_PASSKEYS")
    challenge = _new_passkey_challenge(db, "register", user.id)
    options = generate_registration_options(
        rp_id=_relying_party()[0],
        rp_name=get_settings().app_name,
        user_name=user.email,
        user_id=user.id.bytes,
        user_display_name=user.full_name,
        challenge=challenge.challenge,
        timeout=PASSKEY_TIMEOUT_MS,
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.REQUIRED, user_verification=UserVerificationRequirement.REQUIRED
        ),
        exclude_credentials=[PublicKeyCredentialDescriptor(id=key.credential_id) for key in existing],
    )
    db.commit()
    return _passkey_options(challenge, options)


def finish_passkey_registration(
    db: Session, user: User, challenge_id: uuid.UUID, credential: dict[str, Any], name: str, ip: str | None
) -> PasskeyCredential:
    """Checks the device's answer to our challenge and stores its public key."""
    challenge = _use_passkey_challenge(db, challenge_id, "register", user.id)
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
    except PASSKEY_REJECTED as exc:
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
        transports=[t for t in transports if t in PASSKEY_TRANSPORTS],
        name=" ".join(name.split())[:80] or "Passkey",
        backed_up=verified.credential_backed_up,
    )
    db.add(key)
    db.flush()
    _record_passkey(db, user, ip, "auth.passkey_added", f"Passkey '{key.name}' added", key.id)
    send_transactional_email(db, user, "passkey_added", {"name": key.name}, key=f"passkey-added:{key.id}")
    db.commit()
    return key


def _record_passkey(db: Session, user: User | None, ip: str | None, action: str, summary: str, key_id: Any = None) -> None:
    record_audit(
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


def remove_passkey(db: Session, user: User, key_id: uuid.UUID, ip: str | None) -> None:
    key = db.get(PasskeyCredential, key_id)
    if key is None or key.user_id != user.id:
        raise NotFound()
    _record_passkey(db, user, ip, "auth.passkey_removed", f"Passkey '{key.name}' removed", key.id)
    db.delete(key)
    db.commit()


def start_passkey_sign_in(db: Session) -> dict[str, Any]:
    """No email needed: the browser offers the passkeys it holds for this website."""
    challenge = _new_passkey_challenge(db, "login", None)
    options = generate_authentication_options(
        rp_id=_relying_party()[0],
        challenge=challenge.challenge,
        timeout=PASSKEY_TIMEOUT_MS,
        user_verification=UserVerificationRequirement.REQUIRED,
    )
    db.commit()
    return _passkey_options(challenge, options)


def _verified_passkey_answer(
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


def _find_passkey(db: Session, credential: dict[str, Any]) -> PasskeyCredential | None:
    try:
        raw_id = base64url_to_bytes(str(credential.get("rawId") or credential.get("id") or ""))
    except ValueError:
        return None
    stmt = select(PasskeyCredential).where(PasskeyCredential.credential_id == raw_id)
    return db.scalar(stmt.with_for_update())


def passkey_sign_in(db: Session, challenge_id: uuid.UUID, credential: dict[str, Any], client: ClientInfo) -> LoginOutcome:
    """Every failure gets the same answer and counts towards the limit of this network address."""
    now = utcnow()
    throttle_keys = [("passkey-ip:" + (client.ip or "unknown")[:60], PASSKEY_FAILURES_PER_IP)]
    security.check_throttle(db, throttle_keys, now, advice=" and try again, or sign in with your password.")
    challenge = _use_passkey_challenge(db, challenge_id, "login", None)
    key = _find_passkey(db, credential)
    user = db.get(User, key.user_id) if key else None
    try:
        verified = _verified_passkey_answer(challenge, key, credential)
    except PASSKEY_REJECTED:
        verified = None
    if verified is None or key is None or user is None or user.status != "active":
        security.register_failure(db, throttle_keys, now)
        _record_passkey(db, user, client.ip, "auth.passkey_failed", "Passkey sign-in failed")
        db.commit()
        message = "That passkey couldn't be verified. Try again or sign in with your password."
        raise AppError(message, code="PASSKEY_INVALID", status_code=401)
    security.clear_throttle(db, throttle_keys)
    key.sign_count, key.last_used_at, key.backed_up = verified.new_sign_count, now, verified.credential_backed_up
    if get_settings().require_email_verification and user.email_verified_at is None:
        db.commit()
        message = "Confirm your email address first. We can send you a new confirmation code."
        raise AppError(message, code="EMAIL_NOT_VERIFIED", status_code=403)
    pair = create_session(db, user, method="passkey", mfa_verified=True, ip=client.ip, ua=client.user_agent)
    db.commit()
    return LoginOutcome(tokens=pair)


# ==================================================================================================
# Sign in as a sample person without a password, for showing the app (feature 1). Off unless
# `demo_mode` is set.
# ==================================================================================================


SAMPLE_DOMAIN = "campus1.example.com"  # the institution of the people that scripts/seed_demo.py adds


def demo_roles() -> list[str]:
    """The roles that can be tried out. Empty when demo mode is off."""
    return list(SYSTEM_ROLES) if get_settings().demo_allowed else []


def demo_sign_in(db: Session, role: str, client: ClientInfo) -> TokenPair:
    if role not in demo_roles():
        raise NotFound()
    user = db.scalar(
        select(User)
        .join(Institution, Institution.id == User.institution_id)
        .where(Institution.domain == SAMPLE_DOMAIN, User.email == f"{role}1@example.com", User.status == "active")
    )
    if user is None:
        raise NotFound("The sample data isn't loaded. Run backend/scripts/seed_demo.py first.")
    pair = create_session(db, user, method="demo", mfa_verified=True, ip=client.ip, ua=client.user_agent)
    record_audit(
        db,
        "auth.demo_sign_in",
        category="security",
        actor_id=user.id,
        institution_id=user.institution_id,
        ip=client.ip,
        summary=f"Demo sign-in as {role}",
    )
    db.commit()
    return pair
