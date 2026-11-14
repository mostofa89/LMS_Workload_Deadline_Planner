"""Group project task boards (F19): Kanban boards, cards, project groups and group chat."""

# Collaboration use cases: boards/cards (with activity history), announcements
# (scoped, pinned, scheduled), assignment discussions (mentions, accepted
# answers, moderation).

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.controllers.constants import (
    GROUP_PROJECT_KINDS,
)
from app.controllers.controllers import notify, record
from app.controllers.domains.discussions import ui_conversations
from app.controllers.formatting import (
    _column_key,
    _iso,
    initials_of,
)
from app.controllers.permissions import (
    Principal,
    can_manage,
    can_on_section,
    is_enrolled,
    is_member,
    section_ctx,
    section_ids_stmt,
)
from app.controllers.queries import (
    _card_and_board,
    get_board,
    section_students,
)
from app.models.models import (
    Assessment,
    Board,
    BoardColumn,
    BoardMember,
    Card,
    CardActivity,
    CardComment,
    Conversation,
    ConversationMember,
    Enrollment,
    Section,
    User,
)
from app.utils import (
    NotFound,
    PermissionDenied,
    ValidationFailed,
    utcnow,
)
from app.views.schemas import (
    BoardIn,
    CardIn,
    CardPatch,
    ColumnsIn,
)

GROUP_SIZE_MIN, GROUP_SIZE_MAX = 2, 10


def _collaboration_activity(db: Session, card: Card, p: Principal, action: str, **detail: object) -> None:
    db.add(
        CardActivity(
            card_id=card.id, actor_id=p.id, action=action, detail={k: str(v) for k, v in detail.items()}, at=utcnow()
        )
    )


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def create_board(db: Session, p: Principal, body: BoardIn) -> Board:
    ctx = section_ctx(db, body.section_id)
    staff = can_on_section(p, "board.manage", ctx)
    student = p.has_self("self.read") and is_enrolled(db, p.id, body.section_id)
    if not (staff or student):
        raise PermissionDenied()
    members = set(body.member_ids) | ({p.id} if student else set())
    for m in members:
        if not is_enrolled(db, m, body.section_id):
            raise ValidationFailed("Every member must be enrolled in this section.", code="MEMBER_NOT_ENROLLED")
    if body.role_requirements and not staff:
        raise PermissionDenied("Only course staff can define project roles.")
    b = Board(
        section_id=body.section_id,
        assessment_id=body.assessment_id,
        name=body.name,
        created_by=p.id,
        role_requirements=[x.strip()[:60] for x in body.role_requirements if x.strip()],
    )
    b.columns = [BoardColumn(name=n, position=i) for i, n in enumerate(body.columns)]
    db.add(b)
    db.flush()
    for m in members:
        db.add(BoardMember(board_id=b.id, user_id=m, role=body.member_roles.get(m, "Member")[:60]))
    db.flush()
    return b


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def set_columns(db: Session, p: Principal, b: Board, body: ColumnsIn) -> Board:
    existing = {c.id: c for c in b.columns}
    keep_ids = {c.id for c in body.columns if c.id}
    if not keep_ids <= set(existing):
        raise ValidationFailed("Unknown column.")
    removed = [c for cid, c in existing.items() if cid not in keep_ids]
    new_cols: list[BoardColumn] = []
    for i, c in enumerate(body.columns):
        col = existing[c.id] if c.id else BoardColumn(board_id=b.id, name=c.name, position=i)
        col.name, col.position = c.name, i
        if not c.id:
            db.add(col)
        new_cols.append(col)
    db.flush()
    for col in removed:
        n = db.scalar(select(func.count()).select_from(Card).where(Card.column_id == col.id)) or 0
        if n:
            target = body.move_cards_to
            if target is None or target not in {c.id for c in new_cols}:
                raise ValidationFailed(
                    f"Column '{col.name}' has cards. Choose a column to move them to.", code="COLUMN_NOT_EMPTY"
                )
            for card in db.scalars(select(Card).where(Card.column_id == col.id)):
                card.column_id = target
        db.delete(col)
    db.flush()
    db.refresh(b)
    return b


def _check_assignees(db: Session, b: Board, ids: list[uuid.UUID]) -> list[str]:
    for uid in ids:
        if not is_member(db, b.id, uid):
            raise ValidationFailed("Assignees must be members of this board.", code="ASSIGNEE_NOT_MEMBER")
    return [str(u) for u in ids]


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def create_card(db: Session, p: Principal, b: Board, body: CardIn) -> Card:
    if body.column_id not in {c.id for c in b.columns}:
        raise ValidationFailed("Choose a column on this board.")
    pos = db.scalar(select(func.coalesce(func.max(Card.position), -1)).where(Card.column_id == body.column_id)) or 0
    card = Card(
        board_id=b.id,
        column_id=body.column_id,
        title=body.title,
        description=body.description,
        due_at=body.due_at,
        effort_hours=body.effort_hours,
        labels=body.labels,
        assignee_ids=_check_assignees(db, b, body.assignee_ids),
        checklist=[c.model_dump() for c in body.checklist],
        position=int(pos) + 1,
    )
    db.add(card)
    db.flush()
    _collaboration_activity(db, card, p, "created", title=card.title)
    return card


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def update_card(db: Session, p: Principal, b: Board, card: Card, body: CardPatch) -> Card:
    changes = body.model_dump(exclude_unset=True)
    if "assignee_ids" in changes:
        changes["assignee_ids"] = _check_assignees(db, b, body.assignee_ids or [])
    if "checklist" in changes:
        changes["checklist"] = [c.model_dump() for c in body.checklist or []]
    if "file_ids" in changes:
        changes["file_ids"] = [str(f) for f in body.file_ids or []]
    for k, v in changes.items():
        setattr(card, k, v)
    _collaboration_activity(db, card, p, "updated", fields=",".join(sorted(changes)))
    db.flush()
    return card


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def move_card(db: Session, p: Principal, b: Board, card: Card, column_id: uuid.UUID, position: int) -> Card:
    """Used by both drag-and-drop and the 'Move to' menu (WCAG 2.5.7)."""
    if column_id not in {c.id for c in b.columns}:
        raise ValidationFailed("Choose a column on this board.")
    old_col = card.column_id
    siblings = list(
        db.scalars(select(Card).where(Card.column_id == column_id, Card.id != card.id).order_by(Card.position))
    )
    position = min(position, len(siblings))
    siblings.insert(position, card)
    card.column_id = column_id
    for i, c in enumerate(siblings):
        c.position = i
    _collaboration_activity(db, card, p, "moved", from_column=old_col, to_column=column_id, position=position)
    db.flush()
    return card


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def _boards_for(db: Session, p: Principal) -> list[Board]:
    member = set(db.scalars(select(BoardMember.board_id).where(BoardMember.user_id == p.id)))
    staff = list(db.scalars(section_ids_stmt(p, "board.manage")))
    cond = Board.id.in_(member) if member else None
    if staff:
        cond = or_(cond, Board.section_id.in_(staff)) if cond is not None else Board.section_id.in_(staff)
    if cond is None:
        return []
    return list(db.scalars(select(Board).where(cond).order_by(Board.created_at)))


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def _card_out(db: Session, c: Card, cols: dict[uuid.UUID, str], names: dict[str, str], now: datetime) -> dict[str, Any]:
    aid = (c.assignee_ids or [None])[0]
    name = names.get(aid or "", "Unassigned")
    comments = db.execute(
        select(CardComment, User.full_name)
        .join(User, User.id == CardComment.author_id)
        .where(CardComment.card_id == c.id)
        .order_by(CardComment.created_at)
    ).all()
    return {
        "id": str(c.id),
        "column": cols.get(c.column_id, "todo"),
        "title": c.title,
        "projectId": str(c.board_id),
        "assigneeId": aid or "",
        "assigneeName": name,
        "assigneeInitials": initials_of(name) if aid else "–",
        "dueDate": _iso(c.due_at),
        "estimatedHours": float(c.effort_hours),
        "priority": c.priority,
        "labels": list(c.labels or []),
        "checklist": [{"text": x.get("text", ""), "done": bool(x.get("done"))} for x in (c.checklist or [])],
        "comments": [{"author": n, "text": cm.body, "at": _iso(cm.created_at)} for cm, n in comments],
        "attachments": len(c.file_ids or []),
        "description": c.description,
    }


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def ui_kanban_tasks(db: Session, p: Principal) -> list[dict[str, Any]]:
    boards = _boards_for(db, p)
    if not boards:
        return []
    now = utcnow()
    cols = {col.id: _column_key(col.name) for b in boards for col in b.columns}
    cards = db.scalars(select(Card).where(Card.board_id.in_([b.id for b in boards])).order_by(Card.position)).all()
    ids = {a for c in cards for a in (c.assignee_ids or [])}
    names = (
        {str(u.id): u.full_name for u in db.scalars(select(User).where(User.id.in_([uuid.UUID(i) for i in ids])))}
        if ids
        else {}
    )
    return [_card_out(db, c, cols, names, now) for c in cards]


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def ui_kanban_projects(db: Session, p: Principal) -> list[dict[str, Any]]:
    out = []
    for b in _boards_for(db, p):
        members = db.execute(
            select(User.id, User.full_name, BoardMember.role)
            .join(BoardMember, BoardMember.user_id == User.id)
            .where(BoardMember.board_id == b.id)
        ).all()
        sec = db.get(Section, b.section_id)
        out.append(
            {
                "id": str(b.id),
                "name": b.name,
                "courseCode": sec.course.code if sec else "",
                "members": [{"id": str(i), "name": n, "initials": initials_of(n), "role": r} for i, n, r in members],
                "roleRequirements": list(b.role_requirements or []),
                "canManage": can_manage(db, p, b),
            }
        )
    return out


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def ui_project_chat(db: Session, p: Principal, board_id: uuid.UUID) -> dict[str, Any]:
    board = get_board(db, p, board_id)
    member_ids = {m.user_id for m in db.scalars(select(BoardMember).where(BoardMember.board_id == board.id))}
    if can_manage(db, p, board):
        member_ids.add(board.created_by)
    conversation = db.scalar(select(Conversation).where(Conversation.board_id == board.id))
    if conversation is None:
        conversation = Conversation(
            institution_id=p.institution_id,
            board_id=board.id,
            subject=f"{board.name} group chat",
            members=[ConversationMember(user_id=user_id) for user_id in member_ids],
        )
        db.add(conversation)
        db.commit()
        db.refresh(conversation)
    return next(x for x in ui_conversations(db, p) if x["id"] == str(conversation.id))


def _group_project(db: Session, p: Principal, assessment_id: uuid.UUID) -> Assessment:
    """A project the caller may form groups for: course staff with board.manage on its section."""
    a = db.get(Assessment, assessment_id)
    if a is None or a.kind not in GROUP_PROJECT_KINDS or a.canceled_at is not None:
        raise NotFound()
    if not can_on_section(p, "board.manage", section_ctx(db, a.section_id)):
        raise NotFound()  # don't reveal projects in sections the caller doesn't staff
    return a


def _sync_board_chat(db: Session, board: Board) -> None:
    """Keep an existing group chat's members in step with the group (chats are created on first open)."""
    conv = db.scalar(select(Conversation).where(Conversation.board_id == board.id))
    if conv is None:
        return
    want = set(db.scalars(select(BoardMember.user_id).where(BoardMember.board_id == board.id))) | {board.created_by}
    have = {
        m.user_id: m
        for m in db.scalars(select(ConversationMember).where(ConversationMember.conversation_id == conv.id))
    }
    for uid in want - set(have):
        db.add(ConversationMember(conversation_id=conv.id, user_id=uid))
    for uid in set(have) - want:
        db.delete(have[uid])


def _group_project_out(db: Session, a: Assessment) -> dict[str, Any]:
    sec = db.get(Section, a.section_id)
    students = dict(
        db.execute(
            select(User.id, User.full_name)
            .join(Enrollment, Enrollment.student_id == User.id)
            .where(Enrollment.section_id == a.section_id, Enrollment.status == "active")
            .order_by(User.full_name)
        ).all()
    )
    boards = list(db.scalars(select(Board).where(Board.assessment_id == a.id).order_by(Board.created_at, Board.name)))
    placed: set[uuid.UUID] = set()
    groups = []
    for b in boards:
        ids = [i for i in db.scalars(select(BoardMember.user_id).where(BoardMember.board_id == b.id)) if i in students]
        placed.update(ids)
        members = sorted(
            ({"id": str(i), "name": students[i], "initials": initials_of(students[i])} for i in ids),
            key=lambda m: m["name"],
        )
        groups.append({"id": str(b.id), "name": b.name, "members": members})
    return {
        "assessmentId": str(a.id),
        "title": a.title,
        "kind": a.kind,
        "courseCode": sec.course.code if sec else "",
        "dueAt": _iso(a.due_at),
        "students": len(students),
        "groups": groups,
        "unassigned": [
            {"id": str(i), "name": n, "initials": initials_of(n)} for i, n in students.items() if i not in placed
        ],
    }


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def ui_project_groups(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Group projects in the sections the caller staffs, with their groups and who isn't placed yet.
    Empty for anyone who doesn't staff a section (students see their own group on the board page)."""
    secs = list(db.scalars(section_ids_stmt(p, "board.manage")))
    if not secs:
        return []
    rows = db.scalars(
        select(Assessment)
        .where(
            Assessment.section_id.in_(secs),
            Assessment.kind.in_(GROUP_PROJECT_KINDS),
            Assessment.canceled_at.is_(None),
            Assessment.state != "archived",
        )
        .order_by(Assessment.due_at)
    )
    return [_group_project_out(db, a) for a in rows]


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def ui_assign_project_groups(db: Session, p: Principal, assessment_id: uuid.UUID, group_size: int) -> dict[str, Any]:
    """Place every enrolled student who has no group yet for this project into one, at random.

    Existing groups are kept: they're topped up to `group_size` first, then new groups are formed so
    sizes differ by at most one and nobody ends up alone. Each newly placed student is notified and
    each group gets its own task board (and, on first open, its own chat). Safe to run again after
    students join the section."""
    import random

    a = _group_project(db, p, assessment_id)
    if not GROUP_SIZE_MIN <= group_size <= GROUP_SIZE_MAX:
        raise ValidationFailed(f"Choose a group size from {GROUP_SIZE_MIN} to {GROUP_SIZE_MAX}.", code="BAD_GROUP_SIZE")
    enrolled = section_students(db, a.section_id)
    boards = list(db.scalars(select(Board).where(Board.assessment_id == a.id).order_by(Board.created_at, Board.name)))
    members: dict[uuid.UUID, list[uuid.UUID]] = {
        b.id: [i for i in db.scalars(select(BoardMember.user_id).where(BoardMember.board_id == b.id)) if i in enrolled]
        for b in boards
    }
    waiting = sorted(enrolled - {i for ids in members.values() for i in ids}, key=str)
    random.shuffle(waiting)
    placed: list[tuple[uuid.UUID, Board]] = []

    def put(student: uuid.UUID, board: Board) -> None:
        db.add(BoardMember(board_id=board.id, user_id=student, role="Member"))
        members[board.id].append(student)
        placed.append((student, board))

    # 1) top up existing groups that are below the chosen size, smallest first
    while waiting and (open_groups := [b for b in boards if len(members[b.id]) < group_size]):
        put(waiting.pop(), min(open_groups, key=lambda b: len(members[b.id])))
    # 2) a single leftover joins the smallest existing group rather than sitting alone
    if len(waiting) == 1 and boards:
        put(waiting.pop(), min(boards, key=lambda b: len(members[b.id])))
    # 3) form new groups, dealing students out so sizes differ by at most one
    if waiting:
        count = max(1, -(-len(waiting) // group_size))
        if len(waiting) > 1 and len(waiting) / count < GROUP_SIZE_MIN:
            count = max(1, len(waiting) // GROUP_SIZE_MIN)
        new = []
        for k in range(count):
            b = Board(
                section_id=a.section_id,
                assessment_id=a.id,
                name=f"{a.title[:100]} — Group {len(boards) + k + 1}",
                created_by=p.id,
                role_requirements=[],
            )
            b.columns = [
                BoardColumn(name=n, position=i) for i, n in enumerate(["To do", "In progress", "Review", "Done"])
            ]
            db.add(b)
            new.append(b)
        db.flush()
        for b in new:
            members[b.id] = []
        for i, student in enumerate(waiting):
            put(student, new[i % count])
        boards += new
    db.flush()

    sec = db.get(Section, a.section_id)
    course = sec.course.code if sec else ""
    touched = {b.id: b for _, b in placed}
    for b in touched.values():
        _sync_board_chat(db, b)
    for student, b in placed:
        u = db.get(User, student)
        if u is not None:
            notify(
                db,
                u,
                "group_assigned",
                {"group": b.name, "course": course, "title": a.title},
                data={"board_id": str(b.id), "assessment_id": str(a.id)},
                idempotency_key=f"group:{b.id}:{student}",
            )
    record(
        db,
        "collab.groups_assigned",
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="assessment",
        target_id=a.id,
        summary=f"{len(placed)} student(s) placed into {len(touched)} group(s) for {a.title}"[:300],
        meta={"group_size": group_size, "placed": len(placed), "groups": len(boards)},
    )
    db.commit()
    return {**_group_project_out(db, a), "placed": len(placed)}


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def ui_move_group_member(
    db: Session, p: Principal, assessment_id: uuid.UUID, student_id: uuid.UUID, board_id: uuid.UUID
) -> dict[str, Any]:
    """Move one student to another group of the same project (course staff)."""
    a = _group_project(db, p, assessment_id)
    target = db.get(Board, board_id)
    if target is None or target.assessment_id != a.id:
        raise NotFound()
    if not is_enrolled(db, student_id, a.section_id):
        raise ValidationFailed("That student isn't enrolled in this section.", code="MEMBER_NOT_ENROLLED")
    boards = {b.id: b for b in db.scalars(select(Board).where(Board.assessment_id == a.id))}
    current = list(
        db.scalars(select(BoardMember).where(BoardMember.user_id == student_id, BoardMember.board_id.in_(list(boards))))
    )
    if any(m.board_id == target.id for m in current) and len(current) == 1:
        return _group_project_out(db, a)  # already there
    left = {m.board_id for m in current if m.board_id != target.id}
    for m in current:
        if m.board_id != target.id:
            db.delete(m)
    if not any(m.board_id == target.id for m in current):
        db.add(BoardMember(board_id=target.id, user_id=student_id, role="Member"))
    db.flush()
    for bid in left | {target.id}:
        _sync_board_chat(db, boards[bid])
    u = db.get(User, student_id)
    sec = db.get(Section, a.section_id)
    if u is not None:
        notify(
            db,
            u,
            "group_assigned",
            {"group": target.name, "course": sec.course.code if sec else "", "title": a.title},
            data={"board_id": str(target.id), "assessment_id": str(a.id)},
        )
    record(
        db,
        "collab.group_member_moved",
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="board",
        target_id=target.id,
        summary=f"Student moved to {target.name}"[:300],
        meta={"student_id": str(student_id)},
    )
    db.commit()
    return _group_project_out(db, a)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def ui_kanban_update_roles(db: Session, p: Principal, board_id: uuid.UUID, body: dict[str, Any]) -> dict[str, Any]:
    board = get_board(db, p, board_id, write=True)
    if not can_on_section(p, "board.manage", section_ctx(db, board.section_id)):
        raise PermissionDenied("Only course staff can define project roles.")
    members = {m.user_id: m for m in db.scalars(select(BoardMember).where(BoardMember.board_id == board.id))}
    for user_id, role in body.get("member_roles", {}).items():
        member = members.get(uuid.UUID(str(user_id)))
        if member is None:
            raise ValidationFailed("Project roles can only be assigned to current members.")
        member.role = str(role).strip()[:60] or "Member"
    board.role_requirements = [str(x).strip()[:60] for x in body.get("role_requirements", []) if str(x).strip()]
    db.commit()
    return next(x for x in ui_kanban_projects(db, p) if x["id"] == str(board.id))


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def ui_kanban_activity(db: Session, p: Principal) -> list[dict[str, Any]]:
    boards = [b.id for b in _boards_for(db, p)]
    if not boards:
        return []
    rows = db.execute(
        select(CardActivity, Card.title, User.full_name)
        .join(Card, Card.id == CardActivity.card_id)
        .join(User, User.id == CardActivity.actor_id)
        .where(Card.board_id.in_(boards))
        .order_by(CardActivity.at.desc())
        .limit(50)
    ).all()
    return [
        {"id": str(a.id), "member": n, "action": a.action.replace("_", " "), "target": t, "at": _iso(a.at)}
        for a, t, n in rows
    ]


def _column_for(b: Board, key: str) -> uuid.UUID:
    for col in b.columns:
        if _column_key(col.name) == key:
            return col.id
    raise ValidationFailed("This board has no such column.", code="UNKNOWN_COLUMN")


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def _one_card(db: Session, p: Principal, c: Card) -> dict[str, Any]:
    return next(t for t in ui_kanban_tasks(db, p) if t["id"] == str(c.id))


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def ui_kanban_move(db: Session, p: Principal, card_id: uuid.UUID, column: str) -> dict[str, Any]:
    c, b = _card_and_board(db, p, card_id)
    move_card(db, p, b, c, _column_for(b, column), 10_000)
    db.commit()
    return {"ok": True}


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def ui_kanban_create(db: Session, p: Principal, body: dict[str, Any]) -> dict[str, Any]:
    b = get_board(db, p, uuid.UUID(str(body["projectId"])), write=True)
    assignee = [uuid.UUID(body["assigneeId"])] if body.get("assigneeId") else []
    c = create_card(
        db,
        p,
        b,
        CardIn(
            column_id=_column_for(b, body.get("column") or "todo"),
            title=body["title"],
            description=body.get("description") or "",
            due_at=body.get("dueDate") or None,
            effort_hours=body.get("estimatedHours") or 0,
            labels=body.get("labels") or [],
            assignee_ids=assignee,
            checklist=body.get("checklist") or [],
        ),
    )
    if body.get("priority") in ("critical", "high", "medium", "low"):
        c.priority = body["priority"]
    db.commit()
    return _one_card(db, p, c)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def ui_kanban_update(db: Session, p: Principal, card_id: uuid.UUID, body: dict[str, Any]) -> dict[str, Any]:
    c, b = _card_and_board(db, p, card_id)
    patch: dict[str, Any] = {}
    for src, dst in (
        ("title", "title"),
        ("description", "description"),
        ("dueDate", "due_at"),
        ("estimatedHours", "effort_hours"),
        ("labels", "labels"),
        ("checklist", "checklist"),
    ):
        if src in body:
            patch[dst] = body[src]
    if "assigneeId" in body:
        patch["assignee_ids"] = [body["assigneeId"]] if body["assigneeId"] else []
    if patch:
        update_card(db, p, b, c, CardPatch(**patch))
    if body.get("priority") in ("critical", "high", "medium", "low"):
        c.priority = body["priority"]
    if body.get("column"):
        move_card(db, p, b, c, _column_for(b, body["column"]), 10_000)
    if body.get("comment"):
        db.add(CardComment(card_id=c.id, author_id=p.id, body=str(body["comment"])[:5000]))
        _collaboration_activity(db, c, p, "commented")
    db.commit()
    return _one_card(db, p, c)


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def ui_kanban_delete(db: Session, p: Principal, card_id: uuid.UUID) -> dict[str, Any]:
    c, b = _card_and_board(db, p, card_id)
    record(
        db,
        "collab.card_deleted",
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="card",
        target_id=c.id,
        summary=c.title,
    )
    db.delete(c)
    db.commit()
    return {"deleted": True}
