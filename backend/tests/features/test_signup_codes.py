"""Sign-up keys and family codes on the web pages (feature 31)."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.controllers.notifications import DEV_OUTBOX
from app.models import EmailVerificationToken, RegistrationKey, User
from tests.features.conftest import API


def _login(client, email: str, password: str):
    return client.post(f"{API}/auth/login", json={"email": email, "password": password})


def _new_key(client, world, role: str) -> str:
    r = client.post(f"{API}/app/registration-keys", headers=world.h(world.admin), json={"role": role, "note": "t"})
    assert r.status_code == 200, r.text
    assert r.json()["shownOnce"] is True
    return r.json()["key"]


def test_student_signup_with_key_then_confirm_code(client, world, db):
    key = _new_key(client, world, "student")
    body = {
        "account_type": "student",
        "full_name": "New Student",
        "email": "new.student@campus-test.edu",
        "password": "Long-enough-passphrase-1",
        "institution_id": str(world.inst.id),
        "registration_key": key,
    }
    assert client.post(f"{API}/auth/signup", json=body).status_code == 202
    user = db.scalar(select(User).where(User.email == "new.student@campus-test.edu"))
    assert user is not None and user.email_verified_at is None
    assert _login(client, user.email, "Long-enough-passphrase-1").json()["code"] == "EMAIL_NOT_VERIFIED"
    mail = next(m["body"] for m in reversed(DEV_OUTBOX) if m["to"] == user.email)
    code = mail.split(" is ")[1][:6]
    ok = client.post(f"{API}/auth/email-verification/confirm-code", json={"email": user.email, "code": code})
    assert ok.status_code == 200
    assert _login(client, user.email, "Long-enough-passphrase-1").json()["status"] == "authenticated"
    used = db.scalar(select(RegistrationKey).where(RegistrationKey.institution_id == world.inst.id))
    assert used.uses == 1


def test_admin_cannot_issue_superadmin_key(client, world):
    r = client.post(f"{API}/app/registration-keys", headers=world.h(world.admin), json={"role": "superadmin"})
    assert r.status_code == 403


def test_registration_key_revoke_then_delete(client, world):
    h = world.h(world.admin)
    key_id = client.post(f"{API}/app/registration-keys", headers=h, json={"role": "instructor"}).json()["id"]
    assert client.delete(f"{API}/app/registration-keys/{key_id}", headers=h).status_code == 409
    assert client.post(f"{API}/app/registration-keys/{key_id}/revoke", headers=h).json()["status"] == "revoked"
    assert client.delete(f"{API}/app/registration-keys/{key_id}", headers=h).json() == {"deleted": True}


def test_guardian_signup_with_student_code_links_after_confirmation(client, world, db):
    invite = client.post(
        f"{API}/app/family-invites",
        headers=world.h(world.student),
        json={"guardianEmail": "mum@example.com", "relation": "Mother"},
    ).json()
    assert invite["status"] == "sent" and invite["shownOnce"] is True
    body = {
        "account_type": "parent",
        "full_name": "Mum",
        "email": "mum@example.com",
        "password": "Long-enough-passphrase-1",
        "guardian_code": invite["code"],
    }
    assert client.post(f"{API}/auth/signup", json=body).status_code == 202
    guardian = db.scalar(select(User).where(User.email == "mum@example.com"))
    token = db.scalar(select(EmailVerificationToken).where(EmailVerificationToken.user_id == guardian.id))
    assert token is not None
    listed = client.get(f"{API}/app/family-invites", headers=world.h(world.student)).json()
    assert listed[0]["status"] == "accepted"


@pytest.mark.parametrize("path", ["/app/users", "/app/registration-keys", "/app/role-permissions"])
def test_admin_screens_forbidden_for_students(client, world, path):
    assert client.get(f"{API}{path}", headers=world.h(world.student)).status_code == 403


def test_a_registrar_uses_the_page_too(client, world):
    h, keys = world.h(world.registrar), f"{API}/app/registration-keys"
    made = client.post(keys, headers=h, json={"role": "student"}).json()
    assert [(k["key"], k["shownOnce"]) for k in client.get(keys, headers=h).json()] == [
        (f"••••{made['key'][-4:]}", False)
    ]
    shared = client.get(f"{API}/auth/registration-keys", headers=h).json()
    assert [k["id"] for k in shared] == [made["id"]]
    assert client.post(keys, headers=h, json={"role": "admin"}).status_code == 403


def test_family_codes_have_limits(client, world):
    h, invites = world.h(world.student), f"{API}/app/family-invites"
    too_much = client.post(invites, headers=h, json={"permittedFields": ["grades"]})
    assert (too_much.status_code, too_much.json()["code"]) == (400, "FIELD_NOT_PERMITTED")
    made = [client.post(invites, headers=h, json={}).json() for _ in range(5)]
    assert client.post(invites, headers=h, json={}).json()["code"] == "TOO_MANY_INVITES"
    assert client.post(f"{invites}/{made[0]['id']}/revoke", headers=h).json()["status"] == "revoked"
    assert client.post(invites, headers=h, json={}).status_code == 200
    assert client.post(invites, headers=world.h(world.instructor), json={}).status_code == 403


def test_other_people_reach_no_key_or_code(client, world):
    key = client.post(f"{API}/app/registration-keys", headers=world.h(world.admin), json={"role": "student"}).json()
    code = client.post(f"{API}/app/family-invites", headers=world.h(world.student), json={}).json()
    h = world.h(world.foreign)
    path = f"{API}/app/registration-keys/{key['id']}"
    assert client.get(f"{API}/app/registration-keys", headers=h).json() == []
    assert client.post(f"{path}/revoke", headers=h).status_code == 404
    assert client.delete(path, headers=h).status_code == 404
    for user in (world.foreign, world.students[1]):
        path = f"{API}/app/family-invites/{code['id']}/revoke"
        assert client.post(path, headers=world.h(user)).status_code == 404
