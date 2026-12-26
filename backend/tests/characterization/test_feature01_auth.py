"""Feature 1, authentication: full answers, side effects and every refusal."""

from __future__ import annotations

import re

import pyotp
import pytest
from sqlalchemy import select

from app.controllers import security
from app.models import AuthSession, LoginThrottle, Role, User
from tests.characterization.conftest import PASSWORD, answer

NEW_PASSWORD = "Battery-Staple-77"


def emailed(pattern: str) -> str:
    """The code or link in the newest email."""
    return re.search(pattern, security.DEV_OUTBOX[-1]["body"])[1]


def login(api, name, password=PASSWORD):
    return api(None, "POST", "/auth/login", json={"email": f"{name}@example.com", "password": password})


def bearer(response):
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def csrf(api):
    return {"X-CSRF-Token": api.client.cookies.get("lms_csrf", "")}


def new_key(api, admin, role="student", **fields) -> str:
    response = api(admin, "POST", "/auth/registration-keys", json={"role_key": role, "max_uses": 5, **fields})
    return response.json()["raw_key"]


def signup(api, name="nora", **fields):
    body = {"full_name": "Nora  Ali", "email": f"{name}@example.com", "password": PASSWORD, **fields}
    return api(None, "POST", "/auth/signup", json=body)


def test_student_signup_to_sign_out(api, person):
    key = new_key(api, person("admin", "admin"))
    assert signup(api, registration_key=key).status_code == 202
    link = emailed(r"token=([\w-]+)")
    assert answer(login(api, "nora")) == (403, "EMAIL_NOT_VERIFIED")
    api(None, "POST", "/auth/email-verification/confirm", json={"token": link})
    assert answer(api(None, "POST", "/auth/email-verification/confirm", json={"token": link})) == (400, "VERIFY_LINK_INVALID")
    headers = bearer(login(api, "nora"))
    api(None, "GET", "/auth/me", headers=headers)
    api(None, "GET", "/auth/sessions", headers=headers)
    api(None, "POST", "/auth/refresh", headers=csrf(api))
    api(None, "POST", "/auth/logout", headers=csrf(api))
    assert answer(api(None, "GET", "/auth/me", headers=headers)) == (401, "SESSION_EXPIRED")
    assert answer(api(None, "POST", "/auth/refresh")) == (401, "NOT_AUTHENTICATED")
    api.rows(AuthSession, "auth_method", "mfa_verified", "revoked_at", "revoked_reason")
    api.check("auth_student_signup")


def test_staff_and_parent_signup(api, person):
    admin, student = person("admin", "admin"), person("sam")
    assert signup(api, "ta", account_type="staff", registration_key=new_key(api, admin, "teaching_assistant")).status_code == 202
    invite = api(student, "POST", "/auth/guardian-invites", json={
        "guardian_email": "Pat@Example.com", "relation": "mother", "permitted_fields": ["early_warning"], "notify": True})
    code = invite.json()["code"]
    assert signup(api, "pat", account_type="parent", guardian_code=code).status_code == 202
    assert answer(signup(api, "pat2", account_type="parent", guardian_code=code)) == (400, "SIGNUP_REJECTED")
    link = api(student, "GET", "/auth/guardian-links").json()[0]["id"]
    assert answer(api(admin, "DELETE", f"/auth/guardian-links/{link}")) == (404, "NOT_FOUND")
    assert api(student, "DELETE", f"/auth/guardian-links/{link}").status_code == 204
    assert api(student, "DELETE", f"/auth/guardian-links/{link}").status_code == 204
    api(student, "GET", "/auth/guardian-links")
    api.check("auth_staff_and_parent_signup")


def test_signup_with_a_taken_email_gives_the_same_answer(api, person):
    key = new_key(api, person("admin", "admin"))
    person("sam")
    taken, new = signup(api, "sam", registration_key=key), signup(api, "nora", registration_key=key)
    assert (taken.status_code, taken.json()) == (new.status_code, new.json())
    api.check("auth_signup_taken_email")


@pytest.mark.parametrize("fields,expected", [
    ({"full_name": "   "}, (400, "NAME_REQUIRED")),
    ({"password": "short"}, (400, "WEAK_PASSWORD")),
    ({"password": "password123"}, (400, "WEAK_PASSWORD")),
    ({"password": "nora-Battery-77"}, (400, "WEAK_PASSWORD")),
    ({"registration_key": None}, (400, "REGISTRATION_KEY_REQUIRED")),
    ({"registration_key": "STU-AAAA-BBBB"}, (400, "SIGNUP_REJECTED")),
    ({"account_type": "staff"}, (400, "ROLE_KEY_MISMATCH")),
    ({"account_type": "parent"}, (400, "GUARDIAN_CODE_REQUIRED")),
    ({"account_type": "parent", "guardian_code": "GRD-AAAA"}, (400, "SIGNUP_REJECTED")),
    ({"institution_id": "00000000-0000-4000-8000-000000000000"}, (403, "INSTITUTION_MISMATCH")),
    ({"account_type": "alien"}, (422, None)),
    ({"email": "nobody"}, (422, None)),
    # Order of the checks: the first problem wins.
    ({"full_name": " ", "password": "short", "registration_key": None}, (400, "NAME_REQUIRED")),
    ({"password": "short", "registration_key": None}, (400, "WEAK_PASSWORD")),
])
def test_signup_refusals(api, person, fields, expected):
    key = new_key(api, person("admin", "admin"))
    assert answer(signup(api, **{"registration_key": key, **fields})) == expected


@pytest.mark.parametrize("setting,account_type,expected", [
    ({"signup.student_open": False}, "student", (403, "STUDENT_SIGNUP_CLOSED")),
    ({"signup.student_email_domains": ["@Uni.edu", "uni.org"]}, "student", (400, "EMAIL_DOMAIN_NOT_ALLOWED")),
    ({"signup.parent_open": False}, "parent", (403, "PARENT_SIGNUP_CLOSED")),
])
def test_signup_closed_by_the_institution(api, person, setting, account_type, expected):
    admin, student = person("admin", "admin"), person("sam")
    key = new_key(api, admin)
    code = api(student, "POST", "/auth/guardian-invites", json={}).json()["code"]
    assert api(admin, "PATCH", "/auth/admin/institution/settings", json={"settings": setting}).status_code == 200
    assert answer(signup(api, account_type=account_type, registration_key=key, guardian_code=code)) == expected


@pytest.mark.parametrize("change", ["used up", "expired", "revoked", "staff key as student", "wrong role"])
def test_registration_key_that_no_longer_works(api, clock, person, change):
    admin = person("admin", "admin")
    if change in ("staff key as student", "wrong role"):
        key = new_key(api, admin, "instructor")
        fields = {} if change == "staff key as student" else {"account_type": "staff", "role_key": "registrar"}
        assert answer(signup(api, registration_key=key, **fields)) == (400, "ROLE_KEY_MISMATCH")
        return
    key = new_key(api, admin, max_uses=1, expires_in_days=1)
    if change == "used up":
        assert signup(api, "first", registration_key=key).status_code == 202
    elif change == "revoked":
        key_id = api(admin, "GET", "/auth/registration-keys").json()[0]["id"]
        api(admin, "POST", f"/auth/registration-keys/{key_id}/revoke", json={"reason": "no longer needed"})
    else:
        clock.tick(days=1)
    assert answer(signup(api, registration_key=key)) == (400, "SIGNUP_REJECTED")


def test_guessed_keys_and_codes_are_slowed_down_together(api, client):
    key, code = {"registration_key": "STU-AAAA-BBBB"}, {"account_type": "parent", "guardian_code": "GRD-AAAA"}
    assert [answer(signup(api, **guess)) for guess in (key, key, key, code, code, key)] == [
        *[(400, "SIGNUP_REJECTED")] * 5, (429, "SLOW_DOWN")]


def test_repeated_sign_in_failures(api, person):
    person("sam")
    assert [answer(login(api, "sam", "wrong")) for _ in range(7)][3:] == [
        (401, "INVALID_CREDENTIALS"), (401, "INVALID_CREDENTIALS"), (429, "SLOW_DOWN"), (401, "INVALID_CREDENTIALS")]
    login(api, "nobody", "wrong")
    login(api, "sam")
    api.rows(LoginThrottle, "failures", "next_allowed_at", "locked_until")
    api.check("auth_sign_in_failures")


def test_sign_in_with_an_inactive_account_looks_like_a_wrong_password(api, person):
    person("sam", status="disabled")
    person("ann")
    disabled, wrong = login(api, "sam"), login(api, "ann", "wrong")
    assert (disabled.status_code, disabled.json()) == (wrong.status_code, wrong.json())


def test_two_step_verification(api, clock, person):
    sam = person("sam")
    assert answer(api(sam, "POST", "/auth/mfa/totp/confirm", json={"code": "000000"})) == (400, "MFA_SETUP_NOT_STARTED")
    assert answer(api(sam, "POST", "/auth/mfa/totp/remove", json={"password": PASSWORD, "code": "000000"})) == (400, "MFA_NOT_ENROLLED")
    secret = api(sam, "POST", "/auth/mfa/totp/start").json()["secret"]

    def code():
        clock.tick(seconds=30)  # a code works once
        return pyotp.TOTP(secret).at(clock.now)

    assert answer(api(sam, "POST", "/auth/mfa/totp/confirm", json={"code": "000000"})) == (400, "INVALID_CODE")
    api(sam, "POST", "/auth/mfa/totp/confirm", json={"code": code()})
    api(sam, "GET", "/auth/mfa")
    assert answer(api(sam, "POST", "/auth/mfa/totp/start")) == (409, "MFA_ALREADY_ENROLLED")
    assert answer(api(sam, "POST", "/auth/mfa/recovery-codes", json={"code": "000000"})) == (400, "INVALID_CODE")
    recovery = api(sam, "POST", "/auth/mfa/recovery-codes", json={"code": code()}).json()["recovery_codes"]

    def verify(method, value):
        token = login(api, "sam").json()["mfa_token"]
        if method == "email":
            api(None, "POST", "/auth/mfa/send-code", json={"mfa_token": token, "channel": "email"})
            assert answer(api(None, "POST", "/auth/mfa/send-code", json={"mfa_token": token, "channel": "email"})) == (429, "TOO_MANY_REQUESTS")
            value = value or emailed(r"\b(\d{6})\b")
        return api(None, "POST", "/auth/mfa/verify", json={"mfa_token": token, "method": method, "code": value})

    assert answer(verify("totp", "000000")) == (400, "INVALID_CODE")
    assert verify("totp", code()).status_code == 200
    assert verify("recovery_code", recovery[0]).status_code == 200
    assert answer(verify("recovery_code", recovery[0])) == (400, "INVALID_CODE")
    assert answer(verify("email", "abcdef")) == (400, "INVALID_CODE")
    clock.tick(seconds=30)  # until another email may be sent
    assert verify("email", None).status_code == 200
    assert answer(api(None, "POST", "/auth/mfa/verify", json={"mfa_token": "x", "method": "totp", "code": "000000"})) == (401, "MFA_TOKEN_EXPIRED")
    api(sam, "GET", "/auth/mfa")
    # A wrong password here is a 401, the same status as an ended session.
    assert answer(api(sam, "POST", "/auth/mfa/totp/remove", json={"password": "wrong", "code": "000000"})) == (401, "INVALID_CREDENTIALS")
    assert answer(api(sam, "POST", "/auth/mfa/totp/remove", json={"password": PASSWORD, "code": "000000"})) == (400, "INVALID_CODE")
    assert api(sam, "POST", "/auth/mfa/totp/remove", json={"password": PASSWORD, "code": recovery[1]}).status_code == 200
    api(sam, "GET", "/auth/mfa")
    api.rows(AuthSession, "auth_method", "mfa_verified", "revoked_reason")
    api.rows(LoginThrottle, "failures")  # a right code clears the earlier failures
    api.check("auth_two_step")


def test_email_codes_can_be_turned_off(api, clock, person, monkeypatch):
    from app.config import get_settings

    sam = person("sam")
    secret = api(sam, "POST", "/auth/mfa/totp/start").json()["secret"]
    api(sam, "POST", "/auth/mfa/totp/confirm", json={"code": pyotp.TOTP(secret).at(clock.now)})
    body = {"mfa_token": login(api, "sam").json()["mfa_token"], "channel": "email"}
    assert api(None, "POST", "/auth/mfa/send-code", json=body).status_code == 202
    code = emailed(r"\b(\d{6})\b")
    monkeypatch.setattr(get_settings(), "mfa_email_otp_enabled", False)
    token = login(api, "sam").json()
    assert token["methods"] == ["totp", "recovery_code"]
    body = {"mfa_token": token["mfa_token"], "channel": "email"}
    assert answer(api(None, "POST", "/auth/mfa/send-code", json=body)) == (400, "OTP_UNAVAILABLE")
    body = {"mfa_token": token["mfa_token"], "method": "email", "code": code}  # the code sent before
    assert answer(api(None, "POST", "/auth/mfa/verify", json=body)) == (400, "INVALID_CODE")


def test_required_two_step_setup(api, clock, person):
    admin = person("admin", "superadmin")
    assert answer(api(admin, "POST", "/auth/mfa/totp/remove", json={"password": PASSWORD, "code": "000000"})) == (403, "MFA_REQUIRED_FOR_ROLE")
    token = login(api, "admin").json()["mfa_token"]
    secret = api(None, "POST", "/auth/mfa/enrollment/start", json={"mfa_token": token}).json()["secret"]
    assert answer(api(None, "POST", "/auth/mfa/enrollment/confirm", json={"mfa_token": token, "code": "000000"})) == (400, "INVALID_CODE")
    api(None, "POST", "/auth/mfa/enrollment/confirm", json={"mfa_token": token, "code": pyotp.TOTP(secret).at(clock.now)})
    api.check("auth_required_two_step")


def test_passwords(api, person):
    sam = person("sam")

    def change(old, new):
        return api(sam, "POST", "/auth/password/change", json={"current_password": old, "new_password": new})

    assert answer(change("wrong", NEW_PASSWORD)) == (400, "INVALID_CREDENTIALS")
    assert answer(change("wrong", "short")) == (400, "INVALID_CREDENTIALS")
    assert answer(change(PASSWORD, "short")) == (400, "WEAK_PASSWORD")
    login(api, "sam")
    change(PASSWORD, NEW_PASSWORD)
    api(sam, "GET", "/auth/sessions")
    known, unknown = [api(None, "POST", "/auth/password-reset/request", json={"email": e})
                      for e in ("sam@example.com", "nobody@example.com")]
    assert (known.status_code, known.json()) == (unknown.status_code, unknown.json())
    token = emailed(r"token=([\w-]+)")

    def reset(value, new):
        return api(None, "POST", "/auth/password-reset/confirm", json={"token": value, "new_password": new})

    assert answer(reset("x", "short")) == (400, "RESET_LINK_INVALID")
    assert answer(reset(token, "short")) == (400, "WEAK_PASSWORD")
    assert reset(token, PASSWORD).status_code == 200
    assert answer(reset(token, PASSWORD)) == (400, "RESET_LINK_INVALID")
    headers = bearer(login(api, "sam"))
    login(api, "sam")
    api(None, "POST", "/auth/logout-all", headers=headers)
    api.rows(AuthSession, "auth_method", "revoked_reason")
    api.check("auth_passwords")


def test_sessions(api, person):
    sam, ann = person("sam"), person("ann")
    session = api(sam, "GET", "/auth/sessions").json()[0]["id"]
    assert answer(api(ann, "DELETE", f"/auth/sessions/{session}")) == (404, "NOT_FOUND")
    assert api(sam, "DELETE", f"/auth/sessions/{session}").status_code == 204
    assert answer(api(sam, "GET", "/auth/me")) == (401, "SESSION_EXPIRED")


def test_refresh_refusals(api, clock, person):
    person("sam")
    login(api, "sam")
    assert answer(api(None, "POST", "/auth/refresh")) == (403, "CSRF_FAILED")
    assert answer(api(None, "POST", "/auth/refresh", json={"refresh_token": "unknown"})) == (401, "SESSION_EXPIRED")
    clock.tick(days=7)
    assert answer(api(None, "POST", "/auth/refresh", headers=csrf(api))) == (401, "SESSION_EXPIRED")


def test_refresh_for_an_account_that_is_no_longer_active(api, person, db):
    sam = person("sam")
    login(api, "sam")
    db.get(User, sam.id).status = "disabled"  # directly, so the session itself stays open
    db.commit()
    assert answer(api(None, "POST", "/auth/refresh", headers=csrf(api))) == (401, "SESSION_EXPIRED")


def test_access_token_expires_after_15_minutes(api, clock, person):
    sam = person("sam")
    assert api(sam, "GET", "/auth/me").status_code == 200
    clock.tick(minutes=16)
    assert answer(api(sam, "GET", "/auth/me")) == (401, "TOKEN_EXPIRED")
    assert answer(api(None, "GET", "/auth/me")) == (401, "NOT_AUTHENTICATED")


# ---------------------------------------------------------------- Google, Apple and the development provider


def sso_callback(api, name, provider="simulated", code=None):
    api(None, "GET", f"/auth/sso/{provider}/start")
    state = re.search(r"state=([^&]+)", api.calls[-1]["body"]["url"])[1]
    code = code or f"{name}@example.com|{name.title()} Lee|{name}-1"
    return api(None, "POST", f"/auth/sso/{provider}/callback", params={"code": code, "state": state})


def test_sso(api, person, demo_mode):
    key = new_key(api, person("admin", "admin"))
    person("ann")
    api(None, "GET", "/auth/sso/providers")
    assert answer(api(None, "GET", "/auth/sso/nope/start")) == (404, "SSO_UNKNOWN_PROVIDER")
    assert answer(api(None, "GET", "/auth/sso/google/start")) == (501, "SSO_NOT_CONFIGURED")
    assert answer(sso_callback(api, "leo", code="broken")) == (400, "SSO_FAILED")
    assert answer(api(None, "POST", "/auth/sso/simulated/callback?code=a&state=b")) == (400, "OAUTH_STATE_INVALID")
    token = sso_callback(api, "leo").json()["signup_token"]
    body = {"signup_token": token, "full_name": "Leo Lee", "registration_key": key}
    assert answer(api(None, "POST", "/auth/signup/sso", json={**body, "signup_token": "x"})) == (400, "SSO_SIGNUP_EXPIRED")
    assert answer(api(None, "POST", "/auth/signup/sso", json={**body, "registration_key": None})) == (400, "REGISTRATION_KEY_REQUIRED")
    leo = bearer(api(None, "POST", "/auth/signup/sso", json=body))
    assert answer(api(None, "POST", "/auth/signup/sso", json=body)) == (409, "ACCOUNT_EXISTS")
    identity = api(None, "GET", "/auth/sso/identities", headers=leo).json()[0]["id"]
    assert answer(api(None, "DELETE", f"/auth/sso/identities/{identity}", headers=leo)) == (409, "LAST_SIGN_IN_METHOD")
    ann = bearer(sso_callback(api, "ann"))
    assert answer(api(None, "DELETE", f"/auth/sso/identities/{identity}", headers=ann)) == (404, "NOT_FOUND")
    identity = api(None, "GET", "/auth/sso/identities", headers=ann).json()[0]["id"]
    assert api(None, "DELETE", f"/auth/sso/identities/{identity}", headers=ann).status_code == 204
    api.check("auth_sso")


def test_sso_email_taken_between_the_two_steps(api, person, demo_mode):
    key = new_key(api, person("admin", "admin"))
    token = sso_callback(api, "leo").json()["signup_token"]
    person("leo")
    body = {"signup_token": token, "full_name": "Leo Lee", "registration_key": key}
    assert answer(api(None, "POST", "/auth/signup/sso", json=body)) == (409, "ACCOUNT_EXISTS")


def test_sso_with_a_disabled_account(api, person, demo_mode):
    person("sam", status="disabled")
    assert answer(sso_callback(api, "sam")) == (403, "ACCOUNT_DISABLED")


def test_apple_return(api):
    api(None, "POST", "/auth/sso/apple/return", data={
        "code": "c", "state": "s", "user": '{"name": {"firstName": "Leo", "lastName": "Lee"}}'})
    api(None, "POST", "/auth/sso/apple/return", data={"error": "user_cancelled_authorize"})
    api(None, "POST", "/auth/sso/apple/return", data={"code": "c", "state": "s", "user": "not json"})
    api.check("auth_apple_return")


# ---------------------------------------------------------------- help from administrators


def test_account_help(api, person):
    admin, sam = person("admin", "admin"), person("sam")
    for _ in range(4):
        login(api, "sam", "wrong")
    api(admin, "GET", "/auth/admin/accounts?email=sam@example.com")
    assert answer(api(admin, "GET", "/auth/admin/accounts?email=nobody@example.com")) == (404, "NOT_FOUND")
    for action in ("unlock", "mfa-reset", "sign-out"):
        path = f"/auth/admin/accounts/{sam.id}/{action}"
        assert answer(api(admin, "POST", path, json={"reason": "     "})) == (400, "REASON_REQUIRED")
        api(admin, "POST", path, json={"reason": "Asked at the help desk"})
    api(admin, "GET", "/auth/admin/accounts?email=sam@example.com")
    assert answer(api(admin, "POST", f"/auth/admin/accounts/{admin.id}/unlock", json={"reason": "my own"})) == (403, "SELF_ACTION_DENIED")
    api.rows(LoginThrottle, "failures")
    api.check("auth_account_help")


def test_startup_creates_the_built_in_roles(client, db_factory):
    with db_factory() as db:
        assert len(db.scalars(select(Role)).unique().all()) == 12
        assert db.scalar(select(User)) is None
