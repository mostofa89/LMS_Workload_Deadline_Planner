"""Feature F1 — sign in with Google / Apple, and account recovery by administrators."""

from __future__ import annotations

import time
from urllib.parse import parse_qs, urlparse

import jwt
import pyotp
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from pydantic import SecretStr
from sqlalchemy import select

from app.config import get_settings
from app.controllers import security
from app.models import SsoIdentity, User
from tests.test_auth import API, _bearer, _key, _login, _signup


@pytest.fixture(autouse=True)
def demo_mode(monkeypatch):
    """The simulated provider works only in demo mode."""
    monkeypatch.setattr(get_settings(), "demo_mode", True)


def _sso_start(client, provider="simulated") -> str:
    r = client.get(f"{API}/sso/{provider}/start")
    assert r.status_code == 200, r.text
    assert client.cookies.get("lms_oauth")
    return r.json()["url"]


def _state(url: str) -> str:
    return parse_qs(urlparse(url).query)["state"][0]


def _sim_callback(client, email="sam@uni.edu", name="Sam Lee", sub="sim-1"):
    state = _state(_sso_start(client))
    return client.post(f"{API}/sso/simulated/callback", params={"code": f"{email}|{name}|{sub}", "state": state})


# ---------------------------------------------------------------- sign in with Google / Apple


def test_providers_list_offers_unconfigured_real_providers_honestly(client):
    providers = {p["key"]: p["status"] for p in client.get(f"{API}/sso/providers").json()}
    assert providers == {"google": "not_configured", "apple": "not_configured", "simulated": "configured"}
    assert client.get(f"{API}/sso/google/start").json()["code"] == "SSO_NOT_CONFIGURED"


@pytest.mark.parametrize(("demo", "env", "allowed"), [
    (True, "development", True), (True, "test", True),
    (False, "development", False), (False, "test", False), (True, "production", False), (True, "staging", False),
])
def test_simulated_sign_in_needs_demo_mode_and_a_development_or_test_env(
    client, db, institution, monkeypatch, demo, env, allowed
):
    _signup(client, db, institution)  # amara@uni.edu: only her address is needed to sign in as her
    state = _state(_sso_start(client))
    monkeypatch.setattr(get_settings(), "demo_mode", demo)
    monkeypatch.setattr(get_settings(), "env", env)

    assert ("simulated" in {p["key"] for p in client.get(f"{API}/sso/providers").json()}) is allowed
    # The callback first, with a state that is still valid: a new start would replace the cookie it belongs to.
    r = client.post(f"{API}/sso/simulated/callback", params={"code": "amara@uni.edu|Amara|1", "state": state})
    start = client.get(f"{API}/sso/simulated/start")
    if allowed:
        assert r.json()["status"] == "authenticated" and start.status_code == 200
    else:
        assert (r.status_code, r.json()["code"]) == (start.status_code, start.json()["code"]) == (501, "SSO_NOT_CONFIGURED")
        assert "access_token" not in r.json() and db.scalar(select(SsoIdentity)) is None


def test_new_identity_signs_up_with_a_registration_key(client, db, institution):
    r = _sim_callback(client).json()
    assert r["status"] == "signup_required" and r["email"] == "sam@uni.edu" and r["full_name"] == "Sam Lee"

    body = {"signup_token": r["signup_token"], "account_type": "student", "full_name": "Sam Lee"}
    assert client.post(f"{API}/signup/sso", json={**body, "registration_key": "STU-WRONG"}).json()["code"] == \
        "SIGNUP_REJECTED"
    done = client.post(f"{API}/signup/sso", json={**body, "registration_key": _key(db, institution)})
    assert done.status_code == 201 and done.json()["status"] == "authenticated"
    me = client.get(f"{API}/me", headers=_bearer(done.json()["access_token"])).json()
    assert me["email_verified"] is True and me["roles"] == ["student"]
    assert db.scalar(select(User)).password_hash is None  # signs in with the provider only

    # Next time the same identity signs straight in; the signup token can't be replayed.
    assert _sim_callback(client).json()["status"] == "authenticated"
    assert client.post(f"{API}/signup/sso", json={**body, "registration_key": _key(db, institution)}).json()[
        "code"] == "ACCOUNT_EXISTS"


def test_identity_links_to_existing_account_by_verified_email(client, db, institution):
    _signup(client, db, institution)  # amara@uni.edu with a password
    r = _sim_callback(client, email="Amara@uni.edu", sub="g-123").json()
    assert r["status"] == "authenticated"
    assert db.scalar(select(SsoIdentity)).subject == "g-123"
    ids = client.get(f"{API}/sso/identities", headers=_bearer(r["access_token"])).json()
    assert [i["provider"] for i in ids] == ["simulated"]
    # She still has a password, so unlinking is allowed.
    assert client.delete(f"{API}/sso/identities/{ids[0]['id']}", headers=_bearer(r["access_token"])).status_code == 204


def test_two_step_verification_still_applies_to_sso(client, db, institution):
    _signup(client, db, institution)
    access = _login(client).json()["access_token"]
    secret = client.post(f"{API}/mfa/totp/start", headers=_bearer(access)).json()["secret"]
    client.post(f"{API}/mfa/totp/confirm", headers=_bearer(access), json={"code": pyotp.TOTP(secret).now()})

    r = _sim_callback(client, email="amara@uni.edu").json()
    assert r["status"] == "mfa_required" and r.get("access_token") is None
    code = pyotp.TOTP(secret).at(time.time() + 30)
    ok = client.post(f"{API}/mfa/verify", json={"mfa_token": r["mfa_token"], "method": "totp", "code": code})
    assert ok.status_code == 200
    sessions = client.get(f"{API}/sessions", headers=_bearer(ok.json()["access_token"])).json()
    assert any(s["auth_method"] == "sso:simulated" and s["mfa_verified"] for s in sessions)


def test_state_must_come_from_this_browser(client):
    state = _state(_sso_start(client))
    client.cookies.clear()  # e.g. an attacker's state used in the victim's browser
    r = client.post(f"{API}/sso/simulated/callback", params={"code": "x@uni.edu|X|1", "state": state})
    assert r.json()["code"] == "OAUTH_STATE_INVALID"


@pytest.fixture
def google(monkeypatch):
    """Google configured, with its token endpoint and published keys replaced by local fakes."""
    s = get_settings()
    monkeypatch.setattr(s, "google_client_id", "cid.apps.googleusercontent.com")
    monkeypatch.setattr(s, "google_client_secret", SecretStr("shh"))
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    issued: dict = {}

    def post_token(url, data):
        assert url == security.Google.TOKEN_URL and data["code"] == "auth-code"
        return {"id_token": jwt.encode(issued["claims"], key, algorithm="RS256")}

    monkeypatch.setattr(security, "_post_token", post_token)
    monkeypatch.setattr(security, "_signing_key", lambda url, token: key.public_key())
    return issued


def _google_claims(sent_nonce: str, **over) -> dict:
    now = int(time.time())
    return {"iss": "https://accounts.google.com", "aud": "cid.apps.googleusercontent.com", "sub": "1077",
            "email": "gina@uni.edu", "email_verified": True, "name": "Gina", "iat": now, "exp": now + 300,
            "nonce": sent_nonce, **over}


def test_google_id_token_is_verified(client, google):
    url = _sso_start(client, "google")
    q = parse_qs(urlparse(url).query)
    assert url.startswith(security.Google.AUTH_URL) and q["redirect_uri"] == ["http://localhost:3000/sso/callback/google"]
    nonce, state = q["nonce"][0], q["state"][0]

    google["claims"] = _google_claims(nonce)
    r = client.post(f"{API}/sso/google/callback", params={"code": "auth-code", "state": state}).json()
    assert r["status"] == "signup_required" and r["email"] == "gina@uni.edu"

    bad_variants = [
        {"nonce": "not-the-nonce-we-sent"},
        {"aud": "someone-else.apps.googleusercontent.com"},
        {"iss": "https://evil.example"},
        {"exp": int(time.time()) - 600},
        {"email_verified": False},  # verifies fine, but can't be used to sign up
    ]
    for over in bad_variants:
        q = parse_qs(urlparse(_sso_start(client, "google")).query)
        google["claims"] = _google_claims(q["nonce"][0], **over)
        r = client.post(f"{API}/sso/google/callback", params={"code": "auth-code", "state": q["state"][0]})
        assert r.json()["code"] in ("SSO_FAILED", "SSO_EMAIL_UNVERIFIED"), (over, r.json())
        assert r.status_code == 400


# ---------------------------------------------------------------- account recovery by administrators


def _admin_access(client, db, institution, email="ada@uni.edu", role="admin") -> str:
    _signup(client, db, institution, email=email, role=role)
    r = _login(client, email=email).json()
    if r["status"] == "authenticated":  # administrators sign in without a second factor
        return r["access_token"]
    secret = client.post(f"{API}/mfa/enrollment/start", json={"mfa_token": r["mfa_token"]}).json()["secret"]
    done = client.post(f"{API}/mfa/enrollment/confirm",
                       json={"mfa_token": r["mfa_token"], "code": pyotp.TOTP(secret).now()})
    return done.json()["access_token"]


def test_only_administrators_can_recover_accounts(client, db, institution):
    _signup(client, db, institution)
    student = _login(client).json()["access_token"]
    assert client.get(f"{API}/admin/accounts", params={"email": "amara@uni.edu"},
                      headers=_bearer(student)).status_code == 403


def test_admin_unlocks_a_locked_account(client, db, institution, monkeypatch):
    monkeypatch.setattr(get_settings(), "login_max_delay_seconds", 0)
    admin = _admin_access(client, db, institution)
    _signup(client, db, institution)
    for _ in range(12):
        _login(client, password="Wrong-Password-1")
    assert _login(client).json()["code"] == "ACCOUNT_TEMPORARILY_LOCKED"

    status = client.get(f"{API}/admin/accounts", params={"email": "amara@uni.edu"}, headers=_bearer(admin)).json()
    assert status["locked"] is True and status["roles"] == ["student"]
    r = client.post(f"{API}/admin/accounts/{status['user_id']}/unlock", headers=_bearer(admin),
                    json={"reason": "Verified by phone call"})
    assert r.status_code == 200
    assert _login(client).status_code == 200


def test_admin_resets_lost_authenticator_and_signs_user_out(client, db, institution):
    admin = _admin_access(client, db, institution)
    _signup(client, db, institution)
    access = _login(client).json()["access_token"]
    secret = client.post(f"{API}/mfa/totp/start", headers=_bearer(access)).json()["secret"]
    client.post(f"{API}/mfa/totp/confirm", headers=_bearer(access), json={"code": pyotp.TOTP(secret).now()})

    uid = client.get(f"{API}/admin/accounts", params={"email": "amara@uni.edu"}, headers=_bearer(admin)).json()["user_id"]
    assert client.post(f"{API}/admin/accounts/{uid}/mfa-reset", headers=_bearer(admin),
                       json={"reason": "x"}).status_code == 422  # a real reason is required
    r = client.post(f"{API}/admin/accounts/{uid}/mfa-reset", headers=_bearer(admin),
                    json={"reason": "Lost phone, identity checked in person"})
    assert r.status_code == 200
    assert client.get(f"{API}/me", headers=_bearer(access)).status_code == 401
    assert _login(client).json()["status"] == "authenticated"  # no second factor any more


def test_admins_cannot_act_on_themselves_or_superadmins(client, db, institution):
    admin = _admin_access(client, db, institution)
    _admin_access(client, db, institution, email="root@uni.edu", role="superadmin")
    me = client.get(f"{API}/me", headers=_bearer(admin)).json()["id"]
    root = client.get(f"{API}/admin/accounts", params={"email": "root@uni.edu"}, headers=_bearer(admin)).json()
    reason = {"reason": "Testing the rules"}
    assert client.post(f"{API}/admin/accounts/{me}/sign-out", headers=_bearer(admin), json=reason).json()["code"] \
        == "SELF_ACTION_DENIED"
    assert client.post(f"{API}/admin/accounts/{root['user_id']}/sign-out", headers=_bearer(admin),
                       json=reason).json()["code"] == "ESCALATION_DENIED"


def test_unconfirmed_account_claimed_by_real_owner_loses_squatters_password(client, db, institution):
    _signup(client, db, institution, verify=False)  # someone registered amara@uni.edu but never confirmed it
    r = _sim_callback(client, email="amara@uni.edu").json()
    assert r["status"] == "authenticated"
    assert db.scalar(select(User)).password_hash is None
    assert _login(client).json()["code"] == "INVALID_CREDENTIALS"
