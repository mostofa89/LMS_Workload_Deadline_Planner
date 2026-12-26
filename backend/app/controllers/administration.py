"""The audit log and the numbers on the administrator's page (feature 25)."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.controllers.course_access import Principal
from app.controllers.course_queries import role_keys_by_user
from app.controllers.exceptions import PermissionDenied
from app.controllers.formatting import iso, zone
from app.controllers.messages import AVATAR_COLORS
from app.controllers.notification_templates import TEMPLATES
from app.controllers.profile_navigation import ROLE_LABELS, ROLE_PRECEDENCE
from app.controllers.queries import user_names
from app.controllers.reminders import template_overrides
from app.controllers.tickets import OPEN_TICKET_STATES
from app.database import utcnow
from app.models import (
    AuthSession,
    EmailVerificationToken,
    JobRun,
    NotificationDelivery,
    OtpChallenge,
    PasswordResetToken,
    Record,
    Role,
    SupportTicket,
    User,
    UserRole,
    WebauthnChallenge,
)


def audit_logs(db: Session, p: Principal, limit: int = 300) -> list[dict[str, Any]]:
    """Full detail for `audit.read`; `audit.read_minimal` sees security and access events without IPs."""
    full = p.holds("audit.read")
    if not full and not p.holds("audit.read_minimal"):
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
    p.need("user.manage")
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
                "title": (overrides.get(k) or {}).get("title", TEMPLATES[k]["title"]),
                "body": (overrides.get(k) or {}).get("body", TEMPLATES[k]["body"]),
            }
            for k in TEMPLATES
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
