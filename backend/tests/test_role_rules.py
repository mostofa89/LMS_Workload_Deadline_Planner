"""What each role may do to other people's roles and accounts."""

from __future__ import annotations

import pytest

AUTH = "/api/v1/auth"
REASON = {"reason": "Testing the rules"}


@pytest.fixture
def call(client):
    def send(who, method, path, **options):
        return client.request(method, AUTH + path, headers=who.headers, **options)

    return send


def new_user(role):
    return {"email": f"new-{role}@example.com", "full_name": "New User", "role_key": role}


def refusal(response):
    return response.status_code, response.json()["code"]


def test_only_a_super_administrator_can_make_another(call, account):
    admin, boss, sam = account("admin", "admin"), account("boss", "superadmin"), account("sam", "student")
    grant = {"role_key": "superadmin", "scope_type": "institution"}
    attempts = [(f"/admin/users/{sam.id}/roles", grant), ("/admin/users", new_user("superadmin")),
                ("/registration-keys", {"role_key": "superadmin"})]

    for path, body in [(f"/admin/users/{admin.id}/roles", grant), *attempts]:
        assert refusal(call(admin, "POST", path, json=body)) == (403, "ESCALATION_DENIED")

    assert call(admin, "GET", "/me").json()["roles"] == ["admin"]
    assert call(admin, "GET", "/registration-keys").json() == []
    assert [call(boss, "POST", path, json=body).status_code for path, body in attempts] == [201, 201, 201]
    assert call(admin, "POST", "/admin/users", json=new_user("admin")).status_code == 201
