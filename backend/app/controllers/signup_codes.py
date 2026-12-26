"""Sign-up keys for students and staff, and codes for a parent or guardian, on the web pages (feature 31)."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.controllers import controls
from app.controllers.course_access import Principal
from app.controllers.course_queries import audit
from app.controllers.exceptions import Conflict, NotFound, PermissionDenied, ValidationFailed
from app.controllers.formatting import iso
from app.controllers.profile_navigation import ROLE_LABELS
from app.controllers.queries import user_names
from app.controllers.settings import get_setting
from app.database import utcnow
from app.models import GuardianInvite, RegistrationKey
from app.views.schemas import Principal as Identity

GUARDIAN_INVITE_DAYS = 7
MAX_OPEN_GUARDIAN_INVITES = 5


def _key_status(key: RegistrationKey) -> str:
    if key.revoked_at or key.expires_at <= utcnow():
        return "revoked"
    return "used" if key.uses >= key.max_uses else "unused"


def _key_out(key: RegistrationKey, names: dict[uuid.UUID, str], raw: str | None = None) -> dict[str, Any]:
    return {
        "id": str(key.id),
        "key": raw or f"••••{key.key_hint}",
        "role": key.role_key,
        "note": key.label,
        "createdAt": iso(key.created_at),
        "expiresAt": iso(key.expires_at),
        "status": _key_status(key),
        "uses": key.uses,
        "maxUses": key.max_uses,
        "createdBy": names.get(key.created_by) if key.created_by else None,
        "shownOnce": raw is not None,
    }


def registration_keys(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require("regkeys.manage")
    keys = controls.list_registration_keys(db, p.institution_id)
    names = user_names(db, {key.created_by for key in keys})
    return [_key_out(key, names) for key in keys]


def create_registration_key(
    db: Session, p: Principal, actor: Identity, role_key: str, note: str, max_uses: int, days: int
) -> dict[str, Any]:
    """A sign-up key for one role in the whole institution. The key itself is shown once and never stored."""
    p.require("regkeys.manage")
    key, raw = controls.issue_registration_key(
        db,
        institution_id=p.institution_id,
        role_key=role_key,
        scope_type="institution",
        scope_id=None,
        label=note.strip() or f"{ROLE_LABELS.get(role_key, role_key)} sign-up",
        max_uses=max_uses,
        expires_in_days=days,
        actor_id=p.id,
        ip=p.ip,
        actor=actor,
    )
    return _key_out(key, {p.id: p.user.full_name}, raw)


def _own_key(db: Session, p: Principal, key_id: uuid.UUID) -> RegistrationKey:
    p.require("regkeys.manage")
    key = db.get(RegistrationKey, key_id)
    if key is None or key.institution_id != p.institution_id:
        raise NotFound("We couldn't find that registration key.")
    return key


def revoke_registration_key(db: Session, p: Principal, actor: Identity, key_id: uuid.UUID) -> dict[str, Any]:
    key = _own_key(db, p, key_id)
    controls.revoke_registration_key(db, actor, key_id, "Revoked on the registration keys page")
    return _key_out(key, user_names(db, {key.created_by}))


def delete_registration_key(db: Session, p: Principal, key_id: uuid.UUID) -> dict[str, Any]:
    key = _own_key(db, p, key_id)
    if _key_status(key) == "unused":
        raise Conflict("Revoke the key before deleting it.", code="KEY_ACTIVE")
    summary = f"Deleted key ••••{key.key_hint}"
    audit(db, p, "access.registration_key_deleted", "access", summary, target_type="registration_key", target_id=key.id)
    db.delete(key)
    return {"deleted": True}


def _invite_status(invite: GuardianInvite) -> str:
    if invite.revoked_at:
        return "revoked"
    if invite.used_at:
        return "accepted"
    return "expired" if invite.expires_at <= utcnow() else "sent"


def _invite_out(invite: GuardianInvite, p: Principal, raw: str | None = None) -> dict[str, Any]:
    return {
        "id": str(invite.id),
        "guardianEmail": invite.guardian_email,
        "studentName": p.user.full_name,
        "relation": invite.relation,
        "code": raw or f"••••{invite.code_hint}",
        "status": _invite_status(invite),
        "invitedAt": iso(invite.created_at),
        "expiresAt": iso(invite.expires_at),
        "permittedFields": list(invite.permitted_fields),
        "shownOnce": raw is not None,
    }


def family_invites(db: Session, p: Principal) -> list[dict[str, Any]]:
    stmt = select(GuardianInvite).where(GuardianInvite.student_id == p.id)
    return [_invite_out(invite, p) for invite in db.scalars(stmt.order_by(GuardianInvite.created_at.desc()))]


def create_family_invite(
    db: Session, p: Principal, guardian_email: str, relation: str, fields: list[str] | None
) -> dict[str, Any]:
    """A student creates a single-use code for a parent or guardian (shown once)."""
    if "student" not in p.role_keys:
        raise PermissionDenied("Only students can invite a parent or guardian.")
    allowed = set(get_setting(db, p.institution_id, "guardian.allowed_fields"))
    chosen = set(fields or allowed)
    if not chosen <= allowed:
        message = "Choose what they may see from: " + ", ".join(sorted(allowed)) + "."
        raise ValidationFailed(message, code="FIELD_NOT_PERMITTED")
    waiting = (GuardianInvite.student_id == p.id) & (GuardianInvite.expires_at > utcnow())
    waiting &= GuardianInvite.used_at.is_(None) & GuardianInvite.revoked_at.is_(None)
    if db.scalar(select(func.count()).select_from(GuardianInvite).where(waiting)) >= MAX_OPEN_GUARDIAN_INVITES:
        message = f"You already have {MAX_OPEN_GUARDIAN_INVITES} unused codes. Revoke one first."
        raise Conflict(message, code="TOO_MANY_INVITES")
    body = SimpleNamespace(
        guardian_email=guardian_email,
        relation=relation,
        permitted_fields=sorted(chosen),
        notify=True,
        expires_in_days=GUARDIAN_INVITE_DAYS,
    )
    invite, raw = controls.issue_guardian_invite(db, p.user, body, p.ip)
    return _invite_out(invite, p, raw)


def revoke_family_invite(db: Session, p: Principal, invite_id: uuid.UUID) -> dict[str, Any]:
    invite = db.get(GuardianInvite, invite_id)
    if invite is None or invite.student_id != p.id:
        raise NotFound()
    if invite.used_at is None and invite.revoked_at is None:
        invite.revoked_at = utcnow()
    return _invite_out(invite, p)
