"""The prediction models (feature 32): training, choosing the active version, the card of each role and the questions
about a card. Every card has rules to fall back on while no model is active.
"""

from __future__ import annotations

import dataclasses
import hashlib
import io
import json
import logging
import math
import os
import re
import statistics
import threading
import time
import uuid
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import (
    GradientBoostingRegressor,
    HistGradientBoostingClassifier,
    RandomForestClassifier,
    RandomForestRegressor,
)
from sklearn.impute import SimpleImputer
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LinearRegression, LogisticRegression
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    confusion_matrix,
    f1_score,
    mean_absolute_error,
    mean_squared_error,
    precision_recall_fscore_support,
    r2_score,
    roc_auc_score,
)
from sklearn.model_selection import GridSearchCV, KFold, StratifiedKFold, TimeSeriesSplit, train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, selectinload

from app.config import get_settings
from app.controllers.administration import OPEN_TICKET_STATES
from app.controllers.analytics import advisees, department_performance, scoped_sections, students_at_risk
from app.controllers.assessments import grading_queue, guardian_fields, my_assignments
from app.controllers.dashboard import (
    coordinated_sections,
    deadlines_in,
    institution_timezone,
    join_section_course,
    local_midnight,
    student_work_items,
    students_in_sections,
    week_start,
    week_summary,
)
from app.controllers.security import (
    NotFound,
    PermissionDenied,
    Principal,
    TooManyRequests,
    audit,
    current_term,
    get_setting,
    iso,
    zone,
)
from app.database import utcnow
from app.models import (
    Assessment,
    AttendanceRecord,
    Course,
    Enrollment,
    ExamSession,
    GuardianLink,
    JobRun,
    ModelVersion,
    Section,
    Submission,
    SupportTicket,
    TimeEntry,
    User,
)


# ==================================================================================================
# FEATURE 32: MACHINE-LEARNING MODELS - model code only (no request handling, no database access).
# Ten scikit-learn models back the role prediction cards. Each is trained on labelled *synthetic*
# data drawn from the documented assumptions in its frame function, selected by cross-validation,
# evaluated once on a held-out split, compared with a simple baseline, and stored as a versioned,
# SHA-256-checked joblib artifact. A model is used only after an administrator activates a version
# that passed its gates; until then every card uses its rule fallback. Endpoints and business rules
# live in FEATURE 32 of controllers.py. Metrics on synthetic data describe how well a pipeline
# recovers the assumed relationships, not accuracy on a real institution.
# ==================================================================================================


# ============================================================
# COMMON - TRAINING FRAMEWORK
# ============================================================

DATA_LABEL = "synthetic"
KINDS = ["assignment", "quiz", "lab", "project", "presentation", "exam"]
KIND_BASE = {"assignment": 6.0, "quiz": 1.5, "lab": 4.0, "project": 18.0, "presentation": 5.0, "exam": 10.0}


def _kind_median(Xtr: pd.DataFrame, ytr: Any, Xte: pd.DataFrame) -> Any:
    """Baseline prediction: the median target of the same assessment kind in the training split."""
    med = pd.Series(np.asarray(ytr), index=Xtr.index).groupby(Xtr["kind"]).median()
    return Xte["kind"].map(med).fillna(float(np.median(ytr))).to_numpy()


@dataclass
class TrainResult:
    task: str
    algorithm: str
    estimator: Any  # fitted sklearn object (or dict of them for forecast)
    params: dict[str, Any]
    metrics: dict[str, Any]
    cv: dict[str, Any]
    feature_names: list[str]
    numeric: list[str]
    categorical: list[str]
    train_rows: int
    test_rows: int
    X_train: pd.DataFrame = field(repr=False)
    X_test: pd.DataFrame = field(repr=False)
    y_test: Any = field(repr=False)


def _result(
    task: str,
    algorithm: str,
    estimator: Any,
    params: dict[str, Any],
    metrics: dict[str, Any],
    cv: dict[str, Any],
    numeric: list[str],
    categorical: list[str],
    X_train: pd.DataFrame,
    X_test: pd.DataFrame,
    y_test: Any,
) -> TrainResult:
    """A TrainResult whose feature list and row counts follow from the inputs."""
    return TrainResult(
        task,
        algorithm,
        estimator,
        params,
        metrics,
        cv,
        numeric + categorical,
        numeric,
        categorical,
        len(X_train),
        len(X_test),
        X_train,
        X_test,
        y_test,
    )


SHORT_WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def preprocessor(numeric: list[str], categorical: list[str]) -> ColumnTransformer:
    parts: list[tuple[str, Any, list[str]]] = [
        (
            "num",
            Pipeline([("impute", SimpleImputer(strategy="median", add_indicator=True)), ("scale", StandardScaler())]),
            numeric,
        )
    ]
    if categorical:
        parts.append(("cat", OneHotEncoder(handle_unknown="ignore", sparse_output=False), categorical))
    return ColumnTransformer(parts, remainder="drop")


def _train_regressor(
    task: str,
    df: pd.DataFrame,
    numeric: list[str],
    categorical: list[str],
    target: str,
    *,
    seed: int,
    fast: bool,
    baseline_name: str,
    baseline_fn: Any,
    poisson: bool = False,
    time_order: str | None = None,
) -> TrainResult:
    """`time_order`: a column giving time order. When set, the last 20 % of rows (in time) is the test set
    and cross-validation uses forward-chaining folds, so no future row ever trains a model scored on the past."""
    from sklearn.ensemble import HistGradientBoostingRegressor

    if time_order is not None:
        df = df.sort_values(time_order).reset_index(drop=True)
    X, y = df[numeric + categorical], df[target]
    if time_order is not None:
        cut = int(len(df) * 0.8)
        Xtr, Xte, ytr, yte = X.iloc[:cut], X.iloc[cut:], y.iloc[:cut], y.iloc[cut:]
    else:
        Xtr, Xte, ytr, yte = train_test_split(X, y, test_size=0.2, random_state=seed)
    g = _grids(fast)
    cands: dict[str, tuple[Any, dict[str, list[Any]]]] = {
        "linear_regression": (LinearRegression(), g["linreg"]),
        "random_forest_regressor": (RandomForestRegressor(random_state=seed), g["rf_r"]),
        "gradient_boosting_regressor": (GradientBoostingRegressor(random_state=seed), g["gbr"]),
    }
    if poisson:
        cands["hist_gradient_boosting_poisson"] = (
            HistGradientBoostingRegressor(loss="poisson", random_state=seed),
            {"learning_rate": [0.1]} if fast else {"learning_rate": [0.05, 0.1], "max_depth": [3, None]},
        )
    cv: Any = (
        TimeSeriesSplit(n_splits=3 if fast else 5)
        if time_order is not None
        else KFold(n_splits=3 if fast else 5, shuffle=True, random_state=seed)
    )
    name, est, params, cvinfo = _search(cands, numeric, categorical, Xtr, ytr, cv, "neg_mean_absolute_error")
    metrics: dict[str, Any] = dict(_regression_metrics(yte, np.clip(est.predict(Xte), 0, None)))
    metrics["baseline"] = {"name": baseline_name, **_regression_metrics(yte, baseline_fn(Xtr, ytr, Xte))}
    return _result(task, name, est, params, metrics, cvinfo, numeric, categorical, Xtr, Xte, yte)


# ============================================================
# MODELS: COURSE PERFORMANCE, EXAM SLOT, TICKET LOAD
# ============================================================

COURSEPERF_NUMERIC: dict[str, str] = {
    "prior_avg": "Average score so far (%)",
    "late_rate": "Share of submissions late",
    "missing_rate": "Share of work missing",
    "weekly_hours": "Estimated weekly hours the course asks for",
    "attendance": "Average attendance (%)",
    "class_size": "Students enrolled",
}


def course_performance_frame(n: int = 3000, seed: int = 59) -> pd.DataFrame:
    """Assumption: a course's end-of-term average regresses toward its mid-term average, pulled down by
    late and missing work and by an excessive workload, and up by attendance."""
    rng = np.random.default_rng(seed)
    prior = rng.normal(72, 9, n).clip(35, 98)
    late = rng.beta(2, 9, n)
    missing = rng.beta(1.5, 14, n)
    hours = rng.normal(9, 3, n).clip(2, 22)
    att = rng.normal(84, 8, n).clip(40, 100)
    size = rng.integers(15, 160, n).astype(float)
    final = (
        0.7 * prior
        + 0.3 * 72
        - 18 * late
        - 40 * missing
        - 0.5 * np.maximum(hours - 12, 0)
        + 0.15 * (att - 84)
        - 0.01 * (size - 60)
        + rng.normal(0, 3.5, n)
    )
    return pd.DataFrame(
        {
            "prior_avg": prior,
            "late_rate": late,
            "missing_rate": missing,
            "weekly_hours": hours,
            "attendance": att,
            "class_size": size,
            "final_avg": final.clip(0, 100),
            "data_label": DATA_LABEL,
        }
    )


def train_course_performance(df: pd.DataFrame, *, seed: int = 0, fast: bool = False) -> TrainResult:
    """Model 13 (department head): a course's end-of-term average. Baseline: 'stays at the current average'."""
    return _train_regressor(
        "course_performance",
        df,
        list(COURSEPERF_NUMERIC),
        [],
        "final_avg",
        seed=seed,
        fast=fast,
        baseline_name="current average carried forward",
        baseline_fn=lambda Xtr, ytr, Xte: Xte["prior_avg"].to_numpy(),
    )


def exam_slot_frame(n: int = 3000, seed: int = 41) -> pd.DataFrame:
    """Assumption: an exam slot causes problems (students reporting a clash or an overloaded exam week) mainly
    when many of its students sit another exam that day or the next/previous day. Overlap hurts more in a
    week that is already crowded (interaction), problems rise near the end of term, and weekends are disliked.
    Outcomes are Bernoulli draws, so even a perfect model can't be certain."""
    rng = np.random.default_rng(seed)
    same = np.clip(rng.beta(0.8, 3.5, n), 0, 1)
    adjacent = np.clip(rng.beta(1.0, 3.0, n), 0, 1)
    week_exams = rng.gamma(2.0, 0.7, n)
    week_hours = rng.gamma(4.0, 5.0, n)
    days_end = rng.integers(0, 90, n).astype(float)
    weekday = rng.choice(SHORT_WEEKDAYS, n, p=[0.18, 0.18, 0.18, 0.18, 0.16, 0.06, 0.06])
    z = (
        -3.2
        + 6.5 * same
        + 2.5 * adjacent
        + 2.2 * same * week_exams
        + 0.03 * week_hours
        + 1.2 * np.exp(-days_end / 10)
        + np.where(np.isin(weekday, ["Sat", "Sun"]), 0.9, 0.0)
        + rng.normal(0, 0.35, n)
    )
    conflict = (rng.random(n) < 1 / (1 + np.exp(-z))).astype(int)
    return pd.DataFrame(
        {
            "same_day_overlap": same,
            "adjacent_day_overlap": adjacent,
            "week_exams": week_exams,
            "week_hours": week_hours,
            "days_to_term_end": days_end,
            "weekday": weekday,
            "conflict": conflict,
            "data_label": DATA_LABEL,
        }
    )


def exam_slot_rule(X: pd.DataFrame) -> Any:
    """Fallback and baseline for model 9: weighted overlap score."""
    return np.clip(
        0.05 + 0.9 * X["same_day_overlap"] + 0.35 * X["adjacent_day_overlap"] + 0.05 * X["week_exams"], 0, 1
    ).to_numpy()


# ============================================================
# FEATURE 28: SUPPORT TICKETS
# ============================================================


TICKETLOAD_NUMERIC: dict[str, str] = {
    "day_index": "Days since the start of the series",
    "deadlines_next_2d": "Deadlines in the next two days",
    "exam_week": "Exam week (1/0)",
    "active_users": "Users active that day",
    "lag_1": "Tickets the day before",
    "lag_7": "Tickets the same weekday last week",
}


TICKETLOAD_CATEGORICAL: dict[str, str] = {"weekday": "Day of the week"}


def ticket_load_frame(n: int = 730, seed: int = 61) -> pd.DataFrame:
    """A daily series (two years): weekly seasonality, term-time deadline peaks and exam weeks.
    Lags are computed from the simulated series itself, as they would be in production."""
    rng = np.random.default_rng(seed)
    days = np.arange(n)
    weekday_idx = days % 7
    exam_week = (((days % 120) >= 100) & ((days % 120) < 107)).astype(float)
    deadlines = rng.poisson(2.0 + 2.5 * np.sin(days / 120 * 2 * np.pi) ** 2, n).astype(float)
    active = (400 + 0.15 * days - 120 * (weekday_idx >= 5) + rng.normal(0, 25, n)).clip(50, None)
    lam = 3 + 0.012 * active + 1.2 * deadlines + 6 * exam_week - 2 * (weekday_idx >= 5)
    tickets = rng.poisson(np.clip(lam, 0.5, None)).astype(float)
    lag1 = np.concatenate([[tickets[0]], tickets[:-1]])
    lag7 = np.concatenate([tickets[:7], tickets[:-7]])
    return pd.DataFrame(
        {
            "day_index": days.astype(float),
            "deadlines_next_2d": deadlines,
            "exam_week": exam_week,
            "active_users": active,
            "lag_1": lag1,
            "lag_7": lag7,
            "weekday": [SHORT_WEEKDAYS[i] for i in weekday_idx],
            "tickets": tickets,
            "data_label": DATA_LABEL,
        }
    ).iloc[7:]


def train_ticket_load(df: pd.DataFrame, *, seed: int = 0, fast: bool = False) -> TrainResult:
    """Model 14 (admin): support tickets tomorrow. Time-ordered split. Baseline: same weekday last week."""
    return _train_regressor(
        "ticket_load",
        df,
        list(TICKETLOAD_NUMERIC),
        list(TICKETLOAD_CATEGORICAL),
        "tickets",
        seed=seed,
        fast=fast,
        baseline_name="same weekday last week (seasonal naive)",
        baseline_fn=lambda Xtr, ytr, Xte: Xte["lag_7"].to_numpy(),
        poisson=True,
        time_order="day_index",
    )


# ============================================================
# FEATURE ML: MACHINE-LEARNING MODELS
# ============================================================


# Machine-learning subsystem (scikit-learn).
#
# Supporting modules (algorithms, not request handling):
# - features   feature definitions and extraction from the database
# - synthetic  labelled synthetic training data (development only)
# - pipelines  preprocessing + candidate estimators + tuning + evaluation
# - registry   versioned joblib artifacts with SHA-256 integrity checks
# - explain    global (permutation) and local (baseline substitution) explanations
# - drift      population stability index against the training baseline
#
# Request handling lives in the ML sections of app/models/models.py, views.py, controllers.py and schemas.py.


# Feature definitions for the four ML tasks and their extraction from the


# ============================================================
# MODELS: STUDENT RISK AND TICKET TRIAGE
# ============================================================

NAN = float("nan")


# ------------------------------------------------------------ feature catalog
RISK_FEATURES: dict[str, str] = {
    "missed_rate": "Share of due assessments in the window with no submission",
    "late_rate": "Share of submissions in the window that were late",
    "completion_rate": "Submitted / due in the window",
    "grade_mean": "Mean adjusted grade (% of max) of graded work in the window",
    "grade_trend": "Slope of graded % over the student's last graded items (points per item)",
    "workload_ratio": "Mean planned-hours / available-hours ratio over the next 2 weeks",
    "extension_rate": "Extension requests / due assessments in the window",
    "effort_ratio": "Mean reported actual hours / instructor estimate (history)",
}


def _with_missing(rng: np.random.Generator, x: np.ndarray, share: float) -> np.ndarray:
    x = x.astype(float).copy()
    x[rng.random(len(x)) < share] = np.nan
    return x


def risk_frame(n: int = 3000, seed: int = 7) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    missed = rng.beta(1.0, 8.0, n)
    late = rng.beta(1.5, 6.0, n)
    completion = np.clip(1 - missed - rng.normal(0, 0.02, n), 0, 1)
    grade_mean = np.clip(rng.normal(72, 12, n) - 40 * missed, 0, 100)
    grade_trend = rng.normal(0, 3, n) - 6 * (missed - missed.mean())
    workload = rng.gamma(4.0, 0.2, n)
    ext = rng.beta(1.0, 10.0, n)
    effort = rng.lognormal(0, 0.3, n)
    z = (
        6.0 * missed
        + 2.5 * late
        - 0.045 * (grade_mean - 70)
        - 0.12 * grade_trend
        + 0.9 * np.maximum(workload - 0.9, 0)
        + 2.0 * ext
        + 0.6 * (effort - 1)
        + rng.normal(0, 0.45, n)
    )
    lo, hi = np.quantile(z, [0.60, 0.85])
    label = np.where(z >= hi, "high", np.where(z >= lo, "medium", "low"))
    return pd.DataFrame(
        {
            "missed_rate": missed,
            "late_rate": late,
            "completion_rate": completion,
            "grade_mean": _with_missing(rng, grade_mean, 0.10),
            "grade_trend": _with_missing(rng, grade_trend, 0.15),
            "workload_ratio": workload,
            "extension_rate": ext,
            "effort_ratio": _with_missing(rng, effort, 0.20),
            "label": label,
            "data_label": DATA_LABEL,
        }
    )


TRIAGE_CATEGORIES = ["account", "access", "extension_dispute", "deadline", "technical", "other"]


TRIAGE_PRIORITIES = ["low", "normal", "high", "urgent"]


_TRIAGE_WORDS = {
    "account": [
        "password",
        "email address",
        "name change",
        "profile",
        "two-step",
        "authenticator",
        "sign in",
        "reset link",
    ],
    "access": [
        "can't see course",
        "missing section",
        "enrolled",
        "permission",
        "role",
        "not in my list",
        "access denied",
        "roster",
    ],
    "extension_dispute": [
        "extension",
        "rejected",
        "unfair",
        "medical",
        "appeal",
        "counter offer",
        "reason",
        "decision",
    ],
    "deadline": ["due date", "deadline", "clash", "two exams", "same day", "rescheduled", "wrong time", "overlap"],
    "technical": ["upload", "error", "page", "crash", "slow", "file", "button", "browser"],
    "other": ["question", "feedback", "suggestion", "how do i", "information", "help", "general", "thanks"],
}


_URGENT = ["due in an hour", "exam tomorrow", "locked out", "can't submit", "deadline tonight", "right now"]


_HIGH = ["due tomorrow", "this week", "blocking me", "still not fixed", "important"]


_LOW = ["when you have time", "no rush", "just curious", "minor", "later"]


_FILLER = ["hello", "please", "my", "the", "for", "course", "I", "this", "today", "team", "thank you", "regards"]


def triage_frame(n: int = 3000, seed: int = 23) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    rows = []
    cat_p = [0.22, 0.18, 0.14, 0.16, 0.2, 0.1]
    for _ in range(n):
        cat = str(rng.choice(TRIAGE_CATEGORIES, p=cat_p))
        words = list(rng.choice(_TRIAGE_WORDS[cat], size=int(rng.integers(1, 4)), replace=False))
        if rng.random() < 0.25:  # cross-category noise
            other = str(rng.choice([c for c in TRIAGE_CATEGORIES if c != cat]))
            words.append(str(rng.choice(_TRIAGE_WORDS[other])))
        u = rng.random()
        if u < 0.12:
            prio, words = "urgent", [*words, str(rng.choice(_URGENT))]
        elif u < 0.35:
            prio, words = "high", [*words, str(rng.choice(_HIGH))]
        elif u < 0.55:
            prio, words = "low", [*words, str(rng.choice(_LOW))]
        else:
            prio = "normal"
        if rng.random() < 0.08:  # label noise: people mis-describe urgency
            prio = str(rng.choice(TRIAGE_PRIORITIES))
        words += list(rng.choice(_FILLER, size=int(rng.integers(2, 7))))
        rng.shuffle(words)
        text = " ".join(words)
        rows.append({"text": text, "length": float(len(text)), "category": cat, "priority": prio})
    df = pd.DataFrame(rows)
    df["data_label"] = DATA_LABEL
    return df


# Data drift monitoring with the population stability index (PSI).
#
# At training time each numeric feature's training distribution is summarised
# as decile bin edges and bin shares (plus its missing share). Live inputs
# (features stored with each served prediction) are binned the same way.
#
#     PSI = sum((p_live - p_train) * ln(p_live / p_train))   (eps-smoothed)
#
# Bands (common practice, not a guarantee): < 0.10 stable, 0.10-0.25 watch,
# >= 0.25 drift (retrain / review).


# ============================================================
# EXPLANATIONS, DRIFT BASELINES AND THE ARTIFACT STORE
# ============================================================

EPS = 1e-4


MIN_ROWS = 30


def baseline(X: pd.DataFrame, numeric: list[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for c in numeric:
        col = X[c].astype(float)
        vals = col.dropna().to_numpy()
        edges = np.unique(np.quantile(vals, np.linspace(0, 1, 11))) if len(vals) else np.array([0.0, 1.0])
        if len(edges) < 2:
            edges = np.array([edges[0] - 0.5, edges[0] + 0.5])
        counts = _bin(vals, edges)
        out[c] = {
            "edges": [float(e) for e in edges],
            "shares": [float(x) for x in counts / max(len(vals), 1)],
            "missing": float(col.isna().mean()),
        }
    return out


def _bin(vals: np.ndarray, edges: np.ndarray) -> np.ndarray:
    idx = np.clip(np.searchsorted(edges[1:-1], vals, side="right"), 0, len(edges) - 2)
    return np.bincount(idx, minlength=len(edges) - 1).astype(float)


def psi(expected: list[float], actual: list[float]) -> float:
    total = 0.0
    for e, a in zip(expected, actual, strict=True):
        e, a = max(e, EPS), max(a, EPS)
        total += (a - e) * math.log(a / e)
    return float(total)


def band(value: float) -> str:
    return "stable" if value < 0.10 else ("watch" if value < 0.25 else "drift")


def drift_report(base: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
    if len(rows) < MIN_ROWS:
        return {"status": "insufficient_data", "rows": len(rows), "min_rows": MIN_ROWS, "features": {}}
    df = pd.DataFrame(rows)
    feats: dict[str, Any] = {}
    worst = 0.0
    for c, b in base.items():
        if c not in df:
            continue
        col = pd.to_numeric(df[c], errors="coerce")
        vals = col.dropna().to_numpy(dtype=float)
        shares = (_bin(vals, np.asarray(b["edges"])) / max(len(vals), 1)).tolist()
        v = psi(b["shares"], shares)
        worst = max(worst, v)
        feats[c] = {
            "psi": round(v, 4),
            "band": band(v),
            "missing_train": round(b["missing"], 4),
            "missing_live": round(float(col.isna().mean()), 4),
        }
    return {"status": band(worst), "rows": len(rows), "max_psi": round(worst, 4), "features": feats}


# Explainability.
#
# Global: permutation importance on the held-out test split (how much the
# score drops when a feature is shuffled), normalised to sum to 1.
#
# Local (per prediction): baseline substitution - each feature in turn is
# replaced by its training median (numeric) or most frequent value
# (categorical) and the change in the model output is recorded. Positive
# contribution = this feature's actual value pushes the output up. It is
# model-agnostic and cheap; it is not a causal statement.
def global_importance(est: Any, X: pd.DataFrame, y: Any, scoring: Any, seed: int = 0) -> dict[str, float]:
    r = permutation_importance(est, X, y, scoring=scoring, n_repeats=5, random_state=seed, n_jobs=1)
    imp = np.clip(r.importances_mean, 0, None)
    total = float(imp.sum()) or 1.0
    return {c: round(float(v) / total, 4) for c, v in sorted(zip(X.columns, imp, strict=True), key=lambda t: -t[1])}


def baselines(X: pd.DataFrame, numeric: list[str], categorical: list[str]) -> dict[str, Any]:
    out: dict[str, Any] = {c: float(X[c].median()) for c in numeric}
    for c in categorical:
        out[c] = str(X[c].mode().iloc[0])
    return out


def local_contributions(
    predict: Any, row: pd.DataFrame, base: dict[str, Any], labels: dict[str, str], top: int = 4
) -> list[dict[str, Any]]:
    """`predict(df) -> np.ndarray` returns the scalar output being explained."""
    y0 = float(predict(row)[0])
    variants = []
    for c in row.columns:
        v = row.copy()
        v[c] = base.get(c, v[c].iloc[0])
        variants.append(v)
    ys = predict(pd.concat(variants, ignore_index=True))
    contrib = []
    for c, y in zip(row.columns, ys, strict=True):
        delta = y0 - float(y)
        val = row[c].iloc[0]
        contrib.append(
            {
                "feature": c,
                "label": labels.get(c, c),
                "value": None
                if isinstance(val, float) and np.isnan(val)
                else (val.item() if hasattr(val, "item") else val),
                "baseline": base.get(c),
                "contribution": round(delta, 4),
                "direction": "raises" if delta > 0 else "lowers",
            }
        )
    contrib.sort(key=lambda d: -abs(d["contribution"]))
    return [c for c in contrib[:top] if abs(c["contribution"]) > 1e-6]


# Versioned model artifacts.
#
# Artifacts are joblib files under `LMS_MODEL_DIR/<task>/`. joblib uses pickle,
# which can execute code when loading, so an artifact is only loaded when
# (1) its path resolves inside the model directory and (2) its SHA-256 matches
# the digest recorded in `model_versions` when it was trained. Artifacts are
# never accepted from uploads.
_cache: dict[tuple[str, str], Any] = {}


_lock = threading.Lock()


class ArtifactIntegrityError(RuntimeError):
    pass


def model_dir() -> Path:
    d = Path(get_settings().model_dir).resolve()
    d.mkdir(parents=True, exist_ok=True)
    return d


def save_model(task: str, version: int, obj: Any) -> tuple[str, str]:
    buf = io.BytesIO()
    joblib.dump(obj, buf, compress=3)
    data = buf.getvalue()
    digest = hashlib.sha256(data).hexdigest()
    rel = Path(task) / f"v{version}-{digest[:12]}.joblib"
    path = model_dir() / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)
    return str(rel), digest


def load_model(rel_path: str, sha256: str) -> Any:
    key = (rel_path, sha256)
    with _lock:
        if key in _cache:
            return _cache[key]
    base = model_dir()
    path = (base / rel_path).resolve()
    if base not in path.parents:
        raise ArtifactIntegrityError("Artifact path escapes the model directory.")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != sha256:
        raise ArtifactIntegrityError("Artifact checksum mismatch; refusing to load.")
    obj = joblib.load(io.BytesIO(data))  # nosec B301  (integrity-checked artifact written by this service)
    with _lock:
        _cache[key] = obj
    return obj


# Preprocessing, candidate estimators, tuning and evaluation per task.
#
# Every task follows the same protocol:
# 1. Stratified (classification) or random (regression) train/test split, 80/20,
#    fixed seed. The test split is never seen during tuning.
# 2. Preprocessing inside the pipeline: median imputation (+ missing-indicator)
#    and standard scaling for numeric features; one-hot encoding (unknown
#    categories ignored) for categorical features.
# 3. Each candidate algorithm is tuned with GridSearchCV (k-fold CV on the
#    training split only); the best candidate by CV score is selected.
# 4. The selected pipeline is evaluated once on the test split.
RISK_CLASSES = ["low", "medium", "high"]


def _search(
    candidates: dict[str, tuple[Any, dict[str, list[Any]]]],
    numeric: list[str],
    categorical: list[str],
    X: pd.DataFrame,
    y: Any,
    cv: Any,
    scoring: str,
) -> tuple[str, Any, dict[str, Any], dict[str, Any]]:
    board: dict[str, Any] = {}
    best: tuple[float, str, Any, dict[str, Any]] | None = None
    for name, (est, grid) in candidates.items():
        pipe = Pipeline([("prep", preprocessor(numeric, categorical)), ("model", est)])
        gs = GridSearchCV(pipe, {f"model__{k}": v for k, v in grid.items()}, cv=cv, scoring=scoring, n_jobs=1)
        gs.fit(X, y)
        i = gs.best_index_
        board[name] = {
            "best_params": {k.removeprefix("model__"): _plain(v) for k, v in gs.best_params_.items()},
            "cv_mean": round(float(gs.cv_results_["mean_test_score"][i]), 4),
            "cv_std": round(float(gs.cv_results_["std_test_score"][i]), 4),
            "candidates_tried": len(gs.cv_results_["params"]),
        }
        if best is None or gs.best_score_ > best[0]:
            best = (float(gs.best_score_), name, gs.best_estimator_, board[name]["best_params"])
    assert best is not None
    return best[1], best[2], best[3], {"scoring": scoring, "folds": cv.get_n_splits(), "leaderboard": board}


def _plain(v: Any) -> Any:
    if isinstance(v, np.generic):
        return v.item()
    return v


def _grids(fast: bool) -> dict[str, dict[str, Any]]:
    if fast:  # small grids for tests / CI
        return {
            "logreg": {"C": [1.0]},
            "rf_c": {"n_estimators": [60], "max_depth": [6]},
            "hgb_c": {"learning_rate": [0.1], "max_depth": [3]},
            "linreg": {"fit_intercept": [True]},
            "rf_r": {"n_estimators": [60], "max_depth": [8]},
            "gbr": {"n_estimators": [100], "max_depth": [3]},
            "huber": {"epsilon": [1.35]},
        }
    return {
        "logreg": {"C": [0.1, 1.0, 10.0]},
        "rf_c": {"n_estimators": [200], "max_depth": [6, 12, None], "min_samples_leaf": [1, 5]},
        "hgb_c": {"learning_rate": [0.05, 0.1], "max_depth": [3, None]},
        "linreg": {"fit_intercept": [True]},
        "rf_r": {"n_estimators": [200], "max_depth": [8, None], "min_samples_leaf": [1, 5]},
        "gbr": {"n_estimators": [150, 300], "max_depth": [2, 3], "learning_rate": [0.05, 0.1]},
        "huber": {"epsilon": [1.2, 1.35, 1.8]},
    }


def train_risk(df: pd.DataFrame, *, seed: int = 0, fast: bool = False) -> TrainResult:
    numeric = list(RISK_FEATURES)
    X, y = df[numeric], df["label"]
    Xtr, Xte, ytr, yte = train_test_split(X, y, test_size=0.2, stratify=y, random_state=seed)
    g = _grids(fast)
    cands = {
        "logistic_regression": (LogisticRegression(max_iter=2000, class_weight="balanced"), g["logreg"]),
        "random_forest": (RandomForestClassifier(class_weight="balanced", random_state=seed), g["rf_c"]),
        "hist_gradient_boosting": (HistGradientBoostingClassifier(random_state=seed), g["hgb_c"]),
    }
    cv = StratifiedKFold(n_splits=3 if fast else 5, shuffle=True, random_state=seed)
    name, est, params, cvinfo = _search(cands, numeric, [], Xtr, ytr, cv, "f1_macro")
    pred = est.predict(Xte)
    proba = est.predict_proba(Xte)
    classes = list(est.classes_)
    p, r, f1, support = precision_recall_fscore_support(yte, pred, labels=RISK_CLASSES, zero_division=0)
    y_bin = np.stack([(yte == c).to_numpy() for c in classes], axis=1).astype(int)
    metrics = {
        "per_class": {
            c: {
                "precision": round(float(p[i]), 4),
                "recall": round(float(r[i]), 4),
                "f1": round(float(f1[i]), 4),
                "support": int(support[i]),
            }
            for i, c in enumerate(RISK_CLASSES)
        },
        "macro_f1": round(float(f1_score(yte, pred, average="macro")), 4),
        "confusion_matrix": {
            "labels": RISK_CLASSES,
            "matrix": confusion_matrix(yte, pred, labels=RISK_CLASSES).tolist(),
        },
        "roc_auc_ovr_macro": round(
            float(roc_auc_score(yte, proba, multi_class="ovr", average="macro", labels=classes)), 4
        ),
        "pr_auc_macro": round(float(average_precision_score(y_bin, proba, average="macro")), 4),
        "pr_auc_high": round(
            float(average_precision_score(y_bin[:, classes.index("high")], proba[:, classes.index("high")])), 4
        ),
    }
    return _result("risk", name, est, params, metrics, cvinfo, numeric, [], Xtr, Xte, yte)


def _regression_metrics(y: Any, pred: Any) -> dict[str, float]:
    return {
        "mae": round(float(mean_absolute_error(y, pred)), 4),
        "rmse": round(float(np.sqrt(mean_squared_error(y, pred))), 4),
        "r2": round(float(r2_score(y, pred)), 4),
    }


def train_triage(df: pd.DataFrame, *, seed: int = 0, fast: bool = False) -> TrainResult:
    """Model 5: support-ticket triage. Two text classifiers (category, priority) on
    TF-IDF word uni/bi-grams; regularisation strength tuned by grid search."""
    from sklearn.feature_extraction.text import TfidfVectorizer

    X = df[["text", "length"]]
    Xtr, Xte, ctr, cte, ptr, pte = train_test_split(
        X, df["category"], df["priority"], test_size=0.2, stratify=df["category"], random_state=seed
    )
    cv = StratifiedKFold(n_splits=3 if fast else 5, shuffle=True, random_state=seed)
    grid = {"clf__C": [1.0, 4.0] if fast else [0.5, 1.0, 4.0, 10.0]}

    def text_pipe() -> Pipeline:
        return Pipeline(
            [
                (
                    "pick",
                    ColumnTransformer(
                        [("tfidf", TfidfVectorizer(ngram_range=(1, 2), min_df=2, sublinear_tf=True), "text")]
                    ),
                ),
                ("clf", LogisticRegression(max_iter=3000, class_weight="balanced")),
            ]
        )

    out: dict[str, Any] = {}
    params: dict[str, Any] = {}
    cvinfo: dict[str, Any] = {}
    metrics: dict[str, Any] = {}
    for name, ytr, yte, labels in (
        ("category", ctr, cte, sorted(df["category"].unique())),
        ("priority", ptr, pte, ["low", "normal", "high", "urgent"]),
    ):
        gs = GridSearchCV(text_pipe(), grid, cv=cv, scoring="f1_macro", n_jobs=1)
        gs.fit(Xtr, ytr)
        est = gs.best_estimator_
        pred = est.predict(Xte)
        out[name] = est
        params[name] = {k.replace("clf__", ""): _plain(v) for k, v in gs.best_params_.items()}
        cvinfo[name] = {"scoring": "f1_macro", "cv_mean": round(float(gs.best_score_), 4)}
        metrics[name] = {
            "macro_f1": round(float(f1_score(yte, pred, average="macro")), 4),
            "accuracy": round(float((pred == yte.to_numpy()).mean()), 4),
            "confusion_matrix": {"labels": labels, "matrix": confusion_matrix(yte, pred, labels=labels).tolist()},
        }
    return TrainResult(
        "triage",
        "tfidf+logistic_regression",
        out,
        params,
        metrics,
        cvinfo,
        ["text"],
        ["length"],
        [],
        len(Xtr),
        len(Xte),
        Xtr,
        Xte,
        cte,
    )


def top_terms(est: Any, k: int = 8) -> dict[str, list[str]]:
    """Explanation for the text model: the words that push most towards each class."""
    vec = est.named_steps["pick"].named_transformers_["tfidf"]
    clf = est.named_steps["clf"]
    vocab = np.array(vec.get_feature_names_out())
    return {str(c): [str(t) for t in vocab[np.argsort(clf.coef_[i])[::-1][:k]]] for i, c in enumerate(clf.classes_)}


# Same protocol as models 1-5: labelled synthetic data drawn from the documented assumptions below,
# 80/20 split, grid search on the training split only, one evaluation on the held-out split, a
# validation gate, SHA-256-checked artifact, rule-based fallback. Every output is advisory.

# ------------------------------------------------------------- model 6: grading time (TA)


# ============================================================
# MODELS: GRADING TIME, WEEK PRESSURE, EXAM SLOT TRAINING
# ============================================================

GRADING_NUMERIC: dict[str, str] = {
    "max_marks": "Maximum marks",
    "weight": "Assessment weight (% of course grade)",
    "answer_length": "Length of the submitted text (log1p characters)",
    "has_file": "A file is attached (1/0)",
    "is_late": "Submitted after the effective due date (1/0)",
    "effort_hours": "Instructor's effort estimate for the task (hours)",
}


GRADING_CATEGORICAL: dict[str, str] = {"kind": "Assessment type", "submission_type": "How work is submitted"}


GRADING_BASE_MIN = {"assignment": 12.0, "quiz": 4.0, "lab": 10.0, "project": 30.0, "presentation": 15.0, "exam": 18.0}


# ------------------------------------------------------------- model 8: week pressure (guardian)
# Deliberately built ONLY from fields a guardian may be shown (deadlines and workload level):
# no grades, no risk, no study logs, no personal effort history.
PRESSURE_FEATURES: dict[str, str] = {
    "deadlines": "Assessments due that week",
    "majors": "Major assessments (project, exam, presentation) due that week",
    "exams": "Exams that week",
    "scheduled_hours": "Estimated hours of work falling in that week",
    "courses_with_work": "Courses with work due that week",
    "busy_days": "Days that week with at least one deadline",
}


# ------------------------------------------------------------- model 9: exam slot conflict (registrar)
EXAMSLOT_NUMERIC: dict[str, str] = {
    "same_day_overlap": "Share of this exam's students with another exam the same day",
    "adjacent_day_overlap": "Share of this exam's students with an exam the day before or after",
    "week_exams": "Exams per student that week (mean)",
    "week_hours": "Scheduled hours per student that week (mean)",
    "days_to_term_end": "Days from the exam to the end of term",
}


EXAMSLOT_CATEGORICAL: dict[str, str] = {"weekday": "Day of the week"}


def grading_frame(n: int = 3000, seed: int = 29) -> pd.DataFrame:
    """Assumption: marking time grows with the type's base time, the marks available, the length of the
    answer and attached files; late work takes a little longer (penalty checks)."""
    rng = np.random.default_rng(seed)
    kind = rng.choice(KINDS, n, p=[0.35, 0.2, 0.15, 0.1, 0.08, 0.12])
    sub = np.where(
        np.isin(kind, ["presentation"]),
        "in_person",
        rng.choice(["file", "text"], n, p=[0.7, 0.3]),
    )
    max_marks = rng.choice([10, 20, 25, 50, 100], n, p=[0.15, 0.2, 0.15, 0.2, 0.3]).astype(float)
    weight = np.clip(rng.gamma(2.0, 5.0, n), 1, 40)
    chars = np.where(sub == "in_person", 0, rng.lognormal(7.0, 1.0, n))
    answer_length = np.log1p(chars)
    has_file = ((sub == "file") & (rng.random(n) < 0.95)).astype(float)
    is_late = (rng.random(n) < 0.15).astype(float)
    effort = np.array([KIND_BASE[k] for k in kind]) * rng.lognormal(0, 0.3, n)
    base = np.array([GRADING_BASE_MIN[k] for k in kind])
    minutes = (
        base * (0.5 + max_marks / 100)
        + 1.8 * np.maximum(answer_length - 5, 0)
        + 6 * has_file
        + 2.5 * is_late
        + 0.35 * effort
    )
    minutes = np.clip(minutes * rng.lognormal(0, 0.18, n), 1, 240)
    return pd.DataFrame(
        {
            "max_marks": max_marks,
            "weight": weight,
            "answer_length": answer_length,
            "has_file": has_file,
            "is_late": is_late,
            "effort_hours": effort,
            "kind": kind,
            "submission_type": sub,
            "minutes": minutes,
            "data_label": DATA_LABEL,
        }
    )


def week_pressure_frame(n: int = 3000, seed: int = 37) -> pd.DataFrame:
    """Assumption: a week is high-pressure for a student when the work actually needed exceeds the time they
    have. Part of that depends on things a guardian can't see (the student's own pace and available hours),
    so the visible fields predict it well but not perfectly."""
    rng = np.random.default_rng(seed)
    deadlines = rng.poisson(2.2, n).astype(float)
    majors = rng.binomial(deadlines.astype(int), 0.3).astype(float)
    exams = rng.binomial(majors.astype(int), 0.4).astype(float)
    hours = np.clip(4 * deadlines + 6 * majors + rng.gamma(2.0, 3.0, n), 0, 90)
    courses = np.minimum(deadlines, rng.integers(1, 6, n)).astype(float)
    busy_days = np.minimum(deadlines, rng.integers(0, 6, n)).astype(float)
    pace = rng.lognormal(0, 0.25, n)  # hidden
    available = rng.normal(20, 5, n).clip(6, 40)  # hidden
    need = hours * pace + 3 * exams + 1.5 * np.maximum(busy_days - 3, 0)
    high = (need > available + rng.normal(0, 2.5, n)).astype(int)
    return pd.DataFrame(
        {
            "deadlines": deadlines,
            "majors": majors,
            "exams": exams,
            "scheduled_hours": hours,
            "courses_with_work": courses,
            "busy_days": busy_days,
            "high_pressure": high,
            "data_label": DATA_LABEL,
        }
    )


def _binary_metrics(y: Any, prob: Any, threshold: float = 0.5) -> dict[str, float]:
    yhat = (np.asarray(prob) >= threshold).astype(int)
    pr, rc, f1, _ = precision_recall_fscore_support(y, yhat, average="binary", zero_division=0)
    return {
        "roc_auc": round(float(roc_auc_score(y, prob)), 4),
        "pr_auc": round(float(average_precision_score(y, prob)), 4),
        "precision": round(float(pr), 4),
        "recall": round(float(rc), 4),
        "f1": round(float(f1), 4),
        "brier": round(float(brier_score_loss(y, prob)), 4),
        "positive_rate": round(float(np.mean(y)), 4),
    }


def _train_classifier(
    task: str,
    df: pd.DataFrame,
    numeric: list[str],
    categorical: list[str],
    target: str,
    *,
    seed: int,
    fast: bool,
    baseline_name: str,
    baseline_fn: Any,
) -> TrainResult:
    X, y = df[numeric + categorical], df[target]
    Xtr, Xte, ytr, yte = train_test_split(X, y, test_size=0.2, stratify=y, random_state=seed)
    g = _grids(fast)
    cands = {
        "logistic_regression": (LogisticRegression(max_iter=2000), g["logreg"]),
        "hist_gradient_boosting": (HistGradientBoostingClassifier(random_state=seed), g["hgb_c"]),
    }
    cv = StratifiedKFold(n_splits=3 if fast else 5, shuffle=True, random_state=seed)
    name, est, params, cvinfo = _search(cands, numeric, categorical, Xtr, ytr, cv, "roc_auc")
    metrics: dict[str, Any] = _binary_metrics(yte, est.predict_proba(Xte)[:, 1])
    metrics["baseline"] = {"name": baseline_name, **_binary_metrics(yte, baseline_fn(Xte))}
    return _result(task, name, est, params, metrics, cvinfo, numeric, categorical, Xtr, Xte, yte)


def train_grading(df: pd.DataFrame, *, seed: int = 0, fast: bool = False) -> TrainResult:
    """Model 6 (TA): minutes to mark one submission. Baseline: median minutes for that assessment type."""
    return _train_regressor(
        "grading",
        df,
        list(GRADING_NUMERIC),
        list(GRADING_CATEGORICAL),
        "minutes",
        seed=seed,
        fast=fast,
        baseline_name="median minutes for the assessment type",
        baseline_fn=_kind_median,
    )


def train_week_pressure(df: pd.DataFrame, *, seed: int = 0, fast: bool = False) -> TrainResult:
    """Model 8 (guardian): probability that a week is high-pressure, from guardian-visible fields only.
    Baseline: the rule 'more than 20 scheduled hours'."""
    return _train_classifier(
        "week_pressure",
        df,
        list(PRESSURE_FEATURES),
        [],
        "high_pressure",
        seed=seed,
        fast=fast,
        baseline_name="rule: scheduled hours > 20",
        baseline_fn=lambda X: (X["scheduled_hours"] > 20).astype(float).to_numpy(),
    )


def train_exam_slot(df: pd.DataFrame, *, seed: int = 0, fast: bool = False) -> TrainResult:
    """Model 9 (registrar): probability that an exam on a given day causes clashes or an overloaded exam week.
    Baseline: the weighted-overlap rule used as fallback."""
    return _train_classifier(
        "exam_slot",
        df,
        list(EXAMSLOT_NUMERIC),
        list(EXAMSLOT_CATEGORICAL),
        "conflict",
        seed=seed,
        fast=fast,
        baseline_name="rule: weighted overlap score",
        baseline_fn=exam_slot_rule,
    )


# ============================================================
# MODELS: DEADLINE MISS, CLASH DAY, RESOLUTION TIME
# ============================================================

MISS_NUMERIC: dict[str, str] = {
    "days_until": "Days until the deadline",
    "est_hours": "Instructor's estimated hours",
    "weekly_load": "Estimated hours of all work due this week",
    "capacity": "Hours the student said they have per week",
    "overdue": "Overdue items right now",
    "progress": "Logged hours ÷ estimate (0-1)",
    "attendance": "Attendance in the course (%)",
}


MISS_CATEGORICAL: dict[str, str] = {"kind": "Assessment type"}


CLASHDAY_NUMERIC: dict[str, str] = {
    "due_count": "Deadlines due that day for the cohort",
    "majors_due": "Major assessments due that day",
    "exams_due": "Exams that day",
    "total_hours": "Estimated hours of work due within ±1 day",
    "week_of_term": "Week of the term",
}


CLASHDAY_CATEGORICAL: dict[str, str] = {"weekday": "Day of the week"}


RESOLUTION_NUMERIC: dict[str, str] = {
    "words": "Words in the description",
    "attachments": "Attachments",
    "prior_tickets": "Requester's earlier tickets",
    "open_queue": "Open tickets in the queue",
    "hour_created": "Hour the ticket was opened",
}


RESOLUTION_CATEGORICAL: dict[str, str] = {"category": "Ticket category", "priority": "Priority"}


CARD_LABELS: dict[str, str] = {
    **MISS_NUMERIC,
    **MISS_CATEGORICAL,
    **CLASHDAY_NUMERIC,
    **CLASHDAY_CATEGORICAL,
    **COURSEPERF_NUMERIC,
    **TICKETLOAD_NUMERIC,
    **TICKETLOAD_CATEGORICAL,
    **RESOLUTION_NUMERIC,
    **RESOLUTION_CATEGORICAL,
}


def deadline_miss_frame(n: int = 3000, seed: int = 47) -> pd.DataFrame:
    """Assumption: a deadline is missed when the work left exceeds the time left, made worse by an
    overloaded week and existing overdue work. Procrastination is hidden from the model."""
    rng = np.random.default_rng(seed)
    kind = rng.choice(KINDS, n, p=[0.3, 0.15, 0.15, 0.15, 0.1, 0.15])
    est = np.array([KIND_BASE[k] for k in kind]) * rng.lognormal(0, 0.35, n)
    days = rng.uniform(0, 14, n)
    capacity = rng.normal(20, 5, n).clip(6, 40)
    weekly = np.clip(est + rng.gamma(2.5, 5.0, n), 0, 80)
    overdue = rng.poisson(0.5, n).astype(float)
    progress = np.clip(rng.beta(2, 3, n) * np.minimum(1, (14 - days) / 10 + 0.2), 0, 1)
    attendance = rng.normal(85, 10, n).clip(30, 100)
    procrastination = rng.lognormal(0, 0.4, n)  # hidden
    left = est * (1 - progress) * procrastination
    time_left = days * capacity / 7 * np.clip(capacity / np.maximum(weekly, 1), 0.2, 1.5)
    z = 1.6 * (left - time_left) / np.maximum(est, 1) + 0.5 * overdue - 0.03 * (attendance - 85) - 1.0
    missed = (rng.random(n) < 1 / (1 + np.exp(-z))).astype(int)
    return pd.DataFrame(
        {
            "days_until": days,
            "est_hours": est,
            "weekly_load": weekly,
            "capacity": capacity,
            "overdue": overdue,
            "progress": progress,
            "attendance": attendance,
            "kind": kind,
            "missed": missed,
            "data_label": DATA_LABEL,
        }
    )


def deadline_miss_rule(X: pd.DataFrame) -> Any:
    """Fallback and baseline: little time left for the work, scaled by how much is done."""
    hours_left = X["est_hours"] * (1 - X["progress"])
    return np.clip(0.1 + 0.6 * (hours_left > X["days_until"] * 2) + 0.1 * X["overdue"], 0, 1).to_numpy()


def train_deadline_miss(df: pd.DataFrame, *, seed: int = 0, fast: bool = False) -> TrainResult:
    """Model 11 (student): probability that one assessment is missed. Baseline: the hours-left rule."""
    return _train_classifier(
        "deadline_miss",
        df,
        list(MISS_NUMERIC),
        list(MISS_CATEGORICAL),
        "missed",
        seed=seed,
        fast=fast,
        baseline_name="rule: hours left > 2 × days left",
        baseline_fn=deadline_miss_rule,
    )


def clash_day_frame(n: int = 3000, seed: int = 53) -> pd.DataFrame:
    """Assumption: a cohort day 'clashes' (many students report overload or ask for extensions) when
    several major items land together; Mondays and the last weeks of term make it worse."""
    rng = np.random.default_rng(seed)
    due = rng.poisson(1.4, n).astype(float)
    majors = rng.binomial(due.astype(int), 0.35).astype(float)
    exams = rng.binomial(majors.astype(int), 0.3).astype(float)
    hours = np.clip(5 * due + 8 * majors + rng.gamma(2, 3, n), 0, 120)
    weekday = rng.choice(SHORT_WEEKDAYS[:5], n)
    week = rng.integers(1, 16, n).astype(float)
    z = 1.3 * majors + 1.6 * exams + 0.04 * hours + 0.5 * (weekday == "Mon") + 0.08 * week - 3.6
    clash = (rng.random(n) < 1 / (1 + np.exp(-z))).astype(int)
    return pd.DataFrame(
        {
            "due_count": due,
            "majors_due": majors,
            "exams_due": exams,
            "total_hours": hours,
            "week_of_term": week,
            "weekday": weekday,
            "clash": clash,
            "data_label": DATA_LABEL,
        }
    )


def clash_day_rule(X: pd.DataFrame) -> Any:
    return np.clip(0.05 + 0.35 * X["majors_due"] + 0.3 * X["exams_due"], 0, 1).to_numpy()


def train_clash_day(df: pd.DataFrame, *, seed: int = 0, fast: bool = False) -> TrainResult:
    """Model 12 (coordinator): probability that a day becomes a deadline clash for a cohort.
    Baseline: a weighted count of majors and exams due."""
    return _train_classifier(
        "clash_day",
        df,
        list(CLASHDAY_NUMERIC),
        list(CLASHDAY_CATEGORICAL),
        "clash",
        seed=seed,
        fast=fast,
        baseline_name="rule: 0.35 × majors + 0.3 × exams",
        baseline_fn=clash_day_rule,
    )


def resolution_time_frame(n: int = 3000, seed: int = 67) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    cat = rng.choice(TRIAGE_CATEGORIES, n)
    pri = rng.choice(TRIAGE_PRIORITIES, n, p=[0.25, 0.45, 0.2, 0.1])
    words = rng.gamma(3, 25, n).clip(5, 600)
    att = rng.poisson(0.6, n).astype(float)
    prior = rng.poisson(1.2, n).astype(float)
    queue = rng.poisson(12, n).astype(float)
    hour = rng.integers(0, 24, n).astype(float)
    base = {"account": 4, "access": 6, "extension_dispute": 30, "deadline": 18, "technical": 14, "other": 10}
    speed = {"urgent": 0.35, "high": 0.6, "normal": 1.0, "low": 1.6}
    hours = (
        np.array([base[c] for c in cat])
        * np.array([speed[x] for x in pri])
        * (1 + 0.03 * queue)
        * (1 + 0.002 * words)
        * (1 + 0.25 * ((hour < 8) | (hour > 18)))
        * rng.lognormal(0, 0.35, n)
    )
    return pd.DataFrame(
        {
            "words": words,
            "attachments": att,
            "prior_tickets": prior,
            "open_queue": queue,
            "hour_created": hour,
            "category": cat,
            "priority": pri,
            "hours": hours,
            "data_label": DATA_LABEL,
        }
    )


def train_resolution_time(df: pd.DataFrame, *, seed: int = 0, fast: bool = False) -> TrainResult:
    """Model 15 (support): hours until a ticket is resolved. Baseline: median for the category."""

    def by_category(Xtr: pd.DataFrame, ytr: Any, Xte: pd.DataFrame) -> Any:
        med = pd.Series(np.asarray(ytr), index=Xtr.index).groupby(Xtr["category"]).median()
        return Xte["category"].map(med).fillna(float(np.median(ytr))).to_numpy()

    return _train_regressor(
        "resolution_time",
        df,
        list(RESOLUTION_NUMERIC),
        list(RESOLUTION_CATEGORICAL),
        "hours",
        seed=seed,
        fast=fast,
        baseline_name="median hours for the category",
        baseline_fn=by_category,
    )


# ============================================================
# REGISTRY: TRAINERS, GATES, ROLE OWNERSHIP
# ============================================================

# Plain-language names of every feature, shown with explanations.
FEATURE_LABELS: dict[str, str] = {
    **RISK_FEATURES,
    **GRADING_NUMERIC,
    **GRADING_CATEGORICAL,
    **PRESSURE_FEATURES,
    **EXAMSLOT_NUMERIC,
    **EXAMSLOT_CATEGORICAL,
    **CARD_LABELS,
}

# Task -> the role whose prediction card it feeds.
ROLE_TASKS = {
    "deadline_miss": "student",
    "grading": "instructor",
    "clash_day": "coordinator",
    "course_performance": "department_head",
    "risk": "advisor",
    "week_pressure": "parent",
    "exam_slot": "registrar",
    "ticket_load": "admin",
    "resolution_time": "support",
    "triage": "support",
}

TRAINERS = {
    "deadline_miss": train_deadline_miss,
    "grading": train_grading,
    "clash_day": train_clash_day,
    "course_performance": train_course_performance,
    "risk": train_risk,
    "week_pressure": train_week_pressure,
    "exam_slot": train_exam_slot,
    "ticket_load": train_ticket_load,
    "resolution_time": train_resolution_time,
    "triage": train_triage,
}

SYNTHETIC_FRAMES = {
    "deadline_miss": deadline_miss_frame,
    "grading": grading_frame,
    "clash_day": clash_day_frame,
    "course_performance": course_performance_frame,
    "risk": risk_frame,
    "week_pressure": week_pressure_frame,
    "exam_slot": exam_slot_frame,
    "ticket_load": ticket_load_frame,
    "resolution_time": resolution_time_frame,
    "triage": triage_frame,
}

SCORING: dict[str, str] = {
    "deadline_miss": "roc_auc",
    "grading": "neg_mean_absolute_error",
    "clash_day": "roc_auc",
    "course_performance": "neg_mean_absolute_error",
    "risk": "f1_macro",
    "week_pressure": "roc_auc",
    "exam_slot": "roc_auc",
    "ticket_load": "neg_mean_absolute_error",
    "resolution_time": "neg_mean_absolute_error",
}

# Minimum held-out quality before a version may be activated (validation gate).
GATES: dict[str, list[tuple[str, str, float]]] = {
    "risk": [("macro_f1", ">=", 0.60), ("roc_auc_ovr_macro", ">=", 0.75)],
    "triage": [("category.macro_f1", ">=", 0.70), ("priority.macro_f1", ">=", 0.55)],
    "grading": [("r2", ">=", 0.40), ("mae", "<ref", 0.0)],
    "week_pressure": [("roc_auc", ">=", 0.75), ("roc_auc", ">ref", 0.0)],
    "exam_slot": [("roc_auc", ">=", 0.75), ("roc_auc", ">ref", 0.0)],
    "deadline_miss": [("roc_auc", ">=", 0.75), ("roc_auc", ">ref", 0.0)],
    "clash_day": [("roc_auc", ">=", 0.75), ("roc_auc", ">ref", 0.0)],
    "course_performance": [("r2", ">=", 0.40), ("mae", "<ref", 0.0)],
    # Daily counts are Poisson-noisy, which caps R2; the deciding test is beating the seasonal-naive forecast.
    "ticket_load": [("r2", ">=", 0.20), ("mae", "<ref", 0.0)],
    "resolution_time": [("r2", ">=", 0.30), ("mae", "<ref", 0.0)],
}


def _metric(metrics: dict[str, Any], path: str) -> float:
    current: Any = metrics
    for part in path.split("."):
        current = current[part]
    return float(current)


def gate_failures(task: str, metrics: dict[str, Any]) -> list[str]:
    """Reasons a version may not be activated (empty when every gate passes)."""
    out = []
    for path, op, threshold in GATES[task]:
        value = _metric(metrics, path)
        if op == ">=" and value < threshold:
            out.append(f"{path} = {value:.3f} is below {threshold:.2f}")
        elif (op == "<ref" and value >= (base := _metric(metrics, "baseline." + path))) or (
            op == ">ref" and value <= (base := _metric(metrics, "baseline." + path))
        ):
            out.append(f"{path} = {value:.3f} does not beat the baseline ({base:.3f})")
    return out


# ==================================================================================================
# The prediction models: which version is active, scoring with it, training and activating (feature
# 32).
# ==================================================================================================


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
        return version, load_model(version.artifact_path, version.artifact_sha256)
    except (OSError, ArtifactIntegrityError) as exc:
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
    for task in TRAINERS:
        model, newest, role = provenance(db, task), latest.get(task), ROLE_TASKS[task]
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
    for task in TRAINERS:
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
    audit(db, p, "ml.training_requested", "config", "Model retraining requested", meta={"tasks": list(TRAINERS)})
    return {"ok": True, "requestedAt": iso(now), "jobs": jobs}


def activate_models(db: Session, tasks: list[str] | None = None, actor_id: uuid.UUID | None = None) -> dict[str, int]:
    """Operator command (python -m scripts.activate_models): activate the newest candidate of each task that
    passed its gates and whose artifact still verifies. The previous active version is retired. Tasks without
    such a candidate are left alone, so their cards keep the rule fallback. Returns {task: activated version}."""
    out: dict[str, int] = {}
    for task in tasks or list(TRAINERS):
        candidate = db.scalar(
            select(ModelVersion)
            .where(ModelVersion.task == task, ModelVersion.status == "candidate")
            .order_by(ModelVersion.version.desc())
            .limit(1)
        )
        if candidate is None or not (candidate.metrics or {}).get("gate_passed"):
            continue
        try:
            load_model(candidate.artifact_path, candidate.artifact_sha256)
        except (ArtifactIntegrityError, OSError):  # a missing or tampered artifact is never activated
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
    result = TRAINERS[task](SYNTHETIC_FRAMES[task](rows, seed), seed=seed, fast=fast)
    if task == "triage":
        importances: dict[str, float] = {}
        result.metrics["top_terms"] = {k: top_terms(est) for k, est in result.estimator.items()}
    else:
        importances = global_importance(result.estimator, result.X_test, result.y_test, SCORING[task], seed)
    version = (db.scalar(select(func.max(ModelVersion.version)).where(ModelVersion.task == task)) or 0) + 1
    artifact = {
        "task": task,
        "estimator": result.estimator,
        "features": result.feature_names,
        "numeric": result.numeric,
        "categorical": result.categorical,
        "baseline_values": baselines(result.X_train, result.numeric, result.categorical),
    }
    path, digest = save_model(task, version, artifact)
    failures = gate_failures(task, result.metrics)
    model = ModelVersion(
        task=task,
        version=version,
        algorithm=result.algorithm,
        params=result.params,
        metrics={**result.metrics, "gate_failures": failures, "gate_passed": not failures},
        cv=result.cv,
        feature_names=result.feature_names,
        importances=importances,
        baseline=baseline(result.X_train, result.numeric),
        training_rows=result.train_rows,
        test_rows=result.test_rows,
        data_label=DATA_LABEL,
        artifact_path=path,
        artifact_sha256=digest,
        status="candidate",
        trained_by=actor_id,
        notes=f"seed={seed} rows={rows} fast={fast}",
    )
    db.add(model)
    db.flush()
    return model


# ==================================================================================================
# The prediction card of each role (feature 32). Every card has rules to fall back on while no model
# is active.
# ==================================================================================================


# Role -> the model behind its prediction card (super administrators use the admin card).
ROLE_MODEL_TASK = {
    "student": "deadline_miss",
    "instructor": "grading",
    "teaching_assistant": "grading",
    "coordinator": "clash_day",
    "department_head": "course_performance",
    "advisor": "risk",
    "parent": "week_pressure",
    "registrar": "exam_slot",
    "admin": "ticket_load",
    "support": "resolution_time",
}
ML_DISCLAIMER = (
    "Advisory only. Trained on synthetic development data; accuracy on real students has not been evaluated. "
    "It never decides grades, deadlines, discipline or eligibility."
)
RULE_DISCLAIMER = "Rule-based fallback (no validated model is active). Advisory only."


def grading_features(a: Assessment, s: Submission) -> dict[str, Any]:
    return {
        "max_marks": float(a.max_marks),
        "weight": float(a.weight),
        "answer_length": math.log1p(len(s.body or "")),
        "has_file": 1.0 if s.file_id else 0.0,
        "is_late": 1.0 if s.is_late else 0.0,
        "effort_hours": float(a.estimated_effort_hours),
        "kind": a.kind,
        "submission_type": a.submission_type,
    }


def grading_rule(f: dict[str, Any]) -> float:
    return GRADING_BASE_MIN.get(str(f["kind"]), 12.0) * (0.5 + f["max_marks"] / 100) + 6 * f["has_file"]


def week_pressure_features(db: Session, student: User, week: date) -> dict[str, Any]:
    tz = zone(student.timezone)
    start = local_midnight(week, tz)
    items = student_work_items(db, [student], start - timedelta(days=1), start + timedelta(days=7))[student.id]
    in_week = [i for i in items if start <= i.due_at < start + timedelta(days=7)]
    return {
        "deadlines": float(len(in_week)),
        "majors": float(sum(i.major for i in in_week)),
        "exams": float(sum(i.kind == "exam" for i in in_week)),
        "scheduled_hours": float(week_summary(db, student, week, items)["hours"]),
        "courses_with_work": float(len({i.course_code for i in in_week})),
        "busy_days": float(len({i.due_at.astimezone(tz).date() for i in in_week})),
    }


def week_pressure_rule(f: dict[str, Any]) -> float:
    return min(1.0, f["scheduled_hours"] / 30 + 0.1 * f["exams"])


def exam_calendar(db: Session, institution_id: uuid.UUID, tz: Any, first: date, last: date) -> list[dict[str, Any]]:
    """Exams between two local dates (scheduled sitting time, else due date) with their enrolled students."""
    rows = db.execute(
        join_section_course(
            select(Assessment, ExamSession.starts_at).outerjoin(ExamSession, ExamSession.assessment_id == Assessment.id)
        ).where(Course.institution_id == institution_id, Assessment.kind == "exam", Assessment.canceled_at.is_(None))
    ).all()
    members: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    if rows:
        for sid, student in db.execute(
            select(Enrollment.section_id, Enrollment.student_id).where(
                Enrollment.section_id.in_({a.section_id for a, _ in rows}), Enrollment.status == "active"
            )
        ):
            members[sid].add(student)
    out = []
    for a, starts in rows:
        day = (starts or a.due_at).astimezone(tz).date()
        if first <= day <= last:
            out.append({"a": a, "day": day, "starts": starts, "students": members[a.section_id]})
    return out


def exam_slot_features(exam: dict[str, Any], calendar: list[dict[str, Any]], term_end: date | None) -> dict[str, Any]:
    students, day = exam["students"], exam["day"]
    n = len(students) or 1
    others = [e for e in calendar if e["a"].id != exam["a"].id and e["students"] & students]
    same = set().union(*[e["students"] & students for e in others if e["day"] == day]) if others else set()
    near = (
        set().union(*[e["students"] & students for e in others if abs((e["day"] - day).days) == 1]) if others else set()
    )
    week_count = sum(len(e["students"] & students) for e in others if week_start(e["day"]) == week_start(day))
    return {
        "same_day_overlap": len(same) / n,
        "adjacent_day_overlap": len(near) / n,
        "week_exams": 1 + week_count / n,
        "week_hours": 0.0,
        "days_to_term_end": float((term_end - day).days) if term_end else float("nan"),
        "weekday": SHORT_WEEKDAYS[day.weekday()],
    }


def _band3(p: float) -> str:
    return "high" if p >= 0.5 else "medium" if p >= 0.25 else "low"


def _predict_student(db: Session, p: Principal) -> dict[str, Any]:
    """Miss risk of each pending assignment, from time left, effort, load, overdue work, progress and attendance."""
    now, me = utcnow(), p.user
    cards = my_assignments(db, p)
    pending = [c for c in cards if c["status"] == "pending" and c["state"] == "published"]
    overdue = sum(1 for c in cards if c["status"] == "overdue")
    items = student_work_items(db, [me], now - timedelta(days=8), now + timedelta(days=8), include_submitted=False)[
        me.id
    ]
    week = week_summary(db, me, now.astimezone(zone(me.timezone)).date(), items)
    available = (me.preferences.available_hours_per_week if me.preferences else 0) or 20.0
    logged = dict(
        db.execute(
            select(TimeEntry.assessment_id, func.sum(TimeEntry.accumulated_seconds))
            .where(TimeEntry.student_id == me.id)
            .group_by(TimeEntry.assessment_id)
        )
        .tuples()
        .all()
    )
    present = func.count().filter(AttendanceRecord.status.in_(("present", "late", "excused")))
    attendance = {
        sid: 100.0 * ok / total
        for sid, total, ok in db.execute(
            select(AttendanceRecord.section_id, func.count(), present)
            .where(AttendanceRecord.student_id == me.id)
            .group_by(AttendanceRecord.section_id)
        )
        if total
    }
    kinds = (
        dict(
            db.execute(
                select(Assessment.id, Assessment.kind).where(Assessment.id.in_([uuid.UUID(c["id"]) for c in pending]))
            )
            .tuples()
            .all()
        )
        if pending
        else {}
    )
    features = [
        {
            "days_until": max(0.0, (datetime.fromisoformat(c["dueAt"]) - now).total_seconds() / 86400),
            "est_hours": c["estimatedHours"] or 1.0,
            "weekly_load": float(week["hours"]),
            "capacity": float(available),
            "overdue": float(overdue),
            "progress": min(1.0, (logged.get(uuid.UUID(c["id"])) or 0) / 3600 / (c["estimatedHours"] or 1.0)),
            "attendance": attendance.get(uuid.UUID(c["courseId"]), 85.0),
            "kind": kinds.get(uuid.UUID(c["id"]), "assignment"),
        }
        for c in pending
    ]
    risks = model_scores(db, "deadline_miss", features, lambda f: float(deadline_miss_rule(pd.DataFrame([f]))[0]))
    at_risk = sorted(
        (
            {
                "assignmentId": c["id"],
                "title": c["title"],
                "courseCode": c["courseCode"],
                "dueAt": c["dueAt"],
                "missRisk": round(r, 3),
            }
            for c, r in zip(pending, risks, strict=True)
        ),
        key=lambda r: -r["missRisk"],
    )
    overall = round(max((r["missRisk"] for r in sorted(at_risk, key=lambda r: r["dueAt"])[:3]), default=0.0), 3)
    top = at_risk[0] if at_risk else None
    return {
        "overallMissRisk": overall,
        "riskBand": _band3(overall),
        "assignmentsAtRisk": at_risk[:8],
        "recommendedDailyHours": round(float(week["hours"]) / 7, 1),
        "summary": f"{top['title']} has the highest miss risk ({round(top['missRisk'] * 100)}%). Start it first."
        if top and top["missRisk"] >= 0.25
        else "No upcoming deadline looks likely to be missed.",
    }


def _predict_grader(db: Session, p: Principal) -> dict[str, Any]:
    queue = [g for g in grading_queue(db, p) if g["status"] == "ungraded"][:60]
    ids = [uuid.UUID(g["submissionId"]) for g in queue]
    rows = (
        {
            s.id: (s, a)
            for s, a in db.execute(
                select(Submission, Assessment)
                .join(Assessment, Assessment.id == Submission.assessment_id)
                .where(Submission.id.in_(ids))
            )
        }
        if ids
        else {}
    )
    minutes = model_scores(db, "grading", [grading_features(rows[i][1], rows[i][0]) for i in ids], grading_rule)
    items = sorted(
        ({**g, "predictedMinutes": round(m)} for g, m in zip(queue, minutes, strict=True)),
        key=lambda g: -g["predictedMinutes"],
    )
    risky = []
    if p.holds("risk.read") or p.holds("student.read_assigned"):
        risky = [
            {"id": r["id"], "name": r["name"], "riskLevel": r["riskLevel"]}
            for r in students_at_risk(db, p)
            if r["riskLevel"] in ("high", "critical")
        ]
    total = round(sum(minutes) / 60, 1)
    return {
        "gradingQueue": items,
        "totalGradingHours": total,
        "atRiskStudents": risky,
        "summary": f"About {total} h of marking for {len(items)} ungraded submissions."
        if items
        else "Nothing waiting to be graded.",
    }


def _predict_coordinator(db: Session, p: Principal) -> dict[str, Any]:
    """Chance each of the next 14 days becomes a clash day for the cohort."""
    sections = coordinated_sections(db, p)
    tz = zone(p.user.timezone)
    today = utcnow().astimezone(tz).date()
    term = current_term(db, p.institution_id)
    min_weight = float(get_setting(db, p.institution_id, "clash.major_weight_min"))
    start = local_midnight(today, tz)
    due = [a for a, _ in deadlines_in(db, sections, start - timedelta(days=1), start + timedelta(days=15))]
    days = [today + timedelta(days=k) for k in range(14)]
    features: list[dict[str, Any]] = []
    for d in days:
        same = [a for a in due if a.due_at.astimezone(tz).date() == d]
        near = [a for a in due if abs((a.due_at.astimezone(tz).date() - d).days) <= 1]
        features.append(
            {
                "due_count": float(len(same)),
                "majors_due": float(sum(float(a.weight) >= min_weight for a in same)),
                "exams_due": float(sum(a.kind == "exam" for a in same)),
                "total_hours": float(sum(a.estimated_effort_hours for a in near)),
                "week_of_term": float((d - term.start_date).days // 7 + 1) if term else 8.0,
                "weekday": SHORT_WEEKDAYS[d.weekday()],
            }
        )
    chances = model_scores(db, "clash_day", features, lambda f: float(clash_day_rule(pd.DataFrame([f]))[0]))
    forecast = [
        {
            "date": d.isoformat(),
            "clashProbability": round(c, 3),
            "deadlines": int(f["due_count"]),
            "band": "critical" if c >= 0.75 else "high" if c >= 0.5 else "medium" if c >= 0.25 else "low",
        }
        for d, f, c in zip(days, features, chances, strict=True)
    ]
    high = [x for x in forecast if x["band"] in ("high", "critical")]
    return {
        "clashForecast": forecast,
        "highRiskDays": high,
        "summary": f"{len(high)} day(s) in the next two weeks are likely to overload the cohort."
        if high
        else "No high-risk clash days in the next two weeks.",
    }


def _predict_head(db: Session, p: Principal) -> dict[str, Any]:
    """End-of-term average per course in the department."""
    p.need("analytics.read")
    rows = department_performance(db, p)
    sections = {
        s.course.code: s
        for s in db.scalars(
            select(Section)
            .where(Section.id.in_(scoped_sections(db, p, "analytics.read")))
            .options(selectinload(Section.course))
        )
    }
    features = [
        {
            "prior_avg": r["avgScore"] or 70.0,
            "late_rate": 0.0,
            "missing_rate": 1 - r["completion"] / 100,
            "weekly_hours": 9.0,
            "attendance": 85.0,
            "class_size": float(len(students_in_sections(db, [sections[r["code"]].id]))),
        }
        for r in rows
    ]
    predicted = model_scores(db, "course_performance", features, lambda f: f["prior_avg"])
    out = sorted(
        (
            {
                "courseCode": r["code"],
                "courseName": r["name"],
                "predictedAverage": round(v, 1),
                "currentAverage": round(f["prior_avg"], 1),
                "predictedCompletion": round(r["completion"]),
                "predictedAtRiskShare": round(r["atRisk"] / max(1, f["class_size"]), 3),
            }
            for r, f, v in zip(rows, features, predicted, strict=True)
        ),
        key=lambda c: c["predictedAverage"],
    )
    low = out[0] if out else None
    return {
        "courseForecasts": out,
        "summary": f"{low['courseCode']} is forecast lowest at {low['predictedAverage']}% "
        f"(now {low['currentAverage']}%)."
        if low
        else "No courses in scope.",
    }


def _predict_advisor(db: Session, p: Principal) -> dict[str, Any]:
    rows = [
        {
            "id": r["id"],
            "name": r["name"],
            "successProbability": r["successProbability"],
            "priorityScore": round(min(1.0, r["priorityScore"] / 100), 2),
            "riskLevel": r["riskLevel"],
            "reasons": r["reasons"],
        }
        for r in advisees(db, p)
    ]
    urgent = [r for r in rows if r["priorityScore"] >= 0.5]
    return {
        "interventionList": rows,
        "avgSuccessProbability": round(sum(r["successProbability"] for r in rows) / len(rows), 2) if rows else None,
        "summary": f"{len(urgent)} advisee(s) to contact first." if urgent else "No advisee needs urgent contact.",
    }


def _predict_parent(db: Session, p: Principal) -> dict[str, Any]:
    p.need("guardian.read_linked")
    student_id = db.scalar(
        select(GuardianLink.student_id).where(GuardianLink.guardian_id == p.id, GuardianLink.status == "active")
    )
    student = db.get(User, student_id) if student_id else None
    if student is None or "workload_level" not in (guardian_fields(db, p, student.id) or set()):
        return {
            "stressIndex": None,
            "band": "low",
            "drivers": {},
            "summary": "The student hasn't shared their workload level.",
        }
    features = week_pressure_features(db, student, week_start(utcnow().astimezone(zone(student.timezone)).date()))
    index = round(model_scores(db, "week_pressure", [features], week_pressure_rule)[0] * 100)
    return {
        "stressIndex": index,
        "band": "high" if index >= 66 else "medium" if index >= 40 else "low",
        "drivers": {
            "weeklyLoad": round(features["scheduled_hours"], 1),
            "overdue": 0,
            "upcomingExams": int(features["exams"]),
            "deadlines": int(features["deadlines"]),
        },
        "summary": "A heavy week: check in about planning." if index >= 66 else "A manageable week.",
    }


def _predict_registrar(db: Session, p: Principal) -> dict[str, Any]:
    p.require("exam.read")
    tz = zone(institution_timezone(db, p.institution_id))
    today = utcnow().astimezone(tz).date()
    calendar = exam_calendar(db, p.institution_id, tz, today - timedelta(days=7), today + timedelta(days=75))
    term = current_term(db, p.institution_id)
    upcoming = sorted((e for e in calendar if e["day"] >= today), key=lambda e: e["day"])[:12]
    risks = model_scores(
        db,
        "exam_slot",
        [exam_slot_features(e, calendar, term.end_date if term else None) for e in upcoming],
        lambda f: float(exam_slot_rule(pd.DataFrame([f]))[0]),
    )
    codes = (
        dict(
            db.execute(
                select(Section.id, Course.code)
                .join(Course, Course.id == Section.course_id)
                .where(Section.id.in_({e["a"].section_id for e in upcoming}))
            )
            .tuples()
            .all()
        )
        if upcoming
        else {}
    )
    out = sorted(
        (
            {
                "examId": str(e["a"].id),
                "courseCode": codes.get(e["a"].section_id, ""),
                "date": e["day"].isoformat(),
                "startTime": f"{e['starts'].astimezone(tz):%H:%M}" if e["starts"] else "",
                "conflictRisk": round(r, 3),
                "sameDayExams": sum(
                    1
                    for o in calendar
                    if o["day"] == e["day"] and o["a"].id != e["a"].id and o["students"] & e["students"]
                ),
            }
            for e, r in zip(upcoming, risks, strict=True)
        ),
        key=lambda s: -s["conflictRisk"],
    )
    risky = [s for s in out if s["conflictRisk"] >= 0.5]
    return {
        "slotRisks": out,
        "summary": f"{len(risky)} exam(s) likely to clash for shared students."
        if risky
        else "No exam looks likely to clash.",
    }


def _predict_admin(db: Session, p: Principal) -> dict[str, Any]:
    """Support tickets per day for the next week (recursive one-step forecast) and today's anomaly score."""
    p.require("user.manage")
    tz = zone(p.user.timezone)
    today = utcnow().astimezone(tz).date()
    counts: dict[date, float] = defaultdict(float)
    for (created,) in db.execute(
        select(SupportTicket.created_at).where(
            SupportTicket.institution_id == p.institution_id,
            SupportTicket.created_at >= local_midnight(today - timedelta(days=14), tz),
        )
    ):
        counts[created.astimezone(tz).date()] += 1
    history = {today - timedelta(days=k): counts[today - timedelta(days=k)] for k in range(1, 15)}
    active = float(
        db.scalar(
            select(func.count()).where(
                User.institution_id == p.institution_id, User.last_active_at >= utcnow() - timedelta(days=1)
            )
        )
        or 0
    )
    sections = list(
        db.scalars(
            select(Section.id)
            .join(Course, Course.id == Section.course_id)
            .where(Course.institution_id == p.institution_id)
        )
    )
    upcoming = (
        [
            a.due_at.astimezone(tz).date()
            for a, _ in deadlines_in(
                db, sections, local_midnight(today, tz), local_midnight(today + timedelta(days=9), tz)
            )
        ]
        if sections
        else []
    )
    first = min(history)
    forecast: list[dict[str, Any]] = []
    for k in range(7):
        d = today + timedelta(days=k)
        features = {
            "day_index": float((d - first).days + 700),
            "deadlines_next_2d": float(sum(d <= x <= d + timedelta(days=1) for x in upcoming)),
            "exam_week": 0.0,
            "active_users": active,
            "lag_1": history.get(d - timedelta(days=1), 0.0),
            "lag_7": history.get(d - timedelta(days=7), 0.0),
            "weekday": SHORT_WEEKDAYS[d.weekday()],
        }
        history[d] = model_scores(db, "ticket_load", [features], lambda f: f["lag_7"])[0]
        forecast.append({"date": d.isoformat(), "predictedTickets": round(history[d], 1)})
    past = [history[today - timedelta(days=k)] for k in range(1, 15)]
    spread = statistics.pstdev(past) or 1.0
    z = round((counts[today] - statistics.fmean(past)) / spread, 2)
    total = round(sum(x["predictedTickets"] for x in forecast))
    return {
        "ticketForecast": forecast,
        "weeklyTotal": total,
        "anomalyZScore": z,
        "anomaly": abs(z) >= 2,
        "summary": f"About {total} tickets expected this week.",
    }


def _predict_support(db: Session, p: Principal) -> dict[str, Any]:
    p.require("support.read")
    open_tickets = list(
        db.scalars(
            select(SupportTicket)
            .where(SupportTicket.institution_id == p.institution_id, SupportTicket.status.in_(OPEN_TICKET_STATES))
            .limit(40)
        )
    )
    history = (
        dict(
            db.execute(
                select(SupportTicket.requester_id, func.count())
                .where(SupportTicket.requester_id.in_({t.requester_id for t in open_tickets}))
                .group_by(SupportTicket.requester_id)
            )
            .tuples()
            .all()
        )
        if open_tickets
        else {}
    )
    features = [
        {
            "words": float(len((t.description or "").split())),
            "attachments": 0.0,
            "prior_tickets": float(history.get(t.requester_id, 1) - 1),
            "open_queue": float(len(open_tickets)),
            "hour_created": float(t.created_at.hour),
            "category": t.category if t.category in TRIAGE_CATEGORIES else "other",
            "priority": t.priority if t.priority in TRIAGE_PRIORITIES else "normal",
        }
        for t in open_tickets
    ]
    base = {"account": 4, "access": 6, "extension_dispute": 30, "deadline": 18, "technical": 14, "other": 10}
    hours = model_scores(db, "resolution_time", features, lambda f: base.get(f["category"], 10))
    rows = []
    for t, hrs in zip(open_tickets, hours, strict=True):
        suggestion = triage_suggestion(db, t.subject, t.description)
        rows.append(
            {
                "ticketId": str(t.id),
                "subject": t.subject,
                "predictedResolutionHours": round(hrs, 1),
                "escalationProbability": {"urgent": 0.85, "high": 0.6, "normal": 0.3, "low": 0.1}.get(
                    suggestion["priority"] or t.priority, 0.3
                ),
                "suggestedPriority": suggestion["priority"],
                "suggestedCategory": suggestion["category"],
            }
        )
    rows.sort(key=lambda r: -r["escalationProbability"])
    return {
        "triage": rows,
        "summary": f"{len(rows)} open tickets; the slowest is expected to take ~{max(hours):.0f} h."
        if rows
        else "The queue is empty.",
    }


ROLE_PREDICTORS = {
    "student": _predict_student,
    "instructor": _predict_grader,
    "teaching_assistant": _predict_grader,
    "coordinator": _predict_coordinator,
    "department_head": _predict_head,
    "advisor": _predict_advisor,
    "parent": _predict_parent,
    "registrar": _predict_registrar,
    "admin": _predict_admin,
    "support": _predict_support,
}


def role_predictions(db: Session, p: Principal, role: str) -> dict[str, Any]:
    """A role's prediction card: the active model when one is validated and activated, otherwise its rules."""
    role = "admin" if role == "superadmin" else role
    if role not in ROLE_PREDICTORS:
        raise NotFound()
    held = p.role_keys | ({"admin"} if "superadmin" in p.role_keys else set())
    if role not in held and not p.has("ml.read"):
        raise PermissionDenied("This prediction belongs to a role you don't hold.")
    predictions = ROLE_PREDICTORS[role](db, p)
    model = provenance(db, ROLE_MODEL_TASK[role])
    predictions["disclaimer"] = ML_DISCLAIMER if model["method"] == "ml" else RULE_DISCLAIMER
    return {"role": role, "generatedAt": iso(utcnow()), "model": model, "predictions": predictions}


# ==================================================================================================
# Questions about a prediction card, answered only from the data on that card (feature 32).
# ==================================================================================================


CHAT_MAX_ANSWER = 2400
CHAT_MAX_LIST = 15
CHAT_HISTORY = 10
_CHAT_DROP = {
    "assignmentId",
    "submissionId",
    "studentId",
    "examId",
    "ticketId",
    "fileId",
    "id",
    "canGrade",
    "disclaimer",
    "waiverReason",
    "note",
    "feedback",
    "marks",
    "adjustedMarks",
    "gradedAt",
}
_EXPLAIN = re.compile(
    r"\b(why|how|explain|work|works|model|method|accura\w*|trust|calculat\w*|estimat\w*|drive\w*|based)\b", re.I
)
_TOP = re.compile(
    r"\b(first|priorit\w*|top|most|highest|lowest|worst|longest|busiest|urgent|focus|start|riskiest|contact)\b", re.I
)
_AMOUNT = re.compile(r"\bhow (long|many|much|busy|bad|stressful)\b|\b(total|expect\w*)\b", re.I)
_LIST = re.compile(r"\b(list|all|show|which|compare|every|any)\b", re.I)


def _pct(x: Any) -> str:
    return f"{round(float(x or 0) * 100)}%"


def _day(value: Any) -> str:
    try:
        return datetime.fromisoformat(str(value)).strftime("%a %d %b")
    except ValueError:
        return str(value)


@dataclass(frozen=True)
class ChatSpec:
    """How to read one role's prediction payload for rule-based answers and suggested questions."""

    items: str | None
    sort: Callable[[dict[str, Any]], Any]
    line: Callable[[dict[str, Any]], str]
    noun: str
    questions: list[str]
    note: Callable[[dict[str, Any]], str] | None = None
    key: Callable[[dict[str, Any]], str] | None = None  # the row's name, so a question can ask about one item
    personal: Callable[[dict[str, Any]], str] | None = None  # a suggested question about the top item


CHAT_SPECS: dict[str, ChatSpec] = {
    "student": ChatSpec(
        "assignmentsAtRisk",
        lambda r: -float(r.get("missRisk") or 0),
        lambda r: f"{r['title']} ({r['courseCode']}): {_pct(r.get('missRisk'))} miss risk, due {_day(r.get('dueAt'))}",
        "assignments",
        ["Which assignment should I start first?", "Why is my miss risk high?", "How many hours a day should I study?"],
        lambda p: f"Suggested study time: about {p.get('recommendedDailyHours')} h a day.",
    ),
    "instructor": ChatSpec(
        "gradingQueue",
        lambda r: (0 if r.get("late") else 1, str(r.get("submittedAt") or "")),
        lambda r: (
            f"{r['assignmentTitle']} by {r.get('studentName', 'a student')} ({r['courseCode']}): about "
            f"{r.get('predictedMinutes')} min{', submitted late' if r.get('late') else ''}"
        ),
        "submissions",
        [
            "How long will my grading queue take?",
            "Which submissions should I mark first?",
            "How is grading time estimated?",
        ],
        lambda p: f"Total estimated marking time: about {p.get('totalGradingHours')} h.",
    ),
    "coordinator": ChatSpec(
        "clashForecast",
        lambda r: -float(r.get("clashProbability") or 0),
        lambda r: (
            f"{_day(r.get('date'))}: {_pct(r.get('clashProbability'))} clash chance, {r.get('deadlines')} deadline(s)"
        ),
        "days",
        [
            "Which days are most likely to have clashes?",
            "Are there any high-risk days?",
            "How does the clash forecast work?",
        ],
    ),
    "department_head": ChatSpec(
        "courseForecasts",
        lambda r: float(r.get("predictedAverage") or 0),
        lambda r: (
            f"{r['courseCode']} {r.get('courseName', '')}: forecast average {r.get('predictedAverage')}% (now "
            f"{r.get('currentAverage')}%), completion {r.get('predictedCompletion')}%"
        ),
        "courses",
        ["Which course is forecast to do worst?", "Compare the course forecasts", "What drives the forecast?"],
    ),
    "advisor": ChatSpec(
        "interventionList",
        lambda r: -float(r.get("priorityScore") or 0),
        lambda r: (
            f"{r.get('name', 'An advisee')}: {_pct(r.get('successProbability'))} success chance, {r.get('riskLevel')}"
            + (f" ({'; '.join(r.get('reasons') or [])})" if r.get("reasons") else "")
        ),
        "advisees",
        ["Who should I contact first?", "Why is this advisee flagged?", "How is the success probability worked out?"],
        lambda p: f"Average success probability across the list: {_pct(p.get('avgSuccessProbability'))}.",
    ),
    "parent": ChatSpec(
        None,
        lambda r: 0.0,
        lambda r: "",
        "drivers",
        ["Is this a stressful week?", "What is driving the stress index?", "How can I help this week?"],
        lambda p: (
            f"Stress index {p.get('stressIndex')}/100 ({p.get('band')}). Drivers: "
            f"{(p.get('drivers') or {}).get('weeklyLoad')} h of planned work, "
            f"{(p.get('drivers') or {}).get('deadlines')} deadline(s), "
            f"{(p.get('drivers') or {}).get('upcomingExams')} upcoming exam(s)."
        ),
    ),
    "registrar": ChatSpec(
        "slotRisks",
        lambda r: -float(r.get("conflictRisk") or 0),
        lambda r: (
            f"{r['courseCode']} exam on {_day(r.get('date'))} at {r.get('startTime')}: "
            f"{_pct(r.get('conflictRisk'))} conflict risk"
        ),
        "exam slots",
        ["Which exam slot is most at risk?", "Are any exams likely to clash?", "How is conflict risk calculated?"],
    ),
    "admin": ChatSpec(
        "ticketForecast",
        lambda r: -float(r.get("predictedTickets") or 0),
        lambda r: f"{_day(r.get('date'))}: about {r.get('predictedTickets')} ticket(s)",
        "days",
        ["How many support tickets should we expect?", "Which day will be busiest?", "Is the ticket volume unusual?"],
        lambda p: (
            f"About {p.get('weeklyTotal')} tickets expected this week"
            + (" — unusually high." if p.get("anomaly") else ", within the normal range.")
        ),
    ),
    "support": ChatSpec(
        "triage",
        lambda r: -float(r.get("predictedResolutionHours") or 0),
        lambda r: (
            f"{r.get('subject')}: about {r.get('predictedResolutionHours')} h to resolve, "
            f"{_pct(r.get('escalationProbability'))} escalation chance, suggested priority {r.get('suggestedPriority')}"
        ),
        "tickets",
        ["Which ticket will take longest?", "Which tickets might escalate?", "How are resolution times estimated?"],
    ),
}
_CHAT_ITEMS: dict[str, tuple[Callable[[dict[str, Any]], str], Callable[[dict[str, Any]], str]]] = {
    # role: (the row's name, a question about the top row)
    "student": (lambda r: str(r.get("title") or ""), lambda r: f"How risky is {r['title']}?"),
    "instructor": (
        lambda r: str(r.get("studentName") or ""),
        lambda r: f"How long will {r['studentName']}'s {r['assignmentTitle']} take to mark?",
    ),
    "coordinator": (lambda r: _day(r.get("date")), lambda r: f"What's happening on {_day(r.get('date'))}?"),
    "department_head": (lambda r: str(r.get("courseCode") or ""), lambda r: f"How is {r['courseCode']} doing?"),
    "advisor": (lambda r: str(r.get("name") or ""), lambda r: f"How is {r['name']} doing?"),
    "registrar": (lambda r: str(r.get("courseCode") or ""), lambda r: f"Is the {r['courseCode']} exam slot safe?"),
    "admin": (lambda r: _day(r.get("date")), lambda r: f"What should we expect on {_day(r.get('date'))}?"),
    "support": (lambda r: str(r.get("subject") or ""), lambda r: f'What should I know about "{r["subject"]}"?'),
}
for _role, (_key, _personal) in _CHAT_ITEMS.items():
    CHAT_SPECS[_role] = dataclasses.replace(CHAT_SPECS[_role], key=_key, personal=_personal)
CHAT_SPECS["teaching_assistant"] = CHAT_SPECS["instructor"]
CHAT_SPECS["superadmin"] = CHAT_SPECS["admin"]

# Suggested questions per role (each phrased so the built-in answers handle it). The teaching assistant and the
# super administrator read the instructor's and the administrator's forecasts, but ask their own questions.
CHAT_QUESTIONS: dict[str, list[str]] = {
    "student": [
        "Which assignment should I start first?",
        "How much should I study each day?",
        "List everything at risk",
        "How does the miss-risk model work?",
    ],
    "instructor": [
        "Which submissions should I mark first?",
        "How long will my grading queue take?",
        "Show the late submissions",
        "How is grading time estimated?",
    ],
    "teaching_assistant": [
        "What should I grade first today?",
        "How many hours of marking are waiting?",
        "Show my whole grading queue",
        "How are marking times predicted?",
    ],
    "coordinator": [
        "Which day is the riskiest for clashes?",
        "Show every day in the forecast",
        "How many clash days should we expect?",
        "How does the clash forecast work?",
    ],
    "department_head": [
        "Which course is forecast to do worst?",
        "Compare all course forecasts",
        "What drives the forecast?",
    ],
    "advisor": [
        "Who should I contact first?",
        "List my advisees by priority",
        "How is the success probability worked out?",
    ],
    "parent": ["How stressful is this week?", "Is this a heavy week?", "What is driving the stress index?"],
    "registrar": [
        "Which exam slot is most at risk?",
        "Are any exams likely to clash?",
        "How is conflict risk calculated?",
    ],
    "admin": [
        "How many support tickets should we expect?",
        "Which day will be busiest?",
        "Is the ticket volume unusual?",
    ],
    "superadmin": [
        "Will the support queue need more help this week?",
        "What's the busiest day ahead?",
        "Show the ticket forecast for every day",
        "How trustworthy is this forecast?",
    ],
    "support": [
        "Which ticket will take longest?",
        "Which tickets might escalate?",
        "How are resolution times estimated?",
    ],
}


def chat_suggestions(role: str, card: dict[str, Any]) -> list[str]:
    """The role's own questions, led by one about the caller's top item when there is one (max four)."""
    spec = CHAT_SPECS[card["role"]]
    rows = _chat_rows(card["role"], card["predictions"])
    personal = [spec.personal(rows[0])] if spec.personal and rows else []
    return [*personal, *CHAT_QUESTIONS.get(role, spec.questions)][:4]


def _chat_rows(role: str, predictions: dict[str, Any]) -> list[dict[str, Any]]:
    spec = CHAT_SPECS[role]
    rows = predictions.get(spec.items) if spec.items else None
    return sorted((r for r in rows or [] if isinstance(r, dict)), key=spec.sort)


def rule_answer(role: str, card: dict[str, Any], question: str) -> str:
    """A plain-language answer built only from the card's own data (no AI)."""
    spec, predictions, model = CHAT_SPECS[role], card["predictions"], card["model"]
    rows = _chat_rows(role, predictions)
    summary = str(predictions.get("summary") or "").strip()
    note = spec.note(predictions) if spec.note else ""
    name = re.sub(r" \(rule fallback\)$", "", str(model.get("name") or "prediction"))
    asked = question.lower()
    item = next((r for r in rows if spec.key and len(spec.key(r)) > 2 and spec.key(r).lower() in asked), None)
    if item is not None:  # a question about one item: answer with that item, then where it ranks
        rank = rows.index(item) + 1
        position = "the top of the list" if rank == 1 else f"number {rank} of {len(rows)}"
        return " ".join([f"{spec.line(item)}.", f"It's {position} in this forecast.", *([note] if note else [])])
    if _AMOUNT.search(question):
        lines = [x for x in (summary, note) if x] + ([f"Biggest item: {spec.line(rows[0])}."] if rows else [])
        return " ".join(lines) or f"The {name} model has no forecast for you right now."
    if _EXPLAIN.search(question) and not _TOP.search(question):
        method = (
            f"a trained {model.get('algorithm')} model (version {model.get('version')})"
            if model.get("method") == "ml"
            else "transparent rules, because no validated trained model is active yet"
        )
        features = ", ".join(str(f).replace("_", " ") for f in (model.get("features") or [])[:8])
        parts = [f"These numbers come from the {name} model, which currently uses {method}."]
        parts += [f"It looks at: {features}."] if features else []
        parts += [f"Right now: {summary}"] if summary else []
        parts += [note] if note else []
        return " ".join([*parts, "It's advisory only and never decides grades, deadlines or eligibility."])
    if not rows:
        return (
            " ".join(x for x in (summary, note) if x) or "There's nothing in this model's forecast for you right now."
        )
    if _TOP.search(question):
        lines = [f"Top of the list: {spec.line(rows[0])}."]
        if len(rows) > 1:
            lines.append("Next: " + "; ".join(spec.line(r) for r in rows[1:3]) + ".")
        return " ".join([*lines, *([note] if note else [])])
    shown = rows[:5] if _LIST.search(question) else rows[:3]
    lead = "Here they are:" if len(shown) == len(rows) else f"The top {len(shown)}:"
    out = ([summary] if summary else []) + [f"{len(rows)} {spec.noun} in this forecast. {lead}"]
    out += [f"• {spec.line(r)}" for r in shown] + ([note] if note else [])
    return "\n".join([*out, "Ask which to do first, or how the model works, for more."])


def _chat_clean(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _chat_clean(v) for k, v in value.items() if k not in _CHAT_DROP and v not in (None, "", [], {})}
    if isinstance(value, list):
        return [_chat_clean(v) for v in value[:CHAT_MAX_LIST]]
    return value


def chat_system_prompt(role: str, card: dict[str, Any]) -> str:
    """Grounding prompt: the card's data first, then short numbered rules (small local models follow these best)."""
    model = card["model"]
    name = re.sub(r" \(rule fallback\)$", "", str(model.get("name") or "prediction"))
    predictions = dict(card["predictions"])
    spec = CHAT_SPECS[role]
    if spec.items and isinstance(predictions.get(spec.items), list):
        predictions[spec.items] = [{"rank": i + 1, **r} for i, r in enumerate(_chat_rows(role, predictions))]
    payload = {
        "model": {k: model.get(k) for k in ("name", "algorithm", "method", "version", "features", "metrics")},
        "predictions": _chat_clean(predictions),
        "total_rows": {k: len(v) for k, v in predictions.items() if isinstance(v, list)},
    }
    return (
        f"You are the assistant for the '{name}' prediction model in {get_settings().app_name}, "
        "a university workload planner. "
        f"The user's role is {role.replace('_', ' ')}. Here is their data:\n\n"
        f"DATA:\n{json.dumps(payload, default=str)}\n\n"
        "RULES (follow all of them):\n"
        "1. Answer only from DATA. If the answer isn't in DATA, say you don't have that information. Never invent "
        "numbers, names, dates or causes.\n"
        f'2. Only talk about this {name} forecast. For anything else reply exactly: "I can only answer questions about '
        f'your {name} forecast."\n'
        '3. Speak to the user as "you", never "I should".\n'
        "4. Values named probability, risk or share are 0-1 fractions: write them as percents (0.05 is 5%).\n"
        "5. 'rank' 1 is the top priority, then 2, then 3. For \"what next\", give the next rank.\n"
        "6. You can't change anything (deadlines, grades, tickets, plans). If asked, suggest making a request in "
        "WorkloadHub (for example an extension request).\n"
        "7. The forecast is advisory and never decides grades, deadlines, discipline or eligibility. If method is "
        "'rule_fallback', the numbers come from simple rules, not a trained model.\n"
        "8. Keep it short: at most 5 sentences or a short list, plain and friendly."
    )


_questions: dict[uuid.UUID, list[float]] = {}  # when each person asked in the last minute
_THINK = re.compile(r"<think>.*?</think>", re.S)


class EngineUnavailable(Exception):
    """The chat model can't answer; callers fall back to rule-based answers."""


def chat(system: str, history: list[dict[str, str]]) -> str:
    s = get_settings()
    if s.chat_provider != "ollama":
        raise EngineUnavailable("disabled")
    try:  # pragma: no cover - needs a running Ollama
        r = httpx.post(
            f"{s.chat_ollama_url.rstrip('/')}/api/chat",
            json={
                "model": s.chat_model,
                "messages": [{"role": "system", "content": system}, *history],
                "stream": False,
                "options": {"temperature": 0.2, "num_ctx": 8192},
            },
            timeout=s.chat_timeout_seconds,
        )
        r.raise_for_status()
        text = _THINK.sub("", str(r.json()["message"]["content"])).strip()
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        raise EngineUnavailable(type(exc).__name__) from exc
    if not text:
        raise EngineUnavailable("empty_answer")
    return text


def chat_engine_status() -> dict[str, Any]:
    """Whether the local model can answer right now (cheap check, short timeout)."""
    s = get_settings()
    if s.chat_provider != "ollama":
        return {"engine": "rules", "model": None, "available": False, "reason": "disabled"}
    try:  # pragma: no cover - depends on a local Ollama
        r = httpx.get(f"{s.chat_ollama_url.rstrip('/')}/api/tags", timeout=1.5)
        r.raise_for_status()
        models = r.json().get("models", [])
        names = {m.get("name") for m in models} | {m.get("model") for m in models}
        ok = s.chat_model in names or f"{s.chat_model}:latest" in names
        return {
            "engine": "ollama",
            "model": s.chat_model,
            "available": ok,
            "reason": None if ok else "model_not_pulled",
        }
    except (httpx.HTTPError, ValueError):
        return {"engine": "ollama", "model": s.chat_model, "available": False, "reason": "ollama_not_running"}


def model_chat_info(db: Session, p: Principal, role: str) -> dict[str, Any]:
    card = role_predictions(db, p, role)
    return {
        "role": card["role"],
        "model": card["model"]["name"],
        "suggestions": chat_suggestions(role, card),
        "engine": chat_engine_status(),
        "disclaimer": card["predictions"].get("disclaimer"),
    }


def _count_question(user_id: uuid.UUID) -> None:
    """At most `chat_per_minute` questions a minute for each person, counted in this server process."""
    now, limit = time.monotonic(), get_settings().chat_per_minute
    recent = [asked for asked in _questions.get(user_id, []) if now - asked < 60]
    if len(recent) >= limit:
        raise TooManyRequests("Too many requests. Wait a little, then try again.")
    _questions[user_id] = [*recent, now]


def ask_model(db: Session, p: Principal, role: str, messages: list[dict[str, str]]) -> dict[str, Any]:
    """Answer the last question from the caller's own prediction card: the local model first, rules as fallback."""
    _count_question(p.id)
    card = role_predictions(db, p, role)
    source, reason, engine_model = "rules", None, None
    try:
        text = chat(chat_system_prompt(card["role"], card), messages[-CHAT_HISTORY:])
        source = "open_source_model"
        engine_model = get_settings().chat_model
    except EngineUnavailable as exc:
        reason = str(exc) or "unavailable"
        text = rule_answer(card["role"], card, messages[-1]["content"])
    return {
        "answer": text[:CHAT_MAX_ANSWER],
        "source": source,
        "engineModel": engine_model,
        "fallbackReason": reason,
        "model": card["model"]["name"],
        "disclaimer": card["predictions"].get("disclaimer"),
    }
