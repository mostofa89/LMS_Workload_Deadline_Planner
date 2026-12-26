"""F03 endpoints use the same bearer principal and database dependency as identity routes."""

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.controllers import profile
from app.database import get_db
from app.views import profile_schemas as schemas
from app.views.helpers import get_principal
from app.views.schemas import Principal

router = APIRouter()
P = Depends(get_principal)
DB = Depends(get_db)


@router.get("/app/me", tags=["F03 profile"])
def me(p: Principal = P, db: Session = DB) -> dict[str, Any]:
    out = profile.me(db, p)
    db.commit()  # last-active timestamp
    return out


@router.patch("/me", tags=["F03 profile"])
def update_profile(
    body: schemas.ProfileIn, p: Principal = P, db: Session = DB
) -> dict[str, Any]:
    out = profile.update_profile(db, p, body.model_dump(exclude_unset=True))
    db.commit()
    return out


@router.get(
    "/me/preferences", response_model=schemas.PreferencesModel, tags=["F03 profile"]
)
def get_preferences(p: Principal = P, db: Session = DB) -> Any:
    pref = profile.get_preferences(db, p)
    db.commit()  # created with defaults on first read
    return pref


@router.put(
    "/me/preferences", response_model=schemas.PreferencesModel, tags=["F03 profile"]
)
def save_preferences(
    body: schemas.PreferencesModel, p: Principal = P, db: Session = DB
) -> Any:
    pref = profile.save_preferences(db, p, body.model_dump())
    db.commit()
    return pref
