"""Shared application operations used by every domain: institution settings, the audit trail, and
notification rendering, fan-out and delivery. Depends only on models, constants, queries and providers,
never on a domain module."""

# Notifications: create (in-app + channels), quiet hours, delivery with retries/backoff/idempotency,
# transactional email and guardian fan-out. Templates are localization-ready: named placeholders only
# (no string concatenation), one entry per locale; dates are pre-formatted by `format_when()` in the
# recipient's locale and time zone, with the zone shown.

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta
from typing import Any

from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.controllers.constants import (
    CATEGORIES,
    GUARDIAN_FIELD_CATALOG,
    MANDATORY_KINDS,
    REGISTRY,
)
from app.controllers.email_templates import LOCKED_TEMPLATE_KINDS, TEMPLATE_FIELDS, TEMPLATE_MAX_LEN, TEMPLATES
from app.controllers.formatting import (
    _parse_hhmm,
    template_placeholders,
)
from app.controllers.providers.email import email_provider, sms_provider
from app.controllers.providers.realtime import queue_event
from app.controllers.services.tasks import enqueue_after_commit
from app.models.models import (
    AuditEvent,
    GuardianLink,
    InstitutionSetting,
    Notification,
    NotificationDelivery,
    User,
    UserPreferences,
)
from app.utils import (
    NotFound,
    ValidationFailed,
    redact,
    request_id_ctx,
    utcnow,
    zone,
)


class _SafeDict(dict[str, Any]):
    def __missing__(self, key: str) -> str:
        return ""


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
def render(
    kind: str, locale: str, ctx: dict[str, Any], overrides: dict[str, dict[str, str]] | None = None
) -> dict[str, str]:
    table = TEMPLATES.get(locale) or TEMPLATES["en"]
    tpl = dict(table.get(kind) or TEMPLATES["en"][kind])
    if overrides and kind not in LOCKED_TEMPLATE_KINDS:
        tpl.update({k: v for k, v in (overrides.get(kind) or {}).items() if k in TEMPLATE_FIELDS})
    safe = _SafeDict(ctx)
    return {k: v.format_map(safe) for k, v in tpl.items()}


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
def quiet_hours_end(prefs: UserPreferences | None, tz_name: str, now: datetime) -> datetime | None:
    """If `now` falls inside the user's quiet hours, return the UTC instant they
    end; otherwise None. Handles windows that cross midnight and DST changes
    (the end is computed as a local wall-clock time, then converted)."""
    if prefs is None or not prefs.quiet_hours_start or not prefs.quiet_hours_end:
        return None
    start, end = _parse_hhmm(prefs.quiet_hours_start), _parse_hhmm(prefs.quiet_hours_end)
    if start == end:
        return None
    tz = zone(tz_name)
    local = now.astimezone(tz)
    t = local.time()
    if start < end:
        inside = start <= t < end
        end_day = local.date()
    else:  # crosses midnight
        inside = t >= start or t < end
        end_day = local.date() if t < end else local.date() + timedelta(days=1)
    if not inside:
        return None
    end_local = datetime.combine(end_day, end, tzinfo=tz)
    # Normalize through UTC (handles a wall time that falls in a DST gap).
    return end_local.astimezone(zone("UTC"))


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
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
    """Create an in-app notification and queue channel deliveries.
    Returns None when the user opted out or the key was already used."""
    now = now or utcnow()
    if idempotency_key and db.scalar(select(Notification.id).where(Notification.idempotency_key == idempotency_key)):
        return None
    prefs = _notifications_prefs(db, user.id)
    if kind not in MANDATORY_KINDS and prefs and prefs.events.get(kind) is False:
        return None
    text = render(kind, user.locale, ctx, template_overrides(db, user.institution_id))
    n = Notification(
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
            db.add(n)
            db.flush()
    except IntegrityError:
        return None  # concurrent duplicate
    queue_event(
        db,
        user.id,
        {"type": "notification", "id": str(n.id), "kind": kind, "title": n.title, "data": n.data},
    )
    channels = (prefs.channels if prefs else None) or {"email": True}
    quiet_end = quiet_hours_end(prefs, user.timezone, now)
    for channel in ("email", "sms"):
        if not channels.get(channel):
            continue
        to = user.email if channel == "email" else user.phone
        provider = email_provider() if channel == "email" else sms_provider()
        d = NotificationDelivery(
            notification_id=n.id,
            user_id=user.id,
            channel=channel,
            provider=provider.name,
            simulated=provider.simulated,
            to_address=to or "",
            subject=text["title"][:200],
            body=text["body"] if provider.simulated and get_settings().env != "production" else None,
            idempotency_key=f"{idempotency_key or n.id}:{channel}",
        )
        if not to:
            d.status, d.last_error = "skipped", "No address on file for this channel"
        elif quiet_end is not None:
            d.status, d.next_attempt_at = "deferred", quiet_end
        else:
            d.status, d.next_attempt_at = "queued", now
            enqueue_after_commit(db, "lms.deliver_now")
        db.add(d)
    db.flush()
    return n


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
def notify_guardians(db: Session, student: User, kind: str, ctx: dict[str, Any], field: str, key: str) -> int:
    allowed = set(get_setting(db, student.institution_id, "guardian.allowed_fields"))
    if field not in allowed:
        return 0
    links = db.scalars(
        select(GuardianLink).where(
            GuardianLink.student_id == student.id,
            GuardianLink.status == "active",
            GuardianLink.verified_at.is_not(None),
            GuardianLink.notify.is_(True),
        )
    ).all()
    count = 0
    for link in links:
        if field not in link.permitted_fields:
            continue
        guardian = db.get(User, link.guardian_id)
        if guardian and notify(db, guardian, kind, ctx, idempotency_key=f"{key}:g:{guardian.id}"):
            count += 1
    return count


log = logging.getLogger(__name__)


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
# Institution configuration registry.
#
# Every institution-specific policy value lives here with a documented default.
# Overrides are stored per institution in `institution_settings`, validated
# against the key's type, and audited on change.


def _validate(key: str, value: Any) -> Any:
    d = REGISTRY[key]
    try:
        if isinstance(d.type_, type) and issubclass(d.type_, BaseModel):
            return d.type_.model_validate(value).model_dump()
        return d.type_.validate_python(value)
    except ValidationError as exc:
        raise ValidationFailed(
            f"That value isn't valid for '{key}'. {d.description}",
            code="INVALID_SETTING",
            details={"errors": [e["msg"] for e in exc.errors()]},
        ) from exc


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
def get_setting(db: Session, institution_id: uuid.UUID, key: str) -> Any:
    if key not in REGISTRY:
        raise NotFound(f"There's no setting called '{key}'.")
    # Request-scoped cache: one query per institution per request, not per call.
    cache: dict[uuid.UUID, dict[str, Any]] = db.info.setdefault("settings_cache", {})
    if institution_id not in cache:
        cache[institution_id] = {
            r.key: r.value
            for r in db.scalars(select(InstitutionSetting).where(InstitutionSetting.institution_id == institution_id))
        }
    return cache[institution_id].get(key, REGISTRY[key].default)


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
def set_setting(db: Session, institution_id: uuid.UUID, key: str, value: Any, actor_id: uuid.UUID) -> tuple[Any, Any]:
    """Returns (old, new). Caller audits and commits."""
    if key not in REGISTRY:
        raise NotFound(f"There's no setting called '{key}'.")
    new = _validate(key, value)
    if key in ("workload.thresholds", "workload.daily_thresholds") and not (
        new["light_max"] < new["moderate_max"] <= new["heavy_max"]
    ):
        raise ValidationFailed("Thresholds must increase: light < moderate <= heavy.", code="INVALID_SETTING")
    if key == "guardian.allowed_fields" and not set(new) <= GUARDIAN_FIELD_CATALOG:
        raise ValidationFailed(
            "Allowed guardian fields must come from: " + ", ".join(sorted(GUARDIAN_FIELD_CATALOG)),
            code="INVALID_SETTING",
        )
    if key == "notifications.templates":
        new = validate_template_overrides(new)
    old = get_setting(db, institution_id, key)
    db.info.pop("settings_cache", None)
    row = db.scalar(
        select(InstitutionSetting).where(
            InstitutionSetting.institution_id == institution_id, InstitutionSetting.key == key
        )
    )
    if row is None:
        row = InstitutionSetting(institution_id=institution_id, key=key, value=new)
        db.add(row)
    else:
        row.value = new
    row.updated_by = actor_id
    db.flush()
    return old, new


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
# Audit service. Writes happen inside the caller's transaction so an action
# and its audit record commit (or roll back) together.


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
def record(
    db: Session,
    action: str,
    *,
    category: str,
    actor_id: uuid.UUID | None = None,
    institution_id: uuid.UUID | None = None,
    target_type: str | None = None,
    target_id: Any = None,
    ip: str | None = None,
    summary: str = "",
    meta: dict[str, Any] | None = None,
) -> AuditEvent:
    assert category in CATEGORIES, category
    ev = AuditEvent(
        action=action,
        category=category,
        actor_id=actor_id,
        institution_id=institution_id,
        target_type=target_type,
        target_id=str(target_id) if target_id is not None else None,
        ip=ip,
        request_id=request_id_ctx.get(),
        summary=summary[:300],
        meta=redact(meta or {}),
    )
    db.add(ev)
    return ev


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
def validate_template_overrides(value: dict[str, dict[str, str]]) -> dict[str, dict[str, str]]:
    """Each override must name a known, unlocked kind, use only title/body/why, stay within length
    limits and use only the placeholders the built-in template provides."""
    out: dict[str, dict[str, str]] = {}
    base = TEMPLATES["en"]
    for kind, fields in value.items():
        if kind not in base:
            raise ValidationFailed(f"There's no notification template called '{kind}'.", code="INVALID_TEMPLATE")
        if kind in LOCKED_TEMPLATE_KINDS:
            raise ValidationFailed(
                "Security message templates ship with the release and can't be changed.", code="TEMPLATE_LOCKED"
            )
        unknown = set(fields) - set(TEMPLATE_FIELDS)
        if unknown:
            raise ValidationFailed("Templates have only a title, body and reason (why).", code="INVALID_TEMPLATE")
        allowed: set[str] = set()
        for f in TEMPLATE_FIELDS:
            allowed |= template_placeholders(base[kind][f])
        clean: dict[str, str] = {}
        for f, text in fields.items():
            text = text.strip()
            if not text:
                raise ValidationFailed(f"The {f} can't be empty.", code="INVALID_TEMPLATE")
            if len(text) > TEMPLATE_MAX_LEN[f]:
                raise ValidationFailed(
                    f"The {f} can be at most {TEMPLATE_MAX_LEN[f]} characters.", code="INVALID_TEMPLATE"
                )
            try:
                used = template_placeholders(text)
            except ValueError as exc:
                raise ValidationFailed(str(exc), code="INVALID_TEMPLATE") from exc
            extra = used - allowed
            if extra:
                raise ValidationFailed(
                    "Unknown placeholder(s): "
                    + ", ".join("{" + x + "}" for x in sorted(extra))
                    + ". Available: "
                    + ", ".join("{" + x + "}" for x in sorted(allowed)),
                    code="INVALID_TEMPLATE",
                    details={"unknown": sorted(extra), "allowed": sorted(allowed)},
                )
            clean[f] = text
        if clean:
            out[kind] = clean
    return out


def _notifications_prefs(db: Session, user_id: uuid.UUID) -> UserPreferences | None:
    return db.get(UserPreferences, user_id)


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
def template_overrides(db: Session, institution_id: uuid.UUID | None) -> dict[str, dict[str, str]]:
    if institution_id is None:
        return {}
    return dict(get_setting(db, institution_id, "notifications.templates") or {})
