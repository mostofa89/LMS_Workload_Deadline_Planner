"""Extension requests on the web pages, from the request to the decision (feature 7)."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from app.models import DueDateOverride, Notification, Record
from tests.features.conftest import API, make_assessment


def _request(client, world, a, days=2):
    return client.post(
        f"{API}/app/extensions",
        headers=world.h(world.student),
        json={
            "assignmentId": str(a.id),
            "requestedDeadline": (a.due_at + timedelta(days=days)).isoformat(),
            "reason": "Medical appointment",
        },
    )


def test_extension_approval_moves_due_date(client, world, db):
    a = make_assessment(db, world.s1, title="Ext me")
    req = _request(client, world, a)
    assert req.status_code == 201 and req.json()["status"] == "pending"
    rid = req.json()["id"]
    assert _request(client, world, a).json()["code"] == "EXTENSION_ALREADY_OPEN"
    short = client.post(
        f"{API}/app/extensions/{rid}/review",
        headers=world.h(world.instructor),
        json={"decision": "approved", "comment": "ok"},
    )
    assert short.status_code == 400  # the comment is too short
    ok = client.post(
        f"{API}/app/extensions/{rid}/review",
        headers=world.h(world.instructor),
        json={"decision": "approved", "comment": "Approved, get well soon"},
    )
    assert ok.json()["status"] == "approved" and ok.json()["reviewedBy"] == "Ivan Instructor"
    override = db.scalar(select(DueDateOverride).where(DueDateOverride.assessment_id == a.id))
    assert override is not None and override.student_id == world.student.id
    card = client.get(f"{API}/app/assignments/{a.id}", headers=world.h(world.student)).json()
    assert card["extendedDeadline"] is not None
    again = client.post(
        f"{API}/app/extensions/{rid}/review",
        headers=world.h(world.instructor),
        json={"decision": "rejected", "comment": "Changed my mind"},
    )
    assert again.status_code == 409


def test_long_extension_needs_coordinator(client, world, db):
    a = make_assessment(db, world.s1, title="Long")
    rid = _request(client, world, a, days=14).json()["id"]
    step = client.post(
        f"{API}/app/extensions/{rid}/review",
        headers=world.h(world.instructor),
        json={"decision": "approved", "comment": "Fine by me"},
    ).json()
    assert step["stage"] == "pending_coordinator"
    final = client.post(
        f"{API}/app/extensions/{rid}/review",
        headers=world.h(world.coordinator),
        json={"decision": "approved", "comment": "Coordinator approves"},
    )
    assert final.json()["status"] == "approved"


def test_counter_offer_and_withdraw(client, world, db):
    a = make_assessment(db, world.s1)
    rid = _request(client, world, a).json()["id"]
    counter = client.post(
        f"{API}/app/extensions/{rid}/review",
        headers=world.h(world.instructor),
        json={
            "decision": "counter_offered",
            "comment": "One day only",
            "approvedDeadline": (a.due_at + timedelta(days=1)).isoformat(),
        },
    )
    assert counter.json()["status"] == "counter_offered"
    assert (
        client.post(f"{API}/app/extensions/{rid}/withdraw", headers=world.h(world.student)).json()["status"]
        == "withdrawn"
    )
    assert client.post(f"{API}/app/extensions/{rid}/withdraw", headers=world.h(world.student)).status_code == 409


def test_other_instructor_cannot_review(client, world, db):
    a = make_assessment(db, world.s1)
    rid = _request(client, world, a).json()["id"]
    r = client.post(
        f"{API}/app/extensions/{rid}/review",
        headers=world.h(world.instructor2),
        json={"decision": "approved", "comment": "Not my course"},
    )
    assert r.status_code == 403
    assert all(x["id"] != rid for x in client.get(f"{API}/app/extensions", headers=world.h(world.instructor2)).json())


def test_advisor_review_notifies_instructor(client, world, db):
    a = make_assessment(db, world.s1)
    rid = _request(client, world, a).json()["id"]
    listed = client.get(f"{API}/app/advisees/extensions", headers=world.h(world.advisor)).json()
    assert [x["id"] for x in listed] == [rid]
    r = client.post(
        f"{API}/app/extensions/{rid}/advise",
        headers=world.h(world.advisor),
        json={"recommendation": "support", "comment": "Student has a documented condition"},
    )
    assert r.status_code == 200 and r.json()["comments"][-1]["role"] == "advisor"
    assert (
        db.scalar(
            select(Notification).where(
                Notification.user_id == world.instructor.id, Notification.kind == "extension_reviewed"
            )
        )
        is not None
    )
    stranger = client.post(
        f"{API}/app/extensions/{rid}/advise",
        headers=world.h(world.helpdesk),
        json={"recommendation": "info", "comment": "Not disputed yet"},
    )
    assert stranger.status_code == 404


def test_support_disputes_are_audited(client, world, db):
    assert client.get(f"{API}/app/support/disputes", headers=world.h(world.helpdesk)).json() == []
    assert db.scalar(select(Record).where(Record.action == "read.extension_disputes")) is not None
    assert client.get(f"{API}/app/support/disputes", headers=world.h(world.advisor)).status_code == 403


def test_both_addresses_work_on_the_same_request(client, world, db):
    a = make_assessment(db, world.s1)
    rid = _request(client, world, a, days=14).json()["id"]
    old = f"{API}/academics"
    listed = client.get(f"{old}/assessments/{a.id}/extensions", headers=world.h(world.instructor)).json()
    assert [(x["id"], x["status"]) for x in listed] == [(rid, "pending")]
    again = {"requested_due_at": (a.due_at + timedelta(days=3)).isoformat(), "reason": "I was in hospital"}
    path = f"{old}/assessments/{a.id}/extensions"
    assert client.post(path, headers=world.h(world.student), json=again).status_code == 409
    done = client.patch(f"{old}/extensions/{rid}/review", headers=world.h(world.instructor),
                        json={"decision": "approved", "review_note": "Get well"}).json()
    assert (done["status"], done["reviewed_by"]) == ("approved", str(world.instructor.id))
    (card,) = client.get(f"{API}/app/extensions", headers=world.h(world.student)).json()
    assert (card["status"], card["reviewedBy"], card["comments"][-1]["text"]) == (
        "approved", "Ivan Instructor", "Get well")


def test_another_institution_finds_no_request(client, world, db):
    a = make_assessment(db, world.s1)
    rid = _request(client, world, a).json()["id"]
    h = world.h(world.foreign)
    for step, body in (("review", {"decision": "approved", "comment": "Not mine"}),
                       ("advise", {"recommendation": "info", "comment": "Not mine"})):
        assert client.post(f"{API}/app/extensions/{rid}/{step}", headers=h, json=body).status_code == 404
