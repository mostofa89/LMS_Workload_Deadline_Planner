"""Pages about the whole institution need a permission for the whole institution, not only for one department."""

from __future__ import annotations

import pytest

from tests.features.conftest import API, make_user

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
