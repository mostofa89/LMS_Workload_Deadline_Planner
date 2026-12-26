"""F09 integration with the destination's authenticated API, audit log and F06."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.database import utcnow
from app.models import Assessment, Enrollment, GuardianLink, MilestoneDependency, Record

API = "/api/v1"
EVENTS = API + "/app/calendar-events"
ICS = API + "/calendar/export.ics"


@pytest.fixture
def project(db, world):
    task = Assessment(
        section_id=world.s1.id,
        kind="project",
        title="Capstone",
        state="published",
        due_at=utcnow().replace(microsecond=0) + timedelta(days=20),
    )
    db.add(task)
    db.flush()
    return task


def url(project):
    return f"{API}/assessments/{project.id}/milestones"


def edit(mid):
    return f"{API}/milestones/{mid}"


def body(project, title="Proposal", days=5, deps=()):
    return {
        "title": title,
        "due_at": (project.due_at - timedelta(days=days)).isoformat(),
        "depends_on": list(deps),
    }


def create(client, world, project, title, days=5, deps=()):
    response = client.post(url(project), headers=world.h(world.instructor), json=body(project, title, days, deps))
    assert response.status_code == 201, response.text
    return next(item["id"] for item in response.json() if item["title"] == title)


def audits(db, project):
    return db.scalars(
        select(Record).where(Record.target_id == project.id, Record.action == "academic.milestone_saved")
    ).all()


def test_milestone_contract_and_order(client, world, project, db):
    h = world.h(world.instructor)
    assert client.get(url(project), headers=h).json() == []
    a = create(client, world, project, "A", 0)
    b = create(client, world, project, "B", 4, [a])
    c = create(client, world, project, "C", 4, [b])
    rows = client.get(url(project), headers=world.h(world.student)).json()
    assert [row["id"] for row in rows] == [b, c, a]
    assert [row["position"] for row in rows] == [1, 2, 0]
    assert rows[0]["warnings"] == ["Due before its dependency 'A'."]
    assert not rows[1]["warnings"]
    change = dict(body(project, "Updated", 1, [a]), deliverable="PDF", progress=35, weight=12.5)
    response = client.put(edit(c), headers=h, json=change)
    assert response.status_code == 200
    current = response.json()[1]
    assert datetime.fromisoformat(current.pop("due_at")) == project.due_at - timedelta(days=1)
    assert current == dict(
        id=c,
        title="Updated",
        position=2,
        weight=12.5,
        progress=35,
        deliverable="PDF",
        depends_on=[a],
        warnings=["Due before its dependency 'A'."],
    )
    records = audits(db, project)
    assert len(records) == 4
    assert all(
        r.actor_id == world.instructor.id
        and r.institution_id == world.inst.id
        and r.target_type == "assessment"
        and r.category == "academic"
        for r in records
    )
    assert any(r.summary == "Milestone 'Updated' saved" for r in records)
    clear = client.put(edit(c), headers=h, json=body(project, "Clear", 1))
    assert clear.json()[1]["depends_on"] == [] and clear.json()[1]["warnings"] == []


@pytest.mark.parametrize("kind", ["duplicate", "self", "missing", "different_project"])
def test_invalid_dependencies(client, world, project, db, kind):
    first = create(client, world, project, "A")
    second = create(client, world, project, "B", deps=[first])
    h = world.h(world.instructor)
    if kind == "different_project":
        another = Assessment(
            section_id=world.s1.id, kind="project", title="Another", state="published", due_at=project.due_at
        )
        db.add(another)
        db.flush()
        deps = [create(client, world, another, "Other")]
    else:
        deps = {"duplicate": [first, first], "self": [second], "missing": [str(uuid.uuid4())]}[kind]
    before = client.get(url(project), headers=h).json()
    data = body(project, "Invalid", 3, deps)
    rejected = client.put(edit(second), headers=h, json=data)
    assert rejected.status_code == 422 and rejected.json()["code"] == "VALIDATION_FAILED"
    if kind != "self":
        assert client.post(url(project), headers=h, json=data).status_code == 422
    assert client.get(url(project), headers=h).json() == before
    assert len(audits(db, project)) == 2


@pytest.mark.parametrize("indirect", [False, True])
def test_cycle_rolls_back_flushed_edit_and_edges(client, world, project, db, indirect):
    root = create(client, world, project, "Root")
    a = create(client, world, project, "A", deps=[root])
    b = create(client, world, project, "B", deps=[a])
    end = create(client, world, project, "C", deps=[b]) if indirect else b
    h = world.h(world.instructor)
    before = client.get(url(project), headers=h).json()
    before_audits = {r.id for r in audits(db, project)}
    changed = dict(body(project, "Rejected", 8, [end]), weight=90, progress=95, deliverable="Changed")
    response = client.put(edit(a), headers=h, json=changed)
    assert response.status_code == 422 and response.json()["code"] == "DEPENDENCY_CYCLE"
    assert client.get(url(project), headers=h).json() == before
    assert db.scalar(
        select(MilestoneDependency.depends_on_id).where(MilestoneDependency.milestone_id == uuid.UUID(a))
    ) == uuid.UUID(root)
    assert {r.id for r in audits(db, project)} == before_audits
    assert "Rejected" not in client.get(ICS, headers=world.h(world.student)).text


@pytest.mark.parametrize(
    "field,value",
    [
        ("title", ""),
        ("title", "x" * 201),
        ("deliverable", "x" * 301),
        ("progress", -1),
        ("progress", 101),
        ("weight", -0.1),
        ("weight", 101),
        ("due_at", "2026-11-11T11:00:00"),
        ("depends_on", ["bad-id"]),
    ],
)
def test_field_validation(client, world, project, db, field, value):
    response = client.post(url(project), headers=world.h(world.instructor), json={**body(project), field: value})
    assert response.status_code == 422 and response.json()["code"] == "VALIDATION_FAILED"
    assert response.json()["details"]["fields"][0]["field"].split(".")[0] == field
    assert not audits(db, project)


def test_parent_deadline_and_project_kind(client, world, project, db):
    h = world.h(world.instructor)
    mid = create(client, world, project, "Equal", 0)
    late = body(project, days=-1)
    for response in (client.post(url(project), headers=h, json=late), client.put(edit(mid), headers=h, json=late)):
        assert response.status_code == 422 and response.json()["code"] == "VALIDATION_FAILED"
    assert len(audits(db, project)) == 1
    project.kind = "quiz"
    db.flush()
    assert client.post(url(project), headers=h, json=body(project)).status_code == 422


def test_scope_and_ta_narrowing(client, world, project, db):
    mid = create(client, world, project, "Existing")
    data = body(project)
    assert client.get(url(project)).status_code == 401
    assert client.post(url(project), json=data).status_code == 401
    assert client.put(edit(mid), json=data).status_code == 401
    world.ta.roles[0].granted_capabilities = ["assessment.read", "course.read"]
    db.flush()
    for user in [world.student, world.ta, world.other_student, world.instructor2, world.guardian]:
        h = world.h(user)
        readable = user in (world.student, world.ta)
        assert client.get(url(project), headers=h).status_code == (200 if readable else 404)
        for result in [
            client.post(url(project), headers=h, json=data),
            client.put(edit(mid), headers=h, json=data),
        ]:
            assert result.status_code == (403 if readable else 404)
            assert result.json()["code"] == ("PERMISSION_DENIED" if readable else "NOT_FOUND")
    assert client.put(edit(uuid.uuid4()), headers=world.h(world.instructor), json=data).status_code == 404
    assert len(audits(db, project)) == 1
    world.ta.roles[0].granted_capabilities = ["assessment.read", "assessment.update"]
    db.flush()
    assert client.put(edit(mid), headers=world.h(world.ta), json=data).status_code == 200


def test_institution_boundary(client, world, project, db):
    mid = create(client, world, project, "Private")
    world.instructor.institution_id = world.inst2.id
    db.flush()
    h = world.h(world.instructor)
    assert client.get(url(project), headers=h).status_code == 404
    assert client.post(url(project), headers=h, json=body(project)).status_code == 404
    assert client.put(edit(mid), headers=h, json=body(project)).status_code == 404
    assert len(audits(db, project)) == 1


def test_student_visibility(client, world, project, db):
    create(client, world, project, "Private")
    for state, canceled in [("draft", None), ("published", utcnow())]:
        project.state, project.canceled_at = state, canceled
        db.flush()
        assert client.get(url(project), headers=world.h(world.student)).status_code == 404
        assert client.get(url(project), headers=world.h(world.instructor)).status_code == 200
    project.canceled_at = None
    db.scalar(
        select(Enrollment).where(Enrollment.student_id == world.student.id, Enrollment.section_id == world.s1.id)
    ).status = "dropped"
    db.flush()
    assert client.get(url(project), headers=world.h(world.student)).status_code == 404


def test_archive_read_only(client, world, project, db):
    mid = create(client, world, project, "Original")
    assert client.post(f"{API}/terms/{world.term.id}/archive", headers=world.h(world.registrar)).status_code == 200
    h = world.h(world.instructor)
    for response in [
        client.post(url(project), headers=h, json=body(project)),
        client.put(edit(mid), headers=h, json=body(project)),
    ]:
        assert response.status_code == 409 and response.json()["code"] == "TERM_ARCHIVED"
    assert client.get(url(project), headers=h).json()[0]["title"] == "Original"
    assert len(audits(db, project)) == 1


def test_calendar_and_ics_after_create_and_edit(client, world, project, db):
    db.add(
        GuardianLink(
            guardian_id=world.guardian.id,
            student_id=world.student.id,
            status="active",
            verified_at=utcnow(),
            student_consented_at=utcnow(),
            permitted_fields=["deadlines"],
        )
    )
    db.flush()
    mid = create(client, world, project, "Proposal", 8)
    for title, days in [("Proposal", 8), ("Final report", 2)]:
        due = project.due_at - timedelta(days=days)
        if title == "Final report":
            change = dict(body(project, title, days), deliverable="Private report")
            assert client.put(edit(mid), headers=world.h(world.instructor), json=change).status_code == 200
        for user in [world.student, world.instructor, world.guardian]:
            guardian = user == world.guardian
            event_id = (f"g-{world.student.id.hex[:8]}-" if guardian else "") + "m-" + mid
            h = world.h(user)
            rows = client.get(EVENTS, headers=h).json()
            (event,) = [e for e in rows if e["id"] == event_id]
            assert event["title"] == ("Student: " if guardian else "") + title
            assert datetime.fromisoformat(event["start"]) == due
            assert event["type"] == "project_milestone"
            ics = client.get(ICS, headers=h).text.replace("\r\n ", "")
            uid = f"UID:{event_id}@workloadhub"
            assert ics.count(uid) == 1
            entry = ics.split(uid)[1].split("END:VEVENT")[0]
            assert title in entry and "DTSTART:" + due.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ") in entry
            if guardian:
                assert "Private report" not in ics and "Private report" not in event["description"]
            if title == "Final report":
                assert "Proposal" not in ics and "Proposal" not in str(rows)
    assert mid not in client.get(ICS, headers=world.h(world.other_student)).text
