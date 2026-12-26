"""Sign-in, sign-up and token paths the feature tests don't reach. Each test records what happens today."""

from __future__ import annotations

import re
from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import jwt
import pyotp
import pytest
from argon2 import PasswordHasher
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.asymmetric.ec import SECP256R1, generate_private_key
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat
from pydantic import SecretStr
from sqlalchemy import select, update

from app.config import get_settings
from app.controllers import controls, security
from app.controllers.security import AppError, create_jwt_token
from app.models import (
    AuthSession,
    EmailVerificationToken,
    GuardianInvite,
    MfaFactor,
    OtpChallenge,
    Record,
    RefreshToken,
    Role,
    User,
)
from tests.characterization.conftest import PASSWORD, answer
from tests.characterization.test_feature01_auth import NEW_PASSWORD, bearer, csrf, emailed, login, new_key, signup


def set_up_authenticator(api, who, clock) -> str:
    secret = api(who, "POST", "/auth/mfa/totp/start").json()["secret"]
    api(who, "POST", "/auth/mfa/totp/confirm", json={"code": pyotp.TOTP(secret).at(clock.now)})
    return secret


# ---------------------------------------------------------------- sessions


def test_a_refresh_token_sent_in_the_body(api, person):
    """The way of a client without cookies. Using the old token again ends the session."""
    person("sam")
    login(api, "sam")
    first = api.client.cookies["lms_refresh"]
    api.client.cookies.clear()
    second = api(None, "POST", "/auth/refresh", json={"refresh_token": first}).json()["refresh_token"]
    assert second != first
    assert answer(api(None, "POST", "/auth/refresh", json={"refresh_token": first})) == (401, "SESSION_EXPIRED")
    assert answer(api(None, "POST", "/auth/refresh", json={"refresh_token": second})) == (401, "SESSION_EXPIRED")
    api.rows(AuthSession, "revoked_at", "revoked_reason", "last_seen_at")
    api.rows(RefreshToken, "used_at", "revoked_at", "expires_at")
    api.check("gaps_refresh_in_body")


def test_signing_out_without_a_session(api, person, db):
    assert api(None, "POST", "/auth/logout").status_code == 204
    person("sam")
    login(api, "sam")
    db.execute(update(RefreshToken).values(session_id=None))  # as issued before sessions existed
    db.commit()
    assert answer(api(None, "POST", "/auth/refresh", headers=csrf(api))) == (401, "SESSION_EXPIRED")
    assert api(None, "POST", "/auth/logout", headers=csrf(api)).status_code == 204
    assert db.scalars(select(RefreshToken.revoked_at)).all()[-1] is not None
    assert "auth.logout" not in db.scalars(select(Record.action)).all()


def test_an_access_token_that_names_nobody(api):
    for claims in ({"sid": "x"}, {}):
        token = create_jwt_token("not-an-id", "access", timedelta(minutes=5), claims)
        assert answer(api(None, "GET", "/auth/me", headers={"Authorization": f"Bearer {token}"})) == (401, "NOT_AUTHENTICATED")


def test_an_old_password_hash_is_renewed_at_sign_in(api, person, db):
    sam = person("sam", password_hash=PasswordHasher(time_cost=1, memory_cost=8, parallelism=1).hash(PASSWORD))
    assert login(api, "sam").status_code == 200
    assert "m=8," not in db.scalar(select(User.password_hash).where(User.id == sam.id))
    assert login(api, "sam").status_code == 200


def test_failures_are_forgotten_after_the_lockout_window(api, clock, person):
    person("sam")
    for _ in range(3):
        login(api, "sam", "wrong")
    clock.tick(minutes=16)
    assert [answer(login(api, "sam", "wrong")) for _ in range(4)] == [(401, "INVALID_CREDENTIALS")] * 4


# ---------------------------------------------------------------- two-step verification


def test_an_account_disabled_between_the_two_steps(api, clock, person, db):
    sam = person("sam")
    set_up_authenticator(api, sam, clock)
    token = login(api, "sam").json()["mfa_token"]
    db.get(User, sam.id).status = "disabled"
    db.commit()
    body = {"mfa_token": token, "method": "totp", "code": "000000"}
    assert answer(api(None, "POST", "/auth/mfa/verify", json=body)) == (401, "NOT_AUTHENTICATED")


def test_an_emailed_code_ends_after_ten_minutes_or_five_tries(api, clock, person, monkeypatch):
    monkeypatch.setattr(get_settings(), "login_free_attempts", 100)
    set_up_authenticator(api, person("sam"), clock)

    def verify(code):
        return answer(api(None, "POST", "/auth/mfa/verify", json={"mfa_token": token, "method": "email", "code": code}))

    def send():
        clock.tick(minutes=1)
        api(None, "POST", "/auth/mfa/send-code", json={"mfa_token": token, "channel": "email"})
        return emailed(r"\b(\d{6})\b")

    token = login(api, "sam").json()["mfa_token"]
    assert verify("000000") == (400, "INVALID_CODE")  # none was sent yet
    code = send()
    assert [verify("abcdef") for _ in range(5)] == [(400, "INVALID_CODE")] * 5
    assert verify(code) == (400, "INVALID_CODE")
    late = send()
    clock.tick(minutes=11)
    token = login(api, "sam").json()["mfa_token"]
    assert verify(late) == (400, "INVALID_CODE")
    assert verify(send()) == (200, None)


def test_starting_the_authenticator_setup_again_replaces_the_secret(api, clock, person, db):
    sam = person("sam")
    first, second = [api(sam, "POST", "/auth/mfa/totp/start").json()["secret"] for _ in range(2)]
    assert first != second
    assert len(db.scalars(select(MfaFactor)).all()) == 1
    path = "/auth/mfa/totp/confirm"
    assert answer(api(sam, "POST", path, json={"code": pyotp.TOTP(first).at(clock.now)})) == (400, "INVALID_CODE")
    assert api(sam, "POST", path, json={"code": pyotp.TOTP(second).at(clock.now)}).status_code == 200


# ---------------------------------------------------------------- emailed links and codes


def test_email_confirmation_with_a_code(api, person, monkeypatch):
    monkeypatch.setattr(get_settings(), "login_free_attempts", 100)
    signup(api, registration_key=new_key(api, person("admin", "admin")))
    code = emailed(r"\b(\d{6})\b")

    def confirm(value, email="nora@example.com"):
        return answer(api(None, "POST", "/auth/email-verification/confirm-code", json={"email": email, "code": value}))

    assert confirm(code, "nobody@example.com") == (400, "INVALID_CODE")
    wrong = "000000" if code != "000000" else "111111"
    assert [confirm(wrong) for _ in range(5)] == [(400, "INVALID_CODE")] * 5
    assert confirm(code) == (400, "INVALID_CODE")  # too many tries
    api(None, "POST", "/auth/email-verification/resend", json={"email": " Nora@Example.com "})
    assert confirm(emailed(r"\b(\d{6})\b")) == (200, None)
    api(None, "POST", "/auth/email-verification/resend", json={"email": "nora@example.com"})  # nothing to send now
    api.rows(EmailVerificationToken, "code_attempts", "used_at", "expires_at")
    api.check("gaps_email_code")


def test_only_the_newest_confirmation_link_works(api, person):
    signup(api, registration_key=new_key(api, person("admin", "admin")))
    first = emailed(r"token=([\w-]+)")
    api(None, "POST", "/auth/email-verification/resend", json={"email": "nora@example.com"})
    second = emailed(r"token=([\w-]+)")

    def confirm(token):
        return answer(api(None, "POST", "/auth/email-verification/confirm", json={"token": token}))

    assert [confirm("x"), confirm(first), confirm(second)] == [
        (400, "VERIFY_LINK_INVALID"), (400, "VERIFY_LINK_INVALID"), (200, None)]


def test_a_confirmation_link_for_an_address_that_changed(api, person, db):
    signup(api, registration_key=new_key(api, person("admin", "admin")))
    db.execute(update(User).where(User.email == "nora@example.com").values(email="new@example.com"))
    db.commit()
    link = {"token": emailed(r"token=([\w-]+)")}
    assert answer(api(None, "POST", "/auth/email-verification/confirm", json=link)) == (400, "VERIFY_LINK_INVALID")


def test_links_expire(api, clock, person):
    signup(api, registration_key=new_key(api, person("admin", "admin")))
    link = {"token": emailed(r"token=([\w-]+)")}
    clock.tick(hours=48)
    assert answer(api(None, "POST", "/auth/email-verification/confirm", json=link)) == (400, "VERIFY_LINK_INVALID")
    person("sam")
    api(None, "POST", "/auth/password-reset/request", json={"email": "sam@example.com"})
    body = {"token": emailed(r"token=([\w-]+)"), "new_password": NEW_PASSWORD}
    clock.tick(minutes=30)
    assert answer(api(None, "POST", "/auth/password-reset/confirm", json=body)) == (400, "RESET_LINK_INVALID")


def test_a_password_reset_uses_up_every_reset_link(api, person):
    person("sam")
    tokens = []
    for _ in range(2):
        api(None, "POST", "/auth/password-reset/request", json={"email": "sam@example.com"})
        tokens.append(emailed(r"token=([\w-]+)"))
    assert [answer(api(None, "POST", "/auth/password-reset/confirm", json={"token": t, "new_password": NEW_PASSWORD}))
            for t in reversed(tokens)] == [(200, None), (400, "RESET_LINK_INVALID")]


@pytest.mark.parametrize("path", ["/auth/password-reset/request", "/auth/email-verification/resend"])
def test_emails_can_be_asked_for_only_so_often(api, path):
    """The limits are per address and separate for the two kinds of email. Unknown addresses count too."""
    found = [api(None, "POST", path, json={"email": "Nobody@example.com"}) for _ in range(6)]
    assert [answer(r) for r in found] == [(202, None)] * 5 + [(429, "ACCOUNT_TEMPORARILY_LOCKED")]
    assert found[-1].json()["error"] == "Too many attempts. Wait 15 minutes before asking for another email."
    assert api(None, "POST", path, json={"email": "other@example.com"}).status_code == 202
    other = {"/auth/password-reset/request", "/auth/email-verification/resend"} - {path}
    assert api(None, "POST", other.pop(), json={"email": "nobody@example.com"}).status_code == 202


# ---------------------------------------------------------------- registration keys and roles


@pytest.mark.parametrize("fields,code", [
    ({"role_key": "parent"}, "ROLE_NOT_ALLOWED"),
    ({"scope_type": "self"}, "INVALID_SCOPE"),
    ({"scope_type": "section"}, "SCOPE_ID_REQUIRED"),
    ({"max_uses": 0}, "INVALID_MAX_USES_OR_EXPIRES"),
    ({"max_uses": 501}, "INVALID_MAX_USES_OR_EXPIRES"),
    ({"expires_in_days": 91}, "INVALID_MAX_USES_OR_EXPIRES"),
    # Order of the checks: the first problem wins.
    ({"role_key": "parent", "scope_type": "self", "max_uses": 0}, "ROLE_NOT_ALLOWED"),
    ({"scope_type": "self", "max_uses": 0}, "INVALID_SCOPE"),
])
def test_a_script_cannot_issue_a_wrong_key(institution, db, fields, code):
    good = dict(institution_id=institution.id, role_key="student", scope_type="institution", scope_id=None, label="",
                max_uses=1, expires_in_days=1, actor_id=None)
    controls.ensure_system_roles(db)
    with pytest.raises(AppError) as refused:
        controls.issue_registration_key(db, **{**good, **fields})
    assert refused.value.code == code


def test_built_in_roles_cannot_be_changed(api, account, db):
    boss = account("boss", "superadmin")
    role = db.scalar(select(Role.id).where(Role.key == "student"))
    path, body = f"/auth/admin/roles/{role}/capabilities", {"capabilities": ["users.read"]}
    assert answer(api(boss, "PUT", path, json=body)) == (404, "NOT_FOUND")
    db.get(User, boss.id).institution_id = None
    db.commit()
    assert answer(api(boss, "PUT", path, json=body)) == (403, "SYSTEM_ROLE_READONLY")


def test_a_custom_role_in_the_role_list(api, account, db):
    """A custom role shows its own capabilities; a built-in role also shows those the program gives it."""
    admin = account("admin", "admin")
    api(admin, "POST", "/auth/admin/roles", json={"key": "helper", "name": "Helper", "capabilities": ["users.read"]})
    student = db.scalar(select(Role).where(Role.key == "student"))
    student.capabilities = [c for c in student.capabilities if c.capability != "courses.read"]
    db.commit()
    found = {r["key"]: r["capabilities"] for r in api(admin, "GET", "/auth/admin/roles").json()}
    assert (found["helper"], found["student"]) == (["users.read"], ["courses.read", "workload.self"])


# ---------------------------------------------------------------- Google, Apple and the development provider


@pytest.fixture
def providers(monkeypatch):
    """Google and Apple configured, with their token endpoint and published keys replaced by local ones."""
    settings, key = get_settings(), rsa.generate_private_key(public_exponent=65537, key_size=2048)
    apple_key = generate_private_key(SECP256R1())
    pem = apple_key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()).decode()
    for name, value in {"google_client_id": "google-id", "google_client_secret": SecretStr("google-secret"),
                        "apple_client_id": "apple-id", "apple_team_id": "team", "apple_key_id": "key-1",
                        "apple_private_key": SecretStr(pem)}.items():
        monkeypatch.setattr(settings, name, value)
    sent, claims = [], {}

    def post_token(url, data):
        sent.append((url, data))
        return {"id_token": jwt.encode(claims, key, algorithm="RS256")}

    monkeypatch.setattr(security, "_post_token", post_token)
    monkeypatch.setattr(security, "_signing_key", lambda url, token: sent.append(url) or key.public_key())
    return sent, claims, apple_key.public_key()


@pytest.mark.parametrize("provider,issuer,extra", [
    ("google", "https://accounts.google.com", {"email_verified": True, "name": "Leo Lee"}),
    ("apple", "https://appleid.apple.com", {"email_verified": "true", "name": "Ignored"}),
])
def test_what_is_sent_to_a_real_provider(api, clock, providers, provider, issuer, extra):
    sent, claims, apple_key = providers
    url = api(None, "GET", f"/auth/sso/{provider}/start").json()["url"]
    query = parse_qs(urlparse(url).query)
    now = int(clock.now.timestamp())
    claims.update(iss=issuer, aud=f"{provider}-id", sub="77", email="Leo@Example.com", iat=now, exp=now + 300,
                  nonce=query["nonce"][0], **extra)
    done = api(None, "POST", f"/auth/sso/{provider}/callback", params={"code": "abc", "state": query["state"][0]}).json()
    assert (done["status"], done["email"]) == ("signup_required", "leo@example.com")
    assert done["full_name"] == ("Leo Lee" if provider == "google" else None)  # Apple sends the name to the browser

    (token_url, data), keys_url = sent
    if provider == "apple":
        secret = data.pop("client_secret")
        assert jwt.get_unverified_header(secret)["kid"] == "key-1"
        signed = jwt.decode(secret, apple_key, algorithms=["ES256"], audience=issuer, options={"verify_exp": False, "verify_iat": False})
        assert (signed["iss"], signed["sub"], signed["exp"] - signed["iat"]) == ("team", "apple-id", 300)
    api.calls.clear()
    api.state["sent"] = [{"consent": re.sub(r"(state|nonce)=[^&]+", r"\1=<value>", url), "token": token_url,
                          "data": data, "keys": keys_url}]
    api.check(f"gaps_sso_{provider}")


def test_a_provider_that_is_not_set_up(monkeypatch):
    for provider in (security.Google(), security.Apple()):
        for call in (lambda: provider.authorization_url("s", "n"), lambda: provider.exchange("c", "n")):
            with pytest.raises(security.SsoNotConfigured, match=provider.key):
                call()


def test_the_development_provider_is_off_in_production(api, demo_mode, monkeypatch):
    monkeypatch.setattr(get_settings(), "env", "production")
    assert [p["key"] for p in api(None, "GET", "/auth/sso/providers").json()] == ["google", "apple"]
    assert answer(api(None, "GET", "/auth/sso/simulated/start")) == (501, "SSO_NOT_CONFIGURED")
    for call in (lambda: security.Simulated().authorization_url("s", "n"), lambda: security.Simulated().exchange("a@b|c|d", "n")):
        with pytest.raises(security.SsoNotConfigured):
            call()


def test_an_identity_without_a_confirmed_address(api, monkeypatch, person, demo_mode):
    """It cannot sign up, and it is not linked to the account that has the same address."""
    person("leo")
    state = parse_qs(urlparse(api(None, "GET", "/auth/sso/simulated/start").json()["url"]).query)["state"][0]
    real = security.Simulated.exchange

    def unconfirmed(self, code, nonce):
        identity = real(self, code, nonce)
        object.__setattr__(identity, "email_verified", False)
        return identity

    monkeypatch.setattr(security.Simulated, "exchange", unconfirmed)
    response = api(None, "POST", "/auth/sso/simulated/callback", params={"code": "leo@example.com|Leo|1", "state": state})
    assert answer(response) == (400, "SSO_EMAIL_UNVERIFIED")


def test_apple_sends_a_name_without_any_text(api):
    for user in ('{"name": {"firstName": " "}}', '{"name": null}', "[]", '{"name": {"firstName": "' + "x" * 150 + '"}}'):
        api(None, "POST", "/auth/sso/apple/return", data={"code": "c", "state": "s", "user": user})
    locations = [call["location"] for call in api.calls]
    assert ["name=" in location for location in locations] == [False, False, False, True]
    assert locations[-1].endswith("&name=" + "x" * 100)


# ---------------------------------------------------------------- people and invitations


def test_a_new_user_keeps_the_given_time_zone_or_gets_utc(api, account, db):
    admin = account("admin", "admin")
    new = {"full_name": "  New   User  ", "email": "New@example.com", "timezone": ""}
    assert api(admin, "POST", "/auth/admin/users", json=new).json() | {"id": None} == {
        "id": None, "email": "new@example.com", "full_name": "New User", "status": "active", "timezone": "UTC",
        "last_login_at": None, "roles": []}
    assert "confirmation code" in security.DEV_OUTBOX[-1]["body"]


def test_a_guardian_invitation(api, person, db):
    sam = person("sam")
    api(sam, "POST", "/auth/guardian-invites", json={})
    api(sam, "POST", "/auth/guardian-invites", json={
        "guardian_email": " Pat@Example.com ", "relation": " aunt ", "permitted_fields": ["early_warning"], "notify": True,
        "expires_in_days": 30})
    assert answer(api(sam, "POST", "/auth/guardian-invites", json={"expires_in_days": 31})) == (422, None)
    api.rows(GuardianInvite, "guardian_email", "relation", "permitted_fields", "notify", "expires_at")
    api.check("gaps_guardian_invites")


def test_sessions_after_a_sso_sign_in(api, person, demo_mode):
    person("ann")
    state = parse_qs(urlparse(api(None, "GET", "/auth/sso/simulated/start").json()["url"]).query)["state"][0]
    ann = bearer(api(None, "POST", "/auth/sso/simulated/callback", params={"code": "ann@example.com|Ann|1", "state": state}))
    assert [s["auth_method"] for s in api(None, "GET", "/auth/sessions", headers=ann).json()] == ["sso:simulated", "password"]


def test_used_and_unused_codes_in_the_database(api, clock, person, db):
    """Raw codes are never stored."""
    set_up_authenticator(api, person("sam"), clock)
    token = login(api, "sam").json()["mfa_token"]
    api(None, "POST", "/auth/mfa/send-code", json={"mfa_token": token, "channel": "email"})
    code = emailed(r"\b(\d{6})\b")
    [challenge] = db.scalars(select(OtpChallenge)).all()
    assert code not in challenge.code_hash and challenge.attempts == 0 and challenge.consumed_at is None
