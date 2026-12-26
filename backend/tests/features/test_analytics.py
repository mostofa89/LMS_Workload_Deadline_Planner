"""Alerts, analytics, early warning and reports (features 18, 21, 22 and 23)."""

from __future__ import annotations

import io
from contextlib import contextmanager
from datetime import timedelta

import pytest
from openpyxl import load_workbook
from sqlalchemy import select

from app import database
from app.config import get_settings
from app.controllers.escalations import run_escalations
from app.controllers.report_exports import to_xlsx
from app.controllers.risk import advisor_risk_review
from app.database import utcnow
from app.models import EscalationAlert, Record, Submission, UserPreferences
from tests.features.conftest import API, make_assessment, make_user


@pytest.fixture(autouse=True)
def reports_are_built_here(db, monkeypatch, tmp_path):
    """The background work uses the test's own transaction and folder."""

    @contextmanager
    def shared():
        yield db

    monkeypatch.setattr(database, "SessionLocal", shared)
    monkeypatch.setattr(get_settings(), "upload_dir", str(tmp_path))


def test_repeated_misses_escalate(client, world, db):
    for d in (2, 4, 6):
        make_assessment(db, world.s1, due=utcnow() - timedelta(days=d))
    assert run_escalations(db) > 0
    run_escalations(db)  # idempotent: nothing new
    mine = client.get(f"{API}/alerts", headers=world.h(world.instructor)).json()
    repeated = next(a for a in mine if a["rule_key"] == "repeated_missed")
    assert client.get(f"{API}/alerts", headers=world.h(world.instructor2)).json() == []
    ack = client.post(f"{API}/alerts/{repeated['id']}/acknowledge", headers=world.h(world.instructor)).json()
    assert ack["status"] == "acknowledged"
    assert (
        client.post(f"{API}/alerts/{repeated['id']}/acknowledge", headers=world.h(world.instructor2)).status_code == 404
    )
    advisor_alerts = client.get(f"{API}/alerts", headers=world.h(world.advisor)).json()
    assert {a["rule_key"] for a in advisor_alerts} >= {"repeated_missed"}


def test_submission_analytics_and_suppression(client, world, db):
    a = make_assessment(db, world.s1, due=utcnow() - timedelta(days=1))
    for s in world.students[:6]:
        db.add(
            Submission(
                assessment_id=a.id,
                student_id=s.id,
                submitted_at=utcnow() - timedelta(days=2),
                effective_due_at=a.due_at,
                is_late=False,
            )
        )
    db.flush()
    out = client.get(f"{API}/app/analytics/submissions", headers=world.h(world.instructor)).json()
    assert (
        out["suppressed"] is False
        and out["cohortSize"] == 12
        and out["onTimeRate"] == 50.0
        and out["missingRate"] == 50.0
    )
    assert (
        client.get(f"{API}/app/analytics/submissions", headers=world.h(world.instructor2)).json()["suppressed"] is True
    )
    assert client.get(f"{API}/app/analytics/submissions", headers=world.h(world.student)).status_code == 403
    dept = client.get(f"{API}/app/analytics/department", headers=world.h(world.dept_head)).json()
    assert {d["code"] for d in dept} == {"CSE470", "CSE422"}


def test_student_activity(client, world, db):
    a = make_assessment(db, world.s1, title="Done")
    h = world.h(world.student)
    client.post(f"{API}/app/assignments/{a.id}/submit", headers=h, json={"note": "x"})
    client.post(f"{API}/app/timer-sessions", headers=h, json={"taskId": str(a.id), "minutes": 90, "mode": "focus"})
    assert sum(d["hours"] for d in client.get(f"{API}/app/analytics/study-hours", headers=h).json()) == 1.5
    months = client.get(f"{API}/app/analytics/monthly-activity", headers=h).json()
    assert len(months) == 6 and months[-1]["tasks"] == 1
    assert client.get(f"{API}/app/activity/recent", headers=h).json()[0]["title"] == "Submitted Done"


def test_at_risk_list_and_distribution(client, world, db):
    for d in (1, 3, 5):
        make_assessment(db, world.s1, due=utcnow() - timedelta(days=d))
    rows = client.get(f"{API}/app/students-at-risk", headers=world.h(world.instructor)).json()
    assert len(rows) == 12 and rows[0]["riskLevel"] == "critical" and rows[0]["missedDeadlines"] == 3
    assert rows[0]["riskSource"] == "rules" and len(rows[0]["gpaTrend"]) == 6
    assert db.scalar(select(Record).where(Record.action == "read.risk_list")) is not None
    dist = {
        r["level"]: r["count"]
        for r in client.get(f"{API}/app/analytics/risk-distribution", headers=world.h(world.dept_head)).json()
    }
    assert dist["Critical"] == 12
    assert (
        client.get(f"{API}/app/students-at-risk", headers=world.h(world.dept_head)).json()["code"] == "AGGREGATE_ONLY"
    )
    # The built-in advisor role holds risk.read at institution scope (unchanged from the previous backend).
    advisees = client.get(f"{API}/app/students-at-risk", headers=world.h(world.advisor)).json()
    assert "Student 00" in [r["name"] for r in advisees]


def _period():
    today = utcnow().date()
    return {"date_from": (today - timedelta(days=30)).isoformat(), "date_to": (today + timedelta(days=1)).isoformat()}


def test_report_export_builds_and_downloads(client, world, db):
    make_assessment(db, world.s1, due=utcnow() - timedelta(days=2), title="Old")
    h = world.h(world.instructor)
    for fmt in ("xlsx", "pdf"):
        r = client.post(f"{API}/reports", headers=h, json={"kind": "deadlines", "file_format": fmt, **_period()})
        assert r.status_code == 202, r.text
    rows = client.get(f"{API}/reports", headers=h).json()
    assert {x["status"] for x in rows} == {"ready"} and {x["row_count"] for x in rows} == {1}
    xlsx = next(x for x in rows if x["file_format"] == "xlsx")
    download = client.get(f"{API}/reports/{xlsx['id']}/download", headers=world.h(world.instructor))
    assert download.status_code == 200 and download.content[:2] == b"PK"
    assert client.get(f"{API}/reports/{xlsx['id']}/download", headers=world.h(world.coordinator)).status_code == 404
    denied = client.post(
        f"{API}/reports",
        headers=world.h(world.student),
        json={"kind": "deadlines", "file_format": "pdf", **_period()},
    )
    assert denied.status_code == 403


def test_student_progress_report_for_advisor(client, world, db):
    db.get(UserPreferences, world.student.id).advisor_visibility = "detail"
    db.flush()
    h = world.h(world.advisor)
    assert [s["name"] for s in client.get(f"{API}/reports/students", headers=h).json()] == ["Student 00"]
    r = client.post(
        f"{API}/reports",
        headers=h,
        json={"kind": "student_progress", "file_format": "xlsx", "student_id": str(world.student.id), **_period()},
    )
    assert r.status_code == 202
    assert client.get(f"{API}/reports", headers=h).json()[0]["status"] == "ready"
    other = client.post(
        f"{API}/reports",
        headers=h,
        json={"kind": "student_progress", "file_format": "xlsx", "student_id": str(world.students[1].id), **_period()},
    )
    assert other.status_code == 403


def test_another_institution_sees_no_alert_report_or_number(client, world, db):
    for days in (1, 3, 5):
        make_assessment(db, world.s1, due=utcnow() - timedelta(days=days))
    run_escalations(db)
    alert = db.scalars(select(EscalationAlert)).first()
    asked = {"kind": "deadlines", "file_format": "xlsx", "section_id": str(world.s1.id), **_period()}
    own = client.post(f"{API}/reports", headers=world.h(world.instructor), json=asked).json()
    outsider = make_user(db, world.inst2, "Other Admin", "admin", "institution", world.inst2.id)
    h = world.h(outsider)
    assert client.get(f"{API}/alerts", headers=h).json() == []
    assert client.post(f"{API}/alerts/{alert.id}/acknowledge", headers=h).status_code == 404
    assert client.get(f"{API}/reports/{own['id']}/download", headers=h).status_code == 404
    client.post(f"{API}/reports", headers=h, json=asked)
    assert [r["row_count"] for r in client.get(f"{API}/reports", headers=h).json()] == [0]
    assert client.get(f"{API}/app/students-at-risk", headers=h).json() == []
    assert client.get(f"{API}/app/analytics/submissions", headers=h).json()["cohortSize"] == 0


def test_a_title_that_looks_like_a_formula_stays_text(world):
    data = to_xlsx("Report", ["Title"], [["=1+1"]], {})
    cell = load_workbook(io.BytesIO(data)).active["A2"]
    assert (cell.value, cell.data_type) == ("=1+1", "s")


def test_advisors_hear_once_a_week_how_many_students_need_them(client, world, db):
    for days in (1, 3, 5):
        make_assessment(db, world.s1, due=utcnow() - timedelta(days=days))
    assert (advisor_risk_review(db), advisor_risk_review(db)) == (1, 0)
