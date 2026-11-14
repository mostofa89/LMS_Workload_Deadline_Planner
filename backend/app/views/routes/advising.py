"""Routes under /advising: advisees and interventions."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.controllers import (
    permissions,
    queries,
)
from app.controllers.domains import (
    advising,
    role_dashboards,
)
from app.controllers.permissions import (
    Principal,
)
from app.database import get_db
from app.security import require
from app.views import schemas

# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
# Feature F22 / FR-22 — At-Risk Student Early Warning (Owner: Member 4)
# Advising routes: assigned-student detail view and intervention history.
router = APIRouter(prefix="/advising", tags=["advising"])


# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
@router.get("/students/{student_id}", response_model=schemas.StudentDetail)
def student_detail(
    student_id: uuid.UUID, p: Principal = Depends(require("student.read_assigned")), db: Session = Depends(get_db)
) -> schemas.StudentDetail:
    out = schemas.StudentDetail(**advising.student_detail(db, p, student_id))
    db.commit()  # audit of the read
    return out


# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
@router.get("/students/{student_id}/interventions", response_model=list[schemas.InterventionOut])
def list_interventions(
    student_id: uuid.UUID, p: Principal = Depends(require("student.read_assigned")), db: Session = Depends(get_db)
) -> list[schemas.InterventionOut]:
    permissions.require_assigned(db, p, student_id)
    return [
        schemas.InterventionOut(**advising.intervention_out(db, iv)) for iv in queries.interventions_for(db, student_id)
    ]


# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
@router.post("/students/{student_id}/interventions", response_model=schemas.InterventionOut, status_code=201)
def create_intervention(
    student_id: uuid.UUID,
    body: schemas.InterventionIn,
    p: Principal = Depends(require("intervention.manage")),
    db: Session = Depends(get_db),
) -> schemas.InterventionOut:
    iv = advising.create_intervention(db, p, student_id, body)
    db.commit()
    return schemas.InterventionOut(**advising.intervention_out(db, iv))


# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
@router.patch("/interventions/{intervention_id}", response_model=schemas.InterventionOut)
def update_intervention(
    intervention_id: uuid.UUID,
    body: schemas.InterventionPatch,
    p: Principal = Depends(require("intervention.manage")),
    db: Session = Depends(get_db),
) -> schemas.InterventionOut:
    iv = advising.update_intervention(db, p, intervention_id, body)
    db.commit()
    return schemas.InterventionOut(**advising.intervention_out(db, iv))


# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
@router.get("/interventions", response_model=list[schemas.InterventionOut])
def recent_interventions(
    p: Principal = Depends(require("student.read_assigned")), db: Session = Depends(get_db)
) -> list[schemas.InterventionOut]:
    return [schemas.InterventionOut(**advising.intervention_out(db, iv)) for iv in role_dashboards.my_recent(db, p)]
