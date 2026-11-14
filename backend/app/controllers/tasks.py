"""Background jobs: Celery app + Beat schedule, enqueue helpers, idempotent task bodies.

Sections are ordered by feature: SHARED first, then F1 … F25, then the extra features (F26–F31, ML).
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from celery import Celery
from celery.schedules import crontab
from redis import Redis
from sqlalchemy import delete, event, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import session_factory
from app.models.models import JobRun
from app.utils import utcnow

# ==================================================================================================
# SHARED — used by several features (routers, helpers, settings and base classes)
# ==================================================================================================


# Celery application (Redis broker + result backend) and the Beat schedule.
#
# Run:
#     celery -A app.controllers.tasks worker -Q default --loglevel=INFO      (and -Q ml for the ML worker)
#     celery -A app.controllers.tasks beat --loglevel=INFO      (exactly one)
#
# Reliability: tasks are acknowledged late (re-delivered if a worker dies),
# retried with exponential backoff, and every periodic body runs under the
# JobRun ledger, so a duplicate delivery or a second Beat can't run a period
# twice. JSON serialization only (no pickle on the broker).
#
# In LMS_ENV=test tasks execute eagerly in-process for deterministic tests.
s = get_settings()


celery_app = Celery("lms", broker=s.redis_url, backend=s.redis_url, include=["app.controllers.tasks"])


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
# app.controllers.tasks; `job_id` becomes the Celery task id (deterministic ids make
# duplicate submissions easy to spot; the JobRun ledger makes them harmless).
# In LMS_ENV=test Celery runs tasks eagerly, so this executes inline.
queue_log = logging.getLogger("app.jobs")


_conn: Redis | None = None


def redis_conn() -> Redis:
    global _conn
    if _conn is None:
        _conn = Redis.from_url(get_settings().redis_url, socket_timeout=5, socket_connect_timeout=3)
    return _conn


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
    db = db or session_factory()()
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


# ==================================================================================================
# F1 / FR-01 — User Authentication
# ==================================================================================================


@celery_app.task(
    name="lms.retention_cleanup", autoretry_for=(Exception,), retry_backoff=10, retry_backoff_max=600, max_retries=3
)
def retention_cleanup(now_iso: str | None = None) -> dict[str, Any]:
    """Retention policy (docs/deployment.md): expired auth artefacts are
    deleted after 30 days; simulated message bodies after 7 days."""
    from app.models.models import (
        AuthSession,
        EmailVerificationToken,
        NotificationDelivery,
        OtpChallenge,
        PasswordResetToken,
    )

    now = datetime.fromisoformat(now_iso) if now_iso else utcnow()

    def body(db: Session) -> dict[str, int]:
        cutoff = now - timedelta(days=30)
        r1 = db.execute(delete(AuthSession).where(AuthSession.expires_at < cutoff)).rowcount  # type: ignore[attr-defined]
        r2 = db.execute(delete(OtpChallenge).where(OtpChallenge.expires_at < cutoff)).rowcount  # type: ignore[attr-defined]
        r3 = db.execute(delete(PasswordResetToken).where(PasswordResetToken.expires_at < cutoff)).rowcount  # type: ignore[attr-defined]
        r3 += db.execute(delete(EmailVerificationToken).where(EmailVerificationToken.expires_at < cutoff)).rowcount  # type: ignore[attr-defined]
        r4 = db.execute(
            update(NotificationDelivery)
            .where(NotificationDelivery.created_at < now - timedelta(days=7), NotificationDelivery.body.is_not(None))
            .values(body=None)
        ).rowcount  # type: ignore[attr-defined]
        return {"sessions": r1, "otp": r2, "reset_tokens": r3, "bodies_scrubbed": r4}

    return run_once("retention_cleanup", now.strftime("%Y%m%d"), body)


# ==================================================================================================
# F2 / FR-02 — Role-Based Access Control
# ==================================================================================================


@celery_app.task(name="lms.digests", autoretry_for=(Exception,), retry_backoff=10, retry_backoff_max=600, max_retries=3)
def digests(now_iso: str | None = None) -> dict[str, Any]:
    from app.controllers.controllers import notify, week_summary
    from app.models.models import User, UserPreferences

    now = datetime.fromisoformat(now_iso) if now_iso else utcnow()

    def body(db: Session) -> int:
        n = 0
        weekly_day = now.weekday() == 0
        for u, pref in db.execute(
            select(User, UserPreferences)
            .join(UserPreferences, UserPreferences.user_id == User.id)
            .where(UserPreferences.digest.in_(("daily", "weekly")))
        ):
            if pref.digest == "weekly" and not weekly_day:
                continue
            w = week_summary(db, u)
            summary = (
                f"This week: about {w['hours']:.1f} hours of estimated work, "
                f"{w['major_due_count']} major deadlines. Your week looks {w['level']}."
            )
            period = "daily" if pref.digest == "daily" else "weekly"
            if notify(
                db,
                u,
                "digest",
                {"period": period, "summary": summary},
                idempotency_key=f"digest:{u.id}:{now.date().isoformat()}",
            ):
                n += 1
        return n

    return run_once("digests", now.strftime("%Y%m%d"), body)


@celery_app.task(name="lms.advisor_risk_review", autoretry_for=(Exception,), retry_backoff=60, max_retries=2)
def advisor_risk_review(now_iso: str | None = None) -> dict[str, Any]:
    """Weekly nudge to each advisor with the count of assigned students whose
    latest risk score is high. Names stay in the dashboard, not the message."""
    from app.controllers.controllers import latest_scores, notify
    from app.models.models import AdvisorAssignment, User

    now = datetime.fromisoformat(now_iso) if now_iso else utcnow()
    key = now.strftime("%G-W%V")

    def body(db: Session) -> int:
        by_adv: dict[uuid.UUID, list[uuid.UUID]] = {}
        for a in db.scalars(select(AdvisorAssignment).where(AdvisorAssignment.active.is_(True))):
            by_adv.setdefault(a.advisor_id, []).append(a.student_id)
        sent = 0
        for adv_id, students in by_adv.items():
            high = sum(1 for sc in latest_scores(db, students).values() if sc.level == "high")
            adv = db.get(User, adv_id)
            if (
                high
                and adv is not None
                and notify(db, adv, "risk_review", {"count": high}, idempotency_key=f"risk-review:{adv_id}:{key}")
            ):
                sent += 1
        return sent

    return run_once("advisor_risk_review", key, body)


# ==================================================================================================
# F4 / FR-04 — Course and Section Management
# ==================================================================================================


@celery_app.task(
    name="lms.nightly_clash_pass", autoretry_for=(Exception,), retry_backoff=10, retry_backoff_max=600, max_retries=3
)
def nightly_clash_pass(now_iso: str | None = None) -> dict[str, Any]:
    from app.controllers.controllers import term_pass
    from app.models.models import Institution

    now = datetime.fromisoformat(now_iso) if now_iso else utcnow()
    key = now.strftime("%Y%m%d")
    return run_once(
        "nightly_clash_pass",
        key,
        lambda db: {str(i.id): term_pass(db, i.id, key, now) for i in db.scalars(select(Institution))},
    )


@celery_app.task(name="lms.score_risk", autoretry_for=(Exception,), retry_backoff=60, max_retries=2)
def score_risk(now_iso: str | None = None) -> dict[str, Any]:
    from app.controllers.controllers import score_institution
    from app.models.models import Institution

    now = datetime.fromisoformat(now_iso) if now_iso else utcnow()
    return run_once(
        "score_risk",
        now.strftime("%Y%m%d"),
        lambda db: {str(i.id): score_institution(db, i.id) for i in db.scalars(select(Institution))},
    )


# ==================================================================================================
# F5 / FR-05 — Assessment and Deadline Creation
# ==================================================================================================


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
@celery_app.task(
    name="lms.publish_scheduled", autoretry_for=(Exception,), retry_backoff=10, retry_backoff_max=600, max_retries=3
)
def publish_scheduled(now_iso: str | None = None) -> dict[str, Any]:
    from app.controllers.controllers import notify_announcement
    from app.controllers.controllers import publish_scheduled as fn
    from app.models.models import Announcement

    now = datetime.fromisoformat(now_iso) if now_iso else utcnow()

    def body(db: Session) -> dict[str, int]:
        n = fn(db, now)
        anns = db.scalars(
            select(Announcement).where(
                Announcement.publish_at <= now, Announcement.publish_at > now - timedelta(days=2)
            )
        )
        sent = sum(notify_announcement(db, a) for a in anns)
        return {"assessments": n, "announcement_notifications": sent}

    return run_once("publish_scheduled", _key(now, 1), body)


# ==================================================================================================
# F17 / FR-17 — Multi-Channel Reminders
# ==================================================================================================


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


def _key(now: datetime, minutes: int) -> str:
    floored = now.replace(second=0, microsecond=0) - timedelta(minutes=now.minute % minutes)
    return floored.strftime("%Y%m%dT%H%M")


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
@celery_app.task(
    name="lms.send_reminders", autoretry_for=(Exception,), retry_backoff=10, retry_backoff_max=600, max_retries=3
)
def send_reminders(now_iso: str | None = None) -> dict[str, Any]:
    from app.controllers.controllers import send_reminders as student_fn
    from app.controllers.controllers import send_staff_reminders

    def fn(db: Any, now: Any) -> int:
        # F17: students (and their guardians), then staff actors (Registrar, Help Desk).
        return student_fn(db, now) + send_staff_reminders(db, now)

    now = datetime.fromisoformat(now_iso) if now_iso else utcnow()
    return run_once("send_reminders", _key(now, 5), lambda db: fn(db, now))


@celery_app.task(
    name="lms.process_deliveries", autoretry_for=(Exception,), retry_backoff=10, retry_backoff_max=600, max_retries=3
)
def process_deliveries(now_iso: str | None = None) -> dict[str, Any]:
    from app.controllers.controllers import process_due_deliveries

    now = datetime.fromisoformat(now_iso) if now_iso else utcnow()
    return run_once("process_deliveries", _key(now, 1), lambda db: process_due_deliveries(db, now))


@celery_app.task(name="lms.deliver_now", autoretry_for=(Exception,), retry_backoff=5, max_retries=3)
def deliver_now() -> int:
    """Send deliveries that are due right now. Woken after a notification commits.

    No JobRun ledger here: process_due_deliveries claims rows with
    FOR UPDATE SKIP LOCKED and each delivery is sent at most once by status,
    so overlapping runs (or a concurrent Beat sweep) cannot double-send.
    """
    from app.controllers.controllers import process_due_deliveries

    db = session_factory()()
    try:
        n = process_due_deliveries(db)
        db.commit()
        return n
    finally:
        db.close()


# ==================================================================================================
# F18 / FR-18 — Escalation Alerts
# ==================================================================================================


# Feature F18 / FR-18 — Escalation Alerts (Owner: Member 4)
@celery_app.task(
    name="lms.run_escalations", autoretry_for=(Exception,), retry_backoff=10, retry_backoff_max=600, max_retries=3
)
def run_escalations(now_iso: str | None = None) -> dict[str, Any]:
    from app.controllers.controllers import run_escalations as fn

    now = datetime.fromisoformat(now_iso) if now_iso else utcnow()
    return run_once("run_escalations", now.strftime("%Y%m%dT%H"), lambda db: fn(db, now))


@celery_app.task(name="lms.ping")
def ping() -> str:
    """Queue health check used by tests and ops."""
    return "pong"


# ==================================================================================================
# F23 / FR-23 — Report Export
# ==================================================================================================


def enqueue(path: str, *args: Any, job_id: str | None = None) -> Any:
    name = path.rsplit(".", 1)[1]
    task = celery_app.tasks[f"lms.{name}"]
    return task.apply_async(args=list(args), task_id=job_id)


@celery_app.task(
    name="lms.generate_report", autoretry_for=(Exception,), retry_backoff=10, retry_backoff_max=600, max_retries=3
)
def generate_report(export_id: str) -> dict[str, Any]:
    from app.controllers.controllers import generate

    return run_once("generate_report", export_id, lambda db: generate(db, uuid.UUID(export_id)).status)


@celery_app.task(
    name="lms.scheduled_reports", autoretry_for=(Exception,), retry_backoff=10, retry_backoff_max=600, max_retries=3
)
def scheduled_reports(now_iso: str | None = None) -> dict[str, Any]:
    from app.controllers.controllers import generate, notify
    from app.models.models import ReportExport, ReportSchedule, User

    now = datetime.fromisoformat(now_iso) if now_iso else utcnow()

    def body(db: Session) -> int:
        from app.controllers import controllers

        n = 0
        for s in db.scalars(select(ReportSchedule).where(ReportSchedule.active.is_(True))):
            period = now.strftime("%Y%m%d") if s.frequency == "daily" else now.strftime("%G-W%V")
            if s.last_run_key == period:
                continue
            days = int(s.filters.get("days", 28))
            filters = {
                "date_from": (now.date() - timedelta(days=days)).isoformat(),
                "date_to": (now.date() + timedelta(days=1)).isoformat(),
                **{k: v for k, v in s.filters.items() if k.endswith("_id")},
            }
            ex = ReportExport(requested_by=s.owner_id, kind=s.kind, file_format=s.file_format, filters=filters)
            db.add(ex)
            db.flush()
            generate(db, ex.id)
            owner = db.get(User, s.owner_id)
            if owner and ex.status == "ready":
                notify(
                    db,
                    owner,
                    "report_ready",
                    {"kind": s.kind.replace("_", " ")},
                    data={"report_id": str(ex.id)},
                    idempotency_key=f"report:{ex.id}",
                )

            controllers.record(
                db,
                "export.scheduled_report_generated",
                category="export",
                actor_id=s.owner_id,
                institution_id=owner.institution_id if owner else None,
                target_type="report",
                target_id=ex.id,
                summary=f"Scheduled {s.kind} report generated",
            )
            s.last_run_key = period
            n += 1
        return n

    return run_once("scheduled_reports", now.strftime("%Y%m%dT%H"), body)


# ==================================================================================================
# EXTRA FEATURES — implemented in the code but outside the agreed F1–F25 list
# ==================================================================================================


# ==================================================================================================
# ML — Machine-Learning Models ML01–ML09   [extra feature, outside F1–F25]
# ==================================================================================================


# Celery tasks. Each body runs in its own session under the JobRun ledger so
# a (job_name, run_key) pair succeeds at most once, even if delivered twice or
# retried after a crash. Business steps are themselves idempotent (unique keys
# on notifications, deliveries, alerts, clash records).
#
# Tasks remain plain callables too: `send_reminders()` runs inline.
tasks_log = logging.getLogger("app.jobs")


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@celery_app.task(name="lms.train_model", max_retries=0)
def train_model(task: str, actor_id: str | None, rows: int = 3000, seed: int = 7, fast: bool = False) -> str:
    """Train a candidate model version on synthetic data; returns its id.
    Never activates it - a human does that after reviewing the metrics."""
    from app.controllers.controllers import train

    db = session_factory()()
    try:
        mv = train(db, task, actor_id=uuid.UUID(actor_id) if actor_id else None, rows=rows, seed=seed, fast=fast)
        db.commit()
        tasks_log.info("ml_model_trained", extra={"task": task, "version": mv.version})
        return str(mv.id)
    finally:
        db.close()


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@celery_app.task(name="lms.train_personal_models", autoretry_for=(Exception,), retry_backoff=60, max_retries=2)
def train_personal_models(now_iso: str | None = None) -> dict[str, Any]:
    """Nightly refit of every student's and instructor's personal model."""
    from app.controllers.controllers import train_all_personal

    now = datetime.fromisoformat(now_iso) if now_iso else utcnow()
    return run_once("train_personal_models", now.strftime("%Y%m%d"), lambda db: train_all_personal(db))
