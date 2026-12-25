"""Feature 12: calendar windows, task contributions and staff aggregation."""
from datetime import timedelta

import pytest

BASE = "/api/v1/workload"


def test_personal_grid_and_peak_week(client, course):
    course.sync(course.task("Report", 6, 35), course.task("Private", 6, 70, "B"))
    params = {"start": str(course.monday), "weeks": 2}
    grid = client.get(BASE + "/heatmap", headers=course.alice.headers, params=params).json()
    assert len(grid["days"]) == 14
    for day in grid["days"][:7]:
        assert day["hours"] == 5 and day["level"] == "overloaded"
        assert day["intensity"] == 1.25
        assert [t["title"] for t in day["tasks"]] == ["Report"]
    assert all(day["hours"] == 0 for day in grid["days"][7:])
    term = client.get(BASE + "/term", headers=course.alice.headers).json()
    assert term["peak_week_start"] == str(course.monday)
    assert max(week["hours"] for week in term["weeks"]) == 35


def test_grid_includes_effort_for_next_weeks_deadline(client, course):
    course.sync(course.task("Next Monday", 7, 7))
    grid = client.get(BASE + "/heatmap", headers=course.alice.headers,
                      params={"start": str(course.monday), "weeks": 1}).json()
    assert [d["hours"] for d in grid["days"]] == [0, 1, 1, 1, 1, 1, 1]


@pytest.mark.parametrize("role,scope,count,hours", [
    ("instructor", "section", 2, 4), ("coordinator", "program", 3, 7),
    ("department_head", "department", 3, 7),
])
def test_staff_aggregation(client, account, course, role, scope, count, hours):
    staff = account("staff", role, getattr(course, scope))
    tasks = [course.task("A1", 6, 14), course.task("B1", 6, 21, "B")]
    course.sync(*tasks)
    course.sync(*tasks)
    grid = client.get(BASE + "/heatmap", headers=staff.headers, params={"start": str(course.monday)}).json()
    assert grid["students"] == count
    assert grid["days"][0]["combined_hours"] == hours
    assert grid["days"][0]["hours"] == round(hours / count, 2)


def test_invalid_windows_and_anonymous_access(client, course):
    assert client.get(BASE + "/heatmap").status_code == 401
    for weeks in (0, 17):
        assert client.get(BASE + "/heatmap", headers=course.alice.headers, params={"weeks": weeks}).status_code == 422
    tuesday = course.monday + timedelta(days=1)
    assert client.get(BASE + "/heatmap", headers=course.alice.headers, params={"start": str(tuesday)}).status_code == 400
