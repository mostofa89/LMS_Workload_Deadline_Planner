"""Machine-learning model lifecycle: training, activation, risk, effort and triage predictions, personal
models and monitoring."""

# ML business logic: training runs, the validation/activation gate,
# predictions with rule-based fallback, prediction history, risk scores,
# effort-estimation analysis and drift monitoring.
#
# Safety rules enforced here
# - A version serves predictions only after a human activates it, and only if
#   it passed the metric gate on its held-out split. Versions trained on
#   synthetic data additionally need an explicit acknowledgement.
# - If no active version exists, or loading/predicting fails, the documented
#   rule-based method answers instead and the response says so (`method`).
# - Outputs are advisory. Nothing here changes grades, deadlines, estimates or
#   eligibility; instructors apply an effort suggestion explicitly.

from __future__ import annotations

import logging
import statistics
import uuid
from collections import defaultdict
from datetime import timedelta
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.controllers import ml as ml_mod
from app.controllers.constants import (
    DISCLAIMER,
    HIGH_PRESSURE_PROB,
    PERSONAL_FOR_ROLE,
    PERSONAL_MAX_AGE,
    PERSONAL_MIN_N,
    PERSONAL_TAU,
    PREDICT_ERRORS,
    RECORD_DEDUP,
    RULE_DISCLAIMER,
    RULE_TO_LEVEL,
    TRIAGE_RULES,
    UI_TASK_TITLES,
    URGENT_RULES,
)
from app.controllers.controllers import get_setting, record
from app.controllers.domains.analytics import student_risk
from app.controllers.domains.workload import week_summary
from app.controllers.formatting import (
    _iso,
    _level,
    _log_ratio,
)
from app.controllers.ml import LABELS, SCORING, SYNTHETIC_FRAMES
from app.controllers.permissions import (
    Principal,
    advisor_level,
    can_on_section,
    can_view_student_risk,
    section_ctx,
    section_ids_stmt,
)
from app.controllers.queries import (
    active_version,
    join_section_course,
)
from app.controllers.workload_math import week_start
from app.models.models import (
    Assessment,
    Course,
    EffortLog,
    InstructorAssignment,
    MLPrediction,
    ModelVersion,
    PersonalModel,
    Role,
    Section,
    StudentRiskScore,
    User,
    UserRole,
    WorkloadEstimate,
)
from app.utils import (
    AppError,
    Conflict,
    NotFound,
    PermissionDenied,
    ValidationFailed,
    utcnow,
    zone,
)

log = logging.getLogger(__name__)


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
def train(
    db: Session, task: str, *, actor_id: uuid.UUID | None = None, rows: int = 3000, seed: int = 7, fast: bool = False
) -> ModelVersion:
    if task not in ml_mod.TRAINERS:
        raise ValidationFailed("Unknown ML task.", code="UNKNOWN_TASK")
    df = SYNTHETIC_FRAMES[task](rows, seed)
    res = ml_mod.TRAINERS[task](df, seed=seed, fast=fast)
    if task == "forecast":
        reg = res.estimator["regressor"]
        imp = ml_mod.global_importance(reg, res.X_test, res.y_test, "neg_mean_absolute_error", seed)
    elif task == "triage":
        imp = {}  # text model: explained by the words that drive each class (stored in metrics)
        res.metrics["top_terms"] = {k: ml_mod.top_terms(est) for k, est in res.estimator.items()}
    else:
        imp = ml_mod.global_importance(res.estimator, res.X_test, res.y_test, SCORING[task], seed)
    base = ml_mod.baselines(res.X_train, res.numeric, res.categorical)
    version = (db.scalar(select(func.max(ModelVersion.version)).where(ModelVersion.task == task)) or 0) + 1
    artifact = {
        "task": task,
        "estimator": res.estimator,
        "features": res.feature_names,
        "numeric": res.numeric,
        "categorical": res.categorical,
        "baseline_values": base,
    }
    rel, sha = ml_mod.save(task, version, artifact)
    failures = ml_mod.gate_failures(task, res.metrics)
    mv = ModelVersion(
        task=task,
        version=version,
        algorithm=res.algorithm,
        params=res.params,
        metrics={**res.metrics, "gate_failures": failures, "gate_passed": not failures},
        cv=res.cv,
        feature_names=res.feature_names,
        importances=imp,
        baseline=ml_mod.baseline(res.X_train, res.numeric),
        training_rows=res.train_rows,
        test_rows=res.test_rows,
        data_label=ml_mod.DATA_LABEL,
        artifact_path=rel,
        artifact_sha256=sha,
        status="candidate",
        trained_by=actor_id,
        notes=f"seed={seed} rows={rows} fast={fast}",
    )
    db.add(mv)
    db.flush()
    return mv


def activate(db: Session, p: Principal, mv: ModelVersion, acknowledge_synthetic: bool) -> ModelVersion:
    p.require("ml.manage")
    if mv.status == "active":
        raise Conflict("This version is already active.")
    if mv.status == "retired":
        raise Conflict("Retired versions can't be reactivated. Train a new version.", code="RETIRED")
    failures = mv.metrics.get("gate_failures") or ml_mod.gate_failures(mv.task, mv.metrics)
    if failures:
        raise AppError(
            "This version did not pass validation and can't be activated.",
            code="VALIDATION_GATE_FAILED",
            status_code=409,
            details={"failures": failures},
        )
    if mv.data_label == "synthetic" and not acknowledge_synthetic:
        raise AppError(
            "This version was trained on synthetic data. Confirm you understand its metrics don't reflect real "
            "students before activating it.",
            code="SYNTHETIC_ACK_REQUIRED",
            status_code=409,
        )
    ml_mod.load(mv.artifact_path, mv.artifact_sha256)  # integrity check before serving
    for old in db.scalars(
        select(ModelVersion).where(ModelVersion.task == mv.task, ModelVersion.status == "active").with_for_update()
    ):
        old.status = "retired"
    db.flush()
    mv.status, mv.activated_by, mv.activated_at = "active", p.id, utcnow()
    db.flush()
    record(
        db,
        "config.ml_model_activated",
        category="config",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="model_version",
        target_id=mv.id,
        ip=p.ip,
        summary=f"ML model {mv.task} v{mv.version} activated",
        meta={"algorithm": mv.algorithm, "data_label": mv.data_label},
    )
    return mv


def retire(db: Session, p: Principal, mv: ModelVersion) -> ModelVersion:
    p.require("ml.manage")
    if mv.status == "retired":
        raise Conflict("This version is already retired.")
    mv.status = "retired"
    record(
        db,
        "config.ml_model_retired",
        category="config",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="model_version",
        target_id=mv.id,
        ip=p.ip,
        summary=f"ML model {mv.task} v{mv.version} retired (rule-based fallback until another is active)",
    )
    return mv


def _load_active(db: Session, task: str) -> tuple[ModelVersion, dict[str, Any]] | None:
    mv = active_version(db, task)
    if mv is None:
        return None
    try:
        return mv, ml_mod.load(mv.artifact_path, mv.artifact_sha256)
    except (OSError, ml_mod.ArtifactIntegrityError) as exc:
        log.warning("ml_artifact_unavailable task=%s version=%s error=%s", task, mv.version, type(exc).__name__)
        return None


def _frame(art: dict[str, Any], feats: dict[str, Any]) -> pd.DataFrame:
    row = {c: feats.get(c, np.nan) for c in art["features"]}
    df = pd.DataFrame([row])
    for c in art["numeric"]:
        df[c] = pd.to_numeric(df[c], errors="coerce").astype(float)
    return df


def _record(
    db: Session,
    task: str,
    mv: ModelVersion | None,
    subject_type: str,
    subject_id: uuid.UUID,
    feats: dict[str, Any],
    output: dict[str, Any],
    explanation: list[dict[str, Any]],
    requested_by: uuid.UUID | None,
) -> MLPrediction:
    pr = MLPrediction(
        task=task,
        model_version_id=mv.id if mv else None,
        method="ml" if mv else "rule_fallback",
        subject_type=subject_type,
        subject_id=subject_id,
        features=ml_mod.jsonable(feats),
        output=output,
        explanation=explanation,
        requested_by=requested_by,
    )
    db.add(pr)
    db.flush()
    return pr


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
def predict_risk(db: Session, student: User, *, requested_by: uuid.UUID | None = None) -> dict[str, Any]:
    feats = ml_mod.risk_features(db, student)
    loaded = _load_active(db, "risk")
    rule = student_risk(db, student)
    if loaded is not None:
        mv, art = loaded
        try:
            est = art["estimator"]
            X = _frame(art, feats)
            classes = list(est.classes_)
            proba = est.predict_proba(X)[0]
            level = classes[int(np.argmax(proba))]
            hi = classes.index("high")
            expl = ml_mod.local_contributions(lambda d: est.predict_proba(d)[:, hi], X, art["baseline_values"], LABELS)
            out = {
                "level": level,
                "probabilities": {c: round(float(p), 4) for c, p in zip(classes, proba, strict=True)},
                "method": "ml",
                "model": {
                    "task": "risk",
                    "version": mv.version,
                    "algorithm": mv.algorithm,
                    "data_label": mv.data_label,
                },
                "disclaimer": DISCLAIMER,
            }
            pr = _record(db, "risk", mv, "student", student.id, feats, out, expl, requested_by)
            _store_score(db, student, out, mv, pr, expl)
            return {**out, "explanation": expl, "features": ml_mod.jsonable(feats), "rule_based": rule}
        except PREDICT_ERRORS as exc:  # pragma: no cover - defensive: fall back, never fail the caller
            log.warning("ml_predict_failed task=risk error=%s", type(exc).__name__)
    out = {
        "level": RULE_TO_LEVEL[rule["level"]],
        "probabilities": None,
        "method": "rule_fallback",
        "model": None,
        "disclaimer": RULE_DISCLAIMER,
    }
    expl = [{"feature": r["code"], "label": r["text"], "direction": "raises"} for r in rule["reasons"]]
    pr = _record(db, "risk", None, "student", student.id, feats, out, expl, requested_by)
    _store_score(db, student, out, None, pr, expl)
    return {**out, "explanation": expl, "features": ml_mod.jsonable(feats), "rule_based": rule}


def _store_score(
    db: Session,
    student: User,
    out: dict[str, Any],
    mv: ModelVersion | None,
    pr: MLPrediction,
    expl: list[dict[str, Any]],
) -> None:
    db.add(
        StudentRiskScore(
            student_id=student.id,
            institution_id=student.institution_id,
            level=out["level"],
            probability_high=(out["probabilities"] or {}).get("high"),
            method=out["method"],
            model_version_id=mv.id if mv else None,
            prediction_id=pr.id,
            reasons=expl,
            computed_at=utcnow(),
        )
    )
    db.flush()


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
def latest_risk_public(db: Session, student_id: uuid.UUID) -> dict[str, Any] | None:
    s = db.scalar(
        select(StudentRiskScore)
        .where(StudentRiskScore.student_id == student_id)
        .order_by(StudentRiskScore.computed_at.desc())
        .limit(1)
    )
    if s is None:
        return None
    return {
        "level": s.level,
        "probability_high": s.probability_high,
        "method": s.method,
        "reasons": s.reasons,
        "computed_at": s.computed_at.isoformat(),
        "disclaimer": DISCLAIMER if s.method == "ml" else RULE_DISCLAIMER,
    }


def _rule_effort(db: Session, a: Assessment) -> tuple[float, str]:
    """Fallback: instructor estimate scaled by the median actual/estimate ratio
    for this assessment type in this course (>= 5 reports), else unchanged."""
    section = db.get(Section, a.section_id)
    assert section is not None
    ratios = [
        h / e
        for h, e in db.execute(
            select(EffortLog.hours, Assessment.estimated_effort_hours)
            .join(Assessment, Assessment.id == EffortLog.assessment_id)
            .join(Section, Section.id == Assessment.section_id)
            .where(
                Section.course_id == section.course_id, Assessment.kind == a.kind, Assessment.estimated_effort_hours > 0
            )
        )
        if e
    ]
    if len(ratios) >= 5:
        r = statistics.median(ratios)
        return round(
            a.estimated_effort_hours * r * 2
        ) / 2, f"Instructor estimate x median actual/estimate ({r:.2f}) for this course's {a.kind}s"
    return a.estimated_effort_hours, "Instructor estimate (not enough reported effort to adjust it)"


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
def predict_effort(db: Session, p: Principal, a: Assessment) -> dict[str, Any]:
    if not can_on_section(p, "assessment.update", section_ctx(db, a.section_id)):
        raise PermissionDenied()
    feats = ml_mod.effort_features(db, a)
    loaded = _load_active(db, "effort")
    hours = None
    mv: ModelVersion | None = None
    expl: list[dict[str, Any]] = []
    if loaded is not None:
        mv, art = loaded
        est = art["estimator"]
        X = _frame(art, feats)
        try:
            hours = max(float(est.predict(X)[0]), 0.25)
            expl = ml_mod.local_contributions(lambda d: est.predict(d), X, art["baseline_values"], LABELS)
        except PREDICT_ERRORS as exc:  # pragma: no cover
            log.warning("ml_predict_failed task=effort error=%s", type(exc).__name__)
    if mv is not None and hours is not None:
        mae = mv.metrics.get("mae")
        out = {
            "hours": round(hours, 1),
            "range": [round(max(hours - mae, 0.25), 1), round(hours + mae, 1)] if mae else None,
            "instructor_estimate": a.estimated_effort_hours,
            "method": "ml",
            "model": {"task": "effort", "version": mv.version, "algorithm": mv.algorithm, "data_label": mv.data_label},
            "basis": "Model prediction from assessment attributes",
            "disclaimer": DISCLAIMER,
        }
    else:
        mv = None
        hours, basis = _rule_effort(db, a)
        expl = []
        out = {
            "hours": hours,
            "range": None,
            "instructor_estimate": a.estimated_effort_hours,
            "method": "rule_fallback",
            "model": None,
            "basis": basis,
            "disclaimer": RULE_DISCLAIMER,
        }
    _record(db, "effort", mv, "assessment", a.id, feats, out, expl, p.id)
    db.add(
        WorkloadEstimate(
            assessment_id=a.id,
            source="ml" if mv else "rule",
            hours=out["hours"],
            model_version_id=mv.id if mv else None,
            created_by=p.id,
        )
    )
    db.flush()
    return {**out, "explanation": expl}


def forecast_student(db: Session, student: User, weeks: int = 4, *, record: bool = True) -> dict[str, Any]:
    tz = zone(student.timezone)
    ws0 = week_start(utcnow().astimezone(tz).date())
    loaded = _load_active(db, "forecast")
    out_weeks = []
    for i in range(weeks):
        ws = ws0 + timedelta(weeks=i)
        feats = ml_mod.forecast_features(db, student, ws)
        s = week_summary(db, student, ws)
        if loaded is not None:
            mv, art = loaded
            X = _frame(art, feats)
            hours = max(float(art["estimator"]["regressor"].predict(X)[0]), 0.0)
            prob: float | None = float(art["estimator"]["classifier"].predict_proba(X)[0, 1])
            method = "ml"
        else:
            hours = feats["scheduled_hours"]
            avail = feats["available_hours"] or 1.0
            prob = None  # the rule method gives a level, not a probability
            method = "rule_fallback"
        sched = sum(d["hours"] for d in s["days"]) or 0.0
        daily = [
            {
                "date": d["date"],
                "hours": round(hours * (d["hours"] / sched), 2) if sched else round(hours / 7, 2),
            }
            for d in s["days"]
        ]
        avail = feats["available_hours"] or 1.0
        level = s["level"] if method == "rule_fallback" else _level(hours / avail)
        if record:
            _record(
                db,
                "forecast",
                loaded[0] if loaded else None,
                "student",
                student.id,
                feats,
                {"week_start": ws.isoformat(), "hours": round(hours, 2), "overload_probability": prob},
                [],
                None,
            )
        high = (prob is not None and prob >= HIGH_PRESSURE_PROB) or (prob is None and level == "overloaded")
        out_weeks.append(
            {
                "week_start": ws,
                "predicted_hours": round(hours, 1),
                "scheduled_hours": round(feats["scheduled_hours"], 1),
                "available_hours": feats["available_hours"],
                "overload_probability": round(prob, 3) if prob is not None else None,
                "level": level,
                "high_pressure": high,
                "daily": daily,
            }
        )
    active = loaded[0] if loaded else None
    return {
        "student_id": student.id,
        "method": "ml" if active else "rule_fallback",
        "model": {
            "task": "forecast",
            "version": active.version,
            "algorithm": active.algorithm,
            "data_label": active.data_label,
        }
        if active
        else None,
        "weeks": out_weeks,
        "high_pressure_weeks": [w["week_start"] for w in out_weeks if w["high_pressure"]],
        "disclaimer": DISCLAIMER if active else RULE_DISCLAIMER,
    }


def estimation_analysis(
    db: Session, p: Principal, section_ids: list[uuid.UUID], min_n: int, term_id: uuid.UUID | None = None
) -> dict[str, Any]:
    """Compare instructor estimates with reported actual hours per course and
    assessment type. Groups below the small-cohort threshold are suppressed."""
    if not section_ids:
        return {"groups": [], "overall": None, "min_group_size": min_n, "calibration": None}
    stmt = (
        join_section_course(
            select(Course.code, Assessment.kind, Assessment.id, Assessment.estimated_effort_hours, EffortLog.hours)
        )
        .join(EffortLog, EffortLog.assessment_id == Assessment.id)
        .where(Section.id.in_(section_ids), Assessment.estimated_effort_hours > 0)
    )
    if term_id:
        stmt = stmt.where(Course.term_id == term_id)
    groups: dict[tuple[str, str], list[tuple[float, float]]] = defaultdict(list)
    for code, kind, _aid, est, act in db.execute(stmt):
        groups[(code, kind)].append((float(est), float(act)))
    loaded = _load_active(db, "estimation")
    out = []
    all_pairs: list[tuple[float, float]] = []
    for (code, kind), pairs in sorted(groups.items()):
        all_pairs += pairs
        n = len(pairs)
        if n < min_n:
            out.append({"course_code": code, "kind": kind, "n": n, "suppressed": True})
            continue
        ratios = [a / e for e, a in pairs]
        med_ratio = statistics.median(ratios)
        under = sum(1 for r in ratios if r > 1.1) / n
        med_est = statistics.median(e for e, _ in pairs)
        flag = med_ratio >= 1.2 and under >= 0.6
        over = med_ratio <= 0.8 and sum(1 for r in ratios if r < 0.9) / n >= 0.6
        rec = None
        if flag:
            pct = round((med_ratio - 1) * 100)
            rec = (
                f"Students report about {pct}% more time than estimated for {kind}s in {code}. "
                f"Consider estimating about {round(med_est * med_ratio * 2) / 2:g} h instead of {med_est:g} h."
            )
        elif over:
            pct = round((1 - med_ratio) * 100)
            rec = f"Estimates for {kind}s in {code} look generous; students report about {pct}% less."
        out.append(
            {
                "course_code": code,
                "kind": kind,
                "n": n,
                "suppressed": False,
                "median_estimate": round(med_est, 2),
                "median_actual": round(statistics.median(a for _, a in pairs), 2),
                "median_ratio": round(med_ratio, 3),
                "underestimated_share": round(under, 3),
                "systematic_underestimation": flag,
                "recommendation": rec,
            }
        )
    overall = None
    if len(all_pairs) >= min_n:
        r = [a / e for e, a in all_pairs]
        overall = {
            "n": len(all_pairs),
            "median_ratio": round(statistics.median(r), 3),
            "underestimated_share": round(sum(1 for x in r if x > 1.1) / len(r), 3),
        }
    calib = None
    if loaded is not None:
        mv, _ = loaded
        calib = {
            "version": mv.version,
            "data_label": mv.data_label,
            "median_actual_over_estimate_by_kind": mv.metrics.get("median_actual_over_estimate_by_kind"),
            "note": "Reference pattern learned from synthetic data; the table above uses your institution's reports.",
        }
    return {"groups": out, "overall": overall, "min_group_size": min_n, "calibration": calib}


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
def drift_for(db: Session, mv: ModelVersion, days: int = 30) -> dict[str, Any]:
    since = utcnow() - timedelta(days=days)
    rows = [
        f
        for (f,) in db.execute(
            select(MLPrediction.features)
            .where(
                MLPrediction.task == mv.task,
                MLPrediction.model_version_id == mv.id,
                MLPrediction.created_at >= since,
            )
            .limit(20000)
        )
    ]
    return ml_mod.report(mv.baseline, rows)


def monitoring(db: Session) -> list[dict[str, Any]]:
    since = utcnow() - timedelta(days=7)
    out = []
    for task in ml_mod.TRAINERS:
        mv = active_version(db, task)
        counts: dict[str, int] = dict(
            db.execute(  # type: ignore[arg-type]
                select(MLPrediction.method, func.count())
                .where(MLPrediction.task == task, MLPrediction.created_at >= since)
                .group_by(MLPrediction.method)
            ).all()
        )
        total = sum(counts.values())
        out.append(
            {
                "task": task,
                "active": version_summary(mv) if mv else None,
                "predictions_7d": total,
                "fallback_share_7d": round(counts.get("rule_fallback", 0) / total, 3) if total else None,
                "drift": drift_for(db, mv) if mv else None,
                "candidates": db.scalar(
                    select(func.count()).where(ModelVersion.task == task, ModelVersion.status == "candidate")
                ),
            }
        )
    return out


def version_summary(mv: ModelVersion) -> dict[str, Any]:
    return {
        "id": mv.id,
        "task": mv.task,
        "version": mv.version,
        "algorithm": mv.algorithm,
        "status": mv.status,
        "data_label": mv.data_label,
        "metrics": mv.metrics,
        "cv": mv.cv,
        "params": mv.params,
        "importances": mv.importances,
        "feature_names": mv.feature_names,
        "training_rows": mv.training_rows,
        "test_rows": mv.test_rows,
        "artifact_sha256": mv.artifact_sha256,
        "created_at": mv.created_at,
        "activated_at": mv.activated_at,
        "notes": mv.notes,
    }


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
def predict_triage(
    db: Session, subject: str, description: str, *, ticket_id: uuid.UUID | None = None
) -> dict[str, Any]:
    """Suggest a category and priority for a support ticket. Staff decide; nothing changes automatically."""
    text = f"{subject} {description}".strip()
    feats = {"text": text[:2000], "length": float(len(text))}
    loaded = _load_active(db, "triage")
    out: dict[str, Any]
    if loaded is not None:
        mv, art = loaded
        try:
            X = pd.DataFrame([{"text": feats["text"], "length": feats["length"]}])
            res = {}
            for name in ("category", "priority"):
                est = art["estimator"][name]
                proba = est.predict_proba(X)[0]
                i = int(np.argmax(proba))
                res[name] = (str(est.classes_[i]), round(float(proba[i]), 3))
            out = {
                "category": res["category"][0],
                "category_confidence": res["category"][1],
                "priority": res["priority"][0],
                "priority_confidence": res["priority"][1],
                "method": "ml",
            }
        except PREDICT_ERRORS as exc:
            log.warning("ml_predict_failed task=triage error=%s", type(exc).__name__)
            loaded = None
    if loaded is None:
        low = text.lower()
        scores = {c: sum(w in low for w in words) for c, words in TRIAGE_RULES.items()}
        cat = max(scores, key=lambda c: scores[c]) if max(scores.values()) else "other"
        out = {
            "category": cat,
            "category_confidence": None,
            "priority": "urgent" if any(w in low for w in URGENT_RULES) else "normal",
            "priority_confidence": None,
            "method": "rule_fallback",
        }
    if ticket_id is not None:
        _record(
            db, "triage", loaded[0] if loaded else None, "ticket", ticket_id, {"length": feats["length"]}, out, [], None
        )
    out["disclaimer"] = DISCLAIMER if loaded else RULE_DISCLAIMER
    return out


def _pooled(obs: list[tuple[str, float]], prior: dict[str, float], prior_all: float, tau: float) -> dict[str, Any]:
    """Partial pooling: overall person effect shrunk to the population, then each
    assessment kind shrunk to (person effect + population kind offset)."""
    n = len(obs)
    mean_all = float(np.mean([r for _, r in obs])) if obs else prior_all
    person = (n * mean_all + tau * prior_all) / (n + tau)
    by_kind: dict[str, list[float]] = defaultdict(list)
    for k, r in obs:
        by_kind[k].append(r)
    kinds = sorted(set(prior) | set(by_kind))
    out = {}
    for k in kinds:
        rs = by_kind.get(k, [])
        target = person + (prior.get(k, prior_all) - prior_all)
        mu = (len(rs) * (float(np.mean(rs)) if rs else 0.0) + tau * target) / (len(rs) + tau)
        out[k] = {"factor": round(float(np.exp(mu)), 3), "n": len(rs)}
    return {"person_factor": round(float(np.exp(person)), 3), "by_kind": out}


def _population_prior(rows: list[tuple[str, float]]) -> tuple[dict[str, float], float]:
    if not rows:
        return {}, 0.0
    allr = [r for _, r in rows]
    by: dict[str, list[float]] = defaultdict(list)
    for k, r in rows:
        by[k].append(r)
    overall = float(np.mean(allr))
    # Population kind means are themselves lightly pooled to the overall mean.
    return {k: (sum(v) + 5 * overall) / (len(v) + 5) for k, v in by.items()}, overall


def _loo(points: list[tuple[str, float, float]], prior: dict[str, float], prior_all: float) -> dict[str, Any]:
    """Leave-one-out error in hours of the personal model vs the raw estimate."""
    if len(points) < PERSONAL_MIN_N:
        return {"loo_mae_hours": None, "baseline_mae_hours": None}
    errs, base = [], []
    for i, (k, est, act) in enumerate(points):
        rest = [(kk, _log_ratio(a, e)) for j, (kk, e, a) in enumerate(points) if j != i]
        m = _pooled(rest, prior, prior_all, PERSONAL_TAU)
        f = m["by_kind"].get(k, {"factor": m["person_factor"]})["factor"]
        errs.append(abs(est * f - act))
        base.append(abs(est - act))
    return {"loo_mae_hours": round(float(np.mean(errs)), 2), "baseline_mae_hours": round(float(np.mean(base)), 2)}


def _student_points(
    db: Session, student_ids: list[uuid.UUID] | None, institution_id: uuid.UUID
) -> list[tuple[uuid.UUID, str, float, float]]:
    stmt = (
        select(EffortLog.student_id, Assessment.kind, Assessment.estimated_effort_hours, EffortLog.hours)
        .join(Assessment, Assessment.id == EffortLog.assessment_id)
        .join(User, User.id == EffortLog.student_id)
        .where(User.institution_id == institution_id, Assessment.estimated_effort_hours > 0, EffortLog.hours > 0)
    )
    if student_ids is not None:
        stmt = stmt.where(EffortLog.student_id.in_(student_ids))
    return [(sid, k, float(e), float(a)) for sid, k, e, a in db.execute(stmt.limit(50000))]


def _save_personal(
    db: Session, user: User, kind: str, n: int, params: dict[str, Any], metrics: dict[str, Any]
) -> PersonalModel:
    pm = db.scalar(select(PersonalModel).where(PersonalModel.user_id == user.id, PersonalModel.kind == kind))
    if pm is None:
        pm = PersonalModel(user_id=user.id, kind=kind, version=0)
        db.add(pm)
    pm.version = (pm.version or 0) + 1
    pm.status = "personalised" if n >= PERSONAL_MIN_N else "population_only"
    pm.n_obs, pm.params, pm.metrics, pm.trained_at = n, params, metrics, utcnow()
    db.flush()
    return pm


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
def train_personal_student(db: Session, student: User) -> PersonalModel:
    pop = _student_points(db, None, student.institution_id)
    prior, prior_all = _population_prior([(k, _log_ratio(a, e)) for sid, k, e, a in pop if sid != student.id])
    mine = [(k, e, a) for sid, k, e, a in pop if sid == student.id]
    params = _pooled([(k, _log_ratio(a, e)) for k, e, a in mine], prior, prior_all, PERSONAL_TAU)
    return _save_personal(db, student, "student_effort", len(mine), params, _loo(mine, prior, prior_all))


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
def train_personal_instructor(db: Session, instructor: User) -> PersonalModel:
    """One observation per assessment: median reported hours / the instructor's estimate."""

    rows = db.execute(
        select(
            InstructorAssignment.instructor_id,
            Assessment.id,
            Assessment.kind,
            Assessment.estimated_effort_hours,
            EffortLog.hours,
        )
        .join(Assessment, Assessment.section_id == InstructorAssignment.section_id)
        .join(EffortLog, EffortLog.assessment_id == Assessment.id)
        .join(User, User.id == InstructorAssignment.instructor_id)
        .where(User.institution_id == instructor.institution_id, Assessment.estimated_effort_hours > 0)
        .limit(50000)
    ).all()
    per: dict[tuple[uuid.UUID, uuid.UUID], dict[str, Any]] = {}
    for iid, aid, kind, est, act in rows:
        d = per.setdefault((iid, aid), {"kind": kind, "est": float(est), "acts": []})
        d["acts"].append(float(act))
    points = [
        (iid, d["kind"], d["est"], float(statistics.median(d["acts"])))
        for (iid, _), d in per.items()
        if len(d["acts"]) >= 2
    ]
    prior, prior_all = _population_prior([(k, _log_ratio(a, e)) for iid, k, e, a in points if iid != instructor.id])
    mine = [(k, e, a) for iid, k, e, a in points if iid == instructor.id]
    params = _pooled([(k, _log_ratio(a, e)) for k, e, a in mine], prior, prior_all, PERSONAL_TAU)
    return _save_personal(db, instructor, "instructor_estimate", len(mine), params, _loo(mine, prior, prior_all))


PERSONAL_TRAINERS = {"student_effort": train_personal_student, "instructor_estimate": train_personal_instructor}


def personal_model(db: Session, user: User, kind: str, *, refresh: bool = False) -> PersonalModel:
    pm = db.scalar(select(PersonalModel).where(PersonalModel.user_id == user.id, PersonalModel.kind == kind))
    if refresh or pm is None or pm.trained_at < utcnow() - PERSONAL_MAX_AGE:
        pm = PERSONAL_TRAINERS[kind](db, user)
    return pm


def personal_out(pm: PersonalModel) -> dict[str, Any]:
    return {
        "kind": pm.kind,
        "version": pm.version,
        "status": pm.status,
        "n_obs": pm.n_obs,
        "params": pm.params,
        "metrics": pm.metrics,
        "trained_at": pm.trained_at,
        "note": (
            f"Fitted to your own history ({pm.n_obs} data points), "
            "pulled towards everyone else's where you have little data."
            if pm.status == "personalised"
            else f"Not enough of your own history yet ({pm.n_obs} of {PERSONAL_MIN_N} needed): "
            "showing the population pattern."
        ),
    }


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
def train_all_personal(db: Session, institution_id: uuid.UUID | None = None) -> dict[str, int]:
    """Nightly: refit every active student's and instructor's personal model."""

    counts = dict.fromkeys(PERSONAL_TRAINERS, 0)
    for role_key, kind in PERSONAL_FOR_ROLE.items():
        stmt = (
            select(User)
            .join(UserRole, UserRole.user_id == User.id)
            .join(Role, Role.id == UserRole.role_id)
            .where(Role.key == role_key, User.status == "active")
            .distinct()
        )
        if institution_id:
            stmt = stmt.where(User.institution_id == institution_id)
        for u in db.scalars(stmt.limit(20000)):
            PERSONAL_TRAINERS[kind](db, u)
            counts[kind] += 1
    return counts


def ml_scores(db: Session, task: str, rows: list[dict[str, Any]]) -> tuple[list[float] | None, ModelVersion | None]:
    """Score many feature rows with the active model for `task`.

    Returns (scores, version), or (None, None) when no validated model is active or the artifact
    is refused. Regression tasks return predictions, classifiers P(positive), the anomaly task a
    score where higher means more unusual."""
    if not rows:
        return [], None
    loaded = _load_active(db, task)
    if loaded is None:
        return None, None
    mv, art = loaded
    est = art["estimator"]
    X = pd.concat([_frame(art, r) for r in rows], ignore_index=True)
    try:
        if task == "login_anomaly":
            vals = (-est.decision_function(X)).tolist()
        elif hasattr(est, "predict_proba"):
            vals = est.predict_proba(X)[:, 1].tolist()
        else:
            vals = np.clip(est.predict(X), 0, None).tolist()
    except PREDICT_ERRORS as exc:
        log.warning("ml_predict_failed task=%s error=%s", task, type(exc).__name__)
        return None, None
    return [float(v) for v in vals], mv


def _record_recent(
    db: Session,
    task: str,
    mv: ModelVersion | None,
    subject_type: str,
    subject_id: uuid.UUID,
    feats: dict[str, Any],
    output: dict[str, Any],
) -> None:
    """Record a card prediction for monitoring/drift at most once per subject every few hours,
    so dashboard refreshes don't flood the prediction log."""
    since = utcnow() - RECORD_DEDUP
    exists = db.scalar(
        select(MLPrediction.id)
        .where(MLPrediction.task == task, MLPrediction.subject_id == subject_id, MLPrediction.created_at >= since)
        .limit(1)
    )
    if exists is None:
        _record(db, task, mv, subject_type, subject_id, feats, output, [], None)


def _provenance(db: Session, task: str) -> dict[str, Any]:
    mv = active_version(db, task)
    if mv is None:
        return {
            "name": UI_TASK_TITLES.get(task, task) + " (rule fallback)",
            "task": task,
            "algorithm": "rules",
            "features": [],
            "metrics": {},
            "trainedAt": None,
            "version": None,
            "dataLabel": None,
            "method": "rule_fallback",
        }
    flat = {k: v for k, v in (mv.metrics or {}).items() if isinstance(v, int | float) and not isinstance(v, bool)}
    return {
        "name": UI_TASK_TITLES.get(task, task),
        "task": task,
        "algorithm": mv.algorithm,
        "features": list(mv.feature_names or []),
        "metrics": flat,
        "trainedAt": _iso(mv.activated_at or mv.created_at),
        "version": mv.version,
        "dataLabel": mv.data_label,
        "method": "ml",
    }


def ui_ml_models(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require("ml.read")
    owner = {
        **dict(ml_mod.ROLE_TASKS),
        "risk": "advisor",
        "effort": "instructor",
        "forecast": "student",
        "estimation": "instructor",
        "triage": "support",
    }
    out = []
    for task in ml_mod.TRAINERS:
        prov = _provenance(db, task)
        latest = db.scalar(select(ModelVersion).where(ModelVersion.task == task).order_by(ModelVersion.version.desc()))
        out.append(
            {
                "role": owner.get(task, "admin"),
                "model": UI_TASK_TITLES.get(task, task),
                "task": task,
                "algorithm": prov["algorithm"],
                "features": prov["features"],
                "metrics": prov["metrics"],
                "trainedAt": prov["trainedAt"],
                "status": "active" if prov["method"] == "ml" else "no active model",
                "activeVersion": prov["version"],
                "latestVersion": latest.version if latest else None,
                "latestStatus": latest.status if latest else None,
                "gateFailures": ml_mod.gate_failures(task, latest.metrics) if latest and latest.metrics else [],
                "dataLabel": prov["dataLabel"],
                "endpoint": f"/api/v1/app/ml/{owner.get(task, 'admin')}",
            }
        )
    return out


def estimation_analysis_in_scope(
    db: Session,
    p: Principal,
    term_id: uuid.UUID | None = None,
    course_id: uuid.UUID | None = None,
    department_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    """Estimate-vs-actual analysis over the caller's analytics sections, optionally narrowed."""
    ids = set(db.scalars(section_ids_stmt(p, "analytics.read")))
    if course_id or department_id:
        q = select(Section.id).join(Course, Course.id == Section.course_id).where(Section.id.in_(ids))
        if course_id:
            q = q.where(Course.id == course_id)
        if department_id:
            q = q.where(Course.department_id == department_id)
        ids = set(db.scalars(q))
    min_n = int(get_setting(db, p.institution_id, "analytics.min_cohort_size"))
    return estimation_analysis(db, p, list(ids), min_n, term_id)


def student_risk_assessment(db: Session, p: Principal, student_id: uuid.UUID) -> dict[str, Any]:
    """ML risk for one student, for those allowed to see it; advisors limited to aggregate information don't
    get the feature values. Audited."""

    u = db.get(User, student_id)
    if u is None or u.institution_id != p.institution_id or not can_view_student_risk(db, p, student_id):
        raise NotFound()
    out = predict_risk(db, u, requested_by=p.id)
    if advisor_level(db, p, student_id) == "aggregate" and not p.has("ml.read"):
        out["features"] = {}
    record(
        db,
        "read.ml_risk",
        category="read",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="user",
        target_id=student_id,
        ip=p.ip,
        summary="Viewed ML risk assessment",
    )
    return out
