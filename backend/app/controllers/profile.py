"""F03 self-service profile and preference operations."""

import re
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.controllers.course_access import academic_principal
from app.controllers.course_queries import current_term
from app.controllers.exceptions import NotAuthenticated
from app.controllers.profile_navigation import ROLE_PRECEDENCE, nav_for, ui_flags
from app.database import as_utc, utcnow
from app.models import GuardianLink, User, UserPreferences
from app.views.schemas import Principal


def initials_of(name: str) -> str:
    """Initials for an avatar, skipping titles such as Dr or Prof."""
    words = [
        w for w in re.split(r"\s+", name.replace(".", " ")) if w and w[0].isalpha()
    ]
    words = [
        w for w in words if w.lower() not in {"dr", "prof", "mr", "mrs", "ms"}
    ] or words
    return "".join(w[0] for w in words[:2]).upper() or "?"


def _owner(db: Session, p: Principal) -> User:
    user = db.get(User, p.id)
    if user is None:
        raise NotAuthenticated()
    return user


def _own_profile(db: Session, p: Principal, user: User) -> dict[str, Any]:
    role = next(
        (key for key in ROLE_PRECEDENCE if key in p.roles),
        next(iter(p.roles), "student"),
    )
    label = next(
        (grant.role.name for grant in user.roles if grant.role.key == role),
        role.replace("_", " ").title(),
    )
    active = user.last_active_at or user.last_login_at
    row: dict[str, Any] = {
        "id": str(user.id),
        "name": user.full_name,
        "email": user.email,
        "phone": user.phone,
        "role": role,
        "roleName": label,
        "roles": p.roles,
        "department": user.department or None,
        "avatarInitials": user.avatar_initials or initials_of(user.full_name),
        "title": user.title or label,
        "status": user.status,
        "lastActive": active.isoformat() if active else None,
        "created_at": user.created_at.isoformat(),
        "timezone": user.timezone,
    }
    if "student" in p.roles:
        row["studentId"] = user.external_id
        term = current_term(db, user.institution_id) if user.institution_id else None
        if term:
            row["semester"] = term.name
    elif user.external_id:
        row["employeeId"] = user.external_id
    if role == "parent":
        student = db.scalar(
            select(User)
            .join(GuardianLink, GuardianLink.student_id == User.id)
            .where(
                GuardianLink.guardian_id == p.id,
                GuardianLink.status == "active",
                User.institution_id == p.institution_id,
            )
        )
        row["linkedStudentId"] = (
            (student.external_id or str(student.id)) if student else None
        )
    return row


def me(db: Session, p: Principal) -> dict[str, Any]:
    user = _owner(db, p)
    now = utcnow()
    active = as_utc(user.last_active_at)
    if active is None or now - active > timedelta(minutes=5):
        user.last_active_at = now
    profile = _own_profile(db, p, user)
    flags = ui_flags(p.capabilities)
    if user.institution_id:
        # Derive course and calendar flags from scoped grants. Scope checks still happen on each course request.
        caller = academic_principal(db, p)
        flags["courses.access"] = caller.has_self("self.read") or bool(caller.scopes("course.read"))
        flags["calendar.access"] = (
            caller.has_self("self.read") or bool(caller.scopes("assessment.read"))
            or caller.has("exam.read") or caller.has("guardian.read_linked")
        )
        flags["terms.access"] = caller.has("term.manage")
        flags["courses.manage"] = bool(caller.scopes("course.manage") or caller.scopes("enrollment.manage"))
    return {
        "user": profile,
        "permissions": flags,
        "nav": nav_for(profile["role"], flags),
    }


def update_profile(
    db: Session, p: Principal, changes: dict[str, Any]
) -> dict[str, Any]:
    user = _owner(db, p)
    for key in ("full_name", "phone", "timezone"):
        if key in changes:
            setattr(user, key, changes[key])
    if "full_name" in changes:
        user.avatar_initials = ""
    db.flush()
    return _own_profile(db, p, user)


def get_preferences(db: Session, p: Principal) -> UserPreferences:
    pref = db.get(UserPreferences, p.id)
    if pref is None:
        pref = UserPreferences(user_id=p.id)
        db.add(pref)
        db.flush()
    return pref


def save_preferences(
    db: Session, p: Principal, values: dict[str, Any]
) -> UserPreferences:
    pref = get_preferences(db, p)
    for key, value in values.items():
        setattr(pref, key, value)
    db.flush()
    return pref
