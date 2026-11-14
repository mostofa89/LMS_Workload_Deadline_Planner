"""Background-job infrastructure: the Celery app and Beat schedule, post-commit enqueue, the enqueue helper and
the JobRun ledger (`run_once`). Task bodies live in app/worker.py."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from celery import Celery
from celery.schedules import crontab
from sqlalchemy import event, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import database
from app.config import get_settings
from app.models.models import JobRun
from app.utils import utcnow

# Celery application (Redis broker + result backend) and the Beat schedule.
#
# Run:
#     celery -A app.worker worker -Q default --loglevel=INFO      (and -Q ml for the ML worker)
#     celery -A app.worker beat --loglevel=INFO      (exactly one)
#
# Reliability: tasks are acknowledged late (re-delivered if a worker dies),
# retried with exponential backoff, and every periodic body runs under the
# JobRun ledger, so a duplicate delivery or a second Beat can't run a period
# twice. JSON serialization only (no pickle on the broker).
#
# In LMS_ENV=test tasks execute eagerly in-process for deterministic tests.
s = get_settings()


celery_app = Celery("lms", broker=s.redis_url, backend=s.redis_url, include=["app.worker"])


celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_time_limit=30 * 60,
    task_soft_time_limit=25 * 60,
    result_expires=3600,
    broker_connection_retry_on_startup=True,
    broker_transport_options={"visibility_timeout": 3600},
    task_default_queue="default",
    task_routes={
        "lms.train_model": {"queue": "ml"},
        "lms.score_risk": {"queue": "ml"},
        "lms.train_personal_models": {"queue": "ml"},
    },
    task_always_eager=s.env == "test" or s.tasks_eager,
    task_eager_propagates=True,
    worker_hijack_root_logger=False,
)


# Times are UTC. Daily jobs run in the institution's night (UTC+6 default).
celery_app.conf.beat_schedule = {
    "process-deliveries": {"task": "lms.process_deliveries", "schedule": crontab(minute="*")},
    "publish-scheduled": {"task": "lms.publish_scheduled", "schedule": crontab(minute="*")},
    "send-reminders": {"task": "lms.send_reminders", "schedule": crontab(minute="*/5")},
    "run-escalations": {"task": "lms.run_escalations", "schedule": crontab(minute=7)},
    "scheduled-reports": {"task": "lms.scheduled_reports", "schedule": crontab(minute=15)},
    "nightly-clash-pass": {"task": "lms.nightly_clash_pass", "schedule": crontab(hour=20, minute=30)},
    "nightly-risk-scoring": {"task": "lms.score_risk", "schedule": crontab(hour=21, minute=15)},
    "nightly-personal-models": {"task": "lms.train_personal_models", "schedule": crontab(hour=21, minute=40)},
    "advisor-risk-review": {"task": "lms.advisor_risk_review", "schedule": crontab(hour=2, minute=0, day_of_week=1)},
    "digests": {"task": "lms.digests", "schedule": crontab(hour=1, minute=0)},
    "retention-cleanup": {"task": "lms.retention_cleanup", "schedule": crontab(hour=21, minute=0)},
}


# Enqueue helper over Celery. `path` names a task function in
# app.worker; `job_id` becomes the Celery task id (deterministic ids make
# duplicate submissions easy to spot; the JobRun ledger makes them harmless).
# In LMS_ENV=test Celery runs tasks eagerly, so this executes inline.
queue_log = logging.getLogger("app.jobs")


@event.listens_for(Session, "after_commit")
def _send_post_commit(session: Session) -> None:
    names = session.info.pop(_POST_COMMIT, None)
    if not names:
        return

    if celery_app.conf.task_always_eager:
        return
    for name in sorted(names):
        try:
            celery_app.send_task(name)
        except Exception as exc:  # noqa: BLE001 - best effort; Beat sweeps every minute
            queue_log.warning("post_commit_enqueue_failed", extra={"task": name, "error_type": type(exc).__name__})


@event.listens_for(Session, "after_rollback")
def _drop_post_commit(session: Session) -> None:
    if not session.in_transaction():
        session.info.pop(_POST_COMMIT, None)


def run_once(job_name: str, run_key: str, fn: Callable[[Session], Any], db: Session | None = None) -> dict[str, Any]:
    own = db is None
    db = db or database.session_factory()()
    try:
        jr = db.scalar(select(JobRun).where(JobRun.job_name == job_name, JobRun.run_key == run_key))
        if jr is not None and jr.status in ("succeeded", "running"):
            return {"skipped": True, "status": jr.status}
        if jr is None:
            jr = JobRun(job_name=job_name, run_key=run_key, status="running", started_at=utcnow())
            try:
                with db.begin_nested():
                    db.add(jr)
                    db.flush()
            except IntegrityError:
                return {"skipped": True, "status": "concurrent"}
        else:  # previously failed: retry
            jr.status, jr.started_at, jr.error = "running", utcnow(), None
        db.commit()
        try:
            result = fn(db)
            jr.status, jr.finished_at, jr.detail = "succeeded", utcnow(), {"result": result}
            db.commit()
            tasks_log.info("job_succeeded", extra={"job": job_name, "run_key": run_key})
            return {"skipped": False, "result": result}
        except Exception as exc:
            db.rollback()
            jr = db.scalar(select(JobRun).where(JobRun.job_name == job_name, JobRun.run_key == run_key))
            assert jr is not None
            jr.status, jr.finished_at, jr.error = "failed", utcnow(), type(exc).__name__
            db.commit()
            tasks_log.exception("job_failed", extra={"job": job_name, "run_key": run_key})
            raise
    finally:
        if own:
            db.close()


_POST_COMMIT = "post_commit_tasks"


def enqueue_after_commit(db: Session, task_name: str) -> None:
    """Queue a no-argument Celery task to run once this transaction commits.

    Used to wake the worker immediately (e.g. send a just-created email
    delivery) instead of waiting for the next Beat sweep. Several calls in one
    transaction coalesce into one message; a rollback queues nothing. The
    periodic sweep remains the safety net if the broker is unreachable.
    Skipped in eager (test) mode, where tasks would run inside the commit hook.
    """
    db.info.setdefault(_POST_COMMIT, set()).add(task_name)


def enqueue(path: str, *args: Any, job_id: str | None = None) -> Any:
    name = path.rsplit(".", 1)[1]
    task = celery_app.tasks[f"lms.{name}"]
    return task.apply_async(args=list(args), task_id=job_id)


# Celery tasks. Each body runs in its own session under the JobRun ledger so
# a (job_name, run_key) pair succeeds at most once, even if delivered twice or
# retried after a crash. Business steps are themselves idempotent (unique keys
# on notifications, deliveries, alerts, clash records).
#
# Tasks remain plain callables too: `send_reminders()` runs inline.
tasks_log = logging.getLogger("app.jobs")
