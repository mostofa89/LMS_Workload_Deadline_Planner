"""Sign in / sign up with Google and Apple, and live Google Calendar sync.

The providers are replaced by a stand-in HTTP transport and a locally generated signing key, so these
tests exercise every step this app controls (state and browser binding, token exchange, ID-token
checks, account linking, sign-up with a key, calendar calls) without any network access.
"""

from __future__ import annotations

import json
import time
from urllib.parse import parse_qs, urlparse

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from sqlalchemy import select

from app.config import get_settings
from app.controllers.providers import calendar as calendar_provider
from app.controllers.providers import sso
from app.models.models import CalendarConnection, CalendarSyncRecord, SsoIdentity, User
from app.security import decrypt
from tests.factories import reschedule
from tests.test_platform import make_assessment
from tests.test_signup import student_key

API = "/api/v1"
RSA_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
EC_KEY = ec.generate_private_key(ec.SECP256R1())
EC_PEM = EC_KEY.private_bytes(
    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
).decode()


class FakeProviders:
    """Stands in for Google's and Apple's HTTP endpoints and records every call."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict]] = []
        self.id_claims: dict = {}
        self.token_status = 200
        self.token_extra: dict = {}
        self.refresh_status = 200
        self.api_status: dict[tuple[str, str], int] = {}  # (method, path suffix) -> forced status
        self.events = 0

    def id_token(self, **claims) -> str:  # type: ignore[no-untyped-def]
        now = int(time.time())
        return jwt.encode({"iat": now, "exp": now + 300, **claims}, RSA_KEY, algorithm="RS256")

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url, body = str(request.url), request.content.decode()
        form = (
            {k: v[0] for k, v in parse_qs(body).items()}
            if "json" not in request.headers.get("content-type", "")
            else {}
        )
        payload = json.loads(body) if body and not form else {}
        self.calls.append((request.method, url, form or payload))
        if url in (sso.GOOGLE_TOKEN_URL, sso.APPLE_TOKEN_URL):
            if form.get("grant_type") == "refresh_token":
                if self.refresh_status != 200:
                    return httpx.Response(self.refresh_status, json={"error": "invalid_grant"})
                return httpx.Response(200, json={"access_token": "ya29.access", "expires_in": 3600})
            if self.token_status != 200:
                return httpx.Response(self.token_status, json={"error": "invalid_grant"})
            return httpx.Response(200, json={"id_token": self.id_token(**self.id_claims), **self.token_extra})
        if url == sso.GOOGLE_REVOKE_URL:
            return httpx.Response(200, json={})
        path = url.removeprefix(calendar_provider.GOOGLE_CALENDAR_API)
        for (method, suffix), status in self.api_status.items():
            if request.method == method and path.endswith(suffix):
                return httpx.Response(status, json={"error": {"message": "forced"}})
        assert request.headers["authorization"] == "Bearer ya29.access"
        if request.method == "POST" and path == "/calendars":
            return httpx.Response(200, json={"id": "wh-cal@group.calendar.google.com"})
        if request.method == "GET" and path.startswith("/calendars/"):
            return httpx.Response(200, json={"id": "wh-cal@group.calendar.google.com"})
        if request.method == "POST" and path.endswith("/events"):
            self.events += 1
            return httpx.Response(200, json={"id": f"evt{self.events}"})
        if request.method == "PUT":
            return httpx.Response(200, json={"id": path.rsplit("/", 1)[-1]})
        if request.method == "DELETE":
            return httpx.Response(204)
        return httpx.Response(404, json={})

    def api(self, method: str) -> list[tuple[str, str, dict]]:
        return [c for c in self.calls if c[0] == method and c[1].startswith(calendar_provider.GOOGLE_CALENDAR_API)]


@pytest.fixture()
def fake(monkeypatch):  # type: ignore[no-untyped-def]
    f = FakeProviders()
    monkeypatch.setattr(sso, "oauth_transport", httpx.MockTransport(f))
    monkeypatch.setattr(sso, "_signing_key", lambda token, url: RSA_KEY.public_key())
    return f


@pytest.fixture()
def google(monkeypatch, fake):  # type: ignore[no-untyped-def]
    from pydantic import SecretStr

    s = get_settings()
    monkeypatch.setattr(s, "google_client_id", "client-123.apps.googleusercontent.com")
    monkeypatch.setattr(s, "google_client_secret", SecretStr("g-secret"))
    return fake


@pytest.fixture()
def apple(monkeypatch, fake):  # type: ignore[no-untyped-def]
    from pydantic import SecretStr

    s = get_settings()
    monkeypatch.setattr(s, "apple_team_id", "TEAM123456")
    monkeypatch.setattr(s, "apple_client_id", "edu.example.workloadhub.web")
    monkeypatch.setattr(s, "apple_key_id", "KEY1234567")
    monkeypatch.setattr(s, "apple_private_key", SecretStr(EC_PEM.replace("\n", "\\n")))  # as it sits in a .env file
    return fake


def start(client, provider="google"):  # type: ignore[no-untyped-def]
    r = client.get(f"{API}/auth/sso/{provider}/start")
    assert r.status_code == 200, r.text
    q = {k: v[0] for k, v in parse_qs(urlparse(r.json()["url"]).query).items()}
    return r.json()["url"], q


def finish(client, q, provider="google", code="auth-code"):  # type: ignore[no-untyped-def]
    return client.post(f"{API}/auth/sso/{provider}/callback", params={"code": code, "state": q["state"]})


def g_claims(q, email, **kw):  # type: ignore[no-untyped-def]
    return {
        "iss": "https://accounts.google.com",
        "aud": "client-123.apps.googleusercontent.com",
        "sub": "google-sub-1",
        "email": email,
        "email_verified": True,
        "name": "Gina Google",
        "nonce": q["nonce"],
        **kw,
    }


# ---------------------------------------------------------------- Google sign-in


def test_google_is_not_configured_without_credentials(client):
    assert client.get(f"{API}/auth/sso/google/start").status_code == 501
    assert client.get(f"{API}/auth/sso/apple/start").status_code == 501
    assert client.get(f"{API}/auth/sso/nope/start").status_code == 404


def test_google_start_sends_the_browser_to_google_with_state_and_nonce(client, google):
    url, q = start(client)
    assert url.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    assert q["client_id"] == "client-123.apps.googleusercontent.com" and q["response_type"] == "code"
    assert q["redirect_uri"].endswith("/sso/callback/google") and q["scope"] == "openid email profile"
    assert len(q["state"]) > 40 and len(q["nonce"]) >= 16
    status = {p["key"]: p["status"] for p in client.get(f"{API}/auth/sso/providers").json()}
    assert status["google"] == "configured" and status["apple"] == "not_configured"


def test_google_sign_in_links_an_existing_account_by_verified_email(client, world, db, google):
    _, q = start(client)
    google.id_claims = g_claims(q, world.student.email)
    r = finish(client, q)
    assert r.status_code == 200 and r.json()["status"] == "authenticated", r.text
    method, url, form = google.calls[0]
    assert (method, url) == ("POST", sso.GOOGLE_TOKEN_URL)
    assert form["code"] == "auth-code" and form["client_secret"] == "g-secret"
    assert form["redirect_uri"] == q["redirect_uri"] and form["grant_type"] == "authorization_code"
    ident = db.scalar(select(SsoIdentity).where(SsoIdentity.subject == "google-sub-1"))
    assert ident is not None and ident.user_id == world.student.id and ident.provider == "google"
    me = client.get(f"{API}/app/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"})
    assert me.status_code == 200 and me.json()["user"]["role"] == "student"


def test_callback_needs_the_state_from_this_browser(client, world, google):
    _, q = start(client)
    google.id_claims = g_claims(q, world.student.email)
    # no state at all, a made-up state, and a real state replayed in a browser without the cookie
    assert client.post(f"{API}/auth/sso/google/callback", params={"code": "c"}).status_code == 400
    bad = client.post(f"{API}/auth/sso/google/callback", params={"code": "c", "state": "abc.def.ghi"})
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "OAUTH_STATE_INVALID"
    client.cookies.clear()
    stolen = finish(client, q)
    assert stolen.status_code == 400 and stolen.json()["error"]["code"] == "OAUTH_STATE_INVALID"
    assert google.calls == []  # the code was never sent to Google


@pytest.mark.parametrize(
    "tamper",
    [
        {"nonce": "someone-elses-nonce"},
        {"aud": "another-app.apps.googleusercontent.com"},
        {"iss": "https://evil.example"},
        {"exp": int(time.time()) - 3600},
        {"email": ""},
    ],
)
def test_id_tokens_that_fail_a_check_are_refused(client, world, google, tamper):  # type: ignore[no-untyped-def]
    _, q = start(client)
    google.id_claims = {**g_claims(q, world.student.email), **tamper}
    r = finish(client, q)
    assert r.status_code == 400 and r.json()["error"]["code"] == "SSO_FAILED"


def test_a_token_signed_by_someone_else_is_refused(client, world, google, monkeypatch):
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    monkeypatch.setattr(sso, "_signing_key", lambda token, url: other.public_key())
    _, q = start(client)
    google.id_claims = g_claims(q, world.student.email)
    assert finish(client, q).json()["error"]["code"] == "SSO_FAILED"


def test_google_refusing_the_code_is_a_clean_error(client, world, google):
    _, q = start(client)
    google.token_status = 400
    r = finish(client, q)
    assert r.status_code == 400 and r.json()["error"]["code"] == "SSO_FAILED"


def test_unverified_provider_email_never_links_or_signs_up(client, world, google):
    _, q = start(client)
    google.id_claims = g_claims(q, world.student.email, email_verified=False)
    assert finish(client, q).status_code == 403


# ---------------------------------------------------------------- sign up with Google


def test_sign_up_with_google_still_needs_the_signup_key(client, world, db, google):
    _, q = start(client)
    google.id_claims = g_claims(q, "new.student@tu.edu", sub="google-sub-new")
    r = finish(client, q)
    assert r.status_code == 200 and r.json()["status"] == "signup_required", r.text
    assert r.json()["email"] == "new.student@tu.edu" and r.json()["full_name"] == "Gina Google"
    assert r.json()["access_token"] is None
    token = r.json()["signup_token"]
    form = {"signup_token": token, "account_type": "student", "full_name": "New Student", "role_key": "student"}
    form["institution_id"] = str(world.inst.id)

    no_key = client.post(f"{API}/auth/signup/sso", json=form)
    assert no_key.status_code == 422 and no_key.json()["error"]["code"] == "KEY_REQUIRED"
    wrong = client.post(f"{API}/auth/signup/sso", json={**form, "registration_key": "STUD-AAAA-BBBB"})
    assert (
        wrong.status_code in (400, 403, 422)
        and db.scalar(select(User).where(User.email == "new.student@tu.edu")) is None
    )

    done = client.post(f"{API}/auth/signup/sso", json={**form, "registration_key": student_key(client, world)})
    assert done.status_code == 201 and done.json()["status"] == "authenticated", done.text
    user = db.scalar(select(User).where(User.email == "new.student@tu.edu"))
    assert user is not None and user.password_hash is None and user.email_verified_at is not None
    assert user.full_name == "New Student"  # the name typed in the form, not the provider's
    assert db.scalar(select(SsoIdentity).where(SsoIdentity.user_id == user.id)).subject == "google-sub-new"
    me = client.get(f"{API}/app/me", headers={"Authorization": f"Bearer {done.json()['access_token']}"})
    assert me.status_code == 200 and me.json()["user"]["role"] == "student"

    # The same token can't make a second account, and next time Google just signs them in.
    again = client.post(f"{API}/auth/signup/sso", json={**form, "registration_key": student_key(client, world)})
    assert again.status_code == 422 and again.json()["error"]["code"] == "ACCOUNT_EXISTS"
    _, q2 = start(client)
    google.id_claims = g_claims(q2, "new.student@tu.edu", sub="google-sub-new")
    assert finish(client, q2).json()["status"] == "authenticated"


def test_signup_token_cannot_be_forged_or_swapped_for_another_email(client, world, google):
    form = {"account_type": "student", "full_name": "Mallory", "role_key": "student"}
    form |= {"institution_id": str(world.inst.id), "registration_key": student_key(client, world)}
    forged = jwt.encode({"typ": "sso_signup", "email": "boss@tu.edu", "sid": "x", "prv": "google"}, "k" * 40, "HS256")
    r = client.post(f"{API}/auth/signup/sso", json={**form, "signup_token": forged})
    assert r.status_code == 400 and r.json()["error"]["code"] == "SSO_SIGNUP_EXPIRED"
    # An access token (signed by us, wrong purpose) isn't a signup token either.
    access = world.h(world.student)["Authorization"].split()[1]
    r = client.post(f"{API}/auth/signup/sso", json={**form, "signup_token": access})
    assert r.status_code == 400


# ---------------------------------------------------------------- Apple


def test_apple_client_secret_is_a_short_lived_es256_jwt(apple):
    secret = sso.AppleOidcProvider().client_secret()
    assert jwt.get_unverified_header(secret) == {"alg": "ES256", "kid": "KEY1234567", "typ": "JWT"}
    claims = jwt.decode(secret, EC_KEY.public_key(), algorithms=["ES256"], audience="https://appleid.apple.com")
    assert claims["iss"] == "TEAM123456" and claims["sub"] == "edu.example.workloadhub.web"
    assert 0 < claims["exp"] - claims["iat"] <= 600


def test_apple_sign_in_round_trip(client, world, db, apple):
    url, q = start(client, "apple")
    assert url.startswith("https://appleid.apple.com/auth/authorize?")
    assert q["response_mode"] == "form_post" and q["scope"] == "name email"
    assert q["redirect_uri"].endswith("/api/v1/auth/sso/apple/return")

    # Apple posts back from its own origin; the relay hands the values to the web app's callback page.
    relay = client.post(
        f"{API}/auth/sso/apple/return",
        data={
            "code": "apple-code",
            "state": q["state"],
            "user": json.dumps({"name": {"firstName": "Ann", "lastName": "Lee"}}),
        },
        headers={"Origin": "https://appleid.apple.com"},
        follow_redirects=False,
    )
    assert relay.status_code == 303
    loc = urlparse(relay.headers["location"])
    back = {k: v[0] for k, v in parse_qs(loc.query).items()}
    assert loc.path == "/sso/callback/apple" and back == {"code": "apple-code", "state": q["state"], "name": "Ann Lee"}

    apple.id_claims = {
        "iss": "https://appleid.apple.com",
        "aud": "edu.example.workloadhub.web",
        "sub": "001234.apple",
        "email": world.student.email,
        "email_verified": "true",  # Apple sends a string
        "nonce": q["nonce"],
    }
    r = finish(client, q, "apple", back["code"])
    assert r.status_code == 200 and r.json()["status"] == "authenticated", r.text
    form = apple.calls[0][2]
    assert apple.calls[0][1] == sso.APPLE_TOKEN_URL and form["client_id"] == "edu.example.workloadhub.web"
    jwt.decode(form["client_secret"], EC_KEY.public_key(), algorithms=["ES256"], audience="https://appleid.apple.com")
    assert db.scalar(select(SsoIdentity).where(SsoIdentity.provider == "apple")).user_id == world.student.id


def test_apple_cancel_is_relayed_as_an_error_and_other_posts_still_need_an_allowed_origin(client, apple):
    r = client.post(
        f"{API}/auth/sso/apple/return",
        data={"error": "user_cancelled_authorize"},
        headers={"Origin": "https://appleid.apple.com"},
        follow_redirects=False,
    )
    assert r.status_code == 303 and "error=user_cancelled_authorize" in r.headers["location"]
    assert "code=" not in r.headers["location"]
    blocked = client.post(
        f"{API}/auth/sso/apple/callback", params={"code": "c"}, headers={"Origin": "https://appleid.apple.com"}
    )
    assert blocked.status_code == 403 and blocked.json()["error"]["code"] == "ORIGIN_REJECTED"


# ---------------------------------------------------------------- Google Calendar (live)


def cal_connect(client, world, google, user=None):  # type: ignore[no-untyped-def]
    h = world.h(user or world.student)
    r = client.post(f"{API}/calendar-connections/google/start", headers=h)
    assert r.status_code == 200, r.text
    q = {k: v[0] for k, v in parse_qs(urlparse(r.json()["url"]).query).items()}
    google.token_extra = {"refresh_token": "1//refresh-secret", "scope": calendar_provider.GOOGLE_CALENDAR_SCOPE}
    body = {"provider": "google", "authorization_code": "cal-code", "state": q["state"]}
    return q, client.post(f"{API}/calendar-connections", headers=h, json=body)


def test_calendar_providers_say_live_only_when_google_is_configured(client, world, monkeypatch, fake):
    h = world.h(world.student)
    modes = {p["id"]: p["mode"] for p in client.get(f"{API}/calendar-providers", headers=h).json()}
    assert modes == {"google": "simulated", "microsoft": "simulated"}
    assert client.post(f"{API}/calendar-connections/google/start", headers=h).status_code == 501
    assert client.get(f"{API}/calendar-providers").status_code == 401


def test_live_google_calendar_connect_and_sync(client, world, db, google):
    a = make_assessment(db, world.s1)
    h = world.h(world.student)
    q, r = cal_connect(client, world, google)
    assert (
        q["scope"] == calendar_provider.GOOGLE_CALENDAR_SCOPE
        and q["access_type"] == "offline"
        and q["prompt"] == "consent"
    )
    assert q["redirect_uri"].endswith("/settings/calendar-callback")
    assert r.status_code == 201 and r.json()["simulated"] is False and r.json()["status"] == "active", r.text
    assert "refresh" not in r.text  # tokens never go back to the browser
    conn = db.get(CalendarConnection, r.json()["id"])
    assert conn.external_calendar_id == "wh-cal@group.calendar.google.com" and conn.access_token_encrypted is None
    assert "1//refresh-secret" not in conn.refresh_token_encrypted  # encrypted at rest
    assert decrypt(conn.refresh_token_encrypted) == "1//refresh-secret"
    assert [c[2]["summary"] for c in google.api("POST") if c[1].endswith("/calendars")] == ["WorkloadHub deadlines"]
    modes = {p["id"]: p["mode"] for p in client.get(f"{API}/calendar-providers", headers=h).json()}
    assert modes["google"] == "live"

    r1 = client.post(f"{API}/calendar-connections/{conn.id}/sync", headers=h).json()
    assert r1 == {"simulated": False, "created": 1, "updated": 0, "canceled": 0}
    created = [c for c in google.api("POST") if c[1].endswith("/events")]
    assert len(created) == 1 and "wh-cal%40group.calendar.google.com" in created[0][1]
    assert created[0][2]["summary"].endswith(f"{a.title} due") and created[0][2]["end"]["dateTime"]
    assert client.post(f"{API}/calendar-connections/{conn.id}/sync", headers=h).json()["created"] == 0
    assert len([c for c in google.api("POST") if c[1].endswith("/events")]) == 1  # nothing sent twice

    # A changed deadline updates the same Google event; a canceled one is deleted.
    reschedule(client, world, a, days=1)
    assert client.post(f"{API}/calendar-connections/{conn.id}/sync", headers=h).json()["updated"] == 1
    assert [c[1].rsplit("/", 1)[-1] for c in google.api("PUT")] == ["evt1"]
    client.post(f"{API}/assessments/{a.id}/cancel", headers=world.h(world.instructor), json={"reason": "Course change"})
    assert client.post(f"{API}/calendar-connections/{conn.id}/sync", headers=h).json()["canceled"] == 1
    assert [c[1].rsplit("/", 1)[-1] for c in google.api("DELETE")] == ["evt1"]


def test_an_event_deleted_in_google_is_put_back_on_the_next_change(client, world, db, google):
    a = make_assessment(db, world.s1)
    h = world.h(world.student)
    _, r = cal_connect(client, world, google)
    cid = r.json()["id"]
    client.post(f"{API}/calendar-connections/{cid}/sync", headers=h)
    reschedule(client, world, a, days=2)
    google.api_status[("PUT", "/events/evt1")] = 404
    out = client.post(f"{API}/calendar-connections/{cid}/sync", headers=h).json()
    assert out["updated"] == 1 and "error" not in out
    rec = db.scalar(select(CalendarSyncRecord).where(CalendarSyncRecord.connection_id == cid))
    assert rec.external_event_id == "evt2"


def test_removed_google_access_marks_the_connection_for_reconnect(client, world, db, google):
    make_assessment(db, world.s1)
    h = world.h(world.student)
    _, r = cal_connect(client, world, google)
    cid = r.json()["id"]
    google.refresh_status = 400  # invalid_grant: the user removed the app in their Google account
    out = client.post(f"{API}/calendar-connections/{cid}/sync", headers=h)
    assert out.status_code == 200 and "Reconnect" in out.json()["error"] and out.json()["created"] == 0
    row = client.get(f"{API}/calendar-connections", headers=h).json()[0]
    assert row["status"] == "error" and "Reconnect" in row["last_error"]
    # Reconnecting repairs it and reuses the same calendar.
    google.refresh_status = 200
    _, again = cal_connect(client, world, google)
    assert again.status_code == 201 and again.json()["id"] == cid and again.json()["status"] == "active"
    assert again.json()["last_error"] is None
    assert len([c for c in google.api("POST") if c[1].endswith("/calendars")]) == 1


def test_a_google_outage_keeps_the_connection_and_reports_the_error(client, world, db, google):
    make_assessment(db, world.s1)
    h = world.h(world.student)
    _, r = cal_connect(client, world, google)
    cid = r.json()["id"]
    google.api_status[("POST", "/events")] = 503
    out = client.post(f"{API}/calendar-connections/{cid}/sync", headers=h).json()
    assert "unavailable" in out["error"] and out["created"] == 0
    assert client.get(f"{API}/calendar-connections", headers=h).json()[0]["status"] == "active"
    google.api_status.clear()
    assert client.post(f"{API}/calendar-connections/{cid}/sync", headers=h).json() == {
        "simulated": False,
        "created": 1,
        "updated": 0,
        "canceled": 0,
    }


def test_live_connect_is_refused_without_valid_state_scope_or_offline_access(client, world, google):
    h = world.h(world.student)
    body = {"provider": "google", "authorization_code": "cal-code"}
    assert client.post(f"{API}/calendar-connections", headers=h, json=body).status_code == 400
    # State started by one user can't be finished by another.
    r = client.post(f"{API}/calendar-connections/google/start", headers=h)
    state = parse_qs(urlparse(r.json()["url"]).query)["state"][0]
    other = client.post(
        f"{API}/calendar-connections", headers=world.h(world.other_student), json={**body, "state": state}
    )
    assert other.status_code == 400 and other.json()["error"]["code"] == "OAUTH_STATE_INVALID"
    # Google answered, but without calendar scope / without a refresh token.
    google.token_extra = {"refresh_token": "r", "scope": "openid email"}
    r = client.post(f"{API}/calendar-connections", headers=h, json={**body, "state": state})
    assert r.status_code == 400 and r.json()["error"]["code"] == "CALENDAR_CONNECT_FAILED"
    r2 = client.post(f"{API}/calendar-connections/google/start", headers=h)
    state2 = parse_qs(urlparse(r2.json()["url"]).query)["state"][0]
    google.token_extra = {"scope": calendar_provider.GOOGLE_CALENDAR_SCOPE}
    r = client.post(f"{API}/calendar-connections", headers=h, json={**body, "state": state2})
    assert r.status_code == 400 and "ongoing access" in r.json()["error"]["message"]
    assert client.get(f"{API}/calendar-connections", headers=h).json() == []
    # Calendar sync stays a student feature.
    assert client.post(f"{API}/calendar-connections/google/start", headers=world.h(world.instructor)).status_code == 403


def test_disconnect_revokes_at_google_and_deletes_the_stored_token(client, world, db, google):
    h = world.h(world.student)
    _, r = cal_connect(client, world, google)
    cid = r.json()["id"]
    out = client.post(f"{API}/calendar-connections/{cid}/revoke", headers=h)
    assert out.status_code == 200 and out.json()["status"] == "revoked"
    assert ("POST", sso.GOOGLE_REVOKE_URL, {"token": "1//refresh-secret"}) in google.calls
    conn = db.get(CalendarConnection, cid)
    db.refresh(conn)
    assert conn.refresh_token_encrypted is None
