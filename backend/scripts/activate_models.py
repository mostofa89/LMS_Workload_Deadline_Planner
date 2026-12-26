"""Activate the newest trained version of each prediction model that passed its quality checks.

Usage, from backend/: python -m scripts.activate_models [TASK ...]   (all models when none is named)
"""

from __future__ import annotations

import argparse

from app.controllers import predictions
from app.controllers.predictions import activate_models
from app.database import SessionLocal


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tasks", nargs="*", help=f"any of: {', '.join(predictions.TRAINERS)} (default: all)")
    tasks = parser.parse_args().tasks or list(predictions.TRAINERS)
    unknown = [task for task in tasks if task not in predictions.TRAINERS]
    if unknown:
        parser.error(f"unknown model: {', '.join(unknown)}")
    with SessionLocal() as db:
        activated = activate_models(db, tasks)
        db.commit()
    for task, version in activated.items():
        print(f"Activated {task} version {version} (trained on synthetic data).")
    unchanged = [task for task in tasks if task not in activated]
    if unchanged:
        print("Unchanged, because no trained version passed its checks:", ", ".join(unchanged))


if __name__ == "__main__":
    main()
