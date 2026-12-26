"""Support tickets, advising, the audit log and the administrator's page (features 25, 28 and 29)."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select

from app.database import utcnow
from app.models import Notification, User
from tests.features.conftest import API, make_user


def test_ticket_lifecycle(client, world, db):
    h = world.h(world.student)
    ticket = client.post(
        f"{API}/app/tickets",
        headers=h,
        json={
            "subject": "Can't upload",
            "description": "The upload page fails.",
            "category": "general",
            "priority": "high",
        },
    ).json()
    assert ticket["status"] == "open" and ticket["priority"] == "high"
    agent = world.h(world.helpdesk)
    assert len(client.get(f"{API}/app/tickets", headers=agent).json()) == 1
    assert client.get(f"{API}/app/tickets", headers=world.h(world.students[1])).json() == []
    client.post(
        f"{API}/app/tickets/{ticket['id']}/reply",
        headers=agent,
        json={"text": "Internal: check logs", "internal": True},
    )
    reply = client.post(f"{API}/app/tickets/{ticket['id']}/reply", headers=agent, json={"text": "Try again now"}).json()
    assert len(reply["conversation"]) == 3
    student_view = client.get(f"{API}/app/tickets", headers=h).json()[0]
    assert len(student_view["conversation"]) == 2  # the internal note is hidden
    assert (
        client.post(
            f"{API}/app/tickets/{ticket['id']}/reply", headers=h, json={"text": "x", "internal": True}
        ).status_code
        == 403
    )
    escalated = client.post(
        f"{API}/app/tickets/{ticket['id']}/status", headers=agent, json={"status": "escalated"}
    ).json()
    assert escalated["status"] == "escalated" and escalated["priority"] == "critical"
    resolved = client.post(
        f"{API}/app/tickets/{ticket['id']}/status", headers=agent, json={"status": "resolved"}
    ).json()
    assert resolved["status"] == "resolved"
    assert db.scalar(select(Notification).where(Notification.kind == "ticket_update")) is not None
    found = client.get(f"{API}/app/support/users?q=student 0", headers=world.h(world.helpdesk)).json()
    assert found and "permissions" in found[0] and "mfaEnrolled" in found[0]


def test_advisees_and_interventions(client, world, db):
    h = world.h(world.advisor)
    rows = client.get(f"{API}/app/advisees", headers=h).json()
    assert (
        [r["name"] for r in rows] == ["Student 00"]
        and rows[0]["visibility"] == "aggregate"
        and rows[0]["gpaTrend"] == []
    )
    out = client.post(
        f"{API}/app/advisees/{world.student.id}/interventions",
        headers=h,
        json={
            "kind": "meeting",
            "summary": "Discussed planning",
            "followUpOn": (utcnow() + timedelta(days=3)).date().isoformat(),
        },
    )
    assert out.status_code == 200 and out.json()["kind"] == "meeting"
    assert client.get(f"{API}/app/advisees", headers=h).json()[0]["interventionStatus"] == "meeting_scheduled"
    assert (
        client.post(
            f"{API}/app/advisees/{world.students[1].id}/interventions",
            headers=h,
            json={"kind": "call", "summary": "Not my advisee"},
        ).status_code
        == 404
    )


def test_the_audit_log_and_the_overview(client, world, db):
    h, logs = world.h(world.admin), f"{API}/app/audit-logs"
    client.put(f"{API}/admin/settings/workload.spread_days", headers=h, json={"value": 5})
    client.get(f"{API}/app/support/users?q=student", headers=h)
    rows = client.get(logs, headers=h).json()
    assert {(r["action"], r["user"]) for r in rows} >= {("config.setting_changed", "Ada Admin")}
    minimal = client.get(logs, headers=world.h(world.helpdesk)).json()
    assert {r["category"] for r in minimal} <= {"security", "access"} and all(r["ip"] == "" for r in minimal)
    assert client.get(logs, headers=world.h(world.student)).status_code == 403
    client.post(f"{API}/app/tickets", headers=world.h(world.student), json=TICKET)
    overview = client.get(f"{API}/app/admin/overview", headers=h).json()
    people = db.scalar(select(func.count()).where(User.institution_id == world.inst.id))
    assert (overview["totalUsers"], overview["openTickets"], len(overview["userGrowth"])) == (people, 1, 6)
    assert client.get(f"{API}/app/admin/overview", headers=world.h(world.helpdesk)).status_code == 403


TICKET = {"subject": "Can't upload", "description": "The upload page fails.", "category": "general"}


def test_another_institution_sees_nothing_of_this(client, world, db):
    ticket = client.post(f"{API}/app/tickets", headers=world.h(world.student), json=TICKET).json()
    h = world.h(make_user(db, world.inst2, "Other Helpdesk", "support", "institution", world.inst2.id))
    path = f"{API}/app/tickets/{ticket['id']}"
    assert client.get(f"{API}/app/tickets", headers=h).json() == []
    assert client.post(f"{path}/reply", headers=h, json={"text": "Hi"}).status_code == 404
    assert client.post(f"{path}/status", headers=h, json={"status": "resolved"}).status_code == 404
    assert client.get(f"{API}/app/support/users?q=student", headers=h).json() == []
    assert all(r["user"] != "Student 00" for r in client.get(f"{API}/app/audit-logs", headers=h).json())
    other = make_user(db, world.inst2, "Other Advisor", "advisor", "institution", world.inst2.id)
    advised = f"{API}/app/advisees/{world.student.id}/interventions"
    note = {"kind": "call", "summary": "Not my advisee"}
    assert client.post(advised, headers=world.h(other), json=note).status_code == 404
