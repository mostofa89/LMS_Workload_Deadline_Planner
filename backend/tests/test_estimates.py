import pytest
from sqlalchemy import select

from app.database import utcnow
from app.models import Assessment, EffortLog, Enrollment, StudentEstimate, TimeEntry


@pytest.fixture
def task(db, world):
    a = Assessment(
        section_id=world.s1.id, title="Essay", due_at=utcnow(), state="published", estimated_effort_hours=6
    )
    db.add(a)
    db.flush()
    return a


def personal(task):
    return f"/api/v1/assessments/{task.id}/my-estimate"


def summary(task):
    return f"/api/v1/assessments/{task.id}/estimates/summary"


def test_revisions(client, db, world, task):
    url = personal(task)
    h = world.h(world.student)
    assert client.get(url, headers=h).json() == dict(
        assessment_id=str(task.id),
        current=None,
        history=[],
        instructor_hours=6,
        reported_actual_hours=None,
        timer_hours=0,
    )
    for hours, note, count in [(500, "x" * 300, 1), (2, " private ", 2), (2, "private", 2), (2, "new", 3)]:
        response = client.put(url, json=dict(hours=hours, note=note), headers=h)
        assert response.status_code == 200
        data = response.json()
        assert len(data["history"]) == count
        assert data["current"] == data["history"][0]
        assert data["current"]["note"] == note.strip()
    assert [r["hours"] for r in data["history"]] == [2, 2, 500]
    assert client.get(url, headers=h).json() == data
    assert client.get(url, headers=world.h(world.students[1])).json()["history"] == []
    db.refresh(task)
    assert task.estimated_effort_hours == 6


def test_actuals(client, db, world, task):
    db.add(EffortLog(student_id=world.student.id, assessment_id=task.id, hours=7))
    for i, seconds in [(0, 3600), (0, 900), (1, 7200)]:
        db.add(
            TimeEntry(
                student_id=world.students[i].id,
                assessment_id=task.id,
                started_at=utcnow(),
                accumulated_seconds=seconds,
            )
        )
    db.flush()
    data = client.get(personal(task), headers=world.h(world.student)).json()
    assert data["reported_actual_hours"] == 7 and data["timer_hours"] == 1.25


@pytest.mark.parametrize(
    "body", [{}, {"hours": 0}, {"hours": -1}, {"hours": 500.1}, {"hours": "bad"}, {"hours": 1, "note": "x" * 301}]
)
def test_validation(client, world, task, body, db):
    response = client.put(personal(task), headers=world.h(world.student), json=body)
    assert response.status_code == 422 and response.json()["code"] == "VALIDATION_FAILED"
    assert db.scalar(select(StudentEstimate)) is None


def test_latest_and_privacy(client, world, task, db):
    def report():
        return client.get(summary(task), headers=world.h(world.instructor)).json()

    assert report()["suppressed"]
    for i in list(range(1, 11)) + [20]:
        student = world.students[0 if i == 20 else i - 1]
        assert (
            client.put(personal(task), headers=world.h(student), json=dict(hours=i, note="secret")).status_code
            == 200
        )
        if i == 9:
            small = report()
            assert small["suppressed"] and small["mean_hours"] is None and small["median_hours"] is None
    assert report() == dict(
        assessment_id=str(task.id),
        instructor_hours=6,
        students=10,
        suppressed=False,
        min_cohort=10,
        median_hours=6.5,
        mean_hours=7.4,
    )
    world.inst.settings = {"analytics.min_cohort_size": 11}
    db.flush()
    assert report()["suppressed"]
    db.scalar(
        select(Enrollment).where(Enrollment.section_id == world.s1.id, Enrollment.student_id == world.student.id)
    ).status = "dropped"
    world.students[1].status = "inactive"
    world.students[2].institution_id = world.inst2.id
    db.flush()
    assert report()["students"] == 7
    assert client.get(personal(task), headers=world.h(world.student)).status_code == 404
    assert client.put(personal(task), headers=world.h(world.student), json={"hours": 3}).status_code == 404


@pytest.mark.parametrize("role", ["other_student", "instructor2", "guardian", "instructor"])
def test_access(client, world, task, role):
    h = world.h(getattr(world, role))
    expected = 403 if role == "instructor" else 404
    assert client.get(personal(task), headers=h).status_code == expected
    assert client.put(personal(task), headers=h, json={"hours": 1}).status_code == expected
    if role != "instructor":
        assert client.get(summary(task), headers=h).status_code == 404
    assert client.get(summary(task), headers=world.h(world.student)).status_code == 403
    assert client.get(personal(task)).status_code == 401


def test_visibility(client, world, db, task):
    for task.state, task.canceled_at in [("draft", None), ("published", utcnow())]:
        db.flush()
        h = world.h(world.student)
        assert client.get(personal(task), headers=h).status_code == 404
        assert client.put(personal(task), headers=h, json={"hours": 3}).status_code == 404


def test_archive(client, world, task):
    h = world.h(world.student)
    assert client.put(personal(task), headers=h, json={"hours": 2}).status_code == 200
    assert (
        client.post(f"/api/v1/terms/{world.term.id}/archive", headers=world.h(world.registrar)).status_code == 200
    )
    r = client.put(personal(task), headers=h, json={"hours": 4})
    assert r.status_code == 409 and r.json()["code"] == "TERM_ARCHIVED"
    assert client.get(personal(task), headers=h).json()["current"]["hours"] == 2
