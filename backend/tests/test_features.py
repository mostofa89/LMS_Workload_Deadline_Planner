"""Feature workflows, one section per feature (FEATURE 04 onwards), exercised through the API."""

from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy import select

from app.models.models import (
    AuditEvent,
    CourseLesson,
    CourseModule,
    DueDateOverride,
    Enrollment,
    Notification,
    Submission,
    Cohort,
    Department,
    Program,
    Term,
)
from app.utils import utcnow
from tests.conftest import API, PASSWORD, make_assessment

ORIGIN = {"Origin": "http://testserver"}


def hdr(world, user):  # type: ignore[no-untyped-def]
    return {**world.h(user), **ORIGIN}


# ============================================================
# FEATURE 04: COURSE AND SECTION MANAGEMENT
# ============================================================


def test_student_course_cards(client, world, db):  # type: ignore[no-untyped-def]
    make_assessment(db, world.s1, title="Report", due=utcnow() + timedelta(days=3))
    cards = client.get(f"{API}/app/courses", headers=world.h(world.student)).json()
    codes = {c["code"] for c in cards}
    assert codes == {"CSE470", "CSE422"}
    card = next(c for c in cards if c["code"] == "CSE470")
    assert card["instructor"] == "Ivan Instructor" and card["nextDeadlineTitle"] == "Report"
    assert card["totalAssignments"] == 1 and card["enrolledStudents"] == 12


def test_staff_sees_only_their_sections(client, world):  # type: ignore[no-untyped-def]
    cards = client.get(f"{API}/app/courses", headers=world.h(world.instructor)).json()
    assert [c["code"] for c in cards] == ["CSE470"]
    assert client.get(f"{API}/app/courses/{world.s2.id}", headers=world.h(world.instructor)).status_code == 403


def test_catalog_and_self_enrollment(client, world, db):  # type: ignore[no-untyped-def]
    h = hdr(world, world.other_student)
    catalog = client.get(f"{API}/app/course-catalog", headers=h).json()
    target = next(c for c in catalog if c["code"] == "CSE470")
    assert target["enrolled"] is False
    assert client.post(f"{API}/app/courses/{target['id']}/enroll", headers=h).json()["status"] == "active"
    again = client.post(f"{API}/app/courses/{target['id']}/enroll", headers=h)
    assert again.status_code == 409 and again.json()["error"]["code"] == "ALREADY_ENROLLED"
    assert client.get(f"{API}/app/course-catalog", headers=world.h(world.instructor)).status_code == 403


def test_modules_and_lesson_progress(client, world, db):  # type: ignore[no-untyped-def]
    module = CourseModule(course_id=world.c1.id, title="Week 1", position=0)
    db.add(module)
    db.flush()
    lesson = CourseLesson(module_id=module.id, title="Intro", kind="video", duration_minutes=75)
    db.add(lesson)
    db.flush()
    h = hdr(world, world.student)
    modules = client.get(f"{API}/app/courses/{world.s1.id}/modules", headers=h).json()
    assert modules[0]["lessons"][0]["duration"] == "1:15:00" and modules[0]["completed"] is False
    assert client.post(f"{API}/app/lessons/{lesson.id}/complete", headers=h, json={"done": True}).json()["completed"]
    assert client.get(f"{API}/app/courses/{world.s1.id}/modules", headers=h).json()[0]["completed"] is True
    assert client.get(f"{API}/app/courses/{world.s1.id}", headers=h).json()["progress"] == 100.0
    other = hdr(world, world.other_student)
    assert client.post(f"{API}/app/lessons/{lesson.id}/complete", headers=other, json={"done": True}).status_code == 403


def test_roster_enroll_and_drop(client, world, db):  # type: ignore[no-untyped-def]
    h = hdr(world, world.instructor)
    roster = client.get(f"{API}/sections/{world.s1.id}/roster", headers=h).json()
    assert len(roster) == 12
    assert client.get(f"{API}/sections/{world.s1.id}/roster", headers=world.h(world.dept_head)).status_code == 403
    r = client.post(f"{API}/sections/{world.s1.id}/enrollments", headers=h, json={"email": world.other_student.email})
    assert r.status_code == 201
    bad = client.post(f"{API}/sections/{world.s1.id}/enrollments", headers=h, json={"email": world.ta.email})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "NOT_A_STUDENT"
    assert (
        client.delete(f"{API}/sections/{world.s1.id}/enrollments/{world.other_student.id}", headers=h).status_code
        == 204
    )


def test_csv_import_is_all_or_nothing(client, world, db):  # type: ignore[no-untyped-def]
    h = hdr(world, world.instructor)
    csv = f"email\n{world.other_student.email}\nnot-an-email\n".encode()
    r = client.post(
        f"{API}/sections/{world.s1.id}/enrollments/import", headers=h, files={"file": ("r.csv", csv, "text/csv")}
    )
    report = r.json()
    assert report["applied"] is False and report["errors"][0]["row"] == 3
    good = f"email\n{world.other_student.email}\n{world.students[1].email}\n".encode()
    report = client.post(
        f"{API}/sections/{world.s1.id}/enrollments/import", headers=h, files={"file": ("r.csv", good, "text/csv")}
    ).json()
    assert report == {"applied": True, "total_rows": 2, "enrolled": 1, "already_enrolled": 1, "errors": []}
    assert (
        db.scalar(
            select(Enrollment).where(
                Enrollment.student_id == world.other_student.id, Enrollment.section_id == world.s1.id
            )
        ).source
        == "csv"
    )


def test_staff_assignment_rules(client, world):  # type: ignore[no-untyped-def]
    h = hdr(world, world.instructor)
    instr = client.put(
        f"{API}/sections/{world.s1.id}/staff",
        headers=h,
        json={"email": world.instructor2.email, "role_key": "instructor"},
    )
    assert instr.status_code == 403  # only course managers assign instructors
    ta = client.put(
        f"{API}/sections/{world.s1.id}/staff",
        headers=h,
        json={"email": world.advisor.email, "role_key": "teaching_assistant", "granted_capabilities": ["course.read"]},
    )
    assert ta.status_code == 200 and ta.json()["granted_capabilities"] == ["course.read"]
    admin = hdr(world, world.admin)
    assert (
        client.put(
            f"{API}/sections/{world.s1.id}/staff",
            headers=admin,
            json={"email": world.instructor2.email, "role_key": "instructor"},
        ).status_code
        == 200
    )
    staff = client.get(f"{API}/sections/{world.s1.id}/staff", headers=admin).json()
    assert {s["full_name"] for s in staff} >= {"Ivan Instructor", "Iris Instructor", "Avi Advisor"}
    assert (
        client.delete(
            f"{API}/sections/{world.s1.id}/staff/{world.advisor.id}?role_key=teaching_assistant", headers=h
        ).status_code
        == 204
    )


def test_terms_holidays_and_archive(client, world):  # type: ignore[no-untyped-def]
    h = hdr(world, world.registrar)
    created = client.post(
        f"{API}/terms",
        headers=h,
        json={"code": "S27", "name": "Spring 2027", "start_date": "2027-02-01", "end_date": "2027-06-01"},
    )
    assert created.status_code == 201
    assert (
        client.post(
            f"{API}/terms",
            headers=h,
            json={"code": "S27", "name": "x", "start_date": "2027-02-01", "end_date": "2027-06-01"},
        ).status_code
        == 409
    )
    term_id = created.json()["id"]
    assert client.patch(f"{API}/terms/{term_id}", headers=h, json={"name": "Spring '27"}).json()["name"] == "Spring '27"
    holiday = client.post(f"{API}/holidays", headers=h, json={"day": "2027-03-26", "name": "Independence Day"})
    assert holiday.status_code == 201
    assert client.post(f"{API}/holidays", headers=h, json={"day": "2027-03-26", "name": "Dup"}).status_code == 409
    overview = client.get(f"{API}/app/terms", headers=h).json()
    assert any(t["code"] == "S27" and t["status"] == "upcoming" for t in overview["terms"])
    archived = client.post(f"{API}/terms/{world.term.id}/archive", headers=h).json()
    assert archived["status"] == "archived"
    # Archived terms are read-only.
    r = client.post(
        f"{API}/sections/{world.s1.id}/enrollments",
        headers=hdr(world, world.instructor),
        json={"email": world.other_student.email},
    )
    assert r.status_code == 409 and r.json()["error"]["code"] == "TERM_ARCHIVED"
    assert (
        client.post(
            f"{API}/terms",
            headers=hdr(world, world.student),
            json={"code": "X", "name": "x", "start_date": "2027-02-01", "end_date": "2027-06-01"},
        ).status_code
        == 403
    )


def test_course_management_by_admin(client, world):  # type: ignore[no-untyped-def]
    h = hdr(world, world.admin)
    course = client.post(
        f"{API}/courses",
        headers=h,
        json={
            "department_id": str(world.dept.id),
            "term_id": str(world.term.id),
            "code": "CSE999",
            "title": "Capstone",
        },
    )
    assert course.status_code == 201
    section = client.post(
        f"{API}/courses/{course.json()['id']}/sections",
        headers=h,
        json={
            "code": "02",
            "cohort_id": None,
            "schedule": [{"weekday": 1, "start": "10:00", "end": "11:30", "room": "R1"}],
        },
    )
    assert section.status_code == 201 and section.json()["course_code"] == "CSE999"
    listed = client.get(f"{API}/courses", headers=h).json()
    assert any(c["code"] == "CSE999" and len(c["sections"]) == 1 for c in listed)
    assert (
        client.post(
            f"{API}/courses",
            headers=hdr(world, world.instructor),
            json={"department_id": str(world.dept.id), "term_id": str(world.term.id), "code": "X", "title": "X"},
        ).status_code
        == 403
    )
    assert client.get(f"{API}/departments", headers=h).status_code == 200
    assert client.get(f"{API}/cohorts", headers=h).json()[0]["code"] == "2024"


def test_semester(client, world):  # type: ignore[no-untyped-def]
    out = client.get(f"{API}/app/semester", headers=world.h(world.student)).json()
    assert out["current"] == "Current Term" and out["weeksElapsed"] >= 1



def test_cannot_create_section_in_archived_term(client, world):
    archived = client.post(
        f"{API}/terms/{world.term.id}/archive",
        headers=hdr(world, world.registrar)
    )

    assert archived.status_code == 200

    response = client.post(
        f"{API}/courses/{world.c1.id}/sections",
        headers=hdr(world, world.admin),
        json={
            "code": "99",
            "cohort_id": None,
            "schedule": []
        }
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "TERM_ARCHIVED"



def test_section_rejects_invalid_meeting_times(client, world):
    h = hdr(world, world.admin)

    for start, end in [("12:00", "10:00"), ("10:00", "10:00")]:
        response = client.post(
            f"{API}/courses/{world.c1.id}/sections",
            headers=h,
            json={
                "code": "98",
                "cohort_id": None,
                "schedule": [
                    {
                        "weekday": 1,
                        "start": start,
                        "end": end,
                        "room": "R101"
                    }
                ]
            }
        )

        assert response.status_code == 422

def test_course_rejects_foreign_term(client, world, db):
    other_term = Term(
        institution_id=world.inst2.id,
        code="OTHER",
        name="Other University Term",
        start_date=world.term.start_date,
        end_date=world.term.end_date
    )

    db.add(other_term)
    db.flush()

    response = client.post(
        f"{API}/courses",
        headers=hdr(world, world.admin),
        json={
            "department_id": str(world.dept.id),
            "term_id": str(other_term.id),
            "code": "CSE998",
            "title": "Test Course"
        }
    )

    assert response.status_code == 404


def test_section_rejects_unknown_cohort(client, world):
    response = client.post(
        f"{API}/courses/{world.c1.id}/sections",
        headers=hdr(world, world.admin),
        json={
            "code": "97",
            "cohort_id": str(uuid.uuid4()),
            "schedule": []
        }
    )

    assert response.status_code == 404


def test_section_rejects_foreign_cohort(client, world, db):
    department = Department(
        institution_id=world.inst2.id,
        code="CSE",
        name="Computer Science"
    )
    db.add(department)
    db.flush()

    program = Program(
        institution_id=world.inst2.id,
        department_id=department.id,
        code="BSCSE",
        name="Computer Science"
    )
    db.add(program)
    db.flush()

    cohort = Cohort(
        institution_id=world.inst2.id,
        program_id=program.id,
        code="2027",
        name="Other University Cohort"
    )
    db.add(cohort)
    db.flush()

    response = client.post(
        f"{API}/courses/{world.c1.id}/sections",
        headers=hdr(world, world.admin),
        json={
            "code": "96",
            "cohort_id": str(cohort.id),
            "schedule": []
        }
    )

    assert response.status_code == 404

def test_section_accepts_own_cohort(client, world):
    response = client.post(
        f"{API}/courses/{world.c1.id}/sections",
        headers=hdr(world, world.admin),
        json={
            "code": "95",
            "cohort_id": str(world.cohort.id),
            "schedule": []
        }
    )

    assert response.status_code == 201
    assert response.json()["cohort_id"] == str(world.cohort.id)






def test_archived_term_blocks_staff_changes(client, world):
    admin = hdr(world, world.admin)
    registrar = hdr(world, world.registrar)

    archived = client.post(
        f"{API}/terms/{world.term.id}/archive",
        headers=registrar,
    )

    assert archived.status_code == 200

    assigned = client.put(
        f"{API}/sections/{world.s1.id}/staff",
        headers=admin,
        json={
            "email": world.instructor2.email,
            "role_key": "instructor",
        },
    )

    assert assigned.status_code == 409

    removed = client.delete(
        f"{API}/sections/{world.s1.id}/staff/{world.instructor.id}"
        "?role_key=instructor",
        headers=admin,
    )

    assert removed.status_code == 409

# ====================================
# ========================
# FEATURE 05: ASSESSMENT AND DEADLINE CREATION
# ============================================================


def _create(client, world, **over):  # type: ignore[no-untyped-def]
    body = {
        "courseId": str(world.s1.id),
        "title": "Lab 1",
        "type": "assignment",
        "dueAt": (utcnow() + timedelta(days=10)).isoformat(),
        "estimatedHours": 4,
        "maxMarks": 50,
        "weightage": 10,
        "latePolicy": "per_day_10",
        "publish": True,
        **over,
    }
    return client.post(f"{API}/app/assessments", headers=hdr(world, world.instructor), json=body)


def test_create_and_publish_notifies_students(client, world, db):  # type: ignore[no-untyped-def]
    r = _create(client, world)
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "published" and r.json()["latePolicy"].startswith("−10% per day")
    assert (
        db.scalar(
            select(Notification).where(
                Notification.user_id == world.student.id, Notification.kind == "assessment_published"
            )
        )
        is not None
    )
    rows = client.get(f"{API}/app/assessments", headers=world.h(world.instructor)).json()
    assert rows[0]["totalStudents"] == 12


def test_naive_datetime_rejected(client, world):  # type: ignore[no-untyped-def]
    r = _create(client, world, dueAt="2030-01-01T10:00:00")
    assert r.status_code == 422


def test_students_only_see_published_work(client, world, db):  # type: ignore[no-untyped-def]
    make_assessment(db, world.s1, title="Draft one", state="draft")
    make_assessment(db, world.s1, title="Live one")
    student = {a["title"] for a in client.get(f"{API}/app/assignments", headers=world.h(world.student)).json()}
    staff = {a["title"] for a in client.get(f"{API}/app/assignments", headers=world.h(world.instructor)).json()}
    assert student == {"Live one"} and staff == {"Draft one", "Live one"}


def test_clash_warning_blocks_publish_until_confirmed(client, world, db):  # type: ignore[no-untyped-def]
    due = utcnow() + timedelta(days=8)
    make_assessment(db, world.s2, kind="exam", weight=30, due=due, title="AI Midterm")
    draft = make_assessment(db, world.s1, kind="exam", weight=30, due=due + timedelta(hours=2), state="draft")
    h = hdr(world, world.instructor)
    r = client.post(f"{API}/assessments/{draft.id}/publish", headers=h, json={"confirm_warnings": False})
    assert r.status_code == 409 and r.json()["error"]["code"] == "PUBLISH_WARNINGS"
    details = r.json()["error"]["details"]
    assert details["warnings"][0]["code"] == "CLASH" and details["warnings"][0]["affected_students"] == 12
    assert len(details["suggestions"]) == 3
    assert all(s["clashing_students"] == 0 for s in details["suggestions"])
    ok = client.post(f"{API}/assessments/{draft.id}/publish", headers=h, json={"confirm_warnings": True})
    assert ok.status_code == 200 and ok.json()["state"] == "published"


def test_reschedule_needs_confirmation_and_version(client, world, db):  # type: ignore[no-untyped-def]
    a = make_assessment(db, world.s1, title="Essay")
    h = hdr(world, world.instructor)
    new_due = (a.due_at + timedelta(days=2)).isoformat()
    first = client.patch(
        f"{API}/assessments/{a.id}", headers=h, json={"expected_version": a.version, "due_at": new_due}
    )
    assert first.status_code == 409 and first.json()["error"]["code"] == "RESCHEDULE_CONFIRMATION_REQUIRED"
    ok = client.patch(
        f"{API}/assessments/{a.id}",
        headers=h,
        json={"expected_version": a.version, "due_at": new_due, "confirm_reschedule": True},
    )
    assert ok.status_code == 200 and ok.json()["version"] == 2
    stale = client.patch(f"{API}/assessments/{a.id}", headers=h, json={"expected_version": 1, "title": "x"})
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "VERSION_CONFLICT"
    assert db.scalar(select(Notification).where(Notification.kind == "assessment_rescheduled")) is not None


def test_ta_without_capability_cannot_create(client, world):  # type: ignore[no-untyped-def]
    body = {"courseId": str(world.s1.id), "title": "X", "dueAt": (utcnow() + timedelta(days=3)).isoformat()}
    assert client.post(f"{API}/app/assessments", headers=hdr(world, world.ta), json=body).status_code == 403


def test_cancel_hides_from_students(client, world, db):  # type: ignore[no-untyped-def]
    a = make_assessment(db, world.s1, title="Gone")
    r = client.post(
        f"{API}/assessments/{a.id}/cancel", headers=hdr(world, world.instructor), json={"reason": "Moved to next term"}
    )
    assert r.json()["state"] == "canceled"
    assert client.get(f"{API}/app/assignments", headers=world.h(world.student)).json() == []


# ============================================================
# FEATURE 06: UNIFIED DEADLINE CALENDAR
# ============================================================


def test_calendar_and_ics(client, world, db):  # type: ignore[no-untyped-def]
    make_assessment(db, world.s1, title="Quiz A", kind="quiz")
    events = client.get(f"{API}/app/calendar-events", headers=world.h(world.student)).json()
    assert events[0]["title"] == "Quiz A" and events[0]["type"] == "quiz"
    ics = client.get(f"{API}/calendar/export.ics", headers=world.h(world.student))
    assert ics.status_code == 200 and "BEGIN:VCALENDAR" in ics.text and "Quiz A" in ics.text
    assert ics.headers["content-disposition"].startswith("attachment")


def test_guardian_sees_shared_deadlines_only(client, world, db):  # type: ignore[no-untyped-def]
    make_assessment(db, world.s1, title="Shared")
    assert client.get(f"{API}/app/calendar-events", headers=world.h(world.guardian)).json() == []
    world.link(fields=["deadlines"])
    titles = [e["title"] for e in client.get(f"{API}/app/calendar-events", headers=world.h(world.guardian)).json()]
    assert titles == ["Student: Shared"]


def test_guardian_milestone_visibility(client, world, db):
    project = make_assessment(
        db,
        world.s1,
        kind="project",
        title="Software Engineering Project",
        due=utcnow() + timedelta(days=30),
    )

    response = client.post(
        f"{API}/assessments/{project.id}/milestones",
        headers=hdr(world, world.instructor),
        json={
            "title": "Project Proposal",
            "due_at": (utcnow() + timedelta(days=5)).isoformat(),
        },
    )

    assert response.status_code == 201

    headers = world.h(world.guardian)

    def milestone_titles():
        response = client.get(
            f"{API}/app/calendar-events",
            headers=headers,
        )

        assert response.status_code == 200

        return [
            event["title"]
            for event in response.json()
            if event["title"].endswith("Project Proposal")
        ]

    # Case 1: No guardian link
    assert milestone_titles() == []

    # Case 2: Guardian linked without student consent
    link = world.link(
        consent=False,
        fields=["deadlines"],
    )

    assert milestone_titles() == []

    # Case 3: Consent given, but deadlines not shared
    link.student_consented_at = utcnow()
    link.permitted_fields = ["workload_level"]
    db.flush()

    assert milestone_titles() == []

    # Case 4: Consent given and deadlines shared
    link.permitted_fields = ["deadlines"]
    db.flush()

    assert milestone_titles() == ["Student: Project Proposal"]




def test_calendar_includes_project_milestones(client, world, db):


    project = make_assessment(
        db,
        world.s1,
        kind="project",
        title="Software Engineering Project",
        due=utcnow() + timedelta(days=30)
    )

    response = client.post(
        f"{API}/assessments/{project.id}/milestones",
        headers=hdr(world, world.instructor),
        json={
            "title": "Project Proposal",
            "due_at": (utcnow() + timedelta(days=5)).isoformat()
        }
    )

    assert response.status_code == 201

    events = client.get(
        f"{API}/app/calendar-events",
        headers=world.h(world.student)
    ).json()

    assert any(
        event["title"] == "Project Proposal"
        for event in events
    )





def test_calendar_milestone_visibility(client, world, db):
    project = make_assessment(
        db,
        world.s1,
        kind="project",
        title="Private Course Project",
        due=utcnow() + timedelta(days=30),
    )

    response = client.post(
        f"{API}/assessments/{project.id}/milestones",
        headers=hdr(world, world.instructor),
        json={
            "title": "Project Design",
            "due_at": (utcnow() + timedelta(days=5)).isoformat(),
        },
    )

    assert response.status_code == 201

    for user in [world.student, world.instructor]:
        response = client.get(
            f"{API}/app/calendar-events",
            headers=world.h(user),
        )

        assert response.status_code == 200
        assert any(
            event["title"] == "Project Design"
            for event in response.json()
        )

    for user in [
        world.other_student,
        world.instructor2,
        world.foreign,
    ]:
        response = client.get(
            f"{API}/app/calendar-events",
            headers=world.h(user),
        )

        assert response.status_code == 200
        assert not any(
            event["title"] == "Project Design"
            for event in response.json()
        )



def test_calendar_ics_includes_milestones(client, world, db):
    project = make_assessment(
        db,
        world.s1,
        kind="project",
        title="Software Engineering Project",
        due=utcnow() + timedelta(days=30),
    )

    due_at = utcnow() + timedelta(days=5)

    response = client.post(
        f"{API}/assessments/{project.id}/milestones",
        headers=hdr(world, world.instructor),
        json={
            "title": "ICS Project Proposal",
            "due_at": due_at.isoformat(),
        },
    )

    assert response.status_code == 201

    # Enrolled student exports calendar
    response = client.get(
        f"{API}/calendar/export.ics",
        headers=world.h(world.student),
    )

    assert response.status_code == 200
    assert "BEGIN:VCALENDAR" in response.text
    assert "ICS Project Proposal" in response.text
    assert response.headers["content-type"].startswith("text/calendar")

    milestone_event = next(
        event
        for event in response.text.split("BEGIN:VEVENT")
        if "ICS Project Proposal" in event
    )

    assert f"DTSTART:{due_at.strftime('%Y%m%dT%H%M%SZ')}" in milestone_event

    # Unauthorized users cannot export the milestone
    for user in [world.other_student, world.instructor2, world.foreign, world.guardian]:
        response = client.get(
            f"{API}/calendar/export.ics",
            headers=world.h(user),
        )

        assert response.status_code == 200
        assert "ICS Project Proposal" not in response.text

    # Guardian receives permission to view deadlines
    world.link(fields=["deadlines"])

    response = client.get(
        f"{API}/calendar/export.ics",
        headers=world.h(world.guardian),
    )

    assert response.status_code == 200
    assert "Student: ICS Project Proposal" in response.text


# ============================================================
# FEATURE 07: DEADLINE EXTENSION WORKFLOW
# ============================================================


def _request(client, world, a, days=2):  # type: ignore[no-untyped-def]
    return client.post(
        f"{API}/app/extensions",
        headers=hdr(world, world.student),
        json={
            "assignmentId": str(a.id),
            "requestedDeadline": (a.due_at + timedelta(days=days)).isoformat(),
            "reason": "Medical appointment",
        },
    )


def test_extension_approval_moves_due_date(client, world, db):  # type: ignore[no-untyped-def]
    a = make_assessment(db, world.s1, title="Ext me")
    req = _request(client, world, a)
    assert req.status_code == 201 and req.json()["status"] == "pending"
    rid = req.json()["id"]
    assert _request(client, world, a).json()["error"]["code"] == "EXTENSION_ALREADY_OPEN"
    short = client.post(
        f"{API}/app/extensions/{rid}/review",
        headers=hdr(world, world.instructor),
        json={"decision": "approved", "comment": "ok"},
    )
    assert short.status_code == 422  # comment too short
    ok = client.post(
        f"{API}/app/extensions/{rid}/review",
        headers=hdr(world, world.instructor),
        json={"decision": "approved", "comment": "Approved, get well soon"},
    )
    assert ok.json()["status"] == "approved" and ok.json()["reviewedBy"] == "Ivan Instructor"
    override = db.scalar(select(DueDateOverride).where(DueDateOverride.assessment_id == a.id))
    assert override is not None and override.student_id == world.student.id
    card = client.get(f"{API}/app/assignments/{a.id}", headers=world.h(world.student)).json()
    assert card["extendedDeadline"] is not None
    again = client.post(
        f"{API}/app/extensions/{rid}/review",
        headers=hdr(world, world.instructor),
        json={"decision": "rejected", "comment": "Changed my mind"},
    )
    assert again.status_code == 409


def test_long_extension_needs_coordinator(client, world, db):  # type: ignore[no-untyped-def]
    a = make_assessment(db, world.s1, title="Long")
    rid = _request(client, world, a, days=14).json()["id"]
    step = client.post(
        f"{API}/app/extensions/{rid}/review",
        headers=hdr(world, world.instructor),
        json={"decision": "approved", "comment": "Fine by me"},
    ).json()
    assert step["stage"] == "pending_coordinator"
    final = client.post(
        f"{API}/app/extensions/{rid}/review",
        headers=hdr(world, world.coordinator),
        json={"decision": "approved", "comment": "Coordinator approves"},
    )
    assert final.json()["status"] == "approved"


def test_counter_offer_and_withdraw(client, world, db):  # type: ignore[no-untyped-def]
    a = make_assessment(db, world.s1)
    rid = _request(client, world, a).json()["id"]
    counter = client.post(
        f"{API}/app/extensions/{rid}/review",
        headers=hdr(world, world.instructor),
        json={
            "decision": "counter_offered",
            "comment": "One day only",
            "approvedDeadline": (a.due_at + timedelta(days=1)).isoformat(),
        },
    )
    assert counter.json()["status"] == "counter_offered"
    assert (
        client.post(f"{API}/app/extensions/{rid}/withdraw", headers=hdr(world, world.student)).json()["status"]
        == "withdrawn"
    )
    assert client.post(f"{API}/app/extensions/{rid}/withdraw", headers=hdr(world, world.student)).status_code == 409


def test_other_instructor_cannot_review(client, world, db):  # type: ignore[no-untyped-def]
    a = make_assessment(db, world.s1)
    rid = _request(client, world, a).json()["id"]
    r = client.post(
        f"{API}/app/extensions/{rid}/review",
        headers=hdr(world, world.instructor2),
        json={"decision": "approved", "comment": "Not my course"},
    )
    assert r.status_code == 403
    assert all(x["id"] != rid for x in client.get(f"{API}/app/extensions", headers=world.h(world.instructor2)).json())


def test_advisor_review_notifies_instructor(client, world, db):  # type: ignore[no-untyped-def]
    a = make_assessment(db, world.s1)
    rid = _request(client, world, a).json()["id"]
    listed = client.get(f"{API}/app/advisees/extensions", headers=world.h(world.advisor)).json()
    assert [x["id"] for x in listed] == [rid]
    r = client.post(
        f"{API}/app/extensions/{rid}/advise",
        headers=hdr(world, world.advisor),
        json={"recommendation": "support", "comment": "Student has a documented condition"},
    )
    assert r.status_code == 200 and r.json()["comments"][-1]["role"] == "advisor"
    assert (
        db.scalar(
            select(Notification).where(
                Notification.user_id == world.instructor.id, Notification.kind == "extension_reviewed"
            )
        )
        is not None
    )
    stranger = client.post(
        f"{API}/app/extensions/{rid}/advise",
        headers=hdr(world, world.helpdesk),
        json={"recommendation": "info", "comment": "Not disputed yet"},
    )
    assert stranger.status_code == 404


def test_support_disputes_are_audited(client, world, db):  # type: ignore[no-untyped-def]
    assert client.get(f"{API}/app/support/disputes", headers=world.h(world.helpdesk)).json() == []
    assert db.scalar(select(AuditEvent).where(AuditEvent.action == "read.extension_disputes")) is not None
    assert client.get(f"{API}/app/support/disputes", headers=world.h(world.advisor)).status_code == 403


# ============================================================
# FEATURE 08: LATE SUBMISSION POLICIES
# ============================================================


def test_on_time_submission_and_grading(client, world, db):  # type: ignore[no-untyped-def]
    a = make_assessment(db, world.s1, title="Graded")
    sub = client.post(f"{API}/app/assignments/{a.id}/submit", headers=hdr(world, world.student), json={"note": "done"})
    assert sub.status_code == 201 and sub.json()["onTime"] is True
    queue = client.get(f"{API}/app/grading-queue", headers=world.h(world.instructor)).json()
    assert queue[0]["status"] == "ungraded" and queue[0]["canGrade"] is True
    over = client.post(
        f"{API}/app/grading-queue/{sub.json()['id']}/grade",
        headers=hdr(world, world.instructor),
        json={"marks": 1000, "feedback": ""},
    )
    assert over.status_code == 422
    graded = client.post(
        f"{API}/app/grading-queue/{sub.json()['id']}/grade",
        headers=hdr(world, world.instructor),
        json={"marks": 80, "feedback": "Good"},
    ).json()
    assert graded["marks"] == 80 and graded["adjustedMarks"] == 80
    card = client.get(f"{API}/app/assignments/{a.id}", headers=world.h(world.student)).json()
    assert card["status"] == "graded" and card["feedback"] == "Good"
    assert db.scalar(select(Notification).where(Notification.kind == "grade_posted")) is not None


def test_late_penalty_and_waiver(client, world, db):  # type: ignore[no-untyped-def]
    a = make_assessment(db, world.s1, due=utcnow() - timedelta(hours=30))
    h = hdr(world, world.student)
    sub = client.post(f"{API}/app/assignments/{a.id}/submit", headers=h, json={"note": "late"}).json()
    assert sub["onTime"] is False and sub["status"] == "late"
    row = db.get(Submission, sub["id"])
    assert row.late_days == 2 and row.penalty_percent == 20  # institution default: 10%/day after 15 min grace
    graded = client.post(
        f"{API}/app/grading-queue/{sub['id']}/grade",
        headers=hdr(world, world.instructor),
        json={"marks": 100, "feedback": ""},
    ).json()
    assert graded["adjustedMarks"] == 80
    assert (
        client.get(f"{API}/app/assessments/{a.id}/late-submissions", headers=world.h(world.instructor)).json()[0][
            "penaltyPercent"
        ]
        == 20
    )
    assert (
        client.post(
            f"{API}/submissions/{sub['id']}/waive", headers=hdr(world, world.ta), json={"reason": "TA tries"}
        ).status_code
        == 403
    )
    assert client.post(
        f"{API}/submissions/{sub['id']}/waive",
        headers=hdr(world, world.instructor),
        json={"reason": "Documented illness"},
    ).json() == {"id": sub["id"], "waived": True}
    db.refresh(row)
    assert row.grade.adjusted_score == 100


def test_no_late_policy_refuses_and_policy_is_editable(client, world, db):  # type: ignore[no-untyped-def]
    a = make_assessment(db, world.s1, due=utcnow() - timedelta(hours=1))
    r = client.put(
        f"{API}/assessments/{a.id}/late-policy",
        headers=hdr(world, world.coordinator),
        json={"mode": "no_late", "grace_minutes": 0},
    )
    assert r.status_code == 200 and r.json()["late_policy"]["mode"] == "no_late"
    refused = client.post(f"{API}/app/assignments/{a.id}/submit", headers=hdr(world, world.student), json={"note": ""})
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "LATE_NOT_ACCEPTED"


def test_file_upload_and_download_permissions(client, world, db):  # type: ignore[no-untyped-def]
    h = hdr(world, world.student)
    up = client.post(
        f"{API}/files",
        headers=h,
        data={"purpose": "submission"},
        files={"file": ("work.pdf", b"%PDF-1.4 hello", "application/pdf")},
    )
    assert up.status_code == 201
    fid = up.json()["id"]
    bad = client.post(
        f"{API}/files",
        headers=h,
        data={"purpose": "submission"},
        files={"file": ("evil.pdf", b"MZ not a pdf", "application/pdf")},
    )
    assert bad.json()["error"]["code"] == "FILE_CONTENT_MISMATCH"
    exe = client.post(f"{API}/files", headers=h, data={"purpose": "submission"}, files={"file": ("x.exe", b"MZ", "x")})
    assert exe.json()["error"]["code"] == "FILE_TYPE_NOT_ALLOWED"
    assert client.get(f"{API}/files/{fid}", headers=world.h(world.instructor)).status_code == 404
    a = make_assessment(db, world.s1)
    client.post(f"{API}/app/assignments/{a.id}/submit", headers=h, json={"note": "", "fileId": fid})
    download = client.get(f"{API}/files/{fid}", headers=world.h(world.instructor))
    assert download.status_code == 200 and download.content == b"%PDF-1.4 hello"
    assert client.get(f"{API}/files/{fid}", headers=world.h(world.instructor2)).status_code == 404


# ============================================================
# FEATURE 09: PROJECT MILESTONES
# ============================================================


def test_milestones_with_dependencies(client, world, db):  # type: ignore[no-untyped-def]
    project = make_assessment(db, world.s1, kind="project", due=utcnow() + timedelta(days=30))
    h = hdr(world, world.instructor)

    def body(title, days, deps=()):  # type: ignore[no-untyped-def]
        return {"title": title, "due_at": (utcnow() + timedelta(days=days)).isoformat(), "depends_on": list(deps)}

    rows = client.post(f"{API}/assessments/{project.id}/milestones", headers=h, json=body("Proposal", 5)).json()
    proposal = rows[0]["id"]
    rows = client.post(
        f"{API}/assessments/{project.id}/milestones", headers=h, json=body("Design", 3, [proposal])
    ).json()
    design = next(r for r in rows if r["title"] == "Design")
    assert design["warnings"] == ["Due before its dependency 'Proposal'."]
    loop = client.put(f"{API}/milestones/{proposal}", headers=h, json=body("Proposal", 5, [design["id"]]))
    assert loop.status_code == 422 and loop.json()["error"]["code"] == "DEPENDENCY_CYCLE"
    late = client.post(f"{API}/assessments/{project.id}/milestones", headers=h, json=body("After", 40))
    assert late.status_code == 422
    assert len(client.get(f"{API}/assessments/{project.id}/milestones", headers=world.h(world.student)).json()) == 2


def test_milestone_rejects_duplicate_dependencies(client, world, db):
    project = make_assessment(
        db,
        world.s1,
        kind="project",
        due=utcnow() + timedelta(days=30),
    )

    headers = hdr(world, world.instructor)
    endpoint = f"{API}/assessments/{project.id}/milestones"

    # Create the first milestone
    response = client.post(
        endpoint,
        headers=headers,
        json={
            "title": "Proposal",
            "due_at": (utcnow() + timedelta(days=5)).isoformat(),
        },
    )

    assert response.status_code == 201

    proposal_id = response.json()[0]["id"]

    # Attempt to create a duplicate dependency
    response = client.post(
        endpoint,
        headers=headers,
        json={
            "title": "Design",
            "due_at": (utcnow() + timedelta(days=10)).isoformat(),
            "depends_on": [proposal_id, proposal_id],
        },
    )

    assert response.status_code == 422

    # Verify that no invalid milestone was created
    response = client.get(endpoint, headers=headers)

    assert response.status_code == 200
    assert len(response.json()) == 1

def test_milestone_rejects_invalid_dependencies(client, world, db):
    project = make_assessment(
        db,
        world.s1,
        kind="project",
        due=utcnow() + timedelta(days=30),
    )

    other_project = make_assessment(
        db,
        world.s1,
        kind="project",
        due=utcnow() + timedelta(days=30),
    )

    headers = hdr(world, world.instructor)
    endpoint = f"{API}/assessments/{project.id}/milestones"

    body = {
        "title": "Proposal",
        "due_at": (utcnow() + timedelta(days=5)).isoformat(),
    }

    # Create a milestone in the first project
    response = client.post(endpoint, headers=headers, json=body)
    assert response.status_code == 201
    milestone_id = response.json()[0]["id"]

    # Create a milestone in another project
    response = client.post(
        f"{API}/assessments/{other_project.id}/milestones",
        headers=headers,
        json=body,
    )

    assert response.status_code == 201
    other_id = response.json()[0]["id"]

    # Reject unknown and cross-project dependencies
    for dependency in [str(uuid.uuid4()), other_id]:
        response = client.post(
            endpoint,
            headers=headers,
            json={
                **body,
                "title": "Invalid Milestone",
                "depends_on": [dependency],
            },
        )

        assert response.status_code == 422

    # Reject dependency on itself
    response = client.put(
        f"{API}/milestones/{milestone_id}",
        headers=headers,
        json={
            **body,
            "depends_on": [milestone_id],
        },
    )

    assert response.status_code == 422

    # Verify original milestone remains unchanged
    response = client.get(endpoint, headers=headers)

    assert response.status_code == 200
    assert len(response.json()) == 1
    assert response.json()[0]["depends_on"] == []



def test_milestone_deadline_on_edit(client, world, db):
    project_due = utcnow() + timedelta(days=30)

    project = make_assessment(
        db,
        world.s1,
        kind="project",
        due=project_due,
    )

    headers = hdr(world, world.instructor)
    endpoint = f"{API}/assessments/{project.id}/milestones"

    # Accept a milestone due exactly on the project deadline
    response = client.post(
        endpoint,
        headers=headers,
        json={
            "title": "Final Phase",
            "due_at": project_due.isoformat(),
        },
    )

    assert response.status_code == 201

    milestone = response.json()[0]
    milestone_id = milestone["id"]

    # Attempt to move the milestone beyond the project deadline
    response = client.put(
        f"{API}/milestones/{milestone_id}",
        headers=headers,
        json={
            "title": "Invalid Update",
            "due_at": (project_due + timedelta(days=1)).isoformat(),
        },
    )

    assert response.status_code == 422

    # Verify the original milestone was not modified
    response = client.get(endpoint, headers=headers)

    assert response.status_code == 200
    assert response.json()[0]["title"] == "Final Phase"
    assert response.json()[0]["due_at"] == milestone["due_at"]



def test_milestone_access_permissions(client, world, db):
    project = make_assessment(
        db,
        world.s1,
        kind="project",
        due=utcnow() + timedelta(days=30),
    )

    endpoint = f"{API}/assessments/{project.id}/milestones"

    body = {
        "title": "Proposal",
        "due_at": (utcnow() + timedelta(days=5)).isoformat(),
    }

    # Assigned instructor creates a milestone
    response = client.post(
        endpoint,
        headers=hdr(world, world.instructor),
        json=body,
    )

    assert response.status_code == 201

    milestone_id = response.json()[0]["id"]
    edit_endpoint = f"{API}/milestones/{milestone_id}"

    # Authorized users can read milestones
    for user in [world.student, world.instructor, world.ta]:
        response = client.get(
            endpoint,
            headers=world.h(user),
        )

        assert response.status_code == 200

    # Students and read-only TAs cannot create or edit
    for user in [world.student, world.ta]:
        headers = hdr(world, user)

        assert client.post(
            endpoint, headers=headers, json=body
        ).status_code == 403

        assert client.put(
            edit_endpoint, headers=headers, json=body
        ).status_code == 403

    # Users outside the course scope cannot access milestones
    for user in [
        world.other_student,
        world.instructor2,
        world.foreign,
    ]:
        headers = hdr(world, user)

        assert client.get(
            endpoint, headers=headers
        ).status_code == 404

        assert client.post(
            endpoint, headers=headers, json=body
        ).status_code == 404

        assert client.put(
            edit_endpoint, headers=headers, json=body
        ).status_code == 404

def test_milestones_are_read_only_in_archived_term(client, world, db):
    project = make_assessment(
        db,
        world.s1,
        kind="project",
        due=utcnow() + timedelta(days=30),
    )

    headers = hdr(world, world.instructor)
    endpoint = f"{API}/assessments/{project.id}/milestones"

    body = {
        "title": "Proposal",
        "due_at": (utcnow() + timedelta(days=5)).isoformat(),
    }

    # Create a milestone before archiving
    response = client.post(
        endpoint,
        headers=headers,
        json=body,
    )

    assert response.status_code == 201
    milestone_id = response.json()[0]["id"]

    # Archive the academic term
    response = client.post(
        f"{API}/terms/{world.term.id}/archive",
        headers=hdr(world, world.registrar),
    )

    assert response.status_code == 200

    # Existing milestones remain readable
    assert client.get(
        endpoint, headers=headers
    ).status_code == 200

    # Creating new milestones is prohibited
    response = client.post(
        endpoint,
        headers=headers,
        json={**body, "title": "New Milestone"},
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "TERM_ARCHIVED"

    # Editing existing milestones is prohibited
    response = client.put(
        f"{API}/milestones/{milestone_id}",
        headers=headers,
        json={**body, "title": "Modified Proposal"},
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "TERM_ARCHIVED"


# ============================================================
# FEATURE 10: TASK EFFORT ESTIMATION
# ============================================================


def test_student_estimates_and_suppressed_summary(client, world, db):  # type: ignore[no-untyped-def]
    a = make_assessment(db, world.s1, effort=6)
    h = hdr(world, world.student)
    client.put(f"{API}/assessments/{a.id}/my-estimate", headers=h, json={"hours": 8, "note": "looks long"})
    out = client.put(f"{API}/assessments/{a.id}/my-estimate", headers=h, json={"hours": 10, "note": "revised"}).json()
    assert out["current"]["hours"] == 10 and len(out["history"]) == 2 and out["instructor_hours"] == 6
    summary = client.get(f"{API}/assessments/{a.id}/estimates/summary", headers=world.h(world.instructor)).json()
    assert summary["suppressed"] is True and summary["median_hours"] is None
    for student in world.students[1:10]:
        client.put(f"{API}/assessments/{a.id}/my-estimate", headers=hdr(world, student), json={"hours": 5})
    summary = client.get(f"{API}/assessments/{a.id}/estimates/summary", headers=world.h(world.instructor)).json()
    assert summary["students"] == 10 and summary["median_hours"] == 5.0
    assert client.get(f"{API}/assessments/{a.id}/my-estimate", headers=world.h(world.instructor)).status_code == 403


def test_estimate_summary_excludes_dropped_students(client, world, db):
    assessment = make_assessment(
        db,
        world.s1,
        effort=6,
    )

    # Ten students submit their estimates
    for student in world.students[:10]:
        response = client.put(
            f"{API}/assessments/{assessment.id}/my-estimate",
            headers=hdr(world, student),
            json={"hours": 5},
        )

        assert response.status_code == 200

    headers = hdr(world, world.instructor)

    endpoint = f"{API}/assessments/{assessment.id}/estimates/summary"

    # Check the initial summary
    response = client.get(endpoint, headers=headers)

    assert response.status_code == 200

    summary = response.json()

    assert summary["students"] == 10
    assert summary["suppressed"] is False
    assert summary["median_hours"] == 5.0

    # Drop one student from the course
    response = client.delete(
        f"{API}/sections/{world.s1.id}/enrollments/{world.student.id}",
        headers=headers,
    )

    assert response.status_code == 204

    # Check the updated summary
    response = client.get(endpoint, headers=headers)

    assert response.status_code == 200

    summary = response.json()

    assert summary["students"] == 9
    assert summary["suppressed"] is True
    assert summary["median_hours"] is None
    assert summary["mean_hours"] is None





def test_estimate_input_validation(client, world, db):
    assessment = make_assessment(
        db,
        world.s1,
        effort=6,
    )

    headers = hdr(world, world.student)
    endpoint = f"{API}/assessments/{assessment.id}/my-estimate"

    # Create a valid fractional estimate
    response = client.put(
        endpoint,
        headers=headers,
        json={"hours": 2.5},
    )

    assert response.status_code == 200

    # Test invalid inputs
    invalid_inputs = [
        {"hours": 0},
        {"hours": -1},
        {"hours": 501},
        {"hours": "invalid"},
        {"hours": 5, "note": "x" * 301},
    ]

    for body in invalid_inputs:
        response = client.put(
            endpoint,
            headers=headers,
            json=body,
        )

        assert response.status_code == 422

    # Verify invalid requests did not change the estimate
    response = client.get(endpoint, headers=headers)

    assert response.status_code == 200
    assert response.json()["current"]["hours"] == 2.5
    assert len(response.json()["history"]) == 1

    # Verify the maximum allowed value
    response = client.put(
        endpoint,
        headers=headers,
        json={"hours": 500},
    )

    assert response.status_code == 200
    assert response.json()["current"]["hours"] == 500




def test_estimate_revision_history(client, world, db):
    assessment = make_assessment(
        db,
        world.s1,
        effort=6,
    )

    headers = hdr(world, world.student)
    endpoint = f"{API}/assessments/{assessment.id}/my-estimate"

    # First estimate
    response = client.put(
        endpoint,
        headers=headers,
        json={"hours": 5.5, "note": "Initial estimate"},
    )

    assert response.status_code == 200
    assert len(response.json()["history"]) == 1

    # Identical estimate with surrounding whitespace
    response = client.put(
        endpoint,
        headers=headers,
        json={"hours": 5.5, "note": " Initial estimate "},
    )

    assert response.status_code == 200
    assert len(response.json()["history"]) == 1

    # Revise the note without changing the hours
    response = client.put(
        endpoint,
        headers=headers,
        json={"hours": 5.5, "note": "Updated reasoning"},
    )

    assert response.status_code == 200
    assert len(response.json()["history"]) == 2

    # Revise the estimated hours
    response = client.put(
        endpoint,
        headers=headers,
        json={"hours": 7.5, "note": "Revised estimate"},
    )

    assert response.status_code == 200

    result = response.json()

    assert result["current"]["hours"] == 7.5
    assert len(result["history"]) == 3
    assert result["instructor_hours"] == 6

    assert [row["hours"] for row in result["history"]] == [
        7.5, 5.5, 5.5
    ]


def test_estimate_access_permissions(client, world, db):
    assessment = make_assessment(
        db,
        world.s1,
        effort=6,
    )

    endpoint = f"{API}/assessments/{assessment.id}/my-estimate"
    summary_endpoint = f"{API}/assessments/{assessment.id}/estimates/summary"

    student_headers = hdr(world, world.student)

    # Enrolled student can submit and retrieve an estimate
    response = client.put(
        endpoint,
        headers=student_headers,
        json={"hours": 8},
    )

    assert response.status_code == 200

    assert client.get(
        endpoint, headers=student_headers
    ).status_code == 200

    # Students cannot view the class summary
    assert client.get(
        summary_endpoint, headers=student_headers
    ).status_code == 403

    # Assigned instructor can view the summary
    instructor_headers = hdr(world, world.instructor)

    assert client.get(
        summary_endpoint, headers=instructor_headers
    ).status_code == 200

    # Instructor and TA cannot submit personal student estimates
    for user in [world.instructor, world.ta]:
        headers = hdr(world, user)

        assert client.get(
            endpoint, headers=headers
        ).status_code == 403

        assert client.put(
            endpoint,
            headers=headers,
            json={"hours": 10},
        ).status_code == 403

    # Users outside the course cannot access estimates
    for user in [
        world.other_student,
        world.instructor2,
        world.foreign,
    ]:
        headers = hdr(world, user)

        assert client.get(
            endpoint, headers=headers
        ).status_code == 404

        assert client.put(
            endpoint,
            headers=headers,
            json={"hours": 10},
        ).status_code == 404

        assert client.get(
            summary_endpoint, headers=headers
        ).status_code == 404




def test_estimate_is_read_only_in_archived_term(client, world, db):
    assessment = make_assessment(
        db,
        world.s1,
        effort=6,
    )

    headers = hdr(world, world.student)
    endpoint = f"{API}/assessments/{assessment.id}/my-estimate"

    # Submit an estimate before the term is archived
    response = client.put(
        endpoint,
        headers=headers,
        json={"hours": 8},
    )

    assert response.status_code == 200

    # Archive the term
    response = client.post(
        f"{API}/terms/{world.term.id}/archive",
        headers=hdr(world, world.registrar),
    )

    assert response.status_code == 200

    # Existing estimates remain readable
    response = client.get(endpoint, headers=headers)

    assert response.status_code == 200
    assert response.json()["current"]["hours"] == 8

    # Attempt to revise an archived estimate
    response = client.put(
        endpoint,
        headers=headers,
        json={"hours": 12},
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "TERM_ARCHIVED"

    # Verify the original estimate remains unchanged
    response = client.get(endpoint, headers=headers)

    assert response.status_code == 200
    assert response.json()["current"]["hours"] == 8
    assert len(response.json()["history"]) == 1



def test_estimate_student_data_isolation(client, world, db):
    assessment = make_assessment(
        db,
        world.s1,
        effort=6,
    )

    endpoint = f"{API}/assessments/{assessment.id}/my-estimate"

    first_headers = hdr(world, world.student)
    second_headers = hdr(world, world.students[1])

    # First student submits an estimate
    response = client.put(
        endpoint,
        headers=first_headers,
        json={"hours": 5, "note": "First student private note"},
    )

    assert response.status_code == 200

    # Second student submits a different estimate
    response = client.put(
        endpoint,
        headers=second_headers,
        json={"hours": 9, "note": "Second student private note"},
    )

    assert response.status_code == 200

    # First student sees only their own estimate
    response = client.get(endpoint, headers=first_headers)

    assert response.status_code == 200
    assert response.json()["current"]["hours"] == 5
    assert len(response.json()["history"]) == 1
    assert "Second student private note" not in response.text

    # Second student sees only their own estimate
    response = client.get(endpoint, headers=second_headers)

    assert response.status_code == 200
    assert response.json()["current"]["hours"] == 9
    assert len(response.json()["history"]) == 1
    assert "First student private note" not in response.text

    # A student who has not submitted an estimate
    response = client.get(
        endpoint,
        headers=world.h(world.students[2]),
    )

    assert response.status_code == 200
    assert response.json()["current"] is None
    assert response.json()["history"] == []


def test_estimate_summary_uses_latest_revisions(client, world, db):
    assessment = make_assessment(
        db,
        world.s1,
        effort=6,
    )

    endpoint = f"{API}/assessments/{assessment.id}/my-estimate"

    # Ten students submit estimates from 1 to 10 hours
    for index, student in enumerate(world.students[:10]):
        response = client.put(
            endpoint,
            headers=hdr(world, student),
            json={
                "hours": index + 1,
                "note": "Private estimate note",
            },
        )

        assert response.status_code == 200

    # First student revises their estimate from 1 to 20 hours
    response = client.put(
        endpoint,
        headers=hdr(world, world.student),
        json={
            "hours": 20,
            "note": "Private revised note",
        },
    )

    assert response.status_code == 200
    assert len(response.json()["history"]) == 2

    # Instructor retrieves aggregate statistics
    response = client.get(
        f"{API}/assessments/{assessment.id}/estimates/summary",
        headers=world.h(world.instructor),
    )

    assert response.status_code == 200

    summary = response.json()

    # Count each student only once
    assert summary["students"] == 10
    assert summary["suppressed"] is False

    # Verify aggregate calculations
    assert summary["mean_hours"] == 7.4
    assert summary["median_hours"] == 6.5

    # Instructor estimate remains unchanged
    assert summary["instructor_hours"] == 6

    # Verify that individual private information is not exposed
    assert "Private estimate note" not in response.text
    assert "Private revised note" not in response.text

    assert set(summary) == {
        "assessment_id",
        "instructor_hours",
        "students",
        "suppressed",
        "min_cohort",
        "median_hours",
        "mean_hours",
    }


# ============================================================
# FEATURE 11: PERSONAL WORKLOAD DASHBOARD
# ============================================================


def test_workload_by_course(client, world, db):  # type: ignore[no-untyped-def]
    make_assessment(db, world.s1, effort=6)
    make_assessment(db, world.s2, effort=2)
    rows = client.get(f"{API}/app/workload/by-course", headers=world.h(world.student)).json()
    assert [(r["courseCode"], r["estimatedHours"]) for r in rows] == [("CSE470", 6.0), ("CSE422", 2.0)]
    assert rows[0]["percentage"] == 75.0
    assert client.get(f"{API}/app/workload/by-course", headers=world.h(world.registrar)).status_code == 403


# ============================================================
# FEATURE 12: WEEKLY WORKLOAD HEATMAP
# ============================================================


def test_workload_cells_week_and_month(client, world, db):  # type: ignore[no-untyped-def]
    make_assessment(db, world.s1, effort=14, due=utcnow() + timedelta(days=3), title="Big")
    cells = client.get(f"{API}/app/workload/cells", headers=world.h(world.student)).json()
    assert len(cells) == 28 and sum(c["hours"] for c in cells) > 5
    assert any("Big" in c["deadlines"] for c in cells)
    week = client.get(f"{API}/app/workload/week", headers=world.h(world.student)).json()
    assert week["students"] == 1 and len(week["days"]) == 7
    month = client.get(f"{API}/app/workload/calendar?month={utcnow():%Y-%m}", headers=world.h(world.student)).json()
    assert month["month"] == f"{utcnow():%Y-%m}"
    assert client.get(f"{API}/app/workload/calendar?month=2026-13", headers=world.h(world.student)).status_code == 422
    yearly = client.get(f"{API}/app/workload/monthly", headers=world.h(world.instructor)).json()
    assert yearly["students"] == 12 and len(yearly["rows"][0]["hours"]) == 12


def test_coordinator_views(client, world, db):  # type: ignore[no-untyped-def]
    make_assessment(db, world.s1, kind="quiz", due=utcnow() + timedelta(days=1))
    h = world.h(world.coordinator)
    heat = client.get(f"{API}/app/coordinator/heatmap", headers=h).json()
    assert {r["course"] for r in heat} == {"CSE470", "CSE422"}
    assert sum(sum(r["months"]) for r in heat) == 1
    cal = client.get(f"{API}/app/coordinator/calendar", headers=h).json()
    assert len(cal["days"]) >= 28
    dist = client.get(f"{API}/app/coordinator/deadline-distribution", headers=h).json()
    assert len(dist) == 8 and sum(w["quizzes"] for w in dist) == 1
    assert client.get(f"{API}/app/coordinator/heatmap", headers=world.h(world.student)).status_code == 403


# ============================================================
# FEATURE 13: DEADLINE CLASH AND OVERLOAD DETECTION
# ============================================================


def test_student_clash_alerts(client, world, db):  # type: ignore[no-untyped-def]
    due = utcnow() + timedelta(days=5)
    make_assessment(db, world.s1, kind="exam", weight=30, due=due, effort=30)
    make_assessment(db, world.s2, kind="exam", weight=30, due=due + timedelta(hours=3), effort=30)
    alerts = client.get(f"{API}/app/workload/clashes", headers=world.h(world.student)).json()
    kinds = {a["type"] for a in alerts}
    assert "exam_clash" in kinds and ({"excessive_workload", "major_assessments_week"} & kinds)


def test_term_clash_pass_feeds_staff_alerts(client, world, db):  # type: ignore[no-untyped-def]
    from app.controllers.controllers import term_clash_pass

    due = utcnow() + timedelta(days=6)
    make_assessment(db, world.s1, kind="exam", weight=30, due=due)
    make_assessment(db, world.s2, kind="exam", weight=30, due=due + timedelta(hours=1))
    assert term_clash_pass(db, world.inst.id, "run-1") == 1
    assert term_clash_pass(db, world.inst.id, "run-1") == 0  # idempotent per run
    alerts = client.get(f"{API}/app/workload/clashes", headers=world.h(world.instructor)).json()
    assert alerts[0]["type"] == "exam_clash" and "12 students" in alerts[0]["title"]


# ============================================================
# FEATURE 14: SMART STUDY PLANNER
# ============================================================


def test_planner_generate_accept_move_delete(client, world, db):  # type: ignore[no-untyped-def]
    make_assessment(db, world.s1, effort=6, due=utcnow() + timedelta(days=6), title="Plan me")
    h = hdr(world, world.student)
    summary = client.post(f"{API}/study-plan/regenerate", headers=h).json()
    assert summary["created"] >= 1 and summary["unscheduled"] == []
    blocks = client.post(f"{API}/app/study-blocks/generate", headers=h).json()
    assert blocks and all(b["taskTitle"] == "Plan me" for b in blocks) and all(b["aiGenerated"] for b in blocks)
    first = blocks[0]
    assert client.post(f"{API}/app/study-blocks/{first['id']}/accept", headers=h).json()["accepted"] is True
    moved = client.patch(
        f"{API}/app/study-blocks/{first['id']}",
        headers=h,
        json={"date": first["date"], "startTime": "06:00", "endTime": "07:00"},
    )
    assert moved.status_code == 200 and moved.json()["startTime"] == "06:00"
    if len(blocks) > 1:
        second = blocks[1]
        clash = client.patch(
            f"{API}/app/study-blocks/{second['id']}",
            headers=h,
            json={"date": first["date"], "startTime": "06:30", "endTime": "07:30"},
        )
        assert clash.status_code == 409
    assert client.delete(f"{API}/app/study-blocks/{first['id']}", headers=h).json() == {"deleted": True}
    assert client.get(f"{API}/app/study-blocks", headers=world.h(world.instructor)).status_code == 403


def test_planner_respects_logged_time(client, world, db):  # type: ignore[no-untyped-def]
    a = make_assessment(db, world.s1, effort=2, due=utcnow() + timedelta(days=4))
    h = hdr(world, world.student)
    client.post(f"{API}/app/timer-sessions", headers=h, json={"taskId": str(a.id), "minutes": 120, "mode": "focus"})
    assert client.post(f"{API}/study-plan/regenerate", headers=h).json()["created"] == 0


# ============================================================
# FEATURE 15: CROSS-COURSE WORKLOAD BALANCING
# ============================================================


def test_instructor_workload_and_swap_review(client, world, db):  # type: ignore[no-untyped-def]
    from app.models.models import DeadlineChangeRequest

    rows = client.get(f"{API}/app/instructor-workload", headers=world.h(world.coordinator)).json()
    ivan = next(r for r in rows if r["instructor"] == "Ivan Instructor")
    assert ivan["courses"] == 1 and ivan["students"] == 12 and ivan["weeklyHours"] == 3.0  # 1.5 h class + 1.5 h prep
    a = make_assessment(db, world.s1)
    swap = DeadlineChangeRequest(
        assessment_id=a.id,
        requested_by=world.instructor.id,
        proposed_due_at=a.due_at + timedelta(days=3),
        reason="Clashes with CSE422 exam",
    )
    db.add(swap)
    db.flush()
    listed = client.get(f"{API}/app/deadline-swaps", headers=world.h(world.coordinator)).json()
    assert listed[0]["status"] == "pending"
    decided = client.post(
        f"{API}/app/deadline-swaps/{swap.id}/review",
        headers=hdr(world, world.coordinator),
        json={"decision": "approved", "comment": "Moved to avoid the clash"},
    ).json()
    assert decided["status"] == "approved"
    db.refresh(a)
    assert a.due_at == swap.proposed_due_at and a.version == 2
    again = client.post(
        f"{API}/app/deadline-swaps/{swap.id}/review",
        headers=hdr(world, world.coordinator),
        json={"decision": "rejected", "comment": "Too late now"},
    )
    assert again.status_code == 409


# ============================================================
# FEATURE 16: TIME TRACKING PER TASK
# ============================================================


def test_timer_sessions_and_advisor_view(client, world, db):  # type: ignore[no-untyped-def]
    from app.models.models import UserPreferences

    a = make_assessment(db, world.s1, effort=5, title="Timed")
    h = hdr(world, world.student)
    assert client.post(
        f"{API}/app/timer-sessions", headers=h, json={"taskId": str(a.id), "minutes": 25, "mode": "break"}
    ).json() == {"stored": False}
    saved = client.post(
        f"{API}/app/timer-sessions", headers=h, json={"taskId": str(a.id), "minutes": 50, "mode": "focus"}
    )
    assert saved.status_code == 201 and saved.json()["minutes"] == 50 and saved.json()["courseCode"] == "CSE470"
    assert client.get(f"{API}/app/timer-sessions", headers=h).json()[0]["taskTitle"] == "Timed"
    advisor = world.h(world.advisor)
    assert client.get(f"{API}/app/advisees/{world.student.id}/time-tracking", headers=advisor).status_code == 404
    db.get(UserPreferences, world.student.id).advisor_visibility = "detail"
    db.flush()
    out = client.get(f"{API}/app/advisees/{world.student.id}/time-tracking", headers=advisor).json()
    row = next(r for r in out["rows"] if r["title"] == "Timed")
    assert row["loggedHours"] == 0.83 and row["estimateSource"] == "instructor"
    assert db.scalar(select(AuditEvent).where(AuditEvent.action == "read.advisee_time_logs")) is not None


# ============================================================
# FEATURE 17: MULTI-CHANNEL REMINDERS
# ============================================================


def test_reminders_notifications_and_delivery(client, world, db):  # type: ignore[no-untyped-def]
    from app.controllers.controllers import process_deliveries, send_deadline_reminders
    from app.models.models import NotificationDelivery

    make_assessment(db, world.s1, title="Soon", due=utcnow() + timedelta(hours=20))
    sent = send_deadline_reminders(db)
    assert sent == 12 and send_deadline_reminders(db) == 0  # idempotent
    h = hdr(world, world.student)
    rows = client.get(f"{API}/app/notifications", headers=h).json()
    assert (
        rows[0]["category"] == "assignment_reminder" and rows[0]["read"] is False and rows[0]["courseCode"] == "CSE470"
    )
    assert client.post(f"{API}/app/notifications/{rows[0]['id']}/read", headers=h).json() == {"ok": True}
    assert client.post(f"{API}/app/notifications/read-all", headers=h).json() == {"ok": True}
    assert (
        client.delete(f"{API}/app/notifications/{rows[0]['id']}", headers=hdr(world, world.students[1])).status_code
        == 404
    )
    assert process_deliveries(db) >= 12
    statuses = {d.status for d in db.scalars(select(NotificationDelivery))}
    assert statuses <= {"simulated", "sent", "failed", "skipped"}


def test_quiet_hours_defer_email(db, world):  # type: ignore[no-untyped-def]
    from app.controllers.controller_helpers import notify
    from app.models.models import NotificationDelivery, UserPreferences

    pref = db.get(UserPreferences, world.student.id)
    pref.quiet_hours_start, pref.quiet_hours_end = "00:00", "23:59"
    db.flush()
    note = notify(db, world.student, "grade_posted", {"title": "X", "course": "Y"})
    delivery = db.scalar(select(NotificationDelivery).where(NotificationDelivery.notification_id == note.id))
    assert delivery.status == "deferred" and delivery.next_attempt_at > utcnow()


def test_notification_templates(client, world):  # type: ignore[no-untyped-def]
    h = hdr(world, world.admin)
    rows = client.get(f"{API}/app/notification-templates", headers=h).json()
    assert any(r["kind"] == "otp_email" and r["locked"] for r in rows)
    ok = client.put(
        f"{API}/app/notification-templates/reminder", headers=h, json={"title": "Heads up: {title} {relative}"}
    )
    assert ok.status_code == 200 and ok.json()["customized"] is True
    bad = client.put(f"{API}/app/notification-templates/reminder", headers=h, json={"title": "{secret}"})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "INVALID_TEMPLATE"
    locked = client.put(f"{API}/app/notification-templates/otp_email", headers=h, json={"title": "x"})
    assert locked.json()["error"]["code"] == "TEMPLATE_LOCKED"
    assert client.delete(f"{API}/app/notification-templates/reminder", headers=h).json()["customized"] is False
    assert client.get(f"{API}/app/notification-templates", headers=world.h(world.student)).status_code == 403


# ============================================================
# FEATURE 18: ESCALATION ALERTS
# ============================================================


def test_repeated_misses_escalate(client, world, db):  # type: ignore[no-untyped-def]
    from app.controllers.controllers import run_escalations

    for d in (2, 4, 6):
        make_assessment(db, world.s1, due=utcnow() - timedelta(days=d))
    assert run_escalations(db) > 0
    run_escalations(db)  # idempotent: nothing new
    mine = client.get(f"{API}/alerts", headers=world.h(world.instructor)).json()
    repeated = next(a for a in mine if a["rule_key"] == "repeated_missed")
    assert client.get(f"{API}/alerts", headers=world.h(world.instructor2)).json() == []
    ack = client.post(f"{API}/alerts/{repeated['id']}/acknowledge", headers=hdr(world, world.instructor)).json()
    assert ack["status"] == "acknowledged"
    assert (
        client.post(f"{API}/alerts/{repeated['id']}/acknowledge", headers=hdr(world, world.instructor2)).status_code
        == 404
    )
    advisor_alerts = client.get(f"{API}/alerts", headers=world.h(world.advisor)).json()
    assert {a["rule_key"] for a in advisor_alerts} >= {"repeated_missed"}


# ============================================================
# FEATURE 19: GROUP PROJECT TASK BOARD
# ============================================================


def test_groups_boards_cards_and_chat(client, world, db):  # type: ignore[no-untyped-def]
    project = make_assessment(db, world.s1, kind="project", title="Capstone", due=utcnow() + timedelta(days=30))
    staff = hdr(world, world.instructor)
    groups = client.post(f"{API}/app/project-groups/{project.id}/assign", headers=staff, json={"groupSize": 5}).json()
    assert groups["placed"] == 12 and sorted(len(g["members"]) for g in groups["groups"]) == [4, 4, 4]
    again = client.post(f"{API}/app/project-groups/{project.id}/assign", headers=staff, json={"groupSize": 5}).json()
    assert again["placed"] == 0
    my_group = next(g for g in groups["groups"] if any(m["id"] == str(world.student.id) for m in g["members"]))
    h = hdr(world, world.student)
    projects = client.get(f"{API}/app/kanban/projects", headers=h).json()
    assert [p["id"] for p in projects] == [my_group["id"]] and projects[0]["canManage"]
    mate = next(m["id"] for m in my_group["members"] if m["id"] != str(world.student.id))
    card = client.post(
        f"{API}/app/kanban/tasks",
        headers=h,
        json={"projectId": my_group["id"], "title": "Write intro", "assigneeId": mate, "estimatedHours": 3},
    ).json()
    assert card["column"] == "todo" and card["assigneeId"] == mate
    outsider = next(m["id"] for g in groups["groups"] if g["id"] != my_group["id"] for m in g["members"])
    bad = client.post(
        f"{API}/app/kanban/tasks", headers=h, json={"projectId": my_group["id"], "title": "X", "assigneeId": outsider}
    )
    assert bad.json()["error"]["code"] == "ASSIGNEE_NOT_MEMBER"
    assert client.post(
        f"{API}/app/kanban/tasks/{card['id']}/move", headers=h, json={"column": "in_progress"}
    ).json() == {"ok": True}
    updated = client.patch(
        f"{API}/app/kanban/tasks/{card['id']}", headers=h, json={"comment": "Draft is up", "priority": "high"}
    ).json()
    assert (
        updated["column"] == "in_progress"
        and updated["comments"][0]["text"] == "Draft is up"
        and updated["priority"] == "high"
    )
    assert len(client.get(f"{API}/app/kanban/activity", headers=h).json()) >= 3
    other = hdr(
        world,
        world.students[0] if outsider == str(world.student.id) else db.get(type(world.student), uuid.UUID(outsider)),
    )
    assert (
        client.patch(f"{API}/app/kanban/tasks/{card['id']}", headers=other, json={"title": "hack"}).status_code == 404
    )
    chat = client.get(f"{API}/app/kanban/projects/{my_group['id']}/chat", headers=h).json()
    assert chat["subject"].endswith("group chat")
    roles = client.patch(
        f"{API}/app/kanban/projects/{my_group['id']}/roles",
        headers=staff,
        json={"role_requirements": ["Lead"], "member_roles": {mate: "Lead"}},
    ).json()
    assert roles["roleRequirements"] == ["Lead"]
    assert (
        client.patch(
            f"{API}/app/kanban/projects/{my_group['id']}/roles", headers=h, json={"role_requirements": []}
        ).status_code
        == 403
    )
    moved = client.post(
        f"{API}/app/project-groups/{project.id}/move",
        headers=staff,
        json={"studentId": mate, "boardId": next(g["id"] for g in groups["groups"] if g["id"] != my_group["id"])},
    ).json()
    assert sum(len(g["members"]) for g in moved["groups"]) == 12
    assert client.delete(f"{API}/app/kanban/tasks/{card['id']}", headers=h).json() == {"deleted": True}


# ============================================================
# FEATURE 20: ANNOUNCEMENTS AND DISCUSSION THREADS
# ============================================================


def test_announcements(client, world, db):  # type: ignore[no-untyped-def]
    staff = hdr(world, world.instructor)
    now_post = client.post(
        f"{API}/app/announcements",
        headers=staff,
        json={"courseId": str(world.s1.id), "title": "Lab moved", "body": "Room 204 today", "pinned": True},
    )
    assert now_post.status_code == 200 and now_post.json()["courseCode"] == "CSE470"
    later = (utcnow() + timedelta(days=2)).isoformat()
    client.post(
        f"{API}/app/announcements",
        headers=staff,
        json={"courseId": str(world.s1.id), "title": "Future", "body": "x", "publishAt": later},
    )
    seen = [a["title"] for a in client.get(f"{API}/app/announcements", headers=world.h(world.student)).json()]
    assert seen == ["Lab moved"]
    assert db.scalar(select(Notification).where(Notification.kind == "announcement")) is not None
    assert (
        client.post(
            f"{API}/app/announcements",
            headers=hdr(world, world.student),
            json={"courseId": str(world.s1.id), "title": "x", "body": "y"},
        ).status_code
        == 403
    )


def test_discussions_and_mentions(client, world, db):  # type: ignore[no-untyped-def]
    a = make_assessment(db, world.s1, title="Essay")
    h = hdr(world, world.student)
    thread = client.post(
        f"{API}/app/discussions",
        headers=h,
        json={"assignmentId": str(a.id), "title": "Word limit?", "body": "Is it 2000?", "tags": ["format"]},
    ).json()
    reply = client.post(
        f"{API}/app/discussions/{thread['id']}/reply",
        headers=hdr(world, world.instructor),
        json={"text": f"Yes. cc @{world.students[1].email}"},
    ).json()
    assert reply["replies"][0]["role"] == "instructor"
    assert db.scalar(
        select(Notification).where(Notification.kind == "mention", Notification.user_id == world.students[1].id)
    )
    liked = client.post(f"{API}/app/discussions/{thread['id']}/like", headers=h).json()
    assert liked["likes"] == 1 and liked["liked"] is True
    assert client.post(f"{API}/app/discussions/{thread['id']}/view", headers=h).json()["views"] == 1
    accepted = client.post(
        f"{API}/app/discussions/{thread['id']}/accept-reply", headers=h, json={"replyId": reply["replies"][0]["id"]}
    ).json()
    assert accepted["replies"][0]["accepted"] is True
    stranger = hdr(world, world.other_student)
    assert (
        client.post(f"{API}/app/discussions/{thread['id']}/reply", headers=stranger, json={"text": "hi"}).status_code
        == 404
    )
    assert [d["title"] for d in client.get(f"{API}/app/discussions", headers=world.h(world.students[2])).json()] == [
        "Word limit?"
    ]


def test_messages(client, world, db):  # type: ignore[no-untyped-def]
    h = hdr(world, world.student)
    directory = client.get(f"{API}/app/directory", headers=h).json()
    names = {d["name"] for d in directory}
    assert "Ivan Instructor" in names and "Avi Advisor" in names and "Olive Other" not in names
    blocked = client.post(
        f"{API}/app/conversations", headers=h, json={"recipientIds": [str(world.other_student.id)], "body": "hi"}
    )
    assert blocked.json()["error"]["code"] == "RECIPIENT_NOT_ALLOWED"
    convo = client.post(
        f"{API}/app/conversations",
        headers=h,
        json={"recipientIds": [str(world.instructor.id)], "subject": "Help", "body": "Can we meet?"},
    ).json()
    assert convo["withName"] == "Ivan Instructor" and convo["unread"] == 0
    inbox = client.get(f"{API}/app/conversations", headers=world.h(world.instructor)).json()
    assert inbox[0]["unread"] == 1 and inbox[0]["role"] == "Student"
    staff = hdr(world, world.instructor)
    assert (
        client.get(f"{API}/app/conversations/{convo['id']}/messages", headers=staff).json()[0]["body"] == "Can we meet?"
    )
    assert client.get(f"{API}/app/conversations", headers=world.h(world.instructor)).json()[0]["unread"] == 0
    sent = client.post(
        f"{API}/app/conversations/{convo['id']}/messages", headers=staff, json={"body": "Sure, Monday"}
    ).json()
    assert sent["mine"] is True
    assert (
        client.get(f"{API}/app/conversations/{convo['id']}/messages", headers=world.h(world.other_student)).status_code
        == 404
    )


# ============================================================
# FEATURE 21: SUBMISSION AND PROGRESS ANALYTICS
# ============================================================


def test_submission_analytics_and_suppression(client, world, db):  # type: ignore[no-untyped-def]
    a = make_assessment(db, world.s1, due=utcnow() - timedelta(days=1))
    for s in world.students[:6]:
        db.add(
            Submission(
                assessment_id=a.id,
                student_id=s.id,
                submitted_at=utcnow() - timedelta(days=2),
                effective_due_at=a.due_at,
                is_late=False,
            )
        )
    db.flush()
    out = client.get(f"{API}/app/analytics/submissions", headers=world.h(world.instructor)).json()
    assert (
        out["suppressed"] is False
        and out["cohortSize"] == 12
        and out["onTimeRate"] == 50.0
        and out["missingRate"] == 50.0
    )
    assert (
        client.get(f"{API}/app/analytics/submissions", headers=world.h(world.instructor2)).json()["suppressed"] is True
    )
    assert client.get(f"{API}/app/analytics/submissions", headers=world.h(world.student)).status_code == 403
    dept = client.get(f"{API}/app/analytics/department", headers=world.h(world.dept_head)).json()
    assert {d["code"] for d in dept} == {"CSE470", "CSE422"}


def test_student_activity(client, world, db):  # type: ignore[no-untyped-def]
    a = make_assessment(db, world.s1, title="Done")
    h = hdr(world, world.student)
    client.post(f"{API}/app/assignments/{a.id}/submit", headers=h, json={"note": "x"})
    client.post(f"{API}/app/timer-sessions", headers=h, json={"taskId": str(a.id), "minutes": 90, "mode": "focus"})
    assert sum(d["hours"] for d in client.get(f"{API}/app/analytics/study-hours", headers=h).json()) == 1.5
    months = client.get(f"{API}/app/analytics/monthly-activity", headers=h).json()
    assert len(months) == 6 and months[-1]["tasks"] == 1
    assert client.get(f"{API}/app/activity/recent", headers=h).json()[0]["title"] == "Submitted Done"


# ============================================================
# FEATURE 22: AT-RISK STUDENT EARLY WARNING
# ============================================================


def test_at_risk_list_and_distribution(client, world, db):  # type: ignore[no-untyped-def]
    for d in (1, 3, 5):
        make_assessment(db, world.s1, due=utcnow() - timedelta(days=d))
    rows = client.get(f"{API}/app/students-at-risk", headers=world.h(world.instructor)).json()
    assert len(rows) == 12 and rows[0]["riskLevel"] == "critical" and rows[0]["missedDeadlines"] == 3
    assert rows[0]["riskSource"] == "rules" and len(rows[0]["gpaTrend"]) == 6
    assert db.scalar(select(AuditEvent).where(AuditEvent.action == "read.risk_list")) is not None
    dist = {
        r["level"]: r["count"]
        for r in client.get(f"{API}/app/analytics/risk-distribution", headers=world.h(world.dept_head)).json()
    }
    assert dist["Critical"] == 12
    assert (
        client.get(f"{API}/app/students-at-risk", headers=world.h(world.dept_head)).json()["error"]["code"]
        == "AGGREGATE_ONLY"
    )
    # The built-in advisor role holds risk.read at institution scope (unchanged from the previous backend).
    advisees = client.get(f"{API}/app/students-at-risk", headers=world.h(world.advisor)).json()
    assert "Student 00" in [r["name"] for r in advisees]


# ============================================================
# FEATURE 23: REPORT EXPORT
# ============================================================


def _period():  # type: ignore[no-untyped-def]
    today = utcnow().date()
    return {"date_from": (today - timedelta(days=30)).isoformat(), "date_to": (today + timedelta(days=1)).isoformat()}


def test_report_export_builds_and_downloads(client, world, db):  # type: ignore[no-untyped-def]
    make_assessment(db, world.s1, due=utcnow() - timedelta(days=2), title="Old")
    h = hdr(world, world.instructor)
    for fmt in ("xlsx", "pdf"):
        r = client.post(f"{API}/reports", headers=h, json={"kind": "deadlines", "file_format": fmt, **_period()})
        assert r.status_code == 202, r.text
    rows = client.get(f"{API}/reports", headers=h).json()
    assert {x["status"] for x in rows} == {"ready"} and {x["row_count"] for x in rows} == {1}
    xlsx = next(x for x in rows if x["file_format"] == "xlsx")
    download = client.get(f"{API}/reports/{xlsx['id']}/download", headers=world.h(world.instructor))
    assert download.status_code == 200 and download.content[:2] == b"PK"
    assert client.get(f"{API}/reports/{xlsx['id']}/download", headers=world.h(world.coordinator)).status_code == 404
    denied = client.post(
        f"{API}/reports",
        headers=hdr(world, world.student),
        json={"kind": "deadlines", "file_format": "pdf", **_period()},
    )
    assert denied.status_code == 403


def test_student_progress_report_for_advisor(client, world, db):  # type: ignore[no-untyped-def]
    from app.models.models import UserPreferences

    db.get(UserPreferences, world.student.id).advisor_visibility = "detail"
    db.flush()
    h = hdr(world, world.advisor)
    assert [s["name"] for s in client.get(f"{API}/reports/students", headers=h).json()] == ["Student 00"]
    r = client.post(
        f"{API}/reports",
        headers=h,
        json={"kind": "student_progress", "file_format": "xlsx", "student_id": str(world.student.id), **_period()},
    )
    assert r.status_code == 202
    assert client.get(f"{API}/reports", headers=h).json()[0]["status"] == "ready"
    other = client.post(
        f"{API}/reports",
        headers=h,
        json={"kind": "student_progress", "file_format": "xlsx", "student_id": str(world.students[1].id), **_period()},
    )
    assert other.status_code == 403


# ============================================================
# FEATURE 24: CALENDAR SYNCHRONIZATION
# ============================================================


def test_simulated_calendar_sync(client, world, db):  # type: ignore[no-untyped-def]
    make_assessment(db, world.s1, title="Synced")
    h = hdr(world, world.student)
    providers_ = client.get(f"{API}/calendar-providers", headers=h).json()
    assert {p["id"]: p["mode"] for p in providers_} == {"google": "simulated", "microsoft": "simulated"}
    assert client.post(f"{API}/calendar-connections/google/start", headers=h).status_code == 501
    conn = client.post(
        f"{API}/calendar-connections", headers=h, json={"provider": "google", "authorization_code": "simulated-consent"}
    )
    assert conn.status_code == 201 and conn.json()["simulated"] is True
    first = client.post(f"{API}/calendar-connections/{conn.json()['id']}/sync", headers=h).json()
    assert first["created"] == 1
    second = client.post(f"{API}/calendar-connections/{conn.json()['id']}/sync", headers=h).json()
    assert second["created"] == 0 and second["updated"] == 0
    assert (
        client.post(f"{API}/calendar-connections/{conn.json()['id']}/revoke", headers=h).json()["status"] == "revoked"
    )
    assert (
        client.post(
            f"{API}/calendar-connections/{conn.json()['id']}/sync", headers=hdr(world, world.students[1])
        ).status_code
        == 404
    )


# ============================================================
# FEATURE 25: AUDIT LOGS AND SYSTEM CONFIGURATION
# ============================================================


def test_settings_thresholds_and_audit(client, world):  # type: ignore[no-untyped-def]
    h = hdr(world, world.admin)
    settings = {s["key"]: s for s in client.get(f"{API}/admin/settings", headers=h).json()}
    assert settings["workload.spread_days"]["value"] == 7 and settings["workload.spread_days"]["overridden"] is False
    updated = client.put(f"{API}/admin/settings/workload.spread_days", headers=h, json={"value": 5}).json()
    assert updated["value"] == 5 and updated["overridden"] is True
    bad = client.put(
        f"{API}/admin/settings/workload.thresholds",
        headers=h,
        json={"value": {"light_max": 0.9, "moderate_max": 0.5, "heavy_max": 1}},
    )
    assert bad.status_code == 422
    assert client.delete(f"{API}/admin/settings/workload.spread_days", headers=h).json()["value"] == 7
    threshold = client.post(f"{API}/app/system-thresholds/late-per-day", headers=h, json={"value": "12.5"}).json()
    assert threshold["value"] == "12.5"
    logs = client.get(f"{API}/app/audit-logs", headers=world.h(world.admin)).json()
    assert any(r["action"] == "config.setting_changed" and r["user"] == "Ada Admin" for r in logs)
    minimal = client.get(f"{API}/app/audit-logs", headers=world.h(world.helpdesk)).json()
    assert all(r["category"] in ("security", "access") and r["ip"] == "" for r in minimal)
    assert client.get(f"{API}/app/audit-logs", headers=world.h(world.student)).status_code == 403
    overview = client.get(f"{API}/app/admin/overview", headers=world.h(world.admin)).json()
    assert overview["totalUsers"] == 24 and len(overview["userGrowth"]) == 6


# ============================================================
# FEATURE 26: ROLE DASHBOARDS
# ============================================================


def test_parent_summary_respects_permitted_fields(client, world, db):  # type: ignore[no-untyped-def]
    make_assessment(db, world.s1, title="This week", due=utcnow() + timedelta(days=2))
    assert client.get(f"{API}/app/parent/summary", headers=world.h(world.guardian)).status_code == 404
    world.link(fields=["deadlines"])
    out = client.get(f"{API}/app/parent/summary", headers=world.h(world.guardian)).json()
    assert out["permittedFields"] == ["deadlines"] and out["gpa"] is None and out["courseProgress"] == []
    assert out["upcomingDeadlines"][0]["title"] == "This week"


# ============================================================
# FEATURE 27: EXAM TIMETABLE
# ============================================================


def test_exam_scheduling_clash_and_publish(client, world, db):  # type: ignore[no-untyped-def]
    make_assessment(db, world.s1, kind="exam", weight=30, title="SE Final", due=utcnow() + timedelta(days=20))
    make_assessment(db, world.s2, kind="exam", weight=30, title="AI Final", due=utcnow() + timedelta(days=21))
    h = hdr(world, world.registrar)
    day = (utcnow() + timedelta(days=20)).date().isoformat()
    first = client.post(
        f"{API}/app/exams",
        headers=h,
        json={
            "courseCode": "CSE470",
            "date": day,
            "startTime": "09:00",
            "room": "Hall A",
            "invigilators": ["Ivan Instructor"],
        },
    )
    assert first.status_code == 201 and first.json()["invigilators"] == ["Ivan Instructor"]
    second = client.post(
        f"{API}/app/exams",
        headers=h,
        json={"courseCode": "CSE422", "date": day, "startTime": "10:00", "room": "Hall B"},
    )
    assert second.json()["status"] == "clash"
    blocked = client.post(f"{API}/app/exams/publish", headers=h, json={"confirm": False})
    assert blocked.status_code == 409 and blocked.json()["error"]["code"] == "EXAM_CLASHES"
    published = client.post(f"{API}/app/exams/publish", headers=h, json={"confirm": True}).json()
    assert published["notified"] == 12
    assert (
        client.post(
            f"{API}/app/exams",
            headers=hdr(world, world.instructor),
            json={"courseCode": "CSE470", "date": day, "startTime": "09:00", "room": "X"},
        ).status_code
        == 403
    )


# ============================================================
# FEATURE 28: SUPPORT TICKETS
# ============================================================


def test_ticket_lifecycle(client, world, db):  # type: ignore[no-untyped-def]
    h = hdr(world, world.student)
    ticket = client.post(
        f"{API}/app/tickets",
        headers=h,
        json={
            "subject": "Can't upload",
            "description": "The upload page fails.",
            "category": "general",
            "priority": "high",
        },
    ).json()
    assert ticket["status"] == "open" and ticket["priority"] == "high"
    agent = hdr(world, world.helpdesk)
    assert len(client.get(f"{API}/app/tickets", headers=agent).json()) == 1
    assert client.get(f"{API}/app/tickets", headers=hdr(world, world.students[1])).json() == []
    client.post(
        f"{API}/app/tickets/{ticket['id']}/reply",
        headers=agent,
        json={"text": "Internal: check logs", "internal": True},
    )
    reply = client.post(f"{API}/app/tickets/{ticket['id']}/reply", headers=agent, json={"text": "Try again now"}).json()
    assert len(reply["conversation"]) == 3
    student_view = client.get(f"{API}/app/tickets", headers=h).json()[0]
    assert len(student_view["conversation"]) == 2  # the internal note is hidden
    assert (
        client.post(
            f"{API}/app/tickets/{ticket['id']}/reply", headers=h, json={"text": "x", "internal": True}
        ).status_code
        == 403
    )
    escalated = client.post(
        f"{API}/app/tickets/{ticket['id']}/status", headers=agent, json={"status": "escalated"}
    ).json()
    assert escalated["status"] == "escalated" and escalated["priority"] == "critical"
    resolved = client.post(
        f"{API}/app/tickets/{ticket['id']}/status", headers=agent, json={"status": "resolved"}
    ).json()
    assert resolved["status"] == "resolved"
    assert db.scalar(select(Notification).where(Notification.kind == "ticket_update")) is not None
    found = client.get(f"{API}/app/support/users?q=student 0", headers=world.h(world.helpdesk)).json()
    assert found and "permissions" in found[0] and "mfaEnrolled" in found[0]


# ============================================================
# FEATURE 29: ADVISING AND INTERVENTIONS
# ============================================================


def test_advisees_and_interventions(client, world, db):  # type: ignore[no-untyped-def]
    h = hdr(world, world.advisor)
    rows = client.get(f"{API}/app/advisees", headers=h).json()
    assert (
        [r["name"] for r in rows] == ["Student 00"]
        and rows[0]["visibility"] == "aggregate"
        and rows[0]["gpaTrend"] == []
    )
    out = client.post(
        f"{API}/app/advisees/{world.student.id}/interventions",
        headers=h,
        json={
            "kind": "meeting",
            "summary": "Discussed planning",
            "followUpOn": (utcnow() + timedelta(days=3)).date().isoformat(),
        },
    )
    assert out.status_code == 200 and out.json()["kind"] == "meeting"
    assert client.get(f"{API}/app/advisees", headers=h).json()[0]["interventionStatus"] == "meeting_scheduled"
    assert (
        client.post(
            f"{API}/app/advisees/{world.students[1].id}/interventions",
            headers=h,
            json={"kind": "call", "summary": "Not my advisee"},
        ).status_code
        == 404
    )


# ============================================================
# FEATURE 32: MACHINE-LEARNING MODELS
# ============================================================


ROLE_USERS = {
    "student": "student",
    "instructor": "instructor",
    "teaching_assistant": "ta",
    "coordinator": "coordinator",
    "department_head": "dept_head",
    "advisor": "advisor",
    "parent": "guardian",
    "registrar": "registrar",
    "admin": "admin",
    "support": "helpdesk",
}


def test_every_role_card_works_with_rule_fallback(client, world, db):  # type: ignore[no-untyped-def]
    make_assessment(db, world.s1, title="Due soon", due=utcnow() + timedelta(days=1), effort=8)
    for role, attr in ROLE_USERS.items():
        r = client.get(f"{API}/app/ml/{role}", headers=world.h(getattr(world, attr)))
        assert r.status_code == 200, (role, r.text)
        body = r.json()
        assert body["model"]["method"] == "rule_fallback" and body["predictions"]["summary"]
    student = client.get(f"{API}/app/ml/student", headers=world.h(world.student)).json()["predictions"]
    assert student["assignmentsAtRisk"][0]["title"] == "Due soon"
    assert client.get(f"{API}/app/ml/admin", headers=world.h(world.student)).status_code == 403
    assert client.get(f"{API}/app/ml/nobody", headers=world.h(world.admin)).status_code == 404


def test_training_activation_and_scoring(client, world, db):  # type: ignore[no-untyped-def]
    from app.controllers.controllers import train_model

    model = train_model(db, "deadline_miss", world.admin.id, rows=400, fast=True)
    assert model.status == "candidate" and model.metrics["gate_passed"] is True
    rows = {m["task"]: m for m in client.get(f"{API}/app/ml/models", headers=world.h(world.admin)).json()}
    assert (
        len(rows) == 10
        and rows["deadline_miss"]["latestStatus"] == "candidate"
        and rows["deadline_miss"]["status"] == "no active model"
    )
    from app.controllers.controllers import activate_models

    assert activate_models(db, ["deadline_miss", "grading"]) == {"deadline_miss": model.version}  # grading: none
    newer = train_model(db, "deadline_miss", world.admin.id, rows=400, fast=True)
    assert activate_models(db, ["deadline_miss"]) == {"deadline_miss": newer.version}
    db.refresh(model)
    assert model.status == "retired" and newer.status == "active"
    make_assessment(db, world.s1, due=utcnow() + timedelta(days=2))
    card = client.get(f"{API}/app/ml/student", headers=world.h(world.student)).json()
    assert card["model"]["method"] == "ml" and 0 <= card["predictions"]["assignmentsAtRisk"][0]["missRisk"] <= 1
    assert client.get(f"{API}/app/ml/models", headers=world.h(world.student)).status_code == 403


def test_chat_suggestions_differ_per_role_and_all_get_answers(client, world, db):  # type: ignore[no-untyped-def]
    make_assessment(db, world.s1, title="Lab report", due=utcnow() + timedelta(days=2))
    users = {**ROLE_USERS, "superadmin": "superadmin"}
    seen: dict[str, tuple[str, ...]] = {}
    for role, attr in users.items():
        h = hdr(world, getattr(world, attr))
        info = client.get(f"{API}/app/ml/{role}/chat", headers=h)
        assert info.status_code == 200, (role, info.text)
        suggestions = info.json()["suggestions"]
        assert 3 <= len(suggestions) <= 4, (role, suggestions)
        seen[role] = tuple(suggestions)
        for question in suggestions:
            answer = client.post(
                f"{API}/app/ml/{role}/chat", headers=h, json={"messages": [{"role": "user", "content": question}]}
            )
            assert answer.status_code == 200 and answer.json()["answer"].strip(), (role, question, answer.text)
    assert len(set(seen.values())) == len(seen), "two roles share the same suggestions"
    assert seen["student"][0] == "How risky is Lab report?"  # led by the student's own top item
    reply = client.post(
        f"{API}/app/ml/student/chat",
        headers=hdr(world, world.student),
        json={"messages": [{"role": "user", "content": "How risky is Lab report?"}]},
    ).json()["answer"]
    assert reply.startswith("Lab report (") and "top of the list" in reply


def test_retrain_queues_jobs(client, world, db):  # type: ignore[no-untyped-def]
    out = client.post(f"{API}/app/ml/retrain", headers=hdr(world, world.admin)).json()
    assert out["ok"] and len(out["jobs"]) == 10 and {j["status"] for j in out["jobs"]} == {"queued"}
    assert client.post(f"{API}/app/ml/retrain", headers=hdr(world, world.instructor)).status_code == 403


def test_model_chat_falls_back_to_rules_and_uses_engine(client, world, db):  # type: ignore[no-untyped-def]
    from app.controllers import providers

    make_assessment(db, world.s1, title="Essay", due=utcnow() + timedelta(days=1))
    h = hdr(world, world.student)
    info = client.get(f"{API}/app/ml/student/chat", headers=h).json()
    assert info["suggestions"] and info["engine"]["available"] is False
    answer = client.post(
        f"{API}/app/ml/student/chat",
        headers=h,
        json={"messages": [{"role": "user", "content": "Which should I start first?"}]},
    ).json()
    assert answer["source"] == "rules" and "Essay" in answer["answer"]
    providers.chat_engine_override = lambda system, history: "Start the Essay." if "Essay" in system else "?"
    try:
        answer = client.post(
            f"{API}/app/ml/student/chat", headers=h, json={"messages": [{"role": "user", "content": "What first?"}]}
        ).json()
    finally:
        providers.chat_engine_override = None
    assert answer["source"] == "open_source_model" and answer["answer"] == "Start the Essay."
    bad = client.post(
        f"{API}/app/ml/student/chat", headers=h, json={"messages": [{"role": "assistant", "content": "hi"}]}
    )
    assert bad.status_code == 422


# ============================================================
# BACKGROUND WORKER
# ============================================================


def test_worker_tick_runs_every_job_once_per_period(world, db):  # type: ignore[no-untyped-def]
    from app import worker
    from app.models.models import JobRun

    make_assessment(db, world.s1, due=utcnow() + timedelta(hours=10))
    first = worker.tick()
    assert first["deadline_reminders"]["skipped"] is False and first["deadline_reminders"]["result"] == 12
    assert first["continuous"]["deliveries"] >= 12
    second = worker.tick()
    assert second["deadline_reminders"]["skipped"] is True
    assert {r.job_name for r in db.scalars(select(JobRun))} >= {
        "deadline_reminders",
        "escalations",
        "retention_cleanup",
    }


def test_worker_trains_queued_models(client, world, db, monkeypatch):  # type: ignore[no-untyped-def]
    from app import worker
    from app.controllers import controllers
    from app.models.models import JobRun, ModelVersion

    client.post(f"{API}/app/ml/retrain", headers=hdr(world, world.admin))
    real = controllers.train_model
    monkeypatch.setattr(controllers, "train_model", lambda db, task, actor: real(db, task, actor, rows=300, fast=True))
    assert worker.train_queued_models() == 10
    assert {j.status for j in db.scalars(select(JobRun).where(JobRun.job_name == "train_model"))} == {"succeeded"}
    assert len(db.scalars(select(ModelVersion)).all()) == 10


# ============================================================
# END-TO-END: THE SPECIFIED USER JOURNEY
# ============================================================


def test_specified_user_journey(client, world, db):  # type: ignore[no-untyped-def]
    """Student signs in, instructor creates an assessment, student is notified, submits, the TA grades, the
    student sees the grade, requests an extension on the next one, the instructor approves, workload moves,
    and the advisor sees it. Every step goes through the public API."""
    from app.models.models import UserRole

    # The fixture's TA is narrowed to read-only; this journey's TA may grade.
    for grant in db.scalars(select(UserRole).where(UserRole.user_id == world.ta.id)):
        grant.granted_capabilities = None
    db.flush()
    login = client.post(f"{API}/auth/login", json={"email": world.student.email, "password": PASSWORD}, headers=ORIGIN)
    assert login.status_code == 200 and login.json()["status"] == "authenticated"
    student = {"Authorization": f"Bearer {login.json()['access_token']}", **ORIGIN}

    first = _create(client, world, title="Journey essay", dueAt=(utcnow() + timedelta(days=3)).isoformat())
    assert first.status_code == 201, first.text
    first_id = first.json()["id"]
    kinds = {n["kind"] for n in client.get(f"{API}/app/notifications", headers=student).json()}
    assert "assessment_published" in kinds, kinds

    sub = client.post(f"{API}/app/assignments/{first_id}/submit", headers=student, json={"note": "my essay"})
    assert sub.status_code == 201 and sub.json()["onTime"] is True
    graded = client.post(
        f"{API}/app/grading-queue/{sub.json()['id']}/grade",
        headers=hdr(world, world.ta),
        json={"marks": 42, "feedback": "Clear argument"},
    )
    assert graded.status_code == 200, graded.text
    card = client.get(f"{API}/app/assignments/{first_id}", headers=student).json()
    assert card["status"] == "graded" and card["feedback"] == "Clear argument"

    second = _create(
        client, world, title="Journey lab", dueAt=(utcnow() + timedelta(days=2)).isoformat(), estimatedHours=8
    )
    second_id = second.json()["id"]
    week_before = client.get(f"{API}/app/workload/week", headers=student).json()
    req = client.post(
        f"{API}/app/extensions",
        headers=student,
        json={
            "assignmentId": second_id,
            "requestedDeadline": (utcnow() + timedelta(days=5)).isoformat(),  # within the instructor's limit
            "reason": "Family emergency this week",
        },
    )
    assert req.status_code == 201, req.text
    review = client.post(
        f"{API}/app/extensions/{req.json()['id']}/review",
        headers=hdr(world, world.instructor),
        json={"decision": "approved", "comment": "Approved, take care"},
    )
    assert review.status_code == 200 and review.json()["status"] == "approved", review.text
    assert client.get(f"{API}/app/assignments/{second_id}", headers=student).json()["extendedDeadline"] is not None
    week_after = client.get(f"{API}/app/workload/week", headers=student).json()
    assert week_after != week_before  # the lab's 8 hours moved out of this week

    # The student lets their advisor see detail; the advisor then sees the work, including the moved deadline.
    prefs = client.get(f"{API}/me/preferences", headers=student).json()
    assert (
        client.put(f"{API}/me/preferences", headers=student, json={**prefs, "advisor_visibility": "detail"}).status_code
        == 200
    )
    advisees = client.get(f"{API}/app/advisees", headers=hdr(world, world.advisor)).json()
    assert [(r["name"], r["visibility"]) for r in advisees] == [(world.student.full_name, "detail")]
    tracking = client.get(
        f"{API}/app/advisees/{world.student.id}/time-tracking", headers=hdr(world, world.advisor)
    ).json()
    lab = next(r for r in tracking["rows"] if r["title"] == "Journey lab")
    assert lab["dueAt"] > (utcnow() + timedelta(days=4)).isoformat()[:10], lab  # the extended date
