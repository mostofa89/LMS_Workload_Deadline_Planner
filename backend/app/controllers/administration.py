"""The administrator's and the help desk's work: user lists, permission switches (feature 2), the audit log (feature 25),
support tickets (feature 28), and sign-up keys and family codes (feature 31).
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from typing import Any

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session, selectinload

from app.controllers import controls
from app.controllers.community import AVATAR_COLORS, escape_like, role_labels
from app.controllers.dashboard import linked_student, notify, template_overrides, user_names
from app.controllers.security import (
    ADMIN_CAPS,
    DEFAULT_ROLE_CAPS,
    KNOWN_CAPABILITIES,
    NOTIFICATION_TEMPLATES,
    ROLE_LABELS,
    ROLE_PRECEDENCE,
    SYSTEM_ROLES,
    TA_CAPS,
    UI_PERMISSIONS,
    Conflict,
    NotFound,
    PermissionDenied,
    Principal,
    TooManyRequests,
    ValidationFailed,
    audit,
    current_term,
    get_setting,
    grant_role,
    initials_of,
    iso,
    normalize_email,
    principal_of,
    role_caps,
    role_keys_by_user,
    ui_flags,
    zone,
)
from app.database import utcnow
from app.models import (
    AuthSession,
    EmailVerificationToken,
    GuardianInvite,
    JobRun,
    MfaFactor,
    NotificationDelivery,
    OtpChallenge,
    PasswordResetToken,
    PermissionOverride,
    Record,
    RegistrationKey,
    Role,
    SupportTicket,
    TicketEvent,
    User,
    UserRole,
    WebauthnChallenge,
)
from app.views.schemas import Principal as SignedInUser


# ==================================================================================================
# How people are shown in lists on the web pages (feature 2).
# ==================================================================================================


def users_public(db: Session, users: list[User], principal: Principal | None = None) -> list[dict[str, Any]]:
    """The web UI's `User` / `UserRow` shape for many users, with batched role and term lookups."""
    keys_by_user = role_keys_by_user(db, [u.id for u in users])
    terms: dict[uuid.UUID, Any] = {}
    out = []
    for u in users:
        keys = sorted(principal.role_keys if principal and principal.id == u.id else keys_by_user.get(u.id, set()))
        role = next((k for k in ROLE_PRECEDENCE if k in keys), keys[0] if keys else "student")
        row: dict[str, Any] = {
            "id": str(u.id),
            "name": u.full_name,
            "email": u.email,
            "role": role,
            "roleName": ROLE_LABELS.get(role, role.replace("_", " ").title()),
            "roles": keys,
            "department": u.department or None,
            "avatarInitials": u.avatar_initials or initials_of(u.full_name),
            "title": u.title or ROLE_LABELS.get(role, ""),
            "status": u.status,
            "lastActive": iso(u.last_active_at or u.last_login_at),
            "created_at": iso(u.created_at),
            "timezone": u.timezone,
        }
        if "student" in keys:
            if u.institution_id not in terms:
                terms[u.institution_id] = current_term(db, u.institution_id)
            term = terms[u.institution_id]
            row["studentId"] = u.external_id
            if term is not None:
                row["semester"] = term.name
        elif u.external_id:
            row["employeeId"] = u.external_id
        if role == "parent":
            student = linked_student(db, u.id)
            row["linkedStudentId"] = (student.external_id or str(student.id)) if student else None
        out.append(row)
    return out


# ==================================================================================================
# Support tickets, and finding an account for support staff (feature 28).
# ==================================================================================================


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


# ==================================================================================================
# The audit log and the numbers on the administrator's page (feature 25).
# ==================================================================================================


def audit_logs(db: Session, p: Principal, limit: int = 300) -> list[dict[str, Any]]:
    """Full detail for `audit.read`; `audit.read_minimal` sees security and access events without IPs."""
    full = p.has("audit.read")
    if not full and not p.has("audit.read_minimal"):
        raise PermissionDenied()
    stmt = select(Record).where(Record.institution_id == p.institution_id)
    if not full:
        stmt = stmt.where(Record.category.in_(("security", "access")))
    rows = list(db.scalars(stmt.order_by(Record.created_at.desc()).limit(limit)))
    actors = {r.actor_id for r in rows if r.actor_id}
    names = user_names(db, actors)
    keys = role_keys_by_user(db, actors)
    out = []
    for r in rows:
        failed = any(w in r.action for w in ("fail", "denied", "locked", "rejected", "reuse"))
        warning = any(w in r.action for w in ("reset", "revoke", "escalat", "disable"))
        role = (
            next((k for k in ROLE_PRECEDENCE if k in keys.get(r.actor_id, set())), "system") if r.actor_id else "system"
        )
        out.append(
            {
                "id": str(r.id),
                "timestamp": iso(r.created_at),
                "user": names.get(r.actor_id, "System") if r.actor_id else "System",
                "role": role,
                "action": r.action,
                "category": r.category,
                "resource": f"{r.target_type}:{r.target_id}" if r.target_type else "",
                "ip": (r.ip or "") if full else "",
                "status": "failed" if failed else "warning" if warning else "success",
                "details": r.summary,
            }
        )
    return out


def admin_overview(db: Session, p: Principal) -> dict[str, Any]:
    p.require("user.manage")
    tz = zone(p.user.timezone)
    today = utcnow().astimezone(tz).date()
    created = list(db.scalars(select(User.created_at).where(User.institution_id == p.institution_id)))
    growth = []
    for back in range(5, -1, -1):
        year, month = today.year, today.month - back
        while month <= 0:
            year, month = year - 1, month + 12
        end = datetime(year + (month == 12), month % 12 + 1, 1, tzinfo=tz)
        growth.append({"month": f"{date(year, month, 1):%b}", "users": sum(1 for c in created if c < end)})
    per_role = db.execute(
        select(Role.key, func.count(func.distinct(UserRole.user_id)))
        .join(UserRole, UserRole.role_id == Role.id)
        .join(User, User.id == UserRole.user_id)
        .where(User.institution_id == p.institution_id)
        .group_by(Role.key)
    ).all()
    jobs = db.execute(
        select(JobRun.job_name, func.max(JobRun.finished_at))
        .where(JobRun.status == "succeeded")
        .group_by(JobRun.job_name)
    ).all()
    active = (
        db.scalar(
            select(func.count()).where(
                User.institution_id == p.institution_id, User.last_active_at >= utcnow() - timedelta(minutes=15)
            )
        )
        or 0
    )
    open_tickets = (
        db.scalar(
            select(func.count()).where(
                SupportTicket.institution_id == p.institution_id, SupportTicket.status.in_(OPEN_TICKET_STATES)
            )
        )
        or 0
    )
    overrides = template_overrides(db, p.institution_id)
    return {
        "userGrowth": growth,
        "roleDistribution": [
            {"name": ROLE_LABELS.get(k, k), "value": n, "color": AVATAR_COLORS[i % len(AVATAR_COLORS)]}
            for i, (k, n) in enumerate(sorted(per_role))
        ],
        "activeNow": active,
        "totalUsers": len(created),
        "openTickets": open_tickets,
        "jobs": [{"job": j, "lastFinishedAt": iso(t)} for j, t in jobs],
        "notificationTemplates": [
            {
                "kind": k,
                "title": (overrides.get(k) or {}).get("title", NOTIFICATION_TEMPLATES[k]["title"]),
                "body": (overrides.get(k) or {}).get("body", NOTIFICATION_TEMPLATES[k]["body"]),
            }
            for k in NOTIFICATION_TEMPLATES
        ],
    }


def retention_cleanup(db: Session, now: datetime | None = None) -> dict[str, int]:
    """Worker job (nightly): expired sessions, codes and links go after 30 days, passkey challenges after a day, and
    the stored text of emails after a week."""
    now = now or utcnow()
    cutoff = now - timedelta(days=30)
    done = {
        model.__tablename__: db.execute(delete(model).where(model.expires_at < before)).rowcount
        for model, before in (
            (AuthSession, cutoff),
            (OtpChallenge, cutoff),
            (PasswordResetToken, cutoff),
            (EmailVerificationToken, cutoff),
            (WebauthnChallenge, now - timedelta(days=1)),
        )
    }
    old = (NotificationDelivery.created_at < now - timedelta(days=7)) & NotificationDelivery.body.is_not(None)
    waiting = NotificationDelivery.status.in_(("queued", "deferred"))
    done["email_texts"] = db.execute(update(NotificationDelivery).where(old, ~waiting).values(body=None)).rowcount
    return done


# ==================================================================================================
# The permission switches of each built-in role, and who is an administrator (feature 2).
# ==================================================================================================


ADMIN_ROLES = ("admin", "superadmin")
# Only administrators have these, so only someone who has one can give it to a role.
GOVERNANCE_CAPS = (ADMIN_CAPS | {"admin.manage"}).difference(*(DEFAULT_ROLE_CAPS[key] for key in DEFAULT_ROLE_CAPS if key not in ADMIN_ROLES))
# Without these a student or a guardian could not use the app at all.
PROTECTED_CAPS = {"self.read", "guardian.read_linked"}


def list_users(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require("user.manage")
    stmt = select(User).where(User.institution_id == p.institution_id).order_by(User.full_name).limit(2000)
    return users_public(db, list(db.scalars(stmt)))


def set_user_status(db: Session, actor: SignedInUser, user_id: uuid.UUID, status: str, reason: str) -> dict[str, Any]:
    return users_public(db, [controls.admin_set_user_status(db, actor, user_id, status, reason)])[0]


def _permission_override(db: Session, p: Principal, role_key: str) -> PermissionOverride | None:
    p.require("role.manage")
    if role_key not in SYSTEM_ROLES:
        raise NotFound("We couldn't find that role.", code="ROLE_NOT_FOUND")
    return db.get(PermissionOverride, (p.institution_id, role_key))


def role_permissions(db: Session, p: Principal, role_key: str) -> dict[str, Any]:
    row = _permission_override(db, p, role_key)
    overrides = row.overrides if row else {}
    caps = role_caps(role_key, overrides)
    return {
        "role": role_key,
        "roleName": ROLE_LABELS[role_key],
        "permissions": ui_flags(caps),
        "keys": list(UI_PERMISSIONS),
        "capabilities": sorted(caps),
        "overrides": overrides,
    }


def role_permission_rows(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require("role.manage")
    rows = db.scalars(select(PermissionOverride).where(PermissionOverride.institution_id == p.institution_id))
    overrides = {row.role_key: row.overrides for row in rows}
    return [
        {"role": key, "roleName": ROLE_LABELS[key], "permissions": ui_flags(role_caps(key, overrides.get(key, {})))}
        for key in SYSTEM_ROLES
    ]


def _switched(caps: set[str], flags: dict[str, bool]) -> set[str]:
    """`caps` after the switches of the page. On adds what the switch grants, off removes all that keeps it on."""
    for key, on in flags.items():
        rule = UI_PERMISSIONS[key]
        if rule.get("always"):
            continue
        held = caps & set(rule["any"])
        if on and not held:
            caps = caps | set(rule["grants"])
        elif not on and held & PROTECTED_CAPS:
            message = f"'{key}' is part of this role's core access and can't be switched off."
            raise ValidationFailed(message, code="CORE_PERMISSION")
        elif not on:
            caps = caps - held
    return caps


def _check_change(p: Principal, role_key: str, added: set[str], removed: set[str]) -> None:
    if "admin.manage" in added and not p.has("admin.manage"):
        raise PermissionDenied("Only a super administrator can give administrator access.", code="ESCALATION_DENIED")
    if any(not p.has(cap) for cap in added & GOVERNANCE_CAPS):
        message = "You can't give administrative access you don't hold yourself."
        raise PermissionDenied(message, code="ESCALATION_DENIED")
    if role_key in ADMIN_ROLES and not p.has("admin.manage"):
        message = "Only a super administrator can change the permissions of administrators."
        raise PermissionDenied(message, code="ESCALATION_DENIED")
    if role_key in ADMIN_ROLES and "role.manage" in removed:
        message = "Administrators always keep the permission to manage roles."
        raise PermissionDenied(message, code="CORE_PERMISSION")
    if role_key == "teaching_assistant" and added - TA_CAPS:
        message = "This permission can't be given to teaching assistants."
        raise ValidationFailed(message, code="ROLE_LIMIT")


def update_role_permissions(db: Session, p: Principal, role_key: str, flags: dict[str, bool]) -> dict[str, Any]:
    row = _permission_override(db, p, role_key)
    unknown = set(flags) - set(UI_PERMISSIONS)
    if unknown:
        raise ValidationFailed("Unknown permission: " + ", ".join(sorted(unknown)), code="UNKNOWN_PERMISSION")
    previous = dict(row.overrides) if row else {}
    caps = role_caps(role_key, previous)
    wanted = _switched(caps, flags)
    added, removed = wanted - caps, caps - wanted
    if not (added or removed):
        return role_permissions(db, p, role_key)
    _check_change(p, role_key, added, removed)
    if row is None:
        row = PermissionOverride(institution_id=p.institution_id, role_key=role_key)
        db.add(row)
    # Switches of the 12 main permissions stay. The others are stored as the difference from them.
    main = {cap: on for cap, on in previous.items() if cap in KNOWN_CAPABILITIES}
    base = role_caps(role_key, main)
    row.overrides = main | dict.fromkeys(wanted - base, True) | dict.fromkeys(base - wanted, False)
    row.updated_by = p.id
    _audit(db, p, "changed", role_key, added=sorted(added), removed=sorted(removed), previous_overrides=previous)
    db.flush()
    return role_permissions(db, p, role_key)


def reset_role_permissions(db: Session, p: Principal, role_key: str) -> dict[str, Any]:
    row = _permission_override(db, p, role_key)
    if row is not None:
        caps, standard = role_caps(role_key, row.overrides), role_caps(role_key, {})
        _check_change(p, role_key, standard - caps, caps - standard)
        _audit(db, p, "reset", role_key, previous_overrides=dict(row.overrides))
        db.delete(row)
        db.flush()
    return role_permissions(db, p, role_key)


def _audit(db: Session, p: Principal, what: str, role_key: str, **meta: Any) -> None:
    summary = f"{what.title()} {ROLE_LABELS[role_key]} permissions"
    audit(db, p, f"access.role_permissions_{what}", "access", summary, meta={"role": role_key, **meta})


def _admin_grants(db: Session, institution_id: uuid.UUID) -> list[tuple[UserRole, User, str]]:
    return list(
        db.execute(
            select(UserRole, User, Role.key)
            .join(User, User.id == UserRole.user_id)
            .join(Role, Role.id == UserRole.role_id)
            .where(User.institution_id == institution_id, Role.key.in_(ADMIN_ROLES))
            .order_by(Role.key.desc(), User.full_name)
        ).tuples()
    )


def super_admin_overview(db: Session, p: Principal) -> dict[str, Any]:
    """Who holds administrator access, whether they use 2FA, and recent privileged changes."""
    p.require("admin.manage")
    grants = _admin_grants(db, p.institution_id)
    confirmed = MfaFactor.user_id.in_([u.id for _, u, _ in grants]) & MfaFactor.confirmed_at.is_not(None)
    with_mfa = set(db.scalars(select(MfaFactor.user_id).where(confirmed)))
    admins = [
        {
            "userId": str(u.id),
            "name": u.full_name,
            "email": u.email,
            "role": role,
            "status": u.status,
            "mfa": u.id in with_mfa,
            "lastLoginAt": iso(u.last_login_at),
            "grantedAt": iso(grant.created_at),
            "isYou": u.id == p.id,
        }
        for grant, u, role in grants
    ]
    changes = _recent_changes(db, p.institution_id)
    names = user_names(db, {r.actor_id for r in changes})
    return {
        "kpis": {
            "superadmins": sum(1 for a in admins if a["role"] == "superadmin"),
            "admins": sum(1 for a in admins if a["role"] == "admin"),
            "withoutMfa": sum(1 for a in admins if not a["mfa"] and a["status"] == "active"),
            "privilegedChanges7d": len(changes),
        },
        "administrators": admins,
        "recentChanges": [
            {
                "id": str(r.id),
                "at": iso(r.created_at),
                "action": r.action,
                "category": r.category,
                "summary": r.summary,
                "actor": names.get(r.actor_id, "System"),
            }
            for r in changes[:25]
        ],
    }


def _recent_changes(db: Session, institution_id: uuid.UUID) -> list[Record]:
    """Changes to access, settings and security in the last seven days, without everyday sign-ins."""
    rows = db.scalars(
        select(Record)
        .where(
            Record.institution_id == institution_id,
            Record.created_at >= utcnow() - timedelta(days=7),
            Record.category.in_(("access", "config", "security")),
        )
        .order_by(Record.created_at.desc())
        .limit(500)
    )
    routine = ("auth.login", "auth.refresh", "auth.logout", "security.demo_sign_in")
    return [row for row in rows if not row.action.startswith(routine)]


def grant_admin(db: Session, p: Principal, actor: SignedInUser, email: str, role_key: str) -> dict[str, Any]:
    p.require("admin.manage")
    user = db.scalar(select(User).where(User.email == normalize_email(email)))
    if user is None or user.institution_id != p.institution_id:
        raise NotFound("No account in your institution uses that email.")
    if user.status != "active":
        raise Conflict("This account is disabled. Re-enable it first.", code="USER_DISABLED")
    grant_role(db, actor, user, role_key, "institution", None)
    return super_admin_overview(db, p)


def revoke_admin(db: Session, p: Principal, actor: SignedInUser, user_id: uuid.UUID, role_key: str) -> dict[str, Any]:
    """The last super administrator can't be removed."""
    p.require("admin.manage")
    if role_key not in ADMIN_ROLES:
        raise ValidationFailed("Only administrator roles are managed here.", code="ROLE_NOT_ALLOWED")
    grants = _admin_grants(db, p.institution_id)
    grant = next((g for g, u, key in grants if u.id == user_id and key == role_key), None)
    if grant is None:
        raise NotFound()
    if role_key == "superadmin" and sum(1 for _, _, key in grants if key == "superadmin") == 1:
        raise Conflict("You can't remove the last super administrator.", code="LAST_SUPERADMIN")
    if user_id == p.id:
        raise PermissionDenied(
            "You can't change your own access. Ask another administrator.", code="SELF_ACTION_DENIED"
        )
    controls.revoke_role(db, actor, user_id, grant.id)
    return super_admin_overview(db, p)


# ==================================================================================================
# Sign-up keys for students and staff, and codes for a parent or guardian, on the web pages (feature
# 31).
# ==================================================================================================


GUARDIAN_INVITE_DAYS = 7
MAX_OPEN_GUARDIAN_INVITES = 5


def _key_status(key: RegistrationKey) -> str:
    if key.revoked_at or key.expires_at <= utcnow():
        return "revoked"
    return "used" if key.uses >= key.max_uses else "unused"


def _key_out(key: RegistrationKey, names: dict[uuid.UUID, str], raw: str | None = None) -> dict[str, Any]:
    return {
        "id": str(key.id),
        "key": raw or f"••••{key.key_hint}",
        "role": key.role_key,
        "note": key.label,
        "createdAt": iso(key.created_at),
        "expiresAt": iso(key.expires_at),
        "status": _key_status(key),
        "uses": key.uses,
        "maxUses": key.max_uses,
        "createdBy": names.get(key.created_by) if key.created_by else None,
        "shownOnce": raw is not None,
    }


def registration_keys(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require("regkeys.manage")
    keys = controls.list_registration_keys(db, p.institution_id)
    names = user_names(db, {key.created_by for key in keys})
    return [_key_out(key, names) for key in keys]


def create_registration_key(
    db: Session, p: Principal, actor: SignedInUser, role_key: str, note: str, max_uses: int, days: int
) -> dict[str, Any]:
    """A sign-up key for one role in the whole institution. The key itself is shown once and never stored."""
    p.require("regkeys.manage")
    key, raw = controls.issue_registration_key(
        db,
        institution_id=p.institution_id,
        role_key=role_key,
        scope_type="institution",
        scope_id=None,
        label=note.strip() or f"{ROLE_LABELS.get(role_key, role_key)} sign-up",
        max_uses=max_uses,
        expires_in_days=days,
        actor_id=p.id,
        ip=p.ip,
        actor=actor,
    )
    return _key_out(key, {p.id: p.user.full_name}, raw)


def _own_key(db: Session, p: Principal, key_id: uuid.UUID) -> RegistrationKey:
    p.require("regkeys.manage")
    key = db.get(RegistrationKey, key_id)
    if key is None or key.institution_id != p.institution_id:
        raise NotFound("We couldn't find that registration key.")
    return key


def revoke_registration_key(db: Session, p: Principal, actor: SignedInUser, key_id: uuid.UUID) -> dict[str, Any]:
    key = _own_key(db, p, key_id)
    controls.revoke_registration_key(db, actor, key_id, "Revoked on the registration keys page")
    return _key_out(key, user_names(db, {key.created_by}))


def delete_registration_key(db: Session, p: Principal, key_id: uuid.UUID) -> dict[str, Any]:
    key = _own_key(db, p, key_id)
    if _key_status(key) == "unused":
        raise Conflict("Revoke the key before deleting it.", code="KEY_ACTIVE")
    summary = f"Deleted key ••••{key.key_hint}"
    audit(db, p, "access.registration_key_deleted", "access", summary, target_type="registration_key", target_id=key.id)
    db.delete(key)
    return {"deleted": True}


def _invite_status(invite: GuardianInvite) -> str:
    if invite.revoked_at:
        return "revoked"
    if invite.used_at:
        return "accepted"
    return "expired" if invite.expires_at <= utcnow() else "sent"


def _invite_out(invite: GuardianInvite, p: Principal, raw: str | None = None) -> dict[str, Any]:
    return {
        "id": str(invite.id),
        "guardianEmail": invite.guardian_email,
        "studentName": p.user.full_name,
        "relation": invite.relation,
        "code": raw or f"••••{invite.code_hint}",
        "status": _invite_status(invite),
        "invitedAt": iso(invite.created_at),
        "expiresAt": iso(invite.expires_at),
        "permittedFields": list(invite.permitted_fields),
        "shownOnce": raw is not None,
    }


def family_invites(db: Session, p: Principal) -> list[dict[str, Any]]:
    stmt = select(GuardianInvite).where(GuardianInvite.student_id == p.id)
    return [_invite_out(invite, p) for invite in db.scalars(stmt.order_by(GuardianInvite.created_at.desc()))]


def create_family_invite(
    db: Session, p: Principal, guardian_email: str, relation: str, fields: list[str] | None
) -> dict[str, Any]:
    """A student creates a single-use code for a parent or guardian (shown once)."""
    if "student" not in p.role_keys:
        raise PermissionDenied("Only students can invite a parent or guardian.")
    allowed = set(get_setting(db, p.institution_id, "guardian.allowed_fields"))
    chosen = set(fields or allowed)
    if not chosen <= allowed:
        message = "Choose what they may see from: " + ", ".join(sorted(allowed)) + "."
        raise ValidationFailed(message, code="FIELD_NOT_PERMITTED")
    waiting = (GuardianInvite.student_id == p.id) & (GuardianInvite.expires_at > utcnow())
    waiting &= GuardianInvite.used_at.is_(None) & GuardianInvite.revoked_at.is_(None)
    if db.scalar(select(func.count()).select_from(GuardianInvite).where(waiting)) >= MAX_OPEN_GUARDIAN_INVITES:
        message = f"You already have {MAX_OPEN_GUARDIAN_INVITES} unused codes. Revoke one first."
        raise Conflict(message, code="TOO_MANY_INVITES")
    body = SimpleNamespace(
        guardian_email=guardian_email,
        relation=relation,
        permitted_fields=sorted(chosen),
        notify=True,
        expires_in_days=GUARDIAN_INVITE_DAYS,
    )
    invite, raw = controls.issue_guardian_invite(db, p.user, body, p.ip)
    return _invite_out(invite, p, raw)


def revoke_family_invite(db: Session, p: Principal, invite_id: uuid.UUID) -> dict[str, Any]:
    invite = db.get(GuardianInvite, invite_id)
    if invite is None or invite.student_id != p.id:
        raise NotFound()
    if invite.used_at is None and invite.revoked_at is None:
        invite.revoked_at = utcnow()
    return _invite_out(invite, p)
