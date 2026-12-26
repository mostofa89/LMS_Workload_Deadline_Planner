"""HTTP endpoints for F11 (Personal Workload Dashboard)."""

from __future__ import annotations

import uuid
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.controllers import dashboard
from app.database import get_db
from app.views.dashboard_schemas import PersonalDashboardOut
from app.views.helpers import get_principal
from app.views.schemas import Principal

dashboard_router = APIRouter(prefix="/dashboard", tags=["F11 dashboard"])


@dashboard_router.get("/me", response_model=PersonalDashboardOut)
def get_my_dashboard(
    student_id: uuid.UUID | None = Query(default=None),
    db: Session = Depends(get_db),
    p: Principal = Depends(get_principal),
):
    return dashboard.get_personal_dashboard(db, student_id, p)
