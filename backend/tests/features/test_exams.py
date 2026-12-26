"""The exam timetable and the guardian's page (features 26 and 27)."""

from __future__ import annotations

from datetime import timedelta

from app.database import utcnow
from app.models import Term
from tests.features.conftest import API, make_assessment, make_user


def test_parent_summary_respects_permitted_fields(client, world, db):
    make_assessment(db, world.s1, title="This week", due=utcnow() + timedelta(days=2))
    assert client.get(f"{API}/app/parent/summary", headers=world.h(world.guardian)).status_code == 404
    world.link(fields=["deadlines"])
    out = client.get(f"{API}/app/parent/summary", headers=world.h(world.guardian)).json()
    assert out["permittedFields"] == ["deadlines"] and out["gpa"] is None and out["courseProgress"] == []
    assert out["upcomingDeadlines"][0]["title"] == "This week"


def test_exam_scheduling_clash_and_publish(client, world, db):
    make_assessment(db, world.s1, kind="exam", weight=30, title="SE Final", due=utcnow() + timedelta(days=20))
    make_assessment(db, world.s2, kind="exam", weight=30, title="AI Final", due=utcnow() + timedelta(days=21))
    h = world.h(world.registrar)
    day = (utcnow() + timedelta(days=20)).date().isoformat()
    first = client.post(
        f"{API}/app/exams",
        headers=h,
        json={
            "courseCode": "CSE470",
            "date": day,
            "startTime": "09:00",
            "room": "Hall A",
            "invigilators": ["Ivan Instructor"],
        },
    )
    assert first.status_code == 201 and first.json()["invigilators"] == ["Ivan Instructor"]
    second = client.post(
        f"{API}/app/exams",
        headers=h,
        json={"courseCode": "CSE422", "date": day, "startTime": "10:00", "room": "Hall B"},
    )
    assert second.json()["status"] == "clash"
    blocked = client.post(f"{API}/app/exams/publish", headers=h, json={"confirm": False})
    assert blocked.status_code == 409 and blocked.json()["code"] == "EXAM_CLASHES"
    published = client.post(f"{API}/app/exams/publish", headers=h, json={"confirm": True}).json()
    assert published["notified"] == 12
    assert (
        client.post(
            f"{API}/app/exams",
            headers=world.h(world.instructor),
            json={"courseCode": "CSE470", "date": day, "startTime": "09:00", "room": "X"},
        ).status_code
        == 403
    )


def test_another_institution_cannot_schedule_this_exam(client, world, db):
    exam = make_assessment(db, world.s1, kind="exam", title="SE Final")
    other = make_user(db, world.inst2, "Other Registrar", "registrar", "institution", world.inst2.id)
    today = utcnow().date()
    db.add(
        Term(
            institution_id=world.inst2.id,
            code="T1",
            name="Their Term",
            start_date=today,
            end_date=today + timedelta(days=60),
        )
    )
    db.flush()
    h = world.h(other)
    assert client.get(f"{API}/app/exams", headers=h).json() == []
    body = {"assessmentId": str(exam.id), "date": today.isoformat(), "startTime": "09:00", "room": "A"}
    assert client.post(f"{API}/app/exams", headers=h, json=body).json()["code"] == "NO_EXAM_ASSESSMENT"
    assert client.post(f"{API}/app/exams/publish", headers=h, json={}).json()["code"] == "NOTHING_TO_PUBLISH"


def test_a_guardian_sees_grades_only_when_the_university_allows_it(client, world, db):
    world.link(fields=["grades", "submission_status", "workload_level"])
    path = f"{API}/app/parent/summary"
    assert client.get(path, headers=world.h(world.guardian)).json()["gpaTrend"] == []  # not allowed by the university
    fields = ["grades", "submission_status", "workload_level"]
    world.inst.settings = {**world.inst.settings, "guardian.allowed_fields": fields}
    db.flush()
    out = client.get(f"{API}/app/parent/summary", headers=world.h(world.guardian)).json()
    assert len(out["gpaTrend"]) == 6 and out["workloadLevel"] and out["upcomingDeadlines"] == []
    assert {c["code"] for c in out["courseProgress"]} == {"CSE470", "CSE422"}
    assert client.get(f"{API}/app/parent/summary", headers=world.h(world.student)).status_code == 403
