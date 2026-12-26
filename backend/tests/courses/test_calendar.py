"""F06 contracts on the migrated PostgreSQL schema, with real sessions."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.models import (
    Assessment,
    DueDateOverride,
    Enrollment,
    ExamSession,
    GuardianLink,
    Milestone,
    StudyBlock,
    Submission,
)

EVENTS = "/api/v1/app/calendar-events"
ICS = "/api/v1/calendar/export.ics"
NOW = datetime(2026, 10, 15, 12, tzinfo=timezone.utc)


@pytest.fixture
def calendar(db, world, monkeypatch):
    monkeypatch.setattr("app.controllers.calendar.utcnow", lambda: NOW)

    def add(model, **kw):
        obj = model(**kw)
        db.add(obj)
        db.flush()
        return obj

    def task(title, days, kind="assignment", **kw):
        kw.setdefault("state", "published")
        return add(
            Assessment, section_id=world.s1.id, title=title, due_at=NOW + timedelta(days=days), kind=kind, **kw
        )

    project = task("Team project", 10, "project", description="Summary\nPrivate details")
    milestone = add(
        Milestone, assessment_id=project.id, title="Proposal", deliverable="Report", due_at=NOW + timedelta(days=2)
    )
    quiz = task("Quiz", -1, "quiz")
    add(DueDateOverride, assessment_id=quiz.id, student_id=world.student.id, due_at=NOW + timedelta(hours=72))
    add(DueDateOverride, assessment_id=quiz.id, student_id=world.students[1].id, due_at=NOW - timedelta(days=2))
    add(Submission, student_id=world.student.id, assessment_id=project.id, submitted_at=NOW)
    exam = task("Final", 5, "exam")
    sitting = add(
        ExamSession,
        assessment_id=exam.id,
        term_id=world.term.id,
        starts_at=NOW + timedelta(days=4),
        duration_minutes=90,
        room="A1",
    )
    block = add(
        StudyBlock,
        student_id=world.student.id,
        assessment_id=project.id,
        start_at=NOW,
        end_at=NOW + timedelta(hours=1),
    )
    add(
        StudyBlock, student_id=world.student.id, start_at=NOW - timedelta(days=17), end_at=NOW - timedelta(days=16)
    )
    for hidden in (task("Draft", 1, "project", state="draft"), task("Canceled", 1, "project", canceled_at=NOW)):
        add(Milestone, assessment_id=hidden.id, title="Hidden", due_at=NOW)
    return SimpleNamespace(
        project=project, milestone=milestone, quiz=quiz, sitting=sitting, block=block, task=task
    )


def events(client, world, user):
    response = client.get(EVENTS, headers=world.h(user))
    assert response.status_code == 200
    return response.json()


def test_effective_dates_status_and_order(client, world, calendar):
    rows = events(client, world, world.student)
    assert [r["title"] for r in rows] == [
        "Study: Team project",
        "Proposal",
        "Quiz",
        "CSE470 Final",
        "Final",
        "Team project",
    ]
    starts = [datetime.fromisoformat(r["start"]) for r in rows]
    assert starts == sorted(starts)
    assert starts[2] == NOW + timedelta(hours=72)
    assert rows[2]["id"] == f"a-{calendar.quiz.id}" and rows[2]["status"] == "due_soon"
    assert rows[-1]["status"] == "submitted" and rows[-1]["description"] == "Summary"
    assert rows[1] == {
        "id": f"m-{calendar.milestone.id}",
        "title": "Proposal",
        "description": "Report",
        "type": "project_milestone",
        "courseId": str(world.s1.id),
        "courseCode": "CSE470",
        "courseColor": world.c1.color,
        "start": rows[1]["start"],
        "allDay": False,
        "status": "due_soon",
    }
    assert starts[1] == NOW + timedelta(days=2)
    peer = events(client, world, world.students[1])
    assert peer[0]["status"] == "overdue" and datetime.fromisoformat(peer[0]["start"]) == NOW - timedelta(days=1)
    assert peer[-1]["status"] == "upcoming"


def test_exam_and_private_blocks(client, world, calendar):
    rows = events(client, world, world.student)
    assert rows[0]["id"] == f"s-{calendar.block.id}" and rows[0]["type"] == "study_session"
    assert rows[3]["id"] == f"x-{calendar.sitting.id}" and rows[3]["location"] == "A1"
    assert datetime.fromisoformat(rows[3]["end"]) == NOW + timedelta(days=4, minutes=90)
    for user in (world.instructor, world.students[1]):
        assert all(e["type"] != "study_session" for e in events(client, world, user))
    assert [e["id"] for e in events(client, world, world.registrar)] == [f"x-{calendar.sitting.id}"]


def test_calendar_scope_and_auth(client, world, calendar, db):
    for url in (EVENTS, ICS):
        assert client.get(url).status_code == 401
    for user in (world.other_student, world.instructor2, world.advisor):
        assert events(client, world, user) == []
        assert "BEGIN:VEVENT" not in client.get(ICS, headers=world.h(user)).text
    assert any(e["id"] == f"m-{calendar.milestone.id}" for e in events(client, world, world.instructor))
    enrollment = db.scalars(
        select(Enrollment).where(Enrollment.student_id == world.student.id, Enrollment.section_id == world.s1.id)
    ).one()
    enrollment.status = "dropped"
    db.flush()
    assert events(client, world, world.student) == []


@pytest.fixture
def link(world, db):
    row = GuardianLink(
        guardian_id=world.guardian.id,
        student_id=world.student.id,
        status="active",
        verified_at=NOW,
        student_consented_at=NOW,
        permitted_fields=["deadlines"],
    )
    db.add(row)
    db.flush()
    return row


def test_guardian_consent_and_status_privacy(client, world, calendar, link, db):
    rows = events(client, world, world.guardian)
    prefix = f"g-{world.student.id.hex[:8]}-"
    assert len(rows) == 4
    assert rows[0]["id"] == prefix + "m-" + str(calendar.milestone.id)
    assert rows[0]["title"] == "Student: Proposal" and rows[0]["courseId"] == str(world.c1.id)
    assert rows[1]["id"] == prefix + str(calendar.quiz.id)
    assert datetime.fromisoformat(rows[1]["start"]) == NOW + timedelta(hours=72)
    assert all(r["status"] == "upcoming" for r in rows)
    assert all(r["description"] == "Deadline for Student 0" for r in rows)
    link.permitted_fields = ["deadlines", "submission_status"]
    db.flush()
    shared = events(client, world, world.guardian)
    assert shared[-1]["status"] == "submitted" and shared[1]["status"] == "due_soon"
    world.inst.settings = {"guardian.allowed_fields": ["deadlines"]}
    db.flush()
    assert events(client, world, world.guardian) == rows
    world.inst.settings = {"guardian.allowed_fields": []}
    db.flush()
    assert events(client, world, world.guardian) == []


@pytest.mark.parametrize(
    "field,value",
    [
        ("status", "pending"),
        ("verified_at", None),
        ("student_consented_at", None),
        ("revoked_at", NOW),
        ("permitted_fields", ["submission_status"]),
    ],
)
def test_guardian_denied_in_both_formats(client, world, calendar, link, db, field, value):
    h = world.h(world.guardian)
    assert "Proposal" in client.get(ICS, headers=h).text
    setattr(link, field, value)
    db.flush()
    assert events(client, world, world.guardian) == []
    assert "BEGIN:VEVENT" not in client.get(ICS, headers=h).text


def test_foreign_institution_link_and_enrollment(client, world, calendar, link, db):
    world.student.institution_id = world.inst2.id
    db.flush()
    for user in (world.student, world.guardian):
        assert events(client, world, user) == []
        assert "BEGIN:VEVENT" not in client.get(ICS, headers=world.h(user)).text


def test_export_filters_times_and_escaping(client, world, calendar):
    calendar.task("Expired", -8)
    calendar.task("Boundary", -7)
    title = "A,B;C\\D\n" + ("\u09ac" * 45)
    calendar.task(title, 1)
    response = client.get(ICS, headers=world.h(world.student))
    assert response.status_code == 200 and response.headers["content-type"] == "text/calendar; charset=utf-8"
    assert response.headers["content-disposition"] == 'attachment; filename="deadlines.ics"'
    assert response.content.startswith(b"BEGIN:VCALENDAR\r\n") and response.content.endswith(b"END:VCALENDAR\r\n")
    assert all(len(line) <= 75 for line in response.content.split(b"\r\n"))
    data = response.text.replace("\r\n ", "")
    assert "A\\,B\\;C\\\\D\\n" + ("\u09ac" * 45) in data
    assert "Boundary" in data and "Expired" not in data
    assert "Study:" not in data and "Hidden" not in data and "Draft" not in data and "Canceled" not in data
    assert f"UID:m-{calendar.milestone.id}@workloadhub" in data and "CSE470 Proposal" in data
    assert "DTSTART:20261018T120000Z\r\nDTEND:20261018T123000Z" in data
    assert "DTSTART:20261019T120000Z\r\nDTEND:20261019T133000Z" in data


def test_no_link_or_unshared_fields(client, world, calendar):
    assert events(client, world, world.guardian) == []
    assert "BEGIN:VEVENT" not in client.get(ICS, headers=world.h(world.guardian)).text


def test_guardian_windows_and_effective_order(client, world, calendar, link, db):
    past = calendar.task("Extended", -40)
    db.add(DueDateOverride(assessment_id=past.id, student_id=world.student.id, due_at=NOW + timedelta(days=1)))
    calendar.task("Outside", -31)
    calendar.task("Spread", 126)
    calendar.task("After spread", 127)
    db.add(Milestone(assessment_id=calendar.project.id, title="Old", due_at=NOW - timedelta(days=31)))
    db.flush()
    rows = events(client, world, world.guardian)
    titles = [row["title"] for row in rows]
    assert titles[0] == "Student: Extended" and titles[-1] == "Student: Spread"
    assert {"Student: Outside", "Student: After spread", "Student: Old"}.isdisjoint(titles)
    assert "Student: Extended" in client.get(ICS, headers=world.h(world.guardian)).text


def test_narrowed_staff_calendar(client, world, calendar, db):
    grant = world.ta.roles[0]
    assert events(client, world, world.ta)
    grant.granted_capabilities = ["course.read"]
    db.flush()
    assert events(client, world, world.ta) == []
    assert "BEGIN:VEVENT" not in client.get(ICS, headers=world.h(world.ta)).text


def test_standalone_study_block_and_canceled_exam(client, world, calendar, db):
    db.add(StudyBlock(student_id=world.student.id, start_at=NOW, end_at=NOW + timedelta(minutes=30)))
    db.get(Assessment, calendar.sitting.assessment_id).canceled_at = NOW
    db.flush()
    rows = events(client, world, world.student)
    standalone = next(e for e in rows if e["title"] == "Study block")
    assert standalone["courseId"] == "" and standalone["courseColor"] == "#64748b"
    assert all(e["type"] != "exam" for e in rows)
    assert events(client, world, world.registrar) == []
    assert "Study block" not in client.get(ICS, headers=world.h(world.student)).text
