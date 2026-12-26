"""Feature 22, early warning: scores, access, sharing and personal workload."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.controllers import controls
from app.controllers.security import SYSTEM_ROLES
from app.models import AdvisorAssignment, AssessmentProgress, Role, RoleWorkload, UserRole, WarningShare
from tests.characterization.conftest import answer

WARNING = "/workload/early-warning"
NOBODY = "00000000-0000-4000-8000-000000000000"
WEEK = dict(overdue=2, completed=4, completed_late=1, planned_hours=30, available_hours=20, blocked=1, due_in_48h=3)


def observe(course, who, title, day, **fields):
    """What the LMS saw for a task due at noon on `monday + day`. `submitted` is hours after the deadline."""
    due = datetime.combine(course.monday + timedelta(days=day), datetime.min.time(), timezone.utc) + timedelta(hours=12)
    if "submitted" in fields:
        fields.update(submission_status="submitted", submitted_at=(due + timedelta(hours=fields.pop("submitted"))).isoformat())
    return dict(student_email=who.email, course_code="cs", external_id=title,
                observed_at=(due + timedelta(days=5)).isoformat(), **fields)


@pytest.fixture
def watched(api, course):
    """Alice shows every signal, Bob is doing well, Cara has no data."""
    days = {"A1": -35, "A2": -28, "A3": -21, "A4": -14}
    course.sync(*(course.task(t, d, 10) for t, d in days.items()), course.task("Later", 5, 10))
    alice, bob = course.alice, course.bob
    api(course.admin, "POST", f"{WARNING}/import", json={"term_id": str(course.term), "observations": [
        observe(course, alice, "A1", -35, submitted=-2, grade_percent=90, tracked_hours=1),
        observe(course, alice, "A2", -28, submitted=5, grade_percent=80, tracked_hours=1, extension_requests=1),
        observe(course, alice, "A3", -21, submission_status="not_submitted", grade_percent=50, extension_requests=1),
        observe(course, alice, "A4", -14, submission_status="not_submitted",
                extended_due_at=(datetime(2026, 3, 1, tzinfo=timezone.utc)).isoformat()),
        *(observe(course, bob, t, d, submitted=-1, grade_percent=85, tracked_hours=9, extension_requests=0)
          for t, d in days.items()),
    ]})
    return course


def test_scores(api, watched, account):
    ines = account("ines", "instructor", watched.section)
    api(ines, "GET", f"{WARNING}/students")
    api(ines, "GET", f"{WARNING}/students?level=High&term_id={watched.term}")
    api(ines, "GET", f"{WARNING}/students?days=20")
    api(ines, "GET", f"{WARNING}/students?offset=1&limit=1")
    api(ines, "GET", f"{WARNING}/students?term_id={NOBODY}")
    api(ines, "GET", f"{WARNING}/students/{watched.alice.id}")
    api(watched.alice, "GET", f"{WARNING}/students")
    api(watched.cara, "GET", f"{WARNING}/students?level=Unscored")
    assert answer(api(ines, "GET", f"{WARNING}/students/{watched.cara.id}")) == (404, "NOT_FOUND")
    api.rows(AssessmentProgress, "student_id", "submission_status", "observed_at", "submitted_at", "extended_due_at",
             "tracked_hours", "grade_percent", "extension_requests")
    api.check("warning_scores")


@pytest.mark.parametrize("second_grade,declined", [(80, True), (80.5, False)])
def test_grade_decline_starts_at_ten_points(api, course, second_grade, declined):
    course.sync(course.task("A1", -20), course.task("A2", -10))
    api(course.admin, "POST", f"{WARNING}/import", json={"term_id": str(course.term), "observations": [
        observe(course, course.alice, "A1", -20, submitted=-1, grade_percent=90),
        observe(course, course.alice, "A2", -10, submitted=-1, grade_percent=second_grade)]})
    [alice] = api(course.alice, "GET", f"{WARNING}/students").json()["students"]
    assert [reason["signal"] for reason in alice["reasons"]] == (["grade_decline"] if declined else [])


def test_wording_when_a_trained_model_gives_the_score(api, course, monkeypatch):
    course.sync(course.task("A1", -10))
    api(course.admin, "POST", f"{WARNING}/import", json={"term_id": str(course.term), "observations": [
        observe(course, course.alice, "A1", -10, submitted=-1, extension_requests=1)]})

    def reasons(*impacts):
        monkeypatch.setattr(controls, "predict_risk", lambda *_, **__: (12, "xgboost_outcomes", impacts))
        return api(course.alice, "GET", f"{WARNING}/students").json()["students"][0]["reasons"]

    assert reasons(0, 0, 0, 0, 5) == [
        {"signal": "extension_requests", "points": 5, "explanation": "Recorded one extension request."}]
    assert reasons(0, 0, 0, 0, 0) == [
        {"signal": "baseline", "points": 12, "explanation": "The model estimated baseline risk without an elevated signal."}]


def test_a_blocked_grant_does_not_borrow_from_another_role(api, watched, account, db):
    """The administrator role still has `users.read`, but the instructor grant no longer opens the section."""
    ines = account("ines", "instructor", watched.section)
    admin_role = db.scalar(select(Role).where(Role.key == "admin"))
    db.add(UserRole(user_id=ines.id, role_id=admin_role.id, scope_type="institution"))
    db.commit()

    def seen():
        return [s["name"] for s in api(ines, "GET", f"{WARNING}/students").json()["students"]]

    assert seen() == ["alice", "bob"]
    override = {"overrides": {"users.read": False}}
    assert api(watched.admin, "PUT", "/auth/admin/permissions/instructor", json=override).status_code == 200
    assert seen() == []
    only_instructor = account("ivan", "instructor", watched.section)
    assert answer(api(only_instructor, "GET", f"{WARNING}/students")) == (403, "PERMISSION_DENIED")


def test_who_sees_whom(api, watched, account):
    scopes = {"instructor": watched.section, "teaching_assistant": watched.section, "coordinator": watched.program,
              "department_head": watched.department}
    seen = {}
    for role in sorted(SYSTEM_ROLES):
        who = account("the_" + role, role, scopes.get(role))
        body = api(who, "GET", f"{WARNING}/students").json()
        seen[role] = [s["name"] for s in body["students"]] if "students" in body else body["code"]
    assert seen == {
        "admin": [], "advisor": [], "coordinator": ["alice", "bob", "cara"], "department_head": ["alice", "bob", "cara"],
        "exam_controller": [], "instructor": ["alice", "bob"], "parent": [], "registrar": [], "student": [],
        "superadmin": [], "support": [], "teaching_assistant": ["alice", "bob"]}


def test_teaching_grant_without_a_scope_is_refused(api, watched, account):
    assert answer(api(account("ines", "instructor"), "GET", f"{WARNING}/students")) == (403, "PERMISSION_DENIED")


def test_advisor_assignments(api, watched, account):
    advisor, path = account("addy", "advisor"), f"{WARNING}/assignments"
    link = {"advisor_id": str(advisor.id), "student_id": str(watched.alice.id), "active": True}
    assert answer(api(watched.admin, "PUT", path, json={**link, "active": False})) == (404, "NOT_FOUND")
    api(watched.admin, "PUT", path, json=link)
    api(advisor, "GET", f"{WARNING}/students")
    api(watched.admin, "PUT", path, json={**link, "active": False})
    api(advisor, "GET", f"{WARNING}/students")
    for wrong in ({"student_id": str(advisor.id)}, {"advisor_id": str(watched.bob.id)}, {"student_id": NOBODY}):
        assert answer(api(watched.admin, "PUT", path, json={**link, **wrong})) == (400, "VALIDATION_FAILED")
    assert answer(api(advisor, "PUT", path, json=link)) == (403, "PERMISSION_DENIED")
    api.rows(AdvisorAssignment, "advisor_id", "student_id", "active")
    api.check("warning_assignments")


def test_import_refusals(api, watched):
    good = observe(watched, watched.alice, "A1", -35, submission_status="not_submitted")

    def send(*observations, who=watched.admin):
        return answer(api(who, "POST", f"{WARNING}/import", json={"term_id": str(watched.term), "observations": observations}))

    assert send(good, good) == (400, "VALIDATION_FAILED")
    assert send({**good, "observed_at": "2026-03-12T00:00:00Z"}) == (400, "VALIDATION_FAILED")  # in the future
    assert send({**good, "external_id": "nope"}) == (400, "VALIDATION_FAILED")
    assert send({**good, "student_email": watched.cara.email}) == (400, "VALIDATION_FAILED")  # other section
    assert send({**good, "extended_due_at": "2026-01-01T00:00:00Z"}) == (400, "VALIDATION_FAILED")
    assert send({**good, "observed_at": "2026-02-04T00:00:00Z"}) == (409, "STALE_PROGRESS")
    assert send({**good, "submission_status": "submitted"}) == (422, None)
    assert send(good, who=watched.alice) == (403, "PERMISSION_DENIED")
    assert send(good) == (200, None)


def test_sharing(api, watched, account, clock):
    registrar, path = account("rita", "registrar"), f"{WARNING}/shares"
    share = {"viewer_email": "Rita@example.com", "role": "registrar", "days": 2}
    api(watched.alice, "GET", path)
    grant = api(watched.alice, "PUT", path, json=share).json()[0]["grant_id"]
    api(watched.alice, "PUT", path, json={**share, "days": 1})  # replaces the first one
    api(registrar, "GET", f"{WARNING}/students")
    api(watched.alice, "DELETE", f"{path}/{grant}")
    api(registrar, "GET", f"{WARNING}/students")
    assert answer(api(watched.alice, "DELETE", f"{path}/{grant}")) == (404, "NOT_FOUND")
    assert answer(api(watched.alice, "PUT", path, json={**share, "role": "support"})) == (400, "VALIDATION_FAILED")
    assert answer(api(watched.alice, "PUT", path, json={**share, "role": "advisor"})) == (422, None)
    assert answer(api(registrar, "GET", path)) == (403, "PERMISSION_DENIED")
    api(watched.alice, "PUT", path, json={**share, "days": 1})
    api.rows(WarningShare, "student_id", "grant_id", "expires_at")
    api.check("warning_sharing")


def test_personal_workload(api, account, clock, db):
    sam, path = account("sam", "student"), f"{WARNING}/me"
    api(sam, "GET", path)
    api(sam, "PUT", f"{path}/student", json=WEEK)
    api(sam, "PUT", f"{path}/student", json={**WEEK, "overdue": 0, "completed_late": 0, "planned_hours": 0,
                                             "available_hours": 0, "blocked": 0, "due_in_48h": 0})
    api(sam, "PUT", f"{path}/student", json={**WEEK, "available_hours": 0})
    api(sam, "GET", path)
    assert answer(api(sam, "PUT", f"{path}/admin", json=WEEK)) == (403, "PERMISSION_DENIED")
    assert answer(api(sam, "PUT", f"{path}/student", json={**WEEK, "completed_late": 5})) == (422, None)
    db.query(RoleWorkload).update({"updated_at": clock.now - timedelta(days=7)})
    db.commit()
    api(sam, "GET", path)  # a week old: asks for new numbers instead of a score
    api.rows(RoleWorkload, "snapshot")
    api.check("warning_personal")
