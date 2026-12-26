"""Email delivery with a real server set, with a broken one, and in production without one."""

from __future__ import annotations

import smtplib

import pytest

from app.config import get_settings
from app.controllers import notifications
from app.models import Record


@pytest.fixture
def server(monkeypatch):
    """A fake SMTP server: what it was told, in order. Set `server.broken` to refuse every message."""

    class Server:
        broken = False

        def __init__(self) -> None:
            self.log: list = []

        def connect(self, kind):
            def make(host, port, timeout, context=None):
                self.log.append((kind, host, port, timeout, "TLS" if context else "plain"))
                return self

            return make

        def __enter__(self):
            return self

        def __exit__(self, *_):
            self.log.append("quit")

        def ehlo(self):
            self.log.append("ehlo")

        def starttls(self, context):
            self.log.append("starttls")

        def login(self, user, password):
            self.log.append(("login", user, password))

        def send_message(self, message):
            if self.broken:
                raise smtplib.SMTPServerDisconnected("gone")
            self.log.append(message)

    fake = Server()
    monkeypatch.setattr(smtplib, "SMTP", fake.connect("SMTP"))
    monkeypatch.setattr(smtplib, "SMTP_SSL", fake.connect("SMTP_SSL"))
    monkeypatch.setattr(get_settings(), "smtp_host", "mail.example.com")
    return fake


def ask_for_a_reset(api, person):
    person("sam")
    assert api(None, "POST", "/auth/password-reset/request", json={"email": "sam@example.com"}).status_code == 202


@pytest.mark.parametrize("settings,expected", [
    ({}, [("SMTP", "mail.example.com", 587, 10, "plain"), "ehlo", "starttls"]),
    ({"smtp_starttls": False}, [("SMTP", "mail.example.com", 587, 10, "plain")]),
    ({"smtp_port": 465}, [("SMTP_SSL", "mail.example.com", 465, 10, "TLS")]),
    ({"smtp_port": 465, "smtp_user": "me", "smtp_password": "pw"},
     [("SMTP_SSL", "mail.example.com", 465, 10, "TLS"), ("login", "me", "pw")]),
])
def test_how_the_server_is_reached(api, person, server, monkeypatch, settings, expected):
    for name, value in settings.items():
        monkeypatch.setattr(get_settings(), name, value)
    ask_for_a_reset(api, person)
    assert server.log[:-2] == expected and server.log[-1] == "quit"
    assert not notifications.DEV_OUTBOX


def test_a_message(api, person, server):
    ask_for_a_reset(api, person)
    message = server.log[-2]
    text, html = [part.get_content() for part in message.iter_parts()]
    api.calls.clear()
    api.state["message"] = [{"from": message["From"], "to": message["To"], "subject": message["Subject"], "text": text, "html": html}]
    api.check("gaps_email_message")


def test_a_broken_server_does_not_break_the_request(api, person, server):
    server.broken = True
    ask_for_a_reset(api, person)
    api.check("gaps_email_broken_server")  # kept for developers, with the error


@pytest.mark.parametrize("host", ["mail.example.com", ""])
def test_a_failure_in_production_keeps_nothing(api, person, server, monkeypatch, db, host):
    server.broken = True
    monkeypatch.setattr(get_settings(), "env", "production")
    monkeypatch.setattr(get_settings(), "smtp_host", host)
    ask_for_a_reset(api, person)
    assert not notifications.DEV_OUTBOX
    assert [r.meta["delivered"] for r in db.query(Record).filter_by(action="email.failed")] == [False]
