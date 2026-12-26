"""Users, the permissions of each role and administrators on the web pages (feature 2)."""

from __future__ import annotations

import pytest

from app.models import PermissionOverride
from tests.features.conftest import API, make_user


def test_users_list_requires_user_manage(client, world):
    assert client.get(f"{API}/app/users", headers=world.h(world.student)).status_code == 403
    rows = client.get(f"{API}/app/users", headers=world.h(world.admin)).json()
    emails = {r["email"] for r in rows}
    assert world.student.email in emails and world.foreign.email not in emails


def test_disable_user_revokes_their_sessions(client, world):
    victim = world.h(world.student)
    r = client.patch(
        f"{API}/users/{world.student.id}/status",
        headers=world.h(world.admin),
        json={"status": "disabled", "reason": "Graduated last term"},
    )
    assert r.status_code == 200 and r.json()["status"] == "disabled"
    assert client.get(f"{API}/app/me", headers=victim).status_code == 401


def test_permission_switch_changes_capabilities(client, world):
    h = world.h(world.admin)
    before = client.get(f"{API}/app/permissions/advisor", headers=h).json()
    assert before["permissions"]["exams.access"] is False
    after = client.put(f"{API}/app/permissions/advisor", headers=h, json={"overrides": {"exams.access": True}}).json()
    assert after["permissions"]["exams.access"] is True and "exam.read" in after["capabilities"]
    reset = client.put(f"{API}/app/permissions/advisor", headers=h, json={"overrides": {}, "reset": True}).json()
    assert reset["permissions"]["exams.access"] is False


def test_admin_cannot_grant_admin_only_capabilities_to_others(client, world):
    # Plain admins can't hand out the super-admin capability.
    r = client.put(
        f"{API}/app/permissions/advisor",
        headers=world.h(world.admin),
        json={"overrides": {"admins.manage": True}},
    )
    assert r.status_code == 403 and r.json()["code"] == "ESCALATION_DENIED"


def test_core_permission_cannot_be_removed(client, world):
    r = client.put(
        f"{API}/app/permissions/student",
        headers=world.h(world.admin),
        json={"overrides": {"courses.access": False}},
    )
    assert r.status_code == 400 and r.json()["code"] == "CORE_PERMISSION"


def test_super_admin_grants_and_protects_last_superadmin(client, world):
    h = world.h(world.superadmin)
    assert client.get(f"{API}/app/super-admin", headers=world.h(world.admin)).status_code == 403
    out = client.post(
        f"{API}/app/administrators", headers=h, json={"email": world.advisor.email, "role": "admin"}
    ).json()
    assert any(a["email"] == world.advisor.email for a in out["administrators"])
    last = client.delete(f"{API}/app/administrators/{world.superadmin.id}?role=superadmin", headers=h)
    assert last.status_code in (403, 409)


def switch(client, h, role, **flags):
    overrides = {key.replace("_", "."): on for key, on in flags.items()}
    return client.put(f"{API}/app/permissions/{role}", headers=h, json={"overrides": overrides})


def test_a_switch_changes_what_people_with_the_role_can_do(client, world):
    exams, h = f"{API}/app/exams", world.h(world.advisor)
    assert client.get(exams, headers=h).status_code == 403
    switch(client, world.h(world.admin), "advisor", exams_access=True)
    assert client.get(exams, headers=h).status_code == 200


def test_both_addresses_keep_each_others_changes(client, world, db):
    h, main = world.h(world.admin), f"{API}/auth/admin/permissions"
    switch(client, h, "advisor", exams_access=True)
    client.put(f"{main}/advisor", headers=h, json={"overrides": {"advising.read": False}})
    assert client.get(main, headers=h).json()["advisor"] == {"advising.read": False}
    shown = client.get(f"{API}/app/permissions/advisor", headers=h).json()["permissions"]
    assert (shown["exams.access"], shown["advisees.access"]) == (True, False)
    switch(client, h, "advisor", exams_access=False)
    assert db.get(PermissionOverride, (world.inst.id, "advisor")).overrides == {"advising.read": False}


@pytest.mark.parametrize(
    ("who", "role", "flag", "code"),
    [
        ("admin", "admin", "users_access", "ESCALATION_DENIED"),
        ("superadmin", "admin", "roles_access", "CORE_PERMISSION"),
        ("admin", "teaching_assistant", "extensions_review", "ROLE_LIMIT"),
        ("admin", "nobody", "exams_access", "ROLE_NOT_FOUND"),
        ("instructor", "student", "exams_access", "PERMISSION_DENIED"),
    ],
)
def test_changes_that_are_refused(client, world, who, role, flag, code):
    answer = switch(client, world.h(getattr(world, who)), role, **{flag: role == "teaching_assistant"})
    assert answer.json()["code"] == code


def test_the_last_super_administrator_and_ones_own_account_are_safe(client, world, db):
    h, path = world.h(world.superadmin), f"{API}/app/administrators"
    own = f"{path}/{world.superadmin.id}?role=superadmin"
    assert client.delete(own, headers=h).json()["code"] == "LAST_SUPERADMIN"
    client.post(path, headers=h, json={"email": world.advisor.email, "role": "superadmin"})
    assert client.delete(own, headers=h).json()["code"] == "SELF_ACTION_DENIED"
    out = client.delete(f"{path}/{world.advisor.id}?role=superadmin", headers=h).json()
    assert out["kpis"]["superadmins"] == 1


def test_another_institution_is_out_of_reach(client, world, db):
    other = make_user(db, world.inst2, "Other Boss", "superadmin", "institution", world.inst2.id)
    h, off = world.h(other), {"status": "disabled", "reason": "Not yours"}
    emails = {r["email"] for r in client.get(f"{API}/app/users", headers=h).json()}
    assert world.student.email not in emails and other.email in emails
    assert client.patch(f"{API}/users/{world.student.id}/status", headers=h, json=off).status_code == 404
    new = {"email": world.advisor.email, "role": "admin"}
    assert client.post(f"{API}/app/administrators", headers=h, json=new).status_code == 404
    assert client.delete(f"{API}/app/administrators/{world.admin.id}?role=admin", headers=h).status_code == 404
    shown = client.get(f"{API}/app/super-admin", headers=h).json()["administrators"]
    assert {a["email"] for a in shown} == {other.email, world.foreign.email}  # both work at that university
    switch(client, h, "advisor", exams_access=True)
    assert client.get(f"{API}/app/exams", headers=world.h(world.advisor)).status_code == 403
