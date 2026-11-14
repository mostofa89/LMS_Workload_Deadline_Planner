"""Tests for the LMS full-stack specification additions.

IDs follow <AREA>-TEST-NNN and are listed in docs/traceability.md.
"""

from __future__ import annotations

from datetime import date, timedelta

import pyotp
import pytest
import time_machine
from sqlalchemy import func, select

from app.models.models import (
    EffortLog,
    EmailVerificationToken,
    Grade,
    InstructorAssignment,
    MLPrediction,
    ModelVersion,
    Notification,
    NotificationDelivery,
    StudentRiskScore,
    StudyBlock,
    StudyPlan,
    TAAssignment,
    WorkloadEstimate,
)
from app.utils import utcnow
from tests.factories import PASSWORD, ROLE_USERS, make_assessment, request_extension

API = "/api/v1"


def login(client, email, password=PASSWORD):
    return client.post(f"{API}/auth/login", json={"email": email, "password": password})


def tokens(db, address: str) -> set[str]:
    return {
        d.body.split("#token=")[1].split()[0]
        for d in db.scalars(select(NotificationDelivery).where(NotificationDelivery.to_address == address))
        if d.body and "#token=" in d.body
    }


def last_token(db, address: str, before: set[str] | None = None) -> str:
    new = tokens(db, address) - (before or set())
    assert len(new) == 1, new
    return new.pop()


# ------------------------------------------------------------- authentication


# AUTH-TEST-001 an unverified account cannot sign in; a wrong password reveals nothing more
def test_unverified_email_blocks_sign_in_without_leaking(client, world, db):
    world.student.email_verified_at = None
    db.flush()
    r = login(client, world.student.email)
    assert r.status_code == 403 and r.json()["error"]["code"] == "EMAIL_NOT_VERIFIED"
    r = login(client, world.student.email, "wrong-password-123")
    assert r.status_code == 401 and r.json()["error"]["code"] != "EMAIL_NOT_VERIFIED"


# AUTH-TEST-002 resend is non-enumerating; a new link invalidates the old; links are single use
def test_verification_resend_and_single_use(client, world, db):
    world.student.email_verified_at = None
    db.flush()
    r1 = client.post(f"{API}/auth/email-verification/resend", json={"email": world.student.email})
    r2 = client.post(f"{API}/auth/email-verification/resend", json={"email": "nobody@campus-test.edu"})
    assert r1.status_code == r2.status_code == 202 and r1.json() == r2.json()
    first = last_token(db, world.student.email)
    client.post(f"{API}/auth/email-verification/resend", json={"email": world.student.email})
    second = last_token(db, world.student.email, before={first})
    assert first != second
    assert client.post(f"{API}/auth/email-verification/confirm", json={"token": first}).status_code == 400
    assert client.post(f"{API}/auth/email-verification/confirm", json={"token": second}).status_code == 200
    assert login(client, world.student.email).json()["status"] == "authenticated"
    assert client.post(f"{API}/auth/email-verification/confirm", json={"token": second}).status_code == 400
    tokens = db.scalars(select(EmailVerificationToken).where(EmailVerificationToken.user_id == world.student.id))
    assert all(len(t.token_hash) == 64 for t in tokens)  # stored hashed, never raw


# AUTH-TEST-003 verification links expire
def test_verification_link_expires(client, world, db):
    world.student.email_verified_at = None
    db.flush()
    client.post(f"{API}/auth/email-verification/resend", json={"email": world.student.email})
    tok = last_token(db, world.student.email)
    with time_machine.travel(utcnow() + timedelta(hours=49)):
        r = client.post(f"{API}/auth/email-verification/confirm", json={"token": tok})
    assert r.status_code == 400 and r.json()["error"]["code"] == "VERIFY_LINK_INVALID"


# AUTH-TEST-004 2FA is optional by default; a user who enrolls is then always challenged
def test_two_factor_is_optional_but_enforced_once_enrolled(client, world):
    r = login(client, world.instructor.email)
    assert r.json()["status"] == "authenticated"
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    secret = client.post(f"{API}/auth/mfa/totp/start", headers=h).json()["secret"]
    assert (
        client.post(f"{API}/auth/mfa/totp/confirm", headers=h, json={"code": pyotp.TOTP(secret).now()}).status_code
        == 200
    )
    r = login(client, world.instructor.email)
    assert r.json()["status"] == "mfa_required" and "totp" in r.json()["methods"]


# ------------------------------------------------------- staff assignments


# RBAC-TEST-001 section staffing keeps assignment tables and grants in step
def test_instructor_and_ta_assignments_follow_grants(client, world, db):
    assert db.scalar(
        select(InstructorAssignment).where(
            InstructorAssignment.instructor_id == world.instructor.id, InstructorAssignment.section_id == world.s1.id
        )
    )
    ta = db.scalar(select(TAAssignment).where(TAAssignment.ta_id == world.ta.id))
    assert ta is not None and ta.can_grade is False  # TA grant excludes submission.grade
    ah = world.h(world.admin)
    r = client.put(
        f"{API}/sections/{world.s2.id}/staff",
        headers=ah,
        json={"user_id": str(world.ta.id), "role_key": "teaching_assistant", "granted_capabilities": None},
    )
    assert r.status_code == 200, r.text
    ta2 = db.scalar(
        select(TAAssignment).where(TAAssignment.ta_id == world.ta.id, TAAssignment.section_id == world.s2.id)
    )
    assert ta2 is not None and ta2.can_grade is True
    r = client.delete(
        f"{API}/sections/{world.s2.id}/staff/{world.ta.id}", headers=ah, params={"role_key": "teaching_assistant"}
    )
    assert r.status_code == 204
    assert (
        db.scalar(select(TAAssignment).where(TAAssignment.ta_id == world.ta.id, TAAssignment.section_id == world.s2.id))
        is None
    )
    # Removing the grant removed access too.
    a = make_assessment(db, world.s2)
    assert client.get(f"{API}/assessments/{a.id}/submissions", headers=world.h(world.ta)).status_code in (403, 404)


# RBAC-TEST-002 only administrators assign instructors
def test_instructor_cannot_assign_instructors(client, world):
    r = client.put(
        f"{API}/sections/{world.s1.id}/staff",
        headers=world.h(world.instructor),
        json={"user_id": str(world.instructor2.id), "role_key": "instructor"},
    )
    assert r.status_code == 403


# ---------------------------------------------------------- grades & effort


# ASMT-TEST-001 grades live in their own table, regrades are versioned, feedback is returned
def test_grades_table_and_regrade_versioning(client, world, db):
    a = make_assessment(db, world.s1, due=utcnow() + timedelta(days=1))
    sub = client.post(f"{API}/assessments/{a.id}/submission", headers=world.h(world.student), json={"body": "x"}).json()
    ih = world.h(world.instructor)
    g = client.post(
        f"{API}/submissions/{sub['id']}/grade", headers=ih, json={"raw_score": 70, "feedback": "Good start"}
    )
    assert g.status_code == 200 and g.json()["feedback"] == "Good start" and g.json()["adjusted_score"] == 70
    g2 = client.post(f"{API}/submissions/{sub['id']}/grade", headers=ih, json={"raw_score": 80})
    assert g2.json()["adjusted_score"] == 80 and g2.json()["feedback"] == "Good start"
    row = db.scalar(select(Grade).where(Grade.submission_id == sub["id"]))
    assert row.version == 2 and row.graded_by == world.instructor.id
    assert db.scalar(select(func.count()).where(Grade.submission_id == sub["id"])) == 1
    kinds = [n.kind for n in db.scalars(select(Notification).where(Notification.user_id == world.student.id))]
    assert kinds.count("grade_posted") == 1  # a regrade doesn't re-notify
    # Graded work can't be resubmitted (prevents duplicate/overwritten submissions).
    r = client.post(f"{API}/assessments/{a.id}/submission", headers=world.h(world.student), json={"body": "y"})
    assert r.status_code == 409


# ASMT-TEST-002 a TA without grading rights cannot grade
def test_ta_without_grade_right_is_denied(client, world, db):
    a = make_assessment(db, world.s1, due=utcnow() + timedelta(days=1))
    sub = client.post(f"{API}/assessments/{a.id}/submission", headers=world.h(world.student), json={"body": "x"}).json()
    r = client.post(f"{API}/submissions/{sub['id']}/grade", headers=world.h(world.ta), json={"raw_score": 5})
    assert r.status_code == 403


# WORK-TEST-001 effort reports are upserted into effort logs and estimates are versioned
def test_effort_logs_and_workload_estimate_history(client, world, db):
    ih = world.h(world.instructor)
    body = {
        "section_id": str(world.s1.id),
        "kind": "lab",
        "title": "Lab 3",
        "due_at": (utcnow() + timedelta(days=4)).isoformat(),
        "weight": 5,
        "estimated_effort_hours": 3,
    }
    a = client.post(f"{API}/assessments", headers=ih, json=body)
    assert a.status_code == 201, a.text
    aid = a.json()["id"]
    r = client.patch(
        f"{API}/assessments/{aid}",
        headers=ih,
        json={"expected_version": a.json()["version"], "estimated_effort_hours": 4.5},
    )
    assert r.status_code == 200, r.text
    hist = [
        e.hours
        for e in db.scalars(
            select(WorkloadEstimate).where(WorkloadEstimate.assessment_id == aid).order_by(WorkloadEstimate.created_at)
        )
    ]
    assert hist == [3, 4.5]
    pub = client.post(f"{API}/assessments/{aid}/publish", headers=ih, json={"confirm_warnings": True})
    assert pub.status_code == 200, pub.text
    sh = world.h(world.student)
    sub = client.post(f"{API}/assessments/{aid}/submission", headers=sh, json={"body": "done"}).json()
    for hours in (5, 6):
        r = client.post(f"{API}/submissions/{sub['id']}/effort", headers=sh, json={"actual_effort_hours": hours})
        assert r.status_code == 200 and r.json()["actual_effort_hours"] == hours
    logs = list(db.scalars(select(EffortLog).where(EffortLog.assessment_id == aid)))
    assert len(logs) == 1 and logs[0].hours == 6


# PLAN-TEST-001 each planner run is recorded as a study plan; older plans are superseded
def test_study_plans_are_recorded_and_superseded(client, world, db):
    make_assessment(db, world.s1, due=utcnow() + timedelta(days=6), effort=6)
    sh = world.h(world.student)
    r1 = client.post(f"{API}/study-plan/regenerate", headers=sh).json()
    r2 = client.post(f"{API}/study-plan/regenerate", headers=sh).json()
    assert r1["plan_id"] != r2["plan_id"]
    plans = client.get(f"{API}/study-plans", headers=sh).json()
    assert [p["status"] for p in plans][:2] == ["active", "superseded"]
    assert all(
        b.plan_id is not None for b in db.scalars(select(StudyBlock).where(StudyBlock.student_id == world.student.id))
    )
    assert (
        db.scalar(select(func.count()).where(StudyPlan.student_id == world.student.id, StudyPlan.status == "active"))
        == 1
    )


# EXT-TEST-001 a second, conflicting decision on the same request is refused
def test_conflicting_extension_decisions_are_refused(client, world, db):
    a = make_assessment(db, world.s1, due=utcnow() + timedelta(days=2))
    ext = request_extension(
        client, world.h(world.student), a, "Medical appointment", a.due_at + timedelta(days=1)
    ).json()
    ih = world.h(world.instructor)
    ok = client.post(
        f"{API}/extensions/{ext['id']}/decision", headers=ih, json={"action": "approve", "comment": "Approved, ok"}
    )
    assert ok.status_code == 200
    again = client.post(
        f"{API}/extensions/{ext['id']}/decision", headers=ih, json={"action": "reject", "comment": "Changed mind"}
    )
    assert again.status_code == 409 and again.json()["error"]["code"] == "INVALID_STATE"


# ------------------------------------------------------------ registrar/exams


def _exam(db, section, title, start):
    return make_assessment(db, section, kind="exam", weight=30, title=title, due=start + timedelta(hours=3))


# EXAM-TEST-001 exam scheduling, clash detection, guarded publication, student visibility
def test_exam_scheduling_clashes_and_publication(client, world, db):
    rh = world.h(world.registrar)
    start = utcnow().replace(microsecond=0) + timedelta(days=10)
    e1 = _exam(db, world.s1, "SE midterm", start)
    e2 = _exam(db, world.s2, "AI midterm", start)
    r = client.put(
        f"{API}/assessments/{e1.id}/exam-session",
        headers=rh,
        json={"starts_at": start.isoformat(), "duration_minutes": 120, "room": "H-1"},
    )
    assert r.status_code == 200, r.text
    r = client.put(
        f"{API}/assessments/{e2.id}/exam-session",
        headers=rh,
        json={"starts_at": (start + timedelta(minutes=60)).isoformat(), "duration_minutes": 90},
    )
    ov = r.json()
    assert ov["overlap_clashes"] == 1 and ov["clashes"][0]["shared_students"] == 12
    sh = world.h(world.student)
    assert client.get(f"{API}/me/exams", headers=sh).json() == []  # not published yet
    r = client.post(f"{API}/terms/{world.term.id}/exam-timetable/publish", headers=rh, json={})
    assert r.status_code == 409 and r.json()["error"]["code"] == "EXAM_CLASHES"
    # Move the second exam to the next day: no overlap, publish works, students are told.
    client.put(
        f"{API}/assessments/{e2.id}/exam-session",
        headers=rh,
        json={"starts_at": (start + timedelta(days=1)).isoformat(), "duration_minutes": 90},
    )
    r = client.post(f"{API}/terms/{world.term.id}/exam-timetable/publish", headers=rh, json={})
    assert r.status_code == 200 and r.json()["notified_students"] == 12
    mine = client.get(f"{API}/me/exams", headers=sh).json()
    assert {m["title"] for m in mine} == {"SE midterm", "AI midterm"}
    # Only exam-type assessments, only the registrar.
    quiz = make_assessment(db, world.s1, kind="quiz")
    assert (
        client.put(
            f"{API}/assessments/{quiz.id}/exam-session", headers=rh, json={"starts_at": start.isoformat()}
        ).status_code
        == 422
    )
    assert (
        client.put(
            f"{API}/assessments/{e1.id}/exam-session",
            headers=world.h(world.instructor),
            json={"starts_at": start.isoformat()},
        ).status_code
        == 403
    )
    assert client.get(f"{API}/terms/{world.term.id}/exams", headers=sh).status_code == 403


# EXAM-TEST-002 term and holiday management is registrar/admin only and audited
def test_term_and_holiday_management(client, world):
    rh = world.h(world.registrar)
    r = client.post(
        f"{API}/terms",
        headers=rh,
        json={"code": "S27", "name": "Spring 2027", "start_date": "2027-02-01", "end_date": "2027-06-15"},
    )
    assert r.status_code == 201
    tid = r.json()["id"]
    assert client.patch(f"{API}/terms/{tid}", headers=rh, json={"end_date": "2027-01-01"}).status_code == 422
    assert (
        client.patch(f"{API}/terms/{tid}", headers=rh, json={"name": "Spring term 2027"}).json()["name"]
        == "Spring term 2027"
    )
    h = client.post(f"{API}/holidays", headers=rh, json={"day": "2027-03-26", "name": "Independence Day"})
    assert h.status_code == 201
    assert client.post(f"{API}/holidays", headers=rh, json={"day": "2027-03-26", "name": "Dup"}).status_code == 409
    assert client.delete(f"{API}/holidays/{h.json()['id']}", headers=rh).status_code == 204
    assert (
        client.post(
            f"{API}/terms",
            headers=world.h(world.instructor),
            json={"code": "X", "name": "X", "start_date": "2027-02-01", "end_date": "2027-03-01"},
        ).status_code
        == 403
    )
    cur = client.get(f"{API}/terms/current", headers=world.h(world.student)).json()
    assert cur["code"] == "F26"


# ------------------------------------------------------------------ support


# SUP-TEST-001 tickets: requester isolation, internal notes, status notifications, versioning
def test_support_ticket_lifecycle(client, world, db):
    sh, hh = world.h(world.student), world.h(world.helpdesk)
    t = client.post(
        f"{API}/support/tickets",
        headers=sh,
        json={"subject": "Can't open my lab", "description": "The lab page shows an error."},
    )
    assert t.status_code == 201
    tid = t.json()["id"]
    assert client.get(f"{API}/support/tickets/{tid}", headers=world.h(world.students[1])).status_code == 404
    assert client.get(f"{API}/support/tickets", headers=world.h(world.students[1])).json()["total"] == 0
    assert client.get(f"{API}/support/tickets", headers=hh).json()["total"] == 1
    client.post(
        f"{API}/support/tickets/{tid}/comments",
        headers=hh,
        json={"body": "Checked logs: 500 on render", "internal": True},
    )
    client.post(f"{API}/support/tickets/{tid}/comments", headers=hh, json={"body": "We're looking into it."})
    mine = client.get(f"{API}/support/tickets/{tid}", headers=sh).json()
    assert [e["body"] for e in mine["events"] if e["kind"] == "comment"] == ["We're looking into it."]
    full = client.get(f"{API}/support/tickets/{tid}", headers=hh).json()
    assert any(e["internal"] for e in full["events"])
    v = full["version"]
    r = client.patch(
        f"{API}/support/tickets/{tid}",
        headers=hh,
        json={"expected_version": v, "status": "in_progress", "assignee_id": str(world.helpdesk.id)},
    )
    assert r.status_code == 200 and r.json()["assignee_name"] == world.helpdesk.full_name
    assert (
        client.patch(
            f"{API}/support/tickets/{tid}", headers=hh, json={"expected_version": v, "status": "resolved"}
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"{API}/support/tickets/{tid}/comments", headers=sh, json={"body": "secret", "internal": True}
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"{API}/support/tickets/{tid}",
            headers=sh,
            json={"expected_version": r.json()["version"], "priority": "urgent"},
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"{API}/support/tickets/{tid}",
            headers=sh,
            json={"expected_version": r.json()["version"], "status": "closed"},
        ).status_code
        == 200
    )
    kinds = [n.kind for n in db.scalars(select(Notification).where(Notification.user_id == world.student.id))]
    assert "ticket_update" in kinds
    stats = client.get(f"{API}/support/tickets/stats", headers=hh).json()
    assert stats["open"] == 0
    assert client.get(f"{API}/support/tickets/stats", headers=sh).status_code == 403


# ---------------------------------------------------------------- advising


# ADV-TEST-001 advisor detail respects assignment and the student's visibility choice
def test_advisor_detail_and_interventions(client, world, db):
    ah = world.h(world.advisor)
    make_assessment(db, world.s1, due=utcnow() - timedelta(days=2), title="Missed lab")
    d = client.get(f"{API}/advising/students/{world.student.id}", headers=ah)
    assert d.status_code == 200
    body = d.json()
    assert body["visibility"] == "aggregate" and body["missed_count"] == 1 and body["missed"] == []
    assert all(w["hours"] is None for w in body["workload_trend"])
    assert client.get(f"{API}/advising/students/{world.students[1].id}", headers=ah).status_code == 404
    world.student.preferences.advisor_visibility = "detail"
    db.flush()
    body = client.get(f"{API}/advising/students/{world.student.id}", headers=ah).json()
    assert body["missed"][0]["title"] == "Missed lab"
    iv = client.post(
        f"{API}/advising/students/{world.student.id}/interventions",
        headers=ah,
        json={
            "kind": "meeting",
            "summary": "Discussed catching up on labs",
            "follow_up_on": str(date.today() + timedelta(days=3)),
        },
    )
    assert iv.status_code == 201 and iv.json()["risk_level_at_time"]
    r = client.patch(f"{API}/advising/interventions/{iv.json()['id']}", headers=ah, json={"outcome": "improved"})
    assert r.json()["outcome"] == "improved"
    for who in (world.guardian, world.instructor, world.student):
        assert (
            client.get(f"{API}/advising/students/{world.student.id}/interventions", headers=world.h(who)).status_code
            == 403
        )


# ---------------------------------------------------------------------- ML


def _train(client, world, task: str) -> str:
    r = client.post(
        f"{API}/ml/models/train", headers=world.h(world.admin), json={"task": task, "rows": 800, "fast": True}
    )
    assert r.status_code == 202 and r.json()["status"] == "completed", r.text
    return r.json()["version_id"]


def _activate(client, world, vid: str) -> None:
    r = client.post(
        f"{API}/ml/models/{vid}/activate", headers=world.h(world.admin), json={"acknowledge_synthetic": True}
    )
    assert r.status_code == 200, r.text


# ML-TEST-001 risk falls back to rules without an active model, and is labelled as such
def test_risk_rule_fallback_when_no_model(client, world, db):
    r = client.get(f"{API}/ml/students/{world.student.id}/risk", headers=world.h(world.advisor))
    assert r.status_code == 200
    body = r.json()
    assert (
        body["method"] == "rule_fallback"
        and body["probabilities"] is None
        and body["level"] in ("low", "medium", "high")
    )
    assert db.scalar(select(func.count()).where(StudentRiskScore.student_id == world.student.id)) == 1


# ML-TEST-002 activation gate: synthetic acknowledgement and metric thresholds
def test_activation_requires_ack_and_passing_gate(client, world, db):
    vid = _train(client, world, "risk")
    ah = world.h(world.admin)
    r = client.post(f"{API}/ml/models/{vid}/activate", headers=ah, json={})
    assert r.status_code == 409 and r.json()["error"]["code"] == "SYNTHETIC_ACK_REQUIRED"
    mv = db.get(ModelVersion, vid)
    mv.metrics = {**mv.metrics, "gate_failures": ["macro_f1 = 0.300 is below 0.60"], "gate_passed": False}
    db.flush()
    r = client.post(f"{API}/ml/models/{vid}/activate", headers=ah, json={"acknowledge_synthetic": True})
    assert r.status_code == 409 and r.json()["error"]["code"] == "VALIDATION_GATE_FAILED"
    assert client.post(f"{API}/ml/models/{vid}/activate", headers=world.h(world.advisor), json={}).status_code == 403


# ML-TEST-003 an active risk model serves explained, recorded predictions; retiring restores the fallback
def test_active_risk_model_predictions_are_explained_and_recorded(client, world, db):
    vid = _train(client, world, "risk")
    _activate(client, world, vid)
    r = client.get(f"{API}/ml/students/{world.student.id}/risk", headers=world.h(world.advisor)).json()
    assert r["method"] == "ml" and abs(sum(r["probabilities"].values()) - 1) < 1e-6
    assert r["model"]["data_label"] == "synthetic" and "synthetic" in r["disclaimer"]
    assert r["features"] == {}  # student allows advisors aggregate information only
    pred = db.scalar(select(MLPrediction).where(MLPrediction.subject_id == world.student.id))
    assert pred.method == "ml" and str(pred.model_version_id) == vid
    assert client.get(f"{API}/ml/students/{world.student.id}/risk", headers=world.h(world.guardian)).status_code == 404
    assert (
        client.get(f"{API}/ml/students/{world.student.id}/risk", headers=world.h(world.students[1])).status_code == 404
    )
    client.post(f"{API}/ml/models/{vid}/retire", headers=world.h(world.admin))
    assert (
        client.get(f"{API}/ml/students/{world.student.id}/risk", headers=world.h(world.advisor)).json()["method"]
        == "rule_fallback"
    )


# ML-TEST-004 effort suggestion is advisory, instructor-only, and recorded beside the estimate
def test_effort_prediction_is_advisory(client, world, db):
    a = make_assessment(db, world.s1, kind="project", weight=30, effort=10)
    ih = world.h(world.instructor)
    r = client.post(f"{API}/ml/assessments/{a.id}/effort-prediction", headers=ih).json()
    assert r["method"] == "rule_fallback" and r["hours"] == 10
    _activate(client, world, _train(client, world, "effort"))
    r = client.post(f"{API}/ml/assessments/{a.id}/effort-prediction", headers=ih).json()
    assert r["method"] == "ml" and r["hours"] > 0 and r["range"][0] <= r["hours"] <= r["range"][1]
    db.refresh(a)
    assert a.estimated_effort_hours == 10  # never applied automatically
    sources = {e.source for e in db.scalars(select(WorkloadEstimate).where(WorkloadEstimate.assessment_id == a.id))}
    assert sources == {"rule", "ml"}
    assert client.post(f"{API}/ml/assessments/{a.id}/effort-prediction", headers=world.h(world.ta)).status_code == 403
    assert (
        client.post(f"{API}/ml/assessments/{a.id}/effort-prediction", headers=world.h(world.student)).status_code == 403
    )


# ML-TEST-005 workload forecast: daily/weekly hours, overload probability, high-pressure weeks
def test_workload_forecast(client, world, db):
    for i in range(3):
        make_assessment(db, world.s1, kind="project", weight=20, due=utcnow() + timedelta(days=3 + i), effort=12)
    sh = world.h(world.student)
    rule = client.get(f"{API}/ml/me/forecast", headers=sh).json()
    assert rule["method"] == "rule_fallback" and all(w["overload_probability"] is None for w in rule["weeks"])
    _activate(client, world, _train(client, world, "forecast"))
    f = client.get(f"{API}/ml/me/forecast", headers=sh, params={"weeks": 3}).json()
    assert f["method"] == "ml" and len(f["weeks"]) == 3
    w0 = f["weeks"][0]
    assert 0 <= w0["overload_probability"] <= 1 and len(w0["daily"]) == 7
    assert abs(sum(d["hours"] for d in w0["daily"]) - w0["predicted_hours"]) < 0.2
    assert (
        client.get(f"{API}/ml/students/{world.student.id}/forecast", headers=world.h(world.students[1])).status_code
        == 404
    )


# ML-TEST-006 estimate analysis flags systematic underestimation, with small-group suppression
def test_estimation_analysis(client, world, db):
    a = make_assessment(db, world.s1, kind="lab", effort=2, due=utcnow() - timedelta(days=1))
    for st in world.students:
        db.add(EffortLog(student_id=st.id, assessment_id=a.id, hours=3.5))
    b = make_assessment(db, world.s1, kind="quiz", effort=1, due=utcnow() - timedelta(days=1))
    for st in world.students[:3]:
        db.add(EffortLog(student_id=st.id, assessment_id=b.id, hours=1))
    db.flush()
    r = client.get(f"{API}/ml/estimation-analysis", headers=world.h(world.instructor)).json()
    g = {x["kind"]: x for x in r["groups"]}
    assert g["lab"]["systematic_underestimation"] is True and "3.5 h instead of 2 h" in g["lab"]["recommendation"]
    assert g["quiz"]["suppressed"] is True
    assert client.get(f"{API}/ml/estimation-analysis", headers=world.h(world.student)).status_code == 403


# ML-TEST-007 tampered artifacts are refused and the service falls back
def test_tampered_artifact_is_refused(client, world, db):
    from app.controllers import ml as registry

    vid = _train(client, world, "risk")
    _activate(client, world, vid)
    mv = db.get(ModelVersion, vid)
    path = registry.model_dir() / mv.artifact_path
    path.write_bytes(path.read_bytes() + b"tamper")
    registry.clear_cache()
    r = client.get(f"{API}/ml/students/{world.student.id}/risk", headers=world.h(world.admin)).json()
    assert r["method"] == "rule_fallback"
    with pytest.raises(registry.ArtifactIntegrityError):
        registry.load(mv.artifact_path, mv.artifact_sha256)
    with pytest.raises(registry.ArtifactIntegrityError):
        registry.load("../../etc/passwd", mv.artifact_sha256)


# ML-TEST-008 monitoring and drift reporting
def test_monitoring_and_drift(client, world, db):
    vid = _train(client, world, "risk")
    _activate(client, world, vid)
    ah = world.h(world.admin)
    assert client.get(f"{API}/ml/models/{vid}/drift", headers=ah).json()["status"] == "insufficient_data"
    for st in world.students:
        for _ in range(3):
            client.get(f"{API}/ml/students/{st.id}/risk", headers=ah)
    d = client.get(f"{API}/ml/models/{vid}/drift", headers=ah).json()
    assert d["status"] in ("stable", "watch", "drift") and "missed_rate" in d["features"]
    mon = {m["task"]: m for m in client.get(f"{API}/ml/monitoring", headers=ah).json()}
    assert mon["risk"]["active"]["version"] >= 1 and mon["risk"]["predictions_7d"] >= 36
    assert client.get(f"{API}/ml/monitoring", headers=world.h(world.instructor)).status_code == 403


# ML-TEST-009 offline evaluation on held-out synthetic data (pipeline quality + honesty)
def test_ml_offline_evaluation_and_reproducibility():
    import numpy as np

    from app.controllers import ml as pipelines
    from app.controllers import ml as synthetic

    risk = pipelines.train_risk(synthetic.risk_frame(1200, 3), seed=1, fast=True)
    assert risk.metrics["macro_f1"] >= 0.6 and risk.metrics["roc_auc_ovr_macro"] >= 0.8
    assert sum(sum(r) for r in risk.metrics["confusion_matrix"]["matrix"]) == risk.test_rows
    assert set(risk.X_train.index).isdisjoint(risk.X_test.index)  # no train/test leakage
    again = pipelines.train_risk(synthetic.risk_frame(1200, 3), seed=1, fast=True)
    assert again.metrics == risk.metrics  # deterministic
    eff = pipelines.train_effort(synthetic.effort_frame(1200, 5), seed=1, fast=True)
    assert eff.metrics["mae"] < eff.metrics["baseline_instructor_estimate"]["mae"]
    est = pipelines.train_estimation(synthetic.estimation_frame(1200, 5), seed=1, fast=True)
    bias = est.metrics["median_actual_over_estimate_by_kind"]
    assert bias["lab"] > 1.2 and bias["project"] > 1.2 and 0.85 < bias["quiz"] < 1.15  # recovers the planted bias
    # Missing values are imputed inside the pipeline.
    row = risk.X_test.iloc[[0]].copy()
    row.loc[:, ["grade_mean", "grade_trend", "effort_ratio"]] = np.nan
    assert risk.estimator.predict_proba(row).shape == (1, 3)
    assert (synthetic.risk_frame(50)["data_label"] == "synthetic").all()


# --------------------------------------------------------------- dashboards


# DASH-TEST-001 every role gets its own live dashboard and none of the others
def test_all_ten_role_dashboards(client, world, db):
    world.link(fields=["deadlines", "workload_level", "submission_status"])
    make_assessment(db, world.s1, due=utcnow() + timedelta(days=2), title="Upcoming report")
    for role, attr in ROLE_USERS.items():
        h = world.h(getattr(world, attr))
        avail = client.get(f"{API}/dashboards", headers=h).json()
        assert avail["default"] == role and avail["roles"] == [role], (role, avail)
        r = client.get(f"{API}/dashboards/{role}", headers=h)
        assert r.status_code == 200, (role, r.text)
        assert r.json()["role"] == role and r.json()["data"]
        for other in ROLE_USERS:
            if other != role:
                assert client.get(f"{API}/dashboards/{other}", headers=h).status_code == 404, (role, other)


# DASH-TEST-002 dashboard numbers come from live data and move with it
def test_dashboard_numbers_track_live_data(client, world, db):
    sh, ih = world.h(world.student), world.h(world.instructor)
    k0 = client.get(f"{API}/dashboards/student", headers=sh).json()["data"]["kpis"]
    a = make_assessment(db, world.s1, due=utcnow() + timedelta(days=2), title="New lab")
    k1 = client.get(f"{API}/dashboards/student", headers=sh).json()["data"]["kpis"]
    assert k1["due_next_7_days"] == k0["due_next_7_days"] + 1
    i0 = client.get(f"{API}/dashboards/instructor", headers=ih).json()["data"]["kpis"]
    client.post(f"{API}/assessments/{a.id}/submission", headers=sh, json={"body": "x"})
    i1 = client.get(f"{API}/dashboards/instructor", headers=ih).json()["data"]["kpis"]
    assert i1["pending_grading"] == i0["pending_grading"] + 1
    assert i1["students"] == 12


# DASH-TEST-003 aggregate dashboards suppress small cohorts; guardians never see risk
def test_dashboard_privacy(client, world, db):
    world.link(fields=["deadlines"])
    g = client.get(f"{API}/dashboards/parent", headers=world.h(world.guardian)).json()["data"]
    s = g["students"][0]
    assert set(s) == {"student_id", "name", "fields", "upcoming"}  # nothing beyond permitted fields
    dh = client.get(f"{API}/dashboards/department_head", headers=world.h(world.dept_head)).json()["data"]
    assert dh["kpis"]["students"] == 12
    # EEE (dept2) isn't in scope; CSE courses have 12 students (>= 10) so they are not suppressed.
    assert all(not c["suppressed"] for c in dh["courses"])
    assert {c["course_code"] for c in dh["courses"]} == {"CSE470", "CSE422"}  # EEE is another department


# --------------------------------------------------------------- real time


# RT-TEST-001 WebSocket: origin check, first-message auth, live notification push
def test_websocket_realtime_notifications(client, world, db):
    from redis import Redis
    from starlette.websockets import WebSocketDisconnect

    try:
        Redis.from_url("redis://localhost:6379/15").ping()
    except Exception:
        pytest.skip("Redis not available")
    from app.controllers.providers.realtime import publish_now

    with pytest.raises(WebSocketDisconnect) as e:
        with client.websocket_connect(f"{API}/ws", headers={"origin": "https://evil.example"}) as ws:
            ws.receive_json()
    assert e.value.code == 4403
    with client.websocket_connect(f"{API}/ws") as ws:
        ws.send_json({"type": "auth", "token": "not-a-token"})
        with pytest.raises(WebSocketDisconnect) as e:
            ws.receive_json()
        assert e.value.code == 4401
    token = world.h(world.student)["Authorization"].split()[1]
    with client.websocket_connect(f"{API}/ws", headers={"origin": "http://localhost:5173"}) as ws:
        ws.send_json({"type": "auth", "token": token})
        assert ws.receive_json() == {"type": "ready"}
        ws.send_json({"type": "ping"})
        assert ws.receive_json() == {"type": "pong"}
        publish_now(world.student.id, {"type": "notification", "title": "Grade posted"})
        msg = ws.receive_json()
        assert msg == {"type": "notification", "title": "Grade posted"}


# RT-TEST-002 notifications queue a real-time event that is published only on commit
def test_notification_events_publish_after_commit(world, db, monkeypatch):
    from app.controllers.controllers import notify
    from app.controllers.providers import realtime

    sent = []
    monkeypatch.setattr(realtime, "publish_now", lambda uid, payload: sent.append((uid, payload)) or True)
    notify(db, world.student, "grade_posted", {"title": "Essay", "course": "CSE470"}, idempotency_key="rt-1")
    assert sent == []
    db.commit()
    assert sent and sent[0][0] == str(world.student.id) and sent[0][1]["kind"] == "grade_posted"


# ------------------------------------------------------------------ migration


# MIG-TEST-001 0003 moves grades/effort/staff into the new tables and back
def test_migration_0003_backfills_and_downgrades(engine):
    from alembic import command
    from sqlalchemy import create_engine, text

    from tests.conftest import alembic_cfg

    url = str(engine.url.set(database="postgres").render_as_string(hide_password=False))
    admin = create_engine(url, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text("DROP DATABASE IF EXISTS lms_mig3_test"))
        c.execute(text("CREATE DATABASE lms_mig3_test"))
    mig_url = str(engine.url.set(database="lms_mig3_test").render_as_string(hide_password=False))
    cfg = alembic_cfg(mig_url)
    command.upgrade(cfg, "0002")
    eng = create_engine(mig_url)
    ids = {
        k: f"00000000-0000-0000-0000-0000000000{n:02d}"
        for n, k in enumerate(
            ["inst", "dept", "term", "course", "section", "stud", "inst_user", "role", "ur", "asmt", "sub"], start=1
        )
    }
    with eng.begin() as c:
        c.execute(text("INSERT INTO institutions (id,name,slug,timezone) VALUES (:inst,'U','u','UTC')"), ids)
        c.execute(text("INSERT INTO departments (id,institution_id,code,name) VALUES (:dept,:inst,'D','D')"), ids)
        c.execute(
            text(
                "INSERT INTO terms (id,institution_id,code,name,start_date,end_date,status) VALUES (:term,:inst,'T','T','2026-09-01','2027-01-01','active')"
            ),
            ids,
        )
        c.execute(
            text(
                "INSERT INTO courses (id,institution_id,department_id,term_id,code,title,credits,status) VALUES (:course,:inst,:dept,:term,'C1','C',3,'active')"
            ),
            ids,
        )
        c.execute(text("INSERT INTO sections (id,course_id,code,schedule) VALUES (:section,:course,'01','[]')"), ids)
        for u, e in (("stud", "s@u.edu"), ("inst_user", "i@u.edu")):
            c.execute(
                text(
                    f"INSERT INTO users (id,institution_id,email,full_name,status,timezone,locale) VALUES (:{u},:inst,'{e}','X','active','UTC','en')"
                ),
                ids,
            )
        c.execute(
            text(
                "INSERT INTO roles (id,key,name,description,is_system,default_scope) VALUES (:role,'instructor','Instructor','',true,'section')"
            ),
            ids,
        )
        c.execute(
            text(
                "INSERT INTO user_roles (id,user_id,role_id,scope_type,scope_id) VALUES (:ur,:inst_user,:role,'section',:section)"
            ),
            ids,
        )
        c.execute(
            text(
                "INSERT INTO assessments (id,institution_id,section_id,kind,title,description,due_at,weight,max_marks,submission_type,estimated_effort_hours,audience,state,version) VALUES (:asmt,:inst,:section,'lab','L','',now(),5,100,'file',2,'section','published',1)"
            ),
            ids,
        )
        c.execute(
            text(
                "INSERT INTO submissions (id,assessment_id,student_id,submitted_at,body,effective_due_at,is_late,late_days,penalty_percent,raw_score,adjusted_score,graded_at,waived,actual_effort_hours) VALUES (:sub,:asmt,:stud,now(),'',now(),false,0,0,88,88,now(),false,3.5)"
            ),
            ids,
        )
    command.upgrade(cfg, "head")
    with eng.connect() as c:
        assert c.execute(text("SELECT raw_score, adjusted_score FROM grades")).one() == (88, 88)
        assert c.execute(text("SELECT hours FROM effort_logs")).scalar() == 3.5
        assert c.execute(text("SELECT count(*) FROM instructor_assignments")).scalar() == 1
        assert c.execute(text("SELECT count(*) FROM users WHERE email_verified_at IS NULL")).scalar() == 0
    command.downgrade(cfg, "0002")
    with eng.connect() as c:
        assert c.execute(text("SELECT raw_score, actual_effort_hours FROM submissions")).one() == (88, 3.5)
    eng.dispose()
    with admin.connect() as c:
        c.execute(text("DROP DATABASE lms_mig3_test"))
    admin.dispose()


# E2E-TEST-001 the specified journey across roles, through the public API only
def test_specified_user_journey(client, world, db):
    from app.models.models import UserRole

    # A TA with grading rights on the section.
    ur = db.scalar(select(UserRole).where(UserRole.user_id == world.ta.id))
    ur.granted_capabilities = None
    db.flush()
    world.student.preferences.advisor_visibility = "detail"
    db.flush()
    # 1. Student logs in.
    s = login(client, world.student.email).json()
    assert s["status"] == "authenticated"
    sh = {"Authorization": f"Bearer {s['access_token']}"}
    ih = world.h(world.instructor)
    # 2. Instructor creates (and publishes) an assessment.
    due = (utcnow() + timedelta(days=2)).replace(microsecond=0)
    a = client.post(
        f"{API}/assessments",
        headers=ih,
        json={
            "section_id": str(world.s1.id),
            "kind": "assignment",
            "title": "Design document",
            "due_at": due.isoformat(),
            "weight": 20,
            "estimated_effort_hours": 8,
        },
    ).json()
    assert (
        client.post(f"{API}/assessments/{a['id']}/publish", headers=ih, json={"confirm_warnings": True}).status_code
        == 200
    )
    # 3. Student receives a notification.
    notes = client.get(f"{API}/notifications", headers=sh).json()["items"]
    assert any(n["kind"] == "assessment_published" for n in notes)
    week_before = client.get(f"{API}/workload/week", headers=sh).json()["hours"]
    # 4. Student submits work.
    sub = client.post(f"{API}/assessments/{a['id']}/submission", headers=sh, json={"body": "Draft v1"}).json()
    assert sub["is_late"] is False
    # 5. TA grades it; 6. student sees the grade.
    g = client.post(
        f"{API}/submissions/{sub['id']}/grade", headers=world.h(world.ta), json={"raw_score": 84, "feedback": "Solid"}
    )
    assert g.status_code == 200, g.text
    mine = client.get(f"{API}/assessments/{a['id']}/submission", headers=sh).json()
    assert mine["adjusted_score"] == 84 and mine["feedback"] == "Solid"
    assert any(n["kind"] == "grade_posted" for n in client.get(f"{API}/notifications", headers=sh).json()["items"])
    # 7. Student requests an extension on another assessment; 8. instructor approves it.
    b = make_assessment(db, world.s1, due=utcnow() + timedelta(days=1), effort=6, title="Test plan")
    w1 = client.get(f"{API}/workload/week", headers=sh).json()
    ext = request_extension(client, sh, b, "Two exams the same day", b.due_at + timedelta(days=3)).json()
    r = client.post(
        f"{API}/extensions/{ext['id']}/decision",
        headers=ih,
        json={"action": "approve", "comment": "Approved, good reason"},
    )
    assert r.status_code == 200 and r.json()["status"] == "approved"
    # 9. Workload recalculates around the new effective due date.
    w2 = client.get(f"{API}/workload/week", headers=sh).json()
    assert w2["hours"] != w1["hours"]  # effort is re-spread over the longer window
    item = next(
        i
        for i in client.get(f"{API}/workload/dashboard", headers=sh).json()["next_7_days"]
        if i["title"] == "Test plan"
    )
    from datetime import datetime

    assert abs(datetime.fromisoformat(item["due_at"]) - (b.due_at + timedelta(days=3))) < timedelta(seconds=1)
    assert week_before >= 0
    # 10. Advisor sees authorized information about the student.
    d = client.get(f"{API}/advising/students/{world.student.id}", headers=world.h(world.advisor)).json()
    assert d["visibility"] == "detail" and {c["course_code"] for c in d["courses"]} == {"CSE470", "CSE422"}
    dash = client.get(f"{API}/dashboards/advisor", headers=world.h(world.advisor)).json()["data"]
    assert dash["kpis"]["assigned_students"] == 1


# SRCH-TEST-001 global search is scoped and escapes LIKE metacharacters
def test_global_search_scope(client, world, db):
    make_assessment(db, world.s1, title="Requirements 100% draft")
    make_assessment(db, world.s3, title="Requirements circuits")
    sh = world.h(world.student)
    hits = client.get(f"{API}/search", headers=sh, params={"q": "requirements"}).json()["hits"]
    assert {h["title"] for h in hits if h["type"] == "assessment"} == {"Requirements 100% draft"}
    assert not any(h["type"] == "user" for h in hits)
    assert [h["title"] for h in client.get(f"{API}/search", headers=sh, params={"q": "100%"}).json()["hits"]] == [
        "Requirements 100% draft"
    ]
    users = client.get(f"{API}/search", headers=world.h(world.helpdesk), params={"q": "Student 0"}).json()["hits"]
    assert any(h["type"] == "user" for h in users)
    assert client.get(f"{API}/search", headers=sh, params={"q": "a"}).status_code == 422
