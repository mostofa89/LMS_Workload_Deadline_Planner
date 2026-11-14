"""Role-based access control administration (F2): users, roles, grants, permission overrides and the
super-administrator console."""

# User, role and grant use cases. Every access change is audited.

from __future__ import annotations

import typing
import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.controllers.actions import sync_assignment
from app.controllers.constants import (
    ADMIN_ROLES,
    PROTECTED_CAPS,
)
from app.controllers.controllers import record
from app.controllers.domains.identity import issue_email_verification, preferences, revoke_all_sessions
from app.controllers.formatting import (
    _iso,
    normalize_email,
)
from app.controllers.permissions import (
    ROLE_LABELS,
    STAFF_ONLY,
    SYSTEM_ROLES,
    UI_PERMISSIONS,
    Principal,
    _check_caps_known,
    ensure_no_escalation,
    ui_flags_for_caps,
)
from app.controllers.queries import (
    _privileged_grants,
    _role_caps,
    confirmed_factors,
    get_role,
    ui_user_public,
    user_in_institution_by_email,
)
from app.models.models import (
    AuditEvent,
    InstructorAssignment,
    PermissionOverride,
    Role,
    RoleCapability,
    TAAssignment,
    User,
    UserRole,
)
from app.utils import (
    Conflict,
    NotFound,
    PermissionDenied,
    ValidationFailed,
    utcnow,
)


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


def ui_users(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require("user.manage")
    users = db.scalars(
        select(User).where(User.institution_id == p.institution_id).order_by(User.full_name).limit(2000)
    ).all()
    return [ui_user_public(db, u) for u in users]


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
