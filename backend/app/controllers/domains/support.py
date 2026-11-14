"""Support tickets (F28)."""

# Support ticket business logic.
#
# Access rules
# - Any signed-in user may open a ticket about their own account and read,
#   comment on, or close their own tickets. They never see internal notes.
# - `support.read` lists and reads every ticket in the institution.
# - `support.manage` assigns, changes status/priority and adds internal notes.

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.controllers.constants import (
    MAX_OPEN_PER_USER,
    OPEN,
    UI_TICKET_CATEGORY,
    UI_TICKET_CATEGORY_IN,
    UI_TICKET_PRIORITY,
    UI_TICKET_STATUS,
)
from app.controllers.controllers import notify, record
from app.controllers.formatting import (
    _iso,
)
from app.controllers.permissions import (
    Principal,
    is_agent,
    load_principal,
    ui_flags,
)
from app.controllers.queries import (
    _role_label,
    confirmed_factors,
    get_ticket,
    ui_user_public,
)
from app.models.models import (
    ExtensionRequest,
    SupportTicket,
    TicketEvent,
    User,
)
from app.utils import (
    Conflict,
    PageParams,
    PermissionDenied,
    TooManyRequests,
    ValidationFailed,
    apply_sort,
    escape_like,
    paginate,
    utcnow,
)
from app.views.schemas import (
    TicketIn,
    TicketPatch,
)


def comment(db: Session, p: Principal, t: SupportTicket, body: str, internal: bool) -> SupportTicket:
    agent = p.has("support.manage")
    if internal and not agent:
        raise PermissionDenied("Only support staff can add internal notes.")
    if t.status == "closed" and not agent:
        raise Conflict("This ticket is closed. Open a new one if you still need help.", code="TICKET_CLOSED")
    _support_event(t, p, "comment", body=body.strip(), internal=internal)
    if t.requester_id == p.id and t.status == "waiting":
        _support_event(t, p, "status", from_value="waiting", to_value="open")
        t.status = "open"
    t.version += 1
    db.flush()
    if agent and not internal and t.requester_id != p.id:
        _notify_requester(db, t, f"ticket:{t.id}:v{t.version}")
    return t


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
def support_create(db: Session, p: Principal, body: TicketIn) -> SupportTicket:
    n_open = db.scalar(select(func.count()).where(SupportTicket.requester_id == p.id, SupportTicket.status.in_(OPEN)))
    if (n_open or 0) >= MAX_OPEN_PER_USER:
        raise TooManyRequests(
            f"You already have {MAX_OPEN_PER_USER} open tickets. Add to an existing one instead.",
        )
    if body.extension_id is not None:
        ext = db.get(ExtensionRequest, body.extension_id)
        if ext is None or ext.student_id != p.id:
            raise ValidationFailed("You can only link your own extension requests.", code="INVALID_EXTENSION")
    t = SupportTicket(
        institution_id=p.institution_id,
        requester_id=p.id,
        subject=body.subject.strip(),
        description=body.description.strip(),
        category=body.category,
        priority=body.priority,
        extension_id=body.extension_id,
    )
    t.events.append(TicketEvent(actor_id=p.id, kind="created", to_value="open"))
    db.add(t)
    db.flush()
    return t


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
def list_tickets(
    db: Session,
    p: Principal,
    params: PageParams,
    *,
    status: str | None,
    category: str | None,
    mine_only: bool,
    assigned_to_me: bool,
) -> tuple[list[SupportTicket], int]:
    stmt = select(SupportTicket).where(SupportTicket.institution_id == p.institution_id)
    if mine_only or not is_agent(p):
        stmt = stmt.where(SupportTicket.requester_id == p.id)
    if assigned_to_me:
        stmt = stmt.where(SupportTicket.assignee_id == p.id)
    if status == "active":
        stmt = stmt.where(SupportTicket.status.in_(OPEN))
    elif status:
        stmt = stmt.where(SupportTicket.status == status)
    if category:
        stmt = stmt.where(SupportTicket.category == category)
    if params.q:
        term = f"%{escape_like(params.q)}%"
        stmt = stmt.where(
            or_(SupportTicket.subject.ilike(term, escape="\\"), SupportTicket.description.ilike(term, escape="\\"))
        )
    stmt = apply_sort(
        stmt,
        params.sort,
        {"created": SupportTicket.created_at, "updated": SupportTicket.updated_at, "priority": SupportTicket.priority},
        SupportTicket.updated_at.desc(),
    )
    return paginate(db, stmt, params)


def _support_event(t: SupportTicket, p: Principal, kind: str, **kw: Any) -> None:
    t.events.append(TicketEvent(actor_id=p.id, kind=kind, **kw))


def _notify_requester(db: Session, t: SupportTicket, key: str) -> None:
    u = db.get(User, t.requester_id)
    if u is not None:
        notify(
            db,
            u,
            "ticket_update",
            {"subject": t.subject, "status": t.status.replace("_", " ")},
            data={"ticket_id": str(t.id)},
            idempotency_key=key,
        )


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
def support_update(db: Session, p: Principal, t: SupportTicket, body: TicketPatch) -> SupportTicket:
    db.refresh(t, with_for_update={"of": SupportTicket})
    if body.expected_version != t.version:
        raise Conflict("Someone else updated this ticket. Reload it and try again.", code="VERSION_CONFLICT")
    agent = p.has("support.manage")
    own = t.requester_id == p.id
    # Requesters may only close or reopen their own ticket.
    requester_ok = (
        own and not (body.priority or body.assignee_id or body.unassign) and body.status in ("closed", "open")
    )
    if not agent and not requester_ok:
        raise PermissionDenied()
    changed = False
    if body.status and body.status != t.status:
        _support_event(t, p, "status", from_value=t.status, to_value=body.status)
        t.status = body.status
        t.resolved_at = utcnow() if body.status in ("resolved", "closed") else None
        changed = True
    if body.priority and body.priority != t.priority:
        _support_event(t, p, "priority", from_value=t.priority, to_value=body.priority)
        t.priority = body.priority
    if body.unassign and t.assignee_id is not None:
        _support_event(t, p, "assigned", from_value=str(t.assignee_id), to_value=None)
        t.assignee_id = None
    elif body.assignee_id and body.assignee_id != t.assignee_id:
        target = db.get(User, body.assignee_id)
        if target is None or target.institution_id != p.institution_id:
            raise ValidationFailed("Choose a member of the support team.", code="INVALID_ASSIGNEE")

        if not load_principal(db, target, None).has("support.manage"):
            raise ValidationFailed("That person can't work support tickets.", code="INVALID_ASSIGNEE")
        _support_event(
            t, p, "assigned", from_value=str(t.assignee_id) if t.assignee_id else None, to_value=str(target.id)
        )
        t.assignee_id = target.id
    t.version += 1
    db.flush()
    if changed and not own:
        _notify_requester(db, t, f"ticket:{t.id}:v{t.version}")
    if agent:
        record(
            db,
            "support.ticket_updated",
            category="access",
            actor_id=p.id,
            institution_id=p.institution_id,
            target_type="support_ticket",
            target_id=t.id,
            ip=p.ip,
            summary=f"Ticket updated ({t.status})",
        )
    return t


def visible_events(p: Principal, t: SupportTicket) -> list[TicketEvent]:
    return [e for e in t.events if is_agent(p) or not e.internal]


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
def _ticket_out(db: Session, p: Principal, t: SupportTicket) -> dict[str, Any]:
    req = db.get(User, t.requester_id)
    asg = db.get(User, t.assignee_id) if t.assignee_id else None
    agent = is_agent(p)
    events = db.scalars(select(TicketEvent).where(TicketEvent.ticket_id == t.id).order_by(TicketEvent.created_at)).all()
    people = {u.id: u for u in db.scalars(select(User).where(User.id.in_({e.actor_id for e in events if e.actor_id})))}
    conv = [
        {"author": req.full_name if req else "", "role": "requester", "text": t.description, "at": _iso(t.created_at)}
    ]
    for e in events:
        if e.kind != "comment" or (e.internal and not agent):
            continue
        u = people.get(e.actor_id) if e.actor_id else None
        conv.append(
            {
                "author": u.full_name if u else "System",
                "role": "support" if e.actor_id != t.requester_id else "requester",
                "text": e.body,
                "at": _iso(e.created_at),
                "internal": e.internal,
            }
        )
    return {
        "id": str(t.id),
        "userId": str(t.requester_id),
        "userName": req.full_name if req else "",
        "userRole": _role_label(db, req) if req else "",
        "category": UI_TICKET_CATEGORY.get(t.category, "general"),
        "subject": t.subject,
        "description": t.description,
        "priority": UI_TICKET_PRIORITY.get(t.priority, "medium"),
        "status": "escalated"
        if t.priority == "urgent" and t.status in ("open", "in_progress")
        else UI_TICKET_STATUS.get(t.status, "open"),
        "assignee": asg.full_name if asg else "Unassigned",
        "createdAt": _iso(t.created_at),
        "updatedAt": _iso(t.updated_at),
        "version": t.version,
        "conversation": conv,
    }


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
def ui_tickets(db: Session, p: Principal) -> list[dict[str, Any]]:
    stmt = select(SupportTicket).where(SupportTicket.institution_id == p.institution_id)
    if not is_agent(p):
        stmt = stmt.where(SupportTicket.requester_id == p.id)
    return [_ticket_out(db, p, t) for t in db.scalars(stmt.order_by(SupportTicket.updated_at.desc()).limit(500))]


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
def ui_create_ticket(
    db: Session, p: Principal, subject: str, description: str, category: str, priority: str
) -> dict[str, Any]:
    pr = {"critical": "urgent", "medium": "normal"}.get(priority, priority if priority in ("low", "high") else "normal")
    t = support_create(
        db,
        p,
        TicketIn(
            subject=subject, description=description, category=UI_TICKET_CATEGORY_IN.get(category, "other"), priority=pr
        ),
    )
    db.commit()
    return _ticket_out(db, p, t)


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
def ui_reply_ticket(
    db: Session, p: Principal, ticket_id: uuid.UUID, text: str, internal: bool = False
) -> dict[str, Any]:
    t = get_ticket(db, p, ticket_id)
    comment(db, p, t, text, internal)
    db.commit()
    return _ticket_out(db, p, t)


# Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]
def ui_ticket_status(db: Session, p: Principal, ticket_id: uuid.UUID, status: str) -> dict[str, Any]:
    t = get_ticket(db, p, ticket_id)
    patch: dict[str, Any] = {"expected_version": t.version}
    if status == "escalated":
        patch.update(priority="urgent", status="in_progress")
    else:
        patch["status"] = {"pending": "in_progress"}.get(status, status)
    support_update(db, p, t, TicketPatch(**patch))
    db.commit()
    return _ticket_out(db, p, t)


def ui_support_lookup(db: Session, p: Principal, q: str) -> list[dict[str, Any]]:
    """Support agents find an account by name or email (identity and access only: no academic data)."""
    if not (p.has("support.read") or p.has("user.manage")):
        raise PermissionDenied()
    term = q.strip().lower()
    if len(term) < 2:
        return []
    like = f"%{escape_like(term)}%"
    users = db.scalars(
        select(User)
        .where(
            User.institution_id == p.institution_id,
            or_(func.lower(User.full_name).like(like, escape="\\"), func.lower(User.email).like(like, escape="\\")),
        )
        .order_by(User.full_name)
        .limit(25)
    ).all()
    record(
        db,
        "support.user_lookup",
        category="read",
        actor_id=p.id,
        institution_id=p.institution_id,
        ip=p.ip,
        summary=f"Looked up accounts ({len(users)} found)",
    )
    db.commit()
    out = []
    for u in users:
        row = ui_user_public(db, u)
        up = load_principal(db, u, None)
        row["permissions"] = sorted(k for k, v in ui_flags(up).items() if v)
        row["mfaEnrolled"] = bool(confirmed_factors(db, u.id))
        out.append(row)
    return out
