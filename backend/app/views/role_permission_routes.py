"""Users, the permissions of each role and administrators (feature 2)"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.controllers import role_permissions as c
from app.controllers.course_access import Principal
from app.database import get_db
from app.views import role_permission_schemas as schemas
from app.views.academic_routes import AcademicRoute
from app.views.course_routes import course_caller
from app.views.helpers import get_principal, require_capability
from app.views.schemas import Principal as Identity

router = APIRouter(route_class=AcademicRoute)
Json = dict[str, Any]
P = Depends(course_caller)
DB = Depends(get_db)


@router.get("/app/users", tags=["F02 access control"])
def users(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.list_users(db, p)


@router.patch("/users/{user_id}/status", tags=["F02 access control"])
def set_user_status(
    user_id: uuid.UUID,
    body: schemas.UserStatusIn,
    p: Identity = Depends(require_capability("users.write")),
    db: Session = DB,
) -> Json:
    return c.set_user_status(db, p, user_id, body.status, body.reason)


@router.get("/app/role-permissions", tags=["F02 access control"])
def role_permission_rows(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.role_permission_rows(db, p)


@router.get("/app/permissions/{role_key}", tags=["F02 access control"])
def role_permissions(role_key: str, p: Principal = P, db: Session = DB) -> Json:
    return c.role_permissions(db, p, role_key)


@router.put("/app/permissions/{role_key}", tags=["F02 access control"])
def update_role_permissions(role_key: str, body: schemas.PermissionsIn, p: Principal = P, db: Session = DB) -> Json:
    if body.reset:
        out = c.reset_role_permissions(db, p, role_key)
    else:
        out = c.update_role_permissions(db, p, role_key, body.overrides)
    db.commit()
    return out


@router.get("/app/super-admin", tags=["F02 access control"])
def super_admin(p: Principal = P, db: Session = DB) -> Json:
    return c.super_admin_overview(db, p)


@router.post("/app/administrators", tags=["F02 access control"])
def grant_admin(
    body: schemas.AdminGrantIn, p: Principal = P, actor: Identity = Depends(get_principal), db: Session = DB
) -> Json:
    out = c.grant_admin(db, p, actor, body.email, body.role)
    db.commit()
    return out


@router.delete("/app/administrators/{user_id}", tags=["F02 access control"])
def revoke_admin(
    user_id: uuid.UUID,
    role: str = Query(max_length=20),
    p: Principal = P,
    actor: Identity = Depends(get_principal),
    db: Session = DB,
) -> Json:
    out = c.revoke_admin(db, p, actor, user_id, role)
    db.commit()
    return out
