"""Rebuild the early-warning policies, or fit an institution's own model from past outcomes (feature 22).

Usage, from backend/:
    python -m scripts.train_risk_policy [--workload]
    python -m scripts.train_risk_policy --csv history.csv --output model.ubj
"""

from __future__ import annotations

import argparse
from pathlib import Path

from app.controllers.controls import RISK_POLICY, WORKLOAD_RISK_POLICY, train_risk_policy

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
    own_policies = {RISK_POLICY.resolve(), WORKLOAD_RISK_POLICY.resolve()}
    if args.output and (args.output.suffix != ".ubj" or args.output.resolve() in own_policies):
        parser.error("Choose a separate .ubj file for the outcome model.")
    train_risk_policy(args.csv, WORKLOAD_RISK_POLICY if args.workload else args.output or RISK_POLICY, workload=args.workload)
