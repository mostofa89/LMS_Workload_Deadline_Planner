"""ANA-* / AUD-* / AI-*: analytics formulas, filters, denominators, prior
period, suppression, exports match on-screen, export audit; audit events and
redaction; AI scoping, validation, fallback."""

from __future__ import annotations

import io
import json
import logging
from datetime import timedelta

import pytest
import time_machine
from openpyxl import load_workbook
from sqlalchemy import select

from app.models import AIUsageLog, AuditEvent, UserPreferences
from app.utils import JsonFormatter, redact, utcnow
from controllers import providers
from controllers.controller_support import record
from tests.factories import make_assessment, request_extension

API = "/api/v1"


def seed_submissions(client, world, db):
    """12 students; A due 3 days ago: 8 on time, 2 late, 2 missing."""
    now = utcnow()
    a = make_assessment(db, world.s1, due=now - timedelta(days=3), title="Design doc")
    with time_machine.travel(a.due_at - timedelta(hours=5), tick=False):
        for st in world.students[:8]:
            assert (
                client.post(f"{API}/assessments/{a.id}/submission", headers=world.h(st), json={"body": "x"}).status_code
                == 201
            )
    with time_machine.travel(a.due_at + timedelta(hours=5), tick=False):
        for st in world.students[8:10]:
            assert client.post(f"{API}/assessments/{a.id}/submission", headers=world.h(st), json={"body": "x"}).json()[
                "is_late"
            ]
    return a


# ANA-01 formulas, numerators and denominators
def test_overview_rates_show_numerator_denominator_cohort(client, world, db):
    seed_submissions(client, world, db)
    r = client.get(
        f"{API}/analytics/overview", headers=world.h(world.instructor), params={"section_id": str(world.s1.id)}
    ).json()
    cur = r["current"]
    assert cur["cohort_size"] == 12 and cur["due_items"] == 12 and cur["suppressed"] is False
    assert cur["rates"]["on_time_rate"] == {"numerator": 8, "denominator": 12, "value": round(8 / 12, 4)}
    assert cur["rates"]["late_rate"]["numerator"] == 2 and cur["rates"]["missing_rate"]["numerator"] == 2
    assert cur["submission_lead_hours"]["median"] == pytest.approx(5.0)
    # Empty prior window: cohort 0 < 10, so it's suppressed and no change is claimed.
    assert r["prior"]["cohort_size"] == 0 and r["prior"]["suppressed"] is True
    assert r["change_vs_prior"]["on_time_rate"] is None
    assert r["freshness"] == "live" and r["timezone"] == "Asia/Dhaka"


def test_filters_and_scope_apply(client, world, db):
    seed_submissions(client, world, db)
    h = world.h(world.instructor2)  # teaches s2 only
    r = client.get(f"{API}/analytics/overview", headers=h).json()
    assert r["current"]["cohort_size"] == 0
    r = client.get(f"{API}/analytics/overview", headers=world.h(world.instructor), params={"status": "late"}).json()
    assert r["current"]["due_items"] is None or r["current"]["counts"] is None or r["current"]["counts"]["late"] == 2
    assert client.get(f"{API}/analytics/overview", headers=world.h(world.student)).status_code == 403


def test_small_cohort_suppression(client, world, db):
    seed_submissions(client, world, db)
    client.put(f"{API}/admin/settings/analytics.min_cohort_size", headers=world.h(world.admin), json={"value": 20})
    cur = client.get(f"{API}/analytics/overview", headers=world.h(world.instructor)).json()["current"]
    assert cur["suppressed"] is True and cur["rates"]["on_time_rate"]["value"] is None and cur["counts"] is None


def test_metric_definitions_are_documented(client, world):
    defs = client.get(f"{API}/analytics/metrics", headers=world.h(world.student)).json()
    keys = {d["key"] for d in defs}
    assert {"on_time_rate", "late_rate", "missing_rate", "extension_turnaround_hours"} <= keys
    assert all(d["formula"] and d["denominator"] and d["exclusions"] for d in defs)


# ANA-02 export matches on-screen values and is audited
def test_excel_export_matches_dashboard_and_is_audited(client, world, db):
    seed_submissions(client, world, db)
    h = world.h(world.instructor)
    today = utcnow().date()
    params = {"date_from": (today - timedelta(days=28)).isoformat(), "date_to": (today + timedelta(days=1)).isoformat()}
    screen = client.get(f"{API}/analytics/overview", headers=h, params=params).json()
    r = client.post(f"{API}/reports", headers=h, json={"kind": "late_submissions", "file_format": "xlsx", **params})
    assert r.status_code == 202
    rep = client.get(f"{API}/reports/{r.json()['id']}", headers=h).json()
    assert rep["status"] == "ready", rep
    f = client.get(f"{API}/reports/{rep['id']}/download", headers=h)
    wb = load_workbook(io.BytesIO(f.content))
    rows = list(wb["Report"].iter_rows(values_only=True))[1:]
    assert len(rows) == screen["current"]["counts"]["late"] == 2
    assert "About" in wb.sheetnames
    actions = {e.action for e in db.scalars(select(AuditEvent).where(AuditEvent.category == "export"))}
    assert {"export.report_requested", "export.report_downloaded"} <= actions
    # Someone else's export: 404, so its existence isn't revealed.
    assert client.get(f"{API}/reports/{rep['id']}/download", headers=world.h(world.instructor2)).status_code == 404


def test_pdf_export_and_extension_history_excludes_reasons(client, world, db):
    a = seed_submissions(client, world, db)
    a2 = make_assessment(db, world.s1, due=utcnow() + timedelta(days=3))
    request_extension(client, world.h(world.student), a2, "Private family matter", a2.due_at + timedelta(days=1))
    h = world.h(world.instructor)
    today = utcnow().date()
    body = {"date_from": (today - timedelta(days=28)).isoformat(), "date_to": (today + timedelta(days=1)).isoformat()}
    r = client.post(
        f"{API}/reports", headers=h, json={"kind": "extension_history", "file_format": "xlsx", **body}
    ).json()
    wb = load_workbook(io.BytesIO(client.get(f"{API}/reports/{r['id']}/download", headers=h).content))
    assert "Private family matter" not in json.dumps(
        [list(x) for x in wb["Report"].iter_rows(values_only=True)], default=str
    )
    r = client.post(f"{API}/reports", headers=h, json={"kind": "deadlines", "file_format": "pdf", **body}).json()
    pdf = client.get(f"{API}/reports/{r['id']}/download", headers=h)
    assert pdf.content.startswith(b"%PDF")
    _ = a


def test_risk_list_explains_reasons_and_is_audited(client, world, db):
    seed_submissions(client, world, db)
    r = client.get(f"{API}/analytics/risk", headers=world.h(world.instructor)).json()
    flagged = {s["student_id"]: s for s in r["students"]}
    missing_student = world.students[10]
    assert flagged[str(missing_student.id)]["reasons"][0]["code"] == "MISSING"
    assert flagged[str(missing_student.id)]["support_actions"]
    assert "human review" in r["disclaimer"]
    assert db.scalar(select(AuditEvent).where(AuditEvent.action == "read.risk_list"))
    assert client.get(f"{API}/analytics/risk", headers=world.h(world.dept_head)).status_code == 403


# AUD-01 redaction and minimal views
def test_audit_metadata_and_logs_redact_secrets(db, world):
    ev = record(
        db,
        "test.event",
        category="security",
        meta={
            "password": "hunter2",
            "nested": {"refresh_token": "abc", "ok": 1},
            "otp": "123456",
            "note": "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcdefghijklmno",
        },
    )
    db.flush()
    assert ev.meta["password"] == "[REDACTED]" and ev.meta["nested"]["refresh_token"] == "[REDACTED]"
    assert ev.meta["otp"] == "[REDACTED]" and ev.meta["nested"]["ok"] == 1
    assert "eyJ" not in ev.meta["note"]
    rec = logging.makeLogRecord({"msg": "login", "password": "p", "authorization": "Bearer x.y.z"})
    out = json.loads(JsonFormatter().format(rec))
    assert out["password"] == "[REDACTED]" and out["authorization"] == "[REDACTED]"
    assert redact({"course_code": "CSE470"})["course_code"] == "CSE470"


def test_config_change_is_audited_with_before_after(client, world, db):
    client.put(f"{API}/admin/settings/clash.window_hours", headers=world.h(world.admin), json={"value": 36})
    ev = db.scalar(select(AuditEvent).where(AuditEvent.action == "config.setting_changed"))
    assert ev.meta == {"before": 24, "after": 36}
    full = client.get(f"{API}/audit", headers=world.h(world.admin), params={"category": "config"}).json()["items"]
    assert full and full[0]["meta"] is not None
    assert client.get(f"{API}/audit", headers=world.h(world.instructor)).status_code == 403


def test_login_failures_are_audited_without_passwords(client, world, db):
    client.post(f"{API}/auth/login", json={"email": world.student.email, "password": "Wrong-password-55"})
    ev = db.scalar(select(AuditEvent).where(AuditEvent.action == "auth.login_failed"))
    assert ev and "Wrong-password-55" not in json.dumps(ev.meta) and "Wrong-password-55" not in ev.summary


# AI-01 boundaries
class FakeProvider:
    name = "fake"

    def __init__(self, reply: str | Exception) -> None:
        self.reply = reply
        self.payloads: list[dict] = []

    def complete(self, system, payload):
        self.payloads.append(payload)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


@pytest.fixture()
def ai_on(client, world, db, monkeypatch):
    client.put(f"{API}/admin/settings/providers.enabled", headers=world.h(world.admin), json={"value": True})
    db.get(UserPreferences, world.student.id).ai_opt_in = True
    db.flush()
    return monkeypatch


def test_ai_disabled_by_default_uses_rule_based(client, world, db):
    r = client.post(f"{API}/ai/workload-summary", headers=world.h(world.student)).json()
    assert r["source"] == "rule_based" and r["fallback_reason"] == "disabled_by_institution"
    assert "Suggestion" in r["label"]
    log = db.scalar(select(AIUsageLog))
    assert log.used_fallback and log.fields_sent == ""


def test_ai_valid_output_minimized_payload(client, world, db, ai_on):
    make_assessment(db, world.s1, effort=4, due=utcnow() + timedelta(days=2), title="Report")
    fake = FakeProvider('{"summary": "Plan two sessions.", "tips": ["Start Report today"]}')
    ai_on.setattr(ai, "_override", fake)
    r = client.post(f"{API}/ai/workload-summary", headers=world.h(world.student)).json()
    assert r["source"] == "ai" and r["tips"] == ["Start Report today"]
    sent = json.dumps(fake.payloads[0])
    assert world.student.email not in sent and world.student.full_name not in sent and str(world.student.id) not in sent
    assert set(fake.payloads[0]) == {"week_level", "week_hours", "available_hours", "upcoming"}


@pytest.mark.parametrize(
    "reply,reason",
    [
        ("not json at all", "malformed_output"),
        ('{"summary": ""}', "malformed_output"),
        ('{"summary": "ok", "tips": ["1","2","3","4","5","6"]}', "malformed_output"),
        (providers.ProviderUnavailable("down"), "provider_unavailable"),
        (TimeoutError(), "timeout"),
    ],
)
def test_ai_falls_back_on_bad_output_or_outage(client, world, db, ai_on, reply, reason):
    ai_on.setattr(ai, "_override", FakeProvider(reply))
    r = client.post(f"{API}/ai/workload-summary", headers=world.h(world.student)).json()
    assert r["source"] == "rule_based" and r["fallback_reason"] == reason and r["summary"]


def test_ai_requires_user_opt_in(client, world, db, monkeypatch):
    client.put(f"{API}/admin/settings/providers.enabled", headers=world.h(world.admin), json={"value": True})
    monkeypatch.setattr(ai, "_override", FakeProvider('{"summary": "x"}'))
    r = client.post(f"{API}/ai/workload-summary", headers=world.h(world.student)).json()
    assert r["fallback_reason"] == "user_not_opted_in"
    assert client.post(f"{API}/ai/workload-summary", headers=world.h(world.instructor)).status_code == 403
