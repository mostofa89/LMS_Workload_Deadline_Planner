"""How people are shown in lists on the web pages (feature 2)."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.controllers.course_access import Principal
from app.controllers.course_queries import current_term, role_keys_by_user
from app.controllers.formatting import iso
from app.controllers.profile import initials_of
from app.controllers.profile_navigation import ROLE_LABELS, ROLE_PRECEDENCE
from app.controllers.queries import linked_student
from app.models import User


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
