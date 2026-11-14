"""AUTH-*: authentication, 2FA, refresh rotation/reuse, revocation, throttling,
password reset, CSRF/origin, token tampering. (V-model: unit + integration + security)"""

from __future__ import annotations

from datetime import timedelta

import jwt
import pyotp
import pytest
import time_machine
from sqlalchemy import select

from app.models.models import AuditEvent, AuthSession, NotificationDelivery
from app.utils import utcnow
from tests.factories import PASSWORD

API = "/api/v1"


def login(client, email, password=PASSWORD):
    return client.post(f"{API}/auth/login", json={"email": email, "password": password})


def csrf_headers(client):
    return {"X-CSRF-Token": client.cookies.get("lms_csrf")}


# AUTH-01
def test_student_login_without_mfa_returns_tokens_and_secure_cookie_flags(client, world):
    r = login(client, world.student.email)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "authenticated" and body["access_token"] and body["expires_in"] == 900
    set_cookie = r.headers.get_list("set-cookie")
    refresh = next(c for c in set_cookie if c.startswith("lms_refresh="))
    assert "HttpOnly" in refresh and "samesite=strict" in refresh.lower() and "Path=/api/v1/auth" in refresh
    assert client.get(f"{API}/me", headers={"Authorization": f"Bearer {body['access_token']}"}).status_code == 200


# AUTH-02 generic failures (no account enumeration)
def test_wrong_password_and_unknown_email_are_indistinguishable(client, world):
    a = login(client, world.student.email, "wrong-password-123")
    b = login(client, "nobody@campus-test.edu", "wrong-password-123")
    assert a.status_code == b.status_code == 401
    assert a.json()["error"]["code"] == b.json()["error"]["code"] == "INVALID_CREDENTIALS"
    assert a.json()["error"]["message"] == b.json()["error"]["message"]


# AUTH-03 progressive delay then lockout, also for unknown accounts
@pytest.mark.parametrize("email_kind", ["existing", "unknown"])
def test_login_throttling_progressive_delay_and_lockout(client, world, email_kind):
    email = world.student.email if email_kind == "existing" else "ghost@campus-test.edu"
    start = utcnow()
    with time_machine.travel(start, tick=False) as tm:
        for _ in range(3):
            assert login(client, email, "bad-password-xx").status_code == 401
        assert login(client, email, "bad-password-xx").status_code == 401  # 4th: sets 2s delay
        r = login(client, email, PASSWORD)
        assert r.status_code == 429 and r.json()["error"]["code"] == "SLOW_DOWN"
        assert int(r.headers["Retry-After"]) >= 1
        for i in range(6):
            tm.shift(timedelta(seconds=70))
            login(client, email, "bad-password-xx")
        r = login(client, email, PASSWORD)
        assert r.status_code == 429 and r.json()["error"]["code"] == "ACCOUNT_TEMPORARILY_LOCKED"
        tm.shift(timedelta(minutes=16))
        r = login(client, email, PASSWORD)
        assert r.status_code == (200 if email_kind == "existing" else 401)


# AUTH-04 refresh rotation + reuse detection revokes the family
def test_refresh_rotates_and_reuse_revokes_session(client, world, db):
    r = login(client, world.student.email)
    old = client.cookies.get("lms_refresh")
    r2 = client.post(f"{API}/auth/refresh", headers=csrf_headers(client))
    assert r2.status_code == 200
    new = client.cookies.get("lms_refresh")
    assert new and new != old
    # Attacker replays the old token (body form, no cookie needed)
    r3 = client.post(f"{API}/auth/refresh", json={"refresh_token": old})
    assert r3.status_code == 401
    # The legitimate (newer) token is now dead too: whole family revoked
    r4 = client.post(f"{API}/auth/refresh", json={"refresh_token": new})
    assert r4.status_code == 401
    assert db.scalar(select(AuditEvent).where(AuditEvent.action == "auth.refresh_reuse_detected"))
    # And the access token issued for that session no longer works
    assert client.get(f"{API}/me", headers={"Authorization": f"Bearer {r2.json()['access_token']}"}).status_code == 401
    _ = r


# AUTH-05 CSRF required for cookie-based refresh
def test_cookie_refresh_requires_csrf_header(client, world):
    login(client, world.student.email)
    r = client.post(f"{API}/auth/refresh")
    assert r.status_code == 403 and r.json()["error"]["code"] == "CSRF_FAILED"
    r = client.post(f"{API}/auth/refresh", headers={"X-CSRF-Token": "forged"})
    assert r.status_code == 403


# AUTH-06 strict origin check on state-changing requests
def test_foreign_origin_is_rejected(client, world):
    r = client.post(
        f"{API}/auth/login",
        json={"email": world.student.email, "password": PASSWORD},
        headers={"Origin": "https://evil.example"},
    )
    assert r.status_code == 403 and r.json()["error"]["code"] == "ORIGIN_REJECTED"
    r = client.post(
        f"{API}/auth/login",
        json={"email": world.student.email, "password": PASSWORD},
        headers={"Origin": "http://localhost:5173"},
    )
    assert r.status_code == 200


# AUTH-07 logout, logout-all, session list and immediate revocation
def test_sessions_listing_revocation_and_logout_everywhere(client, world):
    a = login(client, world.student.email).json()["access_token"]
    b = login(client, world.student.email).json()["access_token"]
    ha, hb = {"Authorization": f"Bearer {a}"}, {"Authorization": f"Bearer {b}"}
    sessions = client.get(f"{API}/auth/sessions", headers=ha).json()
    assert len(sessions) == 2 and sum(s["current"] for s in sessions) == 1
    other = next(s for s in sessions if not s["current"])
    assert client.delete(f"{API}/auth/sessions/{other['id']}", headers=ha).status_code == 204
    assert client.get(f"{API}/me", headers=hb).status_code == 401  # immediate, not after 15 min
    assert client.post(f"{API}/auth/logout-all", headers=ha).status_code == 200
    assert client.get(f"{API}/me", headers=ha).status_code == 401


def test_logout_revokes_refresh_token(client, world):
    login(client, world.student.email)
    raw = client.cookies.get("lms_refresh")
    assert client.post(f"{API}/auth/logout", headers=csrf_headers(client)).status_code == 204
    assert client.post(f"{API}/auth/refresh", json={"refresh_token": raw}).status_code == 401


# AUTH-08 2FA made mandatory by configuration: enrollment, then TOTP with replay protection
def test_instructor_must_enroll_totp_and_codes_cannot_be_replayed(client, world, mfa_mandatory):
    r = login(client, world.instructor.email)
    assert r.json()["status"] == "mfa_enrollment_required"
    mfa_token = r.json()["mfa_token"]
    assert client.get(f"{API}/me", headers={"Authorization": f"Bearer {mfa_token}"}).status_code == 401
    secret = client.post(f"{API}/auth/mfa/enrollment/start", json={"mfa_token": mfa_token}).json()["secret"]
    code = pyotp.TOTP(secret).now()
    r = client.post(f"{API}/auth/mfa/enrollment/confirm", json={"mfa_token": mfa_token, "code": code})
    assert r.status_code == 200, r.text
    codes = r.json()["recovery_codes"]
    assert len(codes) == 10 and r.json()["access_token"]
    # Next login now requires 2FA; the enrollment code can't be replayed.
    r = login(client, world.instructor.email)
    assert r.json()["status"] == "mfa_required" and "totp" in r.json()["methods"]
    tok = r.json()["mfa_token"]
    bad = client.post(f"{API}/auth/mfa/verify", json={"mfa_token": tok, "method": "totp", "code": code})
    assert bad.status_code == 401
    # Recovery code works once, pasted with spaces and lower case (3.3.8 paste-friendly)
    rc = codes[0].lower().replace("-", " ")
    ok = client.post(f"{API}/auth/mfa/verify", json={"mfa_token": tok, "method": "recovery_code", "code": rc})
    assert ok.status_code == 200
    again = client.post(f"{API}/auth/mfa/verify", json={"mfa_token": tok, "method": "recovery_code", "code": rc})
    assert again.status_code == 401


def test_email_otp_flow_uses_simulated_provider(client, world, db):
    secret = None
    h = world.h(world.student)
    secret = client.post(f"{API}/auth/mfa/totp/start", headers=h).json()["secret"]
    client.post(f"{API}/auth/mfa/totp/confirm", headers=h, json={"code": pyotp.TOTP(secret).now()})
    tok = login(client, world.student.email).json()["mfa_token"]
    assert client.post(f"{API}/auth/mfa/send-code", json={"mfa_token": tok, "channel": "email"}).status_code == 202
    d = db.scalars(
        select(NotificationDelivery)
        .where(NotificationDelivery.user_id == world.student.id)
        .order_by(NotificationDelivery.created_at.desc())
    ).first()
    assert d.simulated is True and d.status == "simulated"  # never reported as delivered
    code = d.body.split("code is ")[1][:6]
    r = client.post(f"{API}/auth/mfa/verify", json={"mfa_token": tok, "method": "email", "code": code})
    assert r.status_code == 200


def test_mfa_token_cannot_be_used_as_access_token_and_expires(client, world, mfa_mandatory):
    tok = login(client, world.instructor.email).json()["mfa_token"]
    assert client.get(f"{API}/me", headers={"Authorization": f"Bearer {tok}"}).status_code == 401
    with time_machine.travel(utcnow() + timedelta(minutes=30)):
        r = client.post(f"{API}/auth/mfa/enrollment/start", json={"mfa_token": tok})
        assert r.status_code == 401 and r.json()["error"]["code"] == "MFA_TOKEN_EXPIRED"


# AUTH-09 safe factor reset
def test_admin_mfa_reset_requires_reason_revokes_sessions_and_is_audited(client, world, db):
    target_h = world.h(world.instructor)
    admin_h = world.h(world.admin)
    r = client.post(f"{API}/users/{world.instructor.id}/mfa-reset", headers=admin_h, json={"reason": "no"})
    assert r.status_code == 422
    r = client.post(
        f"{API}/users/{world.instructor.id}/mfa-reset",
        headers=admin_h,
        json={"reason": "Lost phone, identity checked at desk"},
    )
    assert r.status_code == 204
    assert client.get(f"{API}/me", headers=target_h).status_code == 401
    ev = db.scalar(select(AuditEvent).where(AuditEvent.action == "auth.mfa_reset_by_admin"))
    assert ev and ev.actor_id == world.admin.id
    assert (
        client.post(
            f"{API}/users/{world.admin.id}/mfa-reset", headers=admin_h, json={"reason": "resetting myself"}
        ).status_code
        == 403
    )


def test_mandatory_role_cannot_remove_own_factor(client, world, mfa_mandatory):
    h = world.h(world.instructor)
    secret = client.post(f"{API}/auth/mfa/totp/start", headers=h).json()["secret"]
    client.post(f"{API}/auth/mfa/totp/confirm", headers=h, json={"code": pyotp.TOTP(secret).now()})
    with time_machine.travel(utcnow() + timedelta(seconds=31)):
        r = client.post(
            f"{API}/auth/mfa/totp/remove", headers=h, json={"password": PASSWORD, "code": pyotp.TOTP(secret).now()}
        )
    assert r.status_code == 403


# AUTH-10 password reset: generic response, single use, expiry, revokes sessions
def test_password_reset_single_use_and_expiring(client, world, db):
    old_h = world.h(world.student)
    r1 = client.post(f"{API}/auth/password-reset/request", json={"email": world.student.email})
    r2 = client.post(f"{API}/auth/password-reset/request", json={"email": "nobody@campus-test.edu"})
    assert r1.status_code == r2.status_code == 202 and r1.json() == r2.json()
    d = db.scalars(select(NotificationDelivery).where(NotificationDelivery.user_id == world.student.id)).first()
    token = d.body.split("#token=")[1].split()[0]
    weak = client.post(f"{API}/auth/password-reset/confirm", json={"token": token, "new_password": "short"})
    assert weak.status_code == 422 and weak.json()["error"]["code"] == "WEAK_PASSWORD"
    ok = client.post(
        f"{API}/auth/password-reset/confirm", json={"token": token, "new_password": "A-much-better-pass-77"}
    )
    assert ok.status_code == 200
    again = client.post(
        f"{API}/auth/password-reset/confirm", json={"token": token, "new_password": "Another-good-pass-88"}
    )
    assert again.status_code == 400 and again.json()["error"]["code"] == "RESET_LINK_INVALID"
    assert client.get(f"{API}/me", headers=old_h).status_code == 401
    assert login(client, world.student.email, "A-much-better-pass-77").status_code == 200


def test_password_reset_link_expires(client, world, db):
    client.post(f"{API}/auth/password-reset/request", json={"email": world.student.email})
    d = db.scalars(select(NotificationDelivery).where(NotificationDelivery.user_id == world.student.id)).first()
    token = d.body.split("#token=")[1].split()[0]
    with time_machine.travel(utcnow() + timedelta(minutes=31)):
        r = client.post(
            f"{API}/auth/password-reset/confirm", json={"token": token, "new_password": "A-much-better-pass-77"}
        )
    assert r.status_code == 400


# AUTH-11 token tampering
def test_tampered_or_unsigned_tokens_are_rejected(client, world):
    good = login(client, world.student.email).json()["access_token"]
    claims = jwt.decode(good, options={"verify_signature": False})
    none_alg = jwt.encode(claims, key="", algorithm="none")
    forged = jwt.encode(claims, "not-the-secret-but-long-enough-xxxxxxxxxxx", algorithm="HS256")
    wrong_type = jwt.encode(
        {**claims, "typ": "mfa"}, "test-jwt-secret-that-is-long-enough-0123456789", algorithm="HS256"
    )
    for t in (none_alg, forged, wrong_type, good[:-3] + "abc"):
        assert client.get(f"{API}/me", headers={"Authorization": f"Bearer {t}"}).status_code == 401


def test_access_token_expires_after_15_minutes(client, world):
    tok = login(client, world.student.email).json()["access_token"]
    with time_machine.travel(utcnow() + timedelta(minutes=16)):
        assert client.get(f"{API}/me", headers={"Authorization": f"Bearer {tok}"}).status_code == 401


def test_disabled_account_loses_access_immediately(client, world):
    h = world.h(world.student)
    r = client.patch(
        f"{API}/users/{world.student.id}/status",
        headers=world.h(world.admin),
        json={"status": "disabled", "reason": "Graduated and archived"},
    )
    assert r.status_code == 200
    assert client.get(f"{API}/me", headers=h).status_code == 401
    assert login(client, world.student.email).status_code == 401


def test_change_password_signs_out_other_sessions(client, world, db):
    a = login(client, world.student.email).json()["access_token"]
    b = login(client, world.student.email).json()["access_token"]
    r = client.post(
        f"{API}/auth/password/change",
        headers={"Authorization": f"Bearer {a}"},
        json={"current_password": PASSWORD, "new_password": "Brand-new-secret-99"},
    )
    assert r.status_code == 200
    assert client.get(f"{API}/me", headers={"Authorization": f"Bearer {a}"}).status_code == 200
    assert client.get(f"{API}/me", headers={"Authorization": f"Bearer {b}"}).status_code == 401
    assert db.scalar(select(AuthSession).where(AuthSession.revoked_reason == "password_changed"))


def test_sso_providers_report_honest_status(client):
    rows = client.get(f"{API}/auth/sso/providers").json()
    status = {r["key"]: r["status"] for r in rows}
    assert status["google"] == "not_configured" and status["simulated"] == "simulated"
    r = client.post(f"{API}/auth/sso/google/callback", params={"code": "x"})
    assert r.status_code == 501 and r.json()["error"]["code"] == "SSO_NOT_CONFIGURED"


def test_simulated_sso_links_by_verified_email(client, world):
    r = client.post(f"{API}/auth/sso/simulated/callback", params={"code": f"sub-1|{world.student.email}"})
    assert r.status_code == 200 and r.json()["status"] == "authenticated"
    # A verified identity with no account isn't signed in: it's offered sign-up (key still required).
    r = client.post(f"{API}/auth/sso/simulated/callback", params={"code": "sub-2|stranger@campus-test.edu"})
    assert r.status_code == 200 and r.json()["status"] == "signup_required"
    assert r.json()["email"] == "stranger@campus-test.edu" and "access_token" not in {
        k for k, v in r.json().items() if v
    }


# AUTH-session: read-only landing-page check never rotates the refresh token
def test_session_status_is_read_only_and_reflects_sign_in(client, world):
    r = client.get(f"{API}/auth/session")
    assert r.status_code == 200 and r.json() == {"authenticated": False, "role": None}
    assert r.headers["Cache-Control"] == "no-store"
    login(client, world.student.email)
    before = client.cookies.get("lms_refresh")
    for _ in range(2):
        r = client.get(f"{API}/auth/session")
        assert r.json() == {"authenticated": True, "role": "student"}
    # No rotation: the same refresh token still works afterwards (no reuse detection triggered)
    assert client.cookies.get("lms_refresh") == before
    assert client.post(f"{API}/auth/refresh", headers=csrf_headers(client)).status_code == 200
    # After logout the check reports signed out
    client.post(f"{API}/auth/logout", headers=csrf_headers(client))
    assert client.get(f"{API}/auth/session").json()["authenticated"] is False
