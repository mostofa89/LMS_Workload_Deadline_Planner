"""ML-TEST-018..024: a dedicated model for every role (models 6-10).

Each role card must use its own task, fall back to its documented rule when no validated model is
active, switch to the model once activated, and respect the role's data scope.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.controllers import ml
from app.models.models import AuditEvent, ExamSession, GuardianLink, MLPrediction, User
from app.utils import utcnow
from tests.factories import make_assessment
from tests.test_fullstack import _activate, _train

API = "/api/v1"

ROLE_MODEL = {  # role -> (world attribute, dedicated task)
    "teaching_assistant": ("ta", "grading"),
    "coordinator": ("coordinator", "extension_demand"),
    "parent": ("parent", "week_pressure"),
    "registrar": ("registrar", "exam_slot"),
    "admin": ("admin", "login_anomaly"),
}


def _card(client, world, role):  # type: ignore[no-untyped-def]
    attr, _ = ROLE_MODEL[role]
    r = client.get(f"{API}/ml/insights/{role}", headers=world.h(getattr(world, attr)))
    assert r.status_code == 200, r.text
    return r.json()


def _link_guardian(db, world, fields):  # type: ignore[no-untyped-def]
    db.add(
        GuardianLink(
            guardian_id=world.guardian.id,
            student_id=world.student.id,
            status="active",
            permitted_fields=fields,
            verified_at=utcnow(),
            student_consented_at=utcnow(),
        )
    )
    db.flush()


# ML-TEST-018 every role now has its own model: each card uses its dedicated task, is rule-based until a
# validated version is activated, then switches to that model
@pytest.mark.parametrize("role", list(ROLE_MODEL))
def test_each_role_has_a_dedicated_model(client, world, db, role):
    _attr, task = ROLE_MODEL[role]
    assert ml.ROLE_TASKS[task] == role and task in ml.TRAINERS and task in ml.GATES
    if role == "parent":
        _link_guardian(db, world, ["deadlines", "workload_level"])
    before = _card(client, world, role)
    assert before["method"] == "rule_fallback" and before["model"] is None
    vid = _train(client, world, task)
    _activate(client, world, vid)
    after = _card(client, world, role)
    assert after["method"] == "ml" and after["model"]["task"] == task, after
    assert after["model"]["data_label"] == "synthetic" and "Advisory only" in after["disclaimer"]


# ML-TEST-019 TA: marking time for ungraded submissions in the TA's own sections only
def test_ta_grading_queue(client, world, db):
    a = make_assessment(db, world.s1, kind="project", weight=30, due=utcnow() - timedelta(days=1), title="Report")
    other = make_assessment(db, world.s3, title="Not my section")
    for st in world.students[:3]:
        client.post(f"{API}/assessments/{a.id}/submission", headers=world.h(st), json={"body": "x" * 3000})
    client.post(f"{API}/assessments/{other.id}/submission", headers=world.h(world.other_student), json={"body": "y"})
    body = _card(client, world, "teaching_assistant")
    labels = [it["label"] for it in body["items"]]
    assert "Report" in labels and "Not my section" not in labels
    item = next(it for it in body["items"] if it["label"] == "Report")
    assert item["detail"].startswith("3 to mark") and item["value"].startswith("~")
    _activate(client, world, _train(client, world, "grading"))
    ml_item = next(it for it in _card(client, world, "teaching_assistant")["items"] if it["label"] == "Report")
    assert ml_item["detail"].startswith("3 to mark")
    assert db.scalars(select(MLPrediction).where(MLPrediction.task == "grading")).first() is not None


# ML-TEST-020 coordinator: expected extension requests for upcoming deadlines in the program; crowded weeks
# raise the prediction
def test_coordinator_extension_demand(client, world, db):
    due = utcnow() + timedelta(days=10)
    calm = make_assessment(
        db, world.s1, kind="assignment", weight=5, effort=2, due=due + timedelta(days=7), title="Calm"
    )
    crowded = make_assessment(db, world.s1, kind="project", weight=30, effort=20, due=due, title="Crowded")
    for k in range(3):
        make_assessment(
            db, world.s2, kind="exam", weight=30, effort=10, due=due + timedelta(hours=k), title=f"Exam {k}"
        )
    for _ in range(2):  # the rule (fallback) and the model must both rank the crowded deadline first
        items = _card(client, world, "coordinator")["items"]
        rate = {it["label"]: float(it["detail"].split(" per 100")[0]) for it in items}
        assert rate["Crowded"] > rate["Calm"]
        _activate(client, world, _train(client, world, "extension_demand"))
    assert all(it["value"].endswith(("request", "requests")) for it in items)
    assert calm.id and crowded.id


# ML-TEST-021 guardian: built only from guardian-visible fields; nothing without the workload_level permission;
# never risk
def test_guardian_week_pressure_privacy(client, world, db):
    assert set(ml.PRESSURE_FEATURES) == {
        "deadlines",
        "majors",
        "exams",
        "scheduled_hours",
        "courses_with_work",
        "busy_days",
    }
    _link_guardian(db, world, ["deadlines"])  # workload level NOT shared
    assert _card(client, world, "parent")["items"] == []
    db.query(GuardianLink).delete()
    _link_guardian(db, world, ["deadlines", "workload_level"])
    make_assessment(db, world.s1, kind="exam", weight=30, effort=15, due=utcnow() + timedelta(days=2))
    body = _card(client, world, "parent")
    assert len(body["items"]) == 1 and body["items"][0]["label"] == world.student.full_name
    text = str(body).lower()
    assert "risk" not in text.replace("grades and risk are never used or shown", "")
    pr = db.scalars(select(MLPrediction).where(MLPrediction.task == "week_pressure")).first()
    assert pr is not None and set(pr.features) == set(ml.PRESSURE_FEATURES)


# ML-TEST-022 registrar: two exams on the same day for the same students are flagged and a better day suggested
def test_registrar_exam_slot_advisor(client, world, db):
    day = (utcnow() + timedelta(days=14)).replace(hour=4, minute=0, second=0, microsecond=0)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    a = make_assessment(db, world.s1, kind="exam", weight=30, due=day, title="Exam A")
    b = make_assessment(db, world.s2, kind="exam", weight=30, due=day + timedelta(hours=3), title="Exam B")
    db.add(ExamSession(assessment_id=a.id, term_id=world.term.id, starts_at=day, duration_minutes=120))
    db.flush()
    for _ in range(2):  # rule first, then the model
        items = _card(client, world, "registrar")["items"]
        it = next(i for i in items if i["label"].startswith("Exam A"))
        assert it["level"] in ("high", "medium") and int(it["value"].split("%")[0]) >= 35, it
        assert it["detail"].startswith("better:") or "another exam that day" in it["detail"]
        _activate(client, world, _train(client, world, "exam_slot"))
    assert b.id


# ML-TEST-023 admin: unusual sign-in activity is flagged with reasons; ordinary activity isn't; nothing is locked
def test_admin_login_anomaly(client, world, db):
    now = utcnow().replace(hour=2, minute=0, second=0, microsecond=0)
    if now > utcnow():
        now -= timedelta(days=1)
    victim, normal = world.students[1], world.students[2]

    def ev(user, action, ip, at):  # type: ignore[no-untyped-def]
        db.add(
            AuditEvent(institution_id=world.inst.id, actor_id=user.id, action=action, category="security", ip=ip, at=at)
        )

    for k in range(9):
        ev(victim, "auth.login_failed", f"203.0.113.{k % 4}", now + timedelta(minutes=k))
    ev(victim, "auth.login_succeeded", "203.0.113.9", now + timedelta(minutes=20))
    ev(normal, "auth.login_succeeded", "198.51.100.7", now + timedelta(hours=8))
    db.flush()
    for _ in range(2):  # rule first, then the model
        body = _card(client, world, "admin")
        names = [it["label"].split(" · ")[0] for it in body["items"]]
        assert victim.full_name in names and normal.full_name not in names, body
        item = next(it for it in body["items"] if it["label"].startswith(victim.full_name))
        assert "failed sign-ins" in item["detail"] and item["link"] == "/admin/audit"
        assert "nothing is locked automatically" in body["summary"]
        _activate(client, world, _train(client, world, "login_anomaly"))
    db.expire_all()
    assert db.get(User, victim.id).status == "active"  # advisory only


# ML-TEST-024 offline evaluation of models 6-10 on held-out synthetic data: every gate passes and each model beats
# its documented baseline
@pytest.mark.parametrize("task", list(ROLE_MODEL.values()), ids=lambda t: t[1])
def test_role_models_offline_evaluation(task):
    _, name = task
    frame = {
        "grading": ml.grading_frame,
        "extension_demand": ml.extension_demand_frame,
        "week_pressure": ml.week_pressure_frame,
        "exam_slot": ml.exam_slot_frame,
        "login_anomaly": ml.login_anomaly_frame,
    }[name]
    res = ml.TRAINERS[name](frame(1500, 7), seed=7, fast=True)
    assert ml.gate_failures(name, res.metrics) == []
    m, b = res.metrics, res.metrics["baseline"]
    if "mae" in m:
        assert m["mae"] < b["mae"]
    else:
        assert m["roc_auc"] > b["roc_auc"]
    assert res.train_rows == 1200 and res.test_rows == 300
