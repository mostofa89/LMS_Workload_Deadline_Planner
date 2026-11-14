"""SCREEN-TEST-*: server behaviour behind the screens added for F4, F8, F10, F18 and the Course
management page (scoping, add-by-email, student estimates with history, alert names, waiver flag)."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from app.models.models import AuditEvent, EscalationAlert, StudentEstimate, Submission
from app.utils import utcnow
from tests.factories import make_assessment

API = "/api/v1"


# SCREEN-TEST-001 course list is scoped: admins see every course, instructors only their sections, students nothing
def test_course_list_scope(client, world, db):
    admin = client.get(f"{API}/courses", headers=world.h(world.admin)).json()
    assert {c["code"] for c in admin} >= {"CSE470", "CSE422", "EEE101"}
    mine = client.get(f"{API}/courses", headers=world.h(world.instructor)).json()
    assert [c["code"] for c in mine] == ["CSE470"]
    assert [s["id"] for s in mine[0]["sections"]] == [str(world.s1.id)]
    assert client.get(f"{API}/courses", headers=world.h(world.student)).json() == []
    assert client.get(f"{API}/courses", headers=world.h(world.foreign)).json() == []  # other institution


# SCREEN-TEST-002 enrol and assign staff by email; unknown or foreign emails are refused; scope still applies
def test_enrol_and_staff_by_email(client, world, db):
    hi = world.h(world.instructor)
    r = client.post(
        f"{API}/sections/{world.s1.id}/enrollments", headers=hi, json={"email": world.other_student.email.upper()}
    )
    assert r.status_code == 201, r.text
    roster = client.get(f"{API}/sections/{world.s1.id}/roster", headers=hi).json()
    assert world.other_student.email in {x["email"] for x in roster}
    assert (
        client.post(
            f"{API}/sections/{world.s1.id}/enrollments", headers=hi, json={"email": "nobody@tu.edu"}
        ).status_code
        == 404
    )
    foreign = client.post(f"{API}/sections/{world.s1.id}/enrollments", headers=hi, json={"email": world.foreign.email})
    assert foreign.status_code == 404  # accounts in another institution can't be found
    # Exactly one of id/email.
    assert client.post(f"{API}/sections/{world.s1.id}/enrollments", headers=hi, json={}).status_code == 422
    # An instructor can't manage another instructor's section.
    assert (
        client.post(
            f"{API}/sections/{world.s2.id}/enrollments", headers=hi, json={"email": world.other_student.email}
        ).status_code
        == 403
    )
    assert (
        client.delete(f"{API}/sections/{world.s1.id}/enrollments/{world.other_student.id}", headers=hi).status_code
        == 204
    )
    # Staff by email: an admin assigns an instructor; a TA grant can be narrowed.
    ha = world.h(world.admin)
    r = client.put(
        f"{API}/sections/{world.s2.id}/staff",
        headers=ha,
        json={"email": world.instructor2.email, "role_key": "instructor"},
    )
    assert r.status_code == 200 and r.json()["role_key"] == "instructor"
    r = client.put(
        f"{API}/sections/{world.s1.id}/staff",
        headers=hi,
        json={"email": world.ta.email, "role_key": "teaching_assistant", "granted_capabilities": ["course.read"]},
    )
    assert r.status_code == 200 and r.json()["granted_capabilities"] == ["course.read"]


# SCREEN-TEST-003 students estimate and revise; history kept; advisory only; staff see suppressed aggregates
def test_student_estimates(client, world, db):
    a = make_assessment(db, world.s1, due=utcnow() + timedelta(days=5), effort=6)
    hs = world.h(world.student)
    r = client.get(f"{API}/assessments/{a.id}/my-estimate", headers=hs)
    assert r.status_code == 200 and r.json()["current"] is None and r.json()["instructor_hours"] == 6
    r = client.put(f"{API}/assessments/{a.id}/my-estimate", headers=hs, json={"hours": 8, "note": "big report"})
    assert r.status_code == 200 and r.json()["current"]["hours"] == 8
    client.put(
        f"{API}/assessments/{a.id}/my-estimate", headers=hs, json={"hours": 8, "note": "big report"}
    )  # unchanged
    r = client.put(f"{API}/assessments/{a.id}/my-estimate", headers=hs, json={"hours": 11})
    body = r.json()
    assert [h["hours"] for h in body["history"]] == [11, 8]  # newest first, no duplicate row
    assert db.get(type(a), a.id).estimated_effort_hours == 6  # instructor estimate untouched
    assert client.put(f"{API}/assessments/{a.id}/my-estimate", headers=hs, json={"hours": 0}).status_code == 422
    # Not enrolled -> the assessment isn't visible at all.
    assert client.get(f"{API}/assessments/{a.id}/my-estimate", headers=world.h(world.other_student)).status_code == 404
    # Staff: aggregate only, hidden below the minimum group size (10).
    hi = world.h(world.instructor)
    s = client.get(f"{API}/assessments/{a.id}/estimates/summary", headers=hi).json()
    assert s["students"] == 1 and s["suppressed"] and s.get("median_hours") is None
    for st in world.students[1:10]:
        client.put(f"{API}/assessments/{a.id}/my-estimate", headers=world.h(st), json={"hours": 4})
    s = client.get(f"{API}/assessments/{a.id}/estimates/summary", headers=hi).json()
    assert s["students"] == 10 and not s["suppressed"] and s["median_hours"] == 4
    assert "student" not in str(s).lower().replace("students", "")  # no names or ids
    assert client.get(f"{API}/assessments/{a.id}/estimates/summary", headers=hs).status_code == 403
    assert client.get(f"{API}/assessments/{a.id}/my-estimate", headers=hi).status_code == 403
    assert db.scalar(select(StudentEstimate).where(StudentEstimate.student_id == world.student.id)) is not None


# SCREEN-TEST-004 alerts carry the student's name; acknowledging is audited; others can't see or acknowledge
def test_alert_names_and_acknowledge(client, world, db):
    alert = EscalationAlert(
        student_id=world.student.id,
        rule_key="repeated_missed",
        level="high",
        reasons=[{"code": "REPEATED_MISSED", "text": "3 missed assessments in the last 14 days."}],
        recipient_ids=[str(world.advisor.id)],
        run_key="screen-test-alert",
    )
    db.add(alert)
    db.flush()
    rows = client.get(f"{API}/alerts", headers=world.h(world.advisor)).json()
    assert rows[0]["student_name"] == world.student.full_name and rows[0]["reasons"][0]["text"].startswith("3 missed")
    assert client.get(f"{API}/alerts", headers=world.h(world.instructor)).json() == []
    assert client.post(f"{API}/alerts/{alert.id}/acknowledge", headers=world.h(world.instructor)).status_code == 404
    r = client.post(f"{API}/alerts/{alert.id}/acknowledge", headers=world.h(world.advisor))
    assert r.status_code == 200 and r.json()["status"] == "acknowledged" and r.json()["student_name"]
    assert db.scalar(select(AuditEvent).where(AuditEvent.action == "academic.alert_acknowledged"))


# SCREEN-TEST-005 the grading queue shows whether a late penalty was waived
def test_grading_queue_shows_waiver(client, world, db):
    a = make_assessment(db, world.s1, due=utcnow() - timedelta(days=2))
    sub = Submission(
        assessment_id=a.id,
        student_id=world.student.id,
        submitted_at=utcnow() - timedelta(days=1),
        effective_due_at=a.due_at,
        is_late=True,
        late_days=1,
        penalty_percent=10,
    )
    db.add(sub)
    db.flush()
    hi = world.h(world.instructor)
    row = next(x for x in client.get(f"{API}/app/grading-queue", headers=hi).json() if x["submissionId"] == str(sub.id))
    assert row["waived"] is False and row["penalty"] == 10
    assert (
        client.post(f"{API}/submissions/{sub.id}/waive", headers=hi, json={"reason": "Documented illness"}).status_code
        == 200
    )
    row = next(x for x in client.get(f"{API}/app/grading-queue", headers=hi).json() if x["submissionId"] == str(sub.id))
    assert row["waived"] is True and row["penalty"] == 0 and row["waiverReason"] == "Documented illness"


# SCREEN-TEST-006 the Course management page is offered to staff who can manage enrolment, not to students
def test_course_management_permission_and_nav(client, world):
    for user, expected in (
        (world.admin, True),
        (world.instructor, True),
        (world.student, False),
        (world.dept_head, False),
    ):
        body = client.get(f"{API}/app/me", headers=world.h(user)).json()
        hrefs = [i["href"] for g in body["nav"] for i in g["items"]]
        assert body["permissions"]["courses.manage"] is expected
        assert ("/course-management" in hrefs) is expected


# SCREEN-TEST-007 project boards list for members and managers (regression: SELECT DISTINCT over JSON failed)
def test_board_list_with_boards_present(client, world, db):
    from app.models.models import Board, BoardMember

    b = Board(section_id=world.s1.id, name="Team Orion", created_by=world.student.id)
    db.add(b)
    db.flush()
    db.add(BoardMember(board_id=b.id, user_id=world.student.id))
    db.flush()
    mine = client.get(f"{API}/boards", headers=world.h(world.student))
    assert mine.status_code == 200, mine.text
    assert [x["id"] for x in mine.json()] == [str(b.id)]
    staff = client.get(f"{API}/boards", headers=world.h(world.instructor))
    assert staff.status_code == 200 and str(b.id) in {x["id"] for x in staff.json()}
    assert client.get(f"{API}/boards", headers=world.h(world.students[5])).json() == []  # not a member


# SCREEN-TEST-008 super administrators differ from system administrators: own console, admin access control
def test_super_admin_console_and_admin_access(client, world, db):
    hs, ha = world.h(world.superadmin), world.h(world.admin)
    me_s = client.get(f"{API}/app/me", headers=hs).json()
    me_a = client.get(f"{API}/app/me", headers=ha).json()
    assert me_s["permissions"]["admins.manage"] and not me_a["permissions"]["admins.manage"]
    assert "/super-admin" in [i["href"] for g in me_s["nav"] for i in g["items"]]
    assert "/super-admin" not in [i["href"] for g in me_a["nav"] for i in g["items"]]
    assert client.get(f"{API}/app/super-admin", headers=ha).status_code == 403
    ov = client.get(f"{API}/app/super-admin", headers=hs).json()
    assert ov["kpis"]["superadmins"] == 1 and ov["kpis"]["admins"] >= 1
    assert any(a["isYou"] and a["role"] == "superadmin" for a in ov["administrators"])
    # Grant admin by email; a system admin can't.
    r = client.post(f"{API}/app/administrators", headers=hs, json={"email": world.registrar.email, "role": "admin"})
    assert r.status_code == 201 and any(a["email"] == world.registrar.email for a in r.json()["administrators"])
    assert (
        client.post(
            f"{API}/app/administrators", headers=ha, json={"email": world.helpdesk.email, "role": "admin"}
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"{API}/app/administrators", headers=hs, json={"email": world.foreign.email, "role": "admin"}
        ).status_code
        == 404
    )
    # A system admin can't remove administrator access through the generic roles API either.
    from app.models.models import Role, UserRole

    g = db.scalar(
        select(UserRole)
        .join(Role, Role.id == UserRole.role_id)
        .where(UserRole.user_id == world.registrar.id, Role.key == "admin")
    )
    r = client.delete(f"{API}/users/{world.registrar.id}/roles/{g.id}", headers=ha)
    assert r.status_code == 403, r.text
    # The super admin can, and can't remove the last super administrator (themselves included).
    r = client.delete(f"{API}/app/administrators/{world.registrar.id}?role=admin", headers=hs)
    assert r.status_code == 200 and not any(a["email"] == world.registrar.email for a in r.json()["administrators"])
    assert client.delete(f"{API}/app/administrators/{world.superadmin.id}?role=superadmin", headers=hs).status_code in (
        403,
        409,
    )
    assert db.scalar(select(AuditEvent).where(AuditEvent.action == "access.role_revoked"))
