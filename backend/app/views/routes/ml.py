"""Routes under /ml: model training, activation, predictions, insights and personal models."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app import middleware, worker
from app.controllers import (
    actions,
    queries,
)
from app.controllers.domains import (
    ml_insights,
    ml_models,
    role_dashboards,
)
from app.controllers.permissions import (
    Principal,
    advisor_level,
)
from app.database import get_db
from app.models.models import (
    Assessment,
    SupportTicket,
    User,
)
from app.security import get_principal, require
from app.utils import (
    NotFound,
    PermissionDenied,
)
from app.views import schemas
from app.views.serializers import (
    _mv,
    _personal_models_out,
)

# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
# ML routes: model registry and monitoring (admin), predictions with
# explanations (role-scoped), workload forecast, estimate analysis.
router = APIRouter(prefix="/ml", tags=["ml"])


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@router.get("/tickets/{ticket_id}/triage", response_model=schemas.TriageOut)
def ticket_triage(
    ticket_id: uuid.UUID, p: Principal = Depends(require("support.manage")), db: Session = Depends(get_db)
) -> schemas.TriageOut:
    t = db.get(SupportTicket, ticket_id)
    if t is None or t.institution_id != p.institution_id:
        raise NotFound()
    out = ml_models.predict_triage(db, t.subject, t.description, ticket_id=t.id)
    db.commit()
    return schemas.TriageOut(**out)


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@router.get("/models", response_model=list[schemas.ModelVersionOut])
def list_models(
    task: schemas.Task | None = None, p: Principal = Depends(require("ml.read")), db: Session = Depends(get_db)
) -> list[schemas.ModelVersionOut]:
    return [_mv(m) for m in queries.model_versions(db, task)]


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@router.get("/models/{version_id}", response_model=schemas.ModelVersionOut)
def get_model(
    version_id: uuid.UUID, p: Principal = Depends(require("ml.read")), db: Session = Depends(get_db)
) -> schemas.ModelVersionOut:
    return _mv(queries.get_version(db, version_id))


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@router.post("/models/train", response_model=schemas.TrainOut, status_code=202)
def train(
    body: schemas.TrainIn, p: Principal = Depends(require("ml.manage")), db: Session = Depends(get_db)
) -> schemas.TrainOut:
    actions.record_training_requested(db, p, f"ML training requested ({body.task}, synthetic data)", body.model_dump())
    db.commit()
    res = worker.train_model.delay(body.task, str(p.id), body.rows, body.seed, body.fast)
    if res.ready():  # eager mode (tests / single-process dev)
        return schemas.TrainOut(job_id=res.id, status="completed", version_id=uuid.UUID(res.get()))
    return schemas.TrainOut(job_id=res.id, status="queued")


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@router.post("/models/{version_id}/activate", response_model=schemas.ModelVersionOut)
def activate(
    version_id: uuid.UUID,
    body: schemas.ActivateIn,
    p: Principal = Depends(require("ml.manage")),
    db: Session = Depends(get_db),
) -> schemas.ModelVersionOut:
    mv = ml_models.activate(db, p, queries.get_version(db, version_id), body.acknowledge_synthetic)
    db.commit()
    return _mv(mv)


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@router.post("/models/{version_id}/retire", response_model=schemas.ModelVersionOut)
def retire(
    version_id: uuid.UUID, p: Principal = Depends(require("ml.manage")), db: Session = Depends(get_db)
) -> schemas.ModelVersionOut:
    mv = ml_models.retire(db, p, queries.get_version(db, version_id))
    db.commit()
    return _mv(mv)


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@router.get("/models/{version_id}/drift")
def model_drift(
    version_id: uuid.UUID, p: Principal = Depends(require("ml.read")), db: Session = Depends(get_db)
) -> dict[str, object]:
    return ml_models.drift_for(db, queries.get_version(db, version_id))


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@router.get("/monitoring", response_model=list[schemas.MonitoringRow])
def monitoring(
    p: Principal = Depends(require("ml.read")), db: Session = Depends(get_db)
) -> list[schemas.MonitoringRow]:
    return [schemas.MonitoringRow(**row) for row in ml_models.monitoring(db)]


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@router.get("/predictions", response_model=list[schemas.PredictionOut])
def predictions(
    task: schemas.Task | None = None,
    subject_id: uuid.UUID | None = None,
    limit: int = Query(100, ge=1, le=500),
    p: Principal = Depends(require("ml.read")),
    db: Session = Depends(get_db),
) -> list[schemas.PredictionOut]:
    return [
        schemas.PredictionOut.model_validate(r, from_attributes=True)
        for r in queries.history(db, task, subject_id, limit)
    ]


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@router.get("/students/{student_id}/risk", response_model=schemas.RiskOut)
def get_student_risk(
    student_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.RiskOut:
    out = ml_models.student_risk_assessment(db, p, student_id)
    db.commit()
    return schemas.RiskOut(**out)


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@router.post("/assessments/{assessment_id}/effort-prediction", response_model=schemas.EffortOut)
def effort_prediction(
    assessment_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.EffortOut:
    a = db.get(Assessment, assessment_id)
    if a is None or a.institution_id != p.institution_id:
        raise NotFound()
    out = ml_models.predict_effort(db, p, a)
    db.commit()
    return schemas.EffortOut(**out)


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@router.get("/me/forecast", response_model=schemas.ForecastOut)
def my_forecast(
    weeks: int = Query(4, ge=1, le=8), p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.ForecastOut:
    if not p.has_self("self.read"):
        raise PermissionDenied()
    out = schemas.ForecastOut(**ml_models.forecast_student(db, p.user, weeks))
    db.commit()  # prediction history
    return out


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@router.get("/students/{student_id}/forecast", response_model=schemas.ForecastOut)
def student_forecast(
    student_id: uuid.UUID,
    weeks: int = Query(4, ge=1, le=8),
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.ForecastOut:
    u = db.get(User, student_id)
    if u is None or u.institution_id != p.institution_id:
        raise NotFound()
    if not (p.has("ml.read") or advisor_level(db, p, student_id) == "detail"):
        raise NotFound()
    out = schemas.ForecastOut(**ml_models.forecast_student(db, u, weeks))
    db.commit()
    return out


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@router.get("/estimation-analysis", response_model=schemas.EstimationOut)
def estimation_analysis(
    term_id: uuid.UUID | None = None,
    course_id: uuid.UUID | None = None,
    department_id: uuid.UUID | None = None,
    p: Principal = Depends(require("analytics.read")),
    db: Session = Depends(get_db),
) -> schemas.EstimationOut:
    return schemas.EstimationOut(**ml_models.estimation_analysis_in_scope(db, p, term_id, course_id, department_id))


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@router.get("/insights", response_model=list[str])
def my_insight_roles(p: Principal = Depends(get_principal)) -> list[str]:
    """Roles the caller holds, each of which has an ML insight card."""
    return role_dashboards.available(p)


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@router.get("/insights/{role}", response_model=schemas.InsightOut)
def insight(role: str, p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> schemas.InsightOut:
    out = ml_insights.insights(db, p, role)
    db.commit()  # personal models may have been (re)fitted
    return schemas.InsightOut(**out)


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@router.get("/personal/me", response_model=list[schemas.PersonalModelOut])
def my_personal_models(
    p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> list[schemas.PersonalModelOut]:
    return _personal_models_out(db, p, refresh=False)


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@router.post("/personal/me/retrain", response_model=list[schemas.PersonalModelOut])
def retrain_my_personal_models(
    p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> list[schemas.PersonalModelOut]:
    middleware.enforce("personal-retrain", str(p.id), 5, 3600)
    return _personal_models_out(db, p, refresh=True)
