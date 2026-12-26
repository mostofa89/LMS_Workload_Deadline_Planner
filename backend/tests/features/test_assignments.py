"""Assessments on the web pages: creating, publishing, moving a due date and who sees what (feature 5)."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from app.controllers.assessments import publish_scheduled
from app.database import utcnow
from app.models import Notification
from tests.features.conftest import API, make_assessment


def _create(client, world, **over):
    body = {
        "courseId": str(world.s1.id),
        "title": "Lab 1",
        "type": "assignment",
        "dueAt": (utcnow() + timedelta(days=10)).isoformat(),
        "estimatedHours": 4,
        "maxMarks": 50,
        "weightage": 10,
        "latePolicy": "per_day_10",
        "publish": True,
        **over,
    }
    return client.post(f"{API}/app/assessments", headers=world.h(world.instructor), json=body)


def test_create_and_publish_notifies_students(client, world, db):
    r = _create(client, world)
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "published" and r.json()["latePolicy"].startswith("−10% per day")
    assert (
        db.scalar(
            select(Notification).where(
                Notification.user_id == world.student.id, Notification.kind == "assessment_published"
            )
        )
        is not None
    )
    rows = client.get(f"{API}/app/assessments", headers=world.h(world.instructor)).json()
    assert rows[0]["totalStudents"] == 12


def test_naive_datetime_rejected(client, world):
    r = _create(client, world, dueAt="2030-01-01T10:00:00")
    assert r.status_code == 422


def test_students_only_see_published_work(client, world, db):
    make_assessment(db, world.s1, title="Draft one", state="draft")
    make_assessment(db, world.s1, title="Live one")
    student = {a["title"] for a in client.get(f"{API}/app/assignments", headers=world.h(world.student)).json()}
    staff = {a["title"] for a in client.get(f"{API}/app/assignments", headers=world.h(world.instructor)).json()}
    assert student == {"Live one"} and staff == {"Draft one", "Live one"}


def test_clash_warning_blocks_publish_until_confirmed(client, world, db):
    due = utcnow() + timedelta(days=8)
    make_assessment(db, world.s2, kind="exam", weight=30, due=due, title="AI Midterm")
    draft = make_assessment(db, world.s1, kind="exam", weight=30, due=due + timedelta(hours=2), state="draft")
    h = world.h(world.instructor)
    r = client.post(f"{API}/assessments/{draft.id}/publish", headers=h, json={"confirm_warnings": False})
    assert r.status_code == 409 and r.json()["code"] == "PUBLISH_WARNINGS"
    details = r.json()["details"]
    assert details["warnings"][0]["code"] == "CLASH" and details["warnings"][0]["affected_students"] == 12
    assert len(details["suggestions"]) == 3
    assert all(s["clashing_students"] == 0 for s in details["suggestions"])
    ok = client.post(f"{API}/assessments/{draft.id}/publish", headers=h, json={"confirm_warnings": True})
    assert ok.status_code == 200 and ok.json()["state"] == "published"


def test_reschedule_needs_confirmation_and_version(client, world, db):
    a = make_assessment(db, world.s1, title="Essay")
    h = world.h(world.instructor)
    new_due = (a.due_at + timedelta(days=2)).isoformat()
    first = client.patch(
        f"{API}/assessments/{a.id}", headers=h, json={"expected_version": a.version, "due_at": new_due}
    )
    assert first.status_code == 409 and first.json()["code"] == "RESCHEDULE_CONFIRMATION_REQUIRED"
    ok = client.patch(
        f"{API}/assessments/{a.id}",
        headers=h,
        json={"expected_version": a.version, "due_at": new_due, "confirm_reschedule": True},
    )
    assert ok.status_code == 200 and ok.json()["version"] == 2
    stale = client.patch(f"{API}/assessments/{a.id}", headers=h, json={"expected_version": 1, "title": "x"})
    assert stale.status_code == 409 and stale.json()["code"] == "VERSION_CONFLICT"
    assert db.scalar(select(Notification).where(Notification.kind == "assessment_rescheduled")) is not None


def test_ta_without_capability_cannot_create(client, world):
    body = {"courseId": str(world.s1.id), "title": "X", "dueAt": (utcnow() + timedelta(days=3)).isoformat()}
    assert client.post(f"{API}/app/assessments", headers=world.h(world.ta), json=body).status_code == 403


def test_cancel_hides_from_students(client, world, db):
    a = make_assessment(db, world.s1, title="Gone")
    r = client.post(
        f"{API}/assessments/{a.id}/cancel", headers=world.h(world.instructor), json={"reason": "Moved to next term"}
    )
    assert r.json()["state"] == "canceled"
    assert client.get(f"{API}/app/assignments", headers=world.h(world.student)).json() == []


def test_another_institution_finds_nothing(client, world, db):
    a = make_assessment(db, world.s1)
    h = world.h(world.foreign)
    for method, path, body in (("GET", "", None), ("PATCH", "", {"expected_version": 1}), ("POST", "/publish", {}),
                               ("POST", "/cancel", {"reason": "Not mine"})):
        assert client.request(method, f"{API}/assessments/{a.id}{path}", headers=h, json=body).status_code == 404
    assert client.get(f"{API}/app/assignments/{a.id}", headers=h).status_code == 404
    body = {"courseId": str(world.s1.id), "title": "X", "dueAt": (utcnow() + timedelta(days=3)).isoformat()}
    assert client.post(f"{API}/app/assessments", headers=h, json=body).status_code == 404


def test_work_is_published_at_its_time(client, world, db):
    a = make_assessment(db, world.s1, state="draft")
    later = utcnow() + timedelta(days=1)
    answer = client.post(f"{API}/assessments/{a.id}/publish", headers=world.h(world.instructor),
                         json={"publish_at": later.isoformat()})
    assert answer.json()["state"] == "scheduled"
    assert client.get(f"{API}/app/assignments", headers=world.h(world.student)).json() == []
    old = f"{API}/academics/assessments/{a.id}/extensions"  # the older address hides it as well
    body = {"requested_due_at": (a.due_at + timedelta(days=2)).isoformat(), "reason": "I will be away"}
    assert client.post(old, headers=world.h(world.student), json=body).status_code == 404
    assert (publish_scheduled(db), publish_scheduled(db, later + timedelta(minutes=1))) == (0, 1)
    assert [x["id"] for x in client.get(f"{API}/app/assignments", headers=world.h(world.student)).json()] == [str(a.id)]
