"""Audit logs and system configuration (F25): audit queries, thresholds, notification templates and terms."""

from __future__ import annotations

import uuid
from collections import defaultdict
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.controllers import actions
from app.controllers.constants import (
    REGISTRY,
    UI_THRESHOLDS,
)
from app.controllers.controllers import (
    get_setting,
    record,
    set_setting,
    template_overrides,
    validate_template_overrides,
)
from app.controllers.email_templates import LOCKED_TEMPLATE_KINDS, TEMPLATE_FIELDS, TEMPLATE_MAX_LEN, TEMPLATES
from app.controllers.formatting import (
    _iso,
    template_placeholders,
)
from app.controllers.permissions import (
    ROLE_PRECEDENCE,
    Principal,
)
from app.controllers.queries import audit_scope, current_term
from app.models.models import (
    AuditEvent,
    Holiday,
    InstitutionSetting,
    Role,
    Term,
    User,
    UserRole,
)
from app.utils import (
    NotFound,
    PermissionDenied,
    ValidationFailed,
    utcnow,
)


def all_settings(db: Session, institution_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = {
        r.key: r
        for r in db.scalars(select(InstitutionSetting).where(InstitutionSetting.institution_id == institution_id))
    }
    return [
        {
            "key": k,
            "value": rows[k].value if k in rows else d.default,
            "default": d.default,
            "description": d.description,
            "overridden": k in rows,
        }
        for k, d in REGISTRY.items()
    ]


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
def ui_audit_logs(db: Session, p: Principal, limit: int = 300) -> list[dict[str, Any]]:
    stmt, full = audit_scope(p, minimal_categories=("security", "access"))
    rows = db.scalars(stmt.order_by(AuditEvent.at.desc()).limit(limit)).all()
    actors = {u.id: u for u in db.scalars(select(User).where(User.id.in_({r.actor_id for r in rows if r.actor_id})))}

    held: dict[uuid.UUID, set[str]] = defaultdict(set)
    for uid, key in db.execute(
        select(UserRole.user_id, Role.key)
        .join(Role, Role.id == UserRole.role_id)
        .where(UserRole.user_id.in_(list(actors)))
    ):
        held[uid].add(key)
    roles = {uid: next((k for k in ROLE_PRECEDENCE if k in keys), sorted(keys)[0]) for uid, keys in held.items()}
    out = []
    for r in rows:
        bad = any(w in r.action for w in ("fail", "denied", "locked", "rejected", "reuse"))
        warn = any(w in r.action for w in ("reset", "revoke", "escalat", "disable"))
        out.append(
            {
                "id": str(r.id),
                "timestamp": _iso(r.at),
                "user": actors[r.actor_id].full_name if r.actor_id in actors else "System",
                "role": roles.get(r.actor_id, "system") if r.actor_id else "system",
                "action": r.action,
                "category": r.category,
                "resource": f"{r.target_type}:{r.target_id}" if r.target_type else "",
                "ip": (r.ip or "") if full else "",
                "status": "failed" if bad else "warning" if warn else "success",
                "details": r.summary,
            }
        )
    return out


def ui_thresholds(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require("config.manage")
    out = []
    for tid, key, sub, name, unit, cat in UI_THRESHOLDS:
        v = get_setting(db, p.institution_id, key)
        if sub is not None:
            v = v.get(sub) if isinstance(v, dict) else None
        out.append(
            {
                "id": tid,
                "name": name,
                "description": REGISTRY[key].description,
                "value": "" if v is None else str(v),
                "unit": unit,
                "category": cat,
            }
        )
    return out


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
def ui_update_threshold(db: Session, p: Principal, tid: str, value: str) -> dict[str, Any]:
    p.require("config.manage")
    spec = next((t for t in UI_THRESHOLDS if t[0] == tid), None)
    if spec is None:
        raise NotFound()
    _, key, sub, *_ = spec
    raw = value.strip()
    try:
        parsed: Any = None if raw == "" else float(raw) if "." in raw else int(raw)
    except ValueError as exc:
        raise ValidationFailed("Enter a number.") from exc
    if sub is not None:
        cur = dict(get_setting(db, p.institution_id, key))
        cur[sub] = parsed
        parsed = cur
    actions.change_setting(db, p, key, parsed)
    db.commit()
    return next(t for t in ui_thresholds(db, p) if t["id"] == tid)


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
def reset_setting(db: Session, p: Principal, key: str) -> dict[str, Any]:
    """Removes the institution's value so the built-in default applies again. Audited."""
    p.require("config.manage")
    if key not in REGISTRY:
        raise NotFound(f"There's no setting called '{key}'.")
    row = db.scalar(
        select(InstitutionSetting).where(
            InstitutionSetting.institution_id == p.institution_id, InstitutionSetting.key == key
        )
    )
    d = REGISTRY[key]
    if row is not None:
        old = row.value
        db.delete(row)
        db.flush()
        db.info.pop("settings_cache", None)
        record(
            db,
            "config.setting_reset",
            category="config",
            actor_id=p.id,
            institution_id=p.institution_id,
            target_type="setting",
            target_id=key,
            ip=p.ip,
            summary=f"Setting {key} reset to default",
            meta={"before": old, "after": d.default},
        )
    db.commit()
    return {"key": key, "value": d.default, "default": d.default, "description": d.description, "overridden": False}


def _template_out(kind: str, overrides: dict[str, dict[str, str]]) -> dict[str, Any]:
    base = TEMPLATES["en"][kind]
    ov = overrides.get(kind) or {}
    placeholders: set[str] = set()
    for f in TEMPLATE_FIELDS:
        placeholders |= template_placeholders(base[f])
    return {
        "kind": kind,
        "title": ov.get("title", base["title"]),
        "body": ov.get("body", base["body"]),
        "why": ov.get("why", base["why"]),
        "default": {f: base[f] for f in TEMPLATE_FIELDS},
        "placeholders": sorted(placeholders),
        "customized": bool(ov),
        "locked": kind in LOCKED_TEMPLATE_KINDS,
        "maxLength": dict(TEMPLATE_MAX_LEN),
    }


def ui_notification_templates(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require("config.manage")
    ov = template_overrides(db, p.institution_id)
    return [_template_out(k, ov) for k in TEMPLATES["en"]]


def _save_template_overrides(
    db: Session, p: Principal, kind: str, new_all: dict[str, dict[str, str]], action: str, summary: str
) -> dict[str, Any]:
    old_all = template_overrides(db, p.institution_id)
    if new_all:
        set_setting(db, p.institution_id, "notifications.templates", new_all, p.id)
    else:
        row = db.scalar(
            select(InstitutionSetting).where(
                InstitutionSetting.institution_id == p.institution_id,
                InstitutionSetting.key == "notifications.templates",
            )
        )
        if row is not None:
            db.delete(row)
            db.flush()
        db.info.pop("settings_cache", None)
    base = TEMPLATES["en"][kind]
    record(
        db,
        action,
        category="config",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="notification_template",
        target_id=kind,
        ip=p.ip,
        summary=summary,
        meta={"before": old_all.get(kind) or base, "after": new_all.get(kind) or base},
    )
    db.commit()
    return _template_out(kind, template_overrides(db, p.institution_id))


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
def ui_update_notification_template(db: Session, p: Principal, kind: str, fields: dict[str, str]) -> dict[str, Any]:
    p.require("config.manage")
    if kind not in TEMPLATES["en"]:
        raise NotFound()
    base = TEMPLATES["en"][kind]
    current = template_overrides(db, p.institution_id)
    # Store only the fields that differ from the built-in wording.
    merged = {**base, **(current.get(kind) or {}), **{k: v for k, v in fields.items() if v is not None}}
    changed = {f: merged[f].strip() for f in TEMPLATE_FIELDS if merged[f].strip() != base[f]}
    new_all = {k: v for k, v in current.items() if k != kind}
    if changed:
        new_all[kind] = changed
    # Validate even an unchanged edit so a locked kind is always refused.
    validate_template_overrides({kind: {f: merged[f] for f in TEMPLATE_FIELDS}})
    return _save_template_overrides(db, p, kind, new_all, "config.template_updated", f"Template {kind} updated")


def ui_reset_notification_template(db: Session, p: Principal, kind: str) -> dict[str, Any]:
    p.require("config.manage")
    if kind not in TEMPLATES["en"]:
        raise NotFound()
    current = template_overrides(db, p.institution_id)
    if kind not in current:
        return _template_out(kind, current)
    new_all = {k: v for k, v in current.items() if k != kind}
    return _save_template_overrides(db, p, kind, new_all, "config.template_reset", f"Template {kind} reset")


def ui_semester(db: Session, p: Principal) -> dict[str, Any]:
    t = current_term(db, p.institution_id)
    if t is None:
        return {"current": "No current term", "academicYear": "", "weeksElapsed": 0, "weeksTotal": 0}
    today = utcnow().date()
    total = max(1, round((t.end_date - t.start_date).days / 7))
    return {
        "current": t.name,
        "academicYear": f"{t.start_date.year} / {t.start_date.year + 1}",
        "weeksElapsed": max(0, min(total, (today - t.start_date).days // 7 + 1)),
        "weeksTotal": total,
        "startDate": t.start_date.isoformat(),
        "endDate": t.end_date.isoformat(),
    }


def ui_terms(db: Session, p: Principal) -> dict[str, Any]:
    if not (p.has("term.manage") or p.has("exam.read")):
        raise PermissionDenied()
    cur = current_term(db, p.institution_id)
    today = utcnow().date()
    terms = db.scalars(
        select(Term).where(Term.institution_id == p.institution_id).order_by(Term.start_date.desc())
    ).all()
    hols = db.scalars(select(Holiday).where(Holiday.institution_id == p.institution_id).order_by(Holiday.day)).all()
    return {
        "currentTerm": cur.name if cur else "",
        "terms": [
            {
                "id": str(t.id),
                "code": t.code,
                "name": t.name,
                "start": t.start_date.isoformat(),
                "end": t.end_date.isoformat(),
                "weeks": round((t.end_date - t.start_date).days / 7),
                "status": "archived"
                if t.status == "archived"
                else "current"
                if t.start_date <= today <= t.end_date
                else "upcoming"
                if t.start_date > today
                else "past",
            }
            for t in terms
        ],
        "holidays": [
            {"id": str(h.id), "name": h.name, "start": h.day.isoformat(), "end": h.day.isoformat(), "days": 1}
            for h in hols
        ],
    }
