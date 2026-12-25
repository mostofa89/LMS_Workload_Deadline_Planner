"""FEATURE 01 (authentication), 02 (access control), 03 (profile) and 31 (self sign-up)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.constants import CSRF_COOKIE, REFRESH_COOKIE
from app.models.models import AuditEvent, EmailVerificationToken, NotificationDelivery, RegistrationKey, User
from app.security import totp_code
from app.utils import utcnow
from tests.conftest import API, PASSWORD

ORIGIN = {"Origin": "http://testserver"}

# ============================================================
# FEATURE 01: USER AUTHENTICATION
# ============================================================


def _login(client, email: str, password: str = PASSWORD):  # type: ignore[no-untyped-def]
    return client.post(f"{API}/auth/login", json={"email": email, "password": password}, headers=ORIGIN)


def test_login_sets_cookies_and_returns_access_token(client, world):  # type: ignore[no-untyped-def]
    r = _login(client, world.student.email)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "authenticated" and body["access_token"]
    assert REFRESH_COOKIE in r.cookies and CSRF_COOKIE in r.cookies
    me = client.get(f"{API}/app/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.status_code == 200
    assert me.json()["user"]["role"] == "student"
    assert me.json()["permissions"]["planner.access"] is True


def test_wrong_password_and_unknown_email_look_the_same(client, world):  # type: ignore[no-untyped-def]
    a = _login(client, world.student.email, "wrong-password-123")
    b = _login(client, "nobody@campus-test.edu", "wrong-password-123")
    assert a.status_code == b.status_code == 401
    assert a.json()["error"]["code"] == b.json()["error"]["code"] == "INVALID_CREDENTIALS"


def test_failed_logins_are_throttled_and_audited(client, world, db):  # type: ignore[no-untyped-def]
    for _ in range(get_settings().login_free_attempts + 1):
        _login(client, world.student.email, "wrong-password-123")
    r = _login(client, world.student.email)  # even the right password must wait
    assert r.status_code == 429 and r.json()["error"]["code"] in ("SLOW_DOWN", "ACCOUNT_TEMPORARILY_LOCKED")
    failures = db.scalars(select(AuditEvent).where(AuditEvent.action == "auth.login_failed")).all()
    assert len(failures) >= 4


def test_unverified_email_cannot_sign_in(client, world, db):  # type: ignore[no-untyped-def]
    world.student.email_verified_at = None
    db.flush()
    r = _login(client, world.student.email)
    assert r.status_code == 403 and r.json()["error"]["code"] == "EMAIL_NOT_VERIFIED"


def test_refresh_rotates_and_reuse_revokes_session(client, world):  # type: ignore[no-untyped-def]
    login = _login(client, world.student.email)
    old_refresh = login.cookies[REFRESH_COOKIE]
    csrf = {"X-CSRF-Token": client.cookies[CSRF_COOKIE], **ORIGIN}
    first = client.post(f"{API}/auth/refresh", headers=csrf)
    assert first.status_code == 200 and first.json()["access_token"]
    # Replaying the old refresh token is theft: the whole session dies.
    replay = client.post(f"{API}/auth/refresh", json={"refresh_token": old_refresh}, headers=ORIGIN)
    assert replay.status_code == 401
    after = client.get(f"{API}/app/me", headers={"Authorization": f"Bearer {first.json()['access_token']}"})
    assert after.status_code == 401


def test_refresh_requires_csrf_header(client, world):  # type: ignore[no-untyped-def]
    _login(client, world.student.email)
    r = client.post(f"{API}/auth/refresh", headers=ORIGIN)
    assert r.status_code == 403 and r.json()["error"]["code"] == "CSRF_FAILED"


def test_cross_origin_post_is_rejected(client, world):  # type: ignore[no-untyped-def]
    r = client.post(
        f"{API}/auth/login",
        json={"email": world.student.email, "password": PASSWORD},
        headers={"Origin": "https://evil.example"},
    )
    assert r.status_code == 403 and r.json()["error"]["code"] == "ORIGIN_REJECTED"


def test_logout_revokes_session(client, world):  # type: ignore[no-untyped-def]
    token = _login(client, world.student.email).json()["access_token"]
    r = client.post(f"{API}/auth/logout", headers={"X-CSRF-Token": client.cookies[CSRF_COOKIE], **ORIGIN})
    assert r.status_code == 204
    assert client.get(f"{API}/app/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_totp_enrolment_then_mfa_login(client, world, db):  # type: ignore[no-untyped-def]
    h = world.h(world.student)
    secret = client.post(f"{API}/auth/mfa/totp/start", headers={**h, **ORIGIN}).json()["secret"]
    step = int(utcnow().timestamp()) // 30
    confirm = client.post(
        f"{API}/auth/mfa/totp/confirm", headers={**h, **ORIGIN}, json={"code": totp_code(secret, step)}
    )
    assert confirm.status_code == 200 and len(confirm.json()["recovery_codes"]) == 10
    status = client.get(f"{API}/auth/mfa", headers=h).json()
    assert status["totp_enabled"] is True and status["recovery_codes_remaining"] == 10
    login = _login(client, world.student.email).json()
    assert login["status"] == "mfa_required" and "totp" in login["methods"]
    # The same code can't be replayed; the next step's code works.
    replay = client.post(
        f"{API}/auth/mfa/verify",
        headers=ORIGIN,
        json={"mfa_token": login["mfa_token"], "method": "totp", "code": totp_code(secret, step)},
    )
    assert replay.status_code == 401
    ok = client.post(
        f"{API}/auth/mfa/verify",
        headers=ORIGIN,
        json={"mfa_token": login["mfa_token"], "method": "totp", "code": totp_code(secret, step + 1)},
    )
    assert ok.status_code == 200 and ok.json()["access_token"]


def test_recovery_code_signs_in_once(client, world):  # type: ignore[no-untyped-def]
    h = world.h(world.student)
    secret = client.post(f"{API}/auth/mfa/totp/start", headers={**h, **ORIGIN}).json()["secret"]
    step = int(utcnow().timestamp()) // 30
    codes = client.post(
        f"{API}/auth/mfa/totp/confirm", headers={**h, **ORIGIN}, json={"code": totp_code(secret, step)}
    ).json()["recovery_codes"]
    for expected in (200, 401):
        token = _login(client, world.student.email).json()["mfa_token"]
        r = client.post(
            f"{API}/auth/mfa/verify",
            headers=ORIGIN,
            json={"mfa_token": token, "method": "recovery_code", "code": codes[0].lower()},
        )
        assert r.status_code == expected


def test_mandatory_mfa_enrolment(client, world, monkeypatch):  # type: ignore[no-untyped-def]
    monkeypatch.setattr(get_settings(), "mfa_required_roles", ["admin"])
    login = _login(client, world.admin.email).json()
    assert login["status"] == "mfa_enrollment_required"
    secret = client.post(
        f"{API}/auth/mfa/enrollment/start", headers=ORIGIN, json={"mfa_token": login["mfa_token"]}
    ).json()["secret"]
    code = totp_code(secret, int(utcnow().timestamp()) // 30)
    r = client.post(
        f"{API}/auth/mfa/enrollment/confirm", headers=ORIGIN, json={"mfa_token": login["mfa_token"], "code": code}
    )
    assert r.status_code == 200 and r.json()["access_token"] and len(r.json()["recovery_codes"]) == 10


def test_email_otp_flow(client, world, db):  # type: ignore[no-untyped-def]
    h = world.h(world.student)
    secret = client.post(f"{API}/auth/mfa/totp/start", headers={**h, **ORIGIN}).json()["secret"]
    client.post(
        f"{API}/auth/mfa/totp/confirm",
        headers={**h, **ORIGIN},
        json={"code": totp_code(secret, int(utcnow().timestamp()) // 30)},
    )
    token = _login(client, world.student.email).json()["mfa_token"]
    assert (
        client.post(
            f"{API}/auth/mfa/send-code", headers=ORIGIN, json={"mfa_token": token, "channel": "email"}
        ).status_code
        == 202
    )
    delivery = db.scalar(
        select(NotificationDelivery)
        .where(NotificationDelivery.to_address == world.student.email)
        .order_by(NotificationDelivery.created_at.desc())
    )
    code = delivery.body.split("code is ")[1][:6]
    r = client.post(
        f"{API}/auth/mfa/verify", headers=ORIGIN, json={"mfa_token": token, "method": "email", "code": code}
    )
    assert r.status_code == 200


def test_change_password_signs_out_other_sessions(client, world):  # type: ignore[no-untyped-def]
    other = world.h(world.student)
    current = world.h(world.student)
    r = client.post(
        f"{API}/auth/password/change",
        headers={**current, **ORIGIN},
        json={"current_password": PASSWORD, "new_password": "A-much-better-passphrase-77"},
    )
    assert r.status_code == 200
    assert client.get(f"{API}/app/me", headers=current).status_code == 200
    assert client.get(f"{API}/app/me", headers=other).status_code == 401


def test_weak_password_rejected(client, world):  # type: ignore[no-untyped-def]
    r = client.post(
        f"{API}/auth/password/change",
        headers={**world.h(world.student), **ORIGIN},
        json={"current_password": PASSWORD, "new_password": "short"},
    )
    assert r.status_code == 422 and r.json()["error"]["code"] == "WEAK_PASSWORD"


def test_password_reset_does_not_reveal_accounts(client, world, db):  # type: ignore[no-untyped-def]
    known = client.post(f"{API}/auth/password-reset/request", headers=ORIGIN, json={"email": world.student.email})
    unknown = client.post(f"{API}/auth/password-reset/request", headers=ORIGIN, json={"email": "ghost@campus-test.edu"})
    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json()


def test_sessions_list_and_revoke(client, world):  # type: ignore[no-untyped-def]
    h = world.h(world.student)
    world.h(world.student)
    rows = client.get(f"{API}/auth/sessions", headers=h).json()
    assert len(rows) >= 2 and sum(r["current"] for r in rows) == 1
    other = next(r for r in rows if not r["current"])
    assert client.delete(f"{API}/auth/sessions/{other['id']}", headers={**h, **ORIGIN}).status_code == 204


def test_demo_mode_is_off_by_default(client):  # type: ignore[no-untyped-def]
    assert client.get(f"{API}/auth/demo-mode").json() == {"enabled": False, "roles": []}
    assert client.post(f"{API}/auth/demo-token", headers=ORIGIN, json={"role": "student"}).status_code == 404


def test_simulated_sso_links_existing_account_and_offers_signup(client, world):  # type: ignore[no-untyped-def]
    providers = {p["key"]: p["status"] for p in client.get(f"{API}/auth/sso/providers").json()}
    assert providers["google"] == "not_configured" and providers["simulated"] == "simulated"
    known = client.post(
        f"{API}/auth/sso/simulated/callback", headers=ORIGIN, params={"code": f"sub-1|{world.student.email}"}
    )
    assert known.status_code == 200 and known.json()["status"] == "authenticated"
    new = client.post(
        f"{API}/auth/sso/simulated/callback", headers=ORIGIN, params={"code": "sub-2|newbie@campus-test.edu"}
    )
    assert new.json()["status"] == "signup_required" and new.json()["signup_token"]
    assert client.get(f"{API}/auth/sso/google/start").status_code == 501


def test_requests_without_token_are_401(client):  # type: ignore[no-untyped-def]
    r = client.get(f"{API}/app/me")
    assert r.status_code == 401 and r.json()["error"]["code"] == "NOT_AUTHENTICATED"


# --- Passkeys: a software authenticator (real P-256 key, "none" attestation) drives the real verification ------


class SoftAuthenticator:
    """Produces the same WebAuthn responses a browser + platform authenticator would."""

    ORIGIN, RP_ID = "http://localhost:3000", "localhost"

    def __init__(self) -> None:
        import os

        from cryptography.hazmat.primitives.asymmetric import ec

        self.key = ec.generate_private_key(ec.SECP256R1())
        self.cred_id = os.urandom(16)
        self.count = 0
        self.user_handle: bytes | None = None

    @staticmethod
    def b64(data: bytes) -> str:
        import base64

        return base64.urlsafe_b64encode(data).rstrip(b"=").decode()

    def _client_data(self, kind: str, challenge: str) -> bytes:
        import json

        return json.dumps({"type": kind, "challenge": challenge, "origin": self.ORIGIN, "crossOrigin": False}).encode()

    def create(self, options: dict) -> dict:
        import hashlib

        import cbor2

        numbers = self.key.public_key().public_numbers()
        cose = {1: 2, 3: -7, -1: 1, -2: numbers.x.to_bytes(32, "big"), -3: numbers.y.to_bytes(32, "big")}
        self.user_handle = __import__("base64").urlsafe_b64decode(options["user"]["id"] + "==")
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
        import hashlib

        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec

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


def _add_passkey(client, world, user, device: SoftAuthenticator):  # type: ignore[no-untyped-def]
    h = {**world.h(user), **ORIGIN}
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


def _passkey_login(client, device: SoftAuthenticator, tamper: bool = False):  # type: ignore[no-untyped-def]
    options = client.post(f"{API}/auth/passkeys/login/options", headers=ORIGIN).json()
    assert "allowCredentials" not in options["options"] or options["options"]["allowCredentials"] == []
    return client.post(
        f"{API}/auth/passkeys/login",
        json={"challenge_id": options["challenge_id"], "credential": device.get(options["options"], tamper)},
        headers=ORIGIN,
    )


def test_passkey_register_then_sign_in(client, world, db):  # type: ignore[no-untyped-def]
    device = SoftAuthenticator()
    _, done = _add_passkey(client, world, world.student, device)
    assert done.status_code == 201, done.text
    assert done.json()["name"] == "MacBook" and done.json()["transports"] == ["internal"]
    listed = client.get(f"{API}/auth/passkeys", headers=world.h(world.student)).json()
    assert [k["name"] for k in listed] == ["MacBook"]
    assert db.scalar(
        select(NotificationDelivery).where(
            NotificationDelivery.to_address == world.student.email,
            NotificationDelivery.subject == "A passkey was added to your account",
        )
    )

    r = _passkey_login(client, device)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "authenticated" and REFRESH_COOKIE in r.cookies
    me = client.get(f"{API}/auth/sessions", headers={"Authorization": f"Bearer {r.json()['access_token']}"}).json()
    current = next(s for s in me if s["current"])
    assert current["auth_method"] == "passkey" and current["mfa_verified"] is True
    second = _passkey_login(client, device)  # the sign counter moves forward each time
    assert second.status_code == 200, second.text


def test_passkey_registration_needs_password_and_fresh_challenge(client, world):  # type: ignore[no-untyped-def]
    h = {**world.h(world.student), **ORIGIN}
    wrong = client.post(f"{API}/auth/passkeys/register/options", json={"password": "nope"}, headers=h)
    assert wrong.status_code == 400 and wrong.json()["error"]["code"] == "INVALID_CREDENTIALS"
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
    assert replay.status_code == 400 and replay.json()["error"]["code"] == "PASSKEY_EXPIRED"
    other = client.post(  # someone else's challenge
        f"{API}/auth/passkeys",
        json={"challenge_id": start.json()["challenge_id"], "credential": device.create(start.json()["options"])},
        headers={**world.h(world.instructor), **ORIGIN},
    )
    assert other.status_code == 400


def test_passkey_sign_in_rejects_tampering_unknown_keys_and_disabled_users(client, world, db):  # type: ignore[no-untyped-def]
    device = SoftAuthenticator()
    _add_passkey(client, world, world.student, device)
    bad = _passkey_login(client, device, tamper=True)
    assert bad.status_code == 401 and bad.json()["error"]["code"] == "PASSKEY_INVALID"
    unknown = _passkey_login(client, SoftAuthenticator())
    assert unknown.status_code == 401 and unknown.json()["error"]["code"] == "PASSKEY_INVALID"
    assert db.scalar(select(AuditEvent).where(AuditEvent.action == "auth.passkey_failed"))
    world.student.status = "disabled"
    db.flush()
    assert _passkey_login(client, device).status_code == 401


def test_passkeys_are_private_to_their_owner(client, world):  # type: ignore[no-untyped-def]
    _, done = _add_passkey(client, world, world.student, SoftAuthenticator())
    pid = done.json()["id"]
    assert client.get(f"{API}/auth/passkeys", headers=world.h(world.instructor)).json() == []
    assert (
        client.delete(f"{API}/auth/passkeys/{pid}", headers={**world.h(world.instructor), **ORIGIN}).status_code == 404
    )
    assert client.delete(f"{API}/auth/passkeys/{pid}", headers={**world.h(world.student), **ORIGIN}).status_code == 204
    assert client.get(f"{API}/auth/passkeys", headers=world.h(world.student)).json() == []


# ============================================================
# FEATURE 02: ROLE-BASED ACCESS CONTROL
# ============================================================


def test_users_list_requires_user_manage(client, world):  # type: ignore[no-untyped-def]
    assert client.get(f"{API}/app/users", headers=world.h(world.student)).status_code == 403
    rows = client.get(f"{API}/app/users", headers=world.h(world.admin)).json()
    emails = {r["email"] for r in rows}
    assert world.student.email in emails and world.foreign.email not in emails


def test_disable_user_revokes_their_sessions(client, world):  # type: ignore[no-untyped-def]
    victim = world.h(world.student)
    r = client.patch(
        f"{API}/users/{world.student.id}/status",
        headers={**world.h(world.admin), **ORIGIN},
        json={"status": "disabled", "reason": "Graduated last term"},
    )
    assert r.status_code == 200 and r.json()["status"] == "disabled"
    assert client.get(f"{API}/app/me", headers=victim).status_code == 401


def test_permission_switch_changes_capabilities(client, world):  # type: ignore[no-untyped-def]
    h = {**world.h(world.admin), **ORIGIN}
    before = client.get(f"{API}/app/permissions/advisor", headers=h).json()
    assert before["permissions"]["exams.access"] is False
    after = client.put(f"{API}/app/permissions/advisor", headers=h, json={"overrides": {"exams.access": True}}).json()
    assert after["permissions"]["exams.access"] is True and "exam.read" in after["capabilities"]
    reset = client.put(f"{API}/app/permissions/advisor", headers=h, json={"overrides": {}, "reset": True}).json()
    assert reset["permissions"]["exams.access"] is False


def test_admin_cannot_grant_admin_only_capabilities_to_others(client, world):  # type: ignore[no-untyped-def]
    # Plain admins can't hand out the super-admin capability.
    r = client.put(
        f"{API}/app/permissions/advisor",
        headers={**world.h(world.admin), **ORIGIN},
        json={"overrides": {"admins.manage": True}},
    )
    assert r.status_code == 403 and r.json()["error"]["code"] == "ESCALATION_DENIED"


def test_core_permission_cannot_be_removed(client, world):  # type: ignore[no-untyped-def]
    r = client.put(
        f"{API}/app/permissions/student",
        headers={**world.h(world.admin), **ORIGIN},
        json={"overrides": {"courses.access": False}},
    )
    assert r.status_code == 422 and r.json()["error"]["code"] == "CORE_PERMISSION"


def test_super_admin_grants_and_protects_last_superadmin(client, world):  # type: ignore[no-untyped-def]
    h = {**world.h(world.superadmin), **ORIGIN}
    assert client.get(f"{API}/app/super-admin", headers=world.h(world.admin)).status_code == 403
    out = client.post(
        f"{API}/app/administrators", headers=h, json={"email": world.advisor.email, "role": "admin"}
    ).json()
    assert any(a["email"] == world.advisor.email for a in out["administrators"])
    last = client.delete(f"{API}/app/administrators/{world.superadmin.id}?role=superadmin", headers=h)
    assert last.status_code in (403, 409)


# ============================================================
# FEATURE 03: PROFILE AND NOTIFICATION PREFERENCES
# ============================================================


def test_profile_update(client, world):  # type: ignore[no-untyped-def]
    h = {**world.h(world.student), **ORIGIN}
    r = client.patch(f"{API}/me", headers=h, json={"full_name": "Stu Dent", "timezone": "Europe/London"})
    assert r.status_code == 200 and r.json()["name"] == "Stu Dent" and r.json()["avatarInitials"] == "SD"
    bad = client.patch(f"{API}/me", headers=h, json={"timezone": "Mars/Base"})
    assert bad.status_code == 422


def test_preferences_round_trip_and_validation(client, world):  # type: ignore[no-untyped-def]
    h = {**world.h(world.student), **ORIGIN}
    prefs = client.get(f"{API}/me/preferences", headers=h).json()
    prefs.update(quiet_hours_start="22:00", quiet_hours_end="07:00", study_days=[0, 2, 4])
    saved = client.put(f"{API}/me/preferences", headers=h, json=prefs).json()
    assert saved["quiet_hours_start"] == "22:00" and saved["study_days"] == [0, 2, 4]
    prefs["study_window_start"] = "25:99"
    assert client.put(f"{API}/me/preferences", headers=h, json=prefs).status_code == 422

@pytest.mark.parametrize("field", ["full_name", "timezone"])
def test_profile_rejects_null_fields(client, world, field):
    h = {**world.h(world.student), **ORIGIN}

    response = client.patch(
        f"{API}/me",
        headers=h,
        json={field: None}
    )

    assert response.status_code == 422

def test_profile_allows_partial_update_and_clear_phone(client, world, db):
    h = {**world.h(world.student), **ORIGIN}

    original_name = world.student.full_name
    original_timezone = world.student.timezone

    response = client.patch(
        f"{API}/me",
        headers=h,
        json={"phone": "01234567890"}
    )
    assert response.status_code == 200

    db.refresh(world.student)
    assert world.student.phone == "01234567890"

    response = client.patch(
        f"{API}/me",
        headers=h,
        json={"phone": None}
    )
    assert response.status_code == 200

    db.refresh(world.student)

    assert world.student.phone is None
    assert world.student.full_name == original_name
    assert world.student.timezone == original_timezone




def test_profile_phone_is_returned_after_save_and_clear(client, world):
    h = {**world.h(world.student), **ORIGIN}

    phone = "01712345678"

    saved = client.patch(
        f"{API}/me",
        headers=h,
        json={"phone": phone},
    )

    assert saved.status_code == 200
    assert saved.json()["phone"] == phone

    profile = client.get(f"{API}/app/me", headers=h)

    assert profile.status_code == 200
    assert profile.json()["user"]["phone"] == phone

    cleared = client.patch(
        f"{API}/me",
        headers=h,
        json={"phone": None},
    )

    assert cleared.status_code == 200
    assert cleared.json()["phone"] is None

    profile = client.get(f"{API}/app/me", headers=h)

    assert profile.json()["user"]["phone"] is None




# ============================================================
# FEATURE 31: SELF SIGN-UP
# ============================================================


def _new_key(client, world, role: str) -> str:  # type: ignore[no-untyped-def]
    r = client.post(
        f"{API}/app/registration-keys", headers={**world.h(world.admin), **ORIGIN}, json={"role": role, "note": "t"}
    )
    assert r.status_code == 200, r.text
    assert r.json()["shownOnce"] is True
    return r.json()["key"]


def test_student_signup_with_key_then_confirm_code(client, world, db):  # type: ignore[no-untyped-def]
    key = _new_key(client, world, "student")
    body = {
        "account_type": "student",
        "full_name": "New Student",
        "email": "new.student@campus-test.edu",
        "password": "Long-enough-passphrase-1",
        "institution_id": str(world.inst.id),
        "registration_key": key,
    }
    assert client.post(f"{API}/auth/signup", headers=ORIGIN, json=body).status_code == 202
    user = db.scalar(select(User).where(User.email == "new.student@campus-test.edu"))
    assert user is not None and user.email_verified_at is None
    assert _login(client, user.email, "Long-enough-passphrase-1").json()["error"]["code"] == "EMAIL_NOT_VERIFIED"
    delivery = db.scalar(select(NotificationDelivery).where(NotificationDelivery.to_address == user.email))
    code = delivery.body.split(" is ")[1][:6]
    ok = client.post(
        f"{API}/auth/email-verification/confirm-code", headers=ORIGIN, json={"email": user.email, "code": code}
    )
    assert ok.status_code == 200
    assert _login(client, user.email, "Long-enough-passphrase-1").json()["status"] == "authenticated"
    used = db.scalar(select(RegistrationKey).where(RegistrationKey.institution_id == world.inst.id))
    assert used.uses == 1


def test_signup_with_bad_key_is_rejected(client, world):  # type: ignore[no-untyped-def]
    body = {
        "account_type": "student",
        "full_name": "Nope",
        "email": "nope@campus-test.edu",
        "password": "Long-enough-passphrase-1",
        "institution_id": str(world.inst.id),
        "registration_key": "STU-XXXX",
    }
    r = client.post(f"{API}/auth/signup", headers=ORIGIN, json=body)
    assert r.status_code == 400 and r.json()["error"]["code"] == "SIGNUP_CODE_INVALID"


def test_signup_existing_email_gives_same_answer(client, world, db):  # type: ignore[no-untyped-def]
    key = _new_key(client, world, "student")
    body = {
        "account_type": "student",
        "full_name": "Dup",
        "email": world.student.email,
        "password": "Long-enough-passphrase-1",
        "institution_id": str(world.inst.id),
        "registration_key": key,
    }
    assert client.post(f"{API}/auth/signup", headers=ORIGIN, json=body).status_code == 202
    assert db.scalar(select(EmailVerificationToken).where(EmailVerificationToken.user_id == world.student.id)) is None


def test_admin_cannot_issue_superadmin_key(client, world):  # type: ignore[no-untyped-def]
    r = client.post(
        f"{API}/app/registration-keys", headers={**world.h(world.admin), **ORIGIN}, json={"role": "superadmin"}
    )
    assert r.status_code == 403


def test_registration_key_revoke_then_delete(client, world):  # type: ignore[no-untyped-def]
    h = {**world.h(world.admin), **ORIGIN}
    key_id = client.post(f"{API}/app/registration-keys", headers=h, json={"role": "instructor"}).json()["id"]
    assert client.delete(f"{API}/app/registration-keys/{key_id}", headers=h).status_code == 409
    assert client.post(f"{API}/app/registration-keys/{key_id}/revoke", headers=h).json()["status"] == "revoked"
    assert client.delete(f"{API}/app/registration-keys/{key_id}", headers=h).json() == {"deleted": True}


def test_guardian_signup_with_student_code_links_after_confirmation(client, world, db):  # type: ignore[no-untyped-def]
    invite = client.post(
        f"{API}/app/family-invites",
        headers={**world.h(world.student), **ORIGIN},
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
    assert client.post(f"{API}/auth/signup", headers=ORIGIN, json=body).status_code == 202
    guardian = db.scalar(select(User).where(User.email == "mum@example.com"))
    token = db.scalar(select(EmailVerificationToken).where(EmailVerificationToken.user_id == guardian.id))
    assert token is not None
    listed = client.get(f"{API}/app/family-invites", headers=world.h(world.student)).json()
    assert listed[0]["status"] == "accepted"


def test_signup_options_public(client, world):  # type: ignore[no-untyped-def]
    out = client.get(f"{API}/auth/signup/options").json()
    assert "instructor" in out["staff_roles"]
    assert any(i["name"] == "Test University" for i in out["institutions"])


@pytest.mark.parametrize("path", ["/app/users", "/app/registration-keys", "/app/role-permissions"])
def test_admin_screens_forbidden_for_students(client, world, path):  # type: ignore[no-untyped-def]
    assert client.get(f"{API}{path}", headers=world.h(world.student)).status_code == 403


def test_expired_access_token_rejected(client, world, db):  # type: ignore[no-untyped-def]
    from app.security import create_jwt

    token = create_jwt(
        world.student.id, "access", timedelta(seconds=-60), {"sid": "00000000-0000-0000-0000-000000000000"}
    )
    assert client.get(f"{API}/app/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_blank_secrets_are_treated_as_unset(monkeypatch):
    from app.config import Settings

    for name in ("LMS_JWT_SECRET", "LMS_TOKEN_PEPPER", "LMS_ENCRYPTION_KEY"):
        monkeypatch.setenv(name, "")
    monkeypatch.setenv("LMS_ENV", "development")
    s = Settings(_env_file=None)
    assert all(len(x.get_secret_value()) >= 32 for x in (s.jwt_secret, s.token_pepper, s.encryption_key))
    monkeypatch.setenv("LMS_ENV", "production")
    with pytest.raises(ValueError, match="LMS_JWT_SECRET"):
        Settings(_env_file=None)
