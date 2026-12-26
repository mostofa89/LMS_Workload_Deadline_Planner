"""What these features do today although it looks wrong. Reported, not fixed: change a test here only together
with an approved fix."""

from __future__ import annotations

from app.models import GuardianLink
from tests.coursework.conftest import COMMUNITY, COURSES, DASHBOARD, REPORTS, WORK, ahead


def test_staff_of_another_institution_get_in(campus, call):
    """Extensions, grades, discussions, announcements and section reports never compare the institution."""
    from tests.coursework.test_extensions import ask, submit

    essay, stranger = campus.assessment(), campus.stranger
    request, work = ask(call, campus.sam, essay), submit(call, campus.sam, essay)
    call(stranger, "GET", f"{WORK}/assessments/{essay['id']}/extensions", 200)
    call(stranger, "PATCH", f"{WORK}/extensions/{request['id']}/review", 200, json={"decision": "approved"})
    call(stranger, "PUT", f"{WORK}/assessments/{essay['id']}/late-policy", 200, json={})
    call(stranger, "PATCH", f"{WORK}/submissions/{work['id']}/grade", 200, json={"raw_score": 1})
    call(stranger, "PATCH", f"{WORK}/submissions/{work['id']}/waive-penalty", 200, json={"reason": "Why not"})
    call(stranger, "GET", f"{REPORTS}/sections/{campus.section['id']}/submissions.xlsx", 200)
    call(stranger, "GET", f"{COMMUNITY}/assessments/{essay['id']}/threads", 200)
    news = call(campus.ines, "POST", f"{COMMUNITY}/announcements", 201, json={"title": "Exam", "body": "Room 4"})
    assert [a["id"] for a in call(stranger, "GET", f"{COMMUNITY}/announcements", 200)] == [news["id"]]
    call(stranger, "PATCH", f"{COMMUNITY}/announcements/{news['id']}", 200, json={"title": "Changed"})


def test_an_instructor_of_another_section_grades_and_deletes(campus, call):
    from tests.coursework.test_extensions import submit

    essay = campus.assessment()
    work = submit(call, campus.sam, essay)
    call(campus.omar, "PATCH", f"{WORK}/submissions/{work['id']}/grade", 200, json={"raw_score": 1})
    call(campus.omar, "DELETE", f"{COURSES}/assessments/{essay['id']}", 200)


def test_a_super_administrator_is_refused(campus, call, account):
    """The code looks for `super_admin`; the role's key is `superadmin`."""
    boss = account("root", "superadmin")
    call(boss, "GET", f"{WORK}/assessments/{campus.assessment()['id']}/extensions", 403)
    call(boss, "POST", f"{COMMUNITY}/announcements", 403, json={"title": "Hello", "body": "Hi"})
    call(boss, "GET", f"{DASHBOARD}?student_id={campus.sam.id}", 403)
    call(boss, "GET", f"{REPORTS}/sections/{campus.section['id']}/submissions.xlsx", 403)


def test_a_guardian_sees_the_dashboard_before_the_student_agrees(campus, call, account, db):
    parent = account("pat", "parent")
    db.add(GuardianLink(guardian_id=parent.id, student_id=campus.sam.id, status="pending"))
    db.commit()
    call(parent, "GET", f"{DASHBOARD}?student_id={campus.sam.id}", 200)


def test_work_for_a_draft(campus, call):
    """A student can hand in, discuss and ask for more time for an assessment that isn't published."""
    from tests.coursework.test_extensions import ask, submit

    draft = campus.assessment(status="draft")
    submit(call, campus.sam, draft), ask(call, campus.sam, draft)
    call(campus.sam, "POST", f"{COMMUNITY}/assessments/{draft['id']}/threads", 201, json={"title": "When?", "body": "?"})
    call(campus.ines, "PUT", f"{WORK}/assessments/{draft['id']}/late-policy", 200, json={})
    assert ahead(0)
