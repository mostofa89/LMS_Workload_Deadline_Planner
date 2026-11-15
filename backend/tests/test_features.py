"""Feature workflows, one section per feature (FEATURE 04 onwards), exercised through the API."""

from __future__ import annotations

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
)
from app.utils import utcnow
from tests.conftest import API, make_assessment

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
    assert client.delete(f"{API}/sections/{world.s1.id}/enrollments/{world.other_student.id}", headers=h).status_code == 204


def test_csv_import_is_all_or_nothing(client, world, db):  # type: ignore[no-untyped-def]
    h = hdr(world, world.instructor)
    csv = f"email\n{world.other_student.email}\nnot-an-email\n".encode()
    r = client.post(f"{API}/sections/{world.s1.id}/enrollments/import", headers=h, files={"file": ("r.csv", csv, "text/csv")})
    report = r.json()
    assert report["applied"] is False and report["errors"][0]["row"] == 3
    good = f"email\n{world.other_student.email}\n{world.students[1].email}\n".encode()
    report = client.post(f"{API}/sections/{world.s1.id}/enrollments/import", headers=h,
                         files={"file": ("r.csv", good, "text/csv")}).json()
    assert report == {"applied": True, "total_rows": 2, "enrolled": 1, "already_enrolled": 1, "errors": []}
    assert db.scalar(select(Enrollment).where(Enrollment.student_id == world.other_student.id,
                                              Enrollment.section_id == world.s1.id)).source == "csv"


def test_staff_assignment_rules(client, world):  # type: ignore[no-untyped-def]
    h = hdr(world, world.instructor)
    instr = client.put(f"{API}/sections/{world.s1.id}/staff", headers=h,
                       json={"email": world.instructor2.email, "role_key": "instructor"})
    assert instr.status_code == 403  # only course managers assign instructors
    ta = client.put(f"{API}/sections/{world.s1.id}/staff", headers=h,
                    json={"email": world.advisor.email, "role_key": "teaching_assistant", "granted_capabilities": ["course.read"]})
    assert ta.status_code == 200 and ta.json()["granted_capabilities"] == ["course.read"]
    admin = hdr(world, world.admin)
    assert client.put(f"{API}/sections/{world.s1.id}/staff", headers=admin,
                      json={"email": world.instructor2.email, "role_key": "instructor"}).status_code == 200
    staff = client.get(f"{API}/sections/{world.s1.id}/staff", headers=admin).json()
    assert {s["full_name"] for s in staff} >= {"Ivan Instructor", "Iris Instructor", "Avi Advisor"}
    assert client.delete(f"{API}/sections/{world.s1.id}/staff/{world.advisor.id}?role_key=teaching_assistant",
                         headers=h).status_code == 204


def test_terms_holidays_and_archive(client, world):  # type: ignore[no-untyped-def]
    h = hdr(world, world.registrar)
    created = client.post(f"{API}/terms", headers=h, json={"code": "S27", "name": "Spring 2027",
                                                            "start_date": "2027-02-01", "end_date": "2027-06-01"})
    assert created.status_code == 201
    assert client.post(f"{API}/terms", headers=h, json={"code": "S27", "name": "x", "start_date": "2027-02-01",
                                                        "end_date": "2027-06-01"}).status_code == 409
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
    r = client.post(f"{API}/sections/{world.s1.id}/enrollments", headers=hdr(world, world.instructor),
                    json={"email": world.other_student.email})
    assert r.status_code == 409 and r.json()["error"]["code"] == "TERM_ARCHIVED"
    assert client.post(f"{API}/terms", headers=hdr(world, world.student), json={"code": "X", "name": "x",
                       "start_date": "2027-02-01", "end_date": "2027-06-01"}).status_code == 403


def test_course_management_by_admin(client, world):  # type: ignore[no-untyped-def]
    h = hdr(world, world.admin)
    course = client.post(f"{API}/courses", headers=h, json={"department_id": str(world.dept.id), "term_id": str(world.term.id),
                                                              "code": "CSE999", "title": "Capstone"})
    assert course.status_code == 201
    section = client.post(f"{API}/courses/{course.json()['id']}/sections", headers=h, json={"code": "02", "cohort_id": None,
                          "schedule": [{"weekday": 1, "start": "10:00", "end": "11:30", "room": "R1"}]})
    assert section.status_code == 201 and section.json()["course_code"] == "CSE999"
    listed = client.get(f"{API}/courses", headers=h).json()
    assert any(c["code"] == "CSE999" and len(c["sections"]) == 1 for c in listed)
    assert client.post(f"{API}/courses", headers=hdr(world, world.instructor), json={
        "department_id": str(world.dept.id), "term_id": str(world.term.id), "code": "X", "title": "X"}).status_code == 403
    assert client.get(f"{API}/departments", headers=h).status_code == 200
    assert client.get(f"{API}/cohorts", headers=h).json()[0]["code"] == "2024"


def test_semester(client, world):  # type: ignore[no-untyped-def]
    out = client.get(f"{API}/app/semester", headers=world.h(world.student)).json()
    assert out["current"] == "Current Term" and out["weeksElapsed"] >= 1


# ============================================================
# FEATURE 05: ASSESSMENT AND DEADLINE CREATION
# ============================================================


def _create(client, world, **over):  # type: ignore[no-untyped-def]
    body = {"courseId": str(world.s1.id), "title": "Lab 1", "type": "assignment",
            "dueAt": (utcnow() + timedelta(days=10)).isoformat(), "estimatedHours": 4, "maxMarks": 50,
            "weightage": 10, "latePolicy": "per_day_10", "publish": True, **over}
    return client.post(f"{API}/app/assessments", headers=hdr(world, world.instructor), json=body)


def test_create_and_publish_notifies_students(client, world, db):  # type: ignore[no-untyped-def]
    r = _create(client, world)
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "published" and r.json()["latePolicy"].startswith("−10% per day")
    assert db.scalar(select(Notification).where(Notification.user_id == world.student.id,
                                                Notification.kind == "assessment_published")) is not None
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
    first = client.patch(f"{API}/assessments/{a.id}", headers=h, json={"expected_version": a.version, "due_at": new_due})
    assert first.status_code == 409 and first.json()["error"]["code"] == "RESCHEDULE_CONFIRMATION_REQUIRED"
    ok = client.patch(f"{API}/assessments/{a.id}", headers=h,
                      json={"expected_version": a.version, "due_at": new_due, "confirm_reschedule": True})
    assert ok.status_code == 200 and ok.json()["version"] == 2
    stale = client.patch(f"{API}/assessments/{a.id}", headers=h, json={"expected_version": 1, "title": "x"})
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "VERSION_CONFLICT"
    assert db.scalar(select(Notification).where(Notification.kind == "assessment_rescheduled")) is not None


def test_ta_without_capability_cannot_create(client, world):  # type: ignore[no-untyped-def]
    body = {"courseId": str(world.s1.id), "title": "X", "dueAt": (utcnow() + timedelta(days=3)).isoformat()}
    assert client.post(f"{API}/app/assessments", headers=hdr(world, world.ta), json=body).status_code == 403


def test_cancel_hides_from_students(client, world, db):  # type: ignore[no-untyped-def]
    a = make_assessment(db, world.s1, title="Gone")
    r = client.post(f"{API}/assessments/{a.id}/cancel", headers=hdr(world, world.instructor), json={"reason": "Moved to next term"})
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


# ============================================================
# FEATURE 07: DEADLINE EXTENSION WORKFLOW
# ============================================================


def _request(client, world, a, days=2):  # type: ignore[no-untyped-def]
    return client.post(f"{API}/app/extensions", headers=hdr(world, world.student), json={
        "assignmentId": str(a.id), "requestedDeadline": (a.due_at + timedelta(days=days)).isoformat(),
        "reason": "Medical appointment"})


def test_extension_approval_moves_due_date(client, world, db):  # type: ignore[no-untyped-def]
    a = make_assessment(db, world.s1, title="Ext me")
    req = _request(client, world, a)
    assert req.status_code == 201 and req.json()["status"] == "pending"
    rid = req.json()["id"]
    assert _request(client, world, a).json()["error"]["code"] == "EXTENSION_ALREADY_OPEN"
    short = client.post(f"{API}/app/extensions/{rid}/review", headers=hdr(world, world.instructor),
                        json={"decision": "approved", "comment": "ok"})
    assert short.status_code == 422  # comment too short
    ok = client.post(f"{API}/app/extensions/{rid}/review", headers=hdr(world, world.instructor),
                     json={"decision": "approved", "comment": "Approved, get well soon"})
    assert ok.json()["status"] == "approved" and ok.json()["reviewedBy"] == "Ivan Instructor"
    override = db.scalar(select(DueDateOverride).where(DueDateOverride.assessment_id == a.id))
    assert override is not None and override.student_id == world.student.id
    card = client.get(f"{API}/app/assignments/{a.id}", headers=world.h(world.student)).json()
    assert card["extendedDeadline"] is not None
    again = client.post(f"{API}/app/extensions/{rid}/review", headers=hdr(world, world.instructor),
                        json={"decision": "rejected", "comment": "Changed my mind"})
    assert again.status_code == 409


def test_long_extension_needs_coordinator(client, world, db):  # type: ignore[no-untyped-def]
    a = make_assessment(db, world.s1, title="Long")
    rid = _request(client, world, a, days=14).json()["id"]
    step = client.post(f"{API}/app/extensions/{rid}/review", headers=hdr(world, world.instructor),
                       json={"decision": "approved", "comment": "Fine by me"}).json()
    assert step["stage"] == "pending_coordinator"
    final = client.post(f"{API}/app/extensions/{rid}/review", headers=hdr(world, world.coordinator),
                        json={"decision": "approved", "comment": "Coordinator approves"})
    assert final.json()["status"] == "approved"


def test_counter_offer_and_withdraw(client, world, db):  # type: ignore[no-untyped-def]
    a = make_assessment(db, world.s1)
    rid = _request(client, world, a).json()["id"]
    counter = client.post(f"{API}/app/extensions/{rid}/review", headers=hdr(world, world.instructor), json={
        "decision": "counter_offered", "comment": "One day only", "approvedDeadline": (a.due_at + timedelta(days=1)).isoformat()})
    assert counter.json()["status"] == "counter_offered"
    assert client.post(f"{API}/app/extensions/{rid}/withdraw", headers=hdr(world, world.student)).json()["status"] == "withdrawn"
    assert client.post(f"{API}/app/extensions/{rid}/withdraw", headers=hdr(world, world.student)).status_code == 409


def test_other_instructor_cannot_review(client, world, db):  # type: ignore[no-untyped-def]
    a = make_assessment(db, world.s1)
    rid = _request(client, world, a).json()["id"]
    r = client.post(f"{API}/app/extensions/{rid}/review", headers=hdr(world, world.instructor2),
                    json={"decision": "approved", "comment": "Not my course"})
    assert r.status_code == 403
    assert all(x["id"] != rid for x in client.get(f"{API}/app/extensions", headers=world.h(world.instructor2)).json())


def test_advisor_review_notifies_instructor(client, world, db):  # type: ignore[no-untyped-def]
    a = make_assessment(db, world.s1)
    rid = _request(client, world, a).json()["id"]
    listed = client.get(f"{API}/app/advisees/extensions", headers=world.h(world.advisor)).json()
    assert [x["id"] for x in listed] == [rid]
    r = client.post(f"{API}/app/extensions/{rid}/advise", headers=hdr(world, world.advisor),
                    json={"recommendation": "support", "comment": "Student has a documented condition"})
    assert r.status_code == 200 and r.json()["comments"][-1]["role"] == "advisor"
    assert db.scalar(select(Notification).where(Notification.user_id == world.instructor.id,
                                                Notification.kind == "extension_reviewed")) is not None
    stranger = client.post(f"{API}/app/extensions/{rid}/advise", headers=hdr(world, world.helpdesk),
                           json={"recommendation": "info", "comment": "Not disputed yet"})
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
    over = client.post(f"{API}/app/grading-queue/{sub.json()['id']}/grade", headers=hdr(world, world.instructor),
                       json={"marks": 1000, "feedback": ""})
    assert over.status_code == 422
    graded = client.post(f"{API}/app/grading-queue/{sub.json()['id']}/grade", headers=hdr(world, world.instructor),
                         json={"marks": 80, "feedback": "Good"}).json()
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
    graded = client.post(f"{API}/app/grading-queue/{sub['id']}/grade", headers=hdr(world, world.instructor),
                         json={"marks": 100, "feedback": ""}).json()
    assert graded["adjustedMarks"] == 80
    assert client.get(f"{API}/app/assessments/{a.id}/late-submissions", headers=world.h(world.instructor)).json()[0]["penaltyPercent"] == 20
    assert client.post(f"{API}/submissions/{sub['id']}/waive", headers=hdr(world, world.ta), json={"reason": "TA tries"}).status_code == 403
    assert client.post(f"{API}/submissions/{sub['id']}/waive", headers=hdr(world, world.instructor),
                       json={"reason": "Documented illness"}).json() == {"id": sub["id"], "waived": True}
    db.refresh(row)
    assert row.grade.adjusted_score == 100


def test_no_late_policy_refuses_and_policy_is_editable(client, world, db):  # type: ignore[no-untyped-def]
    a = make_assessment(db, world.s1, due=utcnow() - timedelta(hours=1))
    r = client.put(f"{API}/assessments/{a.id}/late-policy", headers=hdr(world, world.coordinator),
                   json={"mode": "no_late", "grace_minutes": 0})
    assert r.status_code == 200 and r.json()["late_policy"]["mode"] == "no_late"
    refused = client.post(f"{API}/app/assignments/{a.id}/submit", headers=hdr(world, world.student), json={"note": ""})
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "LATE_NOT_ACCEPTED"


def test_file_upload_and_download_permissions(client, world, db):  # type: ignore[no-untyped-def]
    h = hdr(world, world.student)
    up = client.post(f"{API}/files", headers=h, data={"purpose": "submission"},
                     files={"file": ("work.pdf", b"%PDF-1.4 hello", "application/pdf")})
    assert up.status_code == 201
    fid = up.json()["id"]
    bad = client.post(f"{API}/files", headers=h, data={"purpose": "submission"},
                      files={"file": ("evil.pdf", b"MZ not a pdf", "application/pdf")})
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
    rows = client.post(f"{API}/assessments/{project.id}/milestones", headers=h, json=body("Design", 3, [proposal])).json()
    design = next(r for r in rows if r["title"] == "Design")
    assert design["warnings"] == ["Due before its dependency 'Proposal'."]
    loop = client.put(f"{API}/milestones/{proposal}", headers=h, json=body("Proposal", 5, [design["id"]]))
    assert loop.status_code == 422 and loop.json()["error"]["code"] == "DEPENDENCY_CYCLE"
    late = client.post(f"{API}/assessments/{project.id}/milestones", headers=h, json=body("After", 40))
    assert late.status_code == 422
    assert len(client.get(f"{API}/assessments/{project.id}/milestones", headers=world.h(world.student)).json()) == 2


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
    moved = client.patch(f"{API}/app/study-blocks/{first['id']}", headers=h,
                         json={"date": first["date"], "startTime": "06:00", "endTime": "07:00"})
    assert moved.status_code == 200 and moved.json()["startTime"] == "06:00"
    if len(blocks) > 1:
        second = blocks[1]
        clash = client.patch(f"{API}/app/study-blocks/{second['id']}", headers=h,
                             json={"date": first["date"], "startTime": "06:30", "endTime": "07:30"})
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
    swap = DeadlineChangeRequest(assessment_id=a.id, requested_by=world.instructor.id,
                                 proposed_due_at=a.due_at + timedelta(days=3), reason="Clashes with CSE422 exam")
    db.add(swap)
    db.flush()
    listed = client.get(f"{API}/app/deadline-swaps", headers=world.h(world.coordinator)).json()
    assert listed[0]["status"] == "pending"
    decided = client.post(f"{API}/app/deadline-swaps/{swap.id}/review", headers=hdr(world, world.coordinator),
                          json={"decision": "approved", "comment": "Moved to avoid the clash"}).json()
    assert decided["status"] == "approved"
    db.refresh(a)
    assert a.due_at == swap.proposed_due_at and a.version == 2
    again = client.post(f"{API}/app/deadline-swaps/{swap.id}/review", headers=hdr(world, world.coordinator),
                        json={"decision": "rejected", "comment": "Too late now"})
    assert again.status_code == 409


# ============================================================
# FEATURE 16: TIME TRACKING PER TASK
# ============================================================


def test_timer_sessions_and_advisor_view(client, world, db):  # type: ignore[no-untyped-def]
    from app.models.models import UserPreferences

    a = make_assessment(db, world.s1, effort=5, title="Timed")
    h = hdr(world, world.student)
    assert client.post(f"{API}/app/timer-sessions", headers=h, json={"taskId": str(a.id), "minutes": 25,
                                                                       "mode": "break"}).json() == {"stored": False}
    saved = client.post(f"{API}/app/timer-sessions", headers=h, json={"taskId": str(a.id), "minutes": 50, "mode": "focus"})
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
