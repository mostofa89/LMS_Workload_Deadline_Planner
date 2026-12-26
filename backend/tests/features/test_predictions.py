"""Prediction models, the card of each role and questions about it (feature 32)."""

from __future__ import annotations

from datetime import timedelta

import pytest

from app.config import get_settings
from app.controllers import predictions
from app.controllers.predictions import activate_models, train_model
from app.database import utcnow
from tests.features.conftest import API, make_assessment, make_user


@pytest.fixture(autouse=True)
def own_folder_and_no_chat_model(monkeypatch, tmp_path):
    """Trained models go to a temporary folder, and no question leaves for a chat model on this computer."""
    monkeypatch.setattr(get_settings(), "model_dir", str(tmp_path))
    monkeypatch.setattr(get_settings(), "chat_provider", "none")
    monkeypatch.setattr(predictions, "_cache", {})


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


def test_every_role_card_works_with_rule_fallback(client, world, db):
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


def test_training_activation_and_scoring(client, world, db):
    model = train_model(db, "deadline_miss", world.admin.id, rows=400, fast=True)
    assert model.status == "candidate" and model.metrics["gate_passed"] is True
    rows = {m["task"]: m for m in client.get(f"{API}/app/ml/models", headers=world.h(world.admin)).json()}
    assert (
        len(rows) == 10
        and rows["deadline_miss"]["latestStatus"] == "candidate"
        and rows["deadline_miss"]["status"] == "no active model"
    )
    assert activate_models(db, ["deadline_miss", "grading"]) == {"deadline_miss": model.version}  # grading: none
    newer = train_model(db, "deadline_miss", world.admin.id, rows=400, fast=True)
    assert activate_models(db, ["deadline_miss"]) == {"deadline_miss": newer.version}
    db.refresh(model)
    assert model.status == "retired" and newer.status == "active"
    make_assessment(db, world.s1, due=utcnow() + timedelta(days=2))
    card = client.get(f"{API}/app/ml/student", headers=world.h(world.student)).json()
    assert card["model"]["method"] == "ml" and 0 <= card["predictions"]["assignmentsAtRisk"][0]["missRisk"] <= 1
    assert client.get(f"{API}/app/ml/models", headers=world.h(world.student)).status_code == 403


def test_chat_suggestions_differ_per_role_and_all_get_answers(client, world, db):
    make_assessment(db, world.s1, title="Lab report", due=utcnow() + timedelta(days=2))
    users = {**ROLE_USERS, "superadmin": "superadmin"}
    seen: dict[str, tuple[str, ...]] = {}
    for role, attr in users.items():
        h = world.h(getattr(world, attr))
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
        headers=world.h(world.student),
        json={"messages": [{"role": "user", "content": "How risky is Lab report?"}]},
    ).json()["answer"]
    assert reply.startswith("Lab report (") and "top of the list" in reply


def test_retrain_queues_jobs(client, world, db):
    out = client.post(f"{API}/app/ml/retrain", headers=world.h(world.admin)).json()
    assert out["ok"] and len(out["jobs"]) == 10 and {j["status"] for j in out["jobs"]} == {"queued"}
    assert client.post(f"{API}/app/ml/retrain", headers=world.h(world.instructor)).status_code == 403


def test_model_chat_falls_back_to_rules_and_uses_engine(client, world, db, monkeypatch):
    make_assessment(db, world.s1, title="Essay", due=utcnow() + timedelta(days=1))
    h = world.h(world.student)
    info = client.get(f"{API}/app/ml/student/chat", headers=h).json()
    assert info["suggestions"] and info["engine"]["available"] is False
    answer = client.post(
        f"{API}/app/ml/student/chat",
        headers=h,
        json={"messages": [{"role": "user", "content": "Which should I start first?"}]},
    ).json()
    assert answer["source"] == "rules" and "Essay" in answer["answer"]
    monkeypatch.setattr(predictions, "chat", lambda system, history: "Start the Essay." if "Essay" in system else "?")
    answer = client.post(
        f"{API}/app/ml/student/chat", headers=h, json={"messages": [{"role": "user", "content": "What first?"}]}
    ).json()
    assert answer["source"] == "open_source_model" and answer["answer"] == "Start the Essay."
    bad = client.post(
        f"{API}/app/ml/student/chat", headers=h, json={"messages": [{"role": "assistant", "content": "hi"}]}
    )
    assert bad.status_code == 422


def test_a_changed_model_file_is_never_used(client, world, db, tmp_path):
    model = train_model(db, "deadline_miss", world.admin.id, rows=400, fast=True)
    path = tmp_path / model.artifact_path
    path.write_bytes(path.read_bytes() + b"x")
    assert activate_models(db, ["deadline_miss"]) == {}
    model.status = "active"
    db.flush()
    make_assessment(db, world.s1, due=utcnow() + timedelta(days=2))
    r = client.get(f"{API}/app/ml/student", headers=world.h(world.student))
    assert r.status_code == 200 and len(r.json()["predictions"]["assignmentsAtRisk"]) == 1


def test_cards_show_only_the_own_institution(client, world, db):
    make_assessment(db, world.s1, kind="exam", due=utcnow() + timedelta(days=5))
    slots = client.get(f"{API}/app/ml/registrar", headers=world.h(world.registrar)).json()["predictions"]["slotRisks"]
    assert len(slots) == 1
    other = make_user(db, world.inst2, "Omar Other", "registrar", "institution")
    r = client.get(f"{API}/app/ml/registrar", headers=world.h(other))
    assert r.status_code == 200 and r.json()["predictions"]["slotRisks"] == []


def test_questions_are_limited_each_minute(client, world, monkeypatch):
    monkeypatch.setattr(get_settings(), "chat_per_minute", 2)
    ask = {"messages": [{"role": "user", "content": "What first?"}]}
    path, h = f"{API}/app/ml/advisor/chat", world.h(world.advisor)
    assert [client.post(path, headers=h, json=ask).status_code for _ in range(3)] == [200, 200, 429]
