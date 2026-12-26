"""Passkeys and demo mode (feature 1)."""

from __future__ import annotations

import base64
import hashlib
import json
import os
from datetime import timedelta

import cbor2
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from sqlalchemy import select, update

from app.config import get_settings
from app.controllers.notifications import DEV_OUTBOX
from app.controllers.security import hash_password
from app.database import utcnow
from app.models import AuthSession, Record, WebauthnChallenge
from app.views.helpers import REFRESH_COOKIE
from tests.features.conftest import API


def test_demo_mode_is_off_by_default(client):
    assert client.get(f"{API}/auth/demo-mode").json() == {"enabled": False, "roles": []}
    assert client.post(f"{API}/auth/demo-token", json={"role": "student"}).status_code == 404


PASSWORD = "Correct-horse-battery-42"


class SoftAuthenticator:
    """Produces the same WebAuthn responses a browser + platform authenticator would."""

    ORIGIN, RP_ID = "http://localhost:3000", "localhost"

    def __init__(self) -> None:

        self.key = ec.generate_private_key(ec.SECP256R1())
        self.cred_id = os.urandom(16)
        self.count = 0
        self.user_handle: bytes | None = None

    @staticmethod
    def b64(data: bytes) -> str:

        return base64.urlsafe_b64encode(data).rstrip(b"=").decode()

    def _client_data(self, kind: str, challenge: str) -> bytes:

        return json.dumps({"type": kind, "challenge": challenge, "origin": self.ORIGIN, "crossOrigin": False}).encode()

    def create(self, options: dict) -> dict:

        numbers = self.key.public_key().public_numbers()
        cose = {1: 2, 3: -7, -1: 1, -2: numbers.x.to_bytes(32, "big"), -3: numbers.y.to_bytes(32, "big")}
        self.user_handle = base64.urlsafe_b64decode(options["user"]["id"] + "==")
        auth_data = (
            hashlib.sha256(self.RP_ID.encode()).digest()
            + bytes([0x01 | 0x04 | 0x40])  # user present, user verified, attested credential data
            + self.count.to_bytes(4, "big")
            + bytes(16)  # AAGUID
            + len(self.cred_id).to_bytes(2, "big")
            + self.cred_id
            + cbor2.dumps(cose)
        )
        attestation = cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": auth_data})
        return {
            "id": self.b64(self.cred_id),
            "rawId": self.b64(self.cred_id),
            "type": "public-key",
            "response": {
                "clientDataJSON": self.b64(self._client_data("webauthn.create", options["challenge"])),
                "attestationObject": self.b64(attestation),
                "transports": ["internal", "made-up"],
            },
            "clientExtensionResults": {},
        }

    def get(self, options: dict, tamper: bool = False) -> dict:

        self.count += 1
        client_data = self._client_data("webauthn.get", options["challenge"])
        auth_data = hashlib.sha256(self.RP_ID.encode()).digest() + bytes([0x05]) + self.count.to_bytes(4, "big")
        signature = self.key.sign(auth_data + hashlib.sha256(client_data).digest(), ec.ECDSA(hashes.SHA256()))
        if tamper:
            auth_data = auth_data[:-1] + bytes([auth_data[-1] ^ 1])
        return {
            "id": self.b64(self.cred_id),
            "rawId": self.b64(self.cred_id),
            "type": "public-key",
            "response": {
                "clientDataJSON": self.b64(client_data),
                "authenticatorData": self.b64(auth_data),
                "signature": self.b64(signature),
                "userHandle": self.b64(self.user_handle or b""),
            },
            "clientExtensionResults": {},
        }


@pytest.fixture(autouse=True)
def with_password(world, db):
    world.student.password_hash = hash_password(PASSWORD)
    db.flush()


def _add_passkey(client, world, user, device: SoftAuthenticator):
    h = world.h(user)
    start = client.post(f"{API}/auth/passkeys/register/options", json={"password": PASSWORD}, headers=h)
    assert start.status_code == 200, start.text
    body = start.json()
    assert body["options"]["authenticatorSelection"]["userVerification"] == "required"
    done = client.post(
        f"{API}/auth/passkeys",
        json={"challenge_id": body["challenge_id"], "credential": device.create(body["options"]), "name": "MacBook"},
        headers=h,
    )
    return start, done


def _passkey_login(client, device: SoftAuthenticator, tamper: bool = False):
    options = client.post(f"{API}/auth/passkeys/login/options").json()
    assert "allowCredentials" not in options["options"] or options["options"]["allowCredentials"] == []
    return client.post(
        f"{API}/auth/passkeys/login",
        json={"challenge_id": options["challenge_id"], "credential": device.get(options["options"], tamper)},
    )


def test_passkey_register_then_sign_in(client, world, db):
    device = SoftAuthenticator()
    _, done = _add_passkey(client, world, world.student, device)
    assert done.status_code == 201, done.text
    assert done.json()["name"] == "MacBook" and done.json()["transports"] == ["internal"]
    listed = client.get(f"{API}/auth/passkeys", headers=world.h(world.student)).json()
    assert [k["name"] for k in listed] == ["MacBook"]
    assert any(m["to"] == world.student.email and "MacBook" in m["body"] for m in DEV_OUTBOX)

    r = _passkey_login(client, device)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "authenticated" and REFRESH_COOKIE in r.cookies
    me = client.get(f"{API}/auth/sessions", headers={"Authorization": f"Bearer {r.json()['access_token']}"}).json()
    current = next(s for s in me if s["current"])
    assert current["auth_method"] == "passkey" and current["mfa_verified"] is True
    second = _passkey_login(client, device)  # the sign counter moves forward each time
    assert second.status_code == 200, second.text


def test_passkey_registration_needs_password_and_fresh_challenge(client, world):
    h = world.h(world.student)
    wrong = client.post(f"{API}/auth/passkeys/register/options", json={"password": "nope"}, headers=h)
    assert wrong.status_code == 400 and wrong.json()["code"] == "INVALID_CREDENTIALS"
    device = SoftAuthenticator()
    start, done = _add_passkey(client, world, world.student, device)
    assert done.status_code == 201
    replay = client.post(
        f"{API}/auth/passkeys",
        json={
            "challenge_id": start.json()["challenge_id"],
            "credential": SoftAuthenticator().create(start.json()["options"]),
        },
        headers=h,
    )
    assert replay.status_code == 400 and replay.json()["code"] == "PASSKEY_EXPIRED"
    other = client.post(  # someone else's challenge
        f"{API}/auth/passkeys",
        json={"challenge_id": start.json()["challenge_id"], "credential": device.create(start.json()["options"])},
        headers=world.h(world.instructor),
    )
    assert other.status_code == 400


def test_passkey_sign_in_rejects_tampering_unknown_keys_and_disabled_users(client, world, db):
    device = SoftAuthenticator()
    _add_passkey(client, world, world.student, device)
    bad = _passkey_login(client, device, tamper=True)
    assert bad.status_code == 401 and bad.json()["code"] == "PASSKEY_INVALID"
    unknown = _passkey_login(client, SoftAuthenticator())
    assert unknown.status_code == 401 and unknown.json()["code"] == "PASSKEY_INVALID"
    assert db.scalar(select(Record).where(Record.action == "auth.passkey_failed"))
    world.student.status = "disabled"
    db.flush()
    assert _passkey_login(client, device).status_code == 401


def test_passkeys_are_private_to_their_owner(client, world):
    _, done = _add_passkey(client, world, world.student, SoftAuthenticator())
    pid = done.json()["id"]
    assert client.get(f"{API}/auth/passkeys", headers=world.h(world.instructor)).json() == []
    assert client.delete(f"{API}/auth/passkeys/{pid}", headers=world.h(world.instructor)).status_code == 404
    assert client.delete(f"{API}/auth/passkeys/{pid}", headers=world.h(world.student)).status_code == 204
    assert client.get(f"{API}/auth/passkeys", headers=world.h(world.student)).json() == []


def test_an_account_without_a_password_needs_a_recent_sign_in(client, world, db):
    start = f"{API}/auth/passkeys/register/options"
    h = world.h(world.instructor)
    assert client.post(start, headers=h, json={}).status_code == 200
    db.execute(update(AuthSession).values(created_at=utcnow() - timedelta(minutes=20)))
    db.expire_all()
    r = client.post(start, headers=h, json={})
    assert (r.status_code, r.json()["code"]) == (403, "REAUTH_REQUIRED")


def test_a_used_or_old_challenge_is_refused(client, world, db):
    device = SoftAuthenticator()
    _add_passkey(client, world, world.student, device)
    options = client.post(f"{API}/auth/passkeys/login/options").json()
    answer = {"challenge_id": options["challenge_id"], "credential": device.get(options["options"])}
    assert client.post(f"{API}/auth/passkeys/login", json=answer).status_code == 200
    assert client.post(f"{API}/auth/passkeys/login", json=answer).status_code == 401
    options = client.post(f"{API}/auth/passkeys/login/options").json()
    db.execute(update(WebauthnChallenge).values(expires_at=utcnow() - timedelta(seconds=1)))
    answer = {"challenge_id": options["challenge_id"], "credential": device.get(options["options"])}
    assert client.post(f"{API}/auth/passkeys/login", json=answer).status_code == 401


def test_demo_mode_signs_in_only_as_a_sample_person(client, world, db, monkeypatch):
    monkeypatch.setattr(get_settings(), "demo_mode", True)
    assert "student" in client.get(f"{API}/auth/demo-mode").json()["roles"]
    assert client.post(f"{API}/auth/demo-token", json={"role": "student"}).status_code == 404  # no sample data
    world.inst.domain = "campus1.example.com"
    world.student.email = "student1@example.com"
    db.flush()
    token = client.post(f"{API}/auth/demo-token", json={"role": "student"}).json()["access_token"]
    me = client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {token}"}).json()
    assert me["email"] == "student1@example.com"
    monkeypatch.setattr(get_settings(), "env", "production")
    assert client.get(f"{API}/auth/demo-mode").json() == {"enabled": False, "roles": []}
    assert client.post(f"{API}/auth/demo-token", json={"role": "student"}).status_code == 404
