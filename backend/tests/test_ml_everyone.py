"""ML-TEST-010..016: ML for every user.

* Model 5, support-ticket triage (helpdesk), with rule fallback.
* Personal models fitted to one person's own history (students and instructors),
  partially pooled towards the population.
* An ML insight card for each of the ten roles, respecting the same privacy rules
  as the dashboards (guardians never see risk; aggregates are suppressed).
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.models import EffortLog, GuardianLink, MLPrediction, PersonalModel, SupportTicket
from controllers import controllers
from tests.factories import ROLE_USERS, make_assessment
from tests.test_fullstack import _activate, _train

API = "/api/v1"


def _effort(db, world, student, kind: str, est: float, actual: float, section=None):  # type: ignore[no-untyped-def]
    a = make_assessment(db, section or world.s1, kind=kind, effort=est)
    db.add(EffortLog(student_id=student.id, assessment_id=a.id, hours=actual))
    db.flush()
    return a


# ML-TEST-010 ticket triage: trains, passes its gate, suggests category/priority; rules when inactive
def test_ticket_triage_model_and_fallback(client, world, db):
    t = SupportTicket(
        institution_id=world.inst.id,
        requester_id=world.student.id,
        subject="Locked out before exam",
        description="I can't submit, deadline tonight, my password reset link fails",
        category="other",
        priority="normal",
    )
    db.add(t)
    db.flush()
    hh = world.h(world.helpdesk)
    r = client.get(f"{API}/ml/tickets/{t.id}/triage", headers=hh)
    assert r.status_code == 200 and r.json()["method"] == "rule_fallback" and r.json()["priority"] == "urgent"
    assert client.get(f"{API}/ml/tickets/{t.id}/triage", headers=world.h(world.student)).status_code == 403
    vid = _train(client, world, "triage")
    _activate(client, world, vid)
    body = client.get(f"{API}/ml/tickets/{t.id}/triage", headers=hh).json()
    assert body["method"] == "ml" and body["priority"] in ("high", "urgent")
    assert 0 < body["priority_confidence"] <= 1 and "synthetic" in body["disclaimer"]
    pr = db.scalars(select(MLPrediction).where(MLPrediction.task == "triage")).all()
    assert pr and "text" not in pr[-1].features  # ticket text is not copied into prediction logs
    t.priority = "normal"
    db.flush()
    card = client.get(f"{API}/ml/insights/support", headers=hh).json()
    assert card["method"] == "ml" and any(i.get("link") == f"/support/{t.id}" for i in card["items"])


# ML-TEST-011 a student's personal effort model learns their own pattern, pooled to the population
def test_student_personal_model(client, world, db):
    me, others = world.student, world.students[1:6]
    for st in others:  # population: labs take ~1.2x the estimate
        for _ in range(3):
            _effort(db, world, st, "lab", 4, 4.8)
    pm0 = controllers.train_personal_student(db, me)
    assert pm0.status == "population_only" and pm0.n_obs == 0
    assert pm0.params["by_kind"]["lab"]["factor"] == pytest.approx(1.2, abs=0.05)
    for _ in range(8):  # this student: labs take ~2x
        _effort(db, world, me, "lab", 4, 8)
    pm = controllers.train_personal_student(db, me)
    assert pm.status == "personalised" and pm.n_obs == 8 and pm.version == 2
    lab = pm.params["by_kind"]["lab"]["factor"]
    assert 1.6 < lab < 2.0  # pulled towards 2.0, still slightly pooled
    assert pm.metrics["loo_mae_hours"] < pm.metrics["baseline_mae_hours"]
    other = controllers.train_personal_student(db, others[0])
    assert other.params["by_kind"]["lab"]["factor"] < 1.5  # one person's model doesn't leak into another's
    r = client.get(f"{API}/ml/personal/me", headers=world.h(me))
    assert r.status_code == 200 and r.json()[0]["kind"] == "student_effort"
    assert client.get(f"{API}/ml/personal/me", headers=world.h(world.registrar)).json() == []


# ML-TEST-012 an instructor's personal estimate calibration
def test_instructor_personal_model(client, world, db):
    for i in range(4):
        a = make_assessment(db, world.s1, kind="project", effort=10, title=f"P{i}")
        for st in world.students[:4]:
            db.add(EffortLog(student_id=st.id, assessment_id=a.id, hours=15))
    db.flush()
    pm = controllers.train_personal_instructor(db, world.instructor)
    assert pm.status == "personalised" and pm.n_obs == 4
    assert pm.params["by_kind"]["project"]["factor"] > 1.3
    card = client.get(f"{API}/ml/insights/instructor", headers=world.h(world.instructor)).json()
    assert card["personal"]["kind"] == "instructor_estimate"
    assert any("project" in i["label"] for i in card["items"])
    assert "consider raising" in card["summary"]


# ML-TEST-013 every role gets an ML insight card, and only for roles it holds
def test_insight_card_for_every_role(client, world, db):
    from datetime import UTC, datetime

    from app.models import GuardianLink as GL

    db.add(
        GL(
            guardian_id=world.guardian.id,
            student_id=world.student.id,
            status="active",
            permitted_fields=["deadlines", "workload_level"],
            verified_at=datetime.now(UTC),
            student_consented_at=datetime.now(UTC),
        )
    )
    db.flush()
    for role, attr in ROLE_USERS.items():
        user = getattr(world, attr)
        h = world.h(user)
        assert role in client.get(f"{API}/ml/insights", headers=h).json()
        r = client.get(f"{API}/ml/insights/{role}", headers=h)
        assert r.status_code == 200, (role, r.text)
        body = r.json()
        assert body["role"] == role and body["title"] and body["summary"] and body["disclaimer"]
        assert body["method"] in ("ml", "rule_fallback", "personal", "mixed")
    assert client.get(f"{API}/ml/insights/admin", headers=world.h(world.student)).status_code == 403
    assert client.get(f"{API}/ml/insights/student", headers=world.h(world.admin)).status_code == 403


# ML-TEST-014 privacy: guardians never see risk; aggregate cards hide small groups
def test_insight_privacy(client, world, db):
    from datetime import UTC, datetime

    db.add(
        GuardianLink(
            guardian_id=world.guardian.id,
            student_id=world.student.id,
            status="active",
            permitted_fields=["deadlines"],
            verified_at=datetime.now(UTC),
            student_consented_at=datetime.now(UTC),
        )
    )
    db.flush()
    g = client.get(f"{API}/ml/insights/parent", headers=world.h(world.guardian)).json()
    assert g["items"] == []  # workload_level not shared -> nothing to show
    assert "risk" not in str(g).lower().replace("disclaimer", "")
    ta = client.get(f"{API}/ml/insights/teaching_assistant", headers=world.h(world.ta)).json()
    assert all(world.student.full_name not in i["label"] for i in ta["items"])  # aggregates only


# ML-TEST-015 a card uses its model once a validated version is active (department head, estimation)
def test_insights_switch_to_model_when_active(client, world, db):
    h = world.h(world.dept_head)
    before = client.get(f"{API}/ml/insights/department_head", headers=h).json()
    assert before["method"] == "rule_fallback" and before["model"] is None
    _activate(client, world, _train(client, world, "estimation"))
    after = client.get(f"{API}/ml/insights/department_head", headers=h).json()
    assert after["method"] == "ml" and after["model"]["task"] == "estimation"
    # the student card's forecast doesn't write one prediction row per student and week
    client.get(f"{API}/ml/insights/student", headers=world.h(world.student))
    assert db.scalars(select(MLPrediction).where(MLPrediction.task == "forecast")).all() == []


# ML-TEST-016 nightly personal-model job and on-demand retrain (rate limited)
def test_personal_models_job_and_retrain(client, world, db, monkeypatch):
    counts = controllers.train_all_personal(db, world.inst.id)
    assert counts["student_effort"] >= 12 and counts["instructor_estimate"] >= 2
    n = len(db.scalars(select(PersonalModel)).all())
    assert n >= 14
    from controllers.controller_support import celery_app

    assert "lms.train_personal_models" in {e["task"] for e in celery_app.conf.beat_schedule.values()}
    r = client.post(f"{API}/ml/personal/me/retrain", headers=world.h(world.student))
    assert r.status_code == 200 and r.json()[0]["version"] >= 2


# ML-TEST-017 advisors see plain-language reasons, and only factors that raise risk
def test_plain_risk_reasons():
    from controllers.ml import plain_risk_reasons

    model = [
        {"feature": "completion_rate", "label": "Submitted / due in the window", "direction": "lowers"},
        {"feature": "grade_trend", "label": "Slope of graded %", "direction": "raises"},
        {"feature": "missed_rate", "label": "Share of due ...", "direction": "raises"},
        {"feature": "late_rate", "direction": "raises"},
    ]
    assert plain_risk_reasons(model) == ["Grades trending down", "Missing submissions"]
    rules = [{"feature": "missed_2", "label": "Missed 2 of the last 5 assessments", "direction": "raises"}]
    assert plain_risk_reasons(rules) == ["Missed 2 of the last 5 assessments"]
    assert plain_risk_reasons(None) == [] and plain_risk_reasons([{"direction": "lowers", "feature": "x"}]) == []
