"""ACAD-*: late policy boundaries, effective due date, extensions workflow,
penalty waiver, publication warnings, rescheduling, milestones."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
import time_machine
from sqlalchemy import select

from app.controllers.data_types import PolicyValues
from app.controllers.domains.grading import adjusted_score, evaluate_late
from app.models.models import AuditEvent, LatePolicy, Notification
from app.utils import utcnow
from tests.factories import make_assessment, request_extension

API = "/api/v1"
DUE = datetime(2026, 11, 20, 17, 59, tzinfo=UTC)
PER_DAY = PolicyValues("per_day", grace_minutes=15, percent_per_day=10, max_deduction_percent=30, hard_cutoff_hours=96)


# ACAD-01 late-policy boundaries (unit)
@pytest.mark.parametrize(
    "offset,accepted,late,days,penalty",
    [
        (timedelta(0), True, False, 0, 0),  # exactly at due
        (timedelta(seconds=-1), True, False, 0, 0),
        (timedelta(minutes=15), True, False, 0, 0),  # grace end inclusive
        (timedelta(minutes=15, seconds=1), True, True, 1, 10),  # first second after grace
        (timedelta(hours=24, minutes=15), True, True, 1, 10),  # exactly one day after grace
        (timedelta(hours=24, minutes=15, seconds=1), True, True, 2, 20),
        (timedelta(hours=95), True, True, 4, 30),  # capped at 30
        (timedelta(hours=96), True, True, 4, 30),  # cutoff inclusive
        (timedelta(hours=96, seconds=1), False, True, 0, 0),  # after hard cutoff
    ],
)
def test_per_day_policy_boundaries(offset, accepted, late, days, penalty):
    r = evaluate_late(PER_DAY, DUE, DUE + offset)
    assert (r.accepted, r.is_late, r.late_days, r.penalty_percent) == (accepted, late, days, penalty)


@pytest.mark.parametrize("mode", ["no_late", "grace_only"])
def test_no_late_and_grace_only(mode):
    p = PolicyValues(mode, grace_minutes=10, percent_per_day=0, max_deduction_percent=0, hard_cutoff_hours=None)
    assert evaluate_late(p, DUE, DUE + timedelta(minutes=10)).accepted
    assert not evaluate_late(p, DUE, DUE + timedelta(minutes=10, seconds=1)).accepted


def test_adjusted_score_and_waiver():
    assert adjusted_score(80, 20, False) == 64
    assert adjusted_score(80, 20, True) == 80
    assert adjusted_score(None, 20, False) is None


# ACAD-02 extension shifts the late-penalty calculation (integration)
def test_approved_extension_shifts_effective_due_and_penalty(client, world, db):
    a = make_assessment(db, world.s1, due=utcnow() + timedelta(days=1))
    db.add(
        LatePolicy(
            institution_id=world.inst.id,
            course_id=world.c1.id,
            mode="per_day",
            grace_minutes=0,
            percent_per_day=10,
            max_deduction_percent=50,
            hard_cutoff_hours=None,
        )
    )
    db.flush()
    s0, s1 = world.students[0], world.students[1]
    new_due = a.due_at + timedelta(days=3)
    ext = request_extension(client, world.h(s0), a, "Medical appointment clash", new_due)
    assert ext.status_code == 201, ext.text
    r = client.post(
        f"{API}/extensions/{ext.json()['id']}/decision",
        headers=world.h(world.instructor),
        json={"action": "approve", "comment": "Approved with documentation"},
    )
    assert r.json()["status"] == "approved" and r.json()["status_label"] == "Extension approved"
    view = client.get(f"{API}/assessments/{a.id}", headers=world.h(s0)).json()
    assert view["has_extension"] and datetime.fromisoformat(view["effective_due_at"]) == new_due
    with time_machine.travel(a.due_at + timedelta(days=2), tick=False):
        on_time = client.post(f"{API}/assessments/{a.id}/submission", headers=world.h(s0), json={"body": "done"})
        late = client.post(f"{API}/assessments/{a.id}/submission", headers=world.h(s1), json={"body": "done"})
    assert on_time.json()["is_late"] is False and on_time.json()["penalty_percent"] == 0
    assert late.json()["is_late"] is True and late.json()["late_days"] == 2 and late.json()["penalty_percent"] == 20
    # The extension applies to that student only
    assert client.get(f"{API}/assessments/{a.id}", headers=world.h(s1)).json()["has_extension"] is False


def test_extension_boundary_exactly_at_new_due_is_on_time(client, world, db):
    a = make_assessment(db, world.s1, due=utcnow() + timedelta(days=1))
    new_due = a.due_at + timedelta(days=1)
    ext = request_extension(client, world.h(world.student), a, "Sports tournament travel", new_due)
    client.post(
        f"{API}/extensions/{ext.json()['id']}/decision",
        headers=world.h(world.instructor),
        json={"action": "approve", "comment": "OK for travel"},
    )
    with time_machine.travel(new_due, tick=False):
        r = client.post(f"{API}/assessments/{a.id}/submission", headers=world.h(world.student), json={"body": "x"})
    assert r.json()["is_late"] is False


# ACAD-03 routing to coordinator, counter-offer, withdrawal, comments required
def test_long_extension_requires_coordinator(client, world, db):
    a = make_assessment(db, world.s1, due=utcnow() + timedelta(days=2))
    ext = request_extension(
        client, world.h(world.student), a, "Extended illness with certificate", a.due_at + timedelta(days=10)
    ).json()
    assert ext["requires_coordinator"]
    r = client.post(
        f"{API}/extensions/{ext['id']}/decision",
        headers=world.h(world.instructor),
        json={"action": "approve", "comment": "Supportive; needs coordinator"},
    )
    assert r.json()["status"] == "pending_coordinator"
    assert (
        client.post(
            f"{API}/extensions/{ext['id']}/decision",
            headers=world.h(world.instructor),
            json={"action": "approve", "comment": "trying again"},
        ).status_code
        == 403
    )
    r = client.post(
        f"{API}/extensions/{ext['id']}/decision",
        headers=world.h(world.coordinator),
        json={"action": "approve", "comment": "Approved at program level"},
    )
    assert r.json()["status"] == "approved"
    assert [e["action"] for e in r.json()["events"]] == ["requested", "approved_pending_coordinator", "approved"]


def test_counter_offer_accept_and_decline(client, world, db):
    a = make_assessment(db, world.s1, due=utcnow() + timedelta(days=2))
    s = world.h(world.student)
    ext = request_extension(client, s, a, "Two exams on the same day", a.due_at + timedelta(days=4)).json()
    bad = client.post(
        f"{API}/extensions/{ext['id']}/decision",
        headers=world.h(world.instructor),
        json={"action": "counter", "comment": "ok"},
    )
    assert bad.status_code == 422  # comment too short + no date
    counter = (a.due_at + timedelta(days=2)).isoformat()
    r = client.post(
        f"{API}/extensions/{ext['id']}/decision",
        headers=world.h(world.instructor),
        json={"action": "counter", "comment": "Two days is the most I can offer", "counter_due_at": counter},
    )
    assert r.json()["status"] == "countered"
    r = client.post(f"{API}/extensions/{ext['id']}/counter-response", headers=s, json={"accept": True})
    assert r.json()["status"] == "approved"
    assert datetime.fromisoformat(r.json()["approved_due_at"]) == datetime.fromisoformat(counter)


def test_withdraw_and_duplicate_open_request(client, world, db):
    a = make_assessment(db, world.s1)
    s = world.h(world.student)
    body = {
        "assessment_id": str(a.id),
        "reason": "Need more time please",
        "requested_due_at": (a.due_at + timedelta(days=1)).isoformat(),
    }
    ext = client.post(f"{API}/extensions", headers=s, json=body).json()
    assert client.post(f"{API}/extensions", headers=s, json=body).status_code == 409
    assert client.post(f"{API}/extensions/{ext['id']}/withdraw", headers=s).json()["status"] == "withdrawn"
    assert client.post(f"{API}/extensions", headers=s, json=body).status_code == 201
    early = {**body, "requested_due_at": (a.due_at - timedelta(hours=1)).isoformat()}
    assert client.post(f"{API}/extensions", headers=world.h(world.students[2]), json=early).status_code == 422


# ACAD-04 late refusal, waiver
def test_hard_cutoff_refuses_and_waiver_requires_reason_and_authority(client, world, db):
    a = make_assessment(db, world.s1, due=utcnow() + timedelta(hours=1))
    with time_machine.travel(a.due_at + timedelta(days=6)):
        r = client.post(f"{API}/assessments/{a.id}/submission", headers=world.h(world.student), json={"body": "x"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "LATE_NOT_ACCEPTED"
    with time_machine.travel(a.due_at + timedelta(hours=30)):
        sub = client.post(
            f"{API}/assessments/{a.id}/submission", headers=world.h(world.students[1]), json={"body": "x"}
        ).json()
    assert sub["is_late"] and sub["penalty_percent"] == 20  # default policy: 15 min grace, 10%/day
    g = client.post(f"{API}/submissions/{sub['id']}/grade", headers=world.h(world.instructor), json={"raw_score": 90})
    assert g.json()["adjusted_score"] == 72
    assert (
        client.post(
            f"{API}/submissions/{sub['id']}/waive",
            headers=world.h(world.ta),
            json={"reason": "Medical certificate provided"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"{API}/submissions/{sub['id']}/waive", headers=world.h(world.instructor), json={"reason": "ok"}
        ).status_code
        == 422
    )
    w = client.post(
        f"{API}/submissions/{sub['id']}/waive",
        headers=world.h(world.instructor),
        json={"reason": "Medical certificate provided"},
    )
    assert w.json()["adjusted_score"] == 90 and w.json()["waived"]
    ev = db.scalar(select(AuditEvent).where(AuditEvent.action == "academic.penalty_waived"))
    assert ev.meta["reason"] == "Medical certificate provided"
    assert db.scalar(
        select(Notification).where(Notification.kind == "grade_posted", Notification.user_id == world.students[1].id)
    )


def test_grade_cannot_exceed_max_marks(client, world, db):
    a = make_assessment(db, world.s1)
    sub = client.post(f"{API}/assessments/{a.id}/submission", headers=world.h(world.student), json={"body": "x"}).json()
    assert (
        client.post(
            f"{API}/submissions/{sub['id']}/grade", headers=world.h(world.instructor), json={"raw_score": 101}
        ).status_code
        == 422
    )


# ACAD-05 publication with warnings and confirmed reschedule
def test_publish_warns_on_clash_and_requires_confirmation(client, world, db):
    due = (utcnow() + timedelta(days=9)).replace(hour=10, minute=0, second=0, microsecond=0)
    make_assessment(db, world.s2, kind="exam", weight=30, due=due)
    h = world.h(world.instructor)
    a = client.post(
        f"{API}/assessments",
        headers=h,
        json={
            "section_id": str(world.s1.id),
            "kind": "project",
            "title": "Milestone demo",
            "weight": 20,
            "due_at": (due + timedelta(hours=6)).isoformat(),
            "estimated_effort_hours": 8,
        },
    ).json()
    chk = client.get(f"{API}/assessments/{a['id']}/check", headers=h).json()
    assert chk["warnings"][0]["code"] == "CLASH" and chk["warnings"][0]["affected_students"] == 12
    assert chk["suggestions"] and all(s["clashing_students"] == 0 for s in chk["suggestions"])
    r = client.post(f"{API}/assessments/{a['id']}/publish", headers=h, json={})
    assert r.status_code == 409 and r.json()["error"]["code"] == "PUBLISH_WARNINGS"
    r = client.post(f"{API}/assessments/{a['id']}/publish", headers=h, json={"confirm_warnings": True})
    assert r.status_code == 200 and r.json()["state"] == "published"
    assert db.scalar(select(Notification).where(Notification.kind == "assessment_published"))


def test_reschedule_needs_confirmation_and_notifies_students(client, world, db):
    a = make_assessment(db, world.s1, weight=5)
    h = world.h(world.instructor)
    new_due = (a.due_at + timedelta(days=1)).isoformat()
    r = client.patch(f"{API}/assessments/{a.id}", headers=h, json={"expected_version": a.version, "due_at": new_due})
    assert r.status_code == 409 and r.json()["error"]["code"] == "RESCHEDULE_CONFIRMATION_REQUIRED"
    r = client.patch(
        f"{API}/assessments/{a.id}",
        headers=h,
        json={"expected_version": a.version, "due_at": new_due, "confirm_reschedule": True},
    )
    assert r.status_code == 200
    n = db.scalars(select(Notification).where(Notification.kind == "assessment_rescheduled")).all()
    assert len(n) == 12 and "Why" not in n[0].why and n[0].why
    stale = client.patch(f"{API}/assessments/{a.id}", headers=h, json={"expected_version": 1, "title": "x"})
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "VERSION_CONFLICT"


def test_scheduled_publication_job(client, world, db):
    from app.controllers.domains.assessments import publish_scheduled

    h = world.h(world.instructor)
    a = client.post(
        f"{API}/assessments",
        headers=h,
        json={
            "section_id": str(world.s1.id),
            "kind": "quiz",
            "title": "Quiz 3",
            "weight": 2,
            "due_at": (utcnow() + timedelta(days=10)).isoformat(),
        },
    ).json()
    at = utcnow() + timedelta(days=1)
    r = client.post(f"{API}/assessments/{a['id']}/publish", headers=h, json={"publish_at": at.isoformat()})
    assert r.json()["state"] == "scheduled"
    assert publish_scheduled(db, utcnow()) == 0
    assert publish_scheduled(db, at + timedelta(minutes=1)) == 1
    assert publish_scheduled(db, at + timedelta(minutes=2)) == 0  # idempotent


def test_naive_datetimes_are_rejected(client, world):
    r = client.post(
        f"{API}/assessments",
        headers=world.h(world.instructor),
        json={"section_id": str(world.s1.id), "kind": "quiz", "title": "Quiz", "due_at": "2026-12-01T10:00:00"},
    )
    assert r.status_code == 422


# ACAD-06 milestones
def test_milestones_dependencies_and_cycle_detection(client, world, db):
    p = make_assessment(db, world.s1, kind="project", weight=30, due=utcnow() + timedelta(days=30))
    h = world.h(world.instructor)
    m1 = client.post(
        f"{API}/assessments/{p.id}/milestones",
        headers=h,
        json={"title": "Proposal", "due_at": (utcnow() + timedelta(days=5)).isoformat(), "weight": 10},
    ).json()[0]
    ms = client.post(
        f"{API}/assessments/{p.id}/milestones",
        headers=h,
        json={"title": "Prototype", "due_at": (utcnow() + timedelta(days=3)).isoformat(), "depends_on": [m1["id"]]},
    ).json()
    proto = next(m for m in ms if m["title"] == "Prototype")
    assert proto["warnings"]  # due before its dependency
    r = client.put(
        f"{API}/milestones/{m1['id']}",
        headers=h,
        json={"title": "Proposal", "due_at": (utcnow() + timedelta(days=5)).isoformat(), "depends_on": [proto["id"]]},
    )
    assert r.status_code == 422 and r.json()["error"]["code"] == "DEPENDENCY_CYCLE"
    late = client.post(
        f"{API}/assessments/{p.id}/milestones",
        headers=h,
        json={"title": "After", "due_at": (utcnow() + timedelta(days=40)).isoformat()},
    )
    assert late.status_code == 422


def test_csv_import_is_all_or_nothing_with_row_errors(client, world, db):
    h = world.h(world.instructor)
    good = "email\n" + world.other_student.email + "\n"
    bad = (
        good
        + "not-an-email\nunknown@campus-test.edu\n"
        + world.instructor.email
        + "\n"
        + world.other_student.email
        + "\n"
    )
    r = client.post(
        f"{API}/sections/{world.s1.id}/enrollments/import",
        headers=h,
        files={"file": ("roster.csv", bad.encode(), "text/csv")},
    )
    rep = r.json()
    assert rep["applied"] is False and {e["row"] for e in rep["errors"]} == {3, 4, 5, 6}
    roster = client.get(f"{API}/sections/{world.s1.id}/roster", headers=h).json()
    assert world.other_student.email not in {x["email"] for x in roster}
    r = client.post(
        f"{API}/sections/{world.s1.id}/enrollments/import",
        headers=h,
        files={"file": ("roster.csv", good.encode(), "text/csv")},
    )
    assert r.json()["applied"] and r.json()["enrolled"] == 1
