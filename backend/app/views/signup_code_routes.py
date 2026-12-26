"""Sign-up keys and family codes on the web pages (feature 31)"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import Depends
from sqlalchemy.orm import Session

from app.controllers import signup_codes as c
from app.controllers.course_access import Principal
from app.database import get_db
from app.views import signup_code_schemas as schemas
from app.views.course_routes import course_caller
from app.views.helpers import get_principal
from app.views.schemas import Principal as Identity

Json = dict[str, Any]
P = Depends(course_caller)
DB = Depends(get_db)


def registration_keys(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.registration_keys(db, p)


def create_registration_key(
    body: schemas.RegistrationKeyIn, p: Principal = P, actor: Identity = Depends(get_principal), db: Session = DB
) -> Json:
    out = c.create_registration_key(db, p, actor, body.role, body.note, body.max_uses, body.expires_in_days)
    db.commit()
    return out


def revoke_registration_key(
    key_id: uuid.UUID, p: Principal = P, actor: Identity = Depends(get_principal), db: Session = DB
) -> Json:
    out = c.revoke_registration_key(db, p, actor, key_id)
    db.commit()
    return out


def delete_registration_key(key_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = c.delete_registration_key(db, p, key_id)
    db.commit()
    return out


def family_invites(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.family_invites(db, p)


def create_family_invite(body: schemas.FamilyInviteIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.create_family_invite(db, p, body.guardian_email, body.relation, body.permitted_fields)
    db.commit()
    return out


def revoke_family_invite(invite_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Json:
    out = c.revoke_family_invite(db, p, invite_id)
    db.commit()
    return out
