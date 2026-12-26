"""Workload, board, warning and worker paths the feature tests don't reach. Each test records what happens today."""

from __future__ import annotations

import csv
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select

from app import worker
from app.controllers import controls, risk_model
from app.models import (
    Assessment,
    Course,
    DeadlineScan,
    Department,
    Enrollment,
    Institution,
    Program,
    Role,
    Section,
    Term,
    User,
    UserPreferences,
    UserRole,
)
from tests.characterization.conftest import answer
from tests.characterization.test_feature12_heatmap import batch

BOARDS, CLASHES, HEATMAP, WARNING = "/workload/boards", "/workload/clashes", "/workload/heatmap", "/workload/early-warning"


# ---------------------------------------------------------------- import


def test_a_second_import_moves_and_renames(api, account):
    """The program moves to another department and the course to another program. Nothing is made twice."""
    admin = account("admin", "admin")
    account("sam", "student"), account("ann", "student")
    api(admin, "POST", "/workload/import", json=batch())
    other = batch() | {"department_code": " sci ", "department_name": "Science", "program_name": "Software engineering"}
    api(admin, "POST", "/workload/import", json=other)
    moved = batch() | {"program_code": "cs", "program_name": "Computing"}
    moved["courses"][0]["sections"][0]["cohort_code"] = "2026"
    api(admin, "POST", "/workload/import", json=moved)
    api.rows(Department, "id", "code", "name", "institution_id")
    api.rows(Program, "id", "code", "name", "department_id")
    api.rows(Course, "id", "code", "title", "program_id", "term_id", "institution_id", "created_at", "updated_at")
    api.rows(Section, "id", "code", "cohort_code", "created_at", "updated_at")
    api.rows(Assessment, "id", "external_id", "created_at", "updated_at")
    api.rows(Term, "id", "code", "created_at", "updated_at")
    api.check("gaps_import_moves")


def test_two_institutions_may_use_the_same_codes(api, account, db):
    other = Institution(name="Other University")
    db.add(other)
    db.commit()
    for name, tenant in (("admin", None), ("far", other.id)):
        body = batch()
        body["courses"][0]["sections"][0]["student_emails"] = []
        assert api(account(name, "admin", tenant=tenant), "POST", "/workload/import", json=body).status_code == 200
    for model in (Term, Department, Program, Course):
        assert len({row.institution_id for row in db.scalars(select(model))}) == 2


# ---------------------------------------------------------------- heatmap and clashes


def test_a_teacher_with_several_scopes(api, course, account, db):
    """Scopes add up. A section of another institution and an unknown one add nothing."""
    course.sync(course.task("Essay", 4, 14), course.task("Exam", 4, 7, "B"))
    other = Institution(name="Other University")
    db.add(other)
    db.commit()
    ines = account("ines", "instructor", uuid.uuid4())
    assert answer(api(ines, "GET", HEATMAP)) == (403, "PERMISSION_DENIED")
    role = db.scalar(select(Role.id).where(Role.key == "instructor"))
    for kind, scope in (("section", course.section), ("program", uuid.uuid4()), ("department", course.department)):
        db.add(UserRole(user_id=ines.id, role_id=role, scope_type=kind, scope_id=scope))
        db.commit()
        api(ines, "GET", f"{HEATMAP}?weeks=1")
    assert [call["body"].get("students") for call in api.calls[-3:]] == [2, 2, 3]
    far = account("far", "instructor", course.section, tenant=other.id)
    assert answer(api(far, "GET", HEATMAP)) == (403, "PERMISSION_DENIED")


def test_a_student_without_any_time(api, course, db):
    """No free hours: every hour of work is an overload, and no date is better than another."""
    db.add(UserPreferences(user_id=course.alice.id, daily_available_hours=0, available_hours_per_week=0))
    db.commit()
    course.sync(course.task("Exam", 9, 7, kind="exam"), course.task("Project", 9, 7, kind="project"))
    api(course.alice, "GET", CLASHES)
    api(course.alice, "GET", f"{HEATMAP}?weeks=2")
    api(course.admin, "GET", CLASHES)
    api.check("gaps_no_time")


def test_unusual_settings(api, course, db):
    """Settings written straight to the database are kept within limits when they are read."""
    course.sync(course.task("Exam", 9, 21, kind="exam"), course.task("Project", 12, 21, kind="project"))
    institution = db.scalars(select(Institution)).one()
    for settings in ({"workload.spread_days": 99, "clash.window_hours": 0, "clash.suggestion_days": 0},
                     {"workload.daily_thresholds": {"heavy_max": 0}, "timezone": "a\0b"},
                     {"workload.daily_thresholds": {"light_max": 0.01}, "clash.major_types": ["EXAM"]}, None):
        institution.settings = settings or {}
        db.commit()
        api(course.alice, "GET", CLASHES)
        api(course.alice, "GET", f"{HEATMAP}?weeks=2")
    api.check("gaps_unusual_settings")


def test_a_scan_that_fails_saves_nothing(api, course, db, monkeypatch):
    def fail(*_, **__):
        raise RuntimeError("no scan today")

    monkeypatch.setattr(controls, "_deadline_analysis", fail)
    assert api(course.admin, "POST", f"{CLASHES}/scan").status_code == 500
    assert db.scalars(select(DeadlineScan)).all() == []


def test_a_scan_covers_only_the_callers_institution(api, course, account, db):
    other = Institution(name="Other University")
    db.add(other)
    db.commit()
    assert api(account("far", "admin", tenant=other.id), "POST", f"{CLASHES}/scan").json()["terms"] == []
    assert len(api(course.admin, "POST", f"{CLASHES}/scan").json()["terms"]) == 1


# ---------------------------------------------------------------- boards


def test_comments_of_a_deleted_card(api, course):
    board = api(course.alice, "POST", BOARDS, json={"title": "Team", "section_id": str(course.section)}).json()["id"]
    cards = [api(course.alice, "POST", f"{BOARDS}/{board}/cards", json={"title": t}).json()["id"] for t in ("One", "Two")]
    for card in cards:
        api(course.alice, "POST", f"{BOARDS}/{board}/cards/{card}/comments", json={"text": "Hello"})
    api(course.alice, "DELETE", f"{BOARDS}/{board}/cards/{cards[0]}")
    [card] = api(course.alice, "GET", f"{BOARDS}/{board}").json()["cards"]
    assert (card["title"], [c["text"] for c in card["comments"]]) == ("Two", ["Hello"])


def test_who_may_watch_a_board(api, course, account, db):
    """A teaching grant counts when it covers the section and holds `courses.read`. Watching is not editing."""
    path = f"{BOARDS}/" + api(course.alice, "POST", BOARDS, json={"title": "Team", "section_id": str(course.section)}).json()["id"]
    role = db.scalar(select(Role.id).where(Role.key == "instructor"))

    def teacher(name, scope_type, scope_id=None, caps=None):
        who = account(name, "student")
        db.query(UserRole).filter_by(user_id=who.id).delete()
        db.add(UserRole(user_id=who.id, role_id=role, scope_type=scope_type, scope_id=scope_id, granted_capabilities=caps))
        db.commit()
        return who

    people = {"institution": teacher("a", "institution"), "department": teacher("b", "department", course.department),
              "program": teacher("c", "program", course.program), "other section": teacher("d", "section", uuid.uuid4()),
              "with courses.read": teacher("e", "section", course.section, ["courses.read"]),
              "without courses.read": teacher("f", "section", course.section, ["users.read"])}
    assert {name: [api(who, "GET", path).status_code, len(api(who, "GET", BOARDS).json()),
                   api(who, "PUT", f"{path}/columns", json={"columns": [{"name": "x"}]}).status_code]
            for name, who in people.items()} == {
        "institution": [200, 1, 403], "department": [200, 1, 403], "program": [200, 1, 403], "other section": [404, 0, 403],
        "with courses.read": [200, 1, 403], "without courses.read": [404, 0, 403]}


def test_a_member_who_left_the_section(api, course, db):
    path = f"{BOARDS}/" + api(course.alice, "POST", BOARDS, json={
        "title": "Team", "section_id": str(course.section), "member_emails": [course.bob.email]}).json()["id"]
    db.query(Enrollment).filter_by(student_id=course.bob.id).update({"status": "dropped"})
    db.commit()
    assert answer(api(course.bob, "GET", path)) == (404, "NOT_FOUND")
    assert answer(api(course.bob, "POST", f"{path}/cards", json={"title": "x"})) == (404, "NOT_FOUND")
    assert [m["name"] for m in api(course.alice, "GET", path).json()["members"]] == ["alice"]


def test_boards_need_an_institution(api, account, db):
    sam = account("sam", "student")
    db.get(User, sam.id).institution_id = None
    db.commit()
    for method, path, body in (("GET", BOARDS, None), ("GET", f"{BOARDS}/sections", None), ("GET", "/workload/calendar", None),
                               ("GET", HEATMAP, None), ("GET", f"{WARNING}/shares", None), ("GET", f"{WARNING}/students", None),
                               ("POST", f"{BOARDS}/{uuid.uuid4()}/cards", {"title": "x"})):
        assert answer(api(sam, method, path, json=body)) == (403, "PERMISSION_DENIED")


# ---------------------------------------------------------------- warnings


def test_a_grant_with_fewer_capabilities_shows_nobody(api, course, account, db):
    ines = account("ines", "instructor", course.section)
    db.query(UserRole).filter_by(user_id=ines.id).update({"granted_capabilities": ["courses.read"]})
    db.commit()
    assert answer(api(ines, "GET", f"{WARNING}/students")) == (403, "PERMISSION_DENIED")
    db.query(UserRole).filter_by(user_id=ines.id).update({"granted_capabilities": ["courses.read", "users.read"]})
    db.commit()
    assert [s["name"] for s in api(ines, "GET", f"{WARNING}/students").json()["students"]] == ["alice", "bob"]


def test_a_workload_without_any_role(api, account, db):
    sam = account("sam", "student")
    db.query(UserRole).filter_by(user_id=sam.id).delete()
    db.commit()
    assert api(sam, "GET", f"{WARNING}/me").json() == []


def test_training_data(tmp_path):
    rows, labels = risk_model._training_data(None)
    assert (len(rows), min(labels), max(labels)) == (6464, 0, 100)
    source = tmp_path / "history.csv"

    def read(*lines):
        with source.open("w", newline="") as stream:
            csv.writer(stream).writerows([(*risk_model.SIGNALS, "missed_next_14d"), *lines])
        return risk_model._training_data(source)

    good, bad = (1, 0.5, 0, 1, 2, 1), (0, 0, 0, 0, 0, 0)
    assert read(good, bad) == ([[1, 0.5, 0, 1, 2], [0, 0, 0, 0, 0]], [1, 0])
    for wrong in ((1.5, 0, 0, 0, 0, 1), (0, 1.1, 0, 0, 0, 1), (0, 0, 2, 0, 0, 1), (0, 0, 0, 2, 0, 1), (0, 0, 0, 0, 0.5, 1),
                  (-1, 0, 0, 0, 0, 1), ("nan", 0, 0, 0, 0, 1), (0, 0, 0, 0, 0, 2)):
        with pytest.raises(ValueError, match="Invalid input on line 3"):
            read(good, wrong)
    with pytest.raises(ValueError, match="requires both positive and negative labels"):
        read(good, good)


# ---------------------------------------------------------------- worker


def test_the_worker_scans_once_a_day_and_tries_again_after_a_failure(monkeypatch):
    results, scans, naps = iter([RuntimeError("database is down"), 1, 1]), [], []

    def scan():
        scans.append(len(naps))
        result = next(results)
        if isinstance(result, Exception):
            raise result
        return result

    def sleep(seconds):
        naps.append(seconds)
        if len(naps) == 4:
            raise KeyboardInterrupt

    monkeypatch.setattr(worker, "run_nightly_scans", scan)
    monkeypatch.setattr(worker.time, "sleep", sleep)
    with pytest.raises(KeyboardInterrupt):
        worker.main()
    assert scans[:2] == [0, 1] and len(scans) <= 3  # a third scan only if midnight passes during the test
    assert naps == [3600] * 4


def test_a_failed_nightly_scan_is_rolled_back(course, db, db_factory, monkeypatch):
    def save_then_fail(session, institution_id):
        session.add(DeadlineScan(term_id=uuid.UUID(course.term), scan_date=course.monday - timedelta(days=1), results=[]))
        session.flush()
        raise RuntimeError("halfway")

    monkeypatch.setattr(worker, "SessionLocal", db_factory)
    monkeypatch.setattr(worker, "scan_institution_deadlines", save_then_fail)
    with pytest.raises(RuntimeError, match="halfway"):
        worker.run_nightly_scans()
    assert db.scalars(select(DeadlineScan)).all() == []
