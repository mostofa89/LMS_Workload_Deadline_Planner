"""Calendar sync with a simulated and a pretend Google calendar (feature 24)."""

from __future__ import annotations

import uuid
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from pydantic import SecretStr

from app.config import get_settings
from app.controllers import calendar_providers as providers
from app.controllers.security import decode_jwt_token, decrypt
from app.models import CalendarConnection
from tests.features.conftest import API, make_assessment


def test_simulated_calendar_sync(client, world, db):
    make_assessment(db, world.s1, title="Synced")
    h = world.h(world.student)
    providers_ = client.get(f"{API}/calendar-providers", headers=h).json()
    assert {p["id"]: p["mode"] for p in providers_} == {"google": "simulated", "microsoft": "simulated"}
    assert client.post(f"{API}/calendar-connections/google/start", headers=h).status_code == 501
    conn = client.post(
        f"{API}/calendar-connections", headers=h, json={"provider": "google", "authorization_code": "simulated-consent"}
    )
    assert conn.status_code == 201 and conn.json()["simulated"] is True
    first = client.post(f"{API}/calendar-connections/{conn.json()['id']}/sync", headers=h).json()
    assert first["created"] == 1
    second = client.post(f"{API}/calendar-connections/{conn.json()['id']}/sync", headers=h).json()
    assert second["created"] == 0 and second["updated"] == 0
    assert (
        client.post(f"{API}/calendar-connections/{conn.json()['id']}/revoke", headers=h).json()["status"] == "revoked"
    )
    assert (
        client.post(
            f"{API}/calendar-connections/{conn.json()['id']}/sync", headers=world.h(world.students[1])
        ).status_code
        == 404
    )


@pytest.fixture
def google(monkeypatch):
    """Google keys are set, and a pretend Google answers. Returns the calls it received."""
    calls = []

    def answer(request: httpx.Request) -> httpx.Response:
        calls.append(f"{request.method} {request.url.path}")
        if request.url.path == "/token":
            return httpx.Response(
                200, json={"refresh_token": "r1", "access_token": "a1", "scope": providers.GOOGLE_CALENDAR_SCOPE}
            )
        return httpx.Response(200, json={"id": f"g-{len(calls)}"})

    monkeypatch.setattr(providers, "oauth_transport", httpx.MockTransport(answer))
    monkeypatch.setattr(get_settings(), "google_client_id", "id")
    monkeypatch.setattr(get_settings(), "google_client_secret", SecretStr("secret"))
    return calls


def test_google_calendar_needs_the_browser_that_started(client, world, db, google):
    make_assessment(db, world.s1, title="Synced")
    h, path = world.h(world.student), f"{API}/calendar-connections"
    url = client.post(f"{path}/google/start", headers=h).json()["url"]
    state = parse_qs(urlsplit(url).query)["state"][0]
    body = {"provider": "google", "authorization_code": "code", "state": state}
    binder = client.cookies["lms_oauth_cal"]
    someone_else = client.post(path, headers=world.h(world.students[1]), json=body)
    client.cookies.clear()
    without_cookie = client.post(path, headers=h, json=body)
    assert [r.json()["code"] for r in (someone_else, without_cookie)] == ["OAUTH_STATE_INVALID"] * 2
    assert google == []

    client.cookies.set("lms_oauth_cal", binder)
    row = client.post(path, headers=h, json=body).json()
    assert (row["status"], row["simulated"]) == ("active", False)
    stored = db.get(CalendarConnection, uuid.UUID(row["id"])).refresh_token_encrypted
    assert stored and "r1" != stored and decrypt(stored) == "r1"
    assert client.post(f"{path}/{row['id']}/sync", headers=h).json()["created"] == 1
    assert [c for c in google if c.endswith("/events")]


def test_a_calendar_state_does_not_sign_anyone_in(client, world, google):
    url = client.post(f"{API}/calendar-connections/google/start", headers=world.h(world.student)).json()["url"]
    state = parse_qs(urlsplit(url).query)["state"][0]
    assert decode_jwt_token(state, "oauth_state") is None
