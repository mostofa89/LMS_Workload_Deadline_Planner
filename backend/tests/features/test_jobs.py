"""The background jobs, and the journey of one assignment through the whole app."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import database, jobs
from app.config import get_settings
from app.controllers import predictions
from app.controllers.security import hash_password
from app.database import utcnow
from app.models import AuthSession, JobRun, ModelVersion, NotificationDelivery, ReportExport, UserRole
from tests.features.conftest import API, make_assessment

PASSWORD = "Correct-horse-battery-42"


@pytest.fixture(autouse=True)
def same_database(db, monkeypatch):
    """The jobs open their own sessions. Here those share the test's connection."""

    def session():
        return Session(bind=db.get_bind(), join_transaction_mode="create_savepoint", autoflush=False)

    monkeypatch.setattr(database, "SessionLocal", session)


def test_a_tick_runs_every_job_once_per_period(world, db):
    make_assessment(db, world.s1, due=utcnow() + timedelta(hours=10))
    now = utcnow()
    first = jobs.tick(now)
    assert first["deadline_reminders"] == {"skipped": False, "failed": False, "result": 12}
    assert first["due"]["deliveries"] >= 12
    assert not [name for name, _, _ in jobs.PERIODIC if first[name].get("failed")]
    second = jobs.tick(now)
    assert all(second[name] == {"skipped": True} for name, _, _ in jobs.PERIODIC)
    assert set(db.scalars(select(JobRun.job_name))) == {name for name, _, _ in jobs.PERIODIC}


def test_a_failed_job_is_undone_and_runs_again(world, db):
    def save_then_fail(session):
        make_assessment(session, world.s1, title="Half done")
        raise RuntimeError("halfway")

    assert jobs.run_once("sample", "today", save_then_fail)["failed"] is True
    run = db.scalar(select(JobRun))
    assert (run.status, run.error) == ("failed", "RuntimeError")
    assert jobs.run_once("sample", "today", lambda session: 5) == {"skipped": False, "failed": False, "result": 5}
    assert jobs.run_once("sample", "today", lambda session: 5) == {"skipped": True}


def test_a_scheduled_assessment_is_published_and_a_waiting_report_is_built(client, world, db, monkeypatch, tmp_path):
    monkeypatch.setattr(get_settings(), "upload_dir", str(tmp_path))
    now = utcnow()
    a = make_assessment(db, world.s1, state="scheduled", publish_at=now - timedelta(minutes=1))
    period = {"date_from": str(world.today), "date_to": str(world.today)}
    report = ReportExport(requested_by=world.admin.id, kind="deadlines", file_format="xlsx", filters=period)
    report.created_at = now - timedelta(minutes=1)
    db.add(report)
    db.flush()
    done = jobs.tick(now)["due"]
    db.expire_all()
    assert (done["published"], a.state) == (1, "published")
    assert (done["reports"], report.status) == (1, "ready")


def test_queued_training_is_done_once(client, world, db, monkeypatch, tmp_path):
    monkeypatch.setattr(get_settings(), "model_dir", str(tmp_path))
    monkeypatch.setattr(predictions, "TRAINERS", {task: predictions.TRAINERS[task] for task in ("deadline_miss", "grading")})
    real = predictions.train_model
    monkeypatch.setattr(predictions, "train_model", lambda db, task, by: real(db, task, by, rows=300, fast=True))
    assert client.post(f"{API}/app/ml/retrain", headers=world.h(world.admin)).status_code == 200
    assert jobs.train_queued_models() == 2
    assert jobs.train_queued_models() == 0
    assert set(db.scalars(select(JobRun.status))) == {"succeeded"}
    assert set(db.scalars(select(ModelVersion.status))) == {"candidate"}


def test_cleanup_removes_only_what_expired_long_ago(world, db):
    world.h(world.student)
    world.h(world.admin)
    old, recent = db.scalars(select(AuthSession)).all()
    old.expires_at, recent.expires_at = utcnow() - timedelta(days=31), utcnow() - timedelta(days=29)
    make_assessment(db, world.s1, due=utcnow() + timedelta(hours=10))
    jobs.tick()
    assert db.scalars(select(AuthSession.id)).all() == [recent.id]
    jobs.retention_cleanup(db, utcnow() + timedelta(days=8))
    assert {body for body in db.scalars(select(NotificationDelivery.body))} == {None}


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


def test_specified_user_journey(client, world, db):
    """Student signs in, instructor creates an assessment, student is notified, submits, the TA grades, the
    student sees the grade, requests an extension on the next one, the instructor approves, workload moves,
    and the advisor sees it. Every step goes through the public API."""
    # The fixture's TA is narrowed to read-only; this journey's TA may grade.
    for grant in db.scalars(select(UserRole).where(UserRole.user_id == world.ta.id)):
        grant.granted_capabilities = None
    world.student.password_hash = hash_password(PASSWORD)
    db.flush()
    login = client.post(f"{API}/auth/login", json={"email": world.student.email, "password": PASSWORD})
    assert login.status_code == 200 and login.json()["status"] == "authenticated"
    student = {"Authorization": f"Bearer {login.json()['access_token']}"}

    first = _create(client, world, title="Journey essay", dueAt=(utcnow() + timedelta(days=3)).isoformat())
    assert first.status_code == 201, first.text
    first_id = first.json()["id"]
    kinds = {n["kind"] for n in client.get(f"{API}/app/notifications", headers=student).json()}
    assert "assessment_published" in kinds, kinds

    sub = client.post(f"{API}/app/assignments/{first_id}/submit", headers=student, json={"note": "my essay"})
    assert sub.status_code == 201 and sub.json()["onTime"] is True
    graded = client.post(
        f"{API}/app/grading-queue/{sub.json()['id']}/grade",
        headers=world.h(world.ta),
        json={"marks": 42, "feedback": "Clear argument"},
    )
    assert graded.status_code == 200, graded.text
    card = client.get(f"{API}/app/assignments/{first_id}", headers=student).json()
    assert card["status"] == "graded" and card["feedback"] == "Clear argument"

    second = _create(
        client, world, title="Journey lab", dueAt=(utcnow() + timedelta(days=2)).isoformat(), estimatedHours=8
    )
    second_id = second.json()["id"]
    week_before = client.get(f"{API}/app/workload/week", headers=student).json()
    req = client.post(
        f"{API}/app/extensions",
        headers=student,
        json={
            "assignmentId": second_id,
            "requestedDeadline": (utcnow() + timedelta(days=5)).isoformat(),  # within the instructor's limit
            "reason": "Family emergency this week",
        },
    )
    assert req.status_code == 201, req.text
    review = client.post(
        f"{API}/app/extensions/{req.json()['id']}/review",
        headers=world.h(world.instructor),
        json={"decision": "approved", "comment": "Approved, take care"},
    )
    assert review.status_code == 200 and review.json()["status"] == "approved", review.text
    assert client.get(f"{API}/app/assignments/{second_id}", headers=student).json()["extendedDeadline"] is not None
    week_after = client.get(f"{API}/app/workload/week", headers=student).json()
    assert week_after != week_before  # the lab's 8 hours moved out of this week

    # The student lets their advisor see detail; the advisor then sees the work, including the moved deadline.
    prefs = client.get(f"{API}/me/preferences", headers=student).json()
    assert (
        client.put(f"{API}/me/preferences", headers=student, json={**prefs, "advisor_visibility": "detail"}).status_code
        == 200
    )
    advisees = client.get(f"{API}/app/advisees", headers=world.h(world.advisor)).json()
    assert [(r["name"], r["visibility"]) for r in advisees] == [(world.student.full_name, "detail")]
    tracking = client.get(f"{API}/app/advisees/{world.student.id}/time-tracking", headers=world.h(world.advisor)).json()
    lab = next(r for r in tracking["rows"] if r["title"] == "Journey lab")
    assert lab["dueAt"] > (utcnow() + timedelta(days=4)).isoformat()[:10], lab  # the extended date
