"""Task boards for the web pages (feature 19). They are the same boards, cards and activity as in controls.py."""

from __future__ import annotations

import uuid
from collections import defaultdict
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.controllers.controls import _activity, _members
from app.controllers.course_access import (
    Principal,
    can_on_section,
    enrolled_section_ids_stmt,
    is_enrolled,
    require_section,
    section_ctx,
    section_ids_stmt,
)
from app.controllers.course_queries import audit
from app.controllers.exceptions import NotFound, PermissionDenied, ValidationFailed
from app.controllers.formatting import iso
from app.controllers.profile import initials_of
from app.controllers.queries import user_names
from app.models import (
    BoardActivity,
    BoardMember,
    CardAttachment,
    Course,
    Enrollment,
    ProjectBoard,
    ProjectCard,
    Section,
    User,
)

COLUMN_NAMES = {
    "todo": ("to do", "todo", "backlog"),
    "in_progress": ("in progress", "doing"),
    "under_review": ("under review", "review", "in review"),
    "completed": ("done", "completed"),
}
COLUMN_TITLES = {"todo": "To Do", "in_progress": "In Progress", "under_review": "Review", "completed": "Done"}
ACTIONS = {
    "card_created": "created",
    "card_updated": "updated",
    "card_moved": "moved",
    "card_deleted": "deleted",
    "comment_added": "commented",
}


def new_columns() -> list[dict[str, Any]]:
    return [
        {"id": str(uuid.uuid4()), "name": title, "done": key == "completed"} for key, title in COLUMN_TITLES.items()
    ]


def column_key(column: dict[str, Any]) -> str:
    """One of the four columns of the web page. A team can name its columns as it likes."""
    if column["done"]:
        return "completed"
    name = column["name"].strip().lower()
    return next((key for key, names in COLUMN_NAMES.items() if name in names), "todo")


def _can_manage(db: Session, p: Principal, board: ProjectBoard) -> bool:
    """The team, while enrolled in the section, and the staff who manage its boards."""
    if can_on_section(p, "board.manage", section_ctx(db, board.section_id)):
        return True
    return db.get(BoardMember, (board.id, p.id)) is not None and is_enrolled(db, p.id, board.section_id)


def open_board(db: Session, p: Principal, board_id: uuid.UUID, write: bool = False) -> ProjectBoard:
    board = db.get(ProjectBoard, board_id)
    if board is None:
        raise NotFound()
    ctx = section_ctx(db, board.section_id)
    if ctx.institution_id != p.institution_id:
        raise NotFound()
    manages = _can_manage(db, p, board)
    if not manages and not can_on_section(p, "course.read", ctx):
        raise NotFound()
    if write and not manages:
        raise PermissionDenied("Only group members and course staff can change this board.")
    return board


def _boards_for(db: Session, p: Principal) -> list[ProjectBoard]:
    """The caller's own boards, and those of the sections whose boards they manage."""
    own = ProjectBoard.id.in_(select(BoardMember.board_id).where(BoardMember.user_id == p.id))
    own &= ProjectBoard.section_id.in_(enrolled_section_ids_stmt(p.id))
    managed = ProjectBoard.section_id.in_(section_ids_stmt(p, "board.manage"))
    stmt = (
        select(ProjectBoard)
        .join(Section, Section.id == ProjectBoard.section_id)
        .join(Course, Course.id == Section.course_id)
        .where(Course.institution_id == p.institution_id, own | managed)
    )
    return list(db.scalars(stmt.order_by(ProjectBoard.created_at)))


def kanban_projects(db: Session, p: Principal) -> list[dict[str, Any]]:
    boards = _boards_for(db, p)
    if not boards:
        return []
    members: dict[uuid.UUID, list[dict[str, str]]] = defaultdict(list)
    for board_id, uid, name, role in db.execute(
        select(BoardMember.board_id, User.id, User.full_name, BoardMember.role)
        .join(User, User.id == BoardMember.user_id)
        .join(ProjectBoard, ProjectBoard.id == BoardMember.board_id)
        .join(Enrollment, (Enrollment.student_id == User.id) & (Enrollment.section_id == ProjectBoard.section_id))
        .where(BoardMember.board_id.in_([b.id for b in boards]), Enrollment.status == "active", User.status == "active")
        .order_by(User.full_name)
    ):
        members[board_id].append({"id": str(uid), "name": name, "initials": initials_of(name), "role": role})
    codes = dict(
        db.execute(
            select(Section.id, Course.code)
            .join(Course, Course.id == Section.course_id)
            .where(Section.id.in_({b.section_id for b in boards}))
        )
        .tuples()
        .all()
    )
    return [
        {
            "id": str(b.id),
            "name": b.title,
            "courseCode": codes[b.section_id],
            "members": members[b.id],
            "roleRequirements": b.role_requirements,
            "canManage": True,  # the list holds only boards the caller may change
        }
        for b in boards
    ]


def update_project_roles(
    db: Session, p: Principal, board_id: uuid.UUID, requirements: list[str], member_roles: dict[uuid.UUID, str]
) -> dict[str, Any]:
    """Course staff define the roles a group needs and who plays which."""
    board = open_board(db, p, board_id, write=True)
    require_section(db, p, "board.manage", board.section_id)
    members = {m.user_id: m for m in db.scalars(select(BoardMember).where(BoardMember.board_id == board.id))}
    for user_id, role in member_roles.items():
        if user_id not in members:
            raise ValidationFailed("Project roles can only be assigned to current members.")
        members[user_id].role = role.strip()[:60] or "Member"
    board.role_requirements = [r.strip()[:60] for r in requirements if r.strip()]
    db.flush()
    return next(x for x in kanban_projects(db, p) if x["id"] == str(board.id))


def _comments(db: Session, card_ids: list[uuid.UUID]) -> dict[uuid.UUID | None, list[dict[str, Any]]]:
    out: dict[uuid.UUID | None, list[dict[str, Any]]] = defaultdict(list)
    for event, name in db.execute(
        select(BoardActivity, User.full_name)
        .outerjoin(User, User.id == BoardActivity.actor_id)
        .where(BoardActivity.card_id.in_(card_ids), BoardActivity.action == "comment_added")
        .order_by(BoardActivity.created_at)
    ):
        out[event.card_id].append(
            {"author": name or "Former member", "text": event.details["text"], "at": iso(event.created_at)}
        )
    return out


def _card_cards(db: Session, cards: list[ProjectCard], boards: list[ProjectBoard]) -> list[dict[str, Any]]:
    columns = {col["id"]: column_key(col) for b in boards for col in b.columns}
    names = user_names(db, {c.assignee_id for c in cards})
    ids = [c.id for c in cards]
    comments = _comments(db, ids)
    files: dict[uuid.UUID, int] = defaultdict(int)
    for card_id in db.scalars(select(CardAttachment.card_id).where(CardAttachment.card_id.in_(ids))):
        files[card_id] += 1
    out = []
    for c in cards:
        name = names.get(c.assignee_id, "Unassigned") if c.assignee_id else "Unassigned"
        out.append(
            {
                "id": str(c.id),
                "column": columns.get(c.column_id, "todo"),
                "title": c.title,
                "projectId": str(c.board_id),
                "assigneeId": str(c.assignee_id or ""),
                "assigneeName": name,
                "assigneeInitials": initials_of(name) if c.assignee_id else "–",
                "dueDate": iso(c.due_at),
                "estimatedHours": c.estimated_hours,
                "priority": c.priority,
                "labels": c.labels,
                "checklist": c.checklist,
                "comments": comments[c.id],
                "attachments": files[c.id],
                "description": c.description,
            }
        )
    return out


def kanban_tasks(db: Session, p: Principal) -> list[dict[str, Any]]:
    boards = _boards_for(db, p)
    stmt = select(ProjectCard).where(ProjectCard.board_id.in_([b.id for b in boards]))
    return _card_cards(db, list(db.scalars(stmt.order_by(ProjectCard.position, ProjectCard.created_at))), boards)


def kanban_activity(db: Session, p: Principal) -> list[dict[str, Any]]:
    rows = db.execute(
        select(BoardActivity, User.full_name)
        .outerjoin(User, User.id == BoardActivity.actor_id)
        .where(BoardActivity.board_id.in_([b.id for b in _boards_for(db, p)]), BoardActivity.card_id.is_not(None))
        .order_by(BoardActivity.created_at.desc())
        .limit(50)
    )
    return [
        {
            "id": str(event.id),
            "member": name or "Former member",
            "action": ACTIONS.get(event.action, event.action.replace("_", " ")),
            "target": event.details["card_title"],
            "at": iso(event.created_at),
        }
        for event, name in rows
    ]


def _column_id(board: ProjectBoard, key: str) -> str:
    column = next((col for col in board.columns if column_key(col) == key), None)
    if column is None:
        raise ValidationFailed("This board has no such column.", code="UNKNOWN_COLUMN")
    return column["id"]


def _check_assignee(db: Session, board: ProjectBoard, assignee: uuid.UUID | None) -> None:
    if assignee and assignee not in {uid for uid, _ in _members(db, board)}:
        raise ValidationFailed("Assignees must be members of this board.", code="ASSIGNEE_NOT_MEMBER")


def _place_card(db: Session, card: ProjectCard, column_id: str) -> None:
    """Put the card at the end of the column, and number that column again."""
    others = db.scalars(
        select(ProjectCard)
        .where(ProjectCard.board_id == card.board_id, ProjectCard.column_id == column_id, ProjectCard.id != card.id)
        .order_by(ProjectCard.position, ProjectCard.created_at)
    ).all()
    card.column_id = column_id
    for position, item in enumerate([*others, card]):
        item.position = position


def create_card(db: Session, p: Principal, fields: dict[str, Any]) -> dict[str, Any]:
    board = open_board(db, p, fields["project_id"], write=True)
    _check_assignee(db, board, fields["assignee_id"])
    column_id = _column_id(board, fields["column"])
    card = ProjectCard(
        board_id=board.id,
        column_id=column_id,
        due_at=fields["due_date"],
        **{k: v for k, v in fields.items() if k not in ("project_id", "column", "due_date")},
    )
    db.add(card)
    db.flush()
    _place_card(db, card, column_id)
    _activity(db, p, board, "card_created", card, column_id=column_id)
    return _card_cards(db, [card], [board])[0]


def _own_card(db: Session, p: Principal, card_id: uuid.UUID) -> tuple[ProjectBoard, ProjectCard]:
    card = db.get(ProjectCard, card_id)
    if card is None:
        raise NotFound()
    return open_board(db, p, card.board_id, write=True), card


def _move(db: Session, p: Principal, board: ProjectBoard, card: ProjectCard, column: str) -> None:
    old, new = card.column_id, _column_id(board, column)
    _place_card(db, card, new)
    _activity(db, p, board, "card_moved", card, changes={"column_id": {"from": old, "to": new}})


def move_card(db: Session, p: Principal, card_id: uuid.UUID, column: str) -> dict[str, Any]:
    _move(db, p, *_own_card(db, p, card_id), column)
    return {"ok": True}


def _plain(value: Any) -> Any:
    """A value as the activity log keeps it."""
    return iso(value) if hasattr(value, "isoformat") else str(value) if isinstance(value, uuid.UUID) else value


def update_card(db: Session, p: Principal, card_id: uuid.UUID, changes: dict[str, Any]) -> dict[str, Any]:
    """Fields that weren't sent keep their value. Only the assignee and the due date can be cleared."""
    board, card = _own_card(db, p, card_id)
    column, comment = changes.pop("column", None), changes.pop("comment", None)
    changes = {k: v for k, v in changes.items() if v is not None or k in ("assignee_id", "due_date")}
    if "due_date" in changes:
        changes["due_at"] = changes.pop("due_date")
    _check_assignee(db, board, changes.get("assignee_id"))
    edited = {}
    for key, value in changes.items():
        old = getattr(card, key)
        if old != value:
            edited[key] = {"from": _plain(old), "to": _plain(value)}
            setattr(card, key, value)
    if edited:
        _activity(db, p, board, "card_updated", card, changes=edited)
    if column:
        _move(db, p, board, card, column)
    if comment:
        _activity(db, p, board, "comment_added", card, text=comment)
    db.flush()
    return _card_cards(db, [card], [board])[0]


def delete_card(db: Session, p: Principal, card_id: uuid.UUID) -> dict[str, Any]:
    board, card = _own_card(db, p, card_id)
    _activity(db, p, board, "card_deleted", card)
    audit(db, p, "collab.card_deleted", "academic", card.title, target_type="card", target_id=card.id)
    db.delete(card)
    return {"deleted": True}
