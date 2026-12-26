"""Feature 22: real bundled models, evidence quality and visibility boundaries."""
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.controllers import controls
from app.controllers.security import SYSTEM_ROLES
from app.database import utcnow
from app.models import GuardianLink, Institution, RoleWorkload, UserPreferences

BASE = "/api/v1/workload/early-warning"
STUDENTS = BASE + "/students"
SNAPSHOT = dict(overdue=3, completed=10, completed_late=10, planned_hours=40,
                available_hours=20, blocked=3, due_in_48h=5)


@pytest.mark.parametrize("role", sorted(SYSTEM_ROLES))
def test_private_workload_for_each_role(client, account, role):
    actor = account("owner", role)
    peer = account("other", role)
    path = BASE + "/me"
    assert client.get(path, headers=actor.headers).json()[0]["score"] is None
    result = client.put(f"{path}/{role}", headers=actor.headers, json=SNAPSHOT)
    assert result.status_code == 200, result.text
    data = result.json()
    assert data["role"] == role and data["scoring_method"] == "xgboost_policy"
    assert data["level"] == "High" and 95 <= data["score"] <= 100
    assert {r["signal"] for r in data["reasons"]} == set(controls.WORKLOAD_SIGNALS)
    assert client.get(path, headers=actor.headers).json()[0]["snapshot"] == SNAPSHOT
    assert client.get(path, headers=peer.headers).json()[0]["snapshot"] is None


def test_invalid_or_expired_workload(client, account, db):
    actor = account("owner", "student")
    path = BASE + "/me"
    assert client.put(path + "/admin", headers=actor.headers, json=SNAPSHOT).status_code == 403
    invalid = dict(SNAPSHOT, completed_late=11)
    assert client.put(path + "/student", headers=actor.headers, json=invalid).status_code == 422
    assert client.put(path + "/student", headers=actor.headers, json=SNAPSHOT).status_code == 200
    db.scalar(select(RoleWorkload)).updated_at = utcnow() - timedelta(days=8)
    db.commit()
    assert client.get(path, headers=actor.headers).json()[0]["scoring_method"] == "unscored"


@pytest.mark.parametrize("score,level", [(None, None), (0, "Low"), (29, "Low"), (30, "Medium"),
                                         (59, "Medium"), (60, "High"), (100, "High")])
def test_level_boundaries(score, level):
    assert controls._warning_level(score) == level


def test_model_fallback(monkeypatch):
    monkeypatch.setattr(controls, "_load_risk_model", lambda *args: None)
    assert controls.predict_risk((2, 1, 1, 1, 2), None, 42, complete=True) == (
        100, "rules", (30, 20, 15, 20, 15))
    assert controls.predict_workload_risk((0, 0, 0, 0, 0))[:2] == (0, "rules")


def test_progress_import_scoring_and_stale_updates(client, course):
    course.sync(course.task("First", -14), course.task("Second", -7), course.task("Third", -6))
    now = utcnow() - timedelta(minutes=1)
    rows = [dict(student_email=course.alice.email, course_code="CS", external_id=title,
                 observed_at=now.isoformat(), submission_status="not_submitted",
                 extension_requests=1, tracked_hours=0, grade_percent=grade)
            for title, grade in [("First", 90), ("Second", 60), ("Third", 40)]]
    rows[-1].update(submission_status="submitted", submitted_at=(now - timedelta(hours=1)).isoformat())
    body = {"term_id": course.term, "observations": rows}
    path = BASE + "/import"
    assert client.post(path, headers=course.alice.headers, json=body).status_code == 403
    for _ in range(2):
        result = client.post(path, headers=course.admin.headers, json=body)
        assert result.status_code == 200, result.text
    response = client.get(STUDENTS, headers=course.alice.headers, params={"level": "High"})
    assert response.headers["cache-control"] == "private, no-store"
    assert response.json()["total"] == 1
    warning = response.json()["students"][0]
    assert warning["scoring_method"] == "xgboost_policy"
    assert warning["score"] >= 95 and warning["suggested_actions"]
    assert {r["signal"] for r in warning["reasons"]} == set(controls.RISK_SIGNALS)
    assert "grade_percent" not in response.text and "tracked_hours" not in response.text
    rows[0]["observed_at"] = (now - timedelta(hours=2)).isoformat()
    assert client.post(path, headers=course.admin.headers, json=body).status_code == 409
    assert client.get(STUDENTS, headers=course.bob.headers).json()["students"][0]["score"] is None


def test_no_false_miss_before_extended_deadline(client, course):
    course.sync(course.task("Project", -3))
    row = dict(student_email=course.alice.email, course_code="CS", external_id="Project",
               observed_at=utcnow().isoformat(), submission_status="not_submitted",
               extended_due_at=(utcnow() + timedelta(days=1)).isoformat())
    body = {"term_id": course.term, "observations": [row]}
    assert client.post(BASE + "/import", headers=course.admin.headers, json=body).status_code == 200
    assert client.get(STUDENTS, headers=course.alice.headers).json()["students"][0]["score"] is None


def test_advisor_assignment_and_privacy(client, course, account, db):
    advisor = account("advisor", "advisor")
    path = STUDENTS + "/" + str(course.alice.id)
    assignment = dict(advisor_id=str(advisor.id), student_id=str(course.alice.id), active=True)
    assert client.get(path, headers=advisor.headers).status_code == 404
    assert client.put(BASE + "/assignments", headers=advisor.headers, json=assignment).status_code == 403
    assert client.put(BASE + "/assignments", headers=course.admin.headers, json=assignment).status_code == 200
    assert client.get(path, headers=advisor.headers).status_code == 200
    prefs = UserPreferences(user_id=course.alice.id, advisor_visibility="hidden")
    db.add(prefs)
    db.commit()
    assert client.get(path, headers=advisor.headers).status_code == 404
    prefs.advisor_visibility = "aggregate"
    db.commit()
    assignment["active"] = False
    assert client.put(BASE + "/assignments", headers=course.admin.headers, json=assignment).status_code == 200
    assert client.get(path, headers=advisor.headers).status_code == 404


@pytest.mark.parametrize("role", ["support", "registrar", "exam_controller", "admin", "superadmin"])
def test_explicit_sharing_and_revocation(client, account, course, role):
    viewer = account("recipient", role)
    path = STUDENTS + "/" + str(course.alice.id)
    assert client.get(path, headers=viewer.headers).status_code == 404
    result = client.put(BASE + "/shares", headers=course.alice.headers,
                        json={"role": role, "viewer_email": viewer.email})
    assert result.status_code == 200, result.text
    revoke = BASE + "/shares/" + result.json()[0]["grant_id"]
    assert client.get(path, headers=viewer.headers).status_code == 200
    assert client.get(STUDENTS, headers=viewer.headers).json()["total"] == 1
    assert client.delete(revoke, headers=course.bob.headers).status_code == 404
    assert client.delete(revoke, headers=course.alice.headers).status_code == 200
    assert client.get(path, headers=viewer.headers).status_code == 404


def test_guardian_needs_consent_and_specific_permission(client, db, account, course):
    parent = account("guardian", "parent")
    link = GuardianLink(guardian_id=parent.id, student_id=course.alice.id, status="active",
                        student_consented_at=utcnow(), verified_at=utcnow(), permitted_fields=[])
    db.add(link)
    db.commit()
    path = STUDENTS + "/" + str(course.alice.id)
    assert client.get(path, headers=parent.headers).status_code == 404
    link.permitted_fields = ["early_warning"]
    db.commit()
    assert client.get(path, headers=parent.headers).status_code == 200
    link.revoked_at = utcnow()
    db.commit()
    assert client.get(path, headers=parent.headers).status_code == 404


@pytest.mark.parametrize("role,scope,total", [("instructor", "section", 2), ("teaching_assistant", "section", 2),
                                               ("coordinator", "program", 3), ("department_head", "department", 3)])
def test_scoped_student_list(client, account, course, role, scope, total):
    viewer = account("viewer", role, getattr(course, scope))
    result = client.get(STUDENTS, headers=viewer.headers, params={"limit": 1}).json()
    assert result["total"] == total and len(result["students"]) == 1


def test_cross_institution_sharing_denied(client, account, course, db):
    other = Institution(name="Other university")
    db.add(other)
    db.commit()
    viewer = account("remote", "support", tenant=other.id)
    assert client.put(BASE + "/shares", headers=course.alice.headers,
                      json={"role": "support", "viewer_email": viewer.email}).status_code == 400
    assert client.get(STUDENTS, headers=viewer.headers).json()["total"] == 0


def test_outcome_model_is_tenant_and_window_specific(tmp_path, monkeypatch):
    """Exercise training and inference with synthetic labels, without touching bundled files."""
    source = tmp_path / "history.csv"
    source.write_text(",".join((*controls.RISK_SIGNALS, "missed_next_14d")) + "\n"
                      + "0,0,0,0,0,0\n3,1,1,1,2,1\n" * 16, encoding="utf-8")
    monkeypatch.setenv("RISK_MODEL_DIR", str(tmp_path))
    controls.train_risk_policy(source, tmp_path / "local.ubj")
    high = (3, 1, 1, 1, 2)
    low = (0, 0, 0, 0, 0)
    score, method, _ = controls.predict_risk(high, "local", 42, complete=True)
    assert method == "xgboost_outcomes"
    assert score > controls.predict_risk(low, "local", 42, complete=True)[0]
    for tenant, days, complete in [("remote", 42, True), ("local", 14, True), ("local", 42, False)]:
        assert controls.predict_risk(high, tenant, days, complete=complete)[1] == "xgboost_policy"
