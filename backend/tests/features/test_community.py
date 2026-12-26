"""Announcements, discussions and messages on the web pages (feature 20)."""

from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy import select

from app.controllers.community import send_scheduled_announcements
from app.database import utcnow
from app.models import DiscussionThread, Notification
from tests.features.conftest import API, make_assessment


def test_announcements(client, world, db):
    staff = world.h(world.instructor)
    now_post = client.post(
        f"{API}/app/announcements",
        headers=staff,
        json={"courseId": str(world.s1.id), "title": "Lab moved", "body": "Room 204 today", "pinned": True},
    )
    assert now_post.status_code == 200 and now_post.json()["courseCode"] == "CSE470"
    later = (utcnow() + timedelta(days=2)).isoformat()
    client.post(
        f"{API}/app/announcements",
        headers=staff,
        json={"courseId": str(world.s1.id), "title": "Future", "body": "x", "publishAt": later},
    )
    seen = [a["title"] for a in client.get(f"{API}/app/announcements", headers=world.h(world.student)).json()]
    assert seen == ["Lab moved"]
    assert db.scalar(select(Notification).where(Notification.kind == "announcement")) is not None
    assert (
        client.post(
            f"{API}/app/announcements",
            headers=world.h(world.student),
            json={"courseId": str(world.s1.id), "title": "x", "body": "y"},
        ).status_code
        == 403
    )


def test_discussions_and_mentions(client, world, db):
    a = make_assessment(db, world.s1, title="Essay")
    h = world.h(world.student)
    thread = client.post(
        f"{API}/app/discussions",
        headers=h,
        json={"assignmentId": str(a.id), "title": "Word limit?", "body": "Is it 2000?", "tags": ["format"]},
    ).json()
    reply = client.post(
        f"{API}/app/discussions/{thread['id']}/reply",
        headers=world.h(world.instructor),
        json={"text": f"Yes. cc @{world.students[1].email}"},
    ).json()
    assert reply["replies"][0]["role"] == "instructor"
    assert db.scalar(
        select(Notification).where(Notification.kind == "mention", Notification.user_id == world.students[1].id)
    )
    liked = client.post(f"{API}/app/discussions/{thread['id']}/like", headers=h).json()
    assert liked["likes"] == 1 and liked["liked"] is True
    assert client.post(f"{API}/app/discussions/{thread['id']}/view", headers=h).json()["views"] == 1
    accepted = client.post(
        f"{API}/app/discussions/{thread['id']}/accept-reply", headers=h, json={"replyId": reply["replies"][0]["id"]}
    ).json()
    assert accepted["replies"][0]["accepted"] is True
    stranger = world.h(world.other_student)
    assert (
        client.post(f"{API}/app/discussions/{thread['id']}/reply", headers=stranger, json={"text": "hi"}).status_code
        == 404
    )
    assert [d["title"] for d in client.get(f"{API}/app/discussions", headers=world.h(world.students[2])).json()] == [
        "Word limit?"
    ]


def test_messages(client, world, db):
    h = world.h(world.student)
    directory = client.get(f"{API}/app/directory", headers=h).json()
    names = {d["name"] for d in directory}
    assert "Ivan Instructor" in names and "Avi Advisor" in names and "Olive Other" not in names
    blocked = client.post(
        f"{API}/app/conversations", headers=h, json={"recipientIds": [str(world.other_student.id)], "body": "hi"}
    )
    assert blocked.json()["code"] == "RECIPIENT_NOT_ALLOWED"
    convo = client.post(
        f"{API}/app/conversations",
        headers=h,
        json={"recipientIds": [str(world.instructor.id)], "subject": "Help", "body": "Can we meet?"},
    ).json()
    assert convo["withName"] == "Ivan Instructor" and convo["unread"] == 0
    inbox = client.get(f"{API}/app/conversations", headers=world.h(world.instructor)).json()
    assert inbox[0]["unread"] == 1 and inbox[0]["role"] == "Student"
    staff = world.h(world.instructor)
    assert (
        client.get(f"{API}/app/conversations/{convo['id']}/messages", headers=staff).json()[0]["body"] == "Can we meet?"
    )
    assert client.get(f"{API}/app/conversations", headers=world.h(world.instructor)).json()[0]["unread"] == 0
    sent = client.post(
        f"{API}/app/conversations/{convo['id']}/messages", headers=staff, json={"body": "Sure, Monday"}
    ).json()
    assert sent["mine"] is True
    assert (
        client.get(f"{API}/app/conversations/{convo['id']}/messages", headers=world.h(world.other_student)).status_code
        == 404
    )


def test_both_addresses_show_the_same_discussion(client, world, db):
    a = make_assessment(db, world.s1)
    student, teacher = world.h(world.student), world.h(world.instructor)
    old = f"{API}/community"
    question = {"title": "Pages", "body": "How many?"}
    thread = client.post(f"{old}/assessments/{a.id}/threads", headers=student, json=question)
    path = f"{API}/app/discussions/{thread.json()['id']}"
    client.post(f"{path}/reply", headers=teacher, json={"text": "Ten"})
    (reply,) = client.get(f"{old}/threads/{thread.json()['id']}/replies", headers=student).json()
    assert client.patch(f"{old}/replies/{reply['id']}/accept", headers=student).status_code == 200
    assert client.get(f"{API}/app/discussions", headers=student).json()[0]["replies"][0]["accepted"] is True
    client.patch(f"{old}/replies/{reply['id']}/moderate", headers=teacher, json={"is_moderated": True})
    assert client.get(f"{API}/app/discussions", headers=student).json()[0]["replies"] == []
    shown = client.get(f"{API}/app/discussions", headers=teacher).json()[0]["replies"]
    assert [r["text"] for r in shown] == ["(hidden by a moderator)"]
    db.get(DiscussionThread, uuid.UUID(thread.json()["id"])).is_locked = True
    db.flush()
    assert client.post(f"{path}/reply", headers=teacher, json={"text": "More"}).status_code == 409


def test_an_announcement_for_everyone_and_one_that_is_archived(client, world, db):
    post = {"title": "Closed on Friday", "body": "No classes", "scope_type": "institution"}
    path = f"{API}/community/announcements"
    item = client.post(path, headers=world.h(world.admin), json=post).json()

    def titles(user):
        return [a["title"] for a in client.get(f"{API}/app/announcements", headers=world.h(user)).json()]

    assert titles(world.student) == titles(world.other_student) == ["Closed on Friday"]
    assert titles(world.foreign) == []
    client.patch(f"{path}/{item['id']}", headers=world.h(world.admin), json={"is_archived": True})
    assert titles(world.student) == titles(world.admin) == []


def test_another_institution_reaches_no_discussion(client, world, db):
    a = make_assessment(db, world.s1)
    body = {"assignmentId": str(a.id), "title": "Pages", "body": "How many?"}
    thread = client.post(f"{API}/app/discussions", headers=world.h(world.student), json=body).json()
    h = world.h(world.foreign)
    for step, sent in (("reply", {"text": "Hi"}), ("like", None), ("view", None),
                       ("accept-reply", {"replyId": str(uuid.uuid4())})):
        assert client.post(f"{API}/app/discussions/{thread['id']}/{step}", headers=h, json=sent).status_code == 404
    assert client.post(f"{API}/app/discussions", headers=h, json=body).status_code == 404
    news = {"courseId": str(world.s1.id), "title": "x", "body": "y"}
    assert client.post(f"{API}/app/announcements", headers=h, json=news).status_code == 404
    wrong = {"recipientIds": [str(world.student.id)], "body": "hi"}
    assert client.post(f"{API}/app/conversations", headers=h, json=wrong).status_code == 400


def test_scheduled_announcements_are_sent_once(client, world, db):
    later = utcnow() + timedelta(hours=1)
    news = {"courseId": str(world.s1.id), "title": "x", "body": "y", "publishAt": later.isoformat()}
    client.post(f"{API}/app/announcements", headers=world.h(world.instructor), json=news)
    at = later + timedelta(minutes=5)
    assert (send_scheduled_announcements(db), send_scheduled_announcements(db, at)) == (0, 12)
    assert send_scheduled_announcements(db, at) == 0
