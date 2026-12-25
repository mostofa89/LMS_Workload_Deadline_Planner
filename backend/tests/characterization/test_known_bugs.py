"""Bugs found while recording the current behaviour. Each test states what happens today, not what should.

Fix them in `fix:` commits, never during a refactoring, and update the test in the same commit.
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from app.models import Institution, Role, Term, User
from tests.characterization.conftest import PASSWORD, answer


def test_granting_a_role_that_does_not_exist_creates_it_for_every_institution(api, account, db, db_factory):
    admin, sam = account("admin", "admin"), account("sam", "student")
    grant = api(admin, "POST", f"/auth/admin/users/{sam.id}/roles", json={"role_key": "techer", "scope_type": "self"})
    assert grant.status_code == 201 and grant.json()["role_name"] == "Techer"

    # Creating a user has the same hole, and a registrar may do that.
    new = {"email": "new@example.com", "full_name": "New User", "role_key": "studnet"}
    assert api(account("rita", "registrar"), "POST", "/auth/admin/users", json=new).status_code == 201

    with db_factory() as fresh:
        made = fresh.scalars(select(Role).where(Role.key.in_(["techer", "studnet"]))).unique().all()
        assert [(r.is_system, r.institution_id) for r in made] == [(True, None), (True, None)]

    other = Institution(name="Other University")
    db.add(other)
    db.commit()
    elsewhere = api(account("far", "admin", tenant=other.id), "GET", "/auth/admin/roles").json()
    assert {"techer", "studnet"} <= {r["key"] for r in elsewhere}


def test_a_refused_refresh_leaves_the_dead_cookies(api, clock, person):
    person("sam")
    api(None, "POST", "/auth/login", json={"email": "sam@example.com", "password": PASSWORD})
    clock.tick(days=7)
    refused = api(None, "POST", "/auth/refresh", headers={"X-CSRF-Token": api.client.cookies["lms_csrf"]})
    assert answer(refused) == (401, "SESSION_EXPIRED")
    assert "set-cookie" not in refused.headers


def test_any_text_is_accepted_as_a_time_zone_and_some_break_the_heatmap(api, person):
    admin = person("admin", "admin")
    new = {"email": "new@example.com", "full_name": "New User", "timezone": "../UTC"}
    assert api(admin, "POST", "/auth/admin/users", json=new).json()["timezone"] == "../UTC"
    crash = api(person("sam", timezone="../UTC"), "GET", "/workload/heatmap")
    assert (crash.status_code, crash.text) == (500, "Internal Server Error")  # plain text, not JSON
    assert api(person("ann", timezone="Nope/Zone"), "GET", "/workload/heatmap").status_code == 200


def test_the_term_view_uses_utc_while_the_heatmap_uses_the_users_day(api, course, db, clock):
    db.get(User, course.alice.id).timezone = "Pacific/Kiritimati"  # 14 hours ahead of UTC
    today_there = (clock.now + timedelta(hours=14)).date()
    clock.tick(hours=2)  # 11:00 UTC on the 11th, 01:00 on the 12th there
    term = db.get(Term, course.term)
    term.end_date = today_there
    db.add(Term(institution_id=term.institution_id, code="NEXT", name="Next", start_date=today_there + timedelta(days=1),
                end_date=today_there + timedelta(days=30)))
    db.commit()
    from tests.characterization.test_feature12_heatmap import login_again

    headers = login_again(course.alice, db)
    assert (today_there + timedelta(days=1)).isoformat() == "2026-03-12"
    assert api(None, "GET", "/workload/term", headers=headers).json()["term"]["code"] == "T"  # ended yesterday there


def test_wrong_password_when_removing_two_step_looks_like_an_ended_session(api, person):
    body = {"password": "wrong", "code": "000000"}
    assert answer(api(person("sam"), "POST", "/auth/mfa/totp/remove", json=body)) == (401, "INVALID_CREDENTIALS")


def test_an_administrator_without_an_institution_gets_a_401_for_a_new_key(api, account, db):
    boss = account("boss", "superadmin")
    db.get(User, boss.id).institution_id = None
    db.commit()
    assert answer(api(boss, "POST", "/auth/registration-keys", json={"role_key": "student"})) == (401, "NOT_AUTHENTICATED")


def test_three_error_formats(api, account):
    sam = account("sam", "student")
    assert api(sam, "GET", "/auth/admin/users").json() == {
        "error": "You do not have permission to perform this action.", "code": "PERMISSION_DENIED"}
    assert api(sam, "GET", "/nope").json() == {"detail": "Not Found"}
    assert api(sam, "PUT", "/auth/me").json() == {"detail": "Method Not Allowed"}
    assert [d["loc"] for d in api(sam, "POST", "/auth/login", json={}).json()["detail"]] == [["body", "email"], ["body", "password"]]
