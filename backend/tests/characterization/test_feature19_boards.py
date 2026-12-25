"""Feature 19, group project boards."""

from __future__ import annotations

import uuid

import pytest

from app.models import BoardActivity, CardAttachment, ProjectCard
from tests.characterization.conftest import answer

BOARDS = "/workload/boards"
NOBODY = "00000000-0000-4000-8000-000000000000"


@pytest.fixture
def board(api, course):
    return api(course.alice, "POST", BOARDS, json={
        "title": " Team report ", "section_id": str(course.section), "member_emails": [course.bob.email]}).json()


def test_board_from_start_to_finish(api, course, board):
    alice, bob, path = course.alice, course.bob, f"{BOARDS}/{board['id']}"
    todo, doing, _, done = [c["id"] for c in board["columns"]]
    api(alice, "GET", f"{BOARDS}/sections")
    card = api(alice, "POST", f"{path}/cards", json={
        "title": "Draft", "assignee_id": str(bob.id), "estimated_hours": 3, "due_at": "2026-03-13T18:00:00+06:00",
        "labels": ["Writing"], "checklist": [{"text": "Add citations"}]}).json()["id"]
    other = api(bob, "POST", f"{path}/cards", json={"title": "Slides", "column_id": doing}).json()["id"]
    one = f"{path}/cards/{card}"
    api(bob, "PATCH", one, json={"column_id": doing})
    api(bob, "PATCH", one, json={"title": "Draft 1", "due_at": None, "labels": []})
    api(bob, "PATCH", one, json={"title": "Draft 1"})  # nothing changes: no activity
    api(alice, "PATCH", one, json={"column_id": done, "assignee_id": None, "due_at": "2026-03-14T10:00:00Z",
                                   "checklist": [{"text": "Add citations", "done": True}]})
    api(alice, "POST", f"{one}/comments", json={"text": " Looks good "})
    file = api(bob, "POST", f"{one}/attachments", files={"file": ("notes ü.txt", b"hello")}).json()["id"]
    api(alice, "GET", f"{one}/attachments/{file}")
    api(alice, "GET", path)
    api(alice, "GET", "/workload/calendar")
    api(alice, "GET", "/workload/calendar?start=2026-03-14T10:00:00Z&end=2026-03-14T10:00:01Z")
    api(alice, "GET", "/workload/calendar?end=2026-03-14T10:00:00Z")
    api(alice, "GET", "/workload/heatmap?weeks=1")
    api(alice, "DELETE", f"{one}/attachments/{file}")
    api(alice, "PUT", f"{path}/columns", json={"columns": [
        {"id": doing, "name": "Doing"}, {"id": done, "name": "Finished", "done": True}, {"name": "Parked"}]})
    api(alice, "DELETE", f"{path}/cards/{other}")
    api(alice, "GET", BOARDS)
    api(alice, "GET", path)
    api(alice, "GET", f"{path}/activity")
    api(alice, "GET", f"{path}/activity?offset=1&limit=2")
    api.rows(ProjectCard, "title", "column_id", "assignee_id", "due_at", "labels", "checklist", "created_at", "updated_at")
    api.rows(BoardActivity, "action", "actor_id", "card_id", "details", "created_at")
    api.rows(CardAttachment, "filename")
    api.check("boards")


def test_who_may_use_a_board(api, course, board, account):
    path = f"{BOARDS}/{board['id']}"
    card = f"{path}/cards/" + api(course.alice, "POST", f"{path}/cards", json={"title": "Draft"}).json()["id"]
    file = f"{card}/attachments/" + api(course.alice, "POST", f"{card}/attachments", files={"file": ("a.txt", b"a")}).json()["id"]
    people = {
        "member": course.bob, "student of another section": course.cara, "admin": course.admin,
        "instructor of the section": account("ines", "instructor", course.section),
        "assistant of the section": account("tara", "teaching_assistant", course.section),
        "coordinator": account("cody", "coordinator", course.program), "advisor": account("addy", "advisor"),
    }
    api.calls.clear()
    for name, who in people.items():
        api(who, "GET", f"{BOARDS}/sections")
        api(who, "GET", BOARDS)
        api(who, "GET", path)
        api(who, "GET", f"{path}/activity")
        api(who, "GET", file)
        api(who, "GET", "/workload/calendar")
        api(who, "POST", BOARDS, json={"title": "Mine", "section_id": NOBODY})
        api(who, "PATCH", card, json={"title": "Draft"})
        api(who, "POST", f"{card}/comments", json={"text": " "})
        api(who, "PUT", f"{path}/columns", json={"columns": [{"id": NOBODY, "name": "x"}]})
        api(who, "DELETE", f"{path}/cards/{NOBODY}")
        api(who, "DELETE", f"{card}/attachments/{NOBODY}")
        api.state[name] = [{"call": c["call"], "status": c["status"],
                            "code": c["body"].get("code") if isinstance(c["body"], dict) else None} for c in api.calls]
        api.calls.clear()
    api.check("boards_access")


def test_board_refusals(api, course, board):
    new = {"title": "x", "section_id": str(course.section)}
    assert answer(api(course.alice, "POST", BOARDS, json={**new, "member_emails": [course.cara.email]})) == (400, "VALIDATION_FAILED")
    assert answer(api(course.cara, "POST", BOARDS, json=new)) == (403, "PERMISSION_DENIED")
    columns, path = board["columns"], f"{BOARDS}/{board['id']}/columns"
    assert answer(api(course.alice, "PUT", path, json={"columns": [{"id": NOBODY, "name": "x"}]})) == (400, "VALIDATION_FAILED")
    assert answer(api(course.alice, "PUT", path, json={"columns": [{"name": "Done"}, {"name": "done"}]})) == (400, "VALIDATION_FAILED")
    api(course.alice, "POST", f"{BOARDS}/{board['id']}/cards", json={"title": "Draft"})
    assert answer(api(course.alice, "PUT", path, json={"columns": columns[1:]})) == (409, "CONFLICT")


@pytest.mark.parametrize("body,expected", [
    ({"title": "x", "column_id": NOBODY}, (400, "VALIDATION_FAILED")),
    ({"title": "x", "assignee_id": NOBODY}, (400, "VALIDATION_FAILED")),
    ({"title": None}, (422, None)),
    ({"title": "x", "estimated_hours": None}, (422, None)),
    ({"title": "x", "surprise": 1}, (422, None)),
    ({}, (422, None)),
])
def test_card_refusals(api, course, board, body, expected):
    """New and edited cards are refused alike. For an unknown card the body is still checked first."""
    path = f"{BOARDS}/{board['id']}/cards"
    card = api(course.alice, "POST", path, json={"title": "Draft"}).json()["id"]
    assert answer(api(course.alice, "POST", path, json=body)) == expected
    assert answer(api(course.alice, "PATCH", f"{path}/{card}", json=body)) == expected
    assert answer(api(course.alice, "PATCH", f"{path}/{NOBODY}", json=body)) == expected
    assert answer(api(course.alice, "PATCH", f"{path}/{NOBODY}", json={"title": "x"})) == (404, "NOT_FOUND")


@pytest.mark.parametrize("name,content", [("a/b.txt", b"x"), ("empty.txt", b""), ("big.bin", b"x" * (5 * 1024 * 1024 + 1))])
def test_attachment_refusals(api, course, board, name, content):
    path = f"{BOARDS}/{board['id']}/cards"
    card = api(course.alice, "POST", path, json={"title": "Draft"}).json()["id"]
    response = api(course.alice, "POST", f"{path}/{card}/attachments", files={"file": (name, content)})
    assert answer(response) == (400, "VALIDATION_FAILED")
    assert api(course.alice, "POST", f"{path}/{card}/attachments", files={"file": ("ok", b"x" * 5 * 1024 * 1024)}).status_code == 201


def test_calendar_needs_an_end_after_the_start(api, course):
    same = "2026-03-14T10:00:00Z"
    assert answer(api(course.alice, "GET", f"/workload/calendar?start={same}&end={same}")) == (400, "VALIDATION_FAILED")


def test_unknown_board(api, course):
    path = f"{BOARDS}/{uuid.uuid4()}"
    for method, end in (("GET", ""), ("GET", "/activity"), ("DELETE", f"/cards/{NOBODY}")):
        assert answer(api(course.alice, method, path + end)) == (404, "NOT_FOUND")
