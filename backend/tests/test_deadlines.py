from datetime import timedelta

from sqlalchemy import select

from app import worker
from app.database import utcnow
from app.models import Course, DeadlineScan, Section

BASE = "/api/v1/workload"
SETTINGS = "/api/v1/auth/admin/institution/settings"


def test_deadline_lifecycle(client, db, db_factory, account, monkeypatch):
    admin = account("admin", "admin").headers
    exam = account("exam", "exam_controller").headers
    student = account("alice", "student").headers
    other = account("bob", "student").headers
    rules = {"workload.spread_days": 1, "workload.daily_threshold_hours": 2,
             "workload.weekly_threshold_hours": 4}
    assert client.patch(SETTINGS, headers=admin, json={"settings": rules}).status_code == 200
    assert client.patch(SETTINGS, headers=admin, json={"settings": {"clash.window_hours": 0}}).status_code == 400
    today = utcnow().date()
    monday = today + timedelta(days=14 - today.weekday())

    def task(title, day, section, hours):
        return dict(external_id=title, title=title, type="exam", due_at=f"{day}T10:00:00Z",
                    estimated_hours=hours, section_codes=[section])

    tasks = [task("Math", monday, "A", 3), task("Physics", monday + timedelta(days=1), "A", 2),
             task("History", monday, "B", 1)]
    batch = dict(term=dict(code="T", name="Term", start_date=str(today),
                           end_date=str(today + timedelta(days=40))),
                 department_code="D", department_name="Dept", program_code="P", program_name="Prog",
                 courses=[dict(code="C", title="Course", assessments=tasks, sections=[
                     dict(code="A", student_emails=["alice@example.com"]),
                     dict(code="B", student_emails=["bob@example.com"])])])

    def sync():
        response = client.post(BASE + "/import", headers=admin, json=batch)
        assert response.status_code == 200, response.text
        return response.json()["deadline_checks"]

    alerts = sync()
    assert [a["type"] for a in alerts] == ["deadline_clash", "daily_overload", "weekly_overload"]
    assert alerts[0]["within_hours"] == 24
    assert all("History" not in a["titles"] and a["affected_students"] == 1 for a in alerts)
    assert any(alerts[0]["suggestions"].values())
    for alert in alerts:
        assert {a["id"] for a in alert["assessments"]} == set(alert["assessment_ids"]) == set(alert["suggestions"])
        assert {a["title"] for a in alert["assessments"]} == set(alert["titles"])
        assert all(a["course_code"] == "C" and a["due_at"] for a in alert["assessments"])
    section = db.scalar(select(Section).where(Section.code == "A"))
    instructor = account("teacher", "instructor", section.id).headers
    coordinator = account("coord", "coordinator", db.get(Course, section.course_id).program_id).headers
    outside = account("outside", "coordinator", section.course_id).headers
    for headers in (student, instructor, coordinator, exam):
        assert client.get(BASE + "/clashes", headers=headers).json()["terms"][0]["alerts"] == alerts
    assert client.get(BASE + "/clashes", headers=outside).status_code == 403
    assert client.get(BASE + "/clashes", headers=other).json()["terms"][0]["alerts"] == []
    assert client.post(BASE + "/clashes/scan", headers=exam).status_code == 403
    assert client.post(BASE + "/clashes/scan", headers=admin).status_code == 200
    monkeypatch.setattr(worker, "SessionLocal", db_factory)
    assert worker.run_nightly_scans() == 1
    assert db.scalars(select(DeadlineScan)).one().results == alerts
    tasks[1]["due_at"] = f"{monday + timedelta(days=8)}T10:00:00Z"
    assert [a["type"] for a in sync()] == ["daily_overload"]
    tasks[0]["estimated_hours"] = 2
    assert sync() == []
    # Same calendar day in Dhaka, even with a narrower elapsed-time rule.
    settings = {"timezone": "Asia/Dhaka", "clash.window_hours": 1}
    assert client.patch(SETTINGS, headers=admin, json={"settings": settings}).status_code == 200
    tasks[1]["due_at"] = f"{monday}T21:00:00+06:00"
    assert sync()[0]["within_hours"] == 5
    tasks[1]["due_at"] = f"{monday + timedelta(days=8)}T10:00:00Z"
    assert sync() == []
    worker.run_nightly_scans()
    db.expire_all()
    assert db.scalars(select(DeadlineScan)).one().results == []


def test_clash_excludes_unrelated_groups_and_non_major_tasks(client, course):
    first = course.task("Exam", 9, kind="exam")
    second = course.task("Project", 10, kind="project")
    second["due_at"] = second["due_at"].replace("12:00", "12:01")
    alerts = course.sync(first, second, course.task("Other", 9, section="B", kind="exam"),
                         course.task("Homework", 9))
    assert alerts["deadline_checks"] == []
    assert client.get(BASE + "/clashes", headers=course.alice.headers,
                      params={"term_id": course.term}).json()["terms"][0]["alerts"] == []


def test_threshold_equality_and_weekly_overload(client, course):
    settings = {"workload.spread_days": 1, "workload.daily_threshold_hours": 3,
                "workload.weekly_threshold_hours": 5}
    assert client.patch(SETTINGS, headers=course.admin.headers, json={"settings": settings}).status_code == 200
    assert course.sync(course.task("Lab", 7, 3), course.task("Essay", 8, 2))["deadline_checks"] == []
    alerts = course.sync(course.task("Essay", 8, 3))["deadline_checks"]
    assert [a["type"] for a in alerts] == ["weekly_overload"]
    assert alerts[0]["hours"] == 12 and alerts[0]["threshold_hours"] == 10
    assert alerts[0]["affected_students"] == 2
