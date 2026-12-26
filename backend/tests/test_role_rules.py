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


@pytest.mark.parametrize("helper, actions", [
    ("registrar", ["/admin/users/{}/status"]),
    ("support", ["/admin/accounts/{}/mfa-reset", "/admin/accounts/{}/sign-out", "/admin/accounts/{}/unlock"]),
])
def test_only_administrators_can_act_on_an_administrator(call, account, helper, actions):
    actor, admin, other = account("helper", helper), account("admin", "admin"), account("other", "admin")
    sam = account("sam", "student")
    body = {"status": "disabled", **REASON}

    for path in actions:
        assert refusal(call(actor, "POST", path.format(admin.id), json=body)) == (403, "ESCALATION_DENIED")
        assert call(actor, "POST", path.format(sam.id), json=body).status_code == 200
        assert call(admin, "GET", "/me").status_code == 200  # still active and signed in
        assert call(admin, "POST", path.format(other.id), json=body).status_code == 200


@pytest.mark.parametrize("role", ["admin", "superadmin"])
@pytest.mark.parametrize("capability", ["roles.read", "roles.write"])
def test_administrators_cannot_lose_the_permissions_to_manage_roles(call, account, role, capability):
    admin, path = account("admin", "admin"), f"/admin/permissions/{role}"

    refused = call(admin, "PUT", path, json={"overrides": {capability: False, "advising.read": False}})

    assert refusal(refused) == (403, "CORE_PERMISSION")
    assert call(admin, "GET", "/admin/permissions").json() == {}  # nothing was saved


def test_other_permissions_can_still_be_changed(call, account):
    admin = account("admin", "admin")

    for role, overrides in [("admin", {"advising.read": False, "roles.write": True}),
                            ("department_head", {"roles.read": False})]:
        assert call(admin, "PUT", f"/admin/permissions/{role}", json={"overrides": overrides}).status_code == 200
        assert call(admin, "GET", "/admin/permissions").json()[role] == overrides


@pytest.mark.parametrize("role", ["student", "parent"])
def test_a_registrar_can_add_students_and_parents(call, account, role):
    registrar = account("rita", "registrar")

    assert call(registrar, "POST", "/admin/users", json=new_user(role)).json()["roles"] == [role]


def test_a_registrar_can_issue_student_keys_but_no_staff_power(call, account):
    registrar = account("rita", "registrar")

    issued = {role: call(registrar, "POST", "/registration-keys", json={"role_key": role}).status_code
              for role in ("student", "instructor", "support", "admin", "superadmin")}

    assert issued == {"student": 201, "instructor": 403, "support": 403, "admin": 403, "superadmin": 403}
