"""Groups for a group project, each with its own board and chat (feature 19)."""

from __future__ import annotations

import random
import uuid
from collections import defaultdict
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.controllers.assessments import active_students, assessment_course
from app.controllers.course_access import Principal, can_on_section, is_enrolled, section_ctx, section_ids_stmt
from app.controllers.course_queries import audit
from app.controllers.exceptions import NotFound, ValidationFailed
from app.controllers.formatting import iso
from app.controllers.kanban import new_columns, open_board
from app.controllers.messages import _conversation_cards
from app.controllers.profile import initials_of
from app.controllers.queries import load_users
from app.controllers.reminders import notify
from app.models import Assessment, BoardMember, Conversation, ConversationMember, Enrollment, ProjectBoard, User

GROUP_PROJECT_KINDS = ("project", "presentation")
GROUP_SIZE_MIN, GROUP_SIZE_MAX = 2, 10


def _group_project(db: Session, p: Principal, assessment_id: uuid.UUID) -> Assessment:
    """A group project in a section the caller manages boards for (404 otherwise)."""
    a = db.get(Assessment, assessment_id)
    if a is None or a.kind not in GROUP_PROJECT_KINDS or a.canceled_at is not None:
        raise NotFound()
    if not can_on_section(p, "board.manage", section_ctx(db, a.section_id)):
        raise NotFound()
    return a


def _group_project_card(db: Session, a: Assessment) -> dict[str, Any]:
    students = dict(
        db.execute(
            select(User.id, User.full_name)
            .join(Enrollment, Enrollment.student_id == User.id)
            .where(Enrollment.section_id == a.section_id, Enrollment.status == "active")
            .order_by(User.full_name)
        )
        .tuples()
        .all()
    )
    boards = list(
        db.scalars(
            select(ProjectBoard)
            .where(ProjectBoard.assessment_id == a.id)
            .order_by(ProjectBoard.created_at, ProjectBoard.title)
        )
    )
    members: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    if boards:
        for board_id, uid in db.execute(
            select(BoardMember.board_id, BoardMember.user_id).where(BoardMember.board_id.in_([b.id for b in boards]))
        ):
            if uid in students:
                members[board_id].append(uid)
    placed = {uid for ids in members.values() for uid in ids}

    def person(uid: uuid.UUID) -> dict[str, str]:
        return {"id": str(uid), "name": students[uid], "initials": initials_of(students[uid])}

    return {
        "assessmentId": str(a.id),
        "title": a.title,
        "kind": a.kind,
        "courseCode": assessment_course(db, a).code,
        "dueAt": iso(a.due_at),
        "students": len(students),
        "groups": [
            {
                "id": str(b.id),
                "name": b.title,
                "members": sorted((person(u) for u in members[b.id]), key=lambda m: m["name"]),
            }
            for b in boards
        ],
        "unassigned": [person(u) for u in students if u not in placed],
    }


def project_groups(db: Session, p: Principal) -> list[dict[str, Any]]:
    sections = list(db.scalars(section_ids_stmt(p, "board.manage")))
    if not sections:
        return []
    projects = db.scalars(
        select(Assessment)
        .where(
            Assessment.section_id.in_(sections),
            Assessment.kind.in_(GROUP_PROJECT_KINDS),
            Assessment.canceled_at.is_(None),
        )
        .order_by(Assessment.due_at)
    )
    return [_group_project_card(db, a) for a in projects]


def _chat_members(db: Session, board: ProjectBoard) -> set[uuid.UUID]:
    """The group, and the teacher who made it."""
    members = set(db.scalars(select(BoardMember.user_id).where(BoardMember.board_id == board.id)))
    return members | ({board.created_by} if board.created_by else set())


def _sync_board_chat(db: Session, board: ProjectBoard) -> None:
    """Keep an existing group chat's members in step with the group (chats are created on first open)."""
    conversation = db.scalar(select(Conversation).where(Conversation.board_id == board.id))
    if conversation is None:
        return
    want = _chat_members(db, board)
    have = {m.user_id: m for m in conversation.members}
    conversation.members.extend(ConversationMember(user_id=uid) for uid in want - set(have))
    for uid in set(have) - want:
        conversation.members.remove(have[uid])


def assign_project_groups(db: Session, p: Principal, assessment_id: uuid.UUID, group_size: int) -> dict[str, Any]:
    """Place every enrolled student without a group into one, at random. Existing groups are topped up first; a
    single leftover joins the smallest group; new groups differ in size by at most one. Each new group gets its
    own task board. Safe to run again after students join."""
    a = _group_project(db, p, assessment_id)
    if not GROUP_SIZE_MIN <= group_size <= GROUP_SIZE_MAX:
        raise ValidationFailed(f"Choose a group size from {GROUP_SIZE_MIN} to {GROUP_SIZE_MAX}.", code="BAD_GROUP_SIZE")
    enrolled = {s.id for s in active_students(db, a.section_id)}
    boards = list(
        db.scalars(
            select(ProjectBoard)
            .where(ProjectBoard.assessment_id == a.id)
            .order_by(ProjectBoard.created_at, ProjectBoard.title)
        )
    )
    members: dict[uuid.UUID, list[uuid.UUID]] = {b.id: [] for b in boards}
    if boards:
        for board_id, uid in db.execute(
            select(BoardMember.board_id, BoardMember.user_id).where(BoardMember.board_id.in_(list(members)))
        ):
            if uid in enrolled:
                members[board_id].append(uid)
    waiting = sorted(enrolled - {u for ids in members.values() for u in ids}, key=str)
    random.shuffle(waiting)
    placed: list[tuple[uuid.UUID, ProjectBoard]] = []

    def put(student: uuid.UUID, board: ProjectBoard) -> None:
        db.add(BoardMember(board_id=board.id, user_id=student, role="Member"))
        members[board.id].append(student)
        placed.append((student, board))

    while waiting and (open_groups := [b for b in boards if len(members[b.id]) < group_size]):
        put(waiting.pop(), min(open_groups, key=lambda b: len(members[b.id])))
    if len(waiting) == 1 and boards:
        put(waiting.pop(), min(boards, key=lambda b: len(members[b.id])))
    if waiting:
        count = max(1, -(-len(waiting) // group_size))
        if len(waiting) > 1 and len(waiting) / count < GROUP_SIZE_MIN:
            count = max(1, len(waiting) // GROUP_SIZE_MIN)
        new = []
        for k in range(count):
            board = ProjectBoard(
                section_id=a.section_id,
                assessment_id=a.id,
                title=f"{a.title[:100]} — Group {len(boards) + k + 1}",
                created_by=p.id,
                columns=new_columns(),
            )
            db.add(board)
            new.append(board)
        db.flush()
        for board in new:
            members[board.id] = []
        for i, student in enumerate(waiting):
            put(student, new[i % count])
        boards += new
    db.flush()
    course = assessment_course(db, a).code
    touched = {b.id: b for _, b in placed}
    for board in touched.values():
        _sync_board_chat(db, board)
    people = load_users(db, [s for s, _ in placed])
    for student, board in placed:
        if student in people:
            notify(
                db,
                people[student],
                "group_assigned",
                {"group": board.title, "course": course, "title": a.title},
                data={"board_id": str(board.id), "assessment_id": str(a.id)},
                idempotency_key=f"group:{board.id}:{student}",
            )
    audit(
        db,
        p,
        "collab.groups_assigned",
        "academic",
        f"{len(placed)} student(s) placed into {len(touched)} group(s) for {a.title}",
        target_type="assessment",
        target_id=a.id,
        meta={"group_size": group_size, "placed": len(placed), "groups": len(boards)},
    )
    db.flush()
    return {**_group_project_card(db, a), "placed": len(placed)}


def move_group_member(
    db: Session, p: Principal, assessment_id: uuid.UUID, student_id: uuid.UUID, board_id: uuid.UUID
) -> dict[str, Any]:
    a = _group_project(db, p, assessment_id)
    boards = {b.id: b for b in db.scalars(select(ProjectBoard).where(ProjectBoard.assessment_id == a.id))}
    target = boards.get(board_id)
    if target is None:
        raise NotFound()
    if not is_enrolled(db, student_id, a.section_id):
        raise ValidationFailed("That student isn't enrolled in this section.", code="MEMBER_NOT_ENROLLED")
    current = list(
        db.scalars(select(BoardMember).where(BoardMember.user_id == student_id, BoardMember.board_id.in_(list(boards))))
    )
    if [m.board_id for m in current] == [target.id]:
        return _group_project_card(db, a)
    left = {m.board_id for m in current if m.board_id != target.id}
    for m in current:
        if m.board_id != target.id:
            db.delete(m)
    if not any(m.board_id == target.id for m in current):
        db.add(BoardMember(board_id=target.id, user_id=student_id, role="Member"))
    db.flush()
    for bid in left | {target.id}:
        _sync_board_chat(db, boards[bid])
    student = db.get(User, student_id)
    if student is not None:
        notify(
            db,
            student,
            "group_assigned",
            {"group": target.title, "course": assessment_course(db, a).code, "title": a.title},
            data={"board_id": str(target.id), "assessment_id": str(a.id)},
        )
    audit(
        db,
        p,
        "collab.group_member_moved",
        "academic",
        f"Student moved to {target.title}",
        target_type="board",
        target_id=target.id,
        meta={"student_id": str(student_id)},
    )
    db.flush()
    return _group_project_card(db, a)


def project_chat(db: Session, p: Principal, board_id: uuid.UUID) -> dict[str, Any]:
    """The group's chat, created on first open with every member and the board's creator."""
    board = open_board(db, p, board_id)
    conversation = db.scalar(select(Conversation).where(Conversation.board_id == board.id))
    if conversation is None:
        conversation = Conversation(
            institution_id=p.institution_id,
            board_id=board.id,
            subject=f"{board.title} group chat",
            members=[ConversationMember(user_id=u) for u in _chat_members(db, board)],
        )
        db.add(conversation)
        db.flush()
    if not db.get(ConversationMember, (conversation.id, p.id)):
        conversation.members.append(ConversationMember(user_id=p.id))  # course staff joining to help
        db.flush()
    return _conversation_cards(db, p, [conversation.id])[0]
