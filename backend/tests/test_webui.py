"""Web-UI contract (/api/v1/app/*): every screen route, every role, plus the auth and permission rules
the WorkloadHub brief adds (no X-Role trust, 401 vs 403, dev-only demo sign-in, permission overrides)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.config import Settings, get_settings
from app.controllers.permissions import UI_PERMISSION_KEYS
from app.main import app

ROLES = [
    "student",
    "instructor",
    "ta",
    "coordinator",
    "dept_head",
    "advisor",
    "guardian",
    "registrar",
    "admin",
    "superadmin",
    "helpdesk",
]
GET_ROUTES = sorted(
    k for k, v in app.openapi()["paths"].items() if k.startswith("/api/v1/app/") and "get" in v and "{" not in k
)

# Screens each role must be able to load (200); everything else must be a clean 200 or 403/404.
MUST_LOAD = {
    "student": [
        "courses",
        "assignments",
        "calendar-events",
        "workload/cells",
        "workload/monthly",
        "study-blocks",
        "timer-sessions",
        "extensions",
        "kanban/tasks",
        "discussions",
        "notifications",
        "semester",
        "family-invites",
    ],
    "instructor": [
        "courses",
        "assessments",
        "grading-queue",
        "students-at-risk",
        "analytics/submissions",
        "instructor-workload",
        "extensions",
    ],
    "ta": ["courses", "grading-queue", "discussions"],
    "coordinator": ["coordinator/heatmap", "coordinator/deadline-distribution", "deadline-swaps", "workload/clashes"],
    "dept_head": ["analytics/department", "instructor-workload", "analytics/submissions"],
    "advisor": ["advisees", "advisees/extensions", "students-at-risk"],
    "guardian": ["parent/summary", "notifications"],
    "registrar": ["exams", "terms"],
    "admin": [
        "users",
        "registration-keys",
        "role-permissions",
        "system-thresholds",
        "audit-logs",
        "admin/overview",
        "ml/models",
    ],
    "superadmin": ["users", "role-permissions", "admin/overview"],
    "helpdesk": ["tickets", "audit-logs"],
}
MUST_DENY = {
    "student": [
        "users",
        "registration-keys",
        "audit-logs",
        "grading-queue/x",
        "exams",
        "admin/overview",
        "role-permissions",
        "system-thresholds",
        "parent/summary",
        "advisees",
    ],
    "guardian": ["courses/x", "users", "exams", "advisees", "study-blocks"],
    "instructor": ["users", "exams", "study-blocks", "admin/overview", "parent/summary"],
    "helpdesk": ["users", "registration-keys", "role-permissions"],
}


@pytest.mark.parametrize("role", ROLES)
def test_every_screen_route_answers_cleanly_for_every_role(client, world, role):  # type: ignore[no-untyped-def]
    world.link(fields=["deadlines", "workload_level", "submission_status"])
    h = world.h(getattr(world, role))
    codes = {}
    for path in GET_ROUTES:
        r = client.get(path, headers=h)
        codes[path[12:]] = r.status_code
        assert r.status_code in (200, 403, 404), (role, path, r.status_code, r.text[:300])
    for path in MUST_LOAD.get(role, []):
        assert codes[path] == 200, (role, path, codes[path])
    for path in MUST_DENY.get(role, []):
        if path.endswith("/x"):
            continue
        assert codes[path] == 403, (role, path, codes[path])


def test_screens_need_a_token_and_never_trust_x_role(client, world):  # type: ignore[no-untyped-def]
    assert client.get("/api/v1/app/courses").status_code == 401
    assert client.get("/api/v1/app/users", headers={"X-Role": "admin"}).status_code == 401
    h = {**world.h(world.student), "X-Role": "admin"}
    assert client.get("/api/v1/app/users", headers=h).status_code == 403
    assert client.get("/api/v1/app/me", headers=h).json()["user"]["role"] == "student"


def test_me_returns_profile_permissions_and_permission_driven_nav(client, world):  # type: ignore[no-untyped-def]
    body = client.get("/api/v1/app/me", headers=world.h(world.instructor)).json()
    assert body["user"]["role"] == "instructor" and body["user"]["roleName"] == "Instructor"
    assert set(body["permissions"]) == set(UI_PERMISSION_KEYS)
    assert body["permissions"]["grading.grade"] and not body["permissions"]["users.access"]
    hrefs = [i["href"] for g in body["nav"] for i in g["items"]]
    assert "/instructor" in hrefs and "/users" not in hrefs
    admin = client.get("/api/v1/app/me", headers=world.h(world.superadmin)).json()
    assert admin["user"]["role"] == "superadmin" and "/users" in [i["href"] for g in admin["nav"] for i in g["items"]]


def test_demo_sign_in_is_off_by_default_and_refused_in_production(client, monkeypatch):  # type: ignore[no-untyped-def]
    assert client.get("/api/v1/auth/demo-mode").json() == {"enabled": False, "roles": []}
    assert client.post("/api/v1/auth/demo-token", json={"role": "student"}).status_code == 404
    monkeypatch.setattr(get_settings(), "demo_mode", True)
    assert client.get("/api/v1/auth/demo-mode").json()["enabled"] is True
    # Enabled, but the demo institution isn't loaded in the test database: still no session.
    assert client.post("/api/v1/auth/demo-token", json={"role": "student"}).status_code == 404
    strong = "x" * 40 + "0123456789"
    with pytest.raises(ValidationError, match="LMS_DEMO_MODE"):
        Settings(env="production", demo_mode=True, jwt_secret=strong, token_pepper=strong, encryption_key=strong)


def test_role_permission_override_changes_access_on_the_next_request(client, world):  # type: ignore[no-untyped-def]
    ta, admin = world.h(world.instructor), world.h(world.admin)
    assert client.get("/api/v1/app/me", headers=ta).json()["permissions"]["grading.grade"] is True
    r = client.put("/api/v1/app/permissions/instructor", headers=admin, json={"overrides": {"grading.grade": False}})
    assert r.status_code == 200, r.text
    assert r.json()["permissions"]["grading.grade"] is False
    assert "submission.grade" not in r.json()["capabilities"]
    assert client.get("/api/v1/app/me", headers=ta).json()["permissions"]["grading.grade"] is False
    rows = client.get("/api/v1/app/grading-queue", headers=ta).json()
    assert all(not x["canGrade"] for x in rows)
    logs = client.get("/api/v1/app/audit-logs", headers=admin).json()
    assert any(x["action"] == "access.role_permissions_changed" for x in logs)
    # Core access can't be switched off, unknown keys are rejected.
    bad = client.put("/api/v1/app/permissions/student", headers=admin, json={"overrides": {"courses.access": False}})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "CORE_PERMISSION"
    bad = client.put("/api/v1/app/permissions/student", headers=admin, json={"overrides": {"root.access": True}})
    assert bad.status_code == 422


def test_only_a_super_administrator_changes_administrator_permissions(client, world):  # type: ignore[no-untyped-def]
    body = {"overrides": {"ml.access": False}}
    r = client.put("/api/v1/app/permissions/admin", headers=world.h(world.admin), json=body)
    assert r.status_code == 403 and r.json()["error"]["code"] == "ESCALATION_DENIED"
    r = client.put("/api/v1/app/permissions/admin", headers=world.h(world.superadmin), json=body)
    assert r.status_code == 200 and r.json()["permissions"]["ml.access"] is False
    assert client.get("/api/v1/app/permissions/admin", headers=world.h(world.instructor)).status_code == 403


def test_registration_key_is_shown_once_and_admin_keys_need_superadmin(client, world):  # type: ignore[no-untyped-def]
    admin = world.h(world.admin)
    k = client.post("/api/v1/app/registration-keys", headers=admin, json={"role": "instructor", "note": "New hire"})
    assert k.status_code == 201 and k.json()["shownOnce"] and "•" not in k.json()["key"]
    listed = client.get("/api/v1/app/registration-keys", headers=admin).json()
    assert all(x["key"].startswith("••••") for x in listed)
    kid = k.json()["id"]
    assert client.delete(f"/api/v1/app/registration-keys/{kid}", headers=admin).status_code == 409
    assert client.post(f"/api/v1/app/registration-keys/{kid}/revoke", headers=admin).json()["status"] == "revoked"
    assert client.delete(f"/api/v1/app/registration-keys/{kid}", headers=admin).json() == {"deleted": True}
    r = client.post("/api/v1/app/registration-keys", headers=admin, json={"role": "admin"})
    assert r.status_code == 403
    assert (
        client.post(
            "/api/v1/app/registration-keys", headers=world.h(world.superadmin), json={"role": "admin"}
        ).status_code
        == 201
    )


def test_direct_messages_are_private_to_members(client, world):  # type: ignore[no-untyped-def]
    st = world.h(world.student)
    people = client.get("/api/v1/app/directory", headers=st).json()
    assert str(world.instructor.id) in {p["id"] for p in people}
    assert str(world.other_student.id) not in {p["id"] for p in people}  # students can't message other students
    c = client.post(
        "/api/v1/app/conversations",
        headers=st,
        json={"recipientIds": [str(world.instructor.id)], "subject": "Lab", "body": "Is the lab open?"},
    )
    assert c.status_code == 201, c.text
    cid = c.json()["id"]
    inbox = client.get("/api/v1/app/conversations", headers=world.h(world.instructor)).json()
    assert inbox[0]["unread"] == 1 and inbox[0]["lastMessage"] == "Is the lab open?"
    assert (
        client.get(f"/api/v1/app/conversations/{cid}/messages", headers=world.h(world.other_student)).status_code == 404
    )
    bad = client.post(
        "/api/v1/app/conversations", headers=st, json={"recipientIds": [str(world.other_student.id)], "body": "hi"}
    )
    assert bad.status_code == 422


def test_submit_and_grade_through_the_screen_routes(client, world, db):  # type: ignore[no-untyped-def]
    from datetime import timedelta

    from app.utils import utcnow
    from tests.factories import make_assessment

    a = make_assessment(db, world.s1, due=utcnow() + timedelta(days=3))
    a.submission_type = "text"
    db.flush()
    st = world.h(world.student)
    mine = {x["id"]: x for x in client.get("/api/v1/app/assignments", headers=st).json()}
    assert mine[str(a.id)]["status"] == "pending"
    sub = client.post(f"/api/v1/app/assignments/{a.id}/submit", headers=st, json={"note": "My answer"})
    assert sub.status_code == 201, sub.text
    sid = sub.json()["id"]
    assert client.post(f"/api/v1/app/grading-queue/{sid}/grade", headers=st, json={"marks": 90}).status_code == 403
    g = client.post(
        f"/api/v1/app/grading-queue/{sid}/grade",
        headers=world.h(world.instructor),
        json={"marks": 88, "feedback": "Good"},
    )
    assert g.status_code == 200 and g.json()["status"] == "graded"
    assert client.get(f"/api/v1/app/assignments/{a.id}", headers=st).json()["status"] == "graded"
    # A student outside the section can't see it.
    assert client.get(f"/api/v1/app/assignments/{a.id}", headers=world.h(world.other_student)).status_code == 404


def test_ml_predictions_carry_provenance_and_stay_within_role(client, world):  # type: ignore[no-untyped-def]
    r = client.get("/api/v1/app/ml/student", headers=world.h(world.student))
    assert r.status_code == 200
    body = r.json()
    assert body["model"]["method"] in ("ml", "rule_fallback") and "disclaimer" in body["predictions"]
    assert {"overallMissRisk", "riskBand", "assignmentsAtRisk"} <= set(body["predictions"])
    assert client.get("/api/v1/app/ml/admin", headers=world.h(world.student)).status_code == 403
    assert client.get("/api/v1/app/ml/nobody", headers=world.h(world.student)).status_code == 404
    assert client.post("/api/v1/app/ml/retrain", headers=world.h(world.student)).status_code == 403
    models = client.get("/api/v1/app/ml/models", headers=world.h(world.admin)).json()
    assert {"deadline_miss", "clash_day", "course_performance", "ticket_load", "resolution_time"} <= {
        m["task"] for m in models
    }


def test_new_model_families_pass_their_gates_on_held_out_data():
    from app.controllers import ml

    for task, n in [
        ("deadline_miss", 2000),
        ("clash_day", 2000),
        ("course_performance", 2000),
        ("ticket_load", 730),
        ("resolution_time", 2000),
    ]:
        frame = {
            "deadline_miss": ml.deadline_miss_frame,
            "clash_day": ml.clash_day_frame,
            "course_performance": ml.course_performance_frame,
            "ticket_load": ml.ticket_load_frame,
            "resolution_time": ml.resolution_time_frame,
        }[task](n, 7)
        assert (frame["data_label"] == "synthetic").all()
        res = ml.TRAINERS[task](frame, seed=7, fast=True)
        assert ml.gate_failures(task, res.metrics) == [], (task, res.metrics)
        assert res.test_rows > 0 and res.train_rows > res.test_rows


def test_ticket_forecast_is_validated_forward_in_time():
    from app.controllers import ml

    frame = ml.ticket_load_frame(730, 7)
    res = ml.TRAINERS["ticket_load"](frame, seed=7, fast=True)
    # Every training day precedes every test day.
    assert res.X_train["day_index"].max() < res.X_test["day_index"].min()


def test_teaching_assistant_grading_prediction_without_risk_scope(client, world):
    # TAs grade but can't read early-warning names: the forecast still loads, with no at-risk list.
    r = client.get("/api/v1/app/ml/teaching_assistant", headers=world.h(world.ta))
    assert r.status_code == 200, r.text
    preds = r.json()["predictions"]
    assert "gradingQueue" in preds and preds["atRiskStudents"] == []


# F12 month heatmaps: course x Jan..Dec for the current calendar year
def test_monthly_heatmaps_count_work_in_the_month_it_is_due(client, world, db):  # type: ignore[no-untyped-def]
    from tests.test_platform import make_assessment

    API = "/api/v1"  # noqa: N806
    a = make_assessment(db, world.s1)
    month = a.due_at.astimezone().month - 1
    r = client.get(f"{API}/app/workload/monthly", headers=world.h(world.student))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["year"] == a.due_at.year and body["students"] == 1
    row = next(x for x in body["rows"] if x["deadlines"][month] >= 1)
    assert len(row["hours"]) == 12 and len(row["deadlines"]) == 12
    assert row["hours"][month] > 0 and sum(row["deadlines"]) >= 1

    r = client.get(f"{API}/app/coordinator/heatmap", headers=world.h(world.coordinator))
    assert r.status_code == 200, r.text
    rows = r.json()
    assert rows and all(len(x["months"]) == 12 and len(x["days"]) == 7 and x["year"] == a.due_at.year for x in rows)
    assert sum(x["months"][month] for x in rows) >= 1
