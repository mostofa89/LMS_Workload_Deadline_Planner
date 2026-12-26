"""The workload of a student and of the students of a section, and clashes (features 11, 12 and 13)."""

from __future__ import annotations

from datetime import timedelta

from app.controllers.balancing import term_clash_pass
from app.database import utcnow
from tests.features.conftest import API, make_assessment


def test_workload_by_course(client, world, db):
    make_assessment(db, world.s1, effort=6)
    make_assessment(db, world.s2, effort=2)
    rows = client.get(f"{API}/app/workload/by-course", headers=world.h(world.student)).json()
    assert [(r["courseCode"], r["estimatedHours"]) for r in rows] == [("CSE470", 6.0), ("CSE422", 2.0)]
    assert rows[0]["percentage"] == 75.0
    assert client.get(f"{API}/app/workload/by-course", headers=world.h(world.registrar)).status_code == 403


def test_workload_cells_week_and_month(client, world, db):
    make_assessment(db, world.s1, effort=14, due=utcnow() + timedelta(days=3), title="Big")
    cells = client.get(f"{API}/app/workload/cells", headers=world.h(world.student)).json()
    assert len(cells) == 28 and sum(c["hours"] for c in cells) > 5
    assert any("Big" in c["deadlines"] for c in cells)
    week = client.get(f"{API}/app/workload/week", headers=world.h(world.student)).json()
    assert week["students"] == 1 and len(week["days"]) == 7
    month = client.get(f"{API}/app/workload/calendar?month={utcnow():%Y-%m}", headers=world.h(world.student)).json()
    assert month["month"] == f"{utcnow():%Y-%m}"
    assert client.get(f"{API}/app/workload/calendar?month=2026-13", headers=world.h(world.student)).status_code == 400
    yearly = client.get(f"{API}/app/workload/monthly", headers=world.h(world.instructor)).json()
    assert yearly["students"] == 12 and len(yearly["rows"][0]["hours"]) == 12


def test_coordinator_views(client, world, db):
    make_assessment(db, world.s1, kind="quiz", due=utcnow() + timedelta(days=1))
    h = world.h(world.coordinator)
    heat = client.get(f"{API}/app/coordinator/heatmap", headers=h).json()
    assert {r["course"] for r in heat} == {"CSE470", "CSE422"}
    assert sum(sum(r["months"]) for r in heat) == 1
    cal = client.get(f"{API}/app/coordinator/calendar", headers=h).json()
    assert len(cal["days"]) >= 28
    dist = client.get(f"{API}/app/coordinator/deadline-distribution", headers=h).json()
    assert len(dist) == 8 and sum(w["quizzes"] for w in dist) == 1
    assert client.get(f"{API}/app/coordinator/heatmap", headers=world.h(world.student)).status_code == 403


def test_student_clash_alerts(client, world, db):
    due = utcnow() + timedelta(days=5)
    make_assessment(db, world.s1, kind="exam", weight=30, due=due, effort=30)
    make_assessment(db, world.s2, kind="exam", weight=30, due=due + timedelta(hours=3), effort=30)
    alerts = client.get(f"{API}/app/workload/clashes", headers=world.h(world.student)).json()
    kinds = {a["type"] for a in alerts}
    assert "exam_clash" in kinds and ({"excessive_workload", "major_assessments_week"} & kinds)


def test_term_clash_pass_feeds_staff_alerts(client, world, db):
    due = utcnow() + timedelta(days=6)
    make_assessment(db, world.s1, kind="exam", weight=30, due=due)
    make_assessment(db, world.s2, kind="exam", weight=30, due=due + timedelta(hours=1))
    assert term_clash_pass(db, world.inst.id, "run-1") == 1
    assert term_clash_pass(db, world.inst.id, "run-1") == 0  # idempotent per run
    alerts = client.get(f"{API}/app/workload/clashes", headers=world.h(world.instructor)).json()
    assert alerts[0]["type"] == "exam_clash" and "12 students" in alerts[0]["title"]
