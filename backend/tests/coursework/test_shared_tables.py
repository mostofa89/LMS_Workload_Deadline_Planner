"""One set of tables for everyone: Fahim's courses and assessments together with Joy's import, heatmap and clashes."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.models import Course, Department, Section
from tests.coursework.conftest import COURSES, ahead, course_body

IMPORT, HEATMAP, CLASHES = "/api/v1/workload/import", "/api/v1/workload/heatmap", "/api/v1/workload/clashes"


@pytest.mark.parametrize("fields,code", [({"term": "S99"}, "TERM_NOT_FOUND"), ({"term": ""}, "TERM_NOT_FOUND"),
                                         ({"department": "Magic"}, "DEPARTMENT_NOT_FOUND")])
def test_a_course_needs_a_real_term_and_department(campus, call, fields, code):
    assert call(campus.admin, "POST", f"{COURSES}/courses", 404, json=course_body("CS9") | fields)["code"] == code


def test_a_term_and_department_by_name(campus, call):
    made = call(campus.admin, "POST", f"{COURSES}/courses", 201,
                json=course_body("CS9", term="fall 2026", department="computer science"))
    assert (made["term"], made["department"]) == ("F26", "CSE")


def test_published_assessments_reach_the_heatmap_and_the_clash_list(campus, call):
    campus.assessment("Midterm", 3, assessment_type="exam"), campus.assessment("Hidden", 3, status="draft")
    campus.assessment("Final", 3, assessment_type="exam")
    page = call(campus.sam, "GET", HEATMAP, 200)
    titles = {task["title"] for day in page["days"] for task in day["tasks"]}
    assert titles == {"Midterm", "Final"}
    term, = call(campus.sam, "GET", CLASHES, 200)["terms"]
    clash = next(alert for alert in term["alerts"] if alert["type"] == "deadline_clash")
    assert sorted(clash["titles"]) == ["Final", "Midterm"]


def lms_batch(*courses, department="CSE", sections=("A", "B")):
    return {"term": {"code": "F26", "name": "Fall 2026", "start_date": ahead(-60)[:10], "end_date": ahead(60)[:10]},
            "department_code": department, "department_name": department, "program_code": "BSC", "program_name": "BSc",
            "courses": [{"code": code, "title": code,
                         "sections": [{"code": "A", "student_emails": ["sam@example.com"]},
                                      {"code": "B", "student_emails": ["zoe@example.com"]}],
                         "assessments": [{"external_id": "q1", "title": f"{code} quiz", "type": "quiz",
                                          "due_at": ahead(3), "estimated_hours": 2, "section_codes": list(sections)}],
                         } for code in courses]}


def test_imported_work_for_several_sections(campus, call, db):
    """Each section has its own copy. A section it is taken off keeps its copy as a draft."""
    seen = lambda who: {t["title"] for d in call(who, "GET", HEATMAP, 200)["days"] for t in d["tasks"]}  # noqa: E731
    call(campus.admin, "POST", IMPORT, 200, json=lms_batch("LMS1"))
    assert seen(campus.sam) == seen(campus.zoe) == {"LMS1 quiz"}
    for sections in (("B",), ("A", "B"), ("B",)):
        call(campus.admin, "POST", IMPORT, 200, json=lms_batch("LMS1", sections=sections))
        assert seen(campus.zoe) == {"LMS1 quiz"}
        assert seen(campus.sam) == ({"LMS1 quiz"} if "A" in sections else set())
    course = db.scalar(select(Course).where(Course.code == "LMS1"))
    for section in db.scalars(select(Section).where(Section.course_id == course.id)):
        only, = call(campus.admin, "GET", f"{COURSES}/sections/{section.id}/assessments", 200)
        assert only["status"] == ("draft" if section.code == "A" else "published")


def test_a_program_takes_its_courses_to_another_department(campus, call, db):
    call(campus.admin, "POST", IMPORT, 200, json=lms_batch("LMS1", "LMS2"))
    call(campus.admin, "POST", IMPORT, 200, json=lms_batch("LMS1", department="MATH"))
    math = db.scalar(select(Department.id).where(Department.code == "MATH"))
    assert set(db.scalars(select(Course.department_id).where(Course.code.in_(["LMS1", "LMS2"])))) == {math}
    assert uuid.UUID(campus.course["id"]) in set(db.scalars(select(Course.id).where(Course.department_id != math)))
