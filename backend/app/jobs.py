"""The background jobs moved from WorkloadHub. `app.worker` runs them all the time.

Each tick sends the emails that are due, publishes scheduled assessments, builds waiting reports and trains the models
that were asked for. The periodic jobs run at most once per period: `job_runs` keeps a row for each, so a restart or a
second worker can't repeat one. For a single tick, for example from cron: python -m app.jobs
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import database
from app.controllers import ml_models
from app.controllers.administration import retention_cleanup
from app.controllers.assessments import publish_scheduled
from app.controllers.clashes import term_clash_pass
from app.controllers.community import send_scheduled_announcements
from app.controllers.escalations import run_escalations
from app.controllers.reminders import process_deliveries, send_deadline_reminders, send_digests
from app.controllers.report_exports import build_report_in_background
from app.controllers.risk import advisor_risk_review
from app.database import utcnow
from app.models import Institution, JobRun, ReportExport

log = logging.getLogger("workload.jobs")
TICK_SECONDS = 30


def _record_clashes(db: Session, now: datetime) -> dict[str, int]:
    return {str(i): term_clash_pass(db, i, f"{now:%Y%m%d}", now) for i in db.scalars(select(Institution.id))}


def _five_minutes(now: datetime) -> str:
    return f"{now:%Y%m%dT%H}{now.minute // 5 * 5:02d}"


# name, key of the period (it runs once for each key), job
PERIODIC: list[tuple[str, Callable[[datetime], str], Callable[[Session, datetime], Any]]] = [
    ("deadline_reminders", _five_minutes, send_deadline_reminders),
    ("scheduled_announcements", _five_minutes, send_scheduled_announcements),
    ("escalations", "{:%Y%m%dT%H}".format, run_escalations),
    ("term_clash_pass", "{:%Y%m%d}".format, _record_clashes),
    ("digests", "{:%Y%m%d}".format, send_digests),
    ("advisor_risk_review", "{:%G-W%V}".format, advisor_risk_review),
    ("retention_cleanup", "{:%Y%m%d}".format, retention_cleanup),
]


def run_once(name: str, key: str, job: Callable[[Session], Any]) -> dict[str, Any]:
    """Run a job unless it already ran for this period. A failed one runs again at the next tick."""
    with database.SessionLocal() as db:
        run = db.scalar(select(JobRun).where(JobRun.job_name == name, JobRun.run_key == key))
        if run is not None and run.status != "failed":
            return {"skipped": True}
        if run is None:
            run = JobRun(job_name=name, run_key=key)
            db.add(run)
        run.status, run.started_at, run.error = "running", utcnow(), None
        try:
            db.commit()
        except IntegrityError:  # another worker started it at the same moment
            return {"skipped": True}
        try:
            result = job(db)
            run.status, run.detail = "succeeded", {"result": result}
        except Exception as exc:
            db.rollback()
            log.exception("The job %s failed", name)
            run.status, run.error, result = "failed", type(exc).__name__, None
        run.finished_at = utcnow()
        db.commit()
        return {"skipped": False, "failed": run.status == "failed", "result": result}


def train_queued_models() -> int:
    """Train what administrators asked for, one model at a time (row lock, so two workers never train the same one)."""
    trained = 0
    while True:
        with database.SessionLocal() as db:
            waiting = select(JobRun).where(JobRun.job_name == "train_model", JobRun.status == "queued")
            run = db.scalar(waiting.order_by(JobRun.started_at).limit(1).with_for_update(skip_locked=True))
            if run is None:
                return trained
            run.status, run.started_at = "running", utcnow()
            db.commit()
            try:
                version = ml_models.train_model(db, run.detail["task"], uuid.UUID(run.detail["actor_id"]))
                run.status, run.detail = "succeeded", {**run.detail, "version": version.version}
            except Exception as exc:
                db.rollback()
                log.exception("Training a model failed")
                run.status, run.error = "failed", type(exc).__name__
            run.finished_at = utcnow()
            db.commit()
            trained += 1


def _work_that_is_due(now: datetime) -> dict[str, int]:
    with database.SessionLocal() as db:
        done = {"deliveries": process_deliveries(db, now), "published": publish_scheduled(db, now)}
        db.commit()
        # The request that asks for a report builds it. This finds the ones a restart left behind.
        left_behind = (ReportExport.status == "queued") & (ReportExport.created_at < now - timedelta(seconds=30))
        reports = list(db.scalars(select(ReportExport.id).where(left_behind)))
    for report_id in reports:
        build_report_in_background(report_id)
    return {**done, "reports": len(reports), "trained": train_queued_models()}


def tick(now: datetime | None = None) -> dict[str, Any]:
    """The periodic jobs come first, so the emails they queue go out in the same tick."""
    now = now or utcnow()
    done = {name: run_once(name, key(now), lambda db, job=job: job(db, now)) for name, key, job in PERIODIC}
    return {**done, "due": _work_that_is_due(now)}


def run_forever() -> None:
    while True:
        try:
            tick()
        except Exception:
            log.exception("A tick failed; the next one tries again")
        time.sleep(TICK_SECONDS)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print(tick())
