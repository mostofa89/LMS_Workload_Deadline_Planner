"""Routes under /dashboards: role dashboards."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.encoders import jsonable_encoder
from sqlalchemy.orm import Session

from app.controllers.domains import (
    role_dashboards,
)
from app.controllers.permissions import (
    Principal,
)
from app.database import get_db
from app.security import get_principal
from app.utils import (
    NotFound,
    utcnow,
)
from app.views import schemas
from app.views.serializers import (
    PRIORITY,
)

# Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
# Role dashboard routes. Each payload is computed live from the database.
router = APIRouter(prefix="/dashboards", tags=["dashboards"])


# Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
@router.get("", response_model=schemas.AvailableOut)
def available(p: Principal = Depends(get_principal)) -> schemas.AvailableOut:
    roles = role_dashboards.available(p)
    default = next((r for r in PRIORITY if r in roles), None)
    return schemas.AvailableOut(roles=roles, default=default)  # type: ignore[arg-type]


# Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
@router.get("/{role}", response_model=schemas.DashboardOut)
def dashboards_dashboard(
    role: schemas.DashboardKey, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.DashboardOut:
    if role not in role_dashboards.available(p):
        raise NotFound()
    data = role_dashboards.BUILDERS[role](db, p)
    db.commit()  # some panels record audited reads
    return schemas.DashboardOut(role=role, generated_at=utcnow().isoformat(), data=jsonable_encoder(data))
