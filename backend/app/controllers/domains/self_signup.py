"""Self sign-up (F31): registration keys, student, staff and guardian sign-up, guardian links and invites."""

# Who can sign up (all accounts confirm their email before they can sign in):
#   student          open when the institution allows it (signup.students_open)
#   parent/guardian  only with a code a student created (links them to that student)
#   any staff role   only with an administrator-issued registration key; the key fixes
#                    the institution, role and scope, so sign-up can never grant more
#                    than the administrator handed out.
# Responses never reveal whether an email address already has an account.

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.controllers.actions import sync_assignment
from app.controllers.constants import (
    GUARDIAN_INVITE_DAYS,
    MAX_OPEN_INVITES,
    SIGNUP_KEY_ROLES,
)
from app.controllers.controllers import get_setting, record
from app.controllers.data_types import LoginOutcome
from app.controllers.domains.identity import (
    _maybe_activate,
    _sso_session,
    activate_invited_guardian_links,
    check_throttle,
    issue_email_verification,
    preferences,
    register_failure,
)
from app.controllers.exceptions import (
    _signup_rejected,
)
from app.controllers.formatting import (
    _human_code,
    _iso,
    _role_prefix,
    normalize_code_text,
    normalize_email,
)
from app.controllers.permissions import (
    ROLE_LABELS,
    Principal,
    ensure_no_escalation,
)
from app.controllers.queries import (
    _own_key,
    get_role,
)
from app.controllers.services.email import send_transactional_email
from app.models.models import (
    GuardianInvite,
    GuardianLink,
    RegistrationKey,
    SsoIdentity,
    User,
    UserRole,
)
from app.security import (
    decode_jwt,
    hash_password,
    password_problems,
    token_digest,
)
from app.utils import (
    AppError,
    Conflict,
    NotFound,
    PermissionDenied,
    ValidationFailed,
    utcnow,
)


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


# Feature F31 / FR-31 — Self Sign-up (Owner: Member 1)
def create_guardian_invite(
    db: Session, actor: Principal, fields: list[str], notify: bool
) -> tuple[GuardianInvite, str]:
    """A student creates a single-use code for a parent/guardian. Returns (row, raw code)."""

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
