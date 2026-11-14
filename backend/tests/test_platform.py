"""SEC-* / INT-* / COL-* / MIG-* / API-* / E2E-*: security headers and input
handling, files, calendar sync, collaboration, migrations, contract, and
end-to-end role flows."""

from __future__ import annotations

from datetime import timedelta

import pyotp
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.controllers.ics import build_ics
from app.controllers.providers.calendar import SimulatedCalendarProvider
from app.models.models import Notification
from app.utils import utcnow
from tests.factories import PASSWORD, make_assessment, request_extension, reschedule

API = "/api/v1"


# SEC-01 headers, CORS, size limit, error shape, request IDs
def test_security_headers_and_request_id(client, world):
    r = client.get(f"{API}/me", headers=world.h(world.student))
    for h in (
        "X-Content-Type-Options",
        "X-Frame-Options",
        "Referrer-Policy",
        "Content-Security-Policy",
        "X-Request-ID",
    ):
        assert h in r.headers
    assert r.headers["Cache-Control"] == "no-store"
    bad = client.get(f"{API}/me", headers={"X-Request-ID": "x" * 5 + "<script>"})
    assert "<" not in bad.headers["X-Request-ID"]


def test_cors_only_allows_configured_origins(client):
    ok = client.options(
        f"{API}/auth/login", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST"}
    )
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:5173"
    evil = client.options(
        f"{API}/auth/login", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"}
    )
    assert "access-control-allow-origin" not in evil.headers


def test_body_size_limit_and_validation_error_shape(client, world):
    r = client.post(
        f"{API}/auth/login",
        content=b"x",
        headers={"Content-Length": str(50 * 1024 * 1024), "Content-Type": "application/json"},
    )
    assert r.status_code == 413 and r.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"
    r = client.post(f"{API}/auth/login", json={"email": "nope"})
    err = r.json()["error"]
    assert r.status_code == 422 and err["code"] == "VALIDATION_FAILED" and err["request_id"]
    assert {f["field"] for f in err["details"]["fields"]} >= {"email", "password"}


def test_search_and_sort_inputs_are_safe(client, world, db):
    make_assessment(db, world.s1, title="Normal title")
    h = world.h(world.instructor)
    r = client.get(f"{API}/assessments", headers=h, params={"q": "%' OR 1=1 --"})
    assert r.status_code == 200 and r.json()["total"] == 0
    r = client.get(f"{API}/assessments", headers=h, params={"q": "%"})
    assert r.json()["total"] == 0  # wildcard escaped
    r = client.get(f"{API}/assessments", headers=h, params={"sort": "id;drop table users"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "INVALID_SORT"


def test_stored_text_is_returned_verbatim_not_rendered(client, world, db):
    a = make_assessment(db, world.s1)
    payload = "<img src=x onerror=alert(1)>"
    t = client.post(
        f"{API}/assessments/{a.id}/threads", headers=world.h(world.student), json={"title": payload, "body": payload}
    ).json()
    assert t["title"] == payload  # stored as text; the UI renders text nodes only


def test_internal_errors_do_not_leak_details(client, world, monkeypatch):
    from app.controllers import controllers as service

    monkeypatch.setattr(service, "dashboard", lambda *a, **k: 1 / 0)
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app, raise_server_exceptions=False) as c:
        c.app.dependency_overrides = client.app.dependency_overrides
        r = c.get(f"{API}/workload/dashboard", headers=world.h(world.student))
    assert r.status_code == 500
    assert "ZeroDivision" not in r.text and r.json()["error"]["code"] == "INTERNAL_ERROR"


# INT-01 files
def test_file_upload_validation_and_download_authorization(client, world, db):
    h = world.h(world.student)
    bad = client.post(
        f"{API}/files",
        headers=h,
        data={"purpose": "submission"},
        files={"file": ("x.exe", b"MZ\x90", "application/octet-stream")},
    )
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "FILE_TYPE_NOT_ALLOWED"
    fake = client.post(
        f"{API}/files",
        headers=h,
        data={"purpose": "submission"},
        files={"file": ("x.pdf", b"not a pdf", "application/pdf")},
    )
    assert fake.json()["error"]["code"] == "FILE_CONTENT_MISMATCH"
    ok = client.post(
        f"{API}/files",
        headers=h,
        data={"purpose": "submission"},
        files={"file": ("report.pdf", b"%PDF-1.4 test", "text/html")},
    ).json()
    assert ok["content_type"] == "application/pdf"  # server-assigned, client value ignored
    a = make_assessment(db, world.s1)
    client.post(f"{API}/assessments/{a.id}/submission", headers=h, json={"body": "", "file_id": ok["id"]})
    assert client.get(f"{API}/files/{ok['id']}", headers=world.h(world.instructor)).status_code == 200
    assert client.get(f"{API}/files/{ok['id']}", headers=world.h(world.students[1])).status_code == 404
    assert client.get(f"{API}/files/{ok['id']}", headers=world.h(world.instructor2)).status_code == 404
    other = client.post(
        f"{API}/files",
        headers=world.h(world.students[1]),
        data={"purpose": "submission"},
        files={"file": ("a.txt", b"hello", "text/plain")},
    ).json()
    r = client.post(
        f"{API}/assessments/{a.id}/submission", headers=world.h(world.students[2]), json={"file_id": other["id"]}
    )
    assert r.status_code == 422


# INT-02 calendar
def test_calendar_sync_create_update_cancel_without_duplicates(client, world, db):
    SimulatedCalendarProvider.calls = []
    a = make_assessment(db, world.s1)
    h = world.h(world.student)
    conn = client.post(
        f"{API}/calendar-connections", headers=h, json={"provider": "google", "authorization_code": "sim-code"}
    ).json()
    assert conn["simulated"] is True
    r1 = client.post(f"{API}/calendar-connections/{conn['id']}/sync", headers=h).json()
    r2 = client.post(f"{API}/calendar-connections/{conn['id']}/sync", headers=h).json()
    assert r1["created"] == 1 and r2 == {"simulated": True, "created": 0, "updated": 0, "canceled": 0}
    reschedule(client, world, a, days=1)
    assert client.post(f"{API}/calendar-connections/{conn['id']}/sync", headers=h).json()["updated"] == 1
    client.post(f"{API}/assessments/{a.id}/cancel", headers=world.h(world.instructor), json={"reason": "Course change"})
    assert client.post(f"{API}/calendar-connections/{conn['id']}/sync", headers=h).json()["canceled"] == 1
    rv = client.post(f"{API}/calendar-connections/{conn['id']}/revoke", headers=h).json()
    assert rv["status"] == "revoked"
    assert client.post(f"{API}/calendar-connections/{conn['id']}/sync", headers=h).json()["created"] == 0


def test_ics_export_escapes_and_folds():
    from datetime import UTC, datetime

    ev = {
        "source_type": "assessment",
        "source_id": "1",
        "title": "CSE470: Report, part 1; final",
        "start": datetime(2026, 11, 20, 11, 30, tzinfo=UTC),
        "end": datetime(2026, 11, 20, 12, 0, tzinfo=UTC),
        "description": "x" * 200,
    }
    ics = build_ics([ev])
    assert "SUMMARY:CSE470: Report\\, part 1\\; final" in ics
    assert all(len(line.encode()) <= 75 for line in ics.split("\r\n"))
    assert "DTSTART:20261120T113000Z" in ics


def test_calendar_view_filters(client, world, db):
    make_assessment(db, world.s1, kind="exam", weight=30, title="Midterm")
    make_assessment(db, world.s2, kind="quiz", weight=2, title="Quiz 1")
    h = world.h(world.student)
    params = {"start": utcnow().isoformat(), "end": (utcnow() + timedelta(days=30)).isoformat()}
    ev = client.get(f"{API}/calendar", headers=h, params=params).json()
    assert {e["title"] for e in ev if e["source"] == "assessment"} == {"Midterm", "Quiz 1"}
    hi = client.get(f"{API}/calendar", headers=h, params={**params, "priority": "high"}).json()
    assert [e["title"] for e in hi] == ["Midterm"]
    r = client.get(f"{API}/calendar/export.ics", headers=h)
    assert r.headers["content-type"].startswith("text/calendar") and "Midterm" in r.text


# COL-01 collaboration
def test_kanban_board_cards_move_without_drag_and_feed_workload(client, world, db):
    h = world.h(world.student)
    mate = world.students[1]
    b = client.post(
        f"{API}/boards",
        headers=h,
        json={"section_id": str(world.s1.id), "name": "Team Alpha", "member_ids": [str(mate.id)]},
    ).json()
    assert [c["name"] for c in b["columns"]] == ["To do", "In progress", "Review", "Done"]
    todo, doing = b["columns"][0]["id"], b["columns"][1]["id"]
    card = client.post(
        f"{API}/boards/{b['id']}/cards",
        headers=h,
        json={
            "column_id": todo,
            "title": "Write tests",
            "due_at": (utcnow() + timedelta(days=2)).isoformat(),
            "effort_hours": 6,
            "assignee_ids": [str(mate.id)],
            "checklist": [{"text": "unit"}],
        },
    ).json()
    bad = client.post(
        f"{API}/boards/{b['id']}/cards",
        headers=h,
        json={"column_id": todo, "title": "x", "assignee_ids": [str(world.students[5].id)]},
    )
    assert bad.status_code == 422
    moved = client.post(f"{API}/cards/{card['id']}/move", headers=h, json={"column_id": doing, "position": 0}).json()
    assert moved["column_id"] == doing
    acts = client.get(f"{API}/cards/{card['id']}/activity", headers=h).json()
    assert [a["action"] for a in acts] == ["created", "moved"]
    w = client.get(f"{API}/workload/week", headers=world.h(mate)).json()
    assert w["hours"] > 0  # card deadline feeds the assignee's workload
    outsider = world.h(world.students[6])
    assert client.get(f"{API}/boards/{b['id']}", headers=outsider).status_code == 404
    r = client.put(f"{API}/boards/{b['id']}/columns", headers=h, json={"columns": [{"id": todo, "name": "Backlog"}]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "COLUMN_NOT_EMPTY"


def test_announcements_scope_and_schedule(client, world, db):
    h = world.h(world.instructor)
    now_a = client.post(
        f"{API}/announcements",
        headers=h,
        json={
            "scope_type": "section",
            "scope_id": str(world.s1.id),
            "title": "Room change",
            "body": "Lab moves to UB-305",
            "pinned": True,
        },
    ).json()
    later = client.post(
        f"{API}/announcements",
        headers=h,
        json={
            "scope_type": "section",
            "scope_id": str(world.s1.id),
            "title": "Exam info",
            "body": "Coming soon",
            "publish_at": (utcnow() + timedelta(days=2)).isoformat(),
        },
    ).json()
    assert later["scheduled"] is True
    seen = client.get(f"{API}/announcements", headers=world.h(world.student)).json()
    assert [a["title"] for a in seen] == ["Room change"]
    assert client.get(f"{API}/announcements", headers=world.h(world.other_student)).json() == []
    assert (
        client.post(
            f"{API}/announcements",
            headers=world.h(world.instructor),
            json={"scope_type": "section", "scope_id": str(world.s2.id), "title": "x", "body": "y"},
        ).status_code
        == 403
    )
    n = db.query(Notification).filter(Notification.kind == "announcement").count()
    assert n == 12
    _ = now_a


def test_discussion_mentions_accept_and_moderation(client, world, db):
    a = make_assessment(db, world.s1)
    s = world.h(world.student)
    t = client.post(f"{API}/assessments/{a.id}/threads", headers=s, json={"title": "Q1?", "body": "How long?"}).json()
    p1 = client.post(
        f"{API}/threads/{t['id']}/posts",
        headers=world.h(world.students[1]),
        json={"body": f"About 3 pages @{world.student.email} and @{world.other_student.email}"},
    ).json()
    mentions = db.query(Notification).filter(Notification.kind == "mention").all()
    assert [m.user_id for m in mentions] == [world.student.id]  # other_student can't see the assessment
    assert (
        client.post(
            f"{API}/threads/{t['id']}/accept", headers=world.h(world.students[2]), json={"post_id": p1["id"]}
        ).status_code
        == 403
    )
    assert client.post(f"{API}/threads/{t['id']}/accept", headers=s, json={"post_id": p1["id"]}).status_code == 200
    assert client.post(f"{API}/posts/{p1['id']}/hide", headers=s, json={"reason": "spam spam"}).status_code == 403
    assert (
        client.post(
            f"{API}/posts/{p1['id']}/hide", headers=world.h(world.instructor), json={"reason": "Off-topic content"}
        ).status_code
        == 200
    )
    view = client.get(f"{API}/threads/{t['id']}", headers=world.h(world.students[3])).json()
    assert view["posts"][0]["body"] == "This post was hidden by a moderator."


# MIG-01 migrations: empty and existing schema
def test_migrations_upgrade_from_existing_schema_and_downgrade(engine):
    from alembic import command

    from tests.conftest import alembic_cfg

    url = str(engine.url.set(database="postgres").render_as_string(hide_password=False))
    admin = create_engine(url, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text("DROP DATABASE IF EXISTS lms_mig_test"))
        c.execute(text("CREATE DATABASE lms_mig_test"))
    mig_url = str(engine.url.set(database="lms_mig_test").render_as_string(hide_password=False))
    cfg = alembic_cfg(mig_url)
    command.upgrade(cfg, "0001")  # existing (older) schema
    eng = create_engine(mig_url)
    with Session(eng) as s:
        s.execute(
            text(
                "INSERT INTO institutions (id, name, slug, timezone, created_at, updated_at) VALUES "
                "('00000000-0000-0000-0000-000000000001','U','u','UTC',now(),now())"
            )
        )
        s.execute(
            text(
                "INSERT INTO users (id, institution_id, email, full_name, status, timezone, locale, created_at, updated_at) "
                "VALUES ('00000000-0000-0000-0000-000000000002','00000000-0000-0000-0000-000000000001',"
                "'a@b.edu','A','active','UTC','en',now(),now())"
            )
        )
        s.execute(
            text(
                "INSERT INTO user_preferences (user_id, channels, events, digest, available_hours_per_week, "
                "daily_available_hours, study_block_minutes, study_days, study_window_start, study_window_end, "
                "advisor_visibility, created_at, updated_at) VALUES ('00000000-0000-0000-0000-000000000002',"
                "'{}','{}','none',20,4,60,'[0]','08:00','22:00','aggregate',now(),now())"
            )
        )
        s.commit()
    command.upgrade(cfg, "head")
    with eng.connect() as c:
        row = c.execute(text("SELECT leaderboard_opt_in, ai_opt_in FROM user_preferences")).one()
        assert row == (False, False)  # existing data preserved, safe defaults
    command.downgrade(cfg, "0001")
    command.upgrade(cfg, "head")
    eng.dispose()
    with admin.connect() as c:
        c.execute(text("DROP DATABASE lms_mig_test"))
    admin.dispose()


def test_models_match_migrations(engine):
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    import app.models.models  # noqa: F401
    from app.database import Base

    with engine.connect() as c:
        diff = compare_metadata(MigrationContext.configure(c, opts={"compare_type": True}), Base.metadata)
    assert diff == []


# API-01 contract
def test_openapi_contract(client):
    spec = client.get(f"{API}/openapi.json").json()
    assert spec["info"]["version"] == "1.0.0"
    assert all(p.startswith("/api/v1/") for p in spec["paths"])
    login = spec["paths"]["/api/v1/auth/login"]["post"]
    assert "LoginIn" in str(login["requestBody"]) and "LoginOut" in str(login["responses"]["200"])
    assert len(spec["paths"]) > 120


def test_health_and_readiness(client):
    assert client.get("/health").json() == {"status": "ok"}
    r = client.get("/ready")
    assert r.json()["checks"]["database"] == "ok"
    assert "lms_http_requests_total" in client.get("/metrics").text


# E2E-01 student + instructor flow through the API
def test_e2e_student_extension_to_grade(client, world, db, mfa_mandatory):
    a = make_assessment(db, world.s1, due=utcnow() + timedelta(days=1), title="Final report", weight=25)
    s = client.post(f"{API}/auth/login", json={"email": world.student.email, "password": PASSWORD}).json()
    sh = {"Authorization": f"Bearer {s['access_token']}"}
    dash = client.get(f"{API}/workload/dashboard", headers=sh).json()
    assert any(i["title"] == "Final report" for i in dash["next_7_days"])
    ext = request_extension(client, sh, a, "Hackathon travel this week", a.due_at + timedelta(days=2)).json()
    assert ext["status_label"] == "Extension requested"
    r = client.post(f"{API}/auth/login", json={"email": world.instructor.email, "password": PASSWORD}).json()
    tok = r["mfa_token"]
    secret = client.post(f"{API}/auth/mfa/enrollment/start", json={"mfa_token": tok}).json()["secret"]
    ih = {
        "Authorization": "Bearer "
        + client.post(
            f"{API}/auth/mfa/enrollment/confirm", json={"mfa_token": tok, "code": pyotp.TOTP(secret).now()}
        ).json()["access_token"]
    }
    queue = client.get(f"{API}/extensions", headers=ih, params={"scope": "review"}).json()["items"]
    assert queue[0]["id"] == ext["id"]
    client.post(f"{API}/extensions/{ext['id']}/decision", headers=ih, json={"action": "approve", "comment": "Enjoy it"})
    import time_machine

    with time_machine.travel(a.due_at + timedelta(days=1), tick=False):
        sh2 = world.h(world.student)
        sub = client.post(f"{API}/assessments/{a.id}/submission", headers=sh2, json={"body": "report"}).json()
        assert sub["is_late"] is False
        g = client.post(
            f"{API}/submissions/{sub['id']}/grade", headers=world.h(world.instructor), json={"raw_score": 88}
        )
        assert g.json()["adjusted_score"] == 88
        kinds = [n["kind"] for n in client.get(f"{API}/notifications", headers=sh2).json()["items"]]
    assert "extension_decision" in kinds and "grade_posted" in kinds


def test_e2e_admin_invites_user_who_sets_password(client, world, db):
    from app.models.models import NotificationDelivery

    ah = world.h(world.admin)
    u = client.post(
        f"{API}/users",
        headers=ah,
        json={
            "email": "new.student@campus-test.edu",
            "full_name": "New Student",
            "role_key": "student",
            "timezone": "Asia/Dhaka",
        },
    ).json()
    assert u["roles"] == ["student"]
    d = db.query(NotificationDelivery).filter(NotificationDelivery.to_address == "new.student@campus-test.edu").one()
    assert "verify-email#token=" in d.body
    token = d.body.split("#token=")[1].split()[0]
    # Unconfirmed invited account has no password and cannot sign in.
    r = client.post(f"{API}/auth/login", json={"email": "new.student@campus-test.edu", "password": "x" * 12})
    assert r.status_code == 401
    r = client.post(f"{API}/auth/email-verification/confirm", json={"token": token})
    assert r.status_code == 422 and r.json()["error"]["code"] == "PASSWORD_REQUIRED"
    assert (
        client.post(
            f"{API}/auth/email-verification/confirm", json={"token": token, "new_password": "Fresh-start-2026!"}
        ).status_code
        == 200
    )
    # Single use.
    assert client.post(f"{API}/auth/email-verification/confirm", json={"token": token}).status_code == 400
    r = client.post(f"{API}/auth/login", json={"email": "new.student@campus-test.edu", "password": "Fresh-start-2026!"})
    assert r.json()["status"] == "authenticated"
    assert (
        client.post(
            f"{API}/users", headers=ah, json={"email": "new.student@campus-test.edu", "full_name": "Dup"}
        ).status_code
        == 409
    )


def test_registrar_sees_institution_exam_calendar_only(client, world, db):
    make_assessment(db, world.s3, kind="exam", weight=40, title="Circuits final")
    make_assessment(db, world.s1, kind="quiz", weight=2, title="Quiz 9")
    params = {"start": utcnow().isoformat(), "end": (utcnow() + timedelta(days=30)).isoformat()}
    ev = client.get(f"{API}/calendar", headers=world.h(world.registrar), params=params).json()
    assert [e["title"] for e in ev] == ["Circuits final"]


# SEC-TEST-RL request-volume rate limiting: API flood, auth flood, inbox spam via
# reset/verification; 429 has Retry-After and the standard error shape; unknown
# addresses are limited identically (no enumeration); fails open without Redis.
def test_rate_limits(client, world, monkeypatch):
    from app import middleware as ratelimit
    from app.config import get_settings
    from app.controllers.tasks import redis_conn

    s = get_settings()
    for k in redis_conn().scan_iter("lms:rl:*"):
        redis_conn().delete(k)
    monkeypatch.setattr(s, "rate_limit_enabled", True)
    monkeypatch.setattr(s, "rate_limit_api_per_minute", 5)
    monkeypatch.setattr(s, "rate_limit_auth_per_minute", 100)
    monkeypatch.setattr(s, "rate_limit_email_per_address", 2)
    monkeypatch.setattr(s, "rate_limit_email_per_ip", 100)
    try:
        h = world.h(world.student)
        codes = [client.get(f"{API}/me", headers=h).status_code for _ in range(7)]
        assert codes[:5] == [200] * 5 and codes[5:] == [429, 429]
        r = client.get(f"{API}/me", headers=h)
        assert r.status_code == 429 and int(r.headers["Retry-After"]) >= 1
        assert r.json()["error"]["code"] == "TOO_MANY_REQUESTS" and r.headers.get("x-request-id")
        # Another user's token has its own bucket.
        assert client.get(f"{API}/me", headers=world.h(world.instructor)).status_code == 200

        monkeypatch.setattr(s, "rate_limit_api_per_minute", 1000)
        for k in redis_conn().scan_iter("lms:rl:*"):
            redis_conn().delete(k)
        known, unknown = world.student.email, "nobody-here@example.edu"
        for email in (known, unknown):
            got = [
                client.post(f"{API}/auth/password-reset/request", json={"email": email}).status_code for _ in range(2)
            ]
            assert got == [202, 202]
        third = [client.post(f"{API}/auth/password-reset/request", json={"email": e}) for e in (known, unknown)]
        assert [t.status_code for t in third] == [429, 429]  # identical for known and unknown
        assert third[0].json()["error"]["message"] == third[1].json()["error"]["message"]
        assert client.post(f"{API}/auth/email-verification/resend", json={"email": known}).status_code == 429

        for k in redis_conn().scan_iter("lms:rl:*"):
            redis_conn().delete(k)
        monkeypatch.setattr(s, "rate_limit_auth_per_minute", 3)
        bad = {"email": "x@example.edu", "password": "wrong-password-1"}
        auth_codes = [client.post(f"{API}/auth/login", json=bad).status_code for _ in range(4)]
        assert auth_codes == [401, 401, 401, 429]

        # Redis down -> fail open (failure-based throttling still protects login).
        def boom():
            raise ConnectionError("redis down")

        monkeypatch.setattr("app.controllers.tasks.redis_conn", boom)
        assert ratelimit.hit("api", "x", 1, 60) is None
    finally:
        for k in redis_conn().scan_iter("lms:rl:*"):
            redis_conn().delete(k)


# CFG-TEST-001 production refuses to start with placeholder/weak secrets, insecure
# cookies or wildcard origins; strong settings boot.
def test_production_config_refuses_unsafe_settings():
    import pytest
    from cryptography.fernet import Fernet
    from pydantic import ValidationError

    from app.config import Settings

    strong = {
        "env": "production",
        "jwt_secret": "j" * 20 + "Q9x2LmZ4pR7tV1wY8sK3nB6c",
        "token_pepper": "p" * 20 + "H5gT2kW9mN4xR7vB1qZ8cL3s",
        "encryption_key": Fernet.generate_key().decode(),
        "cookie_secure": True,
        "allowed_origins": ["https://planner.example.edu"],
    }
    Settings(**strong)  # boots
    for bad in (
        {"jwt_secret": "change-me-jwt-secret-at-least-32-chars"},
        {"token_pepper": "short"},
        {"cookie_secure": False},
        {"allowed_origins": ["*"]},
    ):
        with pytest.raises(ValidationError, match="Refusing to start in production"):
            Settings(**{**strong, **bad})
