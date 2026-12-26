"""Pages about the whole institution need a permission for the whole institution, not only for one department."""

from __future__ import annotations

from datetime import timedelta
from uuid import UUID

import pytest
from sqlalchemy import select

from app.database import utcnow
from app.models import (
    AuthSession, ExamSession, Institution, Notification, NotificationDelivery, Record,
    SupportTicket, Term, TicketEvent, UserRole,
)
from tests.features.conftest import API, make_assessment, make_user

TICKET = {"subject": "I can't sign in", "description": "It says my password is wrong", "category": "general"}
PAGES = {
    "support": ["/app/tickets", "/app/support/users"],
    "admin": [
        "/app/admin/overview",
        "/app/audit-logs",
        "/admin/settings",
        "/app/system-thresholds",
    ],
    "registrar": ["/app/exams"],
}


@pytest.mark.parametrize(("role", "path"), [(role, path) for role, paths in PAGES.items() for path in paths])
def test_a_role_for_one_department_does_not_open_it(client, world, db, role, path):
    whole = make_user(db, world.inst, "Whole Institution", role, "institution")
    part = make_user(db, world.inst, "One Department", role, "department", world.dept.id)
    assert client.get(f"{API}{path}", headers=world.h(whole)).status_code == 200
    client.post(f"{API}/app/tickets", headers=world.h(world.student), json=TICKET)
    r = client.get(f"{API}{path}", headers=world.h(part))
    if path == "/app/tickets":  # like everyone else, only their own
        assert r.json() == []
    else:
        assert (r.status_code, r.json()["code"]) == (403, "PERMISSION_DENIED")


def test_a_support_agent_for_one_department_cannot_work_on_every_ticket(client, world, db):
    made = client.post(f"{API}/app/tickets", headers=world.h(world.student), json=TICKET).json()
    part = world.h(make_user(db, world.inst, "One Department", "support", "department", world.dept.id))
    reply = client.post(f"{API}/app/tickets/{made['id']}/reply", headers=part, json={"text": "Hello"})
    assert reply.status_code == 404


def _department_headers(db, world, role):
    return world.h(make_user(db, world.inst, "One Department", role, "department", world.dept.id))


def _write_state(db):
    """Read persisted columns rather than cached objects from the fixture's session."""
    tables = (Institution, Term, ExamSession, SupportTicket, TicketEvent, Record, Notification, NotificationDelivery)
    return {model.__tablename__: db.execute(select(model.__table__).order_by(model.id)).all() for model in tables}


def _denied(client, db, headers, method, path, body=None, *, status=403):
    before = _write_state(db)
    response = client.request(method, API + path, headers=headers, json=body)
    assert response.status_code == status
    assert response.json()["code"] == {403: "PERMISSION_DENIED", 404: "NOT_FOUND"}[status]
    assert _write_state(db) == before


def test_department_registrar_cannot_schedule_or_publish_even_in_own_department(client, world, db):
    exam = make_assessment(db, world.s1, kind="exam", due=utcnow() + timedelta(days=20))
    body = {"assessmentId": str(exam.id), "date": exam.due_at.date().isoformat(), "startTime": "09:00", "room": "A"}
    part = _department_headers(db, world, "registrar")
    whole = world.h(world.registrar)
    foreign = world.h(make_user(db, world.inst2, "Other Registrar", "registrar", "institution"))
    _denied(client, db, part, "POST", "/app/exams", body)
    _denied(client, db, foreign, "POST", "/app/exams", body, status=404)
    assert client.post(f"{API}/app/exams", headers=whole, json=body).status_code == 201
    assert db.scalar(select(ExamSession.room).where(ExamSession.assessment_id == exam.id)) == "A"

    publish = "/app/exams/publish"
    _denied(client, db, part, "POST", publish, {"confirm": True})
    _denied(client, db, foreign, "POST", publish, {"confirm": True}, status=404)
    response = client.post(API + publish, headers=whole, json={"confirm": True})
    assert response.status_code == 200
    assert response.json()["notified"] == len(world.students)
    db.refresh(world.term)
    assert world.term.timetable_published_at is not None
    assert world.term.timetable_published_by == world.registrar.id
    recipients = db.scalars(select(Notification.user_id).where(Notification.kind == "exam_timetable_published"))
    assert set(recipients) == {s.id for s in world.students}
    assert set(db.scalars(select(Record.action))) >= {"academic.exam_scheduled", "academic.exam_timetable_published"}


@pytest.mark.parametrize(("method", "path", "body"), [
    ("PUT", "/admin/settings/workload.spread_days", {"value": 5}),
    ("DELETE", "/admin/settings/workload.spread_days", None),
    ("POST", "/app/system-thresholds/late-per-day", {"value": "12.5"}),
])
def test_department_admin_cannot_write_institution_settings(client, world, db, method, path, body):
    part = _department_headers(db, world, "admin")
    admin = world.h(world.admin)
    if method == "DELETE":
        assert client.put(API + path, headers=admin, json={"value": 5}).status_code == 200

    def settings():
        return {s["key"]: s for s in client.get(f"{API}/admin/settings", headers=admin).json()}

    def thresholds():
        return {s["id"]: s["value"] for s in client.get(f"{API}/app/system-thresholds", headers=admin).json()}

    before = settings(), thresholds()
    _denied(client, db, part, method, path, body)
    assert (settings(), thresholds()) == before
    assert client.request(method, API + path, headers=admin, json=body).status_code == 200
    if method == "POST":
        assert thresholds()["late-per-day"] == "12.5"
        assert settings()["late.default_policy"]["value"]["percent_per_day"] == 12.5
    else:
        row = settings()["workload.spread_days"]
        assert (row["value"], row["overridden"]) == ((5, True) if method == "PUT" else (7, False))
    action = "config.setting_reset" if method == "DELETE" else "config.setting_changed"
    assert action in db.scalars(select(Record.action).where(Record.actor_id == world.admin.id)).all()
    db.refresh(world.inst2)
    assert world.inst2.settings == {}


@pytest.mark.parametrize(("operation", "body"), [
    ("reply", {"text": "Staff only", "internal": True}),
    ("status", {"status": "escalated"}),
])
def test_department_support_has_only_requester_rights(client, world, db, operation, body):
    part = _department_headers(db, world, "support")
    foreign = world.h(make_user(db, world.inst2, "Other Agent", "support", "institution"))
    agent = world.h(world.helpdesk)
    tickets = "/app/tickets"
    own = client.post(API + tickets, headers=part, json=TICKET).json()
    other = client.post(API + tickets, headers=world.h(world.student), json=TICKET).json()
    path = f"{tickets}/{own['id']}/{operation}"
    _denied(client, db, part, "POST", path, body)
    _denied(client, db, part, "POST", f"{tickets}/{other['id']}/{operation}", body, status=404)
    _denied(client, db, foreign, "POST", path, body, status=404)

    response = client.post(API + path, headers=agent, json=body)
    assert response.status_code == 200
    updated = response.json()
    assert updated["version"] == own["version"] + 1
    visible = client.get(API + tickets, headers=part).json()
    assert [row["id"] for row in visible] == [own["id"]]
    assert visible[0]["version"] == updated["version"]
    if operation == "reply":
        assert updated["conversation"][-1]["internal"] is True
        assert visible[0]["conversation"] == own["conversation"]
        assert db.scalar(select(TicketEvent.body).where(TicketEvent.internal.is_(True))) == "Staff only"
        assert db.scalar(select(Notification.id).where(Notification.kind == "ticket_update")) is None
    else:
        assert (visible[0]["status"], visible[0]["priority"]) == ("escalated", "critical")
        assert db.scalar(select(Record.actor_id).where(Record.action == "support.ticket_updated")) == world.helpdesk.id
        assert db.scalar(select(Notification.id).where(Notification.kind == "ticket_update")) is not None
        for status in ("resolved", "open"):
            assert client.post(API + path, headers=part, json={"status": status}).status_code == 200
            assert db.scalar(select(SupportTicket.status).where(SupportTicket.id == UUID(own["id"]))) == status


def test_mixed_grants_do_not_promote_department_admin_to_full_auditor(client, world, db):
    role_id = db.scalar(select(UserRole.role_id).where(UserRole.user_id == world.admin.id))
    db.add(UserRole(user_id=world.helpdesk.id, role_id=role_id, scope_type="department", scope_id=world.dept.id))
    db.add(Record(institution_id=world.inst.id, action="ticket.view", category="access", ip="192.0.2.1"))
    db.flush()
    support, admin = world.h(world.helpdesk), world.h(world.admin)
    lookup = f"{API}/app/support/users?q=Student%2000"
    for headers in (support, world.h(world.registrar)):  # support.read, then user.manage alone
        result = client.get(lookup, headers=headers)
        assert result.status_code == 200
        assert [row["id"] for row in result.json()] == [str(world.student.id)]
    assert client.put(f"{API}/admin/settings/workload.spread_days", headers=admin, json={"value": 5}).status_code == 200
    logs = f"{API}/app/audit-logs"
    limited = client.get(logs, headers=support).json()
    full = client.get(logs, headers=world.h(world.superadmin)).json()
    assert any(r["action"] == "ticket.view" for r in limited)
    assert sum(r["action"] == "support.user_lookup" and r["category"] == "read" for r in full) == 2
    assert any(r["action"] == "ticket.view" and r["ip"] == "192.0.2.1" for r in full)
    assert all(r["category"] in {"security", "access"} and r["ip"] == "" for r in limited)
    assert any(r["action"] == "config.setting_changed" and r["ip"] for r in full)
    assert client.get(f"{API}/app/admin/overview", headers=support).status_code == 403


def test_expired_session_denies_write_even_with_a_fresh_access_token(client, world, db):
    headers = world.h(world.admin)
    session = db.scalars(select(AuthSession).where(AuthSession.user_id == world.admin.id)).one()
    session.expires_at = utcnow() - timedelta(seconds=1)
    db.flush()
    before = _write_state(db)
    response = client.put(f"{API}/admin/settings/workload.spread_days", headers=headers, json={"value": 5})
    assert (response.status_code, response.json()["code"]) == (401, "SESSION_EXPIRED")
    assert _write_state(db) == before
