"""Who is kept out of these features. Work of another institution looks as if it did not exist (404)."""

from __future__ import annotations

import uuid

import pytest

from app.models import Department, GuardianLink, Program, UserRole
from tests.coursework.conftest import COMMUNITY, COURSES, DASHBOARD, REPORTS, WORK, ahead
from tests.coursework.test_extensions import ask, submit


@pytest.fixture(params=["instructor", "coordinator", "advisor", "department_head", "admin", "superadmin"])
def outsider(request, account, other_institution):
    """Staff of another institution."""
    return account("outsider", request.param, tenant=other_institution)


def refused(call, who, *requests, status=404, code="NOT_FOUND"):
    for method, path, body in requests:
        assert call(who, method, path, status, json=body)["code"] == code, path


# ---------------------------------------------------------------- another institution


def test_extensions_and_late_policies_of_another_institution(campus, call, outsider):
    essay = campus.assessment()
    request = ask(call, campus.sam, essay)
    refused(call, outsider, ("GET", f"{WORK}/assessments/{essay['id']}/extensions", None),
            ("PATCH", f"{WORK}/extensions/{request['id']}/review", {"decision": "approved"}),
            ("PUT", f"{WORK}/assessments/{essay['id']}/late-policy", {"penalty_percent_per_day": 50}))
    assert call(campus.sam, "GET", f"{WORK}/extensions/me", 200) == [request]


def test_grades_of_another_institution(campus, call, outsider):
    work = submit(call, campus.sam, campus.assessment())
    refused(call, outsider, ("PATCH", f"{WORK}/submissions/{work['id']}/grade", {"raw_score": 1}),
            ("PATCH", f"{WORK}/submissions/{work['id']}/waive-penalty", {"reason": "Why not"}))
    graded = call(campus.ines, "PATCH", f"{WORK}/submissions/{work['id']}/grade", 200, json={"raw_score": 80})
    assert (graded["penalty_waived"], graded["final_score"]) == (False, 80)


def test_discussions_of_another_institution(campus, call, outsider):
    threads = f"{COMMUNITY}/assessments/{campus.assessment()['id']}/threads"
    thread = call(campus.sam, "POST", threads, 201, json={"title": "Question", "body": "What counts?"})
    replies = f"{COMMUNITY}/threads/{thread['id']}/replies"
    reply = call(campus.ines, "POST", replies, 201, json={"body": "All of it"})
    refused(call, outsider, ("GET", threads, None), ("POST", threads, {"title": "Hello", "body": "Hi"}),
            ("GET", replies, None), ("POST", replies, {"body": "Hi"}),
            ("PATCH", f"{COMMUNITY}/replies/{reply['id']}/accept", None),
            ("PATCH", f"{COMMUNITY}/replies/{reply['id']}/moderate", {"is_moderated": True}))
    assert call(campus.sam, "GET", replies, 200) == [reply]


def test_announcements_of_another_institution(campus, call, account, other_institution, db, institution):
    news = call(campus.ines, "POST", f"{COMMUNITY}/announcements", 201, json={"title": "Exam", "body": "Room 4"})
    department = db.query(Department).filter_by(institution_id=institution.id).one()
    program = Program(institution_id=institution.id, department_id=department.id, code="BSC", name="BSc")
    db.add(program)
    db.commit()
    places = {"course": campus.course["id"], "section": campus.section["id"], "program": str(program.id)}
    for role in ("instructor", "coordinator", "department_head", "admin"):
        outsider = account(f"other-{role}", role, tenant=other_institution)
        assert call(outsider, "GET", f"{COMMUNITY}/announcements?include_scheduled=true", 200) == []
        refused(call, outsider, ("PATCH", f"{COMMUNITY}/announcements/{news['id']}", {"title": "Changed"}),
                *(("POST", f"{COMMUNITY}/announcements",
                   {"title": "Notice", "body": "Hi", "scope_type": kind, "scope_id": key})
                  for kind, key in places.items()))
    for kind, key in places.items():
        call(campus.admin, "POST", f"{COMMUNITY}/announcements", 201,
             json={"title": kind, "body": "Hi", "scope_type": kind, "scope_id": key})
    assert [a["title"] for a in call(campus.sam, "GET", f"{COMMUNITY}/announcements", 200)] == [
        "program", "section", "course", "Exam"]


def test_the_section_report_of_another_institution(campus, call, outsider):
    refused(call, outsider, ("GET", f"{REPORTS}/sections/{campus.section['id']}/submissions.xlsx", None))


def test_the_dashboard_of_another_institution(campus, call, outsider):
    refused(call, outsider, *(("GET", f"{path}?student_id={campus.sam.id}", None)
                              for path in (DASHBOARD, f"{REPORTS}/workload.xlsx", f"{REPORTS}/workload.pdf")))


# ---------------------------------------------------------------- another section


def test_an_instructor_of_another_section(campus, call):
    """Omar teaches at the same institution, but not this section."""
    essay = campus.assessment()
    request, work = ask(call, campus.sam, essay), submit(call, campus.sam, essay)
    refused(call, campus.omar, ("GET", f"{WORK}/assessments/{essay['id']}/extensions", None),
            ("PATCH", f"{WORK}/extensions/{request['id']}/review", {"decision": "approved"}),
            ("PUT", f"{WORK}/assessments/{essay['id']}/late-policy", {}),
            ("PATCH", f"{WORK}/submissions/{work['id']}/grade", {"raw_score": 1}),
            ("PATCH", f"{WORK}/submissions/{work['id']}/waive-penalty", {"reason": "Why not"}),
            status=403, code="PERMISSION_DENIED")


@pytest.mark.parametrize("role", ["instructor", "teaching_assistant"])
def test_assessments_of_another_section(campus, call, account, role):
    other, essay = account("other", role), campus.assessment()
    refused(call, other, ("POST", campus.assessments, {"title": "Mine", "due_at": ahead(5)}),
            ("PATCH", f"{COURSES}/assessments/{essay['id']}", {"title": "Mine"}),
            ("DELETE", f"{COURSES}/assessments/{essay['id']}", None), status=403, code="PERMISSION_DENIED")
    assert [a["title"] for a in call(campus.sam, "GET", campus.assessments, 200)] == ["Essay"]
