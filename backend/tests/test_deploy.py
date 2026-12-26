import json
import os
import secrets
import subprocess
import sys
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app import models as m
from app.config import settings
from app.controllers import security
from app.deploy import FACULTY, SetupError, bootstrap
from tests.postgres import temporary_server


def credentials():
    return {"BOOTSTRAP_ADMIN_EMAIL": "owner@example.org", "BOOTSTRAP_ADMIN_PASSWORD": secrets.token_hex(24)}


def test_health(client):
    assert client.head("/health").status_code == 200
    assert client.get("/health").json() == {"status": "ok"}


def test_admin_only(db):
    bootstrap(db, credentials())
    db.flush()
    assert db.scalars(select(m.User)).one().roles[0].role.key == "admin"
    assert not db.scalar(select(m.Course.id))


def test_reject_reused_password(db):
    env = credentials()
    env["FACULTY_PASSWORDS"] = json.dumps(dict.fromkeys(FACULTY, env["BOOTSTRAP_ADMIN_PASSWORD"]))
    with pytest.raises(ValueError):
        bootstrap(db, env)
    assert not db.scalar(select(m.User.id))


def test_starts_without_first_run_settings(db, capsys):
    bootstrap(db, {})  # the site stays up, and the log says what to do
    assert not db.scalar(select(m.Institution.id))
    assert "BOOTSTRAP_ADMIN_EMAIL" in capsys.readouterr().out


@pytest.mark.parametrize("password", ["", "Short-Password-1", "a" * 30])
def test_weak_first_password(db, password):
    with pytest.raises(SetupError, match="BOOTSTRAP_ADMIN_PASSWORD: use at least 20 characters"):
        bootstrap(db, credentials() | {"BOOTSTRAP_ADMIN_PASSWORD": password})
    assert not db.scalar(select(m.User.id))


def test_the_first_admin_makes_a_key_and_a_student_signs_up(db, client):
    env = credentials()
    bootstrap(db, env)
    db.commit()
    signed_in = client.post("/api/v1/auth/login", json={"email": env["BOOTSTRAP_ADMIN_EMAIL"],
                                                        "password": env["BOOTSTRAP_ADMIN_PASSWORD"]}).json()
    made = client.post("/api/v1/app/registration-keys", headers={"Authorization": f"Bearer {signed_in['access_token']}"},
                       json={"role": "student", "note": ""})
    assert made.is_success, made.text
    student = {"full_name": "Amara Chen", "email": "amara@uni.edu", "password": "Correct-Horse-42",
               "account_type": "student", "registration_key": made.json()["key"]}
    assert client.post("/api/v1/auth/signup", json=student).status_code == 202
    again = client.post("/api/v1/auth/signup", json=student | {"email": "second@uni.edu"})
    assert "usage limit" in again.json()["error"]  # keys from the page work once
    anyone = student | {"email": "third@uni.edu", "registration_key": None,
                        "institution_id": str(db.scalar(select(m.Institution.id)))}
    assert client.post("/api/v1/auth/signup", json=anyone).status_code == 202
    assert client.post("/api/v1/auth/signup", json=anyone | {"account_type": "staff"}).status_code == 400


def test_render_start_twice(tmp_path):
    with temporary_server(tmp_path) as url:
        env = dict(os.environ, ENV="production", DEMO_MODE="false",
                   DATABASE_URL=url.replace("postgresql+psycopg:", "postgres:"),
                   FACULTY_PASSWORDS=json.dumps({r: secrets.token_hex(24) for r in FACULTY}), **credentials())
        engine = create_engine(url)
        for _ in range(2):
            subprocess.run([sys.executable, "-m", "app.deploy"], env=env,
                           cwd=Path(__file__).resolve().parents[1], check=True)
            with Session(engine) as db:
                assert len(db.scalars(select(m.User)).all()) == 1 + len(FACULTY)
                assert db.scalars(select(m.ProjectCard)).one().assignee_id
                assert len(db.scalars(select(m.Assessment)).all()) == 4
            for key in ("FACULTY_PASSWORDS", "BOOTSTRAP_ADMIN_EMAIL", "BOOTSTRAP_ADMIN_PASSWORD"):
                env.pop(key, None)
        engine.dispose()


def test_render_email(monkeypatch):
    monkeypatch.setattr(settings, "env", "production")
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.setattr(settings, "smtp_host", "unreachable.invalid")
    monkeypatch.setattr(security, "_send_by_smtp", lambda *_: pytest.fail("SMTP attempted"))
    args = ("recipient@example.org", "Test", "Text", "<p>Text</p>")
    assert not security.deliver_email(*args)
    monkeypatch.setattr(settings, "resend_api_key", SecretStr(secrets.token_hex(20)))

    def send(url, **kwargs):
        assert url == "https://api.resend.com/emails"
        assert kwargs["json"]["to"] == [args[0]]
        assert kwargs["timeout"] <= 5
        return httpx.Response(200)

    monkeypatch.setattr(httpx, "post", send)
    assert security.deliver_email(*args)
    monkeypatch.setattr(httpx, "post", lambda *a, **kw: httpx.Response(429))
    assert not security.deliver_email(*args)

    def timeout(*a, **kw):
        raise httpx.ReadTimeout("timeout")

    monkeypatch.setattr(httpx, "post", timeout)
    assert not security.deliver_email(*args)


def test_production_session_via_https_origin(db, client, monkeypatch):
    env = credentials()
    bootstrap(db, env)
    db.commit()
    monkeypatch.setattr(settings, "cookie_secure", True)
    monkeypatch.setattr(settings, "env", "production")
    client.base_url = httpx.URL("https://faculty.example.org")
    api = "/api/v1/auth"
    response = client.post(f"{api}/login", headers={"Origin": settings.public_app_url},
                           json={"email": env["BOOTSTRAP_ADMIN_EMAIL"], "password": env["BOOTSTRAP_ADMIN_PASSWORD"]})
    assert response.json()["status"] == "authenticated"
    assert response.headers["access-control-allow-origin"] == settings.public_app_url
    assert response.headers["cache-control"] == "private, no-store"
    assert all(c.secure and not c.domain_specified for c in client.cookies.jar)
    old = client.cookies["lms_refresh"]
    assert client.post(f"{api}/refresh", headers={"X-CSRF-Token": client.cookies["lms_csrf"]}).is_success
    assert old != client.cookies["lms_refresh"]
    blocked = client.get("/health", headers={"Origin": "https://untrusted.invalid"})
    assert "access-control-allow-origin" not in blocked.headers
