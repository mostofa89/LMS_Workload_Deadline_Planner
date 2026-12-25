"""Feature F2 — Role-Based Access Control, end to end through the HTTP API.

Covers: the capability catalog endpoint, custom role creation, granting and revoking roles,
privilege-escalation prevention, per-institution permission overrides (and their enforcement),
and the access rules for non-administrators.
"""

from __future__ import annotations

import pytest

from app.controllers.controls import ensure_system_roles
from app.models import Institution, User
from tests.test_auth import API, _bearer, _key, _login, _signup
from tests.test_auth_sso_admin import _admin_access


@pytest.fixture
def admin(client, db, institution) -> str:
    access = _admin_access(client, db, institution)
    # Mirror what app.main does at start-up in production: materialise every built-in role.
    ensure_system_roles(db)
    db.commit()
    return access


@pytest.fixture
def member(client, db, institution) -> str:
    """A plain student, signed in."""
    _signup(client, db, institution)
    return _login(client).json()["access_token"]


# ---------------------------------------------------------------- the catalog and listing


def test_students_cannot_use_any_admin_rbac_route(client, member):
    assert client.get(f"{API}/admin/roles", headers=_bearer(member)).status_code == 403
    assert client.post(f"{API}/admin/users", headers=_bearer(member), json={}).status_code == 403
    assert client.get(f"{API}/admin/capabilities", headers=_bearer(member)).status_code == 403


def test_catalog_lists_the_documented_capability_style(client, admin):
    caps = {c["key"] for c in client.get(f"{API}/admin/capabilities", headers=_bearer(admin)).json()}
    assert {"roles.write", "users.write", "regkeys.manage", "auth.manage"} <= caps
    # Capabilities use the same dotted `resource.action` style the specification's examples do.
    assert all("." in c for c in caps)


def test_admin_roles_list_includes_the_built_in_roles(client, admin):
    roles = {r["key"] for r in client.get(f"{API}/admin/roles", headers=_bearer(admin)).json()}
    assert {"student", "instructor", "teaching_assistant", "coordinator", "department_head",
            "advisor", "parent", "registrar", "support", "admin"} <= roles


# ---------------------------------------------------------------- custom roles (no code changes)


def test_admin_creates_custom_role_grants_and_revokes_it(client, admin, member, db, institution):
    body = {"key": "lab_assistant", "name": "Lab Assistant",
            "capabilities": ["courses.read", "users.read"], "default_scope": "section"}
    r = client.post(f"{API}/admin/roles", headers=_bearer(admin), json=body)
    assert r.status_code == 201 and r.json()["is_system"] is False

    target_id = client.get(f"{API}/me", headers=_bearer(member)).json()["id"]
    grant = client.post(f"{API}/admin/users/{target_id}/roles", headers=_bearer(admin),
                        json={"role_key": "lab_assistant", "scope_type": "section",
                              "scope_id": str(institution.id)})
    assert grant.status_code == 201
    me = client.get(f"{API}/me", headers=_bearer(member)).json()
    assert "lab_assistant" in me["roles"] and "courses.read" in me["capabilities"]

    # The same role twice in one scope is refused; revoking takes the capability away again.
    assert client.post(f"{API}/admin/users/{target_id}/roles", headers=_bearer(admin),
                       json={"role_key": "lab_assistant", "scope_type": "section",
                             "scope_id": str(institution.id)}).json()["code"] == "ROLE_ALREADY_GRANTED"
    grant_id = grant.json()["id"]
    assert client.delete(f"{API}/admin/users/{target_id}/roles/{grant_id}",
                         headers=_bearer(admin)).status_code == 204
    me = client.get(f"{API}/me", headers=_bearer(member)).json()
    assert "lab_assistant" not in me["roles"]

    # System roles can't be created or edited through the custom-role endpoints.
    assert client.post(f"{API}/admin/roles", headers=_bearer(admin),
                       json={**body, "key": "instructor"}).json()["code"] == "ROLE_KEY_RESERVED"
    assert client.post(f"{API}/admin/roles", headers=_bearer(admin),
                       json={**body, "capabilities": ["made.up.capability"]}).json()["code"] == \
        "UNKNOWN_CAPABILITY"


def test_a_limited_admin_cannot_grant_capabilities_they_do_not_hold(client, admin, db, institution):
    # A custom role that carries roles.write but little else: its holder can manage roles,
    # yet must not be able to hand out capabilities they don't have themselves.
    limited = client.post(f"{API}/admin/roles", headers=_bearer(admin),
                          json={"key": "role_clerk", "name": "Role Clerk",
                                "capabilities": ["users.read", "roles.write"],
                                "default_scope": "institution"}).json()
    clerk_signup = "clerk@uni.edu"
    _signup(client, db, institution, email=clerk_signup)  # a student to upgrade
    clerk_id = client.get(f"{API}/me", headers=_bearer(_login(client, email=clerk_signup).json()["access_token"])).json()["id"]
    r = client.post(f"{API}/admin/users/{clerk_id}/roles", headers=_bearer(admin),
                    json={"role_key": "role_clerk", "scope_type": "institution"})
    assert r.status_code == 201
    clerk = _login(client, email=clerk_signup).json()["access_token"]

    # The clerk may create roles within their own capability set...
    ok = client.post(f"{API}/admin/roles", headers=_bearer(clerk),
                     json={"key": "reader", "name": "Reader", "capabilities": ["users.read"],
                           "default_scope": "institution"})
    assert ok.status_code == 201
    # ...but reaching for auth.manage (which the clerk lacks) is blocked as an escalation.
    denied = client.post(f"{API}/admin/roles", headers=_bearer(clerk),
                         json={"key": "sneaky", "name": "Sneaky", "capabilities": ["auth.manage"],
                               "default_scope": "institution"})
    assert denied.json()["code"] == "PRIVILEGE_ESCALATION"
    assert limited["capabilities"] == ["roles.write", "users.read"]


# ---------------------------------------------------------------- permission overrides


def test_permission_overrides_change_what_a_role_may_do(client, admin, member):
    me = client.get(f"{API}/me", headers=_bearer(member)).json()
    assert "courses.read" in me["capabilities"]

    # Disable courses.read for the student role in this institution...
    r = client.put(f"{API}/admin/permissions/student", headers=_bearer(admin),
                   json={"overrides": {"courses.read": False}})
    assert r.status_code == 200
    me = client.get(f"{API}/me", headers=_bearer(member)).json()
    assert "courses.read" not in me["capabilities"]

    # ...and restoring the defaults brings it back.
    assert client.put(f"{API}/admin/permissions/student", headers=_bearer(admin),
                      json={"overrides": {}, "reset": True}).status_code == 200
    me = client.get(f"{API}/me", headers=_bearer(member)).json()
    assert "courses.read" in me["capabilities"]


def test_override_rejects_unknown_capability_and_unknown_role(client, admin):
    r = client.put(f"{API}/admin/permissions/student", headers=_bearer(admin),
                   json={"overrides": {"not.a.capability": True}})
    assert r.json()["code"] == "UNKNOWN_CAPABILITY"
    r = client.put(f"{API}/admin/permissions/ghost_role", headers=_bearer(admin),
                   json={"overrides": {"users.read": True}})
    assert r.json()["code"] == "ROLE_NOT_FOUND"


def test_granted_capabilities_can_restrict_a_grant_below_the_role_default(client, admin, member):
    """A grant can hand out fewer capabilities than the role carries (per-assignment subsetting):
    the stored grant lists only `courses.read`, and the viewer role contributes nothing else."""
    client.post(f"{API}/admin/roles", headers=_bearer(admin),
                json={"key": "viewer", "name": "Viewer",
                      "capabilities": ["courses.read", "users.read"],
                      "default_scope": "institution"})
    target_id = client.get(f"{API}/me", headers=_bearer(member)).json()["id"]
    grant = client.post(f"{API}/admin/users/{target_id}/roles", headers=_bearer(admin),
                        json={"role_key": "viewer", "scope_type": "institution",
                              "granted_capabilities": ["courses.read"]})
    assert grant.status_code == 201, grant.text
    assert grant.json()["granted_capabilities"] == ["courses.read"]
    me = client.get(f"{API}/me", headers=_bearer(member)).json()
    assert "courses.read" in me["capabilities"]
    assert "users.read" not in me["capabilities"]  # held by `viewer` but not granted


# ---------------------------------------------------------------- what the admin pages read


def test_admin_lists_only_their_institutions_users(client, admin, member, db):
    other = Institution(name="Other University")
    db.add(other)
    db.flush()
    db.add(User(institution_id=other.id, email="outsider@other.edu", full_name="Out Sider"))
    db.commit()

    users = client.get(f"{API}/admin/users", headers=_bearer(admin)).json()
    student = next(u for u in users if u["email"] == "amara@uni.edu")
    assert student["full_name"] == "Amara Chen"
    assert student["roles"] == ["student"] and student["status"] == "active"
    assert "outsider@other.edu" not in {u["email"] for u in users}
    assert client.get(f"{API}/admin/users", headers=_bearer(member)).status_code == 403


def test_saved_permission_overrides_can_be_read_back(client, admin, member):
    def overrides():
        return client.get(f"{API}/admin/permissions", headers=_bearer(admin)).json()

    url = f"{API}/admin/permissions/advisor"
    assert overrides() == {}
    client.put(url, headers=_bearer(admin), json={"overrides": {"users.write": True, "courses.read": False}})
    assert overrides() == {"advisor": {"users.write": True, "courses.read": False}}
    client.put(url, headers=_bearer(admin), json={"overrides": {}, "reset": True})
    assert overrides() == {}
    assert client.get(f"{API}/admin/permissions", headers=_bearer(member)).status_code == 403
