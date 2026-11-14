"""Services: the main workload, study-planner, file-storage and calendar-sync services.

Supporting code lives in separate files:
- app/controllers/providers/: email/SMS, sign-in (SSO), calendar, AI, storage and realtime adapters.
- app/controllers/helpers/workload_math.py and helpers/ics.py: pure workload math and .ics building.

Sections are ordered by feature: SHARED first, then F1 … F25, then the extra features (F26–F31, ML).
"""

from __future__ import annotations

import hashlib
import math
import os
import uuid
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import ValidationError
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.controllers.queries import join_section_course
from app.controllers.workload_math import (
    STUDY_SCHEDULER_UTC,
    TICK,
    WORKLOAD_CALC_UTC,
    PlanItem,
    PlanPrefs,
    PlanResult,
    WorkItem,
    local_day_bounds,
)
from app.controllers.providers.ai import (
    FIELDS_SENT,
    LABEL,
    SYSTEM,
    AISuggestion,
    ProviderUnavailable,
    _payload,
    provider,
    rule_based,
)
from app.controllers.providers.calendar import (
    GOOGLE_CALENDAR_SCOPE,
    CalendarProviderError,
    GoogleCalendarProvider,
    cal_log,
    google_calendar_redirect_uri,
    provider_for,
)
from app.controllers.providers.sso import (
    GOOGLE_TOKEN_URL,
    SsoFailed,
    SsoNotConfigured,
    _token_request,
    google_configured,
)
from app.controllers.providers.storage import ALLOWED, MAGIC, _root
from app.models.models import (
    AIUsageLog,
    Assessment,
    CalendarConnection,
    CalendarSyncRecord,
    Course,
    Enrollment,
    Section,
    StoredFile,
    StudyBlock,
    User,
    UserPreferences,
)
from app.security import encrypt
from app.utils import NotFound, ValidationFailed, utcnow

# ==================================================================================================
# F4 / FR-04 — Course and Section Management
# ==================================================================================================


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def daily_by_course(items: list[WorkItem], spread_days: int, tz: ZoneInfo, start: date, end: date) -> dict[str, float]:
    acc: dict[str, float] = defaultdict(float)
    for it in items:
        for d, h in distribute(it.effort_hours, it.due_at, it.release_at, spread_days, tz).items():
            if start <= d < end:
                acc[it.course_code] += h
    return dict(acc)


# ==================================================================================================
# F8 / FR-08 — Late Submission Policies
# ==================================================================================================


def save(db: Session, owner_id: uuid.UUID, purpose: str, filename: str, data: bytes) -> StoredFile:
    s = get_settings()
    name = os.path.basename(filename or "upload")[:255]
    ext = os.path.splitext(name)[1].lower()
    if ext not in ALLOWED:
        raise ValidationFailed(
            "This file type isn't allowed. Upload PDF, Office, text, image or ZIP files.", code="FILE_TYPE_NOT_ALLOWED"
        )
    if len(data) > s.max_upload_mb * 1024 * 1024:
        raise ValidationFailed(f"Files must be under {s.max_upload_mb} MB.", code="FILE_TOO_LARGE")
    if len(data) == 0:
        raise ValidationFailed("The file is empty.", code="FILE_EMPTY")
    magic = MAGIC.get(ext)
    if magic and not data.startswith(magic):
        raise ValidationFailed("The file content doesn't match its extension.", code="FILE_CONTENT_MISMATCH")
    key = uuid.uuid4().hex
    (_root() / key).write_bytes(data)
    f = StoredFile(
        owner_id=owner_id,
        purpose=purpose,
        original_name=name,
        content_type=ALLOWED[ext],
        size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        storage_key=key,
    )
    db.add(f)
    db.flush()
    return f


def read(f: StoredFile) -> bytes:
    path = (_root() / f.storage_key).resolve()
    if path.parent != _root().resolve() or not path.exists():
        raise NotFound("The file is no longer available.")
    return path.read_bytes()


# ==================================================================================================
# F11 / FR-11 — Personal Workload Dashboard
# ==================================================================================================


def workload_summary(db: Session, user: User) -> dict[str, Any]:
    from app.controllers import controllers

    dash = controllers.dashboard(db, user)
    week, items = dash["week"], dash["next_7_days"]
    prefs = db.get(UserPreferences, user.id)
    prov = provider()
    reason = None
    if not controllers.get_setting(db, user.institution_id, "ai.enabled"):
        reason = "disabled_by_institution"
    elif not (prefs and prefs.ai_opt_in):
        reason = "user_not_opted_in"
    elif prov is None:
        reason = "no_provider"
    result: AISuggestion | None = None
    if reason is None and prov is not None:
        try:
            raw = prov.complete(SYSTEM, _payload(week, items))
            result = AISuggestion.model_validate_json(raw)
        except ProviderUnavailable:
            reason = "provider_unavailable"
        except (ValidationError, ValueError):
            reason = "malformed_output"
        except TimeoutError:
            reason = "timeout"
    used_fallback = result is None
    if result is None:
        result = rule_based(week, items)
    db.add(
        AIUsageLog(
            user_id=user.id,
            feature="workload_summary",
            provider="rule_based" if used_fallback else (prov.name if prov else "none"),
            used_fallback=used_fallback,
            fallback_reason=reason,
            fields_sent=""
            if reason in ("disabled_by_institution", "user_not_opted_in", "no_provider")
            else ",".join(FIELDS_SENT),
            at=utcnow(),
        )
    )
    db.flush()
    return {
        "source": "rule_based" if used_fallback else "ai",
        "label": LABEL,
        "summary": result.summary,
        "tips": result.tips,
        "fallback_reason": reason,
    }


# ==================================================================================================
# F12 / FR-12 — Weekly Workload Heatmap
# ==================================================================================================


# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
def distribute(
    effort_hours: float, due_at: datetime, release_at: datetime | None, spread_days: int, tz: ZoneInfo
) -> dict[date, float]:
    if effort_hours <= 0:
        return {}
    due_at = due_at.astimezone(WORKLOAD_CALC_UTC)
    window_start = due_at - timedelta(days=spread_days)
    if release_at is not None and release_at.astimezone(WORKLOAD_CALC_UTC) > window_start:
        window_start = release_at.astimezone(WORKLOAD_CALC_UTC)
    if window_start >= due_at:
        return {due_at.astimezone(tz).date(): effort_hours}
    total = (due_at - window_start).total_seconds()
    out: dict[date, float] = {}
    d = window_start.astimezone(tz).date()
    last = due_at.astimezone(tz).date()
    while d <= last:
        ds, de = local_day_bounds(d, tz)
        overlap = (min(de, due_at) - max(ds, window_start)).total_seconds()
        if overlap > 0:
            out[d] = out.get(d, 0.0) + effort_hours * overlap / total
        d += timedelta(days=1)
    return out


# Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)
def daily_hours(items: list[WorkItem], spread_days: int, tz: ZoneInfo) -> dict[date, float]:
    acc: dict[date, float] = defaultdict(float)
    for it in items:
        for d, h in distribute(it.effort_hours, it.due_at, it.release_at, spread_days, tz).items():
            acc[d] += h
    return dict(acc)


# ==================================================================================================
# F14 / FR-14 — Smart Study Planner
# ==================================================================================================


# Study-plan scheduler (pure function).
#
# Rules (documented in-product):
# 1. Items are processed earliest-deadline-first.
# 2. Each item's remaining hours are placed *backward* from (due - buffer):
#    the latest free slot that fits is used first, so work lands close to,
#    but safely before, the deadline. If the buffer leaves no room, the
#    deadline itself is the limit and the plan says so.
# 3. A slot is free when it is: on a chosen study day, inside the study
#    window, outside quiet hours, not overlapping a class meeting or another
#    kept block, and in the future.
# 4. No day exceeds the student's daily available hours (kept blocks count).
# 5. Blocks are `block_minutes` long (the last one may be shorter, in 15-minute
#    steps). Hours that can't be placed are reported as unscheduled.


def _in_quiet(t: time, qs: time | None, qe: time | None) -> bool:
    if qs is None or qe is None or qs == qe:
        return False
    return qs <= t < qe if qs < qe else (t >= qs or t < qe)


def _day_ticks(d: date, tz: ZoneInfo) -> list[datetime]:
    start = datetime.combine(d, time(0), tzinfo=tz).astimezone(STUDY_SCHEDULER_UTC)
    end = datetime.combine(d + timedelta(days=1), time(0), tzinfo=tz).astimezone(STUDY_SCHEDULER_UTC)
    out, t = [], start
    while t < end:
        out.append(t)
        t += TICK
    return out


# Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)
def plan(
    items: list[PlanItem],
    prefs: PlanPrefs,
    tz: ZoneInfo,
    now: datetime,
    busy: list[tuple[datetime, datetime]],
    kept: list[tuple[datetime, datetime]] | None = None,
) -> PlanResult:
    kept = kept or []
    res = PlanResult()
    now_tick = datetime.fromtimestamp(math.ceil(now.timestamp() / 900) * 900, STUDY_SCHEDULER_UTC)
    occupied: set[datetime] = set()
    day_used: dict[date, int] = {}

    def mark(s: datetime, e: datetime, count_day: bool) -> None:
        t = datetime.fromtimestamp(math.floor(s.timestamp() / 900) * 900, STUDY_SCHEDULER_UTC)
        while t < e:
            occupied.add(t)
            if count_day:
                d = t.astimezone(tz).date()
                day_used[d] = day_used.get(d, 0) + 1
            t += TICK

    for s, e in busy:
        mark(s, e, False)
    for s, e in kept:
        mark(s, e, True)
    max_ticks_day = int(prefs.daily_max_hours * 4)
    block_ticks = max(1, prefs.block_minutes // 15)

    ws_min = prefs.window_start.hour * 60 + prefs.window_start.minute
    we_min = (prefs.window_end.hour * 60 + prefs.window_end.minute) or 1440

    def free(t: datetime) -> bool:
        if t < now_tick or t in occupied:
            return False
        lt = t.astimezone(tz)
        if lt.weekday() not in prefs.study_days:
            return False
        start_min = lt.hour * 60 + lt.minute
        if start_min < ws_min or start_min + 15 > we_min:
            return False
        return not _in_quiet(lt.time(), prefs.quiet_start, prefs.quiet_end)

    for it in sorted(items, key=lambda i: i.due_at):
        need = math.ceil(max(0.0, it.remaining_hours) * 4)
        if need == 0:
            continue
        limit = it.due_at - timedelta(hours=prefs.buffer_hours)
        if limit <= now_tick:
            limit = it.due_at
            res.notes.append(f"Not enough time left for a buffer before {it.title}.")
        d = limit.astimezone(tz).date()
        first_day = now_tick.astimezone(tz).date()
        while need > 0 and d >= first_day:
            ticks = [t for t in _day_ticks(d, tz) if t + TICK <= limit]
            i = len(ticks) - 1
            while need > 0 and i >= 0 and day_used.get(d, 0) < max_ticks_day:
                want = min(block_ticks, need, max_ticks_day - day_used.get(d, 0))
                j = i - want + 1
                if j >= 0 and ticks[i] - ticks[j] == TICK * (want - 1) and all(free(ticks[k]) for k in range(j, i + 1)):
                    s, e = ticks[j], ticks[i] + TICK
                    res.blocks.append((it.assessment_id, s, e))
                    mark(s, e, True)
                    need -= want
                    i = j - 2  # leave a 15-minute gap between blocks
                else:
                    i -= 1
            d -= timedelta(days=1)
        if need > 0:
            res.unscheduled[it.assessment_id] = need / 4
    res.blocks.sort(key=lambda b: b[1])
    return res


# ==================================================================================================
# F24 / FR-24 — Calendar Synchronization
# ==================================================================================================


# Calendar integration (ADR-0007).
#
# - ICS export: real (RFC 5545 text, escaping and line folding), served only
#   to the authenticated owner. No secret-URL feeds.
# - Google Calendar: live adapter (Calendar API v3) once Google credentials are set; events go only
#   into a dedicated "WorkloadHub deadlines" calendar the app creates. Without credentials it falls
#   back to the simulated adapter. Covered by tests with a stand-in transport; not yet exercised
#   against live Google from this codebase.
# - Microsoft: **Simulated** adapter.
# - Sync logic (create/update/cancel, duplicate prevention via a unique sync record, revocation,
#   status) is shared by both adapters.


# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
def student_events(db: Session, p: Any, horizon_days: int = 120) -> list[dict[str, Any]]:
    from app.controllers import queries

    user: User = p.user if hasattr(p, "user") else p
    now = utcnow()
    rows = db.execute(
        join_section_course(select(Assessment, Course.code))
        .join(
            Enrollment,
            (Enrollment.section_id == Section.id)
            & (Enrollment.student_id == user.id)
            & (Enrollment.status == "active"),
        )
        .where(
            Assessment.state == "published",
            Assessment.canceled_at.is_(None),
            Assessment.due_at >= now - timedelta(days=30),
            Assessment.due_at < now + timedelta(days=horizon_days),
        )
    ).all()
    ov = queries.overrides_for_student(db, user.id, [a.id for a, _ in rows])
    events = []
    for a, code in rows:
        due = max(a.due_at, ov[a.id]) if a.id in ov else a.due_at
        events.append(
            {
                "source_type": "assessment",
                "source_id": a.id,
                "title": f"{code}: {a.title} due",
                "start": due - timedelta(minutes=30),
                "end": due,
                "description": f"{a.kind.title()} for {code}. Weight {float(a.weight):g}%.",
            }
        )
    for b in db.scalars(
        select(StudyBlock).where(
            StudyBlock.student_id == user.id, StudyBlock.status == "accepted", StudyBlock.end_at > now
        )
    ):
        events.append(
            {
                "source_type": "study_block",
                "source_id": b.id,
                "title": "Study block",
                "start": b.start_at,
                "end": b.end_at,
                "description": "Planned study time.",
            }
        )
    return events


# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
def connect(db: Session, user: User, provider: str, token: str) -> CalendarConnection:
    """Simulated connection: records a connection without contacting any provider."""
    conn = db.scalar(
        select(CalendarConnection).where(CalendarConnection.user_id == user.id, CalendarConnection.provider == provider)
    )
    if conn is None:
        conn = CalendarConnection(user_id=user.id, provider=provider)
        db.add(conn)
    conn.access_token_encrypted = encrypt(token)
    conn.refresh_token_encrypted = None
    conn.status, conn.simulated, conn.last_error = "active", True, None
    db.flush()
    return conn


# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
def connect_google(db: Session, user: User, code: str) -> CalendarConnection:
    """Live Google connection: trade the authorization code for a refresh token and make sure the
    dedicated WorkloadHub calendar exists. The caller commits."""
    s = get_settings()
    if not google_configured() or s.google_client_secret is None:
        raise SsoNotConfigured("google")
    try:
        body = _token_request(
            GOOGLE_TOKEN_URL,
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": google_calendar_redirect_uri(),
                "client_id": str(s.google_client_id),
                "client_secret": s.google_client_secret.get_secret_value(),
            },
        )
    except SsoFailed as exc:
        raise CalendarProviderError("Google didn't accept the connection. Start again from Settings.") from exc
    refresh = str(body.get("refresh_token") or "")
    if GOOGLE_CALENDAR_SCOPE not in str(body.get("scope") or "").split():
        raise CalendarProviderError("Calendar access wasn't granted. Connect again and allow calendar access.")
    if not refresh:
        raise CalendarProviderError(
            "Google didn't grant ongoing access. Remove WorkloadHub under your Google Account's "
            "third-party access, then connect again."
        )
    conn = db.scalar(
        select(CalendarConnection).where(CalendarConnection.user_id == user.id, CalendarConnection.provider == "google")
    )
    if conn is None:
        conn = CalendarConnection(user_id=user.id, provider="google")
        db.add(conn)
    elif conn.simulated:
        # Moving from the simulated adapter: its fake event ids mean nothing to Google.
        db.flush()
        db.execute(delete(CalendarSyncRecord).where(CalendarSyncRecord.connection_id == conn.id))
        conn.external_calendar_id = None
    conn.simulated = False
    conn.access_token_encrypted = None
    conn.refresh_token_encrypted = encrypt(refresh)
    prov = GoogleCalendarProvider()
    try:
        conn.external_calendar_id = prov.ensure_calendar(conn, user.timezone)
    finally:
        prov.close()
    conn.status, conn.last_error = "active", None
    db.flush()
    return conn


def _hash(ev: dict[str, Any]) -> str:
    return hashlib.sha256(
        f"{ev['title']}|{ev['start'].isoformat()}|{ev['end'].isoformat()}|{ev['description']}".encode()
    ).hexdigest()


# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
def sync(db: Session, conn: CalendarConnection) -> dict[str, Any]:
    """Push the user's deadlines and study blocks to the connected calendar. Work done before a
    provider failure is kept (each event has its own record), and the failure is reported in
    `error` and on the connection instead of being raised, so the caller can still commit."""
    stats: dict[str, Any] = {"created": 0, "updated": 0, "canceled": 0}
    if conn.status != "active":
        return stats
    user = db.get(User, conn.user_id)
    assert user is not None
    prov = provider_for(conn)
    events = student_events(db, user)
    existing = {
        (r.source_type, r.source_id): r
        for r in db.scalars(select(CalendarSyncRecord).where(CalendarSyncRecord.connection_id == conn.id))
    }
    seen = set()
    try:
        for ev in events:
            key = (ev["source_type"], ev["source_id"])
            seen.add(key)
            h = _hash(ev)
            rec = existing.get(key)
            if rec is None:
                ext = prov.create_event(conn, ev)
                db.add(
                    CalendarSyncRecord(
                        connection_id=conn.id,
                        source_type=key[0],
                        source_id=key[1],
                        external_event_id=ext,
                        content_hash=h,
                    )
                )
                stats["created"] += 1
            elif rec.status == "canceled" or rec.content_hash != h:
                rec.external_event_id = prov.update_event(conn, rec.external_event_id, ev)
                rec.content_hash, rec.status = h, "synced"
                stats["updated"] += 1
        for key, rec in existing.items():
            if key not in seen and rec.status != "canceled":
                prov.cancel_event(conn, rec.external_event_id)
                rec.status = "canceled"
                stats["canceled"] += 1
        conn.last_error = None
        conn.last_sync_at = utcnow()
    except CalendarProviderError as exc:
        conn.last_error = str(exc)[:300]
        if exc.reconnect:
            conn.status = "error"
        stats["error"] = conn.last_error
        cal_log.warning("calendar_sync_failed", extra={"provider": conn.provider, "reconnect": exc.reconnect})
    finally:
        if isinstance(prov, GoogleCalendarProvider):
            prov.close()
    db.flush()
    return stats


# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
def revoke(db: Session, conn: CalendarConnection) -> None:
    prov = provider_for(conn)
    try:
        prov.revoke(conn)
    finally:
        if isinstance(prov, GoogleCalendarProvider):
            prov.close()
    conn.status, conn.access_token_encrypted, conn.refresh_token_encrypted = "revoked", None, None
    db.flush()
