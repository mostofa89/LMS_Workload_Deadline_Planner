"""Feature 20: announcements, discussion threads and replies."""

from __future__ import annotations

import uuid

import pytest

from tests.coursework.conftest import COMMUNITY, ahead

NEWS = f"{COMMUNITY}/announcements"


def announce(call, who, title="Welcome", expected=201, **fields):
    return call(who, "POST", NEWS, expected, json={"title": title, "body": "Hello"} | fields)


def test_announcements(campus, call, institution):
    course, section = campus.course["id"], campus.section["id"]
    first = announce(call, campus.ines, scope_id=course)
    assert {k: first[k] for k in ("institution_id", "scope_type", "scope_id", "author_id", "title", "body", "is_pinned",
                                  "is_archived")} == {
        "institution_id": str(institution.id), "scope_type": "course", "scope_id": course,
        "author_id": str(campus.ines.id), "title": "Welcome", "body": "Hello", "is_pinned": False, "is_archived": False}
    announce(call, campus.ines, "Room change", scope_type="section", scope_id=section)
    announce(call, campus.admin, "Holiday", scope_type="institution", is_pinned=True)
    announce(call, campus.admin, "Exam week", publish_at=ahead(3), scope_id=course)

    titles = lambda who, query="": [a["title"] for a in call(who, "GET", NEWS + query, 200)]  # noqa: E731
    assert titles(campus.sam) == ["Holiday", "Room change", "Welcome"]  # pinned first, then newest
    assert titles(campus.sam, "?scope_type=section") == ["Room change"]
    assert titles(campus.sam, f"?scope_id={course}") == ["Welcome"]
    assert titles(campus.sam, "?include_scheduled=true") == ["Holiday", "Room change", "Welcome"]
    assert titles(campus.ines, "?include_scheduled=true") == ["Holiday", "Exam week", "Room change", "Welcome"]

    announce(call, campus.sam, expected=403)
    announce(call, campus.ines, scope_id=str(uuid.uuid4()), expected=404)
    announce(call, campus.ines, scope_type="section", scope_id=str(uuid.uuid4()), expected=404)
    announce(call, campus.ines, scope_type="galaxy", expected=422)


def test_change_an_announcement(campus, call):
    path = f"{NEWS}/{announce(call, campus.ines)['id']}"
    changed = call(campus.admin, "PATCH", path, 200, json={"title": " New title ", "body": " New ", "is_pinned": True})
    assert (changed["title"], changed["body"], changed["is_pinned"]) == ("New title", "New", True)
    call(campus.sam, "PATCH", path, 403, json={"title": "Mine"})
    call(campus.ines, "PATCH", path, 200, json={"publish_at": ahead(2)})
    assert call(campus.sam, "GET", NEWS, 200) == []
    call(campus.ines, "PATCH", path, 200, json={"is_archived": True})
    assert call(campus.ines, "GET", f"{NEWS}?include_scheduled=true", 200) == []
    call(campus.ines, "PATCH", f"{NEWS}/{uuid.uuid4()}", 404, json={"title": "Gone"})


@pytest.mark.parametrize("role,expected", [
    ("instructor", 201), ("coordinator", 201), ("admin", 201), ("department_head", 201),
    ("teaching_assistant", 403), ("advisor", 403), ("registrar", 403), ("support", 403), ("parent", 403),
])
def test_who_may_announce(account, catalog, call, role, expected):
    announce(call, account("someone", role), expected=expected)


@pytest.fixture
def forum(campus, call):
    path = f"{COMMUNITY}/assessments/{campus.assessment()['id']}/threads"
    thread = call(campus.sam, "POST", path, 201, json={"title": " Question ", "body": " What counts? "})
    return path, thread, f"{COMMUNITY}/threads/{thread['id']}/replies"


def test_a_thread(campus, call, forum):
    path, thread, replies = forum
    assert (thread["title"], thread["body"], thread["author_id"], thread["is_locked"], thread["is_pinned"]) == (
        "Question", "What counts?", str(campus.sam.id), False, False)
    call(campus.ines, "POST", path, 201, json={"title": "Reading list", "body": "Chapter 2"})
    assert [t["title"] for t in call(campus.sam, "GET", path, 200)] == ["Reading list", "Question"]
    for method, body in (("GET", None), ("POST", {"title": "Hello", "body": "Hi"})):
        call(campus.zoe, method, path, 403, json=body)  # not enrolled
        call(campus.sam, method, f"{COMMUNITY}/assessments/{uuid.uuid4()}/threads", 404, json=body)
    call(campus.sam, "POST", path, 422, json={"title": "Hi", "body": "Too short a title"})


def test_replies(campus, call, forum):
    path, thread, replies = forum
    first = call(campus.ines, "POST", replies, 201, json={"body": " All of it "})
    assert (first["body"], first["author_id"], first["parent_reply_id"], first["is_accepted_answer"],
            first["is_moderated"]) == ("All of it", str(campus.ines.id), None, False, False)
    second = call(campus.sam, "POST", replies, 201, json={"body": "Thanks", "parent_reply_id": first["id"]})
    assert second["parent_reply_id"] == first["id"]
    call(campus.sam, "POST", replies, 404, json={"body": "Hi", "parent_reply_id": str(uuid.uuid4())})
    call(campus.zoe, "GET", replies, 403)
    call(campus.zoe, "POST", replies, 403, json={"body": "Hi"})
    call(campus.sam, "GET", f"{COMMUNITY}/threads/{uuid.uuid4()}/replies", 404)

    assert [r["id"] for r in call(campus.sam, "GET", replies, 200)] == [first["id"], second["id"]]
    for reply in (first, second):  # one accepted answer at a time, shown first
        assert call(campus.sam, "PATCH", f"{COMMUNITY}/replies/{reply['id']}/accept", 200)["is_accepted_answer"]
    assert [(r["id"], r["is_accepted_answer"]) for r in call(campus.sam, "GET", replies, 200)] == [
        (second["id"], True), (first["id"], False)]


def test_moderation(campus, call, forum, account):
    path, thread, replies = forum
    reply = call(campus.sam, "POST", replies, 201, json={"body": "Rude words"})
    moderate, accept = (f"{COMMUNITY}/replies/{reply['id']}/{action}" for action in ("moderate", "accept"))
    helper = account("tia", "teaching_assistant")
    assert call(helper, "PATCH", moderate, 200, json={"is_moderated": True})["is_moderated"] is True
    assert call(campus.ines, "PATCH", moderate, 200, json={"is_moderated": False})["is_moderated"] is False
    call(campus.sam, "PATCH", moderate, 403, json={"is_moderated": True})
    call(campus.zoe, "PATCH", accept, 403)  # neither the author nor staff
    call(helper, "PATCH", accept, 200)
    call(campus.ines, "PATCH", f"{COMMUNITY}/replies/{uuid.uuid4()}/moderate", 404, json={"is_moderated": True})
    call(campus.ines, "PATCH", f"{COMMUNITY}/replies/{uuid.uuid4()}/accept", 404)


def test_a_locked_thread(campus, call, forum, db):
    from app.models import DiscussionThread

    path, thread, replies = forum
    db.get(DiscussionThread, uuid.UUID(thread["id"])).is_locked = True
    db.commit()
    assert "locked" in call(campus.sam, "POST", replies, 409, json={"body": "Hi"})["error"]
