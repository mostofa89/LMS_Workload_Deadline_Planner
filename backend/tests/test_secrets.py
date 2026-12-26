"""The app runs only with its own secrets."""

from __future__ import annotations

from datetime import timedelta

import jwt
import pytest
from pydantic import ValidationError

from app.config import _PUBLISHED_JWT_SECRET, Settings, get_settings
from app.controllers.security import create_jwt_token


@pytest.mark.parametrize("name", ["JWT_SECRET", "ENCRYPTION_KEY"])
@pytest.mark.parametrize("value", [None, "", "too-short", _PUBLISHED_JWT_SECRET])
def test_the_app_refuses_a_missing_short_or_published_secret(monkeypatch, name, value):
    monkeypatch.delenv(name)
    if value is not None:
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("SMTP_PASSWORD", "another-secret")

    with pytest.raises(ValidationError) as refused:
        Settings(_env_file=None)

    assert name in str(refused.value).upper()
    assert "another-secret" not in str(refused.value) and "too-short" not in str(refused.value)


def test_a_sign_in_step_signed_with_the_published_secret_is_refused(client, account):
    sam = account("sam", "student")
    claims = jwt.decode(create_jwt_token(sam.id, "mfa_enroll", timedelta(minutes=5)),
                        get_settings().jwt_secret.get_secret_value(), algorithms=["HS256"],
                        audience=get_settings().jwt_audience)
    path = "/api/v1/auth/mfa/enrollment/start"

    forged = client.post(path, json={"mfa_token": jwt.encode(claims, _PUBLISHED_JWT_SECRET, algorithm="HS256")})

    assert (forged.status_code, forged.json()["code"]) == (401, "MFA_TOKEN_EXPIRED")
