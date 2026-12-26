"""Feature 5: courses, sections, enrollments and assessments."""

from __future__ import annotations

import pytest

from tests.coursework.conftest import COURSES, ahead, course_body, moment


def test_a_course(campus, call):
    created = call(campus.ines, "POST", f"{COURSES}/courses", 201,
                   json=course_body("CS0", title="Logic", description="Proofs"))
    assert {k: created[k] for k in ("course_code", "title", "description", "department", "term", "is_active",
                                    "created_by")} == {
        "course_code": "CS0", "title": "Logic", "description": "Proofs", "department": "CSE", "term": "F26",
        "is_active": True, "created_by": str(campus.ines.id)}
    assert [c["course_code"] for c in call(campus.sam, "GET", f"{COURSES}/courses", 200)] == ["CS0", "CS1"]
    assert call(campus.stranger, "GET", f"{COURSES}/courses", 200) == []

    assert call(campus.admin, "POST", f"{COURSES}/courses", 409, json=course_body())["code"] == "COURSE_CODE_EXISTS"
    call(campus.sam, "POST", f"{COURSES}/courses", 403, json=course_body("CS2"))
    call(campus.admin, "POST", f"{COURSES}/courses", 422, json=course_body("C"))
    call(None, "GET", f"{COURSES}/courses", 401)


@pytest.mark.parametrize("role", ["instructor", "teaching_assistant", "coordinator", "department_head", "registrar",
                                  "admin", "superadmin"])
def test_who_may_create_a_course(account, catalog, call, role):
    call(account("someone", role), "POST", f"{COURSES}/courses", 201, json=course_body())


def test_a_section(campus, call, account):
    assert {k: campus.section[k] for k in ("course_id", "section_code", "instructor_id", "schedule_info", "is_active")} == {
        "course_id": campus.course["id"], "section_code": "A", "instructor_id": str(campus.ines.id),
        "schedule_info": "Sun 10:00", "is_active": True}
    sections = f"{COURSES}/courses/{campus.course['id']}/sections"
    assert call(campus.admin, "POST", sections, 409, json={"section_code": "A"})["code"] == "SECTION_CODE_EXISTS"
    assert call(campus.admin, "POST", sections, 201, json={"section_code": "B"})["instructor_id"] is None
    helper = account("tia", "teaching_assistant")
    call(campus.admin, "POST", sections, 201, json={"section_code": "C", "instructor_id": str(helper.id)})
    call(campus.admin, "POST", sections, 400, json={"section_code": "D", "instructor_id": str(campus.sam.id)})
    call(campus.admin, "POST", sections, 400, json={"section_code": "D", "instructor_id": str(campus.stranger.id)})
    call(campus.sam, "POST", sections, 403, json={"section_code": "D"})
    assert call(campus.stranger, "POST", sections, 404, json={"section_code": "D"})["code"] == "COURSE_NOT_FOUND"


def test_an_enrollment(campus, call):
    done = call(campus.ines, "POST", campus.enrollments, 201, json={"student_id": str(campus.zoe.id)})
    assert (done["section_id"], done["student_id"], done["status"]) == (
        campus.section["id"], str(campus.zoe.id), "active")
    again = call(campus.ines, "POST", campus.enrollments, 409, json={"student_id": str(campus.zoe.id)})
    assert again["code"] == "ALREADY_ENROLLED"
    for person in (campus.omar, campus.stranger):  # not a student; another institution
        assert call(campus.ines, "POST", campus.enrollments, 404,
                    json={"student_id": str(person.id)})["code"] == "STUDENT_NOT_FOUND"
    call(campus.sam, "POST", campus.enrollments, 403, json={"student_id": str(campus.zoe.id)})


def test_an_assessment_keeps_every_field(campus, call):
    body = {"title": "Midterm", "description": "Chapters 1 to 4", "assessment_type": "exam",
            "available_from": ahead(1), "available_until": ahead(3), "due_at": ahead(3),
            "submission_instructions": "Bring a pen", "max_score": 40, "estimated_effort_hours": 6.5, "status": "draft"}
    made = call(campus.ines, "POST", campus.assessments, 201, json=body)
    for name, value in body.items():
        assert (moment(made[name]) == moment(value)) if name.endswith(("_at", "from", "until")) else made[name] == value
    assert (made["section_id"], made["created_by"]) == (campus.section["id"], str(campus.ines.id))

    plain = call(campus.ines, "POST", campus.assessments, 201, json={"title": "Homework", "due_at": ahead(9)})
    assert {k: plain[k] for k in ("description", "assessment_type", "available_from", "available_until",
                                  "submission_instructions", "max_score", "estimated_effort_hours", "status")} == {
        "description": "", "assessment_type": "assignment", "available_from": None, "available_until": None,
        "submission_instructions": "", "max_score": 100, "estimated_effort_hours": 0, "status": "draft"}


def test_who_sees_an_assessment(campus, call):
    campus.assessment("Draft", 2, status="draft")
    campus.assessment("Later", 8), campus.assessment("Sooner", 4)
    titles = lambda who: [a["title"] for a in call(who, "GET", campus.assessments, 200)]  # noqa: E731
    assert titles(campus.ines) == titles(campus.omar) == ["Draft", "Sooner", "Later"]
    assert titles(campus.sam) == ["Sooner", "Later"]
    call(campus.zoe, "GET", campus.assessments, 403)  # not enrolled
    assert call(campus.stranger, "GET", campus.assessments, 404)["code"] == "COURSE_NOT_FOUND"


@pytest.mark.parametrize("fields", [
    {"available_from": 3, "available_until": 1},  # ends before it starts
    {"available_until": 9},  # still open after the deadline
])
def test_the_dates_must_be_in_order(campus, call, fields):
    dates = {name: ahead(days) for name, days in fields.items()}
    call(campus.ines, "POST", campus.assessments, 422, json={"title": "Essay", "due_at": ahead(5)} | dates)
    essay = campus.assessment()
    call(campus.ines, "PATCH", f"{COURSES}/assessments/{essay['id']}", 400, json=dates)


def test_change_and_delete_an_assessment(campus, call):
    path = f"{COURSES}/assessments/{campus.assessment()['id']}"
    changed = call(campus.ines, "PATCH", path, 200, json={"title": "Report", "status": "archived", "max_score": 10})
    assert (changed["title"], changed["status"], changed["max_score"], changed["estimated_effort_hours"]) == (
        "Report", "archived", 10, 4)
    assert call(campus.sam, "GET", campus.assessments, 200) == []
    call(campus.sam, "PATCH", path, 403, json={"title": "Mine"})
    call(campus.sam, "DELETE", path, 403)
    call(campus.stranger, "PATCH", path, 404, json={"title": "Mine"})
    call(campus.stranger, "DELETE", path, 404)
    assert call(campus.ines, "DELETE", path, 200) == {"message": "Assessment deleted."}
    assert call(campus.ines, "DELETE", path, 404)["code"] == "ASSESSMENT_NOT_FOUND"
    assert call(campus.ines, "PATCH", path, 404, json={"title": "Gone"})["code"] == "ASSESSMENT_NOT_FOUND"


def test_an_instructor_works_on_their_own_sections(campus, call):
    body = {"title": "Essay", "due_at": ahead(5)}
    call(campus.omar, "POST", campus.assessments, 403, json=body)
    essay = campus.assessment()
    call(campus.omar, "PATCH", f"{COURSES}/assessments/{essay['id']}", 403, json={"title": "Mine"})
    free = call(campus.admin, "POST", f"{COURSES}/courses/{campus.course['id']}/sections", 201, json={"section_code": "B"})
    call(campus.omar, "POST", f"{COURSES}/sections/{free['id']}/assessments", 201, json=body)  # nobody is assigned


def test_deleting_an_assessment_deletes_its_work(campus, call):
    from tests.coursework.conftest import WORK

    essay = campus.assessment()
    path = f"{WORK}/assessments/{essay['id']}"
    call(campus.sam, "POST", f"{path}/submissions", 201, json={"submission_text": "Done"})
    call(campus.ines, "PUT", f"{path}/late-policy", 200, json={})
    call(campus.ines, "DELETE", f"{COURSES}/assessments/{essay['id']}", 200)
    call(campus.ines, "GET", f"{path}/extensions", 404)
