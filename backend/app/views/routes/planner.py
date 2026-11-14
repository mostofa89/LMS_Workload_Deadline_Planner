"""Routes for the study planner, study blocks, deadline swaps and time tracking."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.controllers import (
    actions,
    queries,
)
from app.controllers.domains import (
    planner,
)
from app.controllers.permissions import (
    Principal,
)
from app.database import get_db
from app.security import get_principal
from app.views import schemas
from app.views.dependencies import (
    _student_self,
)
from app.views.serializers import (
    _block_out,
    _te,
)

# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
# Planner routes: study plan (generate, accept, move, delete) and time tracking.
router = APIRouter(tags=["planner"])


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
@router.get("/study-plan", response_model=list[schemas.StudyBlockOut])
def study_plan(
    start: datetime | None = None,
    end: datetime | None = None,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[schemas.StudyBlockOut]:
    return [_block_out(db, b) for b in queries.study_blocks_between(db, p, start, end)]


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
@router.get("/study-plans", response_model=list[schemas.StudyPlanOut])
def study_plans(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[schemas.StudyPlanOut]:
    _student_self(p)
    return [schemas.StudyPlanOut.model_validate(x, from_attributes=True) for x in queries.plan_history(db, p.id)]


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
@router.post("/study-plan/regenerate", response_model=schemas.RegenerateOut)
def regenerate(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> schemas.RegenerateOut:
    _student_self(p)
    out = planner.regenerate(db, p.user)
    db.commit()
    return schemas.RegenerateOut(**out)


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
@router.post("/study-blocks/{block_id}/accept", response_model=schemas.StudyBlockOut)
def planner_accept(
    block_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.StudyBlockOut:
    b = planner.accept_block(db, p, block_id)
    db.commit()
    return _block_out(db, b)


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
@router.patch("/study-blocks/{block_id}", response_model=schemas.StudyBlockOut)
def move(
    block_id: uuid.UUID, body: schemas.MoveBlockIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.StudyBlockOut:
    b = planner.move_block(db, p, block_id, body.start_at, body.end_at)
    db.commit()
    return _block_out(db, b)


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
@router.delete("/study-blocks/{block_id}", status_code=204)
def delete_block(block_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> Response:
    planner.delete_block(db, p, block_id)
    db.commit()
    return Response(status_code=204)


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
@router.get("/time-entries/active", response_model=schemas.TimeEntryOut | None)
def active(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> schemas.TimeEntryOut | None:
    e = queries.active_timer(db, p.id)
    return _te(e) if e else None


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
@router.post("/time-entries/timer", response_model=schemas.TimeEntryOut, status_code=201)
def start(
    body: schemas.TimerStartIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.TimeEntryOut:
    p.require("timelog.manage")
    e = planner.start_timer(db, p, body.assessment_id, body.note)
    db.commit()
    return _te(e)


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
@router.post("/time-entries/{entry_id}/{action}", response_model=schemas.TimeEntryOut)
def timer_action(
    entry_id: uuid.UUID,
    action: Literal["pause", "resume", "stop"],
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.TimeEntryOut:
    fn = {"pause": planner.pause_timer, "resume": planner.resume_timer, "stop": planner.stop_timer}[action]
    e = fn(db, p, entry_id)
    db.commit()
    return _te(e)


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
@router.post("/time-entries", response_model=schemas.TimeEntryOut, status_code=201)
def manual(
    body: schemas.ManualEntryIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.TimeEntryOut:
    p.require("timelog.manage")
    e = planner.manual_entry(db, p, body.assessment_id, body.started_at, body.ended_at, body.note)
    db.commit()
    return _te(e)


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
@router.get("/time-entries", response_model=list[schemas.TimeEntryOut])
def entries(
    days: int = Query(14, ge=1, le=120), p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> list[schemas.TimeEntryOut]:
    return [_te(e) for e in queries.recent_time_entries(db, p, days)]


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
@router.delete("/time-entries/{entry_id}", status_code=204)
def delete_entry(entry_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> Response:
    actions.delete_time_entry(db, p, entry_id)
    db.commit()
    return Response(status_code=204)


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
@router.get("/time-entries/summary", response_model=schemas.TimeSummary)
def summary(
    week_of: date | None = None, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.TimeSummary:
    return schemas.TimeSummary(**planner.weekly_time_summary(db, p.user, week_of))
