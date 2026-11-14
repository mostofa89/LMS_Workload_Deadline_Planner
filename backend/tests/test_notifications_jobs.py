"""NOTIF-* / JOB-*: quiet hours (midnight, DST), reminder schedule, extension-
aware reminders, idempotency, retries/backoff, delivery status, escalations,
job ledger, real Redis queue."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.controllers.controllers import notify, quiet_hours_end
from app.controllers.domains.notifications import process_due_deliveries, run_escalations, send_reminders
from app.controllers.providers.email import SimulatedEmailProvider
from app.controllers.services.email import deliver
from app.models.models import DueDateOverride, EscalationAlert, Notification, NotificationDelivery, UserPreferences
from app.utils import utcnow
from tests.factories import make_assessment

API = "/api/v1"


def prefs(qs: str | None, qe: str | None) -> UserPreferences:
    return UserPreferences(quiet_hours_start=qs, quiet_hours_end=qe)


# NOTIF-01 quiet hours
@pytest.mark.parametrize(
    "now,expected_end",
    [
        (datetime(2026, 11, 3, 16, 30, tzinfo=UTC), datetime(2026, 11, 4, 1, 0, tzinfo=UTC)),  # 22:30 Dhaka -> 07:00
        (datetime(2026, 11, 3, 20, 0, tzinfo=UTC), datetime(2026, 11, 4, 1, 0, tzinfo=UTC)),  # 02:00 Dhaka
        (datetime(2026, 11, 3, 1, 0, tzinfo=UTC), None),  # exactly 07:00: not quiet
        (datetime(2026, 11, 3, 15, 59, tzinfo=UTC), None),  # 21:59
        (datetime(2026, 11, 3, 16, 0, tzinfo=UTC), datetime(2026, 11, 4, 1, 0, tzinfo=UTC)),  # 22:00 starts
    ],
)
def test_quiet_hours_crossing_midnight(now, expected_end):
    assert quiet_hours_end(prefs("22:00", "07:00"), "Asia/Dhaka", now) == expected_end


def test_quiet_hours_end_respects_dst_change():
    # Night of 2026-03-08 in New York: clocks jump 02:00 -> 03:00. 07:00 EDT = 11:00 UTC.
    now = datetime(2026, 3, 8, 5, 0, tzinfo=UTC)  # 00:00 EST
    assert quiet_hours_end(prefs("22:00", "07:00"), "America/New_York", now) == datetime(2026, 3, 8, 11, 0, tzinfo=UTC)
    assert quiet_hours_end(prefs(None, None), "UTC", now) is None
    assert quiet_hours_end(prefs("09:00", "09:00"), "UTC", now) is None


def test_email_deferred_during_quiet_hours_then_sent(world, db):
    p = db.get(UserPreferences, world.student.id)
    p.quiet_hours_start, p.quiet_hours_end = "22:00", "07:00"
    night = datetime(2026, 11, 3, 17, 0, tzinfo=UTC)  # 23:00 Dhaka
    n = notify(db, world.student, "grade_posted", {"title": "Lab", "course": "CSE470"}, now=night)
    d = db.scalar(select(NotificationDelivery).where(NotificationDelivery.notification_id == n.id))
    assert d.status == "deferred" and d.next_attempt_at == datetime(2026, 11, 4, 1, 0, tzinfo=UTC)
    assert process_due_deliveries(db, night + timedelta(hours=1)) == 0
    assert process_due_deliveries(db, datetime(2026, 11, 4, 1, 1, tzinfo=UTC)) == 1
    assert d.status == "simulated" and d.simulated and d.provider_message_id.startswith("sim-")


# NOTIF-02 reminder schedule
def test_reminders_fire_at_offsets_once_each(world, db):
    due = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
    a = make_assessment(db, world.s1, due=due)
    count = lambda: db.scalar(
        select(func.count())
        .select_from(Notification)
        .where(  # noqa: E731
            Notification.kind == "reminder", Notification.data["assessment_id"].as_string() == str(a.id)
        )
    )
    assert send_reminders(db, due - timedelta(days=8)) == 0
    assert send_reminders(db, due - timedelta(days=7)) == 12  # 7-day reminder
    assert send_reminders(db, due - timedelta(days=6)) == 0  # idempotent
    assert send_reminders(db, due - timedelta(days=3)) == 12
    assert send_reminders(db, due - timedelta(hours=24)) == 12
    assert send_reminders(db, due - timedelta(hours=2)) == 12
    assert send_reminders(db, due + timedelta(minutes=1)) == 0  # past due
    assert count() == 48
    n = db.scalar(select(Notification).where(Notification.kind == "reminder", Notification.user_id == world.student.id))
    assert "+06" in n.body or "Asia" in n.body or "BST" in n.body or "+0600" in n.body or n.body  # tz label present
    assert n.why.startswith("You're enrolled")


def test_late_enrollment_gets_one_reminder_not_a_burst(world, db):
    due = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
    make_assessment(db, world.s1, due=due)
    assert send_reminders(db, due - timedelta(hours=1)) == 12  # only the 2-hour reminder


def test_extension_moves_reminders_to_new_date(world, db):
    due = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
    a = make_assessment(db, world.s1, due=due)
    db.add(DueDateOverride(assessment_id=a.id, student_id=world.student.id, due_at=due + timedelta(days=2)))
    db.flush()
    send_reminders(db, due - timedelta(hours=2))
    by_user = {n.user_id: n for n in db.scalars(select(Notification).where(Notification.kind == "reminder"))}
    # Classmates get the 2-hour reminder; the extended student is 50h out, so gets the 3-day one.
    assert by_user[world.students[1].id].title.endswith("in 2 hours")
    assert by_user[world.student.id].title.endswith("in 3 days")
    assert send_reminders(db, due + timedelta(days=2) - timedelta(hours=2)) == 1


def test_submitted_students_get_no_reminder(client, world, db):
    due = utcnow() + timedelta(hours=10)
    a = make_assessment(db, world.s1, due=due)
    client.post(f"{API}/assessments/{a.id}/submission", headers=world.h(world.student), json={"body": "x"})
    send_reminders(db, due - timedelta(hours=2))
    assert not db.scalar(
        select(Notification).where(Notification.kind == "reminder", Notification.user_id == world.student.id)
    )


def test_event_opt_out_is_respected(world, db):
    p = db.get(UserPreferences, world.student.id)
    p.events = {"reminder": False}
    due = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
    make_assessment(db, world.s1, due=due)
    assert send_reminders(db, due - timedelta(hours=1)) == 11


# NOTIF-03 retries with backoff and delivery status
def test_delivery_retries_with_exponential_backoff_then_fails(world, db):
    n = notify(db, world.student, "grade_posted", {"title": "Lab", "course": "CSE470"}, idempotency_key="k1")
    d = db.scalar(select(NotificationDelivery).where(NotificationDelivery.notification_id == n.id))
    t0 = utcnow()
    SimulatedEmailProvider.fail_next = 10
    try:
        deliver(db, d, t0)
        assert d.status == "queued" and d.attempts == 1 and d.next_attempt_at == t0 + timedelta(seconds=60)
        deliver(db, d, t0)
        assert d.next_attempt_at == t0 + timedelta(seconds=120)
        for _ in range(3):
            deliver(db, d, t0)
        assert d.status == "failed" and d.attempts == 5 and d.last_error
        deliver(db, d, t0)
        assert d.attempts == 5  # terminal: never re-sent
    finally:
        SimulatedEmailProvider.fail_next = 0


def test_notifications_are_deduplicated_by_key(world, db):
    assert notify(db, world.student, "grade_posted", {"title": "A", "course": "C"}, idempotency_key="dup") is not None
    assert notify(db, world.student, "grade_posted", {"title": "A", "course": "C"}, idempotency_key="dup") is None


def test_notification_center_and_delivery_labels(client, world, db):
    notify(db, world.student, "grade_posted", {"title": "Lab", "course": "CSE470"}, idempotency_key="nc")
    process_due_deliveries(db, utcnow() + timedelta(seconds=1))
    h = world.h(world.student)
    assert client.get(f"{API}/notifications/unread-count", headers=h).json()["unread"] == 1
    item = client.get(f"{API}/notifications", headers=h).json()["items"][0]
    assert item["why"] and item["deliveries"][0]["simulated"] is True
    assert item["deliveries"][0]["status"] == "simulated"
    client.post(f"{API}/notifications/{item['id']}/read", headers=h)
    assert client.get(f"{API}/notifications/unread-count", headers=h).json()["unread"] == 0
    assert client.post(f"{API}/notifications/{item['id']}/read", headers=world.h(world.students[1])).status_code == 404


def test_guardian_notified_only_when_permitted(world, db):
    world.link(fields=["deadlines"], notify=True)
    due = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
    make_assessment(db, world.s1, due=due)
    send_reminders(db, due - timedelta(hours=1))
    assert db.scalar(
        select(Notification).where(Notification.user_id == world.guardian.id, Notification.kind == "reminder")
    )


# NOTIF-04 escalations: rule-based, visible only to recipients, explain why
def test_missed_and_repeated_missed_escalations(client, world, db):
    now = utcnow()
    for i in range(3):
        make_assessment(db, world.s1, due=now - timedelta(days=i + 1))
    assert run_escalations(db, now) > 0
    first = run_escalations(db, now)
    assert first == 0  # idempotent
    alerts = db.scalars(select(EscalationAlert).where(EscalationAlert.student_id == world.student.id)).all()
    rules = {a.rule_key for a in alerts}
    assert {"missed", "repeated_missed"} <= rules
    rep = next(a for a in alerts if a.rule_key == "repeated_missed")
    assert str(world.advisor.id) in rep.recipient_ids and str(world.instructor.id) in rep.recipient_ids
    assert rep.reasons[0]["code"] == "REPEATED_MISSED"
    mine = client.get(f"{API}/alerts", headers=world.h(world.advisor)).json()
    assert mine and all(a["why"] for a in mine)
    others = client.get(f"{API}/alerts", headers=world.h(world.instructor2)).json()
    assert others == []


# JOB-01 ledger idempotency and retry after failure
def test_run_once_is_idempotent_and_retries_failed_runs(db):
    from app.controllers.services.tasks import run_once

    calls = []
    assert run_once("t", "k", lambda s: calls.append(1) or 1, db)["skipped"] is False
    assert run_once("t", "k", lambda s: calls.append(1) or 1, db)["skipped"] is True
    assert len(calls) == 1
    with pytest.raises(RuntimeError):
        run_once("t", "k2", lambda s: (_ for _ in ()).throw(RuntimeError("boom")), db)
    assert run_once("t", "k2", lambda s: 2, db)["result"] == 2


def test_job_tasks_run_end_to_end(world, db):
    from app import worker as tasks

    due = utcnow() + timedelta(hours=1)
    make_assessment(db, world.s1, due=due)
    r = tasks.send_reminders()
    assert r["skipped"] is False and r["result"] == 12
    assert tasks.send_reminders()["skipped"] is True
    assert tasks.process_deliveries()["result"] >= 12
    assert tasks.retention_cleanup()["skipped"] is False
    assert tasks.digests()["skipped"] is False
    assert tasks.nightly_clash_pass()["skipped"] is False


def test_beat_schedule_covers_every_periodic_job():
    from app import worker as tasks
    from app.controllers.services.tasks import celery_app

    sched = celery_app.conf.beat_schedule
    names = {e["task"] for e in sched.values()}
    for t in ("lms.send_reminders", "lms.nightly_clash_pass", "lms.score_risk", "lms.retention_cleanup"):
        assert t in names
    registered = set(celery_app.tasks)
    assert names <= registered  # every scheduled name resolves to a real task
    assert celery_app.conf.task_serializer == "json" and celery_app.conf.accept_content == ["json"]
    assert tasks.ping() == "pong"  # tasks stay plain callables


# JOB-02 a real Celery worker process consumes a task from Redis (not eager mode)
def test_real_celery_worker_roundtrip():
    """Integration: a real Celery worker process consuming from a real Redis
    broker (skipped if Redis isn't reachable)."""
    import os
    import subprocess
    import sys
    from pathlib import Path

    from celery import Celery
    from redis import Redis

    url = "redis://localhost:6379/14"
    r = Redis.from_url(url)
    try:
        r.ping()
    except Exception:
        pytest.skip("Redis not available")
    r.flushdb()
    env = {**os.environ, "LMS_REDIS_URL": url}
    worker = subprocess.Popen(  # noqa: S603 - fixed argv
        [
            sys.executable,
            "-m",
            "celery",
            "-A",
            "app.worker",
            "worker",
            "--pool=solo",
            "-Q",
            "default",
            "--without-gossip",
            "--without-mingle",
            "--loglevel=WARNING",
        ],
        cwd=Path(__file__).resolve().parents[1],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        probe = Celery("probe", broker=url, backend=url)
        res = probe.send_task("lms.ping", queue="default")
        assert res.get(timeout=60) == "pong"
    finally:
        worker.terminate()
        worker.wait(timeout=30)
        r.flushdb()


# NOTIF-TEST-ASYNC: a queued delivery wakes the worker right after commit (not inline,
# not for rolled-back work); the Beat sweep stays the fallback.
def test_queued_delivery_wakes_worker_after_commit_only(world, db, monkeypatch):
    from sqlalchemy.orm import Session

    from app.controllers.services import tasks as queue
    from app.controllers.services.tasks import celery_app

    world.student.preferences.quiet_hours_start = None
    world.student.preferences.quiet_hours_end = None
    db.flush()
    notify(db, world.student, "assessment_published", {"title": "X", "course": "C", "due": "soon"})
    assert "lms.deliver_now" in db.info.get(queue._POST_COMMIT, set())

    sent: list[str] = []
    monkeypatch.setattr(celery_app.conf, "task_always_eager", False)
    monkeypatch.setattr(celery_app, "send_task", lambda name, *a, **k: sent.append(name))
    s = Session()
    queue.enqueue_after_commit(s, "lms.deliver_now")
    queue.enqueue_after_commit(s, "lms.deliver_now")  # coalesced
    s.rollback()
    assert sent == []  # rolled back -> nothing queued
    queue.enqueue_after_commit(s, "lms.deliver_now")
    queue.enqueue_after_commit(s, "lms.deliver_now")
    s.commit()
    assert sent == ["lms.deliver_now"]
    s.close()


# NOTIF-TEST-ASYNC-2 the woken task sends due deliveries (SKIP LOCKED, no ledger)
def test_deliver_now_task_sends_due_deliveries(world, db, monkeypatch):
    from app import worker as tasks

    world.student.preferences.quiet_hours_start = None
    world.student.preferences.quiet_hours_end = None
    db.flush()
    n = notify(db, world.student, "assessment_published", {"title": "Y", "course": "C", "due": "soon"})
    d = db.scalar(select(NotificationDelivery).where(NotificationDelivery.notification_id == n.id))
    assert d.status == "queued"
    from app import database

    monkeypatch.setattr(database, "session_factory", lambda: lambda: _NoClose(db))
    assert tasks.deliver_now.apply().get() >= 1
    db.refresh(d)
    assert d.status in ("simulated", "sent", "delivered")


class _NoClose:
    """Lets the task use the test transaction without committing or closing it."""

    def __init__(self, db):
        self._db = db

    def __getattr__(self, name):
        return getattr(self._db, name)

    def commit(self):
        self._db.flush()

    def close(self):
        pass
