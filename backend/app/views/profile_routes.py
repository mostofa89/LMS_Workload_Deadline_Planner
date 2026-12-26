"""F03 endpoints use the same bearer principal and database dependency as identity routes."""

from typing import Any

from fastapi import Depends
from sqlalchemy.orm import Session

from app.controllers import profile
from app.database import get_db
from app.views import profile_schemas as schemas
from app.views.helpers import get_principal
from app.views.schemas import Principal

P = Depends(get_principal)
DB = Depends(get_db)


def me(p: Principal = P, db: Session = DB) -> dict[str, Any]:
    out = profile.me(db, p)
    db.commit()  # last-active timestamp
    return out


def update_profile(
    body: schemas.ProfileIn, p: Principal = P, db: Session = DB
) -> dict[str, Any]:
    out = profile.update_profile(db, p, body.model_dump(exclude_unset=True))
    db.commit()
    return out


def get_preferences(p: Principal = P, db: Session = DB) -> Any:
    pref = profile.get_preferences(db, p)
    db.commit()  # created with defaults on first read
    return pref


def save_preferences(
    body: schemas.PreferencesModel, p: Principal = P, db: Session = DB
) -> Any:
    pref = profile.save_preferences(db, p, body.model_dump())
    db.commit()
    return pref
