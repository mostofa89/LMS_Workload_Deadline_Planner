"""Administrators sign in without a second factor; every other role keeps its rules."""

from __future__ import annotations

import time

import pytest
from sqlalchemy import delete, select

from app.config import get_settings
from app.controllers.controls import ensure_system_roles
from app.models import AuthSession, MfaFactor, Record, RecoveryCode, User, UserRole
from tests.test_auth import API, _bearer, _enroll_totp, _login, _signup
from tests.test_auth_sso_admin import _sim_callback

ADA = "ada@uni.edu"


@pytest.fixture
def ada(client, db, institution):
    """Signs Ada up with a role; returns a function that answers her next password sign-in."""

    def create(role):
        _signup(client, db, institution, email=ADA, role=role)
        return lambda: _login(client, email=ADA).json()

    return create


def _give(db, role):
    user = db.scalar(select(User).where(User.email == ADA))
    db.add(UserRole(user_id=user.id, role_id=ensure_system_roles(db)[role].id, scope_type="institution"))
    db.commit()


def _take(db, role):
    db.execute(delete(UserRole).where(UserRole.role_id == ensure_system_roles(db)[role].id))
    db.commit()


def test_admin_signs_in_with_password_only(client, db, ada):
    signed_in = ada("admin")()

    assert signed_in["status"] == "authenticated" and signed_in["access_token"]
    assert db.scalar(select(AuthSession)).mfa_verified is False
    assert db.scalar(select(Record).where(Record.action == "auth.mfa_skipped")).category == "security"
    status = client.get(f"{API}/mfa", headers=_bearer(signed_in["access_token"])).json()
    assert status["exempt"] is True and status["required_for_role"] is False


def test_admin_who_already_set_up_an_authenticator_is_not_asked_and_keeps_it(client, db, ada, monkeypatch):
    monkeypatch.setattr(get_settings(), "demo_mode", True)  # for the simulated provider
    sign_in = ada("admin")
    _enroll_totp(client, sign_in()["access_token"])

    assert sign_in()["status"] == "authenticated"
    assert _sim_callback(client, email=ADA).json()["status"] == "authenticated"  # Google or Apple
    assert db.scalar(select(MfaFactor)).confirmed_at is not None
    assert len(db.scalars(select(RecoveryCode)).all()) == 10


@pytest.mark.parametrize(
    "role", ["superadmin", "instructor", "support", "advisor", "department_head", "coordinator", "exam_controller"])
def test_other_staff_must_still_set_it_up(db, ada, role):
    assert ada(role)()["status"] == "mfa_enrollment_required"
    assert db.scalar(select(Record).where(Record.action == "auth.mfa_skipped")) is None


@pytest.mark.parametrize("role", ["student", "teaching_assistant", "registrar"])
def test_roles_without_the_requirement_are_unchanged(client, ada, role):
    signed_in = ada(role)()

    assert signed_in["status"] == "authenticated"
    assert "exempt" not in client.get(f"{API}/mfa", headers=_bearer(signed_in["access_token"])).json()


def test_an_admin_who_is_also_superadmin_keeps_two_step_verification(db, ada):
    sign_in = ada("admin")
    _give(db, "superadmin")

    assert sign_in()["status"] == "mfa_enrollment_required"


def test_removing_the_admin_role_brings_the_requirement_back(client, db, ada):
    sign_in = ada("instructor")
    _give(db, "admin")
    totp, _, _ = _enroll_totp(client, sign_in()["access_token"])

    _take(db, "admin")
    asked = sign_in()

    assert asked["status"] == "mfa_required"
    code = {"mfa_token": asked["mfa_token"], "method": "totp", "code": totp.at(time.time() + 30)}
    assert client.post(f"{API}/mfa/verify", json=code).status_code == 200  # the old authenticator still works


def test_the_exemption_can_be_switched_off(ada, monkeypatch):
    sign_in = ada("admin")
    monkeypatch.setattr(get_settings(), "mfa_exempt_roles", [])

    assert sign_in()["status"] == "mfa_enrollment_required"


def test_admin_passwords_are_still_checked_and_throttled(client, ada, monkeypatch):
    monkeypatch.setattr(get_settings(), "login_max_delay_seconds", 0)
    sign_in = ada("admin")

    wrong = [_login(client, email=ADA, password="Wrong-Password-1").json()["code"] for _ in range(12)]

    assert wrong[0] == "INVALID_CREDENTIALS"
    assert sign_in()["code"] == "ACCOUNT_TEMPORARILY_LOCKED"
