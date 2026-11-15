"""Background worker: one process, no broker. Run exactly one:

    python -m app.worker            (loops forever; Ctrl+C to stop)
    python -m app.worker --once     (one tick, for cron or a quick check)

Every tick it sends due email deliveries, publishes scheduled assessments, builds queued reports and trains
queued models. Periodic jobs run at most once per period through the job_runs ledger (`run_once`), so a second
worker, a restart or an overlapping tick can never run the same period twice. All work goes through the
controllers; this file only schedules it.
"""

from __future__ import annotations

import argparse
import logging
import signal
import time
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select

from app.config import get_settings
from app.controllers import controller_helpers as h
from app.controllers import controllers as c
from app.models.models import Institution, JobRun, ReportExport
from app.utils import configure_logging, utcnow

log = logging.getLogger("app.worker")

# (job name, run-key format (strftime, one run per distinct key), body)
PERIODIC: list[tuple[str, str, Callable[[Any, datetime], Any]]] = [
    ("deadline_reminders", "%Y%m%dT%H%M5", lambda db, now: c.send_deadline_reminders(db, now)),
    ("scheduled_announcements", "%Y%m%dT%H%M5", lambda db, now: c.send_scheduled_announcements(db, now)),
    ("escalations", "%Y%m%dT%H", lambda db, now: c.run_escalations(db, now)),
    (
        "term_clash_pass",
        "%Y%m%d",
        lambda db, now: {
            str(i): c.term_clash_pass(db, i, now.strftime("%Y%m%d"), now) for i in db.scalars(select(Institution.id))
        },
    ),
    ("digests", "%Y%m%d", lambda db, now: c.send_digests(db, now)),
    ("advisor_risk_review", "%G-W%V", lambda db, now: c.advisor_risk_review(db, now)),
    ("retention_cleanup", "%Y%m%d", lambda db, now: c.retention_cleanup(db, now)),
]


def _period_key(fmt: str, now: datetime) -> str:
    """strftime key; a trailing "5" in the format means "5-minute bucket" for the minute field."""
    if fmt.endswith("%M5"):
        return now.strftime(fmt[:-3]) + f"{now.minute // 5 * 5:02d}"
    return now.strftime(fmt)


def run_continuous_jobs(now: datetime) -> dict[str, int]:
    """Work that should happen as soon as possible: deliveries, scheduled publishing, queued reports and training."""
    out = {}
    with h.new_session() as db:
        out["deliveries"] = c.process_deliveries(db, now)
        out["published"] = c.publish_scheduled(db, now)
        db.commit()
        queued = list(
            db.scalars(
                select(ReportExport.id).where(
                    ReportExport.status == "queued", ReportExport.created_at < now - timedelta(seconds=30)
                )
            )
        )
    for export_id in queued:  # normally built right after the request; this sweeps anything left behind
        c.build_report_in_background(export_id)
    out["reports"] = len(queued)
    out["trained"] = train_queued_models()
    return out


def train_queued_models() -> int:
    """Claim and run queued training jobs one at a time (row lock, so two workers never train the same job)."""
    done = 0
    while True:
        with h.new_session() as db:
            job = db.scalar(
                select(JobRun)
                .where(JobRun.job_name == "train_model", JobRun.status == "queued")
                .order_by(JobRun.started_at)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            if job is None:
                return done
            job.status, job.started_at = "running", utcnow()
            db.commit()
            try:
                actor = job.detail.get("actor_id")
                version = c.train_model(db, job.detail["task"], uuid.UUID(actor) if actor else None)
                job.status, job.detail = "succeeded", {**job.detail, "version": version.version}
            except Exception as exc:
                db.rollback()
                job.status, job.error = "failed", type(exc).__name__
                log.exception("training_failed", extra={"task": job.detail.get("task")})
            job.finished_at = utcnow()
            db.commit()
            done += 1


def _bound(body: Callable[[Any, datetime], Any], now: datetime) -> Callable[[Any], Any]:
    return lambda db: body(db, now)


def tick(now: datetime | None = None) -> dict[str, Any]:
    """Periodic jobs first (so reminders they create are delivered in the same tick), then the continuous work."""
    now = now or utcnow()
    results: dict[str, Any] = {}
    for name, fmt, body in PERIODIC:
        try:
            results[name] = h.run_once(name, _period_key(fmt, now), _bound(body, now))
        except Exception:  # noqa: BLE001 - logged and retried next period by run_once
            results[name] = {"failed": True}
    results["continuous"] = run_continuous_jobs(now)
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="WorkloadHub background worker")
    parser.add_argument("--once", action="store_true", help="run one tick and exit")
    args = parser.parse_args()
    configure_logging(get_settings().log_level)
    if args.once:
        log.info("worker_tick", extra={"results": tick()})
        return
    stop = False

    def _stop(*_: object) -> None:
        nonlocal stop
        stop = True

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    log.info("worker_started")
    while not stop:
        started = time.monotonic()
        try:
            tick()
        except Exception:
            log.exception("worker_tick_failed")
        time.sleep(max(1.0, get_settings().worker_tick_seconds - (time.monotonic() - started)))
    log.info("worker_stopped")


if __name__ == "__main__":
    main()
