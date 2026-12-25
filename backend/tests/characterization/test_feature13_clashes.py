"""Feature 13, deadline clashes and overloads: findings, suggestions, scans and the nightly worker."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select

from app import worker
from app.models import DeadlineScan, Institution, Term, UserPreferences
from tests.characterization.conftest import answer

CLASHES = "/workload/clashes"


@pytest.fixture
def busy(course, db):
    """An exam and a project on neighbouring days, a heavy essay, and work for the other section."""
    course.sync(course.task("Midterm", 9, 12, kind="exam"), course.task("Project", 10, 20, kind="project"),
                course.task("Essay", 10, 14), course.task("Talk", 10, 2, "B", "presentation"),
                course.task("Final", 41, 30, kind="exam"), course.task("Passed", -10, 40, kind="exam"))
    db.add(UserPreferences(user_id=course.bob.id, daily_available_hours=8, available_hours_per_week=60))
    db.commit()
    return course


def test_findings(api, busy):
    for who in (busy.alice, busy.bob, busy.cara, busy.admin):
        api(who, "GET", CLASHES)
    assert api(busy.alice, "GET", f"{CLASHES}?term_id={busy.term}").json() == api.calls[0]["body"]
    api.check("clashes")


@pytest.mark.parametrize("settings", [
    {"clash.window_hours": 1, "timezone": "Pacific/Kiritimati"},
    {"clash.window_hours": 72, "clash.major_types": ["assignment", "exam"], "clash.suggestion_days": 2},
    {"workload.spread_days": 1, "workload.daily_threshold_hours": 1.5, "workload.weekly_threshold_hours": 10},
])
def test_findings_follow_the_institution_settings(api, busy, settings):
    assert api(busy.admin, "PATCH", "/auth/admin/institution/settings", json={"settings": settings}).status_code == 200
    api(busy.alice, "GET", CLASHES)
    api.check("clashes_" + "_".join(str(v).split("/")[0].strip("[]'") for v in settings.values()).replace("', '", "_"))


def test_suggestion_avoids_a_clash_even_on_a_busier_day(api, course, db):
    settings = {"workload.spread_days": 1, "clash.window_hours": 1, "clash.suggestion_days": 2}
    api(course.admin, "PATCH", "/auth/admin/institution/settings", json={"settings": settings})
    course.sync(course.task("Exam", 9, kind="exam"), course.task("Project", 9, kind="project"), course.task("Essay", 11, 3),
                *(course.task(f"Oral {day}", day, 0, kind="exam") for day in (7, 8, 10)))
    [clash, *_] = api(course.alice, "GET", CLASHES).json()["terms"][0]["alerts"]
    assert (clash["type"], clash["titles"]) == ("deadline_clash", ["Exam", "Project"])
    assert list(clash["suggestions"].values()) == ["2026-03-20T12:00:00+00:00"] * 2  # day 11, with the essay


@pytest.mark.parametrize("released,suggestion", [
    (None, "2026-03-18T12:00:00+00:00"),  # the first day of the term: one day of work instead of five
    ("2026-03-21T13:00:00Z", "2026-03-25T12:00:00+00:00"),  # later dates only: splits the work over two weeks
])
def test_days_before_the_term_do_not_count(api, course, db, released, suggestion):
    course.sync({**course.task("Exam", 13, 35, kind="exam"), "release_at": released})  # 5 hours a day for a week
    db.get(Term, course.term).start_date = course.monday + timedelta(days=9)
    db.commit()
    alerts = api(course.alice, "GET", CLASHES).json()["terms"][0]["alerts"]
    assert [a["type"] for a in alerts] == ["daily_overload"] * 5 + ["weekly_overload"]
    assert {date for a in alerts for date in a["suggestions"].values()} == {suggestion}


def test_unknown_institution_time_zone_counts_as_utc(api, busy, db):
    utc = api(busy.alice, "GET", CLASHES).json()["terms"]
    db.scalars(select(Institution)).one().settings = {"timezone": "Nowhere/Land"}
    db.commit()
    assert api(busy.alice, "GET", CLASHES).json()["terms"] == utc


def test_scan_is_saved_once_a_day(api, busy, db_factory):
    first = api(busy.admin, "POST", f"{CLASHES}/scan").json()
    second = api(busy.admin, "POST", f"{CLASHES}/scan").json()
    assert first["terms"] == second["terms"]
    assert first["terms"][0]["alerts"] == api(busy.admin, "GET", CLASHES).json()["terms"][0]["alerts"]
    with db_factory() as db:
        assert [scan.results for scan in db.scalars(select(DeadlineScan))] == [first["terms"][0]["alerts"]]
    busy.sync(busy.task("Midterm", 9, 1, kind="exam"))
    third = api(busy.admin, "POST", f"{CLASHES}/scan").json()["terms"][0]["alerts"]
    assert third != first["terms"][0]["alerts"]
    with db_factory() as db:  # the same row, with the newest findings
        assert [scan.results for scan in db.scalars(select(DeadlineScan))] == [third]
    del api.calls[1:]
    api.rows(DeadlineScan, "term_id", "scan_date", "created_at", "updated_at")
    api.check("clashes_scan")


def test_nightly_worker(api, busy, clock, db_factory, monkeypatch):
    monkeypatch.setattr(worker, "SessionLocal", db_factory)
    assert worker.run_nightly_scans() == 1
    clock.tick(days=1)
    assert worker.run_nightly_scans() == 1
    api.rows(DeadlineScan, "scan_date", "results")
    api.check("clashes_nightly_worker")


def test_closed_and_unknown_terms(api, busy, db):
    db.get(Term, busy.term).status = "closed"
    db.commit()
    assert answer(api(busy.alice, "GET", CLASHES)) == (404, "TERM_NOT_FOUND")
    assert api(busy.alice, "GET", f"{CLASHES}?term_id={busy.term}").status_code == 200  # asked for by id: still shown
    assert answer(api(busy.alice, "GET", f"{CLASHES}?term_id={uuid.uuid4()}")) == (404, "TERM_NOT_FOUND")
    assert api(busy.admin, "POST", f"{CLASHES}/scan").json()["terms"] == []


def test_scan_is_for_administrators(api, account):
    for role in ("student", "instructor", "registrar"):
        assert answer(api(account(role, role), "POST", f"{CLASHES}/scan")) == (403, "PERMISSION_DENIED")
