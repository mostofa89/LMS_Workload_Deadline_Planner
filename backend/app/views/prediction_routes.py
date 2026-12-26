"""Prediction models, the prediction card of each role, and questions about it (feature 32)"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.controllers import ml_models as trained_models
from app.controllers import model_chat, predictions
from app.controllers.course_access import Principal
from app.database import get_db
from app.views import prediction_schemas as schemas
from app.views.academic_routes import AcademicRoute
from app.views.course_routes import course_caller

router = APIRouter(route_class=AcademicRoute)
Json = dict[str, Any]
P = Depends(course_caller)
DB = Depends(get_db)


@router.get("/app/ml/models", tags=["F32 machine learning"])
def ml_models(p: Principal = P, db: Session = DB) -> list[Json]:
    return trained_models.ml_models(db, p)


@router.post("/app/ml/retrain", tags=["F32 machine learning"])
def retrain_models(p: Principal = P, db: Session = DB) -> Json:
    out = trained_models.request_retraining(db, p)
    db.commit()
    return out


@router.get("/app/ml/{role}", tags=["F32 machine learning"])
def role_predictions(role: str, p: Principal = P, db: Session = DB) -> Json:
    return predictions.role_predictions(db, p, role)


@router.get("/app/ml/{role}/chat", tags=["F32 machine learning"])
def model_chat_info(role: str, p: Principal = P, db: Session = DB) -> Json:
    return model_chat.model_chat_info(db, p, role)


@router.post("/app/ml/{role}/chat", tags=["F32 machine learning"])
def ask_model(role: str, body: schemas.ChatIn, p: Principal = P, db: Session = DB) -> Json:
    return model_chat.ask_model(db, p, role, [m.model_dump() for m in body.messages])
