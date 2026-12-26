"""Institution settings, the audit log and the numbers for administrators (feature 25)"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.controllers import settings as c
from app.controllers.course_access import Principal
from app.database import get_db
from app.views import settings_schemas as schemas
from app.views.academic_routes import AcademicRoute
from app.views.course_routes import course_caller

router = APIRouter(route_class=AcademicRoute)
Json = dict[str, Any]
P = Depends(course_caller)
DB = Depends(get_db)


@router.get("/admin/settings", response_model=list[schemas.SettingOut], tags=["F25 audit and configuration"])
def settings(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.settings_rows(db, p)


@router.put("/admin/settings/{key}", response_model=schemas.SettingOut, tags=["F25 audit and configuration"])
def update_setting(key: str, body: schemas.SettingIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.update_setting(db, p, key, body.value)
    db.commit()
    return out


@router.delete("/admin/settings/{key}", response_model=schemas.SettingOut, tags=["F25 audit and configuration"])
def reset_setting(key: str, p: Principal = P, db: Session = DB) -> Json:
    out = c.reset_setting(db, p, key)
    db.commit()
    return out


@router.get("/app/system-thresholds", tags=["F25 audit and configuration"])
def system_thresholds(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.system_thresholds(db, p)


@router.post("/app/system-thresholds/{threshold_id}", tags=["F25 audit and configuration"])
def update_threshold(threshold_id: str, body: schemas.ThresholdIn, p: Principal = P, db: Session = DB) -> Json:
    out = c.update_threshold(db, p, threshold_id, body.value)
    db.commit()
    return out
