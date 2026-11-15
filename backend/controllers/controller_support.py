"""Supporting logic behind controllers.py: shared operations (settings, audit, notifications), domain data types,
small audited actions, background-job infrastructure and the per-feature engines (storage, workload, calendar sync,
AI summary, delivery, OAuth state, model chat). Never imports controllers.py."""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import time
import uuid
from collections import defaultdict
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from celery import Celery
from celery.schedules import crontab
from pydantic import BaseModel, ValidationError
from sqlalchemy import delete, event, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import database
from app.config import get_settings
from app.constants import (
    CATEGORIES,
    GUARDIAN_FIELD_CATALOG,
    LOCKED_TEMPLATE_KINDS,
    MANDATORY_KINDS,
    OAUTH_STATE_MINUTES,
    REGISTRY,
    TEMPLATE_FIELDS,
    TEMPLATE_MAX_LEN,
    TEMPLATES,
    TERMINAL,
)
from app.exceptions import AppError, NotFound, ValidationFailed
from app.models import (
    AIUsageLog,
    Assessment,
    AuditEvent,
    AuthSession,
    CalendarConnection,
    CalendarSyncRecord,
    Card,
    CardActivity,
    CardComment,
    Course,
    DiscussionThread,
    Enrollment,
    GuardianLink,
    InstitutionSetting,
    InstructorAssignment,
    JobRun,
    Notification,
    NotificationDelivery,
    Section,
    StoredFile,
    StudyBlock,
    TAAssignment,
    TimeEntry,
    User,
    UserPreferences,
    UserRole,
)
from app.security import constant_time_equals, create_jwt, decode_jwt, encrypt, new_token, token_digest
from app.utils import redact, request_id_ctx, utcnow, zone
from controllers import providers, queries
from controllers.controllers import revoke_all_sessions, revoke_session
from controllers.formatting import _parse_hhmm, template_placeholders
from controllers.permissions import Principal, can_view, get_setting
from controllers.providers import (
    ALLOWED,
    FIELDS_SENT,
    GOOGLE_CALENDAR_SCOPE,
    GOOGLE_TOKEN_URL,
    LABEL,
    MAGIC,
    SYSTEM,
    AISuggestion,
    CalendarProviderError,
    GoogleCalendarProvider,
    ProviderError,
    ProviderUnavailable,
    SsoFailed,
    SsoNotConfigured,
    _payload,
    _root,
    _token_request,
    cal_log,
    email_provider,
    google_calendar_redirect_uri,
    google_configured,
    provider,
    provider_for,
    queue_event,
    rule_based,
    sms_provider,
)
from controllers.queries import get_board, join_section_course
from controllers.workload_math import (
    STUDY_SCHEDULER_UTC,
    TICK,
    WORKLOAD_CALC_UTC,
    PlanItem,
    PlanPrefs,
    PlanResult,
    WorkItem,
    local_day_bounds,
)
from views.schemas import LatePolicyIn

# ============================================================
# COMMON
# ============================================================


@dataclass
class TokenPair:
    access_token: str
    refresh_token: str
    session_id: uuid.UUID
    expires_in: int


@dataclass
class LoginOutcome:
    tokens: TokenPair | None = None
    mfa_token: str | None = None
    mfa_methods: list[str] | None = None
    enrollment_required: bool = False
    # SSO only: the identity is genuine but has no account yet; this token lets it finish signing up.
    signup_token: str | None = None
    signup_email: str | None = None
    signup_name: str | None = None


@dataclass(frozen=True)
class PolicyValues:
    mode: str
    grace_minutes: int
    percent_per_day: float
    max_deduction_percent: float
    hard_cutoff_hours: int | None


@dataclass(frozen=True)
class LateResult:
    accepted: bool
    is_late: bool
    late_days: int
    penalty_percent: float
    within_grace: bool
    reason: str | None = None


@dataclass
class ClashHit:
    assessment_id: uuid.UUID
    title: str
    course_code: str
    due_at: datetime
    affected_students: int


def sign_out_everywhere(db: Session, p: Principal) -> int:
    n = revoke_all_sessions(db, p.id, "logout_all")
    record(
        db,
        "auth.logout_everywhere",
        category="security",
        actor_id=p.id,
        institution_id=p.institution_id,
        ip=p.ip,
        summary=f"Signed out of {n} sessions",
    )
    return n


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


def revoke_own_session(db: Session, p: Principal, session_id: uuid.UUID) -> None:
    sess = db.get(AuthSession, session_id)
    if sess is None or sess.user_id != p.id:
        raise NotFound()
    revoke_session(db, sess, "user_revoked")
    record(
        db,
        "auth.session_revoked",
        category="security",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="session",
        target_id=session_id,
        ip=p.ip,
        summary="Session signed out",
    )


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


def record_user_search(db: Session, p: Principal, q: str | None) -> bool:
    """Helpdesk searches are audited (user managers' own searches are not). Returns True if recorded."""

    if not (p.has("support.read") and not p.has("user.manage")):
        return False
    record(
        db,
        "read.user_search",
        category="read",
        actor_id=p.id,
        institution_id=p.institution_id,
        ip=p.ip,
        summary="Helpdesk user search",
        meta={"q_len": len(q or "")},
    )
    return True


# Feature F21 / FR-21 — Submission and Progress Analytics (Owner: Member 4)
@dataclass
class Filters:
    date_from: date
    date_to: date
    term_id: uuid.UUID | None = None
    department_id: uuid.UUID | None = None
    course_id: uuid.UUID | None = None
    section_id: uuid.UUID | None = None
    cohort_id: uuid.UUID | None = None
    assessment_type: str | None = None
    status: str | None = None  # on_time | late | missing
    student_id: uuid.UUID | None = None  # F23: single-student progress report

    def validate(self) -> None:
        if self.date_to <= self.date_from:
            raise ValidationFailed("The end date must be after the start date.")
        if (self.date_to - self.date_from).days > 400:
            raise ValidationFailed("Choose a range of up to 400 days.")

    def prior(self) -> Filters:
        span = self.date_to - self.date_from
        d = asdict(self)
        d["date_from"], d["date_to"] = self.date_from - span, self.date_from
        return Filters(**d)

    def as_dict(self) -> dict[str, Any]:
        return {k: (str(v) if v is not None else None) for k, v in asdict(self).items()}


def touch_last_active(db: Session, user: User) -> None:
    """At most one write per user every five minutes."""
    now = utcnow()
    if user.last_active_at is None or now - user.last_active_at > timedelta(minutes=5):
        user.last_active_at = now
        db.commit()


def sync_assignment(db: Session, ur: UserRole, role_key: str, actor_id: uuid.UUID | None) -> None:
    """Keep instructor_assignments / ta_assignments in step with section-scoped
    role grants (same transaction). The assignment tables answer 'who teaches
    this section'; the grant answers 'what may they do'."""
    if ur.scope_type != "section" or ur.scope_id is None:
        return
    if role_key == "instructor":
        row = db.scalar(
            select(InstructorAssignment).where(
                InstructorAssignment.section_id == ur.scope_id, InstructorAssignment.instructor_id == ur.user_id
            )
        )
        if row is None:
            db.add(InstructorAssignment(section_id=ur.scope_id, instructor_id=ur.user_id, assigned_by=actor_id))
    elif role_key == "teaching_assistant":
        can_grade = ur.granted_capabilities is None or "submission.grade" in ur.granted_capabilities
        ta = db.scalar(
            select(TAAssignment).where(TAAssignment.section_id == ur.scope_id, TAAssignment.ta_id == ur.user_id)
        )
        if ta is None:
            db.add(TAAssignment(section_id=ur.scope_id, ta_id=ur.user_id, can_grade=can_grade, assigned_by=actor_id))
        else:
            ta.can_grade = can_grade
    db.flush()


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


def mark_all_notifications_read(db: Session, p: Principal) -> None:
    db.execute(
        update(Notification)
        .where(Notification.user_id == p.id, Notification.read_at.is_(None))
        .values(read_at=utcnow())
    )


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


def start_thread(db: Session, p: Principal, assessment_id: uuid.UUID, title: str, body: str) -> DiscussionThread:
    """A new discussion thread on an assessment the caller can see."""
    a = db.get(Assessment, assessment_id)
    if a is None or not can_view(db, p, a):
        raise NotFound()
    t = DiscussionThread(assessment_id=a.id, author_id=p.id, title=title, body=body)
    db.add(t)
    db.flush()
    return t


def enqueue(path: str, *args: Any, job_id: str | None = None) -> Any:
    name = path.rsplit(".", 1)[1]
    task = celery_app.tasks[f"lms.{name}"]
    return task.apply_async(args=list(args), task_id=job_id)


def change_setting(db: Session, p: Principal, key: str, value: Any) -> Any:
    """Validates and stores an institution setting, audited with before/after. Returns the new value."""

    old, new = set_setting(db, p.institution_id, key, value, p.id)
    record(
        db,
        "config.setting_changed",
        category="config",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="setting",
        target_id=key,
        ip=p.ip,
        summary=f"Setting {key} changed",
        meta={"before": old, "after": new},
    )
    return new


# Celery tasks. Each body runs in its own session under the JobRun ledger so
# a (job_name, run_key) pair succeeds at most once, even if delivered twice or
# retried after a crash. Business steps are themselves idempotent (unique keys
# on notifications, deliveries, alerts, clash records).
#
# Tasks remain plain callables too: `send_reminders()` runs inline.
tasks_log = logging.getLogger("app.jobs")


def record_training_requested(db: Session, p: Principal, summary: str, meta: dict[str, Any]) -> None:
    """ML training runs on synthetic data and only produces candidates; requesting one is audited."""

    record(
        db,
        "config.ml_training_requested",
        category="config",
        actor_id=p.id,
        institution_id=p.institution_id,
        ip=p.ip,
        summary=summary,
        meta=meta,
    )


def _notifications_prefs(db: Session, user_id: uuid.UUID) -> UserPreferences | None:
    return db.get(UserPreferences, user_id)


# ============================================================
# FEATURE 01: USER AUTHENTICATION
# ============================================================


_NO_USER = uuid.UUID(int=0)  # JWT subject for tokens issued before anyone is signed in


def oauth_state(use: str, provider: str, user_id: uuid.UUID | None = None) -> tuple[str, str, str]:
    """Start of an OAuth redirect. Returns (state, nonce, binder).

    `state` is a signed, short-lived token that travels through the provider and back. `binder` is a
    random value the caller stores in an HttpOnly cookie; only its digest is inside `state`, so a state
    value is useless in any browser other than the one that started the flow (login-CSRF protection)."""

    nonce, binder = new_token(16), new_token(24)
    state = create_jwt(
        user_id or _NO_USER,
        "oauth_state",
        timedelta(minutes=OAUTH_STATE_MINUTES),
        {"use": use, "prv": provider, "nonce": nonce, "bh": token_digest("oauth:" + binder)},
    )
    return state, nonce, binder


def check_oauth_state(
    state: str | None, binder: str | None, use: str, provider: str, user_id: uuid.UUID | None = None
) -> str:
    """Validates a returned `state` against the browser's binder cookie. Returns the nonce."""

    claims = decode_jwt(state or "", "oauth_state")
    if (
        claims is None
        or not binder
        or claims.get("use") != use
        or claims.get("prv") != provider
        or claims.get("sub") != str(user_id or _NO_USER)
        or not constant_time_equals(str(claims.get("bh")), token_digest("oauth:" + binder))
    ):
        raise AppError(
            "That sign-in attempt expired or didn't start in this browser. Start again.",
            code="OAUTH_STATE_INVALID",
            status_code=400,
        )
    return str(claims["nonce"])


# ============================================================
# FEATURE 04: COURSE AND SECTION MANAGEMENT
# ============================================================


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def daily_by_course(items: list[WorkItem], spread_days: int, tz: ZoneInfo, start: date, end: date) -> dict[str, float]:
    acc: dict[str, float] = defaultdict(float)
    for it in items:
        for d, h in distribute(it.effort_hours, it.due_at, it.release_at, spread_days, tz).items():
            if start <= d < end:
                acc[it.course_code] += h
    return dict(acc)


# ============================================================
# FEATURE 06: UNIFIED DEADLINE CALENDAR
# ============================================================


def _esc(text: str) -> str:
    return (
        text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r\n", "\\n").replace("\n", "\\n")
    )


def _fold(line: str) -> str:
    raw = line.encode("utf-8")
    if len(raw) <= 75:
        return line
    parts: list[str] = []
    cur = b""
    for ch in line:
        b = ch.encode("utf-8")
        if len(cur) + len(b) > (75 if not parts else 74):
            parts.append(cur.decode("utf-8"))
            cur = b""
        cur += b
    parts.append(cur.decode("utf-8"))
    return "\r\n ".join(parts)


def _dt(d: datetime) -> str:
    return d.astimezone(utcnow().tzinfo).strftime("%Y%m%dT%H%M%SZ")


# ============================================================
# FEATURE 07: DEADLINE EXTENSION WORKFLOW
# ============================================================


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
def record_disputes_viewed(db: Session, p: Principal, count: int) -> None:
    record(
        db,
        "read.disputes_viewed",
        category="read",
        actor_id=p.id,
        institution_id=p.institution_id,
        ip=p.ip,
        summary="Helpdesk viewed extension disputes",
        meta={"count": count},
    )


# ============================================================
# FEATURE 08: LATE SUBMISSION POLICIES
# ============================================================


def save(db: Session, owner_id: uuid.UUID, purpose: str, filename: str, data: bytes) -> StoredFile:
    s = get_settings()
    name = os.path.basename(filename or "upload")[:255]
    ext = os.path.splitext(name)[1].lower()
    if ext not in ALLOWED:
        raise ValidationFailed(
            "This file type isn't allowed. Upload PDF, Office, text, image or ZIP files.", code="FILE_TYPE_NOT_ALLOWED"
        )
    if len(data) > s.max_upload_mb * 1024 * 1024:
        raise ValidationFailed(f"Files must be under {s.max_upload_mb} MB.", code="FILE_TOO_LARGE")
    if len(data) == 0:
        raise ValidationFailed("The file is empty.", code="FILE_EMPTY")
    magic = MAGIC.get(ext)
    if magic and not data.startswith(magic):
        raise ValidationFailed("The file content doesn't match its extension.", code="FILE_CONTENT_MISMATCH")
    key = uuid.uuid4().hex
    (_root() / key).write_bytes(data)
    f = StoredFile(
        owner_id=owner_id,
        purpose=purpose,
        original_name=name,
        content_type=ALLOWED[ext],
        size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        storage_key=key,
    )
    db.add(f)
    db.flush()
    return f


def read(f: StoredFile) -> bytes:
    path = (_root() / f.storage_key).resolve()
    if path.parent != _root().resolve() or not path.exists():
        raise NotFound("The file is no longer available.")
    return path.read_bytes()


UI_LATE_POLICIES: dict[str, LatePolicyIn | None] = {
    "default": None,
    "no_late": LatePolicyIn(mode="no_late"),
    "grace_24h": LatePolicyIn(mode="grace_only", grace_minutes=1440),
    "per_day_10": LatePolicyIn(mode="per_day", percent_per_day=10, max_deduction_percent=50),
    "per_day_5": LatePolicyIn(mode="per_day", percent_per_day=5, max_deduction_percent=30),
}


# ============================================================
# FEATURE 11: PERSONAL WORKLOAD DASHBOARD
# ============================================================


def summarize_workload(db: Session, user: User, week: dict[str, Any], items: list[dict[str, Any]]) -> dict[str, Any]:
    """Plain-language summary of a student's week. Uses the AI provider only when the institution enabled it, the
    student opted in and a provider is configured; otherwise (or on any provider failure) the rule-based summary."""
    prefs = db.get(UserPreferences, user.id)
    prov = provider()
    reason = None
    if not get_setting(db, user.institution_id, "ai.enabled"):
        reason = "disabled_by_institution"
    elif not (prefs and prefs.ai_opt_in):
        reason = "user_not_opted_in"
    elif prov is None:
        reason = "no_provider"
    result: AISuggestion | None = None
    if reason is None and prov is not None:
        try:
            raw = prov.complete(SYSTEM, _payload(week, items))
            result = AISuggestion.model_validate_json(raw)
        except ProviderUnavailable:
            reason = "provider_unavailable"
        except (ValidationError, ValueError):
            reason = "malformed_output"
        except TimeoutError:
            reason = "timeout"
    used_fallback = result is None
    if result is None:
        result = rule_based(week, items)
    db.add(
        AIUsageLog(
            user_id=user.id,
            feature="workload_summary",
            provider="rule_based" if used_fallback else (prov.name if prov else "none"),
            used_fallback=used_fallback,
            fallback_reason=reason,
            fields_sent=""
            if reason in ("disabled_by_institution", "user_not_opted_in", "no_provider")
            else ",".join(FIELDS_SENT),
            at=utcnow(),
        )
    )
    db.flush()
    return {
        "source": "rule_based" if used_fallback else "ai",
        "label": LABEL,
        "summary": result.summary,
        "tips": result.tips,
        "fallback_reason": reason,
    }


# ============================================================
# FEATURE 12: WEEKLY WORKLOAD HEATMAP
# ============================================================


# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
def distribute(
    effort_hours: float, due_at: datetime, release_at: datetime | None, spread_days: int, tz: ZoneInfo
) -> dict[date, float]:
    if effort_hours <= 0:
        return {}
    due_at = due_at.astimezone(WORKLOAD_CALC_UTC)
    window_start = due_at - timedelta(days=spread_days)
    if release_at is not None and release_at.astimezone(WORKLOAD_CALC_UTC) > window_start:
        window_start = release_at.astimezone(WORKLOAD_CALC_UTC)
    if window_start >= due_at:
        return {due_at.astimezone(tz).date(): effort_hours}
    total = (due_at - window_start).total_seconds()
    out: dict[date, float] = {}
    d = window_start.astimezone(tz).date()
    last = due_at.astimezone(tz).date()
    while d <= last:
        ds, de = local_day_bounds(d, tz)
        overlap = (min(de, due_at) - max(ds, window_start)).total_seconds()
        if overlap > 0:
            out[d] = out.get(d, 0.0) + effort_hours * overlap / total
        d += timedelta(days=1)
    return out


# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
def daily_hours(items: list[WorkItem], spread_days: int, tz: ZoneInfo) -> dict[date, float]:
    acc: dict[date, float] = defaultdict(float)
    for it in items:
        for d, h in distribute(it.effort_hours, it.due_at, it.release_at, spread_days, tz).items():
            acc[d] += h
    return dict(acc)


def _in_quiet(t: time, qs: time | None, qe: time | None) -> bool:
    if qs is None or qe is None or qs == qe:
        return False
    return qs <= t < qe if qs < qe else (t >= qs or t < qe)


def _day_ticks(d: date, tz: ZoneInfo) -> list[datetime]:
    start = datetime.combine(d, time(0), tzinfo=tz).astimezone(STUDY_SCHEDULER_UTC)
    end = datetime.combine(d + timedelta(days=1), time(0), tzinfo=tz).astimezone(STUDY_SCHEDULER_UTC)
    out, t = [], start
    while t < end:
        out.append(t)
        t += TICK
    return out


# ============================================================
# FEATURE 14: SMART STUDY PLANNER
# ============================================================


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
def plan(
    items: list[PlanItem],
    prefs: PlanPrefs,
    tz: ZoneInfo,
    now: datetime,
    busy: list[tuple[datetime, datetime]],
    kept: list[tuple[datetime, datetime]] | None = None,
) -> PlanResult:
    kept = kept or []
    res = PlanResult()
    now_tick = datetime.fromtimestamp(math.ceil(now.timestamp() / 900) * 900, STUDY_SCHEDULER_UTC)
    occupied: set[datetime] = set()
    day_used: dict[date, int] = {}

    def mark(s: datetime, e: datetime, count_day: bool) -> None:
        t = datetime.fromtimestamp(math.floor(s.timestamp() / 900) * 900, STUDY_SCHEDULER_UTC)
        while t < e:
            occupied.add(t)
            if count_day:
                d = t.astimezone(tz).date()
                day_used[d] = day_used.get(d, 0) + 1
            t += TICK

    for s, e in busy:
        mark(s, e, False)
    for s, e in kept:
        mark(s, e, True)
    max_ticks_day = int(prefs.daily_max_hours * 4)
    block_ticks = max(1, prefs.block_minutes // 15)

    ws_min = prefs.window_start.hour * 60 + prefs.window_start.minute
    we_min = (prefs.window_end.hour * 60 + prefs.window_end.minute) or 1440

    def free(t: datetime) -> bool:
        if t < now_tick or t in occupied:
            return False
        lt = t.astimezone(tz)
        if lt.weekday() not in prefs.study_days:
            return False
        start_min = lt.hour * 60 + lt.minute
        if start_min < ws_min or start_min + 15 > we_min:
            return False
        return not _in_quiet(lt.time(), prefs.quiet_start, prefs.quiet_end)

    for it in sorted(items, key=lambda i: i.due_at):
        need = math.ceil(max(0.0, it.remaining_hours) * 4)
        if need == 0:
            continue
        limit = it.due_at - timedelta(hours=prefs.buffer_hours)
        if limit <= now_tick:
            limit = it.due_at
            res.notes.append(f"Not enough time left for a buffer before {it.title}.")
        d = limit.astimezone(tz).date()
        first_day = now_tick.astimezone(tz).date()
        while need > 0 and d >= first_day:
            ticks = [t for t in _day_ticks(d, tz) if t + TICK <= limit]
            i = len(ticks) - 1
            while need > 0 and i >= 0 and day_used.get(d, 0) < max_ticks_day:
                want = min(block_ticks, need, max_ticks_day - day_used.get(d, 0))
                j = i - want + 1
                if j >= 0 and ticks[i] - ticks[j] == TICK * (want - 1) and all(free(ticks[k]) for k in range(j, i + 1)):
                    s, e = ticks[j], ticks[i] + TICK
                    res.blocks.append((it.assessment_id, s, e))
                    mark(s, e, True)
                    need -= want
                    i = j - 2  # leave a 15-minute gap between blocks
                else:
                    i -= 1
            d -= timedelta(days=1)
        if need > 0:
            res.unscheduled[it.assessment_id] = need / 4
    res.blocks.sort(key=lambda b: b[1])
    return res


# ============================================================
# FEATURE 16: TIME TRACKING PER TASK
# ============================================================


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
def delete_time_entry(db: Session, p: Principal, entry_id: uuid.UUID) -> None:
    e = db.get(TimeEntry, entry_id)
    if e is None or e.student_id != p.id:
        raise NotFound()
    db.delete(e)
    db.flush()


# ============================================================
# FEATURE 17: MULTI-CHANNEL REMINDERS
# ============================================================


class _SafeDict(dict[str, Any]):
    def __missing__(self, key: str) -> str:
        return ""


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
def render(
    kind: str, locale: str, ctx: dict[str, Any], overrides: dict[str, dict[str, str]] | None = None
) -> dict[str, str]:
    table = TEMPLATES.get(locale) or TEMPLATES["en"]
    tpl = dict(table.get(kind) or TEMPLATES["en"][kind])
    if overrides and kind not in LOCKED_TEMPLATE_KINDS:
        tpl.update({k: v for k, v in (overrides.get(kind) or {}).items() if k in TEMPLATE_FIELDS})
    safe = _SafeDict(ctx)
    return {k: v.format_map(safe) for k, v in tpl.items()}


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
def quiet_hours_end(prefs: UserPreferences | None, tz_name: str, now: datetime) -> datetime | None:
    """If `now` falls inside the user's quiet hours, return the UTC instant they
    end; otherwise None. Handles windows that cross midnight and DST changes
    (the end is computed as a local wall-clock time, then converted)."""
    if prefs is None or not prefs.quiet_hours_start or not prefs.quiet_hours_end:
        return None
    start, end = _parse_hhmm(prefs.quiet_hours_start), _parse_hhmm(prefs.quiet_hours_end)
    if start == end:
        return None
    tz = zone(tz_name)
    local = now.astimezone(tz)
    t = local.time()
    if start < end:
        inside = start <= t < end
        end_day = local.date()
    else:  # crosses midnight
        inside = t >= start or t < end
        end_day = local.date() if t < end else local.date() + timedelta(days=1)
    if not inside:
        return None
    end_local = datetime.combine(end_day, end, tzinfo=tz)
    # Normalize through UTC (handles a wall time that falls in a DST gap).
    return end_local.astimezone(zone("UTC"))


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
def notify(
    db: Session,
    user: User,
    kind: str,
    ctx: dict[str, Any],
    *,
    data: dict[str, Any] | None = None,
    idempotency_key: str | None = None,
    now: datetime | None = None,
) -> Notification | None:
    """Create an in-app notification and queue channel deliveries.
    Returns None when the user opted out or the key was already used."""
    now = now or utcnow()
    if idempotency_key and db.scalar(select(Notification.id).where(Notification.idempotency_key == idempotency_key)):
        return None
    prefs = _notifications_prefs(db, user.id)
    if kind not in MANDATORY_KINDS and prefs and prefs.events.get(kind) is False:
        return None
    text = render(kind, user.locale, ctx, template_overrides(db, user.institution_id))
    n = Notification(
        user_id=user.id,
        kind=kind,
        title=text["title"][:200],
        body=text["body"],
        why=text["why"][:300],
        data=data or {},
        idempotency_key=idempotency_key,
    )
    try:
        with db.begin_nested():
            db.add(n)
            db.flush()
    except IntegrityError:
        return None  # concurrent duplicate
    queue_event(
        db,
        user.id,
        {"type": "notification", "id": str(n.id), "kind": kind, "title": n.title, "data": n.data},
    )
    channels = (prefs.channels if prefs else None) or {"email": True}
    quiet_end = quiet_hours_end(prefs, user.timezone, now)
    for channel in ("email", "sms"):
        if not channels.get(channel):
            continue
        to = user.email if channel == "email" else user.phone
        provider = email_provider() if channel == "email" else sms_provider()
        d = NotificationDelivery(
            notification_id=n.id,
            user_id=user.id,
            channel=channel,
            provider=provider.name,
            simulated=provider.simulated,
            to_address=to or "",
            subject=text["title"][:200],
            body=text["body"] if provider.simulated and get_settings().env != "production" else None,
            idempotency_key=f"{idempotency_key or n.id}:{channel}",
        )
        if not to:
            d.status, d.last_error = "skipped", "No address on file for this channel"
        elif quiet_end is not None:
            d.status, d.next_attempt_at = "deferred", quiet_end
        else:
            d.status, d.next_attempt_at = "queued", now
            enqueue_after_commit(db, "lms.deliver_now")
        db.add(d)
    db.flush()
    return n


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
def notify_guardians(db: Session, student: User, kind: str, ctx: dict[str, Any], field: str, key: str) -> int:
    allowed = set(get_setting(db, student.institution_id, "guardian.allowed_fields"))
    if field not in allowed:
        return 0
    links = db.scalars(
        select(GuardianLink).where(
            GuardianLink.student_id == student.id,
            GuardianLink.status == "active",
            GuardianLink.verified_at.is_not(None),
            GuardianLink.notify.is_(True),
        )
    ).all()
    count = 0
    for link in links:
        if field not in link.permitted_fields:
            continue
        guardian = db.get(User, link.guardian_id)
        if guardian and notify(db, guardian, kind, ctx, idempotency_key=f"{key}:g:{guardian.id}"):
            count += 1
    return count


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
def send_transactional_email(db: Session, user: User, kind: str, ctx: dict[str, Any], key: str) -> NotificationDelivery:
    """Security emails (OTP, password reset): bypass preferences and quiet
    hours, send immediately, never create an in-app copy of the secret."""
    text = render(kind, user.locale, ctx)
    provider = email_provider()
    keep_body = provider.simulated and get_settings().env != "production"
    d = NotificationDelivery(
        user_id=user.id,
        channel="email",
        provider=provider.name,
        simulated=provider.simulated,
        to_address=user.email,
        subject=text["title"],
        body=text["body"] if keep_body else None,
        status="queued",
        next_attempt_at=utcnow(),
        idempotency_key=key,
    )
    db.add(d)
    db.flush()
    # The rendered text is passed directly: for a real provider it isn't stored (it may hold a code or link).
    deliver(db, d, content=text["body"])
    return d


def _delivery_content(db: Session, d: NotificationDelivery) -> str | None:
    """Message text for a delivery: the stored copy (simulated, non-production) or the in-app notification
    it belongs to. Security emails keep no copy, so a retry of one has nothing to send."""
    if d.body:
        return d.body
    if d.notification_id:
        n = db.get(Notification, d.notification_id)
        if n is not None:
            return n.body
    return None


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
def deliver(db: Session, d: NotificationDelivery, now: datetime | None = None, content: str | None = None) -> None:
    """One attempt. Idempotent: terminal deliveries are never re-sent."""
    if d.status in TERMINAL:
        return
    now = now or utcnow()
    text = content if content is not None else _delivery_content(db, d)
    if text is None:
        # Never send an empty message. Security emails aren't retained, so the user requests a new one.
        d.status, d.next_attempt_at = "failed", None
        d.last_error = "Message text not retained for retry; ask the user to request a new code or link"
        db.flush()
        return
    inst = None
    if d.user_id:
        u = db.get(User, d.user_id)
        inst = u.institution_id if u else None
    max_attempts = get_setting(db, inst, "notifications.retry_max_attempts") if inst else 5
    base = get_setting(db, inst, "notifications.retry_base_seconds") if inst else 60
    d.attempts += 1
    try:
        if d.channel == "email":
            res = email_provider().send(d.to_address, d.subject, text, d.idempotency_key)
        elif d.channel == "sms":
            res = sms_provider().send(d.to_address, text or d.subject, d.idempotency_key)
        else:
            d.status, d.last_error = "skipped", "No provider configured for this channel"
            return
        d.status, d.provider_message_id, d.provider, d.simulated = (
            res.status,
            res.provider_message_id,
            res.provider,
            res.simulated,
        )
        d.last_error = None
        d.next_attempt_at = None
    except ProviderError as exc:
        d.last_error = str(exc)[:300]
        if d.attempts >= max_attempts:
            d.status, d.next_attempt_at = "failed", None
        else:
            d.status = "queued"
            d.next_attempt_at = now + timedelta(seconds=base * 2 ** (d.attempts - 1))
    db.flush()


# ============================================================
# FEATURE 19: GROUP PROJECT TASK BOARD
# ============================================================


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def add_card_comment(db: Session, p: Principal, card_id: uuid.UUID, text: str) -> Any:
    """Comment on a task-board card (board members only) and record it in the card's activity."""

    c = db.get(Card, card_id)
    if c is None:
        raise NotFound()
    get_board(db, p, c.board_id, write=True)
    cm = CardComment(card_id=c.id, author_id=p.id, body=text)
    db.add(cm)
    db.add(CardActivity(card_id=c.id, actor_id=p.id, action="commented", detail={}, at=utcnow()))
    db.flush()
    return cm


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def delete_card(db: Session, p: Principal, card_id: uuid.UUID) -> None:
    c = db.get(Card, card_id)
    if c is None:
        raise NotFound()
    get_board(db, p, c.board_id, write=True)
    db.delete(c)
    db.flush()


# ============================================================
# FEATURE 24: CALENDAR SYNCHRONIZATION
# ============================================================


log = logging.getLogger("app.model_chat")


# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
def build_ics(events: list[dict[str, Any]]) -> str:
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//LMS Planner//Deadlines//EN", "CALSCALE:GREGORIAN"]
    stamp = _dt(utcnow())
    for e in events:
        lines += [
            "BEGIN:VEVENT",
            f"UID:{e['source_type']}-{e['source_id']}@lms-planner",
            f"DTSTAMP:{stamp}",
            f"DTSTART:{_dt(e['start'])}",
            f"DTEND:{_dt(e['end'])}",
            f"SUMMARY:{_esc(e['title'])}",
            f"DESCRIPTION:{_esc(e['description'])}",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(x) for x in lines) + "\r\n"


# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
def student_events(db: Session, p: Any, horizon_days: int = 120) -> list[dict[str, Any]]:
    user: User = p.user if hasattr(p, "user") else p
    now = utcnow()
    rows = db.execute(
        join_section_course(select(Assessment, Course.code))
        .join(
            Enrollment,
            (Enrollment.section_id == Section.id)
            & (Enrollment.student_id == user.id)
            & (Enrollment.status == "active"),
        )
        .where(
            Assessment.state == "published",
            Assessment.canceled_at.is_(None),
            Assessment.due_at >= now - timedelta(days=30),
            Assessment.due_at < now + timedelta(days=horizon_days),
        )
    ).all()
    ov = queries.overrides_for_student(db, user.id, [a.id for a, _ in rows])
    events = []
    for a, code in rows:
        due = max(a.due_at, ov[a.id]) if a.id in ov else a.due_at
        events.append(
            {
                "source_type": "assessment",
                "source_id": a.id,
                "title": f"{code}: {a.title} due",
                "start": due - timedelta(minutes=30),
                "end": due,
                "description": f"{a.kind.title()} for {code}. Weight {float(a.weight):g}%.",
            }
        )
    for b in db.scalars(
        select(StudyBlock).where(
            StudyBlock.student_id == user.id, StudyBlock.status == "accepted", StudyBlock.end_at > now
        )
    ):
        events.append(
            {
                "source_type": "study_block",
                "source_id": b.id,
                "title": "Study block",
                "start": b.start_at,
                "end": b.end_at,
                "description": "Planned study time.",
            }
        )
    return events


# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
def connect(db: Session, user: User, provider: str, token: str) -> CalendarConnection:
    """Simulated connection: records a connection without contacting any provider."""
    conn = db.scalar(
        select(CalendarConnection).where(CalendarConnection.user_id == user.id, CalendarConnection.provider == provider)
    )
    if conn is None:
        conn = CalendarConnection(user_id=user.id, provider=provider)
        db.add(conn)
    conn.access_token_encrypted = encrypt(token)
    conn.refresh_token_encrypted = None
    conn.status, conn.simulated, conn.last_error = "active", True, None
    db.flush()
    return conn


# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
def connect_google(db: Session, user: User, code: str) -> CalendarConnection:
    """Live Google connection: trade the authorization code for a refresh token and make sure the
    dedicated WorkloadHub calendar exists. The caller commits."""
    s = get_settings()
    if not google_configured() or s.google_client_secret is None:
        raise SsoNotConfigured("google")
    try:
        body = _token_request(
            GOOGLE_TOKEN_URL,
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": google_calendar_redirect_uri(),
                "client_id": str(s.google_client_id),
                "client_secret": s.google_client_secret.get_secret_value(),
            },
        )
    except SsoFailed as exc:
        raise CalendarProviderError("Google didn't accept the connection. Start again from Settings.") from exc
    refresh = str(body.get("refresh_token") or "")
    if GOOGLE_CALENDAR_SCOPE not in str(body.get("scope") or "").split():
        raise CalendarProviderError("Calendar access wasn't granted. Connect again and allow calendar access.")
    if not refresh:
        raise CalendarProviderError(
            "Google didn't grant ongoing access. Remove WorkloadHub under your Google Account's "
            "third-party access, then connect again."
        )
    conn = db.scalar(
        select(CalendarConnection).where(CalendarConnection.user_id == user.id, CalendarConnection.provider == "google")
    )
    if conn is None:
        conn = CalendarConnection(user_id=user.id, provider="google")
        db.add(conn)
    elif conn.simulated:
        # Moving from the simulated adapter: its fake event ids mean nothing to Google.
        db.flush()
        db.execute(delete(CalendarSyncRecord).where(CalendarSyncRecord.connection_id == conn.id))
        conn.external_calendar_id = None
    conn.simulated = False
    conn.access_token_encrypted = None
    conn.refresh_token_encrypted = encrypt(refresh)
    prov = GoogleCalendarProvider()
    try:
        conn.external_calendar_id = prov.ensure_calendar(conn, user.timezone)
    finally:
        prov.close()
    conn.status, conn.last_error = "active", None
    db.flush()
    return conn


def _hash(ev: dict[str, Any]) -> str:
    return hashlib.sha256(
        f"{ev['title']}|{ev['start'].isoformat()}|{ev['end'].isoformat()}|{ev['description']}".encode()
    ).hexdigest()


# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
def sync(db: Session, conn: CalendarConnection) -> dict[str, Any]:
    """Push the user's deadlines and study blocks to the connected calendar. Work done before a
    provider failure is kept (each event has its own record), and the failure is reported in
    `error` and on the connection instead of being raised, so the caller can still commit."""
    stats: dict[str, Any] = {"created": 0, "updated": 0, "canceled": 0}
    if conn.status != "active":
        return stats
    user = db.get(User, conn.user_id)
    assert user is not None
    prov = provider_for(conn)
    events = student_events(db, user)
    existing = {
        (r.source_type, r.source_id): r
        for r in db.scalars(select(CalendarSyncRecord).where(CalendarSyncRecord.connection_id == conn.id))
    }
    seen = set()
    try:
        for ev in events:
            key = (ev["source_type"], ev["source_id"])
            seen.add(key)
            h = _hash(ev)
            rec = existing.get(key)
            if rec is None:
                ext = prov.create_event(conn, ev)
                db.add(
                    CalendarSyncRecord(
                        connection_id=conn.id,
                        source_type=key[0],
                        source_id=key[1],
                        external_event_id=ext,
                        content_hash=h,
                    )
                )
                stats["created"] += 1
            elif rec.status == "canceled" or rec.content_hash != h:
                rec.external_event_id = prov.update_event(conn, rec.external_event_id, ev)
                rec.content_hash, rec.status = h, "synced"
                stats["updated"] += 1
        for key, rec in existing.items():
            if key not in seen and rec.status != "canceled":
                prov.cancel_event(conn, rec.external_event_id)
                rec.status = "canceled"
                stats["canceled"] += 1
        conn.last_error = None
        conn.last_sync_at = utcnow()
    except CalendarProviderError as exc:
        conn.last_error = str(exc)[:300]
        if exc.reconnect:
            conn.status = "error"
        stats["error"] = conn.last_error
        cal_log.warning("calendar_sync_failed", extra={"provider": conn.provider, "reconnect": exc.reconnect})
    finally:
        if isinstance(prov, GoogleCalendarProvider):
            prov.close()
    db.flush()
    return stats


# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
def revoke(db: Session, conn: CalendarConnection) -> None:
    prov = provider_for(conn)
    try:
        prov.revoke(conn)
    finally:
        if isinstance(prov, GoogleCalendarProvider):
            prov.close()
    conn.status, conn.access_token_encrypted, conn.refresh_token_encrypted = "revoked", None, None
    db.flush()


# ============================================================
# FEATURE 25: AUDIT LOGS AND SYSTEM CONFIGURATION
# ============================================================


def _validate(key: str, value: Any) -> Any:
    d = REGISTRY[key]
    try:
        if isinstance(d.type_, type) and issubclass(d.type_, BaseModel):
            return d.type_.model_validate(value).model_dump()
        return d.type_.validate_python(value)
    except ValidationError as exc:
        raise ValidationFailed(
            f"That value isn't valid for '{key}'. {d.description}",
            code="INVALID_SETTING",
            details={"errors": [e["msg"] for e in exc.errors()]},
        ) from exc


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
def set_setting(db: Session, institution_id: uuid.UUID, key: str, value: Any, actor_id: uuid.UUID) -> tuple[Any, Any]:
    """Returns (old, new). Caller audits and commits."""
    if key not in REGISTRY:
        raise NotFound(f"There's no setting called '{key}'.")
    new = _validate(key, value)
    if key in ("workload.thresholds", "workload.daily_thresholds") and not (
        new["light_max"] < new["moderate_max"] <= new["heavy_max"]
    ):
        raise ValidationFailed("Thresholds must increase: light < moderate <= heavy.", code="INVALID_SETTING")
    if key == "guardian.allowed_fields" and not set(new) <= GUARDIAN_FIELD_CATALOG:
        raise ValidationFailed(
            "Allowed guardian fields must come from: " + ", ".join(sorted(GUARDIAN_FIELD_CATALOG)),
            code="INVALID_SETTING",
        )
    if key == "notifications.templates":
        new = validate_template_overrides(new)
    old = get_setting(db, institution_id, key)
    db.info.pop("settings_cache", None)
    row = db.scalar(
        select(InstitutionSetting).where(
            InstitutionSetting.institution_id == institution_id, InstitutionSetting.key == key
        )
    )
    if row is None:
        row = InstitutionSetting(institution_id=institution_id, key=key, value=new)
        db.add(row)
    else:
        row.value = new
    row.updated_by = actor_id
    db.flush()
    return old, new


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
def record(
    db: Session,
    action: str,
    *,
    category: str,
    actor_id: uuid.UUID | None = None,
    institution_id: uuid.UUID | None = None,
    target_type: str | None = None,
    target_id: Any = None,
    ip: str | None = None,
    summary: str = "",
    meta: dict[str, Any] | None = None,
) -> AuditEvent:
    assert category in CATEGORIES, category
    ev = AuditEvent(
        action=action,
        category=category,
        actor_id=actor_id,
        institution_id=institution_id,
        target_type=target_type,
        target_id=str(target_id) if target_id is not None else None,
        ip=ip,
        request_id=request_id_ctx.get(),
        summary=summary[:300],
        meta=redact(meta or {}),
    )
    db.add(ev)
    return ev


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
def validate_template_overrides(value: dict[str, dict[str, str]]) -> dict[str, dict[str, str]]:
    """Each override must name a known, unlocked kind, use only title/body/why, stay within length
    limits and use only the placeholders the built-in template provides."""
    out: dict[str, dict[str, str]] = {}
    base = TEMPLATES["en"]
    for kind, fields in value.items():
        if kind not in base:
            raise ValidationFailed(f"There's no notification template called '{kind}'.", code="INVALID_TEMPLATE")
        if kind in LOCKED_TEMPLATE_KINDS:
            raise ValidationFailed(
                "Security message templates ship with the release and can't be changed.", code="TEMPLATE_LOCKED"
            )
        unknown = set(fields) - set(TEMPLATE_FIELDS)
        if unknown:
            raise ValidationFailed("Templates have only a title, body and reason (why).", code="INVALID_TEMPLATE")
        allowed: set[str] = set()
        for f in TEMPLATE_FIELDS:
            allowed |= template_placeholders(base[kind][f])
        clean: dict[str, str] = {}
        for f, text in fields.items():
            text = text.strip()
            if not text:
                raise ValidationFailed(f"The {f} can't be empty.", code="INVALID_TEMPLATE")
            if len(text) > TEMPLATE_MAX_LEN[f]:
                raise ValidationFailed(
                    f"The {f} can be at most {TEMPLATE_MAX_LEN[f]} characters.", code="INVALID_TEMPLATE"
                )
            try:
                used = template_placeholders(text)
            except ValueError as exc:
                raise ValidationFailed(str(exc), code="INVALID_TEMPLATE") from exc
            extra = used - allowed
            if extra:
                raise ValidationFailed(
                    "Unknown placeholder(s): "
                    + ", ".join("{" + x + "}" for x in sorted(extra))
                    + ". Available: "
                    + ", ".join("{" + x + "}" for x in sorted(allowed)),
                    code="INVALID_TEMPLATE",
                    details={"unknown": sorted(extra), "allowed": sorted(allowed)},
                )
            clean[f] = text
        if clean:
            out[kind] = clean
    return out


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
def template_overrides(db: Session, institution_id: uuid.UUID | None) -> dict[str, dict[str, str]]:
    if institution_id is None:
        return {}
    return dict(get_setting(db, institution_id, "notifications.templates") or {})


# ============================================================
# FEATURE ML: MACHINE-LEARNING MODELS
# ============================================================


MAX_ANSWER_CHARS = 2400


MAX_LIST_ITEMS = 15  # rows of each prediction list given to the model as context


HISTORY_TURNS = 10  # earlier messages kept in the conversation sent to the model


# Fields that carry no meaning for the reader (internal ids, file handles, etc.).
_DROP_FIELDS = {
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


def _pct(x: Any) -> str:
    return f"{round(float(x or 0) * 100)}%"


def _day(iso: Any) -> str:
    try:
        return datetime.fromisoformat(str(iso)).strftime("%a %d %b")
    except ValueError:
        return str(iso)


def _stress(p: dict[str, Any]) -> str:
    d = p.get("drivers") or {}
    return (
        f"Stress index {p.get('stressIndex')}/100 ({p.get('band')}). "
        f"Drivers: {d.get('weeklyLoad')} h of planned work, {d.get('deadlines')} deadline(s), "
        f"{d.get('upcomingExams')} upcoming exam(s), {d.get('overdue')} overdue."
    )


class Spec:
    """How to read one role's prediction payload for rule-based answers and suggested questions."""

    def __init__(
        self,
        items: str | None,
        sort: Callable[[dict[str, Any]], Any],
        line: Callable[[dict[str, Any]], str],
        noun: str,
        questions: list[str],
        note: Callable[[dict[str, Any]], str] | None = None,
    ) -> None:
        self.items, self.sort, self.line = items, sort, line
        self.noun, self.questions, self.note = noun, questions, note


SPECS: dict[str, Spec] = {
    "student": Spec(
        "assignmentsAtRisk",
        lambda r: -float(r.get("missRisk") or 0),
        lambda r: f"{r['title']} ({r['courseCode']}): {_pct(r.get('missRisk'))} miss risk, due {_day(r.get('dueAt'))}",
        "assignments",
        ["Which assignment should I start first?", "Why is my miss risk high?", "How many hours a day should I study?"],
        lambda p: f"Suggested study time: about {p.get('recommendedDailyHours')} h a day.",
    ),
    "instructor": Spec(
        "gradingQueue",
        lambda r: (0 if r.get("late") else 1, str(r.get("submittedAt") or "")),  # late work first, then oldest
        lambda r: (
            f"{r['assignmentTitle']} by {r.get('studentName', 'a student')} ({r['courseCode']}): "
            f"about {r.get('predictedMinutes')} min{', submitted late' if r.get('late') else ''}"
        ),
        "submissions",
        [
            "How long will my grading queue take?",
            "Which submissions should I mark first?",
            "How is grading time estimated?",
        ],
        lambda p: f"Total estimated marking time: about {p.get('totalGradingHours')} h.",
    ),
    "coordinator": Spec(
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
    "department_head": Spec(
        "courseForecasts",
        lambda r: float(r.get("predictedAverage") or 0),
        lambda r: (
            f"{r['courseCode']} {r.get('courseName', '')}: forecast average {r.get('predictedAverage')}% "
            f"(now {r.get('currentAverage')}%), completion {r.get('predictedCompletion')}%"
        ),
        "courses",
        ["Which course is forecast to do worst?", "Compare the course forecasts", "What drives the forecast?"],
    ),
    "advisor": Spec(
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
    "parent": Spec(
        None,
        lambda r: 0.0,
        lambda r: "",
        "drivers",
        ["Is this a stressful week?", "What is driving the stress index?", "How can I help this week?"],
        lambda p: _stress(p),
    ),
    "registrar": Spec(
        "slotRisks",
        lambda r: -float(r.get("conflictRisk") or 0),
        lambda r: (
            f"{r['courseCode']} exam on {_day(r.get('date'))} at {r.get('startTime')}: "
            f"{_pct(r.get('conflictRisk'))} conflict risk"
        ),
        "exam slots",
        ["Which exam slot is most at risk?", "Are any exams likely to clash?", "How is conflict risk calculated?"],
    ),
    "admin": Spec(
        "ticketForecast",
        lambda r: -float(r.get("predictedTickets") or 0),
        lambda r: f"{_day(r.get('date'))}: about {r.get('predictedTickets')} ticket(s)",
        "days",
        ["How many support tickets should we expect?", "Which day will be busiest?", "Is the ticket volume unusual?"],
        lambda p: f"About {p.get('weeklyTotal')} tickets expected this week"
        + (" — unusually high." if p.get("anomaly") else ", within the normal range."),
    ),
    "support": Spec(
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


SPECS["teaching_assistant"] = SPECS["instructor"]


_EXPLAIN = re.compile(
    r"\b(why|how|explain|work|works|model|method|accura\w*|trust|calculat\w*|estimat\w*|drive\w*|based)\b", re.I
)


_TOP = re.compile(
    r"\b(first|priorit\w*|top|most|highest|lowest|worst|longest|busiest|urgent|focus|start|riskiest|contact)\b", re.I
)


_AMOUNT = re.compile(r"\bhow (long|many|much|busy|bad|stressful)\b|\b(total|expect\w*)\b", re.I)


_LIST = re.compile(r"\b(list|all|show|which|compare|every|any)\b", re.I)


def _rows(role: str, preds: dict[str, Any]) -> list[dict[str, Any]]:
    spec = SPECS[role]
    rows = preds.get(spec.items) if spec.items else None
    return sorted((r for r in rows or [] if isinstance(r, dict)), key=spec.sort) if rows else []


def rule_answer(role: str, data: dict[str, Any], question: str) -> str:
    """A plain-language answer built only from the prediction payload (no AI)."""
    spec, preds, model = SPECS[role], data["predictions"], data["model"]
    rows = _rows(role, preds)
    summary = str(preds.get("summary") or "").strip()
    note = spec.note(preds) if spec.note else ""

    name = re.sub(r" \(rule fallback\)$", "", str(model.get("name") or "prediction"))

    if _AMOUNT.search(question):
        lines = [x for x in [summary, note] if x]
        if rows:
            lines.append(f"Biggest item: {spec.line(rows[0])}.")
        return " ".join(lines) or f"The {name} model has no forecast for you right now."

    if _EXPLAIN.search(question) and not _TOP.search(question):
        method = (
            f"a trained {model.get('algorithm')} model (version {model.get('version')})"
            if model.get("method") == "ml"
            else "transparent rules, because no validated trained model is active yet"
        )
        feats = ", ".join(str(f).replace("_", " ") for f in (model.get("features") or [])[:8])
        parts = [f"These numbers come from the {name} model, which currently uses {method}."]
        if feats:
            parts.append(f"It looks at: {feats}.")
        if summary:
            parts.append(f"Right now: {summary}")
        if note:
            parts.append(note)
        parts.append("It's advisory only and never decides grades, deadlines or eligibility.")
        return " ".join(parts)

    if not rows:
        empty = "There's nothing in this model's forecast for you right now."
        return " ".join(x for x in [summary, note] if x) or empty

    if _TOP.search(question):
        lines = [f"Top of the list: {spec.line(rows[0])}."]
        if len(rows) > 1:
            lines.append("Next: " + "; ".join(spec.line(r) for r in rows[1:3]) + ".")
        if note:
            lines.append(note)
        return " ".join(lines)

    shown = rows[:5] if _LIST.search(question) else rows[:3]
    out = [summary] if summary else []
    lead = "Here they are:" if len(shown) == len(rows) else f"The top {len(shown)}:"
    out.append(f"{len(rows)} {spec.noun} in this forecast. {lead}")
    out += [f"• {spec.line(r)}" for r in shown]
    if note:
        out.append(note)
    out.append("Ask which to do first, or how the model works, for more.")
    return "\n".join(out)


def _clean(value: Any) -> Any:
    """Payload for the model: no internal ids, no empty fields, lists trimmed."""
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items() if k not in _DROP_FIELDS and v not in (None, "", [], {})}
    if isinstance(value, list):
        return [_clean(v) for v in value[:MAX_LIST_ITEMS]]
    return value


def _system_prompt(role: str, data: dict[str, Any]) -> str:
    model = data["model"]
    name = re.sub(r" \(rule fallback\)$", "", str(model.get("name") or "prediction"))
    preds = dict(data["predictions"])
    spec = SPECS[role]
    if spec.items and isinstance(preds.get(spec.items), list):
        # Rank the main list so "what first / what next" questions have an explicit order to follow.
        preds[spec.items] = [{"rank": i + 1, **r} for i, r in enumerate(_rows(role, preds))]
    payload = {
        "model": {k: model.get(k) for k in ("name", "algorithm", "method", "version", "features", "metrics")},
        "predictions": _clean(preds),
        "total_rows": {k: len(v) for k, v in preds.items() if isinstance(v, list)},
    }
    # Small local models follow rules best when they come after the data, as a short numbered list.
    return (
        f"You are the assistant for the '{name}' prediction model in WorkloadHub, a university workload "
        f"planner. The user's role is {role.replace('_', ' ')}. Here is their data:\n\n"
        f"DATA:\n{json.dumps(payload, default=str)}\n\n"
        "RULES (follow all of them):\n"
        "1. Answer only from DATA. If the answer isn't in DATA, say you don't have that information. "
        "Never invent numbers, names, dates or causes.\n"
        f"2. Only talk about this {name} forecast. For anything else (general knowledge, other topics) reply "
        f'exactly: "I can only answer questions about your {name} forecast."\n'
        '3. Speak to the user as "you" ("You should contact..."), never "I should".\n'
        "4. Values named probability, risk or share are 0-1 fractions: write them as percents (0.05 is 5%).\n"
        "5. 'rank' 1 is the top priority, then 2, then 3. For \"what next\", give the next rank.\n"
        "6. You can't change anything (deadlines, grades, tickets, plans). If asked, say so and suggest the "
        "user makes a request in WorkloadHub (for example an extension request). Never say they can change "
        "deadlines or grades themselves.\n"
        "7. The forecast is advisory and never decides grades, deadlines, discipline or eligibility. If "
        "method is 'rule_fallback', the numbers come from simple rules, not a trained model.\n"
        "8. Keep it short: at most 5 sentences or a short list, plain and friendly."
    )


def chat_info(data: dict[str, Any]) -> dict[str, Any]:
    """Chat panel header for one role, from that role's authorized prediction payload."""
    return {
        "role": data["role"],
        "model": data["model"]["name"],
        "suggestions": SPECS[data["role"]].questions,
        "engine": providers.engine_status(),
        "disclaimer": data["predictions"].get("disclaimer"),
    }


def answer(data: dict[str, Any], messages: list[dict[str, str]]) -> dict[str, Any]:
    """Answer the last message from the authorized prediction payload: local model first, rules as fallback."""
    role = data["role"]
    question = messages[-1]["content"]
    history = messages[-HISTORY_TURNS:]
    started = time.monotonic()
    source, reason, engine_model = "rules", None, None

    s = get_settings()
    override = providers.engine_override
    use_engine = override is not None or s.chat_provider == "ollama"
    text = ""
    if use_engine:
        try:
            call = override or providers.chat
            text = call(_system_prompt(role, data), history)
            source, engine_model = "open_source_model", ("test" if override else s.chat_model)
        except providers.EngineUnavailable as exc:
            reason = str(exc) or "unavailable"
    else:
        reason = "disabled"
    if source == "rules":
        text = rule_answer(role, data, question)

    log.info(
        "model_chat",
        extra={
            "role": role,
            "source": source,
            "fallback_reason": reason,
            "duration_ms": round((time.monotonic() - started) * 1000, 1),
            "turns": len(messages),
        },
    )
    return {
        "answer": text[:MAX_ANSWER_CHARS],
        "source": source,
        "engineModel": engine_model,
        "fallbackReason": reason,
        "model": data["model"]["name"],
        "disclaimer": data["predictions"].get("disclaimer"),
    }
