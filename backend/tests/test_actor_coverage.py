"""ACTOR-TEST-*: every actor listed for a feature in the agreed feature table can do its part.

Covers the actor gaps closed on 2026-11-07:
F6 guardian calendar, F7 advisor/help-desk extension review, F8 coordinator late policy + waiver,
F16 advisor time logs, F17 registrar/help-desk reminders, F18 TA/guardian escalations,
F19 TA board, F20 TA/admin announcements, F21 TA analytics, F23 advisor/guardian progress report.
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from app.controllers import data_types, permissions
from app.controllers.domains import notifications, reports
from app.models.models import (
    AuditEvent,
    EscalationAlert,
    ExamSession,
    ExtensionRequest,
    Notification,
    Submission,
    SupportTicket,
    TimeEntry,
    UserPreferences,
)
from app.utils import utcnow
from tests.factories import make_assessment, make_user

API = "/api/v1"


def _full_ta(db, world):
    """A TA whose grant is not narrowed (the role's full capability set)."""
    return make_user(db, world.inst, "Theo Fullta", [("teaching_assistant", "section", world.s1.id)], world.roles)


def _detail_visibility(db, student) -> None:
    pref = db.get(UserPreferences, student.id)
    pref.advisor_visibility = "detail"
    db.flush()


def _extension(db, world, a, *, disputed: bool = False, status: str = "requested") -> ExtensionRequest:
    r = ExtensionRequest(
        assessment_id=a.id,
        student_id=world.student.id,
        reason="I was ill for three days with a doctor's note.",
        original_due_at=a.due_at,
        requested_due_at=a.due_at + timedelta(days=3),
        status=status,
        disputed=disputed,
    )
    db.add(r)
    db.flush()
    return r


# ACTOR-TEST-001 (F6) a guardian's calendar shows the linked student's deadlines only when shared
def test_guardian_calendar(client, world, db):
    a = make_assessment(db, world.s1, title="Design doc")
    hg = world.h(world.guardian)
    me = client.get(f"{API}/app/me", headers=hg).json()
    assert me["permissions"]["calendar.access"] is True
    assert client.get(f"{API}/app/calendar-events", headers=hg).json() == []  # no link yet
    link = world.link(fields=["workload_level"])
    assert client.get(f"{API}/app/calendar-events", headers=hg).json() == []  # deadlines not shared
    link.permitted_fields = ["deadlines"]
    db.flush()
    events = client.get(f"{API}/app/calendar-events", headers=hg).json()
    assert any(a.title in e["title"] for e in events)
    assert all(e["courseCode"] in ("CSE470", "CSE422") for e in events)


# ACTOR-TEST-002 (F7) an advisor records a review on an advisee's request; deciding is still refused
def test_advisor_reviews_extension(client, world, db):
    a = make_assessment(db, world.s1)
    r = _extension(db, world, a)
    ha = world.h(world.advisor)
    res = client.post(
        f"{API}/app/extensions/{r.id}/advise", headers=ha, json={"recommendation": "support", "comment": "Confirmed."}
    )
    assert res.status_code == 200, res.text
    db.refresh(r)
    assert any(e.action == "reviewed" and e.actor_role == "advisor" for e in r.events)
    assert db.scalar(select(AuditEvent).where(AuditEvent.action == "academic.extension_reviewed"))
    assert db.scalar(
        select(Notification).where(
            Notification.user_id == world.instructor.id, Notification.kind == "extension_reviewed"
        )
    )
    # The advisor still can't approve.
    dec = client.post(
        f"{API}/extensions/{r.id}/decision", headers=ha, json={"action": "approve", "comment": "Looks fine to me."}
    )
    assert dec.status_code in (403, 404)
    # Not an advisee -> not found; too-short comment -> 422.
    other = ExtensionRequest(
        assessment_id=a.id,
        student_id=world.students[1].id,
        reason="Family emergency this week.",
        original_due_at=a.due_at,
        requested_due_at=a.due_at + timedelta(days=2),
    )
    db.add(other)
    db.flush()
    body = {"recommendation": "info", "comment": "Some context."}
    assert client.post(f"{API}/app/extensions/{other.id}/advise", headers=ha, json=body).status_code == 404
    short = {"recommendation": "info", "comment": "x"}
    assert client.post(f"{API}/app/extensions/{r.id}/advise", headers=ha, json=short).status_code == 422


# ACTOR-TEST-003 (F7) the help desk reviews disputed requests only
def test_helpdesk_reviews_disputes(client, world, db):
    a = make_assessment(db, world.s1)
    plain = _extension(db, world, a)
    disputed = _extension(db, world, a, disputed=True, status="rejected")
    hh = world.h(world.helpdesk)
    listed = client.get(f"{API}/app/support/disputes", headers=hh).json()
    assert [x["id"] for x in listed] == [str(disputed.id)]
    body = {"recommendation": "info", "comment": "Student called the desk about this."}
    assert client.post(f"{API}/app/extensions/{disputed.id}/advise", headers=hh, json=body).status_code == 200
    assert client.post(f"{API}/app/extensions/{plain.id}/advise", headers=hh, json=body).status_code == 404
    # A student can't use the review endpoint at all.
    hs = world.h(world.student)
    assert client.post(f"{API}/app/extensions/{disputed.id}/advise", headers=hs, json=body).status_code == 404


# ACTOR-TEST-004 (F8) a coordinator sets the late policy and waives a penalty; a student can't
def test_coordinator_late_policy_and_waiver(client, world, db):
    a = make_assessment(db, world.s1, due=utcnow() - timedelta(days=2))
    hc = world.h(world.coordinator)
    policy = {"mode": "per_day", "grace_minutes": 30, "percent_per_day": 5, "max_deduction_percent": 40}
    res = client.put(f"{API}/assessments/{a.id}/late-policy", headers=hc, json=policy)
    assert res.status_code == 200, res.text
    db.refresh(a)
    assert a.late_policy is not None and a.late_policy.grace_minutes == 30
    assert db.scalar(select(AuditEvent).where(AuditEvent.action == "academic.late_policy_changed"))
    hs = world.h(world.student)
    assert client.put(f"{API}/assessments/{a.id}/late-policy", headers=hs, json=policy).status_code in (403, 404)
    # The instructor (assessment editor) may also set it.
    hi = world.h(world.instructor)
    assert client.put(f"{API}/assessments/{a.id}/late-policy", headers=hi, json=policy).status_code == 200
    # Waiver by the coordinator.
    sub = Submission(
        assessment_id=a.id,
        student_id=world.student.id,
        submitted_at=utcnow(),
        effective_due_at=a.due_at,
        is_late=True,
        penalty_percent=10,
    )
    db.add(sub)
    db.flush()
    late = client.get(f"{API}/app/assessments/{a.id}/late-submissions", headers=hc).json()
    assert [x["submissionId"] for x in late] == [str(sub.id)]
    w = client.post(f"{API}/submissions/{sub.id}/waive", headers=hc, json={"reason": "Medical certificate"})
    assert w.status_code == 200, w.text
    db.refresh(sub)
    assert sub.waived is True


# ACTOR-TEST-005 (F16) an advisor compares logged time with estimates only with "detail" consent
def test_advisor_time_tracking(client, world, db):
    a = make_assessment(db, world.s1, effort=6)
    db.add(
        TimeEntry(
            student_id=world.student.id,
            assessment_id=a.id,
            state="stopped",
            started_at=utcnow() - timedelta(days=1),
            accumulated_seconds=2 * 3600,
        )
    )
    db.flush()
    ha = world.h(world.advisor)
    url = f"{API}/app/advisees/{world.student.id}/time-tracking"
    assert client.get(url, headers=ha).status_code == 404  # aggregate visibility by default
    _detail_visibility(db, world.student)
    body = client.get(url, headers=ha).json()
    row = next(r for r in body["rows"] if r["assessmentId"] == str(a.id))
    assert row["loggedHours"] == 2 and row["estimatedHours"] == 6
    assert db.scalar(select(AuditEvent).where(AuditEvent.action == "read.advisee_time_logs"))
    # Not an advisee -> 404; other roles -> 403.
    assert client.get(f"{API}/app/advisees/{world.students[1].id}/time-tracking", headers=ha).status_code == 404
    assert client.get(url, headers=world.h(world.instructor)).status_code == 403


# ACTOR-TEST-006 (F17) registrars get exam-sitting reminders; the help desk gets ticket-target reminders
def test_staff_reminders(db, world):
    now = utcnow()
    world.term.timetable_published_at = now - timedelta(days=1)
    exam = make_assessment(db, world.s1, kind="exam", due=now + timedelta(hours=10))
    db.add(ExamSession(assessment_id=exam.id, term_id=world.term.id, starts_at=now + timedelta(hours=10), room="UB-1"))
    t = SupportTicket(
        institution_id=world.inst.id,
        requester_id=world.student.id,
        subject="Cannot upload my file",
        priority="urgent",
        status="open",
    )
    db.add(t)
    db.flush()
    t.created_at = now - timedelta(hours=5)  # urgent target is 4 h -> overdue
    db.flush()
    sent = notifications.send_staff_reminders(db, now)
    assert sent >= 2
    kinds = {
        (n.user_id, n.data.get("exam_session_id") is not None, n.data.get("ticket_id") is not None)
        for n in db.scalars(select(Notification).where(Notification.kind == "staff_reminder"))
    }
    assert (world.registrar.id, True, False) in kinds
    assert (world.helpdesk.id, False, True) in kinds
    assert notifications.send_staff_reminders(db, now) == 0  # idempotent


# ACTOR-TEST-007 (F18) repeated missed deadlines escalate to the section TA and to a linked guardian
def test_escalation_reaches_ta_and_guardian(db, world):
    ta = _full_ta(db, world)
    world.link(fields=["deadlines", "submission_status"], notify=True)
    now = utcnow()
    for i in range(3):
        make_assessment(db, world.s1, due=now - timedelta(days=i + 1))
    notifications.run_escalations(db, now)
    alert = db.scalar(
        select(EscalationAlert).where(
            EscalationAlert.student_id == world.student.id, EscalationAlert.rule_key == "repeated_missed"
        )
    )
    assert alert is not None
    assert {str(ta.id), str(world.guardian.id), str(world.instructor.id)} <= set(alert.recipient_ids)


# ACTOR-TEST-008 (F19, F20, F21) TAs manage boards, post announcements and read analytics; admins announce
def test_ta_and_admin_permissions(client, world, db):
    ta = _full_ta(db, world)
    ht = world.h(ta)
    perms = client.get(f"{API}/app/me", headers=ht).json()["permissions"]
    assert perms["analytics.access"] is True
    board = client.post(
        f"{API}/boards",
        headers=ht,
        json={"section_id": str(world.s1.id), "name": "Team A", "member_ids": [str(world.student.id)]},
    )
    assert board.status_code == 201, board.text
    ann = client.post(
        f"{API}/app/announcements",
        headers=ht,
        json={"courseId": str(world.s1.id), "title": "Lab moved", "body": "Lab is in UB-2 today."},
    )
    assert ann.status_code in (200, 201), ann.text
    ha = world.h(world.admin)
    ann2 = client.post(
        f"{API}/app/announcements",
        headers=ha,
        json={"courseId": str(world.s1.id), "title": "Maintenance", "body": "Portal down at 2am."},
    )
    assert ann2.status_code in (200, 201), ann2.text
    assert client.get(f"{API}/app/analytics/submissions", headers=ht).status_code == 200


# ACTOR-TEST-009 (F23) advisors and guardians export one student's progress report; scope is enforced
def test_student_progress_report(client, world, db):
    make_assessment(db, world.s1, title="Report task")
    rng = {
        "date_from": str((utcnow() - timedelta(days=10)).date()),
        "date_to": str((utcnow() + timedelta(days=30)).date()),
    }
    ha = world.h(world.advisor)
    body = {"kind": "student_progress", "file_format": "xlsx", "student_id": str(world.student.id), **rng}
    assert client.post(f"{API}/reports", headers=ha, json=body).status_code == 403  # aggregate visibility
    _detail_visibility(db, world.student)
    assert [s["id"] for s in client.get(f"{API}/reports/students", headers=ha).json()] == [str(world.student.id)]
    res = client.post(f"{API}/reports", headers=ha, json=body)
    assert res.status_code == 202, res.text
    ex = reports.generate(db, __import__("uuid").UUID(res.json()["id"]))
    assert ex.status == "ready" and (ex.row_count or 0) >= 1
    # Guardian with a link that shares deadlines.
    hg = world.h(world.guardian)
    assert client.post(f"{API}/reports", headers=hg, json=body).status_code == 403  # no link yet
    world.link(fields=["deadlines"])
    res = client.post(f"{API}/reports", headers=hg, json=body)
    assert res.status_code == 202, res.text
    cols, rows, _ = reports.build_rows(
        db,
        permissions.load_principal(db, world.guardian, None),
        "student_progress",
        data_types.Filters(
            utcnow().date() - timedelta(days=10), utcnow().date() + timedelta(days=30), student_id=world.student.id
        ),
    )
    assert "Logged hours" not in cols and "Status" not in cols  # guardians never see study logs
    # Another student is refused; a student can't export at all.
    other = {**body, "student_id": str(world.students[1].id)}
    assert client.post(f"{API}/reports", headers=hg, json=other).status_code == 403
    assert client.post(f"{API}/reports", headers=world.h(world.student), json=body).status_code == 403
    # Schedules are not offered for this kind.
    sched = {"kind": "student_progress", "file_format": "pdf", "frequency": "weekly"}
    assert client.post(f"{API}/report-schedules", headers=world.h(world.instructor), json=sched).status_code == 422
