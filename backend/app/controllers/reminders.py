"""Notifications and reminders (feature 17): one message inside the app and, unless switched off, one by email."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.controllers.course_access import Principal
from app.controllers.exceptions import NotFound
from app.controllers.formatting import format_when, iso, parse_hhmm, relative_offset, template_placeholders, zone
from app.controllers.notification_templates import (
    LOCKED_TEMPLATE_KINDS,
    TEMPLATE_FIELDS,
    TEMPLATE_MAX_LEN,
    TEMPLATES,
    render_template,
    validate_template_overrides,
)
from app.controllers.notifications import deliver_email, html_wrapper
from app.controllers.queries import join_section_course, load_users, overrides_for, student_work_items, submissions_for
from app.controllers.settings import get_setting, reset_setting, set_setting
from app.controllers.workload import week_summary
from app.database import utcnow
from app.models import (
    Assessment,
    Course,
    Enrollment,
    GuardianLink,
    Institution,
    Notification,
    NotificationDelivery,
    Section,
    User,
    UserPreferences,
)

MANDATORY_NOTIFICATION_KINDS = frozenset({"security"})
TERMINAL_DELIVERY_STATES = frozenset({"sent", "delivered", "failed", "simulated", "skipped"})
UI_NOTIFICATION_CATEGORY = {
    "reminder": "assignment_reminder",
    "staff_reminder": "assignment_reminder",
    "assessment_published": "assignment_reminder",
    "assessment_rescheduled": "deadline_change",
    "extension_requested": "extension_decision",
    "extension_decision": "extension_decision",
    "extension_reviewed": "extension_decision",
    "grade_posted": "grade_published",
    "announcement": "announcement",
    "group_assigned": "announcement",
    "escalation": "escalation",
    "risk_review": "escalation",
}


def template_overrides(db: Session, institution_id: uuid.UUID | None) -> dict[str, dict[str, str]]:
    return dict(get_setting(db, institution_id, "notifications.templates") or {}) if institution_id else {}


def quiet_hours_end(prefs: UserPreferences | None, tz_name: str, now: datetime) -> datetime | None:
    """When `now` is inside the user's quiet hours, the UTC instant they end; else None.
    Handles windows crossing midnight; the end is a local wall-clock time converted through UTC (DST-safe)."""
    if prefs is None:
        return None
    start, end = parse_hhmm(prefs.quiet_hours_start), parse_hhmm(prefs.quiet_hours_end)
    if start is None or end is None or start == end:
        return None
    tz = zone(tz_name)
    local = now.astimezone(tz)
    t = local.time()
    if start < end:
        inside, end_day = start <= t < end, local.date()
    else:
        inside = t >= start or t < end
        end_day = local.date() if t < end else local.date() + timedelta(days=1)
    if not inside:
        return None
    return datetime.combine(end_day, end, tzinfo=tz).astimezone(zone("UTC"))


def notify(
    db: Session,
    user: User,
    kind: str,
    ctx: dict[str, Any],
    *,
    data: dict[str, Any] | None = None,
    idempotency_key: str | None = None,
    now: datetime | None = None,
) -> Notification | None:
    """In-app notification plus an email delivery (queued, or deferred to the end of quiet hours).
    Returns None when the user opted out of this kind or the idempotency key was already used."""
    now = now or utcnow()
    if idempotency_key and db.scalar(select(Notification.id).where(Notification.idempotency_key == idempotency_key)):
        return None
    prefs = db.get(UserPreferences, user.id)
    if kind not in MANDATORY_NOTIFICATION_KINDS and prefs and prefs.events.get(kind) is False:
        return None
    text = render_template(kind, ctx, template_overrides(db, user.institution_id))
    note = Notification(
        user_id=user.id,
        kind=kind,
        title=text["title"][:200],
        body=text["body"],
        why=text["why"][:300],
        data=data or {},
        idempotency_key=idempotency_key,
    )
    try:
        with db.begin_nested():
            db.add(note)
    except IntegrityError:
        return None  # a concurrent request created the same notification
    channels = (prefs.channels if prefs else None) or {"email": True}
    if channels.get("email"):
        settings = get_settings()
        simulated = not settings.smtp_host
        delivery = NotificationDelivery(
            notification_id=note.id,
            user_id=user.id,
            channel="email",
            provider="simulated" if simulated else "smtp",
            simulated=simulated,
            to_address=user.email,
            subject=text["title"][:200],
            body=text["body"] if simulated and settings.env != "production" else None,
            idempotency_key=f"{idempotency_key or note.id}:email",
        )
        deferred_until = quiet_hours_end(prefs, user.timezone, now)
        delivery.status = "deferred" if deferred_until else "queued"
        delivery.next_attempt_at = deferred_until or now
        db.add(delivery)
    db.flush()
    return note


def notify_many(db: Session, users: list[User], kind: str, ctx: dict[str, Any], key: str, **kwargs: Any) -> int:
    """Notify each user once for the logical event `key`. Returns how many were created."""
    return sum(1 for u in users if notify(db, u, kind, ctx, idempotency_key=f"{key}:{u.id}", **kwargs))


def notify_guardians(db: Session, student: User, kind: str, ctx: dict[str, Any], field: str, key: str) -> int:
    """Tell linked guardians who may see `field` and asked for notifications."""
    if field not in set(get_setting(db, student.institution_id, "guardian.allowed_fields")):
        return 0
    links = db.scalars(
        select(GuardianLink).where(
            GuardianLink.student_id == student.id,
            GuardianLink.status == "active",
            GuardianLink.verified_at.is_not(None),
            GuardianLink.notify.is_(True),
        )
    ).all()
    guardian_ids = [link.guardian_id for link in links if field in link.permitted_fields]
    guardians = list(db.scalars(select(User).where(User.id.in_(guardian_ids)))) if guardian_ids else []
    return notify_many(db, guardians, kind, ctx, f"{key}:g")


def deliver(db: Session, d: NotificationDelivery, now: datetime | None = None) -> None:
    """One delivery attempt with exponential backoff on transient failure. Terminal deliveries are never re-sent."""
    if d.status in TERMINAL_DELIVERY_STATES:
        return
    now = now or utcnow()
    text = d.body
    if text is None and d.notification_id:
        note = db.get(Notification, d.notification_id)
        text = note.body if note else None
    if text is None:
        d.status, d.next_attempt_at = "failed", None
        d.last_error = "The text of this message is gone."
        return
    if d.channel != "email":
        d.status, d.last_error, d.next_attempt_at = "skipped", "No provider configured for this channel", None
        return
    user = db.get(User, d.user_id) if d.user_id else None
    institution_id = user.institution_id if user else None
    max_attempts = int(get_setting(db, institution_id, "notifications.retry_max_attempts")) if institution_id else 5
    base = int(get_setting(db, institution_id, "notifications.retry_base_seconds")) if institution_id else 60
    d.attempts += 1
    if deliver_email(d.to_address, d.subject, text, html=html_wrapper(d.subject, text)):
        d.status, d.last_error, d.next_attempt_at = "simulated" if d.simulated else "sent", None, None
        return
    d.last_error = "The mail server didn't accept the message."
    if d.attempts >= max_attempts:
        d.status, d.next_attempt_at = "failed", None
    else:
        d.status, d.next_attempt_at = "queued", now + timedelta(seconds=base * 2 ** (d.attempts - 1))


def _notification_card(n: Notification) -> dict[str, Any]:
    data = n.data or {}
    link = (
        f"/assignments/{data['assessment_id']}"
        if data.get("assessment_id")
        else "/extensions"
        if data.get("extension_id")
        else "/support"
        if data.get("ticket_id")
        else None
    )
    return {
        "id": str(n.id),
        "category": UI_NOTIFICATION_CATEGORY.get(n.kind, "system"),
        "kind": n.kind,
        "title": n.title,
        "body": n.body,
        "why": n.why,
        "at": iso(n.created_at),
        "read": n.read_at is not None,
        "link": link,
        "courseCode": data.get("course_code"),
    }


def notifications(db: Session, p: Principal) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(Notification).where(Notification.user_id == p.id).order_by(Notification.created_at.desc()).limit(200)
    )
    return [_notification_card(n) for n in rows]


def _own_notification(db: Session, p: Principal, notification_id: uuid.UUID) -> Notification:
    note = db.get(Notification, notification_id)
    if note is None or note.user_id != p.id:
        raise NotFound()
    return note


def mark_notification_read(db: Session, p: Principal, notification_id: uuid.UUID) -> dict[str, Any]:
    note = _own_notification(db, p, notification_id)
    note.read_at = note.read_at or utcnow()
    return {"ok": True}


def mark_all_notifications_read(db: Session, p: Principal) -> dict[str, Any]:
    db.execute(
        update(Notification)
        .where(Notification.user_id == p.id, Notification.read_at.is_(None))
        .values(read_at=utcnow())
    )
    return {"ok": True}


def delete_notification(db: Session, p: Principal, notification_id: uuid.UUID) -> dict[str, Any]:
    db.delete(_own_notification(db, p, notification_id))
    return {"deleted": True}


def _template_row(kind: str, overrides: dict[str, dict[str, str]]) -> dict[str, Any]:
    base, own = TEMPLATES[kind], overrides.get(kind) or {}
    placeholders = set().union(*(template_placeholders(base[f]) for f in TEMPLATE_FIELDS))
    return {
        "kind": kind,
        **{f: own.get(f, base[f]) for f in TEMPLATE_FIELDS},
        "default": dict(base),
        "placeholders": sorted(placeholders),
        "customized": bool(own),
        "locked": kind in LOCKED_TEMPLATE_KINDS,
        "maxLength": dict(TEMPLATE_MAX_LEN),
    }


def notification_templates(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.need("config.manage")
    overrides = template_overrides(db, p.institution_id)
    return [_template_row(kind, overrides) for kind in TEMPLATES]


def update_notification_template(db: Session, p: Principal, kind: str, fields: dict[str, str]) -> dict[str, Any]:
    """Store only the wording that differs from the built-in template (validated: placeholders, length, lock)."""
    p.need("config.manage")
    if kind not in TEMPLATES:
        raise NotFound()
    base, current = TEMPLATES[kind], template_overrides(db, p.institution_id)
    merged = {**base, **(current.get(kind) or {}), **fields}
    validate_template_overrides({kind: {f: merged[f] for f in TEMPLATE_FIELDS}})  # refuses locked kinds too
    changed = {f: merged[f].strip() for f in TEMPLATE_FIELDS if merged[f].strip() != base[f]}
    new_all = {k: v for k, v in current.items() if k != kind} | ({kind: changed} if changed else {})
    if new_all:
        set_setting(db, p, "notifications.templates", new_all)
    else:
        reset_setting(db, p, "notifications.templates")
    return _template_row(kind, new_all)


def reset_notification_template(db: Session, p: Principal, kind: str) -> dict[str, Any]:
    p.need("config.manage")
    if kind not in TEMPLATES:
        raise NotFound()
    current = template_overrides(db, p.institution_id)
    if kind in current:
        new_all = {k: v for k, v in current.items() if k != kind}
        if new_all:
            set_setting(db, p, "notifications.templates", new_all)
        else:
            reset_setting(db, p, "notifications.templates")
        current = new_all
    return _template_row(kind, current)


def send_deadline_reminders(db: Session, now: datetime | None = None) -> int:
    """Worker job: remind students (and guardians who may see deadlines) at the configured offsets before each
    unsubmitted assessment's effective due date. One reminder per assessment, student, due date and offset."""
    now = now or utcnow()
    sent = 0
    for institution in db.scalars(select(Institution)):
        offsets = sorted(int(o) for o in get_setting(db, institution.id, "reminders.offsets_minutes"))
        if not offsets:
            continue
        horizon = now + timedelta(minutes=max(offsets))
        rows = db.execute(
            join_section_course(select(Assessment, Course.code, Enrollment.student_id))
            .join(Enrollment, (Enrollment.section_id == Section.id) & (Enrollment.status == "active"))
            .where(
                Assessment.institution_id == institution.id,
                Assessment.state == "published",
                Assessment.canceled_at.is_(None),
                Assessment.due_at > now - timedelta(days=60),
                Assessment.due_at <= horizon,
            )
        ).all()
        if not rows:
            continue
        student_ids = list({sid for _, _, sid in rows})
        assessment_ids = list({a.id for a, _, _ in rows})
        overrides = overrides_for(db, student_ids, assessment_ids)
        submitted = set(submissions_for(db, student_ids, assessment_ids))
        users = load_users(db, student_ids)
        for a, code, sid in rows:
            due = max(a.due_at, overrides.get((sid, a.id), a.due_at))
            applicable = [o for o in offsets if due - timedelta(minutes=o) <= now]
            if (sid, a.id) in submitted or not (now < due <= horizon) or not applicable or sid not in users:
                continue
            offset, student = min(applicable), users[sid]
            key = f"reminder:{a.id}:{sid}:{int(due.timestamp())}:{offset}"
            ctx = {
                "title": a.title,
                "course": code,
                "when": format_when(due, student.timezone),
                "relative": relative_offset(offset),
            }
            if notify(
                db,
                student,
                "reminder",
                ctx,
                data={"assessment_id": str(a.id), "course_code": code},
                idempotency_key=key,
                now=now,
            ):
                sent += 1
                notify_guardians(db, student, "reminder", ctx, "deadlines", key)
    db.flush()
    return sent


def process_deliveries(db: Session, now: datetime | None = None, limit: int = 200) -> int:
    """Worker job: attempt queued email deliveries (and deferred ones whose quiet hours ended)."""
    now = now or utcnow()
    due = db.scalars(
        select(NotificationDelivery)
        .where(NotificationDelivery.status.in_(("queued", "deferred")), NotificationDelivery.next_attempt_at <= now)
        .order_by(NotificationDelivery.next_attempt_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    ).all()
    for delivery in due:
        delivery.status = "queued"
        deliver(db, delivery, now)
    db.flush()
    return len(due)


def send_digests(db: Session, now: datetime | None = None) -> int:
    """Worker job: a daily (or Monday-weekly) summary of the coming week for users who asked for one."""
    now = now or utcnow()
    rows = db.execute(
        select(User, UserPreferences)
        .join(UserPreferences, UserPreferences.user_id == User.id)
        .where(UserPreferences.digest.in_(("daily", "weekly")), User.status == "active")
    ).all()
    users = [u for u, pref in rows if pref.digest == "daily" or now.weekday() == 0]
    if not users:
        return 0
    items = student_work_items(db, users, now - timedelta(days=8), now + timedelta(days=8), include_submitted=False)
    sent = 0
    for user in users:
        week = week_summary(db, user, now.astimezone(zone(user.timezone)).date(), items[user.id])
        summary = (
            f"This week: about {week['hours']:.1f} hours of estimated work, {week['major_due_count']} major deadlines. "
            f"Your week looks {week['level']}."
        )
        period = user.preferences.digest if user.preferences else "daily"
        if notify(
            db, user, "digest", {"period": period, "summary": summary}, idempotency_key=f"digest:{user.id}:{now.date()}"
        ):
            sent += 1
    return sent
