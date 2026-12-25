"""Feature 12, workload heatmap and the LMS import that feeds it."""

from __future__ import annotations

import copy
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.controllers.roles import SYSTEM_ROLES
from app.models import Assessment, AssessmentSection, Course, Enrollment, Section, Term, User, UserPreferences
from tests.characterization.conftest import answer

HEATMAP = "/workload/heatmap"


@pytest.fixture
def planned(course, db):
    """Two sections with work this week and next; Bob has little time, Cara has none."""
    course.sync(course.task("Essay", 4, 14), course.task("Lab", 4, 3.5), course.task("Exam", 9, 21, "B", "exam"),
                course.task("Reading", 13, 0))
    db.add_all([UserPreferences(user_id=course.bob.id, daily_available_hours=1),
                UserPreferences(user_id=course.cara.id, daily_available_hours=0)])
    db.commit()
    return course


def test_heatmap_and_term(api, planned):
    for who in (planned.alice, planned.bob, planned.cara, planned.admin):
        api(who, "GET", f"{HEATMAP}?weeks=2")
    api(planned.admin, "GET", f"{HEATMAP}?weeks=1")  # includes work for next week's exam
    api(planned.alice, "GET", f"{HEATMAP}?weeks=1&start={planned.monday + timedelta(days=7)}")
    api(planned.alice, "GET", "/workload/term")
    api(planned.admin, "GET", "/workload/term")
    api.check("heatmap")


def test_levels_follow_the_institution_settings(api, planned):
    settings = {"workload.spread_days": 2, "workload.daily_thresholds": {"light_max": 0.1, "moderate_max": 0.2, "heavy_max": 2.5}}
    assert api(planned.admin, "PATCH", "/auth/admin/institution/settings", json={"settings": settings}).status_code == 200
    days = api(planned.alice, "GET", f"{HEATMAP}?weeks=2").json()["days"]
    assert [(d["date"], d["hours"], d["ratio"], d["intensity"], d["level"]) for d in days if d["hours"]] == [
        ("2026-03-12", 8.75, 2.188, 0.875, "heavy"), ("2026-03-13", 8.75, 2.188, 0.875, "heavy")]


def test_who_sees_which_sections(api, planned, account):
    scopes = {"instructor": planned.section, "teaching_assistant": planned.section, "coordinator": planned.program,
              "department_head": planned.department}
    seen = {}
    for role in sorted(SYSTEM_ROLES):
        who = account("the_" + role, role, scopes.get(role))
        for path in (f"{HEATMAP}?weeks=1", "/workload/term", "/workload/clashes"):
            response = api(who, "GET", path)
            seen[f"{role} {path}"] = [response.status_code, response.json().get("students"), response.json().get("code")]
    api.calls.clear()
    api.state["access"] = [seen]
    api.check("heatmap_access")


def test_days_follow_the_users_time_zone(api, planned, db, clock):
    db.get(User, planned.alice.id).timezone = "Pacific/Kiritimati"  # 14 hours ahead of UTC
    db.commit()
    clock.tick(days=4, hours=2)  # Sunday 11:00 UTC is already Monday there
    planned.alice.headers = login_again(planned.alice, db)
    planned.bob.headers = login_again(planned.bob, db)
    assert api(planned.alice, "GET", HEATMAP).json()["week_start"] == "2026-03-16"
    assert api(planned.bob, "GET", HEATMAP).json()["week_start"] == "2026-03-09"


def login_again(who, db):
    from app.controllers import controls

    pair = controls.create_session(db, db.get(User, who.id), method="password", mfa_verified=True, ip=None, ua=None)
    db.commit()
    return {"Authorization": "Bearer " + pair.access_token}


@pytest.mark.parametrize("query,expected", [
    ("start=2026-03-10", (400, "BAD_WEEK_START")),
    ("start=2031-03-17", (400, "BAD_WEEK_START")),  # more than five years ahead
    ("weeks=0", (422, None)),
    ("weeks=17", (422, None)),
])
def test_heatmap_refusals(api, planned, query, expected):
    assert answer(api(planned.alice, "GET", f"{HEATMAP}?{query}")) == expected


def test_a_member_of_no_section(api, account):
    assert api(account("sam", "student"), "GET", HEATMAP).json()["students"] == 1
    assert answer(api(account("ines", "instructor"), "GET", HEATMAP)) == (403, "PERMISSION_DENIED")


def test_term_choice(api, planned, db):
    term = db.get(Term, planned.term)
    later = Term(institution_id=term.institution_id, code="NEXT", name="Next", start_date=term.end_date + timedelta(days=7),
                 end_date=term.end_date + timedelta(days=30))
    db.add(later)
    db.commit()
    assert api(planned.alice, "GET", "/workload/term").json()["term"]["code"] == "T"
    term.status = "closed"
    db.commit()
    assert api(planned.alice, "GET", "/workload/term").json()["term"]["code"] == "NEXT"
    later.status = "closed"
    db.commit()
    assert answer(api(planned.alice, "GET", "/workload/term")) == (404, "TERM_NOT_FOUND")
    assert answer(api(planned.alice, "GET", "/workload/clashes")) == (404, "TERM_NOT_FOUND")


# ---------------------------------------------------------------- import


def batch() -> dict:
    return {
        "term": {"code": "s26", "name": "Spring 2026", "start_date": "2026-02-02", "end_date": "2026-05-31"},
        "department_code": "eng", "department_name": "Engineering", "program_code": "se", "program_name": "Software",
        "courses": [{
            "code": "se1", "title": "Design",
            "sections": [{"code": "a", "student_emails": ["Sam@Example.com", "ann@example.com"]}, {"code": "b"}],
            "assessments": [{"external_id": "x1", "title": "Quiz", "type": "quiz", "due_at": "2026-03-20T10:00:00+06:00",
                             "estimated_hours": 3, "section_codes": ["A", "b"]}],
        }],
    }


def test_import_twice(api, account):
    admin = account("admin", "admin")
    account("sam", "student"), account("ann", "student")
    api(admin, "POST", "/workload/import", json=batch())
    again = batch()
    again["term"]["name"], again["department_name"], again["program_name"] = "Spring", "Eng", "SE"
    again["courses"][0].update(title="Software design", color="#112233")
    again["courses"][0]["assessments"][0].update(title="Quiz 1", section_codes=["b"], release_at="2026-03-01T00:00:00Z")
    api(admin, "POST", "/workload/import", json=again)
    api.rows(Term, "code", "name", "start_date", "end_date", "status")
    api.rows(Course, "code", "title", "color")
    api.rows(Section, "code", "cohort_code")
    api.rows(Enrollment, "section_id", "student_id", "status")
    api.rows(Assessment, "title", "type", "due_at", "release_at", "estimated_hours", "state")
    api.rows(AssessmentSection, "assessment_id", "section_id")
    api.check("import")


def test_import_enrols_a_dropped_student_again(api, course, db):
    enrollment = db.scalar(select(Enrollment).where(Enrollment.student_id == course.alice.id))
    enrollment.status = "dropped"
    db.commit()
    assert [course.sync()["enrollments"], course.sync()["enrollments"]] == [1, 0]
    db.refresh(enrollment)
    assert enrollment.status == "active"


def spoil(change: str) -> dict:
    body = batch()
    course = body["courses"][0]
    if change == "course twice":
        body["courses"].append({**copy.deepcopy(course), "code": "SE1 "})
    elif change == "section twice":
        course["sections"][1]["code"] = "A"
    elif change == "unknown student":
        course["sections"][0]["student_emails"].append("ghost@example.com")
    elif change == "unknown section":
        course["assessments"][0]["section_codes"] = ["C"]
    else:
        body["term"]["end_date"] = "2026-01-01"
    return body


@pytest.mark.parametrize("change,expected", [
    ("course twice", (400, "DUPLICATE_COURSE")),
    ("section twice", (400, "DUPLICATE_SECTION")),
    ("unknown student", (400, "UNKNOWN_STUDENTS")),
    ("unknown section", (400, "UNKNOWN_SECTIONS")),
    ("term ends first", (422, None)),
])
def test_refused_import_saves_nothing(api, account, change, expected):
    admin = account("admin", "admin")
    account("sam", "student"), account("ann", "student")
    assert answer(api(admin, "POST", "/workload/import", json=spoil(change))) == expected
    api.rows(Term, "code")
    api.rows(Course, "code")
    assert api.state == {"terms": [], "courses": []}


def test_import_is_for_administrators(api, account):
    for role in ("instructor", "registrar", "student"):
        assert answer(api(account(role, role), "POST", "/workload/import", json=batch())) == (403, "PERMISSION_DENIED")
