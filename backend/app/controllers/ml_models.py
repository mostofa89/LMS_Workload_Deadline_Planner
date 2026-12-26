"""The prediction models: which version is active, scoring with it, training and activating (feature 32)."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.controllers import ml
from app.controllers.course_access import Principal
from app.controllers.course_queries import audit
from app.controllers.formatting import iso
from app.database import utcnow
from app.models import JobRun, ModelVersion

log = logging.getLogger("app.ml")

MODEL_TITLES = {
    "deadline_miss": "Deadline-miss risk",
    "grading": "Grading-time estimator",
    "clash_day": "Clash-day forecaster",
    "course_performance": "Course performance forecaster",
    "risk": "Student success model",
    "week_pressure": "Workload stress index",
    "exam_slot": "Exam-slot conflict risk",
    "ticket_load": "Support-load forecaster",
    "resolution_time": "Ticket resolution-time estimator",
    "triage": "Ticket triage",
}
TRIAGE_RULES: dict[str, tuple[str, ...]] = {
    "account": ("password", "sign in", "login", "two-step", "authenticator", "email"),
    "access": ("can't see", "missing", "enrol", "permission", "access", "roster"),
    "extension_dispute": ("extension", "appeal", "rejected", "unfair"),
    "deadline": ("deadline", "due", "clash", "exam", "overlap", "reschedul"),
    "technical": ("error", "upload", "crash", "slow", "page", "browser", "file"),
}
URGENT_WORDS = ("urgent", "tonight", "in an hour", "tomorrow", "locked out", "can't submit", "right now")
PREDICT_ERRORS = (ValueError, KeyError, TypeError, AttributeError, IndexError)


def active_model(db: Session, task: str) -> tuple[ModelVersion, dict[str, Any]] | None:
    """The active version of `task` and its integrity-checked artifact, or None (rule fallback)."""
    version = db.scalar(
        select(ModelVersion)
        .where(ModelVersion.task == task, ModelVersion.status == "active")
        .order_by(ModelVersion.version.desc())
    )
    if version is None:
        return None
    try:
        return version, ml.load(version.artifact_path, version.artifact_sha256)
    except (OSError, ml.ArtifactIntegrityError) as exc:
        log.warning(
            "ml_artifact_unavailable",
            extra={"task": task, "version": version.version, "error_type": type(exc).__name__},
        )
        return None


def model_scores(
    db: Session, task: str, rows: list[dict[str, Any]], rule: Callable[[dict[str, Any]], float]
) -> list[float]:
    """Scores from the active model (P(positive) for classifiers, predictions for regressors); the rule otherwise."""
    if not rows:
        return []
    loaded = active_model(db, task)
    if loaded is not None:
        artifact = loaded[1]
        frame = pd.DataFrame([{c: r.get(c, np.nan) for c in artifact["features"]} for r in rows])
        for column in artifact["numeric"]:
            frame[column] = pd.to_numeric(frame[column], errors="coerce").astype(float)
        try:
            estimator = artifact["estimator"]
            values = (
                estimator.predict_proba(frame)[:, 1]
                if hasattr(estimator, "predict_proba")
                else np.clip(estimator.predict(frame), 0, None)
            )
            return [float(v) for v in values]
        except PREDICT_ERRORS as exc:
            log.warning("ml_predict_failed", extra={"task": task, "error_type": type(exc).__name__})
    return [float(rule(r)) for r in rows]


def triage_suggestion(db: Session, subject: str, description: str) -> dict[str, Any]:
    """Suggested category and priority for a ticket (staff decide; nothing changes automatically)."""
    text = f"{subject} {description}".strip()
    loaded = active_model(db, "triage")
    if loaded is not None:
        try:
            frame = pd.DataFrame([{"text": text[:2000], "length": float(len(text))}])
            out: dict[str, Any] = {"method": "ml"}
            for name in ("category", "priority"):
                estimator = loaded[1]["estimator"][name]
                proba = estimator.predict_proba(frame)[0]
                out[name] = str(estimator.classes_[int(np.argmax(proba))])
            return out
        except PREDICT_ERRORS:
            log.warning("ml_predict_failed", extra={"task": "triage"})
    low = text.lower()
    scores = {category: sum(w in low for w in words) for category, words in TRIAGE_RULES.items()}
    category = max(scores, key=lambda c: scores[c]) if max(scores.values()) else "other"
    return {
        "category": category,
        "priority": "urgent" if any(w in low for w in URGENT_WORDS) else "normal",
        "method": "rule_fallback",
    }


def provenance(db: Session, task: str) -> dict[str, Any]:
    version = db.scalar(
        select(ModelVersion)
        .where(ModelVersion.task == task, ModelVersion.status == "active")
        .order_by(ModelVersion.version.desc())
    )
    if version is None:
        return {
            "name": MODEL_TITLES[task] + " (rule fallback)",
            "task": task,
            "algorithm": "rules",
            "features": [],
            "metrics": {},
            "trainedAt": None,
            "version": None,
            "dataLabel": None,
            "method": "rule_fallback",
        }
    numbers = {
        k: v for k, v in (version.metrics or {}).items() if isinstance(v, int | float) and not isinstance(v, bool)
    }
    return {
        "name": MODEL_TITLES[task],
        "task": task,
        "algorithm": version.algorithm,
        "features": list(version.feature_names or []),
        "metrics": numbers,
        "trainedAt": iso(version.activated_at or version.created_at),
        "version": version.version,
        "dataLabel": version.data_label,
        "method": "ml",
    }


def ml_models(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Every model: what it predicts, its active version (if any) and the latest candidate's gate results."""
    p.require("ml.read")
    latest = {v.task: v for v in db.scalars(select(ModelVersion).order_by(ModelVersion.task, ModelVersion.version))}
    out = []
    for task in ml.TRAINERS:
        model, newest, role = provenance(db, task), latest.get(task), ml.ROLE_TASKS[task]
        out.append(
            {
                "role": role,
                "model": MODEL_TITLES[task],
                "task": task,
                "algorithm": model["algorithm"],
                "features": model["features"],
                "metrics": model["metrics"],
                "trainedAt": model["trainedAt"],
                "status": "active" if model["method"] == "ml" else "no active model",
                "activeVersion": model["version"],
                "latestVersion": newest.version if newest else None,
                "latestStatus": newest.status if newest else None,
                "gateFailures": list((newest.metrics or {}).get("gate_failures", [])) if newest else [],
                "dataLabel": model["dataLabel"],
                "endpoint": f"/api/v1/app/ml/{role}",
            }
        )
    return out


def request_retraining(db: Session, p: Principal) -> dict[str, Any]:
    """Queue a training run for every model (the worker trains; results arrive as candidate versions)."""
    p.require("ml.manage")
    now = utcnow()
    jobs = []
    for task in ml.TRAINERS:
        run = JobRun(
            job_name="train_model",
            run_key=f"{task}:{now:%Y%m%dT%H%M%S%f}",
            status="queued",
            started_at=now,
            detail={"task": task, "actor_id": str(p.id)},
        )
        db.add(run)
        db.flush()
        jobs.append({"task": task, "jobId": str(run.id), "status": "queued"})
    audit(db, p, "ml.training_requested", "config", "Model retraining requested", meta={"tasks": list(ml.TRAINERS)})
    return {"ok": True, "requestedAt": iso(now), "jobs": jobs}


def activate_models(db: Session, tasks: list[str] | None = None, actor_id: uuid.UUID | None = None) -> dict[str, int]:
    """Operator command (python -m scripts.activate_models): activate the newest candidate of each task that
    passed its gates and whose artifact still verifies. The previous active version is retired. Tasks without
    such a candidate are left alone, so their cards keep the rule fallback. Returns {task: activated version}."""
    out: dict[str, int] = {}
    for task in tasks or list(ml.TRAINERS):
        candidate = db.scalar(
            select(ModelVersion)
            .where(ModelVersion.task == task, ModelVersion.status == "candidate")
            .order_by(ModelVersion.version.desc())
            .limit(1)
        )
        if candidate is None or not (candidate.metrics or {}).get("gate_passed"):
            continue
        try:
            ml.load(candidate.artifact_path, candidate.artifact_sha256)
        except (ml.ArtifactIntegrityError, OSError):  # a missing or tampered artifact is never activated
            continue
        db.execute(
            update(ModelVersion)
            .where(ModelVersion.task == task, ModelVersion.status == "active")
            .values(status="retired")
        )
        db.flush()
        candidate.status, candidate.activated_at, candidate.activated_by = "active", utcnow(), actor_id
        out[task] = candidate.version
    db.flush()
    return out


def train_model(
    db: Session, task: str, actor_id: uuid.UUID | None, rows: int = 3000, seed: int = 7, fast: bool = False
) -> ModelVersion:
    """Train a candidate version on synthetic data (worker job). Activation is a separate, gated decision."""
    result = ml.TRAINERS[task](ml.SYNTHETIC_FRAMES[task](rows, seed), seed=seed, fast=fast)
    if task == "triage":
        importances: dict[str, float] = {}
        result.metrics["top_terms"] = {k: ml.top_terms(est) for k, est in result.estimator.items()}
    else:
        importances = ml.global_importance(result.estimator, result.X_test, result.y_test, ml.SCORING[task], seed)
    version = (db.scalar(select(func.max(ModelVersion.version)).where(ModelVersion.task == task)) or 0) + 1
    artifact = {
        "task": task,
        "estimator": result.estimator,
        "features": result.feature_names,
        "numeric": result.numeric,
        "categorical": result.categorical,
        "baseline_values": ml.baselines(result.X_train, result.numeric, result.categorical),
    }
    path, digest = ml.save(task, version, artifact)
    failures = ml.gate_failures(task, result.metrics)
    model = ModelVersion(
        task=task,
        version=version,
        algorithm=result.algorithm,
        params=result.params,
        metrics={**result.metrics, "gate_failures": failures, "gate_passed": not failures},
        cv=result.cv,
        feature_names=result.feature_names,
        importances=importances,
        baseline=ml.baseline(result.X_train, result.numeric),
        training_rows=result.train_rows,
        test_rows=result.test_rows,
        data_label=ml.DATA_LABEL,
        artifact_path=path,
        artifact_sha256=digest,
        status="candidate",
        trained_by=actor_id,
        notes=f"seed={seed} rows={rows} fast={fast}",
    )
    db.add(model)
    db.flush()
    return model
