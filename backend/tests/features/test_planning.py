"""The study planner, balancing between courses and time tracking (features 14, 15 and 16)."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from app.controllers.reminders import send_digests
from app.database import utcnow
from app.models import DeadlineChangeRequest, Notification, Record, UserPreferences
from tests.features.conftest import API, make_assessment


def test_planner_generate_accept_move_delete(client, world, db):
    make_assessment(db, world.s1, effort=6, due=utcnow() + timedelta(days=6), title="Plan me")
    h = world.h(world.student)
    summary = client.post(f"{API}/study-plan/regenerate", headers=h).json()
    assert summary["created"] >= 1 and summary["unscheduled"] == []
    blocks = client.post(f"{API}/app/study-blocks/generate", headers=h).json()
    assert blocks and all(b["taskTitle"] == "Plan me" for b in blocks) and all(b["aiGenerated"] for b in blocks)
    first = blocks[0]
    assert client.post(f"{API}/app/study-blocks/{first['id']}/accept", headers=h).json()["accepted"] is True
    moved = client.patch(
        f"{API}/app/study-blocks/{first['id']}",
        headers=h,
        json={"date": first["date"], "startTime": "06:00", "endTime": "07:00"},
    )
    assert moved.status_code == 200 and moved.json()["startTime"] == "06:00"
    if len(blocks) > 1:
        second = blocks[1]
        clash = client.patch(
            f"{API}/app/study-blocks/{second['id']}",
            headers=h,
            json={"date": first["date"], "startTime": "06:30", "endTime": "07:30"},
        )
        assert clash.status_code == 409
    assert client.delete(f"{API}/app/study-blocks/{first['id']}", headers=h).json() == {"deleted": True}
    assert client.get(f"{API}/app/study-blocks", headers=world.h(world.instructor)).status_code == 403


def test_planner_respects_logged_time(client, world, db):
    a = make_assessment(db, world.s1, effort=2, due=utcnow() + timedelta(days=4))
    h = world.h(world.student)
    client.post(f"{API}/app/timer-sessions", headers=h, json={"taskId": str(a.id), "minutes": 120, "mode": "focus"})
    assert client.post(f"{API}/study-plan/regenerate", headers=h).json()["created"] == 0


def test_instructor_workload_and_swap_review(client, world, db):
    rows = client.get(f"{API}/app/instructor-workload", headers=world.h(world.coordinator)).json()
    ivan = next(r for r in rows if r["instructor"] == "Ivan Instructor")
    assert ivan["courses"] == 1 and ivan["students"] == 12 and ivan["weeklyHours"] == 3.0  # 1.5 h class + 1.5 h prep
    a = make_assessment(db, world.s1)
    swap = DeadlineChangeRequest(
        assessment_id=a.id,
        requested_by=world.instructor.id,
        proposed_due_at=a.due_at + timedelta(days=3),
        reason="Clashes with CSE422 exam",
    )
    db.add(swap)
    db.flush()
    listed = client.get(f"{API}/app/deadline-swaps", headers=world.h(world.coordinator)).json()
    assert listed[0]["status"] == "pending"
    decided = client.post(
        f"{API}/app/deadline-swaps/{swap.id}/review",
        headers=world.h(world.coordinator),
        json={"decision": "approved", "comment": "Moved to avoid the clash"},
    ).json()
    assert decided["status"] == "approved"
    db.refresh(a)
    assert a.due_at == swap.proposed_due_at and a.version == 2
    again = client.post(
        f"{API}/app/deadline-swaps/{swap.id}/review",
        headers=world.h(world.coordinator),
        json={"decision": "rejected", "comment": "Too late now"},
    )
    assert again.status_code == 409


def test_timer_sessions_and_advisor_view(client, world, db):
    a = make_assessment(db, world.s1, effort=5, title="Timed")
    h = world.h(world.student)
    assert client.post(
        f"{API}/app/timer-sessions", headers=h, json={"taskId": str(a.id), "minutes": 25, "mode": "break"}
    ).json() == {"stored": False}
    saved = client.post(
        f"{API}/app/timer-sessions", headers=h, json={"taskId": str(a.id), "minutes": 50, "mode": "focus"}
    )
    assert saved.status_code == 201 and saved.json()["minutes"] == 50 and saved.json()["courseCode"] == "CSE470"
    assert client.get(f"{API}/app/timer-sessions", headers=h).json()[0]["taskTitle"] == "Timed"
    advisor = world.h(world.advisor)
    assert client.get(f"{API}/app/advisees/{world.student.id}/time-tracking", headers=advisor).status_code == 404
    db.get(UserPreferences, world.student.id).advisor_visibility = "detail"
    db.flush()
    out = client.get(f"{API}/app/advisees/{world.student.id}/time-tracking", headers=advisor).json()
    row = next(r for r in out["rows"] if r["title"] == "Timed")
    assert row["loggedHours"] == 0.83 and row["estimateSource"] == "instructor"
    assert db.scalar(select(Record).where(Record.action == "read.advisee_time_logs")) is not None


def test_another_institution_decides_nothing(client, world, db):
    a = make_assessment(db, world.s1)
    swap = DeadlineChangeRequest(assessment_id=a.id, requested_by=world.instructor.id,
                                 proposed_due_at=a.due_at + timedelta(days=3), reason="Exam week")
    db.add(swap)
    db.flush()
    h = world.h(world.foreign)
    path = f"{API}/app/deadline-swaps/{swap.id}/review"
    assert client.post(path, headers=h, json={"decision": "approved", "comment": "Not mine"}).status_code == 404
    assert client.get(f"{API}/app/advisees/{world.student.id}/time-tracking", headers=h).status_code == 403
    assert client.get(f"{API}/app/deadline-swaps", headers=h).json() == []


def test_the_weekly_digest(world, db):
    make_assessment(db, world.s1, kind="exam", effort=6)
    db.get(UserPreferences, world.student.id).digest = "daily"
    db.flush()
    assert (send_digests(db), send_digests(db)) == (1, 0)
    note = db.scalar(select(Notification).where(Notification.user_id == world.student.id))
    assert note.kind == "digest" and "hours of estimated work" in note.body
