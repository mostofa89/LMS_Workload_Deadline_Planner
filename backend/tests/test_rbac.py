"""RBAC-*: roles x capabilities x data scope, allowed AND denied paths."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.controllers.permissions import CAPABILITIES, SYSTEM_ROLES, render_matrix_markdown
from app.models.models import AuditEvent
from app.utils import utcnow
from tests.factories import make_assessment, request_extension

API = "/api/v1"


def new_assessment(section_id, **kw):
    due = (utcnow() + timedelta(days=10)).isoformat()
    return {
        "section_id": str(section_id),
        "kind": "assignment",
        "title": "Lab report",
        "due_at": due,
        "weight": 5,
        "estimated_effort_hours": 3,
        **kw,
    }


# RBAC-01 matrix integrity
def test_every_role_capability_is_in_catalog_and_matrix_renders():
    for spec in SYSTEM_ROLES.values():
        assert set(spec["caps"]) <= set(CAPABILITIES)
    md = render_matrix_markdown()
    assert md.count("\n|") >= len(CAPABILITIES)


# RBAC-02 assessment creation by scope
@pytest.mark.parametrize(
    "who,section,expected",
    [
        ("instructor", "s1", 201),  # assigned section
        ("instructor", "s2", 403),  # someone else's section
        ("instructor2", "s2", 201),
        ("student", "s1", 403),  # students never create
        ("dept_head", "s1", 403),  # aggregates only
        ("registrar", "s1", 403),
        ("support", "s1", 403),
        ("advisor", "s1", 403),
        ("parent", "s1", 403),
    ],
)
def test_create_assessment_scope(client, world, who, section, expected):
    r = client.post(
        f"{API}/assessments", headers=world.h(getattr(world, who)), json=new_assessment(getattr(world, section).id)
    )
    assert r.status_code == expected, r.text


# RBAC-03 TA limited to granted capabilities
def test_ta_is_narrowed_to_granted_capabilities(client, world, db):
    a = make_assessment(db, world.s1)
    h = world.h(world.ta)
    assert client.get(f"{API}/assessments/{a.id}", headers=h).status_code == 200
    assert client.get(f"{API}/assessments/{a.id}/submissions", headers=h).status_code == 200
    # TA role allows assessment.create in general, but this grant didn't include it.
    assert client.post(f"{API}/assessments", headers=h, json=new_assessment(world.s1.id)).status_code == 403
    sub_r = client.post(f"{API}/assessments/{a.id}/submission", headers=world.h(world.student), json={"body": "x"})
    r = client.post(f"{API}/submissions/{sub_r.json()['id']}/grade", headers=h, json={"raw_score": 50})
    assert r.status_code == 403


# RBAC-04 students: own data only, IDOR returns 404
def test_student_cannot_read_other_students_data(client, world, db):
    a = make_assessment(db, world.s1)
    s0, s1 = world.students[0], world.students[1]
    client.post(f"{API}/assessments/{a.id}/submission", headers=world.h(s0), json={"body": "mine"})
    ext = request_extension(client, world.h(s0), a, "Family emergency this week", a.due_at + timedelta(days=2)).json()
    h1 = world.h(s1)
    assert client.get(f"{API}/extensions/{ext['id']}", headers=h1).status_code == 404
    assert client.get(f"{API}/assessments/{a.id}/submissions", headers=h1).status_code == 403
    assert client.get(f"{API}/workload/students/{s0.id}/heatmap", headers=h1).status_code == 403
    assert client.get(f"{API}/sections/{world.s1.id}/roster", headers=h1).status_code == 403


def test_student_does_not_see_unenrolled_or_draft_assessments(client, world, db):
    draft = make_assessment(db, world.s1, state="draft")
    other = make_assessment(db, world.s3)
    h = world.h(world.student)
    assert client.get(f"{API}/assessments/{draft.id}", headers=h).status_code == 404
    assert client.get(f"{API}/assessments/{other.id}", headers=h).status_code == 404
    ids = {x["id"] for x in client.get(f"{API}/assessments", headers=h).json()["items"]}
    assert str(draft.id) not in ids and str(other.id) not in ids


# RBAC-05 department head: department aggregates, no student-level data
def test_department_head_aggregates_only(client, world, db):
    h = world.h(world.dept_head)
    assert client.get(f"{API}/workload/departments/{world.dept.id}/heatmap", headers=h).status_code == 200
    assert client.get(f"{API}/workload/departments/{world.dept2.id}/heatmap", headers=h).status_code == 403
    assert client.get(f"{API}/sections/{world.s1.id}/roster", headers=h).status_code == 403
    assert client.get(f"{API}/workload/students/{world.student.id}/heatmap", headers=h).status_code == 403
    assert client.get(f"{API}/analytics/overview", headers=h).status_code == 200
    r = client.post(
        f"{API}/reports",
        headers=h,
        json={"kind": "late_submissions", "file_format": "xlsx", "date_from": "2026-09-01", "date_to": "2026-12-31"},
    )
    assert r.status_code == 403


# RBAC-06 coordinator: program scope
def test_coordinator_program_scope(client, world):
    h = world.h(world.coordinator)
    assert client.get(f"{API}/workload/sections/{world.s1.id}/heatmap", headers=h).status_code == 200
    assert client.get(f"{API}/workload/sections/{world.s3.id}/heatmap", headers=h).status_code == 403


# RBAC-07 advisor: assigned students, detail only if the student allows
def test_advisor_detail_depends_on_student_privacy_setting(client, world, db):
    h = world.h(world.advisor)
    assert client.get(f"{API}/workload/students/{world.student.id}/heatmap", headers=h).status_code == 403
    pref_h = world.h(world.student)
    prefs = client.get(f"{API}/me/preferences", headers=pref_h).json()
    prefs["advisor_visibility"] = "detail"
    assert client.put(f"{API}/me/preferences", headers=pref_h, json=prefs).status_code == 200
    assert client.get(f"{API}/workload/students/{world.student.id}/heatmap", headers=h).status_code == 200
    # Not assigned => no access regardless
    assert client.get(f"{API}/workload/students/{world.students[3].id}/heatmap", headers=h).status_code == 403
    rows = client.get(f"{API}/advisor/students", headers=h).json()
    assert [r["student_id"] for r in rows] == [str(world.student.id)]
    assert db.scalar(select(AuditEvent).where(AuditEvent.action == "read.student_workload"))


# RBAC-08 guardian: verified + consented + active link only, read-only, field-limited
@pytest.mark.parametrize(
    "consent,verified,status,ok",
    [
        (True, True, "active", True),
        (False, True, "active", False),
        (True, False, "active", False),
        (True, True, "pending", False),
        (True, True, "revoked", False),
    ],
)
def test_guardian_link_states(client, world, consent, verified, status, ok):
    world.link(consent=consent, verified=verified, status=status, fields=["deadlines"])
    r = client.get(f"{API}/guardian/students/{world.student.id}", headers=world.h(world.guardian))
    assert (r.status_code == 200) is ok
    if ok:
        body = r.json()
        assert body["read_only"] and body["fields"] == ["deadlines"]
        assert body["workload_level"] is None and body["submission_status"] is None


def test_guardian_link_lifecycle_requires_consent_and_verification(client, world):
    admin = world.h(world.admin)
    link = client.post(
        f"{API}/guardian-links",
        headers=admin,
        json={
            "guardian_id": str(world.guardian.id),
            "student_id": str(world.student.id),
            "permitted_fields": ["deadlines", "workload_level"],
        },
    ).json()
    assert link["status"] == "pending"
    g = world.h(world.guardian)
    assert client.get(f"{API}/guardian/students/{world.student.id}", headers=g).status_code == 404
    assert client.post(f"{API}/guardian-links/{link['id']}/verify", headers=admin).json()["status"] == "pending"
    # Only the student can consent
    assert client.post(f"{API}/guardian-links/{link['id']}/consent", headers=g).status_code == 403
    r = client.post(f"{API}/guardian-links/{link['id']}/consent", headers=world.h(world.student))
    assert r.json()["status"] == "active"
    assert client.get(f"{API}/guardian/students/{world.student.id}", headers=g).status_code == 200
    # Student revokes; access ends
    client.post(f"{API}/guardian-links/{link['id']}/revoke", headers=world.h(world.student))
    assert client.get(f"{API}/guardian/students/{world.student.id}", headers=g).status_code == 404
    # Fields above the policy ceiling are refused
    r = client.post(
        f"{API}/guardian-links",
        headers=admin,
        json={
            "guardian_id": str(world.guardian.id),
            "student_id": str(world.students[1].id),
            "permitted_fields": ["grades"],
        },
    )
    assert r.status_code == 422


def test_guardian_cannot_write(client, world, db):
    world.link()
    a = make_assessment(db, world.s1)
    g = world.h(world.guardian)
    assert client.post(f"{API}/assessments/{a.id}/submission", headers=g, json={"body": "x"}).status_code == 404
    assert request_extension(client, g, a, "x" * 20, a.due_at + timedelta(days=1)).status_code == 404


# RBAC-09 helpdesk: read-only, redacted disputes
def test_helpdesk_reads_but_cannot_edit_and_sees_redacted_disputes(client, world, db):
    a = make_assessment(db, world.s1)
    s = world.h(world.student)
    ext = request_extension(client, s, a, "Hospitalised with a medical condition", a.due_at + timedelta(days=2)).json()
    client.post(
        f"{API}/extensions/{ext['id']}/decision",
        headers=world.h(world.instructor),
        json={"action": "reject", "comment": "Please provide documentation"},
    )
    client.post(f"{API}/extensions/{ext['id']}/dispute", headers=s, json={"comment": "I sent documents"})
    h = world.h(world.helpdesk)
    d = client.get(f"{API}/extensions/disputes", headers=h).json()["items"]
    assert len(d) == 1 and "medical" not in d[0]["reason"] and d[0]["file_ids"] == []
    assert client.get(f"{API}/users", headers=h, params={"q": "Student"}).status_code == 200
    assert (
        client.patch(f"{API}/assessments/{a.id}", headers=h, json={"expected_version": 1, "title": "x"}).status_code
        == 404
    )
    assert (
        client.post(
            f"{API}/extensions/{ext['id']}/decision", headers=h, json={"action": "approve", "comment": "override!"}
        ).status_code
        == 404
    )
    audit = client.get(f"{API}/audit", headers=h).json()["items"]
    assert audit and all(e["meta"] is None and e["ip"] is None for e in audit)


# RBAC-10 registrar
def test_registrar_can_archive_term_and_archived_term_is_read_only(client, world, db):
    a = make_assessment(db, world.s1)
    assert client.post(f"{API}/terms/{world.term.id}/archive", headers=world.h(world.instructor)).status_code == 403
    assert client.post(f"{API}/terms/{world.term.id}/archive", headers=world.h(world.registrar)).status_code == 200
    r = client.patch(
        f"{API}/assessments/{a.id}",
        headers=world.h(world.instructor),
        json={"expected_version": a.version, "title": "Edited"},
    )
    assert r.status_code == 409 and r.json()["error"]["code"] == "TERM_ARCHIVED"
    # Historical reporting is preserved
    assert client.get(f"{API}/assessments/{a.id}", headers=world.h(world.instructor)).status_code == 200


# RBAC-11 custom roles and grants: no escalation, no self-grant, audited
def test_custom_roles_cannot_escalate_and_changes_are_audited(client, world, db):
    admin = world.h(world.admin)
    r = client.post(
        f"{API}/roles",
        headers=admin,
        json={"key": "exam_reviewer", "name": "Exam reviewer", "capabilities": ["course.read", "audit.read"]},
    )
    assert r.status_code == 201
    r = client.post(
        f"{API}/roles",
        headers=admin,
        json={"key": "super_grader", "name": "Super grader", "capabilities": ["submission.grade"]},
    )
    assert r.status_code == 403  # admin doesn't hold submission.grade
    r = client.post(
        f"{API}/users/{world.admin.id}/roles",
        headers=admin,
        json={"role_key": "instructor", "scope_type": "section", "scope_id": str(world.s1.id)},
    )
    assert r.status_code == 403
    r = client.post(
        f"{API}/users/{world.registrar.id}/roles",
        headers=admin,
        json={"role_key": "exam_reviewer", "scope_type": "institution"},
    )
    assert r.status_code == 201
    assert db.scalar(select(AuditEvent).where(AuditEvent.action == "access.role_granted"))
    assert db.scalar(select(AuditEvent).where(AuditEvent.action == "access.role_created"))
    assert (
        client.post(
            f"{API}/roles",
            headers=world.h(world.instructor),
            json={"key": "x_role", "name": "X", "capabilities": ["course.read"]},
        ).status_code
        == 403
    )


def test_instructor_can_narrow_ta_but_not_assign_instructors(client, world):
    h = world.h(world.instructor)
    r = client.put(
        f"{API}/sections/{world.s1.id}/staff",
        headers=h,
        json={
            "user_id": str(world.ta.id),
            "role_key": "teaching_assistant",
            "granted_capabilities": ["course.read", "assessment.read", "submission.read", "submission.grade"],
        },
    )
    assert r.status_code == 200
    r = client.put(
        f"{API}/sections/{world.s1.id}/staff",
        headers=h,
        json={"user_id": str(world.instructor2.id), "role_key": "instructor"},
    )
    assert r.status_code == 403
    r = client.put(
        f"{API}/sections/{world.s1.id}/staff",
        headers=h,
        json={"user_id": str(world.ta.id), "role_key": "teaching_assistant", "granted_capabilities": ["config.manage"]},
    )
    assert r.status_code == 422


# RBAC-12 cross-institution: not visible (institution_id checks; not a tenant-isolation claim)
def test_other_institution_admin_cannot_reach_our_data(client, world, db):
    a = make_assessment(db, world.s1)
    h = world.h(world.foreign)
    assert client.get(f"{API}/assessments/{a.id}", headers=h).status_code == 404
    assert (
        client.patch(
            f"{API}/users/{world.student.id}/status",
            headers=h,
            json={"status": "disabled", "reason": "cross-tenant attempt"},
        ).status_code
        == 404
    )
    users = client.get(f"{API}/users", headers=h).json()["items"]
    assert all(u["email"] != world.student.email for u in users)


# RBAC-13 every protected route rejects anonymous callers
def test_all_non_auth_routes_require_authentication(client):
    from app.main import app

    open_paths = {
        "/api/v1/auth/login",
        "/api/v1/auth/refresh",
        "/api/v1/auth/session",  # landing page: reads the refresh cookie, returns only signed-in + role key
        "/api/v1/auth/logout",
        "/api/v1/auth/password-reset/request",
        "/api/v1/auth/password-reset/confirm",
        "/api/v1/auth/email-verification/confirm",
        "/api/v1/auth/email-verification/resend",
        "/api/v1/auth/signup",  # self sign-up (keys/codes checked inside)
        "/api/v1/auth/signup/options",  # institution names only
        "/api/v1/auth/sso/providers",
        "/api/v1/auth/demo-mode",  # whether demo sign-in is on (never in production)
        "/api/v1/auth/demo-token",  # 404 unless demo mode is on in development/test
        "/api/v1/auth/mfa/verify",
        "/api/v1/auth/mfa/send-code",
        "/api/v1/auth/mfa/enrollment/start",
        "/api/v1/auth/mfa/enrollment/confirm",
        "/api/v1/auth/sso/{provider}/callback",
        "/api/v1/auth/sso/{provider}/start",  # returns the provider's consent URL; 501 until configured
        "/api/v1/auth/signup/sso",  # needs a signed signup token from a completed provider sign-in
        "/api/v1/openapi.json",
        "/api/v1/docs",
        "/api/v1/docs/oauth2-redirect",
    }
    import uuid as _uuid

    checked = 0
    spec = app.openapi()
    for path, ops in spec["paths"].items():
        if path in open_paths:
            continue
        for method in ops:
            url = path
            for seg in [s for s in path.split("/") if s.startswith("{")]:
                url = url.replace(seg, "pause" if seg == "{action}" else str(_uuid.uuid4()))
            r = client.request(method.upper(), url)
            assert r.status_code in (401, 422), f"{method} {path} -> {r.status_code}"
            checked += 1
    assert checked > 100


# RBAC-14 delegated user management can't mint administrators: granting a role or issuing a
# registration key needs every administrator-only capability that role carries (ESCALATION_DENIED).
def test_delegated_user_manager_cannot_escalate(client, world, db):
    admin = world.h(world.admin)
    r = client.post(
        f"{API}/roles",
        headers=admin,
        json={
            "key": "user_manager",
            "name": "User manager",
            "capabilities": ["user.manage", "role.manage", "course.read"],
        },
    )
    assert r.status_code == 201
    r = client.post(
        f"{API}/users/{world.registrar.id}/roles",
        headers=admin,
        json={"role_key": "user_manager", "scope_type": "institution"},
    )
    assert r.status_code == 201
    db.expire_all()
    mgr = world.h(world.registrar)

    # Can't hand out administrator access, by grant or by registration key.
    r = client.post(
        f"{API}/users/{world.helpdesk.id}/roles",
        headers=mgr,
        json={"role_key": "admin", "scope_type": "institution"},
    )
    assert r.status_code == 403 and r.json()["error"]["code"] == "ESCALATION_DENIED"
    r = client.post(
        f"{API}/admin/registration-keys",
        headers=mgr,
        json={
            "role_key": "admin",
            "scope_type": "institution",
            "label": "x",
            "max_uses": 1,
            "expires_in_days": 1,
        },
    )
    assert r.status_code == 403 and r.json()["error"]["code"] == "ESCALATION_DENIED"
    # Ordinary staff keys still work for the delegate, and administrators are unaffected.
    r = client.post(
        f"{API}/admin/registration-keys",
        headers=mgr,
        json={
            "role_key": "advisor",
            "scope_type": "institution",
            "label": "advisors",
            "max_uses": 2,
            "expires_in_days": 3,
        },
    )
    assert r.status_code == 201
    # A plain administrator can't create administrators either; a super administrator can.
    r = client.post(
        f"{API}/admin/registration-keys",
        headers=admin,
        json={"role_key": "admin", "scope_type": "institution", "label": "x", "max_uses": 1, "expires_in_days": 1},
    )
    assert r.status_code == 403 and r.json()["error"]["code"] == "ESCALATION_DENIED"
    r = client.post(
        f"{API}/admin/registration-keys",
        headers=world.h(world.superadmin),
        json={
            "role_key": "admin",
            "scope_type": "institution",
            "label": "second admin",
            "max_uses": 1,
            "expires_in_days": 1,
        },
    )
    assert r.status_code == 201
