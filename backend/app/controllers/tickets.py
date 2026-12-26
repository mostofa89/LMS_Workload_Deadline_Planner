"""Support tickets, and finding an account for support staff (feature 28)."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.controllers.course_access import Principal, principal_of
from app.controllers.course_queries import audit
from app.controllers.exceptions import Conflict, NotFound, PermissionDenied, TooManyRequests
from app.controllers.formatting import iso
from app.controllers.messages import escape_like, role_labels
from app.controllers.people import users_public
from app.controllers.profile_navigation import ui_flags
from app.controllers.queries import user_names
from app.controllers.reminders import notify
from app.database import utcnow
from app.models import MfaFactor, SupportTicket, TicketEvent, User

OPEN_TICKET_STATES = ("open", "in_progress", "waiting")
TICKET_TARGET_HOURS = {"urgent": 4, "high": 24, "normal": 72, "low": 120}
UI_TICKET_CATEGORY = {
    "account": "login_problem",
    "access": "access_problem",
    "extension_dispute": "extension_dispute",
    "deadline": "grade_issue",
    "technical": "general",
    "other": "general",
}
UI_TICKET_CATEGORY_IN = {
    "login_problem": "account",
    "access_problem": "access",
    "extension_dispute": "extension_dispute",
    "grade_issue": "deadline",
    "general": "other",
}
UI_TICKET_PRIORITY = {"urgent": "critical", "high": "high", "normal": "medium", "low": "low"}
UI_TICKET_PRIORITY_IN = {v: k for k, v in UI_TICKET_PRIORITY.items()}
UI_TICKET_STATUS = {
    "open": "open",
    "in_progress": "pending",
    "waiting": "pending",
    "resolved": "resolved",
    "closed": "resolved",
}
UI_TICKET_STATUS_IN = {"open": "open", "pending": "in_progress", "resolved": "resolved", "escalated": "in_progress"}


def _ticket_cards(db: Session, p: Principal, tickets: list[SupportTicket]) -> list[dict[str, Any]]:
    agent = p.has("support.read")
    people = (
        {t.requester_id for t in tickets}
        | {t.assignee_id for t in tickets if t.assignee_id}
        | {e.actor_id for t in tickets for e in t.events if e.actor_id}
    )
    names = user_names(db, people)
    labels = role_labels(db, [t.requester_id for t in tickets])
    out = []
    for t in tickets:
        conversation: list[dict[str, Any]] = [
            {
                "author": names.get(t.requester_id, ""),
                "role": "requester",
                "text": t.description,
                "at": iso(t.created_at),
            }
        ]
        conversation += [
            {
                "author": names.get(e.actor_id, "System") if e.actor_id else "System",
                "role": "requester" if e.actor_id == t.requester_id else "support",
                "text": e.body,
                "at": iso(e.created_at),
                "internal": e.internal,
            }
            for e in t.events
            if e.kind == "comment" and (agent or not e.internal)
        ]
        escalated = t.priority == "urgent" and t.status in ("open", "in_progress")
        out.append(
            {
                "id": str(t.id),
                "userId": str(t.requester_id),
                "userName": names.get(t.requester_id, ""),
                "userRole": labels.get(t.requester_id, ""),
                "category": UI_TICKET_CATEGORY.get(t.category, "general"),
                "subject": t.subject,
                "description": t.description,
                "priority": UI_TICKET_PRIORITY.get(t.priority, "medium"),
                "status": "escalated" if escalated else UI_TICKET_STATUS.get(t.status, "open"),
                "assignee": names.get(t.assignee_id, "Unassigned") if t.assignee_id else "Unassigned",
                "createdAt": iso(t.created_at),
                "updatedAt": iso(t.updated_at),
                "version": t.version,
                "conversation": conversation,
            }
        )
    return out


def tickets(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Agents see the institution's queue; everyone else sees their own tickets."""
    stmt = (
        select(SupportTicket)
        .where(SupportTicket.institution_id == p.institution_id)
        .options(selectinload(SupportTicket.events))
    )
    if not p.has("support.read"):
        stmt = stmt.where(SupportTicket.requester_id == p.id)
    return _ticket_cards(db, p, list(db.scalars(stmt.order_by(SupportTicket.updated_at.desc()).limit(500))))


def _ticket(db: Session, p: Principal, ticket_id: uuid.UUID) -> SupportTicket:
    ticket = db.scalar(select(SupportTicket).where(SupportTicket.id == ticket_id).with_for_update(of=SupportTicket))
    if (
        ticket is None
        or ticket.institution_id != p.institution_id
        or not (ticket.requester_id == p.id or p.has("support.read"))
    ):
        raise NotFound()
    return ticket


def create_ticket(
    db: Session, p: Principal, subject: str, description: str, category: str, priority: str
) -> dict[str, Any]:
    open_count = (
        db.scalar(
            select(func.count()).where(SupportTicket.requester_id == p.id, SupportTicket.status.in_(OPEN_TICKET_STATES))
        )
        or 0
    )
    if open_count >= 10:
        raise TooManyRequests("You already have 10 open tickets. Add to an existing one instead.")
    ticket = SupportTicket(
        institution_id=p.institution_id,
        requester_id=p.id,
        subject=subject.strip(),
        description=description.strip(),
        category=UI_TICKET_CATEGORY_IN.get(category, "other"),
        priority=UI_TICKET_PRIORITY_IN.get(priority, "normal"),
    )
    ticket.events.append(TicketEvent(actor_id=p.id, kind="created", to_value="open"))
    db.add(ticket)
    db.flush()
    return _ticket_cards(db, p, [ticket])[0]


def reply_ticket(db: Session, p: Principal, ticket_id: uuid.UUID, text: str, internal: bool) -> dict[str, Any]:
    """A comment. Internal notes are for agents only; an agent's public reply notifies the requester."""
    ticket = _ticket(db, p, ticket_id)
    agent = p.has("support.manage")
    if internal and not agent:
        raise PermissionDenied("Only support staff can add internal notes.")
    if ticket.status == "closed" and not agent:
        raise Conflict("This ticket is closed. Open a new one if you still need help.", code="TICKET_CLOSED")
    ticket.events.append(TicketEvent(actor_id=p.id, kind="comment", body=text.strip(), internal=internal))
    if ticket.requester_id == p.id and ticket.status == "waiting":
        ticket.events.append(TicketEvent(actor_id=p.id, kind="status", from_value="waiting", to_value="open"))
        ticket.status = "open"
    ticket.version += 1
    db.flush()
    if agent and not internal and ticket.requester_id != p.id:
        _notify_requester(db, ticket)
    return _ticket_cards(db, p, [ticket])[0]


def _notify_requester(db: Session, ticket: SupportTicket) -> None:
    requester = db.get(User, ticket.requester_id)
    if requester is not None:
        notify(
            db,
            requester,
            "ticket_update",
            {"subject": ticket.subject, "status": ticket.status.replace("_", " ")},
            data={"ticket_id": str(ticket.id)},
            idempotency_key=f"ticket:{ticket.id}:v{ticket.version}",
        )


def set_ticket_status(db: Session, p: Principal, ticket_id: uuid.UUID, status: str) -> dict[str, Any]:
    """Agents change any status (escalated = urgent priority); requesters may only reopen or resolve their own."""
    ticket = _ticket(db, p, ticket_id)
    agent, own = p.has("support.manage"), ticket.requester_id == p.id
    if not agent and not (own and status in ("open", "resolved")):
        raise PermissionDenied()
    if status == "escalated" and ticket.priority != "urgent":
        ticket.events.append(TicketEvent(actor_id=p.id, kind="priority", from_value=ticket.priority, to_value="urgent"))
        ticket.priority = "urgent"
    new = UI_TICKET_STATUS_IN[status]
    changed = new != ticket.status
    if changed:
        ticket.events.append(TicketEvent(actor_id=p.id, kind="status", from_value=ticket.status, to_value=new))
        ticket.status = new
        ticket.resolved_at = utcnow() if new == "resolved" else None
    ticket.version += 1
    if changed and not own:
        _notify_requester(db, ticket)
    if agent:
        audit(
            db,
            p,
            "support.ticket_updated",
            "access",
            f"Ticket updated ({ticket.status})",
            target_type="support_ticket",
            target_id=ticket.id,
        )
    db.flush()
    return _ticket_cards(db, p, [ticket])[0]


def support_user_lookup(db: Session, p: Principal, q: str) -> list[dict[str, Any]]:
    """Agents find an account by name or email: identity and access only, no academic data. Audited."""
    if not p.has("user.manage"):
        p.require("support.read")
    term = q.strip().lower()
    if len(term) < 2:
        return []
    like = f"%{escape_like(term)}%"
    users = list(
        db.scalars(
            select(User)
            .where(
                User.institution_id == p.institution_id,
                or_(func.lower(User.full_name).like(like, escape="\\"), func.lower(User.email).like(like, escape="\\")),
            )
            .order_by(User.full_name)
            .limit(25)
        )
    )
    audit(db, p, "support.user_lookup", "read", f"Looked up accounts ({len(users)} found)", meta={"q_len": len(term)})
    with_mfa = set(
        db.scalars(
            select(MfaFactor.user_id).where(
                MfaFactor.user_id.in_([u.id for u in users]), MfaFactor.confirmed_at.is_not(None)
            )
        )
    )
    rows = users_public(db, users)
    for row, user in zip(rows, users, strict=True):
        flags = ui_flags(principal_of(db, user).caps)
        row["permissions"] = sorted(k for k, on in flags.items() if on)
        row["mfaEnrolled"] = user.id in with_mfa
    return rows
