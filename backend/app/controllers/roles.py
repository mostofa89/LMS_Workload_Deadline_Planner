"""Roles, capabilities and per-institution settings."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.controllers.audit import record
from app.controllers.exceptions import Conflict, NotFound, PermissionDenied, ValidationFailed, user_not_found
from app.models import Institution, PermissionOverride, Role, User, UserRole

STAFF_SIGNUP_ROLES = (
    "instructor",
    "teaching_assistant",
    "coordinator",
    "department_head",
    "advisor",
    "exam_controller",
    "registrar",
    "admin",
    "superadmin",
    "support",
)
SIGNUP_KEY_ROLES = ("student", *STAFF_SIGNUP_ROLES)

ROLE_KEY_PREFIX: dict[str, str] = {
    "student": "STU",
    "instructor": "INST",
    "teaching_assistant": "TA",
    "coordinator": "CORD",
    "department_head": "DHOD",
    "advisor": "ADV",
    "exam_controller": "EXAM",
    "registrar": "REG",
    "admin": "ADM",
    "superadmin": "SADM",
    "support": "SUP",
}

CAPABILITY_CATALOG: dict[str, str] = {
    "auth.manage": "Recover accounts, reset 2FA, sign out or unlock users",
    "users.read": "View user profiles and directory",
    "users.write": "Create and update user accounts",
    "roles.read": "View roles and capabilities",
    "roles.write": "Create custom roles and assign role grants",
    "regkeys.manage": "Issue, view and revoke self-signup registration keys",
    "institution.manage": "Update institution signup and policy settings",
    "courses.read": "View courses and workloads",
    "courses.write": "Manage courses, sections, deadlines and assessments",
    "advising.read": "View assigned students' aggregate workload",
    "guardian.read": "View linked student progress",
    "workload.self": "Manage own workload and study plan",
}
KNOWN_CAPABILITIES: set[str] = set(CAPABILITY_CATALOG)
STAFF_ONLY: set[str] = {
    "auth.manage",
    "users.read",
    "users.write",
    "roles.read",
    "roles.write",
    "regkeys.manage",
    "institution.manage",
    "courses.write",
    "advising.read",
}
# Capabilities over one's own data. Handing them out gives nobody power over other people.
PERSONAL: set[str] = {"workload.self", "guardian.read"}

SYSTEM_ROLES: dict[str, dict[str, Any]] = {
    "student": {"name": "Student", "scope": "self", "caps": ["workload.self", "courses.read"]},
    "parent": {"name": "Parent / Guardian", "scope": "self", "caps": ["guardian.read"]},
    "instructor": {"name": "Instructor", "scope": "section", "caps": ["courses.read", "courses.write", "users.read"]},
    "teaching_assistant": {"name": "Teaching Assistant", "scope": "section", "caps": ["courses.read", "courses.write"]},
    "coordinator": {"name": "Course Coordinator", "scope": "program",
                    "caps": ["courses.read", "courses.write", "users.read"]},
    "department_head": {"name": "Department Head", "scope": "department",
                        "caps": ["courses.read", "courses.write", "users.read", "roles.read"]},
    "advisor": {"name": "Academic Advisor", "scope": "institution",
                "caps": ["courses.read", "users.read", "advising.read"]},
    "exam_controller": {"name": "Exam Controller", "scope": "institution", "caps": ["courses.read"]},
    "registrar": {"name": "Registrar", "scope": "institution",
                  "caps": ["users.read", "users.write", "regkeys.manage", "courses.read"]},
    "support": {"name": "Support / Help Desk", "scope": "institution", "caps": ["users.read", "auth.manage"]},
    "admin": {"name": "System Administrator", "scope": "institution", "caps": sorted(KNOWN_CAPABILITIES)},
    "superadmin": {"name": "Super Administrator", "scope": "institution", "caps": sorted(KNOWN_CAPABILITIES)},
}

# Capabilities every built-in role carries, on top of any stored in `role_capabilities`.
SYSTEM_ROLE_CAPABILITIES: dict[str, set[str]] = {
    key: set(spec["caps"]) for key, spec in SYSTEM_ROLES.items()
}


def check_caps_known(caps: list[str] | set[str]) -> None:
    unknown = sorted(set(caps) - KNOWN_CAPABILITIES)
    if unknown:
        raise ValidationFailed(
            "Unknown capability: " + ", ".join(unknown),
            code="UNKNOWN_CAPABILITY",
        )


# Defaults for keys stored in `Institution.settings`.
INSTITUTION_SETTING_DEFAULTS: dict[str, Any] = {
    "signup.student_open": True,
    "signup.parent_open": True,
    "signup.student_email_domains": [],
    "workload.spread_days": 7,
    "workload.daily_thresholds": {"light_max": 0.5, "moderate_max": 0.8, "heavy_max": 1.0},
    "workload.daily_threshold_hours": None,
    "workload.weekly_threshold_hours": 20.0,
    "clash.window_hours": 24,
    "clash.major_types": ["exam", "project", "presentation"],
    "clash.suggestion_days": 7,
}


def role_prefix(role_key: str) -> str:
    return ROLE_KEY_PREFIX.get(role_key, "KEY")


def institution_settings(db: Session, institution_id: uuid.UUID | None) -> dict[str, Any]:
    """The settings the institution has stored; empty if it has none."""
    institution = db.get(Institution, institution_id) if institution_id else None
    return institution.settings if institution is not None and institution.settings else {}


def setting_value(settings: dict[str, Any], key: str) -> Any:
    """The stored value for `key`, falling back to the documented default."""
    return settings.get(key, INSTITUTION_SETTING_DEFAULTS.get(key))


def institution_setting(db: Session, institution_id: uuid.UUID | None, key: str) -> Any:
    return setting_value(institution_settings(db, institution_id), key)


def get_role(db: Session, institution_id: uuid.UUID | None, role_key: str) -> Role:
    """The institution's role for `role_key` (or the system-wide one). Built-in roles are created on first use."""
    stmt = select(Role).where(Role.key == role_key)
    if institution_id:
        stmt = stmt.where((Role.institution_id == institution_id) | (Role.institution_id.is_(None)))
    else:
        stmt = stmt.where(Role.institution_id.is_(None))
    role = db.scalars(stmt.order_by(Role.institution_id.is_(None))).first()
    if role is None:
        if role_key not in SYSTEM_ROLES:
            raise NotFound("We couldn't find that role.", code="ROLE_NOT_FOUND")
        role = Role(key=role_key, name=role_key.replace("_", " ").title(), is_system=True, institution_id=None)
        db.add(role)
        db.flush()
    return role


def user_role_keys(user: User) -> set[str]:
    return {ur.role.key for ur in user.roles}


def role_capabilities(role: Role) -> set[str]:
    """The stored capabilities, and those a built-in role always has."""
    return {c.capability for c in role.capabilities} | SYSTEM_ROLE_CAPABILITIES.get(role.key, set())


def is_admin(actor: Any) -> bool:
    return not {"admin", "superadmin"}.isdisjoint(actor.roles)


def user_capabilities(db: Session, user: User) -> set[str]:
    overrides: dict[str, dict[str, bool]] = {}
    if user.institution_id is not None:
        rows = db.scalars(
            select(PermissionOverride).where(PermissionOverride.institution_id == user.institution_id)
        )
        overrides = {row.role_key: dict(row.overrides or {}) for row in rows}

    caps: set[str] = set()
    for grant in user.roles:
        role_caps = role_capabilities(grant.role)
        if grant.granted_capabilities is not None:
            role_caps &= set(grant.granted_capabilities)
        override = overrides.get(grant.role.key)
        if override:
            role_caps |= {c for c, allowed in override.items() if allowed}
            role_caps -= {c for c, allowed in override.items() if not allowed}
        caps |= role_caps
    return caps


def ensure_no_escalation(actor: Any, capabilities: set[str]) -> None:
    """An actor can't hand out capabilities they don't hold (super administrators excepted)."""
    if actor is None or "superadmin" in getattr(actor, "roles", []):
        return
    missing = set(capabilities) - PERSONAL - set(getattr(actor, "capabilities", set()))
    if missing:
        raise PermissionDenied("You can't grant capabilities you don't hold.", code="PRIVILEGE_ESCALATION")


def ensure_roles_stay_manageable(role_key: str, overrides: dict[str, bool]) -> None:
    """Without these permissions nobody could undo the change."""
    if role_key in ("admin", "superadmin") and not all(overrides.get(c, True) for c in ("roles.read", "roles.write")):
        raise PermissionDenied("Administrators always keep the permissions to view and manage roles.",
                               code="CORE_PERMISSION")


def ensure_may_assign(actor: Any, role_key: str) -> None:
    """Administrators hold the same capabilities as super administrators, so the check above can't stop them."""
    if role_key == "superadmin" and actor is not None and "superadmin" not in actor.roles:
        raise PermissionDenied("Only a super administrator can give someone this role.", code="ESCALATION_DENIED")


def _grant_scope_id(scope_type: str, scope_id: uuid.UUID | None) -> uuid.UUID | None:
    """The checked scope ID; None for a grant on the whole institution or on oneself."""
    if scope_type not in ("institution", "department", "program", "section", "self"):
        raise ValidationFailed("Choose a valid scope.", code="INVALID_SCOPE")
    if scope_type in ("department", "program", "section") and scope_id is None:
        raise ValidationFailed("Choose the department, program or section for this grant.", code="SCOPE_ID_REQUIRED")
    return None if scope_type in ("institution", "self") else scope_id


def _effective_caps(role: Role, granted_capabilities: list[str] | None) -> set[str]:
    """The chosen capabilities, or everything the role has when none were chosen."""
    if granted_capabilities is not None:
        check_caps_known(granted_capabilities)
        return set(granted_capabilities)
    return role_capabilities(role)


def _find_grant(
    db: Session, user_id: uuid.UUID, role_id: uuid.UUID, scope_type: str, scope_id: uuid.UUID | None
) -> UserRole | None:
    return db.scalar(
        select(UserRole).where(
            UserRole.user_id == user_id,
            UserRole.role_id == role_id,
            UserRole.scope_type == scope_type,
            UserRole.scope_id == scope_id,
        )
    )


def grant_role(
    db: Session,
    actor: Any,
    target: User,
    role_key: str,
    scope_type: str,
    scope_id: uuid.UUID | None,
    granted_capabilities: list[str] | None = None,
) -> UserRole:
    if target.institution_id != actor.institution_id:
        raise user_not_found()
    scope_id = _grant_scope_id(scope_type, scope_id)

    role = get_role(db, actor.institution_id, role_key)
    ensure_no_escalation(actor, _effective_caps(role, granted_capabilities))
    ensure_may_assign(actor, role.key)

    if _find_grant(db, target.id, role.id, scope_type, scope_id) is not None:
        raise Conflict("The user already holds that role in this scope.", code="ROLE_ALREADY_GRANTED")

    grant = UserRole(
        user_id=target.id,
        role_id=role.id,
        scope_type=scope_type,
        scope_id=scope_id,
        granted_capabilities=sorted(set(granted_capabilities)) if granted_capabilities is not None else None,
        created_by=actor.id,
    )
    db.add(grant)
    db.flush()
    record(
        db,
        "access.role_granted",
        category="access",
        actor_id=actor.id,
        institution_id=actor.institution_id,
        target_type="user",
        target_id=target.id,
        ip=getattr(actor, "ip", None),
        summary=f"Granted role '{role.key}' ({scope_type}) to user",
        meta={"role": role.key, "scope_type": scope_type, "scope_id": str(scope_id) if scope_id else None},
    )
    return grant
