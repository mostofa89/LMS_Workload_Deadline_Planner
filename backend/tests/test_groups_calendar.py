"""Project groups (students are assigned into groups for a project) and the month-calendar heatmap data."""

from __future__ import annotations

import calendar
from collections import Counter

from sqlalchemy import select

from app.models.models import BoardMember, Notification
from tests.factories import make_assessment

API = "/api/v1/app"


def groups_of(row):  # type: ignore[no-untyped-def]
    return [[m["id"] for m in g["members"]] for g in row["groups"]]


# ---------------------------------------------------------------- project groups


def test_staff_assign_a_section_into_even_random_groups(client, world, db):
    project = make_assessment(db, world.s1, kind="project", title="Capstone")
    h = world.h(world.instructor)
    before = next(
        r for r in client.get(f"{API}/project-groups", headers=h).json() if r["assessmentId"] == str(project.id)
    )
    assert before["students"] == 12 and before["groups"] == [] and len(before["unassigned"]) == 12

    r = client.post(f"{API}/project-groups/{project.id}/assign", headers=h, json={"groupSize": 5})
    assert r.status_code == 200, r.text
    row = r.json()
    sizes = sorted(len(g) for g in groups_of(row))
    assert row["placed"] == 12 and sizes == [4, 4, 4] and row["unassigned"] == []  # 12 students, 5 max -> 3 groups of 4
    everyone = [i for g in groups_of(row) for i in g]
    assert len(everyone) == len(set(everyone)) == 12  # nobody twice, nobody missed
    assert [g["name"] for g in row["groups"]] == [f"Capstone — Group {i}" for i in (1, 2, 3)]

    # Each student is told which group they're in, and sees only their own group's board.
    note = db.scalar(
        select(Notification).where(Notification.user_id == world.student.id, Notification.kind == "group_assigned")
    )
    assert note is not None and "Capstone — Group" in note.title
    mine = client.get(f"{API}/kanban/projects", headers=world.h(world.student)).json()
    assert len(mine) == 1 and str(world.student.id) in [m["id"] for m in mine[0]["members"]]

    # Running it again changes nothing.
    again = client.post(f"{API}/project-groups/{project.id}/assign", headers=h, json={"groupSize": 5}).json()
    assert again["placed"] == 0 and groups_of(again) == groups_of(row)


def test_late_joiners_top_up_existing_groups_and_nobody_is_left_alone(client, world, db):
    from app.models.models import Enrollment

    project = make_assessment(db, world.s1, kind="project", title="Team build")
    h = world.h(world.instructor)
    client.post(f"{API}/project-groups/{project.id}/assign", headers=h, json={"groupSize": 4})
    db.add(Enrollment(section_id=world.s1.id, student_id=world.other_student.id))
    db.flush()
    row = client.post(f"{API}/project-groups/{project.id}/assign", headers=h, json={"groupSize": 4}).json()
    assert row["placed"] == 1 and len(row["groups"]) == 3  # joined an existing group, no group of one
    assert sorted(len(g) for g in groups_of(row)) == [4, 4, 5]
    assert Counter(i for g in groups_of(row) for i in g)[str(world.other_student.id)] == 1


def test_staff_can_move_a_student_between_groups(client, world, db):
    project = make_assessment(db, world.s1, kind="project")
    h = world.h(world.instructor)
    row = client.post(f"{API}/project-groups/{project.id}/assign", headers=h, json={"groupSize": 6}).json()
    src, dst = row["groups"][0], row["groups"][1]
    student = src["members"][0]["id"]
    r = client.post(
        f"{API}/project-groups/{project.id}/move", headers=h, json={"studentId": student, "boardId": dst["id"]}
    )
    assert r.status_code == 200, r.text
    after = {g["id"]: [m["id"] for m in g["members"]] for g in r.json()["groups"]}
    assert student in after[dst["id"]] and student not in after[src["id"]]
    assert db.scalars(select(BoardMember).where(BoardMember.user_id == student)).all().__len__() == 1


def test_group_assignment_is_for_that_sections_staff_and_for_projects_only(client, world, db):
    project = make_assessment(db, world.s1, kind="project")
    quiz = make_assessment(db, world.s1, kind="quiz")
    body = {"groupSize": 4}
    # students, and an instructor of another section, can't form groups (and aren't told the project exists)
    assert (
        client.post(f"{API}/project-groups/{project.id}/assign", headers=world.h(world.student), json=body).status_code
        == 404
    )
    assert (
        client.post(
            f"{API}/project-groups/{project.id}/assign", headers=world.h(world.instructor2), json=body
        ).status_code
        == 404
    )
    assert client.get(f"{API}/project-groups", headers=world.h(world.student)).json() == []
    assert client.post(f"{API}/project-groups/{project.id}/assign", json=body).status_code == 401
    h = world.h(world.instructor)
    assert client.post(f"{API}/project-groups/{quiz.id}/assign", headers=h, json=body).status_code == 404
    for bad in (1, 11, "many"):
        assert (
            client.post(f"{API}/project-groups/{project.id}/assign", headers=h, json={"groupSize": bad}).status_code
            == 422
        )
    # a student who isn't in the section can't be moved into one of its groups
    row = client.post(f"{API}/project-groups/{project.id}/assign", headers=h, json=body).json()
    move = {"studentId": str(world.other_student.id), "boardId": row["groups"][0]["id"]}
    assert client.post(f"{API}/project-groups/{project.id}/move", headers=h, json=move).status_code == 422


# ---------------------------------------------------------------- month calendar heatmap


def test_workload_calendar_returns_every_day_of_the_month(client, world, db):
    a = make_assessment(db, world.s1)
    month = f"{a.due_at:%Y-%m}"
    r = client.get(f"{API}/workload/calendar", params={"month": month}, headers=world.h(world.student))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["month"] == month and len(body["days"]) == calendar.monthrange(a.due_at.year, a.due_at.month)[1]
    assert body["days"][0]["date"] == f"{month}-01"
    assert sum(d["assignments"] for d in body["days"]) >= 1 and sum(d["hours"] for d in body["days"]) > 0
    # default is the current month; a malformed or far-off month is refused
    assert client.get(f"{API}/workload/calendar", headers=world.h(world.student)).status_code == 200
    for bad in ("2026-13", "nov", "1900-01"):
        assert (
            client.get(f"{API}/workload/calendar", params={"month": bad}, headers=world.h(world.student)).status_code
            == 422
        )


def test_coordinator_calendar_counts_deadlines_per_day(client, world, db):
    a = make_assessment(db, world.s1, title="Lab report")
    month = f"{a.due_at:%Y-%m}"
    r = client.get(f"{API}/coordinator/calendar", params={"month": month}, headers=world.h(world.coordinator))
    assert r.status_code == 200, r.text
    days = r.json()["days"]
    assert len(days) == calendar.monthrange(a.due_at.year, a.due_at.month)[1]
    hit = [d for d in days if any(i["title"] == "Lab report" for i in d["items"])]
    assert len(hit) == 1 and hit[0]["count"] >= 1
    assert client.get(f"{API}/coordinator/calendar", headers=world.h(world.student)).status_code == 403


# ---------------------------------------------------------------- week heatmap


def test_workload_week_spreads_hours_over_the_days_before_each_deadline(client, world, db):
    from datetime import timedelta

    from app.utils import utcnow

    due = utcnow() + timedelta(days=9)
    a = make_assessment(db, world.s1, title="Essay", due=due, effort=6)
    week = (due - timedelta(days=due.weekday())).date().isoformat()
    r = client.get(f"{API}/workload/week", params={"week": week}, headers=world.h(world.student))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["weekStart"] == week and len(body["days"]) == 7
    row = next(x for x in body["rows"] if any("Essay" in t for d in x["deadlines"] for t in d))
    assert len(row["hours"]) == 7 and sum(row["hours"]) > 0
    assert sum(len(d) for d in row["deadlines"]) == 1
    # a mid-week date selects that whole week; bad input is refused
    mid = (due - timedelta(days=due.weekday()) + timedelta(days=3)).date().isoformat()
    assert (
        client.get(f"{API}/workload/week", params={"week": mid}, headers=world.h(world.student)).json()["weekStart"]
        == week
    )
    for bad in ("2026-02-30", "soon", "1990-01-01"):
        assert (
            client.get(f"{API}/workload/week", params={"week": bad}, headers=world.h(world.student)).status_code == 422
        )
    assert a.id


def test_coordinator_heatmap_can_show_another_week(client, world, db):
    from datetime import timedelta

    from app.utils import utcnow

    due = utcnow() + timedelta(days=15)
    make_assessment(db, world.s1, title="Later quiz", due=due)
    week = (due - timedelta(days=due.weekday())).date().isoformat()
    rows = client.get(f"{API}/coordinator/heatmap", params={"week": week}, headers=world.h(world.coordinator)).json()
    assert rows and all(r["weekStart"] == week for r in rows)
    assert sum(r["days"][due.weekday()] for r in rows) >= 1
