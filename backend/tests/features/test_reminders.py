"""Notifications inside the app, their wording and the emails sent for them (feature 17)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.controllers import notifications
from app.controllers.reminders import notify, process_deliveries
from app.database import utcnow
from app.models import Notification, NotificationDelivery, UserPreferences
from tests.features.conftest import API

ESSAY = {"title": "Essay", "course": "CSE470"}


@pytest.fixture(autouse=True)
def outbox():
    notifications.DEV_OUTBOX.clear()
    return notifications.DEV_OUTBOX


def test_a_notification_is_sent_once_and_only_its_owner_changes_it(client, world, db, outbox):
    first = notify(db, world.student, "grade_posted", ESSAY, data={"course_code": "CSE470"}, idempotency_key="k")
    assert first and notify(db, world.student, "grade_posted", ESSAY, idempotency_key="k") is None
    h, other = world.h(world.student), world.h(world.students[1])
    (row,) = client.get(f"{API}/app/notifications", headers=h).json()
    assert (row["category"], row["read"], row["courseCode"]) == ("grade_published", False, "CSE470")
    path = f"{API}/app/notifications/{row['id']}"
    assert client.post(f"{path}/read", headers=other).status_code == 404
    assert client.delete(path, headers=other).status_code == 404
    assert client.post(f"{path}/read", headers=h).json() == {"ok": True}
    assert client.get(f"{API}/app/notifications", headers=h).json()[0]["read"] is True
    assert client.post(f"{API}/app/notifications/read-all", headers=h).json() == {"ok": True}
    assert process_deliveries(db) == 1 and process_deliveries(db) == 0
    assert [(mail["to"], mail["subject"]) for mail in outbox] == [(world.student.email, "Grade posted for Essay")]
    assert client.delete(path, headers=h).json() == {"deleted": True}


def test_a_failing_mail_server_is_tried_again_and_then_given_up(world, db, monkeypatch):
    monkeypatch.setattr("app.controllers.reminders.deliver_email", lambda *a, **k: False)
    notify(db, world.student, "grade_posted", ESSAY)
    mail, now = db.scalar(select(NotificationDelivery)), utcnow()
    for attempt in range(1, 6):
        now += timedelta(hours=1)
        assert process_deliveries(db, now) == 1 and mail.attempts == attempt
    assert (mail.status, mail.next_attempt_at) == ("failed", None) and process_deliveries(db, now) == 0


def test_retry_waits_for_backoff_then_stops_after_success(world, db, monkeypatch):
    outcomes = iter([False, True])
    monkeypatch.setattr("app.controllers.reminders.deliver_email", lambda *a, **k: next(outcomes))
    now = utcnow()
    note = notify(db, world.student, "grade_posted", ESSAY, now=now)
    mail = db.scalar(select(NotificationDelivery).where(NotificationDelivery.notification_id == note.id))
    assert process_deliveries(db, now) == 1
    retry = now + timedelta(seconds=60)
    assert (mail.attempts, mail.status, mail.next_attempt_at) == (1, "queued", retry)
    assert process_deliveries(db, retry - timedelta(seconds=1)) == 0
    assert process_deliveries(db, retry) == 1
    db.refresh(mail)
    assert (mail.attempts, mail.status, mail.last_error, mail.next_attempt_at) == (2, "simulated", None, None)
    assert process_deliveries(db, retry + timedelta(days=1)) == 0


def test_quiet_hours_and_switched_off_channels(world, db):
    pref = db.get(UserPreferences, world.student.id)
    pref.quiet_hours_start, pref.quiet_hours_end = "00:00", "23:59"
    note = notify(db, world.student, "grade_posted", ESSAY)
    delivery = db.scalar(select(NotificationDelivery).where(NotificationDelivery.notification_id == note.id))
    assert delivery.status == "deferred" and delivery.next_attempt_at > utcnow()

    pref.events = {"grade_posted": False}
    assert notify(db, world.student, "grade_posted", ESSAY) is None
    pref.events, pref.channels = {}, {"email": False}
    assert notify(db, world.student, "grade_posted", ESSAY)
    assert len(db.scalars(select(Notification)).all()) == 2 and len(db.scalars(select(NotificationDelivery)).all()) == 1


def test_notification_templates(client, world, db):
    h, path = world.h(world.admin), f"{API}/app/notification-templates"
    rows = client.get(path, headers=h).json()
    assert any(r["kind"] == "otp_email" and r["locked"] for r in rows)
    ok = client.put(f"{path}/grade_posted", headers=h, json={"title": "Marked: {title}"})
    assert ok.status_code == 200 and ok.json()["customized"] is True
    db.expire_all()
    assert notify(db, world.student, "grade_posted", ESSAY).title == "Marked: Essay"
    for kind, code in (("reminder", "INVALID_TEMPLATE"), ("otp_email", "TEMPLATE_LOCKED")):
        bad = client.put(f"{path}/{kind}", headers=h, json={"title": "{secret}"})
        assert (bad.status_code, bad.json()["code"]) == (400, code)
    assert client.delete(f"{path}/grade_posted", headers=h).json()["customized"] is False
    assert client.put(f"{path}/nothing", headers=h, json={"title": "x"}).status_code == 404
    assert client.get(path, headers=world.h(world.student)).status_code == 403
