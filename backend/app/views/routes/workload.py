"""Routes for workload dashboards, weekly summaries and heatmaps."""

from __future__ import annotations

import uuid
from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.controllers import (
    queries,
)
from app.controllers.domains import (
    balancing,
    workload,
)
from app.controllers.permissions import (
    Principal,
    can_on_section,
    section_ctx,
)
from app.database import get_db
from app.models.models import (
    Assessment,
    DeadlineChangeRequest,
)
from app.security import get_principal
from app.utils import (
    NotFound,
    PermissionDenied,
)
from app.views import schemas
from app.views.dependencies import (
    _student_self,
)
from app.views.serializers import (
    _heatmap_out,
    _swap_out,
)

# Feature F10 / FR-10 — Task Effort Estimation (Owner: Member 3)
# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
# Feature F13 / FR-13 — Deadline Clash and Overload Detection (Owner: Member 3)
# Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)
# Controllers: student workload, heatmaps (own / student / cohort / department),
# deadline swaps, guardian read-only summary.
router = APIRouter(tags=["workload"])


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
@router.get("/workload/sections/{section_id}/heatmap", response_model=schemas.CohortHeatmap)
def section_heatmap(
    section_id: uuid.UUID,
    weeks: int = Query(6, ge=1, le=16),
    start: date | None = None,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.CohortHeatmap:
    ctx = section_ctx(db, section_id)
    if ctx.institution_id != p.institution_id or not can_on_section(p, "workload.read", ctx):
        raise PermissionDenied()
    return _heatmap_out(db, p, [section_id], weeks, start)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
@router.get("/workload/departments/{department_id}/heatmap", response_model=schemas.CohortHeatmap)
def department_heatmap(
    department_id: uuid.UUID,
    weeks: int = Query(6, ge=1, le=16),
    start: date | None = None,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.CohortHeatmap:
    ids = queries.department_heatmap_sections(db, p, department_id)
    return _heatmap_out(db, p, ids, weeks, start)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
@router.get("/workload/cohorts/{cohort_id}/heatmap", response_model=schemas.CohortHeatmap)
def cohort_heatmap(
    cohort_id: uuid.UUID,
    weeks: int = Query(6, ge=1, le=16),
    start: date | None = None,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.CohortHeatmap:
    ids = queries.cohort_heatmap_sections(db, p, cohort_id)
    return _heatmap_out(db, p, ids, weeks, start)


# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
@router.get("/workload/dashboard", response_model=schemas.Dashboard)
def workload_dashboard(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> schemas.Dashboard:
    _student_self(p)
    return schemas.Dashboard(**workload.dashboard(db, p.user))


# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
@router.get("/workload/week", response_model=schemas.WeekSummary)
def week(
    week_of: date | None = None, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.WeekSummary:
    _student_self(p)
    return schemas.WeekSummary(**workload.week_summary(db, p.user, week_of))


# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
@router.get("/guardian/students", response_model=list[schemas.GuardianSummary])
def guardian_students(
    p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> list[schemas.GuardianSummary]:
    return [guardian_student(sid, p, db) for sid in queries.linked_student_ids(db, p)]


# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
@router.get("/guardian/students/{student_id}", response_model=schemas.GuardianSummary)
def guardian_student(
    student_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.GuardianSummary:
    out = workload.guardian_view(db, p, student_id)
    db.commit()
    return schemas.GuardianSummary(**out)


# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
@router.get("/workload/heatmap", response_model=schemas.Heatmap)
def heatmap(
    weeks: int = Query(6, ge=1, le=16),
    start: date | None = None,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.Heatmap:
    _student_self(p)
    return schemas.Heatmap(**workload.heatmap(db, p.user, weeks, start))


# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
@router.get("/workload/students/{student_id}/heatmap", response_model=schemas.Heatmap)
def student_heatmap(
    student_id: uuid.UUID,
    weeks: int = Query(6, ge=1, le=16),
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.Heatmap:
    out = workload.student_workload_heatmap(db, p, student_id, weeks)
    db.commit()
    return schemas.Heatmap(**out)


# Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)
@router.post("/deadline-swaps", response_model=schemas.SwapOut, status_code=201)
def request_swap(
    body: schemas.SwapIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.SwapOut:
    a = db.get(Assessment, body.assessment_id)
    if a is None or a.institution_id != p.institution_id:
        raise NotFound()
    r = balancing.request_swap(db, p, a, body.proposed_due_at, body.reason)
    db.commit()
    return _swap_out(r)


# Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)
@router.get("/deadline-swaps", response_model=list[schemas.SwapOut])
def swaps(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[schemas.SwapOut]:
    return [_swap_out(r) for r in queries.visible_swaps(db, p)]


# Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)
@router.post("/deadline-swaps/{rid}/decision", response_model=schemas.SwapOut)
def decide_swap(
    rid: uuid.UUID, body: schemas.SwapDecisionIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.SwapOut:
    r = db.get(DeadlineChangeRequest, rid)
    if r is None:
        raise NotFound()
    balancing.decide_swap(db, p, r, body.accept, body.comment)
    db.commit()
    return _swap_out(r)
