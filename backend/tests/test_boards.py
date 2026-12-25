"""Feature 19: team collaboration, permissions and workload integration."""
import pytest

BASE = "/api/v1/workload"
BOARDS = BASE + "/boards"


@pytest.fixture
def board(client, course):
    result = client.post(BOARDS, headers=course.alice.headers, json={
        "title": "Team report", "section_id": str(course.section), "member_emails": [course.bob.email]})
    assert result.status_code == 201, result.text
    data = result.json()
    assert {m["id"] for m in data["members"]} == {str(course.alice.id), str(course.bob.id)}
    assert [c["name"] for c in data["columns"]] == ["To Do", "In Progress", "Review", "Done"]
    return BOARDS + "/" + data["id"], data["columns"]


@pytest.fixture
def card(client, course, board):
    result = client.post(board[0] + "/cards", headers=course.alice.headers, json={
        "title": "Draft", "assignee_id": str(course.bob.id), "estimated_hours": 3,
        "due_at": f"{course.monday}T11:00:00Z", "labels": ["Writing"],
        "checklist": [{"text": "Add citations"}]})
    assert result.status_code == 201, result.text
    return board[0] + "/cards/" + result.json()["id"]


def test_card_assignment_and_completion(client, course, board, card):
    def hours(user):
        grid = client.get(BASE + "/heatmap", headers=user.headers, params={"start": str(course.monday)})
        return grid.json()["days"][0]["hours"]

    def calendar(user):
        return client.get(BASE + "/calendar", headers=user.headers).json()

    assert hours(course.alice) == 0 and hours(course.bob) == 3
    assert calendar(course.alice) == calendar(course.bob)
    assert calendar(course.cara) == []
    patch = {"assignee_id": str(course.alice.id), "checklist": [{"text": "Add citations", "done": True}]}
    changed = client.patch(card, headers=course.bob.headers, json=patch).json()
    assert changed["checklist"] == patch["checklist"] and changed["labels"] == ["Writing"]
    assert hours(course.alice) == 3 and hours(course.bob) == 0
    done = board[1][-1]["id"]
    assert client.patch(card, headers=course.alice.headers, json={"column_id": done}).status_code == 200
    assert hours(course.alice) == 0 and calendar(course.bob)[0]["done"]
    assert client.delete(card, headers=course.bob.headers).status_code == 204
    assert calendar(course.alice) == []


def test_layout_and_membership(client, course, board, card):
    path, columns = board
    headers = course.alice.headers
    assert client.put(path + "/columns", headers=headers, json={"columns": columns[1:]}).status_code == 409
    columns[0]["name"] = "Backlog"
    columns.insert(1, {"name": "Research"})
    layout = client.put(path + "/columns", headers=headers, json={"columns": columns}).json()
    assert [c["name"] for c in layout["columns"]][:2] == ["Backlog", "Research"]
    assert client.patch(card, headers=headers, json={"assignee_id": str(course.cara.id)}).status_code == 400
    assert client.get(path, headers=course.cara.headers).status_code == 404
    assert client.post(BOARDS, headers=headers, json={"title": "B", "section_id": str(course.section),
                       "member_emails": [course.cara.email]}).status_code == 400


@pytest.mark.parametrize("role", ["instructor", "teaching_assistant"])
def test_monitor_read_only(client, account, course, board, card, role):
    monitor = account("monitor", role, course.section)
    assert client.get(board[0], headers=monitor.headers).status_code == 200
    assert client.get(board[0] + "/activity", headers=monitor.headers).status_code == 200
    assert client.patch(card, headers=monitor.headers, json={"title": "Change"}).status_code == 403
    assert client.delete(card, headers=monitor.headers).status_code == 403


def test_files_comments_and_contributions(client, course, board, card):
    headers = course.bob.headers
    result = client.post(card + "/comments", headers=headers, json={"text": "Ready!"})
    assert result.status_code == 201
    files = card + "/attachments"
    assert client.post(files, headers=headers, files={"file": ("empty.txt", b"")}).status_code == 400
    result = client.post(files, headers=headers, files={"file": ("report.txt", b"draft")})
    assert result.status_code == 201
    path = files + "/" + result.json()["id"]
    assert client.get(path, headers=course.cara.headers).status_code == 404
    assert client.get(path, headers=course.alice.headers).content == b"draft"
    detail = client.get(board[0], headers=headers).json()["cards"][0]
    assert detail["comments"][0]["text"] == "Ready!"
    assert detail["attachments"] == [result.json()]
    assert client.delete(path, headers=headers).status_code == 204
    assert client.get(path, headers=headers).status_code == 404
    events = client.get(board[0] + "/activity", headers=headers).json()
    authors = {e["action"]: e["actor_id"] for e in events}
    assert authors["card_created"] == str(course.alice.id)
    assert authors["comment_added"] == authors["file_removed"] == str(course.bob.id)
