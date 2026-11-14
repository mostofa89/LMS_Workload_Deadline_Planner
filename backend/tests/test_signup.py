"""SIGNUP-TEST-*: self sign-up for every role.

Students and staff sign up only with an administrator-issued, role-specific signup key
(students also choose their institution, which must be open for sign-up); parents/guardians
only with a code the student created. Every account confirms its email before it can sign in.
"""

from __future__ import annotations

from datetime import timedelta

import time_machine
from sqlalchemy import select

from app.models.models import (
    GuardianInvite,
    GuardianLink,
    InstructorAssignment,
    NotificationDelivery,
    RegistrationKey,
    User,
)
from app.utils import utcnow
from tests.factories import PASSWORD
from tests.test_fullstack import last_token, login, tokens

API = "/api/v1"
NEWPW = "Correct-horse-battery-77"


def body(kind: str, email: str, **kw):  # type: ignore[no-untyped-def]
    return {"account_type": kind, "full_name": "New Person", "email": email, "password": NEWPW, **kw}


def confirm(client, db, email):  # type: ignore[no-untyped-def]
    tok = last_token(db, email)
    r = client.post(f"{API}/auth/email-verification/confirm", json={"token": tok})
    assert r.status_code == 200, r.text


def student_key(client, world, uses: int = 10) -> str:  # type: ignore[no-untyped-def]
    r = client.post(
        f"{API}/admin/registration-keys", headers=world.h(world.admin), json={"role_key": "student", "max_uses": uses}
    )
    assert r.status_code == 201, r.text
    return r.json()["key"]


def student_body(world, email: str, key: str, **kw):  # type: ignore[no-untyped-def]
    return body("student", email, institution_id=str(world.inst.id), registration_key=key, role_key="student", **kw)


# SIGNUP-TEST-001 a student signs up with a student key, must confirm the email, then signs in as a student only
def test_student_signup_requires_email_confirmation(client, world, db):
    opts = client.get(f"{API}/auth/signup/options").json()
    assert any(i["id"] == str(world.inst.id) and i["students_open"] for i in opts["institutions"])
    # No key -> refused before anything is created.
    r = client.post(f"{API}/auth/signup", json=body("student", "nokey@tu.edu", institution_id=str(world.inst.id)))
    assert r.status_code == 422 and r.json()["error"]["code"] == "KEY_REQUIRED"
    key = student_key(client, world)
    r = client.post(f"{API}/auth/signup", json=student_body(world, "new.student@tu.edu", key))
    assert r.status_code == 202, r.text
    assert login(client, "new.student@tu.edu", NEWPW).json()["error"]["code"] == "EMAIL_NOT_VERIFIED"
    confirm(client, db, "new.student@tu.edu")
    s = login(client, "new.student@tu.edu", NEWPW).json()
    assert s["status"] == "authenticated"
    me = client.get(f"{API}/me", headers={"Authorization": f"Bearer {s['access_token']}"}).json()
    assert {g["role_key"] for g in me["grants"]} == {"student"}
    # A student key can't be turned into another role by the request body.
    r = client.post(f"{API}/auth/signup", json={**student_body(world, "x2@tu.edu", key), "role_key": "admin"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "ROLE_KEY_MISMATCH"
    r = client.post(f"{API}/auth/signup", json={**student_body(world, "x3@tu.edu", key), "role": "admin"})
    assert r.status_code == 202
    u = db.scalar(select(User).where(User.email == "x3@tu.edu"))
    assert {r.role.key for r in u.roles} == {"student"}


# SIGNUP-TEST-002 an existing email gets the same response and no second account (no enumeration)
def test_signup_does_not_reveal_existing_accounts(client, world, db):
    key = student_key(client, world)
    a = client.post(f"{API}/auth/signup", json=student_body(world, world.student.email, key))
    b = client.post(f"{API}/auth/signup", json=student_body(world, "fresh@tu.edu", key))
    assert a.status_code == b.status_code == 202 and a.json() == b.json()
    assert db.scalar(select(User).where(User.email == world.student.email)).password_hash  # untouched
    notice = db.scalars(select(NotificationDelivery).where(NotificationDelivery.to_address == world.student.email))
    assert any("already has an account" in (d.body or "") for d in notice)
    assert login(client, world.student.email).json()["status"] == "authenticated"  # old password still works


# SIGNUP-TEST-003 policy: closed sign-up, email domains, weak passwords, institution required
def test_signup_policy(client, world, db):
    from app.models.models import InstitutionSetting

    key = student_key(client, world)
    db.add(InstitutionSetting(institution_id=world.inst.id, key="signup.allowed_email_domains", value=["tu.edu"]))
    db.flush()
    db.info.pop("settings_cache", None)
    r = client.post(f"{API}/auth/signup", json=student_body(world, "someone@gmail.com", key))
    assert r.status_code == 422 and r.json()["error"]["code"] == "EMAIL_DOMAIN_NOT_ALLOWED"
    weak = {**student_body(world, "weak@tu.edu", key), "password": "password1234"}
    assert client.post(f"{API}/auth/signup", json=weak).status_code == 422
    # A key from one institution doesn't open another institution's sign-up.
    other = {**student_body(world, "s@ou.edu", key), "institution_id": str(world.inst2.id)}
    r = client.post(f"{API}/auth/signup", json=other)
    assert r.status_code == 403 and r.json()["error"]["code"] == "SIGNUP_CLOSED"
    # Closed sign-up is refused even with a valid key.
    db.add(InstitutionSetting(institution_id=world.inst.id, key="signup.students_open", value=False))
    db.flush()
    db.info.pop("settings_cache", None)
    r = client.post(f"{API}/auth/signup", json=student_body(world, "closed@tu.edu", key))
    assert r.status_code == 403 and r.json()["error"]["code"] == "SIGNUP_CLOSED"
    no_inst = {k: v for k, v in student_body(world, "s@tu.edu", key).items() if k != "institution_id"}
    assert client.post(f"{API}/auth/signup", json=no_inst).status_code == 422


# SIGNUP-TEST-004 staff sign up only with an admin-issued key; the key fixes role and scope
def test_staff_signup_with_registration_key(client, world, db):
    h = world.h(world.admin)
    r = client.post(
        f"{API}/admin/registration-keys",
        headers=h,
        json={"role_key": "instructor", "scope_type": "section", "scope_id": str(world.s1.id), "label": "new hire"},
    )
    assert r.status_code == 201
    key = r.json()["key"]
    assert key.startswith("INST-") and r.json()["status"] == "active"
    row = db.get(RegistrationKey, r.json()["id"])
    assert key not in (row.key_hash, row.key_hint) and len(row.key_hash) == 64  # digest only
    # No key -> refused; a wrong key -> refused; a student can't issue keys.
    assert client.post(f"{API}/auth/signup", json=body("staff", "t1@tu.edu", role_key="instructor")).status_code == 422
    bad = client.post(
        f"{API}/auth/signup", json=body("staff", "t1@tu.edu", registration_key="INST-AAAA-BBBB", role_key="instructor")
    )
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "SIGNUP_CODE_INVALID"
    assert (
        client.post(
            f"{API}/admin/registration-keys", headers=world.h(world.student), json={"role_key": "instructor"}
        ).status_code
        == 403
    )
    # The key's role must match the role chosen on the form.
    wrong = client.post(f"{API}/auth/signup", json=body("staff", "t2@tu.edu", registration_key=key, role_key="advisor"))
    assert wrong.status_code == 422 and wrong.json()["error"]["code"] == "ROLE_KEY_MISMATCH"
    # Key works once (lower-case and without dashes is accepted too).
    loose = key.lower().replace("-", "")
    ok = client.post(
        f"{API}/auth/signup", json=body("staff", "teacher@tu.edu", registration_key=loose, role_key="instructor")
    )
    assert ok.status_code == 202, ok.text
    confirm(client, db, "teacher@tu.edu")
    u = db.scalar(select(User).where(User.email == "teacher@tu.edu"))
    assert [(g.role.key, g.scope_type, g.scope_id) for g in u.roles] == [("instructor", "section", world.s1.id)]
    assert db.scalar(select(InstructorAssignment).where(InstructorAssignment.instructor_id == u.id))
    again = client.post(
        f"{API}/auth/signup", json=body("staff", "teacher2@tu.edu", registration_key=key, role_key="instructor")
    )
    assert again.status_code == 400  # used up
    keys = client.get(f"{API}/admin/registration-keys", headers=h).json()
    assert keys[0]["status"] == "used up" and "key" not in keys[0]


# SIGNUP-TEST-005 keys expire and can be revoked; guardians can't get keys; admin keys need a super admin
def test_registration_key_expiry_revocation_and_roles(client, world, db):
    h = world.h(world.admin)
    k1 = client.post(
        f"{API}/admin/registration-keys", headers=h, json={"role_key": "advisor", "expires_in_days": 1}
    ).json()
    # Only a super administrator may mint administrator keys (ADR-0012).
    r = client.post(f"{API}/admin/registration-keys", headers=h, json={"role_key": "admin"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "ESCALATION_DENIED"
    k2 = client.post(
        f"{API}/admin/registration-keys", headers=world.h(world.superadmin), json={"role_key": "admin"}
    ).json()
    # Guardians are linked by a student's code, never by an administrator key.
    r = client.post(f"{API}/admin/registration-keys", headers=h, json={"role_key": "parent"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "ROLE_NOT_ALLOWED"
    assert (
        client.post(
            f"{API}/admin/registration-keys", headers=h, json={"role_key": "instructor", "scope_type": "section"}
        ).status_code
        == 422
    )
    with time_machine.travel(utcnow() + timedelta(days=2)):
        r = client.post(
            f"{API}/auth/signup", json=body("staff", "adv@tu.edu", registration_key=k1["key"], role_key="advisor")
        )
        assert r.status_code == 400
    assert client.post(f"{API}/admin/registration-keys/{k2['id']}/revoke", headers=h).json()["status"] == "revoked"
    r = client.post(
        f"{API}/auth/signup", json=body("staff", "adm@tu.edu", registration_key=k2["key"], role_key="admin")
    )
    assert r.status_code == 400


# SIGNUP-TEST-006 a parent signs up with a student's code and is linked to that student only
def test_guardian_signup_with_student_code(client, world, db):
    sh = world.h(world.student)
    r = client.post(
        f"{API}/me/guardian-invites", headers=sh, json={"permitted_fields": ["deadlines", "workload_level"]}
    )
    assert r.status_code == 201
    code = r.json()["code"]
    assert db.get(GuardianInvite, r.json()["id"]).code_hash != code
    assert client.post(f"{API}/me/guardian-invites", headers=sh, json={"permitted_fields": ["risk"]}).status_code == 422
    assert (
        client.post(
            f"{API}/me/guardian-invites", headers=world.h(world.instructor), json={"permitted_fields": ["deadlines"]}
        ).status_code
        == 403
    )

    assert (
        client.post(
            f"{API}/auth/signup", json=body("parent", "mum@home.net", guardian_code="ZZZZ-ZZZZ-ZZZZ")
        ).status_code
        == 400
    )
    assert client.post(f"{API}/auth/signup", json=body("parent", "mum@home.net", guardian_code=code)).status_code == 202
    link = db.scalar(
        select(GuardianLink).where(GuardianLink.student_id == world.student.id, GuardianLink.invite_id.is_not(None))
    )
    assert link.status == "pending"  # not active until the guardian confirms the email address
    confirm(client, db, "mum@home.net")
    db.refresh(link)
    assert link.status == "active" and link.permitted_fields == ["deadlines", "workload_level"]
    g = login(client, "mum@home.net", NEWPW).json()
    gh = {"Authorization": f"Bearer {g['access_token']}"}
    dash = client.get(f"{API}/dashboards/parent", headers=gh)
    assert dash.status_code == 200 and world.student.full_name in dash.text
    assert world.other_student.full_name not in dash.text
    # The code is single use; the student was told and sees the invite as used.
    assert client.post(f"{API}/auth/signup", json=body("parent", "dad@home.net", guardian_code=code)).status_code == 400
    assert client.get(f"{API}/me/guardian-invites", headers=sh).json()[0]["status"] == "used"


# SIGNUP-TEST-007 an existing guardian adds a second child with another code; codes expire and can be revoked
def test_guardian_redeems_more_codes(client, world, db):
    other = world.h(world.other_student)
    code = client.post(f"{API}/me/guardian-invites", headers=other, json={"permitted_fields": ["deadlines"]}).json()[
        "code"
    ]
    gh = world.h(world.guardian)
    r = client.post(f"{API}/me/guardian-links/redeem", headers=gh, json={"code": code})
    assert (
        r.status_code == 201
        and r.json()["status"] == "active"
        and r.json()["student_id"] == str(world.other_student.id)
    )
    assert (
        client.post(f"{API}/me/guardian-links/redeem", headers=world.h(world.student), json={"code": code}).status_code
        == 403
    )
    inv = client.post(f"{API}/me/guardian-invites", headers=other, json={"permitted_fields": ["deadlines"]}).json()
    assert client.post(f"{API}/me/guardian-invites/{inv['id']}/revoke", headers=other).json()["status"] == "revoked"
    assert client.post(f"{API}/me/guardian-links/redeem", headers=gh, json={"code": inv["code"]}).status_code == 422
    exp = client.post(f"{API}/me/guardian-invites", headers=other, json={"permitted_fields": ["deadlines"]}).json()
    with time_machine.travel(utcnow() + timedelta(days=8)):
        later = world.h(world.guardian)  # fresh session; the earlier access token has expired
        assert (
            client.post(f"{API}/me/guardian-links/redeem", headers=later, json={"code": exp["code"]}).status_code == 422
        )


# SIGNUP-TEST-008 guessing codes and keys is throttled per IP
def test_code_guessing_is_throttled(client, world):
    codes = [
        client.post(
            f"{API}/auth/signup", json=body("parent", f"g{i}@x.net", guardian_code=f"ABCD-EFGH-{i:04d}")
        ).status_code
        for i in range(55)
    ]
    assert codes[0] == 400 and 429 in codes


# SIGNUP-TEST-009 bootstrap CLI creates the institution and a single-use admin key
def test_bootstrap_cli(db, monkeypatch, capsys):
    import sys

    from app import seed as bootstrap

    monkeypatch.setattr(bootstrap, "session_factory", lambda: lambda: _Nested(db))
    monkeypatch.setattr(sys, "argv", ["bootstrap", "--slug", "boot-u", "--name", "Boot University"])
    bootstrap.bootstrap_main()
    out = capsys.readouterr().out
    assert "Created institution" in out and "SADM-" in out
    key = db.scalar(select(RegistrationKey).where(RegistrationKey.label == "bootstrap (CLI)"))
    assert key.role_key == "superadmin" and key.max_uses == 1 and key.key_hash not in out


class _Nested:
    def __init__(self, db):  # type: ignore[no-untyped-def]
        self._db = db

    def __getattr__(self, n):  # type: ignore[no-untyped-def]
        return getattr(self._db, n)

    def commit(self) -> None:
        self._db.flush()

    def close(self) -> None:
        pass


_ = (PASSWORD, tokens)
