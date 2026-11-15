"""WL-*: workload levels (boundaries), effort distribution (incl. DST),
clash definition, term pass, heatmaps, suppression, study planner, timers."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
import time_machine

from app.utils import utcnow
from controllers import controller_support, workload_math
from controllers.controllers import term_pass
from controllers.formatting import clashes
from tests.factories import make_assessment

API = "/api/v1"
T = {"light_max": 0.5, "moderate_max": 0.8, "heavy_max": 1.0}


# WL-01 level boundaries
@pytest.mark.parametrize(
    "ratio,level",
    [
        (0.0, "light"),
        (0.4999, "light"),
        (0.5, "moderate"),
        (0.7999, "moderate"),
        (0.8, "heavy"),
        (1.0, "heavy"),
        (1.0001, "overloaded"),
        (3.0, "overloaded"),
    ],
)
def test_level_boundaries(ratio, level):
    assert workload_math.level_for(ratio, T) == level


def test_thresholds_are_configurable_and_validated(client, world):
    h = world.h(world.admin)
    r = client.put(
        f"{API}/admin/settings/workload.thresholds",
        headers=h,
        json={"value": {"light_max": 0.4, "moderate_max": 0.7, "heavy_max": 0.9}},
    )
    assert r.status_code == 200
    bad = client.put(
        f"{API}/admin/settings/workload.thresholds",
        headers=h,
        json={"value": {"light_max": 0.9, "moderate_max": 0.7, "heavy_max": 0.9}},
    )
    assert bad.status_code == 422
    assert (
        client.put(
            f"{API}/admin/settings/workload.thresholds", headers=world.h(world.instructor), json={"value": T}
        ).status_code
        == 403
    )


# WL-02 effort distribution
def test_effort_spreads_evenly_over_window():
    tz = ZoneInfo("UTC")
    due = datetime(2026, 11, 20, 0, 0, tzinfo=UTC)
    d = controller_support.distribute(7.0, due, None, 7, tz)
    assert len(d) == 7 and all(abs(v - 1.0) < 1e-9 for v in d.values())
    assert sum(controller_support.distribute(6.0, due, due - timedelta(days=2), 7, tz).values()) == pytest.approx(6.0)
    assert controller_support.distribute(3.0, due, due, 7, tz) == {date(2026, 11, 20): 3.0}


def test_effort_distribution_is_exact_on_dst_day():
    tz = ZoneInfo("America/New_York")  # 2026-03-08 has 23 hours
    due = datetime(2026, 3, 9, 0, 0, tzinfo=tz)
    d = controller_support.distribute(71.0, due, datetime(2026, 3, 6, 0, 0, tzinfo=tz), 7, tz)
    assert d[date(2026, 3, 8)] == pytest.approx(23.0)
    assert d[date(2026, 3, 7)] == pytest.approx(24.0)


def test_percentile_linear():
    assert workload_math.percentile([1, 2, 3, 4, 5], 50) == 3
    assert workload_math.percentile([1, 2, 3, 4, 10], 90) == pytest.approx(7.6)
    assert workload_math.percentile([], 50) is None


# WL-03 clash definition
@pytest.mark.parametrize(
    "a,b,expected",
    [
        (datetime(2026, 11, 20, 9, tzinfo=UTC), datetime(2026, 11, 21, 9, tzinfo=UTC), True),  # exactly 24h
        (datetime(2026, 11, 20, 9, tzinfo=UTC), datetime(2026, 11, 21, 9, 1, tzinfo=UTC), False),  # 24h + 1m, other day
        (datetime(2026, 11, 20, 0, 5, tzinfo=UTC), datetime(2026, 11, 20, 23, 55, tzinfo=UTC), True),  # same day
    ],
)
def test_clash_window(a, b, expected):
    assert clashes(a, b, 24, "UTC") is expected


def test_same_local_day_uses_institution_time_zone():
    a = datetime(2026, 11, 20, 18, 30, tzinfo=UTC)  # 00:30 Nov 21 in Dhaka
    b = datetime(2026, 11, 22, 17, 0, tzinfo=UTC)  # 23:00 Nov 22 in Dhaka
    assert not clashes(a, b, 24, "Asia/Dhaka")


def test_only_major_assessments_clash(client, world, db):
    due = utcnow() + timedelta(days=8)
    make_assessment(db, world.s2, kind="quiz", weight=5, due=due)
    minor = make_assessment(db, world.s1, kind="quiz", weight=5, due=due + timedelta(hours=1), state="draft")
    r = client.get(f"{API}/assessments/{minor.id}/check", headers=world.h(world.instructor)).json()
    assert not [w for w in r["warnings"] if w["code"] == "CLASH"]
    make_assessment(db, world.s2, kind="exam", weight=25, due=due + timedelta(hours=2))
    major = make_assessment(db, world.s1, kind="assignment", weight=15, due=due + timedelta(hours=3), state="draft")
    r = client.get(f"{API}/assessments/{major.id}/check", headers=world.h(world.instructor)).json()
    assert [w["code"] for w in r["warnings"]].count("CLASH") == 1


def test_term_pass_is_idempotent(world, db):
    due = utcnow() + timedelta(days=4)
    make_assessment(db, world.s1, kind="exam", weight=30, due=due)
    make_assessment(db, world.s2, kind="project", weight=10, due=due + timedelta(hours=3))
    assert term_pass(db, world.inst.id, "20261104") == 1
    assert term_pass(db, world.inst.id, "20261104") == 0


def test_suggestions_skip_weekends_and_holidays(client, world, db):
    from app.models import Holiday

    base = (utcnow() + timedelta(days=14)).replace(hour=12, minute=0, second=0, microsecond=0)
    a = make_assessment(db, world.s1, kind="exam", weight=30, due=base, state="draft")
    db.add(
        Holiday(
            institution_id=world.inst.id,
            day=(base + timedelta(days=1)).astimezone(ZoneInfo("Asia/Dhaka")).date(),
            name="Holiday",
        )
    )
    db.flush()
    s = client.get(f"{API}/assessments/{a.id}/check", headers=world.h(world.instructor)).json()["suggestions"]
    tz = ZoneInfo("Asia/Dhaka")
    days = [datetime.fromisoformat(x["due_at"]).astimezone(tz).date() for x in s]
    assert all(d.weekday() not in (5, 6) for d in days)
    assert (base + timedelta(days=1)).astimezone(tz).date() not in days
    assert all("reason" in x for x in s)


# WL-04 dashboard and week summary
def test_student_dashboard_week_level_and_course_split(client, world, db):
    now = utcnow()
    make_assessment(db, world.s1, effort=14, due=now + timedelta(days=3), title="Report")
    make_assessment(db, world.s2, effort=14, due=now + timedelta(days=4), title="Search lab")
    r = client.get(f"{API}/workload/dashboard", headers=world.h(world.student))
    assert r.status_code == 200
    d = r.json()
    assert d["greeting_name"] == "Student" and len(d["next_7_days"]) == 2
    assert set(d["week"]["by_course"]) <= {"CSE470", "CSE422"}
    assert d["week"]["level"] in ("light", "moderate", "heavy", "overloaded")
    assert d["leaderboards_enabled"] is False  # off by default
    assert client.get(f"{API}/workload/dashboard", headers=world.h(world.instructor)).status_code == 403


def test_submitted_items_leave_remaining_workload(client, world, db):
    a = make_assessment(db, world.s1, effort=10, due=utcnow() + timedelta(days=2))
    h = world.h(world.student)
    before = client.get(f"{API}/workload/week", headers=h).json()["hours"]
    client.post(f"{API}/assessments/{a.id}/submission", headers=h, json={"body": "done"})
    after = client.get(f"{API}/workload/week", headers=h).json()["hours"]
    assert after < before


# WL-05 cohort heatmap suppression
def test_cohort_heatmap_suppresses_small_groups(client, world, db):
    make_assessment(db, world.s1, effort=6)
    h = world.h(world.instructor)
    r = client.get(f"{API}/workload/sections/{world.s1.id}/heatmap", params={"weeks": 2}, headers=h).json()
    assert r["suppressed"] is False and r["cohort_size"] == 12 and len(r["weeks"]) == 2
    client.put(f"{API}/admin/settings/analytics.min_cohort_size", headers=world.h(world.admin), json={"value": 13})
    r = client.get(f"{API}/workload/sections/{world.s1.id}/heatmap", headers=h).json()
    assert r["suppressed"] is True and r["weeks"] == [] and "privacy" in r["reason"]


# WL-06 planner (unit)
def _item(due: datetime, hours: float) -> workload_math.PlanItem:
    return workload_math.PlanItem(uuid.uuid4(), "Essay", due, hours)


def test_planner_schedules_backward_before_buffer():
    tz = ZoneInfo("UTC")
    now = datetime(2026, 11, 2, 8, 0, tzinfo=UTC)
    due = datetime(2026, 11, 6, 12, 0, tzinfo=UTC)
    res = controller_support.plan(
        [_item(due, 3)], workload_math.PlanPrefs(buffer_hours=24, daily_max_hours=2), tz, now, []
    )
    assert sum((e - s).total_seconds() for _, s, e in res.blocks) == 3 * 3600
    assert all(e <= due - timedelta(hours=24) for _, s, e in res.blocks)
    assert max(e for _, _, e in res.blocks) > datetime(2026, 11, 4, 12, tzinfo=UTC)  # latest slots first
    per_day: dict[date, float] = {}
    for _, s, e in res.blocks:
        per_day[s.date()] = per_day.get(s.date(), 0) + (e - s).total_seconds() / 3600
    assert max(per_day.values()) <= 2


def test_planner_respects_quiet_hours_study_days_window_and_classes():
    tz = ZoneInfo("Asia/Dhaka")
    now = datetime(2026, 11, 2, 0, 0, tzinfo=tz)  # Monday
    due = datetime(2026, 11, 9, 23, 0, tzinfo=tz)
    busy = [(datetime(2026, 11, 7, 18, 0, tzinfo=tz), datetime(2026, 11, 7, 22, 0, tzinfo=tz))]
    prefs = workload_math.PlanPrefs(
        block_minutes=60,
        study_days=frozenset({0, 2, 5}),
        window_start=time(9),
        window_end=time(22),
        quiet_start=time(20),
        quiet_end=time(7),
        daily_max_hours=3,
        buffer_hours=12,
    )
    res = controller_support.plan([_item(due, 6)], prefs, tz, now, busy)
    for _, s, e in res.blocks:
        ls, le = s.astimezone(tz), e.astimezone(tz)
        assert ls.weekday() in {0, 2, 5}
        assert time(9) <= ls.time() and le.time() <= time(20)  # quiet from 20:00
        assert not (s < busy[0][1] and e > busy[0][0])


def test_planner_reports_unscheduled_hours_and_missing_buffer():
    tz = ZoneInfo("UTC")
    now = datetime(2026, 11, 2, 20, 0, tzinfo=UTC)
    due = datetime(2026, 11, 3, 10, 0, tzinfo=UTC)
    res = controller_support.plan(
        [_item(due, 10)], workload_math.PlanPrefs(buffer_hours=24, daily_max_hours=2), tz, now, []
    )
    assert res.notes and sum(res.unscheduled.values()) > 0


def test_planner_is_dst_safe():
    tz = ZoneInfo("America/New_York")
    now = datetime(2026, 3, 7, 0, 0, tzinfo=tz)
    due = datetime(2026, 3, 10, 12, 0, tzinfo=tz)
    res = controller_support.plan(
        [_item(due, 4)], workload_math.PlanPrefs(buffer_hours=0, daily_max_hours=8), tz, now, []
    )
    assert sum((e - s).total_seconds() for _, s, e in res.blocks) == 4 * 3600


# WL-07 study plan regenerate, accept, move (non-drag), delete
def test_study_plan_regenerate_keeps_accepted_and_moved_blocks(client, world, db):
    make_assessment(db, world.s1, effort=4, due=utcnow() + timedelta(days=6))
    h = world.h(world.student)
    r = client.post(f"{API}/study-plan/regenerate", headers=h).json()
    assert r["created"] >= 1
    blocks = client.get(f"{API}/study-plan", headers=h).json()
    first, second = blocks[0], blocks[-1]
    assert client.post(f"{API}/study-blocks/{first['id']}/accept", headers=h).json()["status"] == "accepted"
    start = datetime.fromisoformat(second["start_at"]) + timedelta(days=-1)
    moved = client.patch(
        f"{API}/study-blocks/{second['id']}",
        headers=h,
        json={"start_at": start.isoformat(), "end_at": (start + timedelta(hours=1)).isoformat()},
    )
    assert moved.status_code in (200, 409)
    client.post(f"{API}/study-plan/regenerate", headers=h)
    ids = {b["id"] for b in client.get(f"{API}/study-plan", headers=h).json()}
    assert first["id"] in ids
    total = sum(
        (datetime.fromisoformat(b["end_at"]) - datetime.fromisoformat(b["start_at"])).total_seconds()
        for b in client.get(f"{API}/study-plan", headers=h).json()
    )
    assert total <= 4 * 3600  # regeneration never double-books remaining effort
    assert client.delete(f"{API}/study-blocks/{first['id']}", headers=world.h(world.students[1])).status_code == 404


# WL-08 timer
def test_timer_start_pause_resume_stop_and_single_active(client, world, db):
    a = make_assessment(db, world.s1)
    h = world.h(world.student)
    t0 = utcnow()
    with time_machine.travel(t0, tick=False) as tm:
        e = client.post(f"{API}/time-entries/timer", headers=h, json={"assessment_id": str(a.id)}).json()
        assert client.post(f"{API}/time-entries/timer", headers=h, json={}).status_code == 409
        tm.shift(timedelta(minutes=30))  # tokens last 15 min, so re-issue after each shift
        assert client.post(f"{API}/time-entries/{e['id']}/pause", headers=world.h(world.student)).status_code == 200
        tm.shift(timedelta(minutes=60))
        client.post(f"{API}/time-entries/{e['id']}/resume", headers=world.h(world.student))
        tm.shift(timedelta(minutes=15))
        done = client.post(f"{API}/time-entries/{e['id']}/stop", headers=world.h(world.student)).json()
    assert done["accumulated_seconds"] == 45 * 60 and done["state"] == "stopped"
    bad = client.post(
        f"{API}/time-entries",
        headers=h,
        json={"started_at": utcnow().isoformat(), "ended_at": (utcnow() - timedelta(hours=1)).isoformat()},
    )
    assert bad.status_code == 422
    ok = client.post(
        f"{API}/time-entries",
        headers=h,
        json={
            "assessment_id": str(a.id),
            "started_at": (utcnow() - timedelta(hours=2)).isoformat(),
            "ended_at": (utcnow() - timedelta(hours=1)).isoformat(),
        },
    )
    assert ok.status_code == 201
    s = client.get(f"{API}/time-entries/summary", headers=h).json()
    assert s["total_hours"] >= 1.0


# WL-09 deadline-swap requests (tracked; decided only by authorized staff)
def test_deadline_swap_request_and_decision(client, world, db):
    from datetime import datetime as _dt

    a = make_assessment(db, world.s1, weight=5, due=utcnow() + timedelta(days=6))
    proposed = (a.due_at + timedelta(days=2)).isoformat()
    r = client.post(
        f"{API}/deadline-swaps",
        headers=world.h(world.student),
        json={"assessment_id": str(a.id), "proposed_due_at": proposed, "reason": "Clashes with CSE422 project demo"},
    )
    assert r.status_code == 201 and r.json()["status"] == "open"
    assert (
        client.post(
            f"{API}/deadline-swaps",
            headers=world.h(world.other_student),
            json={"assessment_id": str(a.id), "proposed_due_at": proposed, "reason": "Not my course at all"},
        ).status_code
        == 403
    )
    rid = r.json()["id"]
    bad = client.post(
        f"{API}/deadline-swaps/{rid}/decision",
        headers=world.h(world.instructor2),
        json={"accept": True, "comment": "Not my section"},
    )
    assert bad.status_code == 403
    ok = client.post(
        f"{API}/deadline-swaps/{rid}/decision",
        headers=world.h(world.instructor),
        json={"accept": True, "comment": "Moved to reduce the clash"},
    )
    assert ok.status_code == 200 and ok.json()["status"] == "accepted"
    moved = client.get(f"{API}/assessments/{a.id}", headers=world.h(world.instructor)).json()
    assert _dt.fromisoformat(moved["due_at"]) == _dt.fromisoformat(proposed)
    again = client.post(
        f"{API}/deadline-swaps/{rid}/decision",
        headers=world.h(world.instructor),
        json={"accept": False, "comment": "Changed my mind"},
    )
    assert again.status_code == 409
