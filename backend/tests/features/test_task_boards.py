"""Task boards and groups for group projects on the web pages (feature 19)."""

from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy import select, update

from app.database import utcnow
from app.models import BoardActivity, Enrollment, ProjectBoard
from tests.features.conftest import API, make_assessment


def test_groups_boards_cards_and_chat(client, world, db):
    project = make_assessment(db, world.s1, kind="project", title="Capstone", due=utcnow() + timedelta(days=30))
    staff = world.h(world.instructor)
    groups = client.post(f"{API}/app/project-groups/{project.id}/assign", headers=staff, json={"groupSize": 5}).json()
    assert groups["placed"] == 12 and sorted(len(g["members"]) for g in groups["groups"]) == [4, 4, 4]
    again = client.post(f"{API}/app/project-groups/{project.id}/assign", headers=staff, json={"groupSize": 5}).json()
    assert again["placed"] == 0
    my_group = next(g for g in groups["groups"] if any(m["id"] == str(world.student.id) for m in g["members"]))
    h = world.h(world.student)
    projects = client.get(f"{API}/app/kanban/projects", headers=h).json()
    assert [p["id"] for p in projects] == [my_group["id"]] and projects[0]["canManage"]
    mate = next(m["id"] for m in my_group["members"] if m["id"] != str(world.student.id))
    card = client.post(
        f"{API}/app/kanban/tasks",
        headers=h,
        json={"projectId": my_group["id"], "title": "Write intro", "assigneeId": mate, "estimatedHours": 3},
    ).json()
    assert card["column"] == "todo" and card["assigneeId"] == mate
    outsider = next(m["id"] for g in groups["groups"] if g["id"] != my_group["id"] for m in g["members"])
    bad = client.post(
        f"{API}/app/kanban/tasks", headers=h, json={"projectId": my_group["id"], "title": "X", "assigneeId": outsider}
    )
    assert bad.json()["code"] == "ASSIGNEE_NOT_MEMBER"
    assert client.post(
        f"{API}/app/kanban/tasks/{card['id']}/move", headers=h, json={"column": "in_progress"}
    ).json() == {"ok": True}
    updated = client.patch(
        f"{API}/app/kanban/tasks/{card['id']}", headers=h, json={"comment": "Draft is up", "priority": "high"}
    ).json()
    assert (
        updated["column"] == "in_progress"
        and updated["comments"][0]["text"] == "Draft is up"
        and updated["priority"] == "high"
    )
    assert len(client.get(f"{API}/app/kanban/activity", headers=h).json()) >= 3
    other = world.h(
        world.students[0] if outsider == str(world.student.id) else db.get(type(world.student), uuid.UUID(outsider)),
    )
    assert (
        client.patch(f"{API}/app/kanban/tasks/{card['id']}", headers=other, json={"title": "hack"}).status_code == 404
    )
    chat = client.get(f"{API}/app/kanban/projects/{my_group['id']}/chat", headers=h).json()
    assert chat["subject"].endswith("group chat")
    roles = client.patch(
        f"{API}/app/kanban/projects/{my_group['id']}/roles",
        headers=staff,
        json={"role_requirements": ["Lead"], "member_roles": {mate: "Lead"}},
    ).json()
    assert roles["roleRequirements"] == ["Lead"]
    assert (
        client.patch(
            f"{API}/app/kanban/projects/{my_group['id']}/roles", headers=h, json={"role_requirements": []}
        ).status_code
        == 403
    )
    moved = client.post(
        f"{API}/app/project-groups/{project.id}/move",
        headers=staff,
        json={"studentId": mate, "boardId": next(g["id"] for g in groups["groups"] if g["id"] != my_group["id"])},
    ).json()
    assert sum(len(g["members"]) for g in moved["groups"]) == 12
    assert client.delete(f"{API}/app/kanban/tasks/{card['id']}", headers=h).json() == {"deleted": True}


def group_board(client, world, db):
    """A group project with one board for each two students; returns the student's own board."""
    project = make_assessment(db, world.s1, kind="project", title="Capstone")
    path = f"{API}/app/project-groups/{project.id}/assign"
    client.post(path, headers=world.h(world.instructor), json={"groupSize": 2})
    return client.get(f"{API}/app/kanban/projects", headers=world.h(world.student)).json()[0]


def test_both_addresses_show_the_same_board(client, world, db):
    h, board = world.h(world.student), group_board(client, world, db)
    old = f"{API}/workload/boards/{board['id']}"
    columns = {c["name"]: c["id"] for c in client.get(old, headers=h).json()["columns"]}
    body = {"title": "Slides", "column_id": columns["Review"], "assignee_id": str(world.student.id)}
    card = client.post(f"{old}/cards", headers=h, json=body).json()
    client.post(f"{old}/cards/{card['id']}/comments", headers=h, json={"text": "Look at this"})
    (shown,) = client.get(f"{API}/app/kanban/tasks", headers=h).json()
    assert (shown["column"], shown["priority"]) == ("under_review", "medium")
    assert shown["assigneeId"] == str(world.student.id)
    assert [c["text"] for c in shown["comments"]] == ["Look at this"]

    task = f"{API}/app/kanban/tasks/{card['id']}"
    client.post(f"{task}/move", headers=h, json={"column": "completed"})
    client.patch(task, headers=h, json={"title": None, "assigneeId": None, "comment": "Done now"})
    (seen,) = client.get(old, headers=h).json()["cards"]
    assert (seen["title"], seen["column_id"], seen["assignee_id"]) == ("Slides", columns["Done"], None)
    assert [c["text"] for c in seen["comments"]] == ["Look at this", "Done now"]
    client.delete(task, headers=h)
    assert client.get(old, headers=h).json()["cards"] == []
    activity = client.get(f"{API}/app/kanban/activity", headers=h).json()
    assert [(a["action"], a["target"]) for a in activity][:2] == [("deleted", "Slides"), ("commented", "Slides")]

    untitled = db.scalars(select(BoardActivity).where(BoardActivity.action == "card_deleted")).one()
    untitled.details = {}  # rows saved before titles were stored
    db.commit()
    assert "a task" in [a["target"] for a in client.get(f"{API}/app/kanban/activity", headers=h).json()]


def test_who_reaches_a_board(client, world, db):
    board = group_board(client, world, db)
    new = {"projectId": board["id"], "title": "Intro"}
    card = client.post(f"{API}/app/kanban/tasks", headers=world.h(world.student), json=new).json()
    project = db.scalar(select(ProjectBoard.assessment_id).where(ProjectBoard.id == uuid.UUID(board["id"])))
    for user in (world.foreign, world.other_student, world.instructor2):
        h = world.h(user)
        assert client.get(f"{API}/app/kanban/tasks", headers=h).json() == []
        assert client.post(f"{API}/app/kanban/tasks", headers=h, json=new).status_code == 404
        assert client.patch(f"{API}/app/kanban/tasks/{card['id']}", headers=h, json={"title": "x"}).status_code == 404
        assert client.delete(f"{API}/app/kanban/tasks/{card['id']}", headers=h).status_code == 404
        assert client.get(f"{API}/app/kanban/projects/{board['id']}/chat", headers=h).status_code == 404
        path = f"{API}/app/project-groups/{project}/assign"
        assert client.post(path, headers=h, json={"groupSize": 2}).status_code == 404


def test_a_student_who_left_the_section_loses_the_board(client, world, db):
    group_board(client, world, db)
    db.execute(update(Enrollment).where(Enrollment.student_id == world.student.id).values(status="dropped"))
    assert client.get(f"{API}/app/kanban/projects", headers=world.h(world.student)).json() == []
