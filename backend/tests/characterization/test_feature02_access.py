"""Feature 2, access control: who may do what, and every refusal."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlalchemy import delete, func, select

from app.controllers import notifications
from app.controllers.roles import SYSTEM_ROLES, grant_role
from app.models import Institution, PermissionOverride, Record, RegistrationKey, Role, User, UserRole
from tests.characterization.conftest import answer

ADMIN = "/auth/admin"
NOBODY = "00000000-0000-4000-8000-000000000000"
REASON = {"reason": "Requested by the dean"}

# Harmless requests: an allowed caller gets 200, 400 or 404, never a change.
ROUTES = [
    ("GET", f"{ADMIN}/accounts?email=nobody@example.com", None),
    ("POST", f"{ADMIN}/accounts/{NOBODY}/mfa-reset", REASON),
    ("POST", f"{ADMIN}/accounts/{NOBODY}/sign-out", REASON),
    ("POST", f"{ADMIN}/accounts/{NOBODY}/unlock", REASON),
    ("GET", "/auth/registration-keys", None),
    ("POST", "/auth/registration-keys", {"role_key": "parent"}),
    ("POST", f"/auth/registration-keys/{NOBODY}/revoke", REASON),
    ("GET", f"{ADMIN}/users", None),
    ("POST", f"{ADMIN}/users", {"email": "x@example.com", "full_name": " "}),
    ("POST", f"{ADMIN}/users/{NOBODY}/status", {"status": "active", **REASON}),
    ("POST", f"{ADMIN}/users/{NOBODY}/roles", {"role_key": "student", "scope_type": "self"}),
    ("DELETE", f"{ADMIN}/users/{NOBODY}/roles/{NOBODY}", None),
    ("GET", f"{ADMIN}/roles", None),
    ("POST", f"{ADMIN}/roles", {"key": "helper", "name": "Helper", "capabilities": ["nope"]}),
    ("PUT", f"{ADMIN}/roles/{NOBODY}/capabilities", {"capabilities": ["users.read"]}),
    ("GET", f"{ADMIN}/capabilities", None),
    ("GET", f"{ADMIN}/permissions", None),
    ("PUT", f"{ADMIN}/permissions/ghost", {"overrides": {}}),
    ("PATCH", f"{ADMIN}/institution/settings", {"settings": {"nope": 1}}),
]


def test_which_role_may_call_which_route(api, account):
    for role in sorted(SYSTEM_ROLES):
        who = account(role, role)
        for method, path, body in ROUTES:
            api(who, method, path, json=body)
        api.state[role] = [f"{c['call']} -> {c['status']} {(c['body'] or {}).get('code', '') if isinstance(c['body'], dict) else ''}".strip()
                           for c in api.calls]
        api.calls.clear()
    api.check("access_by_role")


def test_an_administrator_without_an_institution(api, person):
    root = person("root", "superadmin", institution_id=None)
    calls = [("GET", f"{ADMIN}/users", None), ("GET", "/auth/registration-keys", None),
             ("PUT", f"{ADMIN}/permissions/student", {"overrides": {}}),
             ("PATCH", f"{ADMIN}/institution/settings", {"settings": {}}),
             ("GET", "/workload/heatmap", None), ("GET", "/workload/term", None), ("GET", "/workload/clashes", None),
             ("POST", "/workload/clashes/scan", None), ("GET", "/workload/early-warning/students", None)]
    for method, path, body in calls:
        api(root, method, path, json=body)
    api.check("access_no_institution")


def test_users(api, account, db):
    admin, sam = account("admin", "admin"), account("sam", "student")
    api(admin, "GET", f"{ADMIN}/users")
    new = {"email": " New@Example.com ", "full_name": "New  User", "role_key": "student", "timezone": "Asia/Dhaka"}
    user = api(admin, "POST", f"{ADMIN}/users", json=new).json()["id"]
    assert answer(api(admin, "POST", f"{ADMIN}/users", json=new)) == (409, "EMAIL_EXISTS")
    assert answer(api(admin, "POST", f"{ADMIN}/users", json={**new, "full_name": " "})) == (400, "NAME_REQUIRED")
    path = f"{ADMIN}/users/{sam.id}/status"
    api(admin, "POST", path, json={"status": "disabled", **REASON})
    assert answer(api(sam, "GET", "/auth/me")) == (401, "SESSION_EXPIRED")
    api(admin, "POST", path, json={"status": "active", **REASON})
    assert answer(api(admin, "POST", path, json={"status": "disabled", "reason": "      "})) == (400, "REASON_REQUIRED")
    assert answer(api(admin, "POST", path, json={"status": "gone", **REASON})) == (422, None)

    roles = f"{ADMIN}/users/{user}/roles"
    section = {"role_key": "teaching_assistant", "scope_type": "section", "scope_id": NOBODY}
    grant = api(admin, "POST", roles, json={**section, "granted_capabilities": ["courses.read"]}).json()["id"]
    assert answer(api(admin, "POST", roles, json=section)) == (409, "ROLE_ALREADY_GRANTED")
    assert answer(api(admin, "POST", roles, json={**section, "scope_id": None})) == (400, "SCOPE_ID_REQUIRED")
    assert answer(api(admin, "POST", roles, json={**section, "granted_capabilities": ["nope"]})) == (400, "UNKNOWN_CAPABILITY")
    assert answer(api(admin, "DELETE", f"{ADMIN}/users/{sam.id}/roles/{grant}")) == (404, "NOT_FOUND")
    assert api(admin, "DELETE", f"{roles}/{grant}").status_code == 204
    api(admin, "GET", f"{ADMIN}/users")
    api.rows(UserRole, "scope_type", "scope_id", "granted_capabilities")
    api.check("access_users")


def test_protected_accounts(api, account, db):
    other = Institution(name="Other University")
    db.add(other)
    db.commit()
    admin, boss, far = account("admin", "admin"), account("boss", "superadmin"), account("far", "student", tenant=other.id)
    body = {"status": "disabled", **REASON}
    assert answer(api(admin, "POST", f"{ADMIN}/users/{admin.id}/status", json=body)) == (403, "SELF_ACTION_DENIED")
    assert answer(api(admin, "POST", f"{ADMIN}/users/{boss.id}/status", json=body)) == (403, "ESCALATION_DENIED")
    assert answer(api(admin, "POST", f"{ADMIN}/users/{far.id}/status", json=body)) == (404, "NOT_FOUND")
    grant = {"role_key": "student", "scope_type": "self"}
    assert answer(api(admin, "POST", f"{ADMIN}/users/{far.id}/roles", json=grant)) == (404, "NOT_FOUND")
    boss_grant = db.query(UserRole).filter_by(user_id=boss.id).one().id
    assert answer(api(admin, "DELETE", f"{ADMIN}/users/{boss.id}/roles/{boss_grant}")) == (403, "ESCALATION_DENIED")
    assert "far@example.com" not in api(admin, "GET", f"{ADMIN}/users").text


def test_a_registrar_cannot_give_more_than_they_have(api, account):
    registrar = account("rita", "registrar")
    new = {"email": "new@example.com", "full_name": "New User", "role_key": "admin"}
    assert answer(api(registrar, "POST", f"{ADMIN}/users", json=new)) == (403, "PRIVILEGE_ESCALATION")
    assert answer(api(registrar, "POST", "/auth/registration-keys", json={"role_key": "admin"})) == (403, "PRIVILEGE_ESCALATION")
    assert len(api(registrar, "GET", f"{ADMIN}/users").json()) == 1  # the refused account was not saved


@pytest.mark.parametrize("route", ["grant", "create user"])
def test_an_unknown_role_is_refused_and_saves_nothing(api, account, db_factory, route):
    admin, registrar, sam = account("admin", "admin"), account("rita", "registrar"), account("sam", "student")

    def saved():
        with db_factory() as db:
            return [db.scalar(select(func.count()).select_from(model)) for model in (Role, User, UserRole, Record)]

    before = saved()
    if route == "grant":
        response = api(admin, "POST", f"{ADMIN}/users/{sam.id}/roles", json={"role_key": "techer", "scope_type": "self"})
    else:
        new = {"email": "new@example.com", "full_name": "New User", "role_key": "studnet"}
        response = api(registrar, "POST", f"{ADMIN}/users", json=new)
    assert response.status_code == 404
    assert response.json() == {"error": "We couldn't find that role.", "code": "ROLE_NOT_FOUND"}
    assert saved() == before
    assert not notifications.DEV_OUTBOX


def test_built_in_roles_are_created_on_first_use(institution, db):
    """`client` is not used, so start-up has not created the roles."""
    root = User(institution_id=institution.id, email="root@example.com", full_name="Root")
    db.add(root)
    db.flush()
    assert db.scalars(select(Role)).all() == []
    actor = SimpleNamespace(id=root.id, institution_id=institution.id, roles=["superadmin"])
    for _ in range(2):  # the second time, the role is found and not created again
        for key in SYSTEM_ROLES:
            assert grant_role(db, actor, root, key, "institution", None).role.key == key
        made = db.scalars(select(Role)).all()
        assert sorted((r.key, r.is_system, r.institution_id) for r in made) == [(key, True, None) for key in sorted(SYSTEM_ROLES)]
        db.execute(delete(UserRole))


def test_roles_and_permissions(api, account):
    admin, sam = account("admin", "admin"), account("sam", "student")
    api(admin, "GET", f"{ADMIN}/capabilities")
    api(admin, "GET", f"{ADMIN}/roles")
    new = {"key": "lab_manager", "name": " Lab manager ", "description": "Runs labs", "capabilities": ["users.read", "courses.read"]}
    role = api(admin, "POST", f"{ADMIN}/roles", json=new).json()["id"]
    assert answer(api(admin, "POST", f"{ADMIN}/roles", json=new)) == (409, "ROLE_KEY_EXISTS")
    assert answer(api(admin, "POST", f"{ADMIN}/roles", json={**new, "key": "admin"})) == (409, "ROLE_KEY_RESERVED")
    assert answer(api(admin, "POST", f"{ADMIN}/roles", json={**new, "key": "k", "default_scope": "self"})) == (400, "ROLE_SCOPE_INVALID")
    caps = f"{ADMIN}/roles/{role}/capabilities"
    api(admin, "PUT", caps, json={"capabilities": ["courses.read"]})
    assert answer(api(admin, "PUT", caps, json={"capabilities": ["nope"]})) == (400, "UNKNOWN_CAPABILITY")
    own = api(admin, "POST", f"{ADMIN}/roles", json={
        "key": "mentor", "name": "Mentor", "default_scope": "self", "capabilities": ["workload.self"]}).json()["id"]
    assert answer(api(admin, "PUT", f"{ADMIN}/roles/{own}/capabilities", json={"capabilities": ["users.read"]})) == (400, "ROLE_SCOPE_INVALID")

    override = f"{ADMIN}/permissions/student"
    api(admin, "PUT", override, json={"overrides": {"courses.read": False, "guardian.read": True}})
    api(sam, "GET", "/auth/me")
    api(admin, "PUT", override, json={"overrides": {"courses.read": True}})
    api(admin, "GET", f"{ADMIN}/permissions")
    assert answer(api(admin, "PUT", override, json={"overrides": {"nope": True}})) == (400, "UNKNOWN_CAPABILITY")
    assert answer(api(admin, "PUT", f"{ADMIN}/permissions/ghost", json={"overrides": {}, "reset": True})) == (404, "ROLE_NOT_FOUND")
    for _ in range(2):  # the second reset has nothing to remove
        api(admin, "PUT", override, json={"overrides": {}, "reset": True})
    api(sam, "GET", "/auth/me")
    api.rows(PermissionOverride, "role_key", "overrides")
    api.check("access_roles_and_permissions")


def test_registration_keys(api, account):
    admin = account("admin", "admin")
    path = "/auth/registration-keys"
    raw = api(admin, "POST", path, json={"role_key": "instructor", "scope_type": "section", "scope_id": NOBODY,
                                         "label": " Spring ", "max_uses": 3, "expires_in_days": 10}).json()["raw_key"]
    api(admin, "POST", path, json={"role_key": "student", "scope_id": NOBODY})
    assert raw not in api(admin, "GET", path).text
    key = api.calls[-1]["body"][-1]["id"]
    api(admin, "POST", f"{path}/{key}/revoke", json=REASON)
    api(admin, "POST", f"{path}/{key}/revoke", json=REASON)  # already revoked: same answer, no second record
    api(admin, "GET", path)
    assert answer(api(admin, "POST", path, json={"role_key": "parent"})) == (400, "ROLE_NOT_ALLOWED")
    assert answer(api(admin, "POST", path, json={"role_key": "student", "scope_type": "program"})) == (400, "SCOPE_ID_REQUIRED")
    assert answer(api(admin, "POST", path, json={"role_key": "student", "max_uses": 501})) == (422, None)
    api.rows(RegistrationKey, "role_key", "uses", "revoked_at")
    api.check("access_registration_keys")


@pytest.mark.parametrize("settings,code", [
    ({"workload.spread_days": 0}, "VALIDATION_FAILED"),
    ({"workload.spread_days": 31}, "VALIDATION_FAILED"),
    ({"clash.window_hours": 169}, "VALIDATION_FAILED"),
    ({"clash.suggestion_days": "7"}, "VALIDATION_FAILED"),
    ({"workload.daily_threshold_hours": 0}, "VALIDATION_FAILED"),
    ({"workload.weekly_threshold_hours": 169}, "VALIDATION_FAILED"),
    ({"workload.daily_thresholds": {"nope": 1}}, "VALIDATION_FAILED"),
    ({"workload.daily_thresholds": {"heavy_max": 0}}, "VALIDATION_FAILED"),
    ({"clash.major_types": []}, "VALIDATION_FAILED"),
    ({"clash.major_types": ["party"]}, "VALIDATION_FAILED"),
    ({"timezone": "Nope/Zone"}, "VALIDATION_FAILED"),
    ({"nope": 1}, "UNKNOWN_SETTING"),
    ({"nope": 1, "timezone": "Nope/Zone"}, "VALIDATION_FAILED"),  # values are checked before names
])
def test_institution_settings_refusals(api, account, settings, code):
    admin = account("admin", "admin")
    assert answer(api(admin, "PATCH", f"{ADMIN}/institution/settings", json={"settings": settings})) == (400, code)


def test_institution_settings_are_merged(api, account):
    admin = account("admin", "admin")
    for settings in ({"workload.spread_days": 5, "timezone": "Asia/Dhaka"}, {"workload.spread_days": 6}):
        api(admin, "PATCH", f"{ADMIN}/institution/settings", json={"settings": settings})
    api.rows(Institution, "settings")
    api.check("access_settings")
