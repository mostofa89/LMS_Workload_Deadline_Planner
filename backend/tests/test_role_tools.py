"""Who may hand out which role, and the lists the web app needs to manage roles, families and settings."""

from __future__ import annotations

import pytest

from app.models import Institution

AUTH = "/api/v1/auth"
WARNING = "/api/v1/workload/early-warning"


@pytest.fixture
def call(client):
    def send(who, method, path, **options):
        return client.request(method, path, headers=who.headers, **options)

    return send


def test_a_role_can_be_found_and_removed(call, account, course):
    path = f"{AUTH}/admin/users/{course.alice.id}/roles"
    grant = {"role_key": "teaching_assistant", "scope_type": "section", "scope_id": str(course.section)}
    assert call(course.admin, "POST", path, json=grant).status_code == 201
    grants = call(course.admin, "GET", path).json()
    assert [(g["role_key"], g["scope_type"], g["scope_id"]) for g in grants] == [
        ("student", "self", None), ("teaching_assistant", "section", str(course.section))]
    assert call(course.admin, "DELETE", f"{path}/{grants[1]['id']}").status_code == 204
    assert [g["role_key"] for g in call(course.admin, "GET", path).json()] == ["student"]
    assert call(account("rita", "registrar"), "GET", path).status_code == 403


def test_scopes_and_grants_stay_inside_the_institution(call, account, course, db):
    other = Institution(name="Other University")
    db.add(other)
    db.commit()
    scopes = call(course.admin, "GET", f"{AUTH}/admin/scopes").json()
    assert [s["name"] for s in scopes["departments"]] == ["D · Dept"]
    assert [s["name"] for s in scopes["programs"]] == ["P · Program"]
    assert [s["name"] for s in scopes["sections"]] == ["CS · section A · T", "CS · section B · T"]
    assert scopes["departments"][0]["id"] == str(course.department)
    far = account("far", "admin", tenant=other.id)
    assert call(far, "GET", f"{AUTH}/admin/scopes").json() == {"departments": [], "programs": [], "sections": []}
    assert call(far, "GET", f"{AUTH}/admin/users/{course.alice.id}/roles").status_code == 404
    assert call(account("rita", "registrar"), "GET", f"{AUTH}/admin/scopes").status_code == 200
    assert call(course.alice, "GET", f"{AUTH}/admin/scopes").status_code == 403


def test_family_shows_both_sides_of_a_link(client, call, account, db):
    sam, other = account("sam", "student"), account("other", "student")
    invite = call(sam, "POST", f"{AUTH}/guardian-invites",
                  json={"relation": "Mother", "permitted_fields": ["early_warning"]}).json()
    signup = {"account_type": "parent", "full_name": "Mina Khan", "email": "mina@example.com",
              "password": "Correct-Horse-42", "guardian_code": invite["code"]}
    assert client.post(f"{AUTH}/signup", json=signup).status_code == 202
    [link] = call(sam, "GET", f"{AUTH}/family").json()
    assert (link["name"], link["person_is"], link["relation"]) == ("Mina Khan", "guardian", "Mother")
    assert link["permitted_fields"] == ["early_warning"]
    assert call(other, "GET", f"{AUTH}/family").json() == []
    assert call(sam, "DELETE", f"{AUTH}/guardian-links/{link['id']}").status_code == 204
    assert call(sam, "GET", f"{AUTH}/family").json() == []


def test_institution_settings_can_be_read(call, account):
    admin, path = account("admin", "admin"), f"{AUTH}/admin/institution/settings"
    assert call(admin, "GET", path).json()["workload.spread_days"] == 7
    assert call(admin, "PATCH", path, json={"settings": {"workload.spread_days": 5}}).status_code == 200
    settings = call(admin, "GET", path).json()
    assert (settings["workload.spread_days"], settings["clash.window_hours"], settings["timezone"]) == (5, 24, "UTC")
    assert call(account("sam", "student"), "GET", path).status_code == 403


def test_active_advisor_links_are_listed(call, account, db):
    admin, ann, sam = account("admin", "admin"), account("ann", "advisor"), account("sam", "student")
    link = {"advisor_id": str(ann.id), "student_id": str(sam.id)}
    call(admin, "PUT", f"{WARNING}/assignments", json={**link, "active": True})
    assert call(admin, "GET", f"{WARNING}/assignments").json() == [link]
    assert call(ann, "GET", f"{WARNING}/assignments").status_code == 403
    other = Institution(name="Other University")
    db.add(other)
    db.commit()
    assert call(account("far", "admin", tenant=other.id), "GET", f"{WARNING}/assignments").json() == []
    call(admin, "PUT", f"{WARNING}/assignments", json={**link, "active": False})
    assert call(admin, "GET", f"{WARNING}/assignments").json() == []
