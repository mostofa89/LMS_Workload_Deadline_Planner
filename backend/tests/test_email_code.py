"""VERIFY-CODE-TEST-*: email confirmation with a 6-digit code, and real-provider delivery content (F1, F17)."""

from __future__ import annotations

import re

from sqlalchemy import select

from app.controllers import controllers
from app.controllers.domains import identity
from app.controllers.providers.email import SendResult
from app.controllers.services import email as email_service
from app.models.models import EmailVerificationToken, NotificationDelivery, User
from tests.test_fullstack import login
from tests.test_signup import NEWPW, student_body, student_key

API = "/api/v1"


def last_code(db, address: str) -> str:  # type: ignore[no-untyped-def]
    bodies = [
        d.body
        for d in db.scalars(
            select(NotificationDelivery)
            .where(NotificationDelivery.to_address == address)
            .order_by(NotificationDelivery.created_at.desc())
        )
        if d.body and "confirmation code" in d.body
    ]
    m = re.search(r"code for .+? is (\d{6})", bodies[0])
    assert m, bodies[0]
    return m.group(1)


def signup(client, world, email):  # type: ignore[no-untyped-def]
    r = client.post(f"{API}/auth/signup", json=student_body(world, email, student_key(client, world)))
    assert r.status_code == 202, r.text


# VERIFY-CODE-TEST-001 the emailed code confirms the account; the code is stored only as a digest
def test_code_confirms_email(client, world, db):
    signup(client, world, "code.user@tu.edu")
    code = last_code(db, "code.user@tu.edu")
    user = db.scalar(select(User).where(User.email == "code.user@tu.edu"))
    t = db.scalar(select(EmailVerificationToken).where(EmailVerificationToken.user_id == user.id))
    assert t.code_hash and code not in t.code_hash
    assert login(client, "code.user@tu.edu", NEWPW).json()["error"]["code"] == "EMAIL_NOT_VERIFIED"
    r = client.post(f"{API}/auth/email-verification/confirm-code", json={"email": "Code.User@tu.edu", "code": code})
    assert r.status_code == 200, r.text
    assert login(client, "code.user@tu.edu", NEWPW).json()["status"] == "authenticated"
    # Single use.
    again = client.post(f"{API}/auth/email-verification/confirm-code", json={"email": "code.user@tu.edu", "code": code})
    assert again.status_code == 400


# VERIFY-CODE-TEST-002 wrong codes and unknown emails get the same answer; five wrong tries end the code
def test_wrong_codes_are_limited_and_do_not_enumerate(client, world, db):
    signup(client, world, "limit.user@tu.edu")
    code = last_code(db, "limit.user@tu.edu")
    wrong = f"{(int(code) + 1) % 1_000_000:06d}"
    a = client.post(f"{API}/auth/email-verification/confirm-code", json={"email": "limit.user@tu.edu", "code": wrong})
    b = client.post(f"{API}/auth/email-verification/confirm-code", json={"email": "nobody@tu.edu", "code": wrong})
    assert a.status_code == b.status_code == 400
    assert a.json()["error"]["code"] == b.json()["error"]["code"] == "VERIFY_CODE_INVALID"
    assert a.json()["error"]["message"] == b.json()["error"]["message"]
    for _ in range(4):
        client.post(f"{API}/auth/email-verification/confirm-code", json={"email": "limit.user@tu.edu", "code": wrong})
    r = client.post(f"{API}/auth/email-verification/confirm-code", json={"email": "limit.user@tu.edu", "code": code})
    assert r.status_code in (400, 429)  # the right code no longer works after five misses (attempt limit or throttle)
    assert (
        client.post(
            f"{API}/auth/email-verification/confirm-code", json={"email": "x@tu.edu", "code": "12ab56"}
        ).status_code
        == 422
    )


# VERIFY-CODE-TEST-003 a new code replaces the old one
def test_resend_replaces_code(client, world, db):
    signup(client, world, "resend.user@tu.edu")
    old = last_code(db, "resend.user@tu.edu")
    db.info.pop("settings_cache", None)
    identity.resend_email_verification(db, "resend.user@tu.edu")
    new = last_code(db, "resend.user@tu.edu")
    if new == old:  # one-in-a-million collision: nothing to assert
        return
    r = client.post(f"{API}/auth/email-verification/confirm-code", json={"email": "resend.user@tu.edu", "code": old})
    assert r.status_code == 400
    r = client.post(f"{API}/auth/email-verification/confirm-code", json={"email": "resend.user@tu.edu", "code": new})
    assert r.status_code == 200


class _RealProvider:
    """Stands in for SMTP: not simulated, records what would leave the system."""

    name = "test-real"
    simulated = False

    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []

    def send(self, to: str, subject: str, body: str, idempotency_key: str) -> SendResult:
        self.sent.append((to, subject, body))
        return SendResult(self.name, f"m-{len(self.sent)}", "sent", False)


# VERIFY-CODE-TEST-004 a real provider receives the message text even though no copy is stored
def test_real_provider_gets_content_and_retries_never_send_empty(client, world, db, monkeypatch):
    prov = _RealProvider()
    monkeypatch.setattr(controllers, "email_provider", lambda: prov)
    monkeypatch.setattr(email_service, "email_provider", lambda: prov)
    signup(client, world, "real.mail@tu.edu")
    to, subject, body = prov.sent[-1]
    assert to == "real.mail@tu.edu" and subject == "Confirm your email address"
    assert re.search(r"is \d{6}\.", body) and "#token=" in body
    d = db.scalar(select(NotificationDelivery).where(NotificationDelivery.to_address == "real.mail@tu.edu"))
    assert d.body is None and d.status == "sent"  # the code/link isn't kept at rest
    # In-app notifications sent by email carry their text from the notification.
    n = controllers.notify(db, world.student, "grade_posted", {"title": "Lab 1", "course": "CSE470"})
    assert n is not None
    for dd in db.scalars(select(NotificationDelivery).where(NotificationDelivery.notification_id == n.id)):
        email_service.deliver(db, dd)
    assert any(b == "Your grade for Lab 1 in CSE470 is available." for _, _, b in prov.sent)
    # A queued security email with no retained text fails instead of sending an empty message.
    orphan = NotificationDelivery(
        user_id=world.student.id,
        channel="email",
        provider="test-real",
        simulated=False,
        to_address=world.student.email,
        subject="Your sign-in code",
        body=None,
        status="queued",
        idempotency_key="orphan-test",
    )
    db.add(orphan)
    db.flush()
    n_sent = len(prov.sent)
    email_service.deliver(db, orphan)
    assert orphan.status == "failed" and len(prov.sent) == n_sent
