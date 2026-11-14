"""Small one-step actions (usually a single write plus its audit record) called straight from the views.

Split out of app/controllers/controllers.py so the controllers keep only the main business logic.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.controllers.access import can_view
from app.controllers.queries import get_board
from app.controllers.permissions import Principal
from app.models.models import (
    Assessment,
    AuthSession,
    Card,
    CardActivity,
    DiscussionThread,
    InstructorAssignment,
    Notification,
    TAAssignment,
    TimeEntry,
    User,
    UserRole,
)
from app.utils import NotFound, utcnow

# ==================================================================================================
# F1 / FR-01 — User Authentication
# ==================================================================================================


def sign_out_everywhere(db: Session, p: Principal) -> int:
    from app.controllers.controllers import record, revoke_all_sessions

    n = revoke_all_sessions(db, p.id, "logout_all")
    record(
        db,
        "auth.logout_everywhere",
        category="security",
        actor_id=p.id,
        institution_id=p.institution_id,
        ip=p.ip,
        summary=f"Signed out of {n} sessions",
    )
    return n


def revoke_own_session(db: Session, p: Principal, session_id: uuid.UUID) -> None:
    from app.controllers.controllers import record, revoke_session

    sess = db.get(AuthSession, session_id)
    if sess is None or sess.user_id != p.id:
        raise NotFound()
    revoke_session(db, sess, "user_revoked")
    record(
        db,
        "auth.session_revoked",
        category="security",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="session",
        target_id=session_id,
        ip=p.ip,
        summary="Session signed out",
    )


# ==================================================================================================
# F2 / FR-02 — Role-Based Access Control
# ==================================================================================================


def record_user_search(db: Session, p: Principal, q: str | None) -> bool:
    """Helpdesk searches are audited (user managers' own searches are not). Returns True if recorded."""
    from app.controllers.controllers import record

    if not (p.has("support.read") and not p.has("user.manage")):
        return False
    record(
        db,
        "read.user_search",
        category="read",
        actor_id=p.id,
        institution_id=p.institution_id,
        ip=p.ip,
        summary="Helpdesk user search",
        meta={"q_len": len(q or "")},
    )
    return True


# ==================================================================================================
# F3 / FR-03 — Profile and Notification Preferences
# ==================================================================================================


def touch_last_active(db: Session, user: User) -> None:
    """At most one write per user every five minutes."""
    now = utcnow()
    if user.last_active_at is None or now - user.last_active_at > timedelta(minutes=5):
        user.last_active_at = now
        db.commit()


# ==================================================================================================
# F4 / FR-04 — Course and Section Management
# ==================================================================================================


def sync_assignment(db: Session, ur: UserRole, role_key: str, actor_id: uuid.UUID | None) -> None:
    """Keep instructor_assignments / ta_assignments in step with section-scoped
    role grants (same transaction). The assignment tables answer 'who teaches
    this section'; the grant answers 'what may they do'."""
    if ur.scope_type != "section" or ur.scope_id is None:
        return
    if role_key == "instructor":
        row = db.scalar(
            select(InstructorAssignment).where(
                InstructorAssignment.section_id == ur.scope_id, InstructorAssignment.instructor_id == ur.user_id
            )
        )
        if row is None:
            db.add(InstructorAssignment(section_id=ur.scope_id, instructor_id=ur.user_id, assigned_by=actor_id))
    elif role_key == "teaching_assistant":
        can_grade = ur.granted_capabilities is None or "submission.grade" in ur.granted_capabilities
        ta = db.scalar(
            select(TAAssignment).where(TAAssignment.section_id == ur.scope_id, TAAssignment.ta_id == ur.user_id)
        )
        if ta is None:
            db.add(TAAssignment(section_id=ur.scope_id, ta_id=ur.user_id, can_grade=can_grade, assigned_by=actor_id))
        else:
            ta.can_grade = can_grade
    db.flush()


# ==================================================================================================
# F7 / FR-07 — Deadline Extension Workflow
# ==================================================================================================


# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)
def record_disputes_viewed(db: Session, p: Principal, count: int) -> None:
    from app.controllers.controllers import record

    record(
        db,
        "read.disputes_viewed",
        category="read",
        actor_id=p.id,
        institution_id=p.institution_id,
        ip=p.ip,
        summary="Helpdesk viewed extension disputes",
        meta={"count": count},
    )


# ==================================================================================================
# F16 / FR-16 — Time Tracking per Task
# ==================================================================================================


# Feature F16 / FR-16 — Time Tracking per Task (Owner: Member 3)
def delete_time_entry(db: Session, p: Principal, entry_id: uuid.UUID) -> None:
    e = db.get(TimeEntry, entry_id)
    if e is None or e.student_id != p.id:
        raise NotFound()
    db.delete(e)
    db.flush()


# ==================================================================================================
# F17 / FR-17 — Multi-Channel Reminders
# ==================================================================================================


def mark_all_notifications_read(db: Session, p: Principal) -> None:
    db.execute(
        update(Notification)
        .where(Notification.user_id == p.id, Notification.read_at.is_(None))
        .values(read_at=utcnow())
    )


# ==================================================================================================
# F19 / FR-19 — Group Project Task Board
# ==================================================================================================


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def add_card_comment(db: Session, p: Principal, card_id: uuid.UUID, text: str) -> Any:
    """Comment on a task-board card (board members only) and record it in the card's activity."""
    from app.models.models import Card, CardComment

    c = db.get(Card, card_id)
    if c is None:
        raise NotFound()
    get_board(db, p, c.board_id, write=True)
    cm = CardComment(card_id=c.id, author_id=p.id, body=text)
    db.add(cm)
    db.add(CardActivity(card_id=c.id, actor_id=p.id, action="commented", detail={}, at=utcnow()))
    db.flush()
    return cm


# Feature F19 / FR-19 — Group Project Task Board (Owner: Member 4)
def delete_card(db: Session, p: Principal, card_id: uuid.UUID) -> None:
    c = db.get(Card, card_id)
    if c is None:
        raise NotFound()
    get_board(db, p, c.board_id, write=True)
    db.delete(c)
    db.flush()


# ==================================================================================================
# F20 / FR-20 — Announcements and Discussion Threads
# ==================================================================================================


def start_thread(db: Session, p: Principal, assessment_id: uuid.UUID, title: str, body: str) -> DiscussionThread:
    """A new discussion thread on an assessment the caller can see."""
    a = db.get(Assessment, assessment_id)
    if a is None or not can_view(db, p, a):
        raise NotFound()
    t = DiscussionThread(assessment_id=a.id, author_id=p.id, title=title, body=body)
    db.add(t)
    db.flush()
    return t


# ==================================================================================================
# F25 / FR-25 — Audit Logs and System Configuration
# ==================================================================================================


def change_setting(db: Session, p: Principal, key: str, value: Any) -> Any:
    """Validates and stores an institution setting, audited with before/after. Returns the new value."""
    from app.controllers.controllers import record, set_setting

    old, new = set_setting(db, p.institution_id, key, value, p.id)
    record(
        db,
        "config.setting_changed",
        category="config",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="setting",
        target_id=key,
        ip=p.ip,
        summary=f"Setting {key} changed",
        meta={"before": old, "after": new},
    )
    return new


# ==================================================================================================
# EXTRA FEATURES — implemented in the code but outside the agreed F1–F25 list
# ==================================================================================================


# ==================================================================================================
# ML — Machine-Learning Models ML01–ML09   [extra feature, outside F1–F25]
# ==================================================================================================


def record_training_requested(db: Session, p: Principal, summary: str, meta: dict[str, Any]) -> None:
    """ML training runs on synthetic data and only produces candidates; requesting one is audited."""
    from app.controllers.controllers import record

    record(
        db,
        "config.ml_training_requested",
        category="config",
        actor_id=p.id,
        institution_id=p.institution_id,
        ip=p.ip,
        summary=summary,
        meta=meta,
    )
