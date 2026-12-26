"""Feature F1 — User Authentication, end to end through the HTTP API."""

from __future__ import annotations

import re
import time

import pyotp
import pytest
from sqlalchemy import select

from app.config import get_settings
from app.controllers import controls, security
from app.controllers.controls import issue_registration_key
from app.models import AuthSession, User

API = "/api/v1/auth"
PASSWORD = "Correct-Horse-42"


# ---------------------------------------------------------------- helpers


def _last_email(to: str) -> str:
    for msg in reversed(security.DEV_OUTBOX):
        if msg["to"] == to:
            return msg["body"]
    raise AssertionError(f"no email to {to}")


def _key(db, institution, role="student") -> str:
    _, raw = issue_registration_key(
        db, institution_id=institution.id, role_key=role, scope_type="institution", scope_id=None,
        label="test", max_uses=10, expires_in_days=7, actor_id=None,
    )
    db.commit()
    return raw


def _signup(client, db, institution, email="amara@uni.edu", role="student", verify=True) -> None:
    body = {"full_name": "Amara Chen", "email": email, "password": PASSWORD,
            "registration_key": _key(db, institution, role)}
    body["account_type"] = "student" if role == "student" else "staff"
    r = client.post(f"{API}/signup", json=body)
    assert r.status_code == 202, r.text
    if verify:
        code = re.search(r"code for .+? is (\d{6})", _last_email(email)).group(1)
        r = client.post(f"{API}/email-verification/confirm-code", json={"email": email, "code": code})
        assert r.status_code == 200, r.text


def _login(client, email="amara@uni.edu", password=PASSWORD):
    return client.post(f"{API}/login", json={"email": email, "password": password})


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _csrf(client) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies.get("lms_csrf")}


# ---------------------------------------------------------------- sign-up and email verification


def _join(client, institution_id, email="amara@uni.edu", **fields):
    return client.post(f"{API}/signup", json={"full_name": "Amara Chen", "email": email, "password": PASSWORD,
                                              "account_type": "student", "institution_id": str(institution_id), **fields})


def _open(db, institution, **settings) -> None:
    institution.settings = {"signup.student_key_required": False, **settings}
    db.commit()


def test_a_student_joins_without_a_key_only_if_the_institution_allows_it(client, db, institution):
    refused = (400, "REGISTRATION_KEY_REQUIRED")
    r = _join(client, institution.id)
    assert (r.status_code, r.json()["code"]) == refused  # the default

    _open(db, institution)
    offered = client.get(f"{API}/signup/options").json()
    assert offered["institutions"][0]["student_key_required"] is False and offered["email_confirmation"] is True
    for r in (_join(client, institution.id, account_type="staff"),
              _join(client, institution.id, account_type="staff", role_key="admin"),
              _join(client, "00000000-0000-4000-8000-000000000000")):
        assert (r.status_code, r.json()["code"]) == refused
    assert not db.scalar(select(User.id))

    assert _join(client, institution.id, role_key="superadmin").status_code == 202  # the role can't be chosen
    grant = db.scalar(select(User)).roles[0]
    assert (grant.role.key, grant.scope_type, grant.scope_id) == ("student", "self", None)
    assert _login(client).json()["code"] == "EMAIL_NOT_VERIFIED"

    _open(db, institution, **{"signup.student_open": False})
    assert _join(client, institution.id, "ben@uni.edu").json()["code"] == "STUDENT_SIGNUP_CLOSED"


def test_sign_ups_without_a_key_are_limited(client, db, institution, monkeypatch):
    _open(db, institution)
    monkeypatch.setattr(get_settings(), "login_free_attempts", 50)
    tries = [_join(client, institution.id).status_code for _ in range(controls.OPEN_SIGNUPS_PER_EMAIL + 1)]
    assert tries == [202] * controls.OPEN_SIGNUPS_PER_EMAIL + [429]  # every try sends this address an email

    monkeypatch.setattr(controls, "OPEN_SIGNUPS_PER_HOUR", 2)
    assert [_join(client, institution.id, f"{n}@uni.edu").status_code for n in "bcd"] == [202, 429, 429]


def test_signup_assigns_role_and_requires_email_confirmation(client, db, institution):
    _signup(client, db, institution, verify=False)
    r = _login(client)
    assert r.status_code == 403 and r.json()["code"] == "EMAIL_NOT_VERIFIED"

    code = re.search(r"is (\d{6})", _last_email("amara@uni.edu")).group(1)
    assert client.post(f"{API}/email-verification/confirm-code",
                       json={"email": "amara@uni.edu", "code": "000000" if code != "000000" else "111111"}
                       ).json()["code"] == "INVALID_CODE"
    assert client.post(f"{API}/email-verification/confirm-code",
                       json={"email": "amara@uni.edu", "code": code}).status_code == 200

    r = _login(client)
    assert r.status_code == 200 and r.json()["status"] == "authenticated"
    me = client.get(f"{API}/me", headers=_bearer(r.json()["access_token"])).json()
    assert me["roles"] == ["student"] and me["email_verified"] is True


def test_signup_with_taken_email_looks_the_same(client, db, institution):
    _signup(client, db, institution)
    r = client.post(f"{API}/signup", json={"account_type": "student", "full_name": "Someone Else",
                                          "email": "AMARA@uni.edu", "password": PASSWORD,
                                          "registration_key": _key(db, institution)})
    assert r.status_code == 202
    assert "already has an account" in _last_email("amara@uni.edu")
    assert len(db.scalars(select(User)).all()) == 1


def test_signup_rejects_bad_key_and_role_mismatch(client, db, institution):
    base = {"full_name": "X Y", "email": "x@uni.edu", "password": PASSWORD}
    r = client.post(f"{API}/signup", json={**base, "account_type": "student", "registration_key": "STU-NOPE"})
    assert r.json()["code"] == "SIGNUP_REJECTED"
    r = client.post(f"{API}/signup", json={**base, "account_type": "student",
                                          "registration_key": _key(db, institution, "instructor")})
    assert r.json()["code"] == "ROLE_KEY_MISMATCH"


def test_resend_replaces_the_earlier_code(client, db, institution):
    _signup(client, db, institution, verify=False)
    email = "amara@uni.edu"
    codes = [re.search(r"is (\d{6})", _last_email(email)).group(1)]
    assert client.post(f"{API}/email-verification/resend", json={"email": email}).status_code == 202
    codes.append(re.search(r"is (\d{6})", _last_email(email)).group(1))

    old, new = [client.post(f"{API}/email-verification/confirm-code", json={"email": email, "code": c}) for c in codes]
    assert old.json()["code"] == "INVALID_CODE"
    assert new.status_code == 200


@pytest.mark.parametrize("path", ["email-verification/resend", "password-reset/request"])
def test_email_requests_say_when_the_limit_is_reached(client, db, institution, path):
    """Never answer "sent" without sending. Unknown addresses get the same answers as real ones."""
    _signup(client, db, institution, verify=False)
    sent_before = len(security.DEV_OUTBOX)
    real, unknown = [
        [client.post(f"{API}/{path}", json={"email": email}) for _ in range(5)]
        for email in ("amara@uni.edu", "nobody@uni.edu")
    ]
    assert [r.status_code for r in real] == [202, 202, 202, 202, 429]
    assert [r.status_code for r in unknown] == [202, 202, 202, 202, 429]
    assert len(security.DEV_OUTBOX) - sent_before == 4
    assert real[-1].json() == unknown[-1].json()
    assert int(real[-1].headers["Retry-After"]) > 0


# ---------------------------------------------------------------- sign-in and throttling


def test_wrong_password_and_unknown_email_get_the_same_answer(client, db, institution):
    _signup(client, db, institution)
    a = _login(client, password="Wrong-Password-1")
    b = _login(client, email="nobody@uni.edu")
    assert a.status_code == b.status_code == 401
    assert a.json() == b.json()


def test_repeated_failures_are_throttled(client, db, institution):
    _signup(client, db, institution)
    codes = [_login(client, password="Wrong-Password-1").status_code for _ in range(5)]
    assert codes[:3] == [401, 401, 401]  # free attempts
    assert 429 in codes[3:]
    r = _login(client)  # even the right password waits until the delay passes
    assert r.status_code == 429 and "Retry-After" in r.headers


# ---------------------------------------------------------------- sessions


def test_refresh_rotates_and_reuse_revokes_the_session(client, db, institution):
    _signup(client, db, institution)
    _login(client)
    old_refresh = client.cookies.get("lms_refresh")

    assert client.post(f"{API}/refresh").json()["code"] == "CSRF_FAILED"  # cookie without header
    r = client.post(f"{API}/refresh", headers=_csrf(client))
    assert r.status_code == 200
    access = r.json()["access_token"]
    assert client.cookies.get("lms_refresh") != old_refresh
    assert client.get(f"{API}/me", headers=_bearer(access)).status_code == 200

    # A stolen copy of the old token is replayed: the whole session ends.
    r = client.post(f"{API}/refresh", json={"refresh_token": old_refresh})
    assert r.status_code == 401
    assert client.get(f"{API}/me", headers=_bearer(access)).json()["code"] == "SESSION_EXPIRED"


def test_logout_ends_the_session_immediately(client, db, institution):
    _signup(client, db, institution)
    access = _login(client).json()["access_token"]
    assert client.post(f"{API}/logout", headers=_csrf(client)).status_code == 204
    assert client.get(f"{API}/me", headers=_bearer(access)).status_code == 401


def test_disabled_account_is_signed_out(client, db, institution):
    _signup(client, db, institution)
    access = _login(client).json()["access_token"]
    user = db.scalar(select(User))
    user.status = "disabled"
    db.commit()
    assert client.get(f"{API}/me", headers=_bearer(access)).status_code == 401
    assert _login(client).json()["code"] == "INVALID_CREDENTIALS"


def test_sessions_list_and_revoke_other_device(client, db, institution):
    _signup(client, db, institution)
    phone = _login(client).json()["access_token"]
    laptop = _login(client).json()["access_token"]
    sessions = client.get(f"{API}/sessions", headers=_bearer(laptop)).json()
    assert len(sessions) == 2
    other = next(s for s in sessions if not s["current"])
    assert client.delete(f"{API}/sessions/{other['id']}", headers=_bearer(laptop)).status_code == 204
    assert client.get(f"{API}/me", headers=_bearer(phone)).status_code == 401
    assert client.get(f"{API}/me", headers=_bearer(laptop)).status_code == 200


# ---------------------------------------------------------------- two-step verification


def _enroll_totp(client, access: str) -> tuple[pyotp.TOTP, list[str], str]:
    """Returns the authenticator, the recovery codes and the code used to set it up."""
    secret = client.post(f"{API}/mfa/totp/start", headers=_bearer(access)).json()["secret"]
    totp = pyotp.TOTP(secret)
    code = totp.now()
    r = client.post(f"{API}/mfa/totp/confirm", headers=_bearer(access), json={"code": code})
    assert r.status_code == 200, r.text
    return totp, r.json()["recovery_codes"], code


def test_totp_sign_in_with_replay_protection_and_recovery_codes(client, db, institution):
    _signup(client, db, institution)
    totp, recovery, used = _enroll_totp(client, _login(client).json()["access_token"])
    assert len(recovery) == 10

    r = _login(client).json()
    assert r["status"] == "mfa_required" and r["methods"] == ["totp", "email", "recovery_code"]
    bad = client.post(f"{API}/mfa/verify", json={"mfa_token": r["mfa_token"], "method": "totp", "code": used})
    assert bad.json()["code"] == "INVALID_CODE"  # the code used at enrollment can't be replayed

    nxt = totp.at(time.time() + 30)
    ok = client.post(f"{API}/mfa/verify", json={"mfa_token": r["mfa_token"], "method": "totp", "code": nxt})
    assert ok.status_code == 200 and ok.json()["access_token"]

    mfa_token = _login(client).json()["mfa_token"]
    body = {"mfa_token": mfa_token, "method": "recovery_code", "code": recovery[0].lower()}
    assert client.post(f"{API}/mfa/verify", json=body).status_code == 200
    mfa_token = _login(client).json()["mfa_token"]
    body["mfa_token"] = mfa_token
    assert client.post(f"{API}/mfa/verify", json=body).json()["code"] == "INVALID_CODE"  # one use only


def test_email_code_as_second_factor(client, db, institution):
    _signup(client, db, institution)
    _enroll_totp(client, _login(client).json()["access_token"])
    mfa_token = _login(client).json()["mfa_token"]
    assert client.post(f"{API}/mfa/send-code", json={"mfa_token": mfa_token}).status_code == 202
    assert client.post(f"{API}/mfa/send-code", json={"mfa_token": mfa_token}).status_code == 429
    code = re.search(r"sign-in code is (\d{6})", _last_email("amara@uni.edu")).group(1)
    r = client.post(f"{API}/mfa/verify", json={"mfa_token": mfa_token, "method": "email", "code": code})
    assert r.status_code == 200
    me = client.get(f"{API}/me", headers=_bearer(r.json()["access_token"]))
    assert me.status_code == 200


def test_superadmins_must_enroll_before_signing_in(client, db, institution):
    _signup(client, db, institution, email="ada@uni.edu", role="superadmin")
    r = _login(client, email="ada@uni.edu").json()
    assert r["status"] == "mfa_enrollment_required" and "access_token" not in {k for k, v in r.items() if v}
    secret = client.post(f"{API}/mfa/enrollment/start", json={"mfa_token": r["mfa_token"]}).json()["secret"]
    done = client.post(f"{API}/mfa/enrollment/confirm",
                       json={"mfa_token": r["mfa_token"], "code": pyotp.TOTP(secret).now()})
    assert done.status_code == 200 and len(done.json()["recovery_codes"]) == 10
    assert db.scalar(select(AuthSession)).mfa_verified is True


def test_an_emailed_code_instead_of_the_required_app(client, db, institution, monkeypatch):
    _signup(client, db, institution, email="ada@uni.edu", role="superadmin")
    r = _login(client, email="ada@uni.edu").json()
    assert (r["status"], r["methods"]) == ("mfa_enrollment_required", ["email"])
    step = {"mfa_token": r["mfa_token"]}
    assert client.post(f"{API}/mfa/send-code", json=step).status_code == 202
    code = re.search(r"sign-in code is (\d{6})", _last_email("ada@uni.edu")).group(1)

    wrong = "000000" if code != "000000" else "111111"
    for method, value in [("email", wrong), ("totp", code), ("recovery_code", code)]:
        refused = client.post(f"{API}/mfa/verify", json={**step, "method": method, "code": value})
        assert (refused.status_code, refused.json()["code"]) == (400, "INVALID_CODE")
    assert client.post(f"{API}/mfa/verify", json={**step, "method": "email", "code": code}).status_code == 200
    assert db.scalar(select(AuthSession)).mfa_verified is True
    again = client.post(f"{API}/mfa/verify", json={**step, "method": "email", "code": code})
    assert again.status_code == 400  # a code works once
    assert _login(client, email="ada@uni.edu").json()["status"] == "mfa_enrollment_required"  # asked every time

    monkeypatch.setattr(get_settings(), "mfa_email_otp_enabled", False)
    r = _login(client, email="ada@uni.edu").json()
    assert (r["status"], r["methods"]) == ("mfa_enrollment_required", [])
    refused = client.post(f"{API}/mfa/send-code", json={"mfa_token": r["mfa_token"]})
    assert (refused.status_code, refused.json()["code"]) == (400, "OTP_UNAVAILABLE")


def test_a_sign_in_code_that_cannot_be_sent(client, db, institution, monkeypatch):
    _signup(client, db, institution, email="ada@uni.edu", role="superadmin")
    step = {"mfa_token": _login(client, email="ada@uni.edu").json()["mfa_token"]}
    with monkeypatch.context() as broken:
        broken.setattr(security, "deliver_email", lambda *a, **k: False)
        failed = client.post(f"{API}/mfa/send-code", json=step)
    assert (failed.status_code, failed.json()["code"]) == (503, "EMAIL_NOT_SENT")
    assert client.post(f"{API}/mfa/send-code", json=step).status_code == 202  # no need to wait after a failure


def test_the_design_of_an_email_with_a_code():
    html = security.html_wrapper("Confirm <b>", "Hi & welcome", code="123456", button="Confirm my email",
                                 link='https://x.example/verify-email#token=a"b', note="Works once.")
    assert "123456" in html and "Works once." in html and "Hi &amp; welcome" in html
    assert 'href="https://x.example/verify-email#token=a&quot;b"' in html
    assert "<b>" not in html and "class=" not in html  # escaped, and styled without a style sheet


# ---------------------------------------------------------------- passwords


def test_password_reset_signs_out_everywhere(client, db, institution):
    _signup(client, db, institution)
    access = _login(client).json()["access_token"]
    assert client.post(f"{API}/password-reset/request", json={"email": "nobody@uni.edu"}).status_code == 202
    assert client.post(f"{API}/password-reset/request", json={"email": "amara@uni.edu"}).status_code == 202
    token = re.search(r"#token=(\S+)", _last_email("amara@uni.edu")).group(1)

    r = client.post(f"{API}/password-reset/confirm", json={"token": token, "new_password": "New-Secret-Pass-7"})
    assert r.status_code == 200
    assert client.get(f"{API}/me", headers=_bearer(access)).status_code == 401
    assert _login(client).status_code == 401
    assert _login(client, password="New-Secret-Pass-7").status_code == 200
    again = client.post(f"{API}/password-reset/confirm", json={"token": token, "new_password": "Other-Pass-99x"})
    assert again.json()["code"] == "RESET_LINK_INVALID"


def test_change_password_keeps_this_session_only(client, db, institution):
    _signup(client, db, institution)
    other = _login(client).json()["access_token"]
    this = _login(client).json()["access_token"]
    r = client.post(f"{API}/password/change", headers=_bearer(this),
                    json={"current_password": PASSWORD, "new_password": "Brand-New-Pass-5"})
    assert r.status_code == 200
    assert client.get(f"{API}/me", headers=_bearer(this)).status_code == 200
    assert client.get(f"{API}/me", headers=_bearer(other)).status_code == 401
