"""The permission switches of each built-in role, and who is an administrator (feature 2)."""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.controllers import controls
from app.controllers.course_access import ADMIN, DEFAULTS, TA_CAPS, Principal, role_caps
from app.controllers.course_queries import audit
from app.controllers.exceptions import Conflict, NotFound, PermissionDenied, ValidationFailed
from app.controllers.formatting import iso, normalize_email
from app.controllers.people import users_public
from app.controllers.profile_navigation import ROLE_LABELS, UI_PERMISSIONS, ui_flags
from app.controllers.queries import user_names
from app.controllers.roles import KNOWN_CAPABILITIES, SYSTEM_ROLES, grant_role
from app.database import utcnow
from app.models import MfaFactor, PermissionOverride, Record, Role, User, UserRole
from app.views.schemas import Principal as Identity

ADMIN_ROLES = ("admin", "superadmin")
# Only administrators have these, so only someone who has one can give it to a role.
GOVERNANCE_CAPS = (ADMIN | {"admin.manage"}).difference(*(DEFAULTS[key] for key in DEFAULTS if key not in ADMIN_ROLES))
# Without these a student or a guardian could not use the app at all.
PROTECTED_CAPS = {"self.read", "guardian.read_linked"}


def list_users(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require("user.manage")
    stmt = select(User).where(User.institution_id == p.institution_id).order_by(User.full_name).limit(2000)
    return users_public(db, list(db.scalars(stmt)))


def set_user_status(db: Session, actor: Identity, user_id: uuid.UUID, status: str, reason: str) -> dict[str, Any]:
    return users_public(db, [controls.admin_set_user_status(db, actor, user_id, status, reason)])[0]


def _override_row(db: Session, p: Principal, role_key: str) -> PermissionOverride | None:
    p.require("role.manage")
    if role_key not in SYSTEM_ROLES:
        raise NotFound("We couldn't find that role.", code="ROLE_NOT_FOUND")
    return db.get(PermissionOverride, (p.institution_id, role_key))


def role_permissions(db: Session, p: Principal, role_key: str) -> dict[str, Any]:
    row = _override_row(db, p, role_key)
    overrides = row.overrides if row else {}
    caps = role_caps(role_key, overrides)
    return {
        "role": role_key,
        "roleName": ROLE_LABELS[role_key],
        "permissions": ui_flags(caps),
        "keys": list(UI_PERMISSIONS),
        "capabilities": sorted(caps),
        "overrides": overrides,
    }


def role_permission_rows(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require("role.manage")
    rows = db.scalars(select(PermissionOverride).where(PermissionOverride.institution_id == p.institution_id))
    overrides = {row.role_key: row.overrides for row in rows}
    return [
        {"role": key, "roleName": ROLE_LABELS[key], "permissions": ui_flags(role_caps(key, overrides.get(key, {})))}
        for key in SYSTEM_ROLES
    ]


def _switched(caps: set[str], flags: dict[str, bool]) -> set[str]:
    """`caps` after the switches of the page. On adds what the switch grants, off removes all that keeps it on."""
    for key, on in flags.items():
        rule = UI_PERMISSIONS[key]
        if rule.get("always"):
            continue
        held = caps & set(rule["any"])
        if on and not held:
            caps = caps | set(rule["grants"])
        elif not on and held & PROTECTED_CAPS:
            message = f"'{key}' is part of this role's core access and can't be switched off."
            raise ValidationFailed(message, code="CORE_PERMISSION")
        elif not on:
            caps = caps - held
    return caps


def _check_change(p: Principal, role_key: str, added: set[str], removed: set[str]) -> None:
    if "admin.manage" in added and not p.has("admin.manage"):
        raise PermissionDenied("Only a super administrator can give administrator access.", code="ESCALATION_DENIED")
    if any(not p.has(cap) for cap in added & GOVERNANCE_CAPS):
        message = "You can't give administrative access you don't hold yourself."
        raise PermissionDenied(message, code="ESCALATION_DENIED")
    if role_key in ADMIN_ROLES and not p.has("admin.manage"):
        message = "Only a super administrator can change the permissions of administrators."
        raise PermissionDenied(message, code="ESCALATION_DENIED")
    if role_key in ADMIN_ROLES and "role.manage" in removed:
        message = "Administrators always keep the permission to manage roles."
        raise PermissionDenied(message, code="CORE_PERMISSION")
    if role_key == "teaching_assistant" and added - TA_CAPS:
        message = "This permission can't be given to teaching assistants."
        raise ValidationFailed(message, code="ROLE_LIMIT")


def update_role_permissions(db: Session, p: Principal, role_key: str, flags: dict[str, bool]) -> dict[str, Any]:
    row = _override_row(db, p, role_key)
    unknown = set(flags) - set(UI_PERMISSIONS)
    if unknown:
        raise ValidationFailed("Unknown permission: " + ", ".join(sorted(unknown)), code="UNKNOWN_PERMISSION")
    previous = dict(row.overrides) if row else {}
    caps = role_caps(role_key, previous)
    wanted = _switched(caps, flags)
    added, removed = wanted - caps, caps - wanted
    if not (added or removed):
        return role_permissions(db, p, role_key)
    _check_change(p, role_key, added, removed)
    if row is None:
        row = PermissionOverride(institution_id=p.institution_id, role_key=role_key)
        db.add(row)
    # Switches of the 12 main permissions stay. The others are stored as the difference from them.
    main = {cap: on for cap, on in previous.items() if cap in KNOWN_CAPABILITIES}
    base = role_caps(role_key, main)
    row.overrides = main | dict.fromkeys(wanted - base, True) | dict.fromkeys(base - wanted, False)
    row.updated_by = p.id
    _audit(db, p, "changed", role_key, added=sorted(added), removed=sorted(removed), previous_overrides=previous)
    db.flush()
    return role_permissions(db, p, role_key)


def reset_role_permissions(db: Session, p: Principal, role_key: str) -> dict[str, Any]:
    row = _override_row(db, p, role_key)
    if row is not None:
        caps, standard = role_caps(role_key, row.overrides), role_caps(role_key, {})
        _check_change(p, role_key, standard - caps, caps - standard)
        _audit(db, p, "reset", role_key, previous_overrides=dict(row.overrides))
        db.delete(row)
        db.flush()
    return role_permissions(db, p, role_key)


def _audit(db: Session, p: Principal, what: str, role_key: str, **meta: Any) -> None:
    summary = f"{what.title()} {ROLE_LABELS[role_key]} permissions"
    audit(db, p, f"access.role_permissions_{what}", "access", summary, meta={"role": role_key, **meta})


def _admin_grants(db: Session, institution_id: uuid.UUID) -> list[tuple[UserRole, User, str]]:
    return list(
        db.execute(
            select(UserRole, User, Role.key)
            .join(User, User.id == UserRole.user_id)
            .join(Role, Role.id == UserRole.role_id)
            .where(User.institution_id == institution_id, Role.key.in_(ADMIN_ROLES))
            .order_by(Role.key.desc(), User.full_name)
        ).tuples()
    )


def super_admin_overview(db: Session, p: Principal) -> dict[str, Any]:
    """Who holds administrator access, whether they use 2FA, and recent privileged changes."""
    p.require("admin.manage")
    grants = _admin_grants(db, p.institution_id)
    confirmed = MfaFactor.user_id.in_([u.id for _, u, _ in grants]) & MfaFactor.confirmed_at.is_not(None)
    with_mfa = set(db.scalars(select(MfaFactor.user_id).where(confirmed)))
    admins = [
        {
            "userId": str(u.id),
            "name": u.full_name,
            "email": u.email,
            "role": role,
            "status": u.status,
            "mfa": u.id in with_mfa,
            "lastLoginAt": iso(u.last_login_at),
            "grantedAt": iso(grant.created_at),
            "isYou": u.id == p.id,
        }
        for grant, u, role in grants
    ]
    changes = _recent_changes(db, p.institution_id)
    names = user_names(db, {r.actor_id for r in changes})
    return {
        "kpis": {
            "superadmins": sum(1 for a in admins if a["role"] == "superadmin"),
            "admins": sum(1 for a in admins if a["role"] == "admin"),
            "withoutMfa": sum(1 for a in admins if not a["mfa"] and a["status"] == "active"),
            "privilegedChanges7d": len(changes),
        },
        "administrators": admins,
        "recentChanges": [
            {
                "id": str(r.id),
                "at": iso(r.created_at),
                "action": r.action,
                "category": r.category,
                "summary": r.summary,
                "actor": names.get(r.actor_id, "System"),
            }
            for r in changes[:25]
        ],
    }


def _recent_changes(db: Session, institution_id: uuid.UUID) -> list[Record]:
    """Changes to access, settings and security in the last seven days, without everyday sign-ins."""
    rows = db.scalars(
        select(Record)
        .where(
            Record.institution_id == institution_id,
            Record.created_at >= utcnow() - timedelta(days=7),
            Record.category.in_(("access", "config", "security")),
        )
        .order_by(Record.created_at.desc())
        .limit(500)
    )
    routine = ("auth.login", "auth.refresh", "auth.logout", "security.demo_sign_in")
    return [row for row in rows if not row.action.startswith(routine)]


def grant_admin(db: Session, p: Principal, actor: Identity, email: str, role_key: str) -> dict[str, Any]:
    p.require("admin.manage")
    user = db.scalar(select(User).where(User.email == normalize_email(email)))
    if user is None or user.institution_id != p.institution_id:
        raise NotFound("No account in your institution uses that email.")
    if user.status != "active":
        raise Conflict("This account is disabled. Re-enable it first.", code="USER_DISABLED")
    grant_role(db, actor, user, role_key, "institution", None)
    return super_admin_overview(db, p)


def revoke_admin(db: Session, p: Principal, actor: Identity, user_id: uuid.UUID, role_key: str) -> dict[str, Any]:
    """The last super administrator can't be removed."""
    p.require("admin.manage")
    if role_key not in ADMIN_ROLES:
        raise ValidationFailed("Only administrator roles are managed here.", code="ROLE_NOT_ALLOWED")
    grants = _admin_grants(db, p.institution_id)
    grant = next((g for g, u, key in grants if u.id == user_id and key == role_key), None)
    if grant is None:
        raise NotFound()
    if role_key == "superadmin" and sum(1 for _, _, key in grants if key == "superadmin") == 1:
        raise Conflict("You can't remove the last super administrator.", code="LAST_SUPERADMIN")
    if user_id == p.id:
        raise PermissionDenied(
            "You can't change your own access. Ask another administrator.", code="SELF_ACTION_DENIED"
        )
    controls.revoke_role(db, actor, user_id, grant.id)
    return super_admin_overview(db, p)
