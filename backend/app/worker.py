"""Celery worker entry point: every background task body.

Run:  celery -A app.worker worker -Q default    (and -Q ml for the ML worker)
      celery -A app.worker beat                 (exactly one)
The API process imports this module too, so `enqueue()` can find tasks by name and tests run them eagerly."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app import database
from app.controllers.controllers import notify, record
from app.controllers.domains import assessments, notifications
from app.controllers.domains.clashes import term_pass
from app.controllers.domains.courses import score_institution
from app.controllers.domains.discussions import notify_announcement
from app.controllers.domains.ml_models import train, train_all_personal
from app.controllers.domains.notifications import process_due_deliveries, send_staff_reminders
from app.controllers.domains.reports import generate
from app.controllers.domains.workload import week_summary
from app.controllers.queries import latest_scores
from app.controllers.services.tasks import celery_app, run_once, tasks_log
from app.models.models import (
    AdvisorAssignment,
    Announcement,
    AuthSession,
    EmailVerificationToken,
    Institution,
    NotificationDelivery,
    OtpChallenge,
    PasswordResetToken,
    ReportExport,
    ReportSchedule,
    User,
    UserPreferences,
)
from app.utils import utcnow


@celery_app.task(
    name="lms.retention_cleanup", autoretry_for=(Exception,), retry_backoff=10, retry_backoff_max=600, max_retries=3
)
def retention_cleanup(now_iso: str | None = None) -> dict[str, Any]:
    """Retention policy (docs/deployment.md): expired auth artefacts are
    deleted after 30 days; simulated message bodies after 7 days."""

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


@celery_app.task(name="lms.digests", autoretry_for=(Exception,), retry_backoff=10, retry_backoff_max=600, max_retries=3)
def digests(now_iso: str | None = None) -> dict[str, Any]:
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


@celery_app.task(
    name="lms.nightly_clash_pass", autoretry_for=(Exception,), retry_backoff=10, retry_backoff_max=600, max_retries=3
)
def nightly_clash_pass(now_iso: str | None = None) -> dict[str, Any]:
    now = datetime.fromisoformat(now_iso) if now_iso else utcnow()
    key = now.strftime("%Y%m%d")
    return run_once(
        "nightly_clash_pass",
        key,
        lambda db: {str(i.id): term_pass(db, i.id, key, now) for i in db.scalars(select(Institution))},
    )


@celery_app.task(name="lms.score_risk", autoretry_for=(Exception,), retry_backoff=60, max_retries=2)
def score_risk(now_iso: str | None = None) -> dict[str, Any]:
    now = datetime.fromisoformat(now_iso) if now_iso else utcnow()
    return run_once(
        "score_risk",
        now.strftime("%Y%m%d"),
        lambda db: {str(i.id): score_institution(db, i.id) for i in db.scalars(select(Institution))},
    )


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
@celery_app.task(
    name="lms.publish_scheduled", autoretry_for=(Exception,), retry_backoff=10, retry_backoff_max=600, max_retries=3
)
def publish_scheduled(now_iso: str | None = None) -> dict[str, Any]:
    now = datetime.fromisoformat(now_iso) if now_iso else utcnow()

    def body(db: Session) -> dict[str, int]:
        n = assessments.publish_scheduled(db, now)
        anns = db.scalars(
            select(Announcement).where(
                Announcement.publish_at <= now, Announcement.publish_at > now - timedelta(days=2)
            )
        )
        sent = sum(notify_announcement(db, a) for a in anns)
        return {"assessments": n, "announcement_notifications": sent}

    return run_once("publish_scheduled", _key(now, 1), body)


def _key(now: datetime, minutes: int) -> str:
    floored = now.replace(second=0, microsecond=0) - timedelta(minutes=now.minute % minutes)
    return floored.strftime("%Y%m%dT%H%M")


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
@celery_app.task(
    name="lms.send_reminders", autoretry_for=(Exception,), retry_backoff=10, retry_backoff_max=600, max_retries=3
)
def send_reminders(now_iso: str | None = None) -> dict[str, Any]:
    def fn(db: Any, now: Any) -> int:
        # F17: students (and their guardians), then staff actors (Registrar, Help Desk).
        return notifications.send_reminders(db, now) + send_staff_reminders(db, now)

    now = datetime.fromisoformat(now_iso) if now_iso else utcnow()
    return run_once("send_reminders", _key(now, 5), lambda db: fn(db, now))


@celery_app.task(
    name="lms.process_deliveries", autoretry_for=(Exception,), retry_backoff=10, retry_backoff_max=600, max_retries=3
)
def process_deliveries(now_iso: str | None = None) -> dict[str, Any]:
    now = datetime.fromisoformat(now_iso) if now_iso else utcnow()
    return run_once("process_deliveries", _key(now, 1), lambda db: process_due_deliveries(db, now))


@celery_app.task(name="lms.deliver_now", autoretry_for=(Exception,), retry_backoff=5, max_retries=3)
def deliver_now() -> int:
    """Send deliveries that are due right now. Woken after a notification commits.

    No JobRun ledger here: process_due_deliveries claims rows with
    FOR UPDATE SKIP LOCKED and each delivery is sent at most once by status,
    so overlapping runs (or a concurrent Beat sweep) cannot double-send.
    """

    db = database.session_factory()()
    try:
        n = process_due_deliveries(db)
        db.commit()
        return n
    finally:
        db.close()


# Feature F18 / FR-18 — Escalation Alerts (Owner: Member 4)
@celery_app.task(
    name="lms.run_escalations", autoretry_for=(Exception,), retry_backoff=10, retry_backoff_max=600, max_retries=3
)
def run_escalations(now_iso: str | None = None) -> dict[str, Any]:
    now = datetime.fromisoformat(now_iso) if now_iso else utcnow()
    return run_once("run_escalations", now.strftime("%Y%m%dT%H"), lambda db: notifications.run_escalations(db, now))


@celery_app.task(name="lms.ping")
def ping() -> str:
    """Queue health check used by tests and ops."""
    return "pong"


@celery_app.task(
    name="lms.generate_report", autoretry_for=(Exception,), retry_backoff=10, retry_backoff_max=600, max_retries=3
)
def generate_report(export_id: str) -> dict[str, Any]:
    return run_once("generate_report", export_id, lambda db: generate(db, uuid.UUID(export_id)).status)


@celery_app.task(
    name="lms.scheduled_reports", autoretry_for=(Exception,), retry_backoff=10, retry_backoff_max=600, max_retries=3
)
def scheduled_reports(now_iso: str | None = None) -> dict[str, Any]:
    now = datetime.fromisoformat(now_iso) if now_iso else utcnow()

    def body(db: Session) -> int:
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

            record(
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


# Feature ML — Machine-Learning Models ML01-ML09 [extra feature, no owner in the team table]
@celery_app.task(name="lms.train_model", max_retries=0)
def train_model(task: str, actor_id: str | None, rows: int = 3000, seed: int = 7, fast: bool = False) -> str:
    """Train a candidate model version on synthetic data; returns its id.
    Never activates it - a human does that after reviewing the metrics."""

    db = database.session_factory()()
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

    now = datetime.fromisoformat(now_iso) if now_iso else utcnow()
    return run_once("train_personal_models", now.strftime("%Y%m%d"), lambda db: train_all_personal(db))
