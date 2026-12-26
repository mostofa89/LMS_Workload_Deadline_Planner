"""Features 11 and 23: the personal dashboard and the report downloads."""

from __future__ import annotations

import io
import uuid

import pytest
from openpyxl import load_workbook

from app.models import AdvisorAssignment, GuardianLink, UserPreferences
from tests.coursework.conftest import DASHBOARD, REPORTS, WORK, moment


def submit(call, who, assessment):
    return call(who, "POST", f"{WORK}/assessments/{assessment['id']}/submissions", 201, json={"submission_text": "Done"})


@pytest.fixture
def busy(campus, call):
    """Sam's work: one task done, one late, two in the next 7 days, one later, one draft."""
    submit(call, campus.sam, campus.assessment("Done", 1, estimated_effort_hours=9))
    campus.late = campus.assessment("Late", -1, estimated_effort_hours=2)
    campus.assessment("Report", 6, estimated_effort_hours=7.5)
    campus.assessment("Quiz", 2, assessment_type="quiz", estimated_effort_hours=3)
    campus.assessment("Project", 20, estimated_effort_hours=30)
    campus.assessment("Hidden", 3, status="draft")
    return campus


def test_the_dashboard(busy, call):
    page = call(busy.sam, "GET", DASHBOARD, 200)
    assert {k: v for k, v in page.items() if k not in ("as_of", "upcoming_deadlines", "overdue_deadlines")} == {
        "student_id": str(busy.sam.id), "available_hours_per_week": 20, "estimated_hours_next_7_days": 10.5,
        "workload_level": "Moderate", "completion_percent": 20, "upcoming_7_days_count": 2, "overdue_count": 1,
        "by_course": [{"course_id": busy.course["id"], "course_code": "CS1", "course_title": "Computing",
                       "total_assessments": 5, "completed_assessments": 1, "estimated_hours_next_7_days": 10.5}]}
    assert [d["title"] for d in page["upcoming_deadlines"]] == ["Quiz", "Report"]
    late = page["overdue_deadlines"][0]
    assert late.pop("effective_due_at") == late.pop("class_due_at")
    assert late == {"assessment_id": busy.late["id"], "section_id": busy.section["id"], "course_code": "CS1",
                    "title": "Late", "assessment_type": "assignment", "has_override": False,
                    "estimated_effort_hours": 2, "submitted": False, "is_overdue": True}


def test_an_extension_on_the_dashboard(busy, call):
    from tests.coursework.test_extensions import ask

    request = ask(call, busy.sam, busy.late, days=3)
    call(busy.ines, "PATCH", f"{WORK}/extensions/{request['id']}/review", 200, json={"decision": "approved"})
    page = call(busy.sam, "GET", DASHBOARD, 200)
    late = next(d for d in page["upcoming_deadlines"] if d["title"] == "Late")
    assert (page["overdue_count"], late["has_override"], late["is_overdue"]) == (0, True, False)
    assert moment(late["effective_due_at"]) > moment(late["class_due_at"])


def test_a_student_without_courses(campus, call):
    page = call(campus.zoe, "GET", DASHBOARD, 200)
    assert (page["workload_level"], page["completion_percent"], page["by_course"]) == ("Light", 100, [])


@pytest.mark.parametrize("available,level", [(0, "Overloaded"), (9, "Overloaded"), (10, "Heavy"), (12, "Moderate"),
                                             (20, "Moderate"), (21, "Light")])
def test_the_workload_level(campus, call, db, available, level):
    db.add(UserPreferences(user_id=campus.sam.id, available_hours_per_week=available))
    db.commit()
    campus.assessment(estimated_effort_hours=10)
    page = call(campus.sam, "GET", DASHBOARD, 200)
    assert (page["available_hours_per_week"], page["workload_level"]) == (available, level)


def test_who_sees_a_students_dashboard(campus, call, account, db):
    path = f"{DASHBOARD}?student_id={campus.sam.id}"
    for role, expected in (("instructor", 200), ("coordinator", 200), ("admin", 200), ("department_head", 200),
                           ("teaching_assistant", 403), ("registrar", 403), ("support", 403)):
        call(account(f"some-{role}", role), "GET", path, expected)
    call(campus.zoe, "GET", path, 403)
    call(campus.stranger, "GET", path, 404)
    call(campus.admin, "GET", f"{DASHBOARD}?student_id={uuid.uuid4()}", 404)

    advisor, parent = account("ava", "advisor"), account("pat", "parent")
    call(advisor, "GET", path, 403), call(parent, "GET", path, 403)
    link = AdvisorAssignment(advisor_id=advisor.id, student_id=campus.sam.id)
    guardian = GuardianLink(guardian_id=parent.id, student_id=campus.sam.id, status="active")
    db.add_all([link, guardian])
    db.commit()
    call(advisor, "GET", path, 200), call(parent, "GET", path, 200)
    link.active, guardian.revoked_at = False, guardian.created_at
    db.commit()
    call(advisor, "GET", path, 403), call(parent, "GET", path, 403)


# ---------------------------------------------------------------- downloads


def sheets(response):
    assert response.headers["content-type"] == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    book = load_workbook(io.BytesIO(response.content))
    return {sheet.title: [list(row) for row in sheet.values] for sheet in book}


def test_the_workload_workbook(busy, call):
    response = call(busy.sam, "GET", f"{REPORTS}/workload.xlsx", 200)
    assert response.headers["content-disposition"] == f'attachment; filename="workload-report-{busy.sam.id}.xlsx"'
    book = sheets(response)
    summary = dict(book["Summary"])
    assert summary.pop("Generated At (UTC)")
    assert summary == {"Metric": "Value", "Student ID": str(busy.sam.id), "Available Hours / Week": 20,
                       "Estimated Hours (Next 7d)": 10.5, "Workload Level": "Moderate", "Completion %": 20,
                       "Upcoming (7d)": 2, "Overdue": 1}
    assert [row[:4] + row[6:] for row in book["Deadlines"]] == [
        ["Bucket", "Course", "Title", "Type", "Override", "Est. Hours", "Submitted"],
        ["upcoming_7d", "CS1", "Quiz", "quiz", "no", 3, "no"],
        ["upcoming_7d", "CS1", "Report", "assignment", "no", 7.5, "no"],
        ["overdue", "CS1", "Late", "assignment", "no", 2, "no"]]
    assert book["By Course"] == [["Course Code", "Course Title", "Total Assessments", "Completed", "Est. Hours (7d)"],
                                 ["CS1", "Computing", 5, 1, 10.5]]


def test_the_workload_pdf(busy, call):
    response = call(busy.ines, "GET", f"{REPORTS}/workload.pdf?student_id={busy.sam.id}", 200)
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["content-disposition"] == f'attachment; filename="workload-report-{busy.sam.id}.pdf"'
    assert response.content.startswith(b"%PDF")
    for kind in ("xlsx", "pdf"):
        call(busy.zoe, "GET", f"{REPORTS}/workload.{kind}?student_id={busy.sam.id}", 403)


def test_the_section_workbook(campus, call, account):
    from tests.coursework.conftest import COURSES

    call(campus.admin, "POST", campus.enrollments, 201, json={"student_id": str(campus.zoe.id)})
    essay = campus.assessment(due=-0.5, max_score=50)
    call(campus.ines, "PUT", f"{WORK}/assessments/{essay['id']}/late-policy", 200, json={"penalty_percent_per_day": 10})
    work = submit(call, campus.sam, essay)
    call(campus.ines, "PATCH", f"{WORK}/submissions/{work['id']}/grade", 200, json={"raw_score": 40})

    path = f"{REPORTS}/sections/{campus.section['id']}/submissions.xlsx"
    response = call(campus.ines, "GET", path, 200)
    assert response.headers["content-disposition"] == (
        f'attachment; filename="section-{campus.section["id"]}-submissions.xlsx"')
    header, *rows = sheets(response)["Submissions"]
    assert header == ["Student Email", "Student Name", "Assessment", "Submitted At (UTC)", "Raw Score", "Penalty %",
                      "Waived", "Final Score"]
    rows = {row[0]: row[1:3] + row[4:] for row in rows}
    assert rows == {"sam@example.com": ["sam", "Essay", 40, 10, "no", 36],
                    "zoe@example.com": ["zoe", "Essay", None, None, "no", None]}
    call(campus.sam, "GET", path, 403)
    call(account("tia", "teaching_assistant"), "GET", path, 403)
    call(campus.ines, "GET", f"{REPORTS}/sections/{uuid.uuid4()}/submissions.xlsx", 404)
    empty = call(campus.admin, "POST", f"{COURSES}/courses/{campus.course['id']}/sections", 201, json={"section_code": "B"})
    assert len(sheets(call(campus.admin, "GET", f"{REPORTS}/sections/{empty['id']}/submissions.xlsx", 200))["Submissions"]) == 1
