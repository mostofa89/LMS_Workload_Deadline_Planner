"""Feature 22 XGBoost training and inference. Inputs contain no student identifiers."""

from __future__ import annotations

import argparse
import csv
import logging
import os
import uuid
from collections.abc import Sequence
from functools import lru_cache
from itertools import product
from pathlib import Path
from typing import Any

import numpy as np

SIGNALS = ("missed_deadlines", "late_frequency", "low_tracking", "grade_decline", "extension_requests")
POLICY = Path(__file__).resolve().parents[1] / "models" / "risk_policy.ubj"
WORKLOAD_POLICY = POLICY.with_name("workload_policy.ubj")
WORKLOAD_SIGNALS = ("overdue", "late_frequency", "capacity_excess", "blocked", "urgent")
POLICY_METHOD, OUTCOMES_METHOD = "xgboost_policy", "xgboost_outcomes"
OUTCOME_WINDOW_DAYS = 42  # an institution's own model only fits observations over this many days
log = logging.getLogger(__name__)


def policy_points(values: Sequence[float]) -> tuple:
    missed, late, low, decline, requests = values
    return (min(30, 15 * missed), max(1, round(20 * late)) if late else 0,
            15 * low, 20 * decline, 15 if requests >= 2 else 0)


def _outcome_row(row: dict[str, str], line: int) -> tuple[list[float], int]:
    """The checked signals and the outcome label from one line of the CSV file."""
    values = [float(row[key]) for key in SIGNALS]
    missed, late, low, decline, requests = values
    if not (np.isfinite(values).all() and min(values) >= 0 and missed.is_integer()
            and late <= 1 and low in (0, 1) and decline in (0, 1) and requests.is_integer()
            and row["missed_next_14d"] in ("0", "1")):
        raise ValueError(f"Invalid input on line {line}")
    return values, int(row["missed_next_14d"])


def _training_data(source: Path | None) -> tuple[list, list]:
    if source is None:
        # Full grid of policy examples, never presented as observed student outcomes.
        rows: list = list(product(range(4), [i / 100 for i in range(101)], (0, 1), (0, 1), range(4)))
        return rows, [sum(policy_points(row)) for row in rows]
    with source.open(encoding="utf-8-sig", newline="") as stream:
        examples = [_outcome_row(row, line) for line, row in enumerate(csv.DictReader(stream), 2)]
    rows, labels = [values for values, _ in examples], [label for _, label in examples]
    if len(set(labels)) != 2:
        raise ValueError("Outcome training requires both positive and negative labels.")
    return rows, labels


def workload_points(values: Sequence[float]) -> tuple:
    overdue, late, excess, blocked, urgent = values
    return (min(30, 10 * overdue), round(20 * late), min(25, round(25 * excess)),
            min(15, 5 * blocked), min(10, 2 * urgent))


def _workload_training_data() -> tuple[list, list]:
    """Full grid of examples of the personal workload policy."""
    rows = list(product(range(4), [i / 20 for i in range(21)], [i / 25 for i in range(26)], range(4), range(6)))
    return rows, [sum(workload_points(row)) for row in rows]


def train(source: Path | None, destination: Path, *, workload: bool = False) -> None:
    import xgboost as xgb

    if workload:
        rows, labels = _workload_training_data()
    else:
        rows, labels = _training_data(source)
    names = WORKLOAD_SIGNALS if workload else SIGNALS
    data = xgb.DMatrix(np.asarray(rows, dtype=np.float32), label=labels, feature_names=list(names), nthread=1)
    policy = source is None
    model = xgb.train({
        "objective": "reg:squarederror" if policy else "binary:logistic",
        "max_depth": 1 if policy else 3, "eta": 0.2 if policy else 0.05,
        "monotone_constraints": "(1,1,1,1,1)", "seed": 22, "nthread": 1,
    }, data, num_boost_round=400 if policy else 100)
    model.set_attr(scoring_method=POLICY_METHOD if policy else OUTCOMES_METHOD)
    destination.parent.mkdir(parents=True, exist_ok=True)
    model.save_model(destination)
    print(f"Saved {model.attr('scoring_method')} from {len(rows)} rows to {destination}")


@lru_cache(maxsize=16)
def _load(path: Path, method: str, signals: tuple[str, ...] = SIGNALS) -> Any:
    try:
        import xgboost as xgb

        model = xgb.Booster(params={"nthread": 1})
        model.load_model(path)
        if model.feature_names != list(signals) or model.attr("scoring_method") != method:
            raise ValueError("Unexpected risk model format")
        return model
    except (ImportError, OSError, ValueError, RuntimeError):
        log.exception("Risk model unavailable. Using the documented rule fallback.")
        return None


def predict(
    values: Sequence[float], institution_id: uuid.UUID, days: int, *, complete: bool
) -> tuple[int, str, Sequence]:
    """Return score, method and the independent score drop from neutralizing each signal."""
    directory = os.getenv("RISK_MODEL_DIR")
    outcome = Path(directory) / f"{institution_id}.ubj" if directory else None
    if complete and days == OUTCOME_WINDOW_DAYS and outcome and outcome.is_file():
        model = _load(outcome, OUTCOMES_METHOD)
    else:
        model = _load(POLICY, POLICY_METHOD)
    if model is None:
        points = policy_points(values)
        return sum(points), "rules", points
    return _score(model, values)


def predict_workload(values: Sequence[float]) -> tuple[int, str, Sequence]:
    model = _load(WORKLOAD_POLICY, POLICY_METHOD, WORKLOAD_SIGNALS)
    if model is None:
        points = workload_points(values)
        return sum(points), "rules", points
    return _score(model, values)


def _score(model: Any, values: Sequence[float]) -> tuple[int, str, list[int]]:
    matrix = np.tile(np.asarray(values, dtype=np.float32), (len(values) + 1, 1))
    np.fill_diagonal(matrix[1:], 0)
    scores = model.inplace_predict(matrix)
    method = model.attr("scoring_method")
    if method == OUTCOMES_METHOD:
        scores = scores * 100
    scores = np.clip(np.rint(scores), 0, 100).astype(int)
    return int(scores[0]), method, (scores[0] - scores[1:]).tolist()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workload", action="store_true", help="Rebuild the personal workload policy")
    parser.add_argument("--csv", type=Path, help="Historical snapshots with missed_next_14d labels")
    parser.add_argument("--output", type=Path, help="Destination .ubj for a historical model")
    args = parser.parse_args()
    if bool(args.csv) != bool(args.output):
        parser.error("Provide both --csv and --output, or neither to rebuild the policy model.")
    if args.workload and args.csv:
        parser.error("Student outcome labels cannot train the personal workload policy.")
    own_policies = {POLICY.resolve(), WORKLOAD_POLICY.resolve()}
    if args.output and (args.output.suffix != ".ubj" or args.output.resolve() in own_policies):
        parser.error("Choose a separate .ubj file for the outcome model.")
    train(args.csv, WORKLOAD_POLICY if args.workload else args.output or POLICY, workload=args.workload)
