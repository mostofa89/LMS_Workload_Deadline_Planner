"""The deadline calendar and its .ics file (feature 6), and sending it to Google or Outlook (feature 24)."""

from __future__ import annotations

import hashlib
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol
from urllib.parse import quote, urlencode

import httpx
from sqlalchemy import and_, delete, literal, or_, select
from sqlalchemy.orm import Session, selectinload

from app.config import get_settings
from app.controllers.dashboard import student_work_items
from app.controllers.security import (
    AppError,
    NotFound,
    PermissionDenied,
    Principal,
    audit,
    constant_time_equals,
    create_jwt_token,
    decode_jwt_token,
    decrypt,
    encrypt,
    enrolled_section_ids_stmt,
    new_token,
    readable_section_ids_stmt,
    token_digest,
)
from app.database import utcnow
from app.models import (
    Assessment,
    CalendarConnection,
    CalendarSyncRecord,
    Course,
    DueDateOverride,
    ExamSession,
    GuardianLink,
    Institution,
    Section,
    StudyBlock,
    Submission,
    User,
)


# ==================================================================================================
# F06 deadline calendar. Both HTTP representations share the same visibility checks.
# ==================================================================================================


UI_KIND = {"lab": "assignment", "project": "project_milestone"}


def _ics_fold(line: str) -> str:
    """Fold at 75 UTF-8 bytes, including the continuation space."""
    chunks = []
    offset = size = 0
    for index, char in enumerate(line):
        width = len(char.encode("utf-8"))
        if size + width > 75:
            chunks.append(line[offset:index])
            offset = index
            size = 1
        size += width
    chunks.append(line[offset:])
    return "\r\n ".join(chunks)


def event_status(due: datetime, done: bool, now: datetime) -> str:
    if done:
        return "submitted"
    if due < now:
        return "overdue"
    return "due_soon" if due - now <= timedelta(hours=72) else "upcoming"


def _ics_escape(text: str) -> str:
    return (
        text.replace("\r\n", "\n")
        .replace("\r", "\n")
        .replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\n", "\\n")
    )


def _ics_time(d: datetime) -> str:
    return d.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def build_ics(events: list[dict[str, Any]]) -> str:
    """iCalendar text for events with uid, title, description, start, end."""
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//WorkloadHub//Deadlines//EN", "CALSCALE:GREGORIAN"]
    stamp = _ics_time(utcnow())
    for ev in events:
        lines += [
            "BEGIN:VEVENT",
            f"UID:{ev['uid']}",
            f"DTSTAMP:{stamp}",
            f"DTSTART:{_ics_time(ev['start'])}",
            f"DTEND:{_ics_time(ev['end'])}",
            f"SUMMARY:{_ics_escape(ev['title'])}",
            f"DESCRIPTION:{_ics_escape(ev['description'])}",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    return "\r\n".join(_ics_fold(line) for line in lines) + "\r\n"


def _deadlines(
    db: Session,
    p: Principal,
    now: datetime,
    *,
    student: User | None = None,
    share_status: bool = True,
    spread_days: int = 0,
) -> list[dict[str, Any]]:
    """Use the linked student's enrollment and extensions only after consent checks."""
    owner = student or p.user
    sections = enrolled_section_ids_stmt(owner.id) if student else readable_section_ids_stmt(p, "assessment.read")
    submitted = Submission.id if share_status else literal(None)
    stmt = (
        select(Assessment, Section, DueDateOverride.due_at, submitted)
        .join(Section, Section.id == Assessment.section_id)
        .outerjoin(
            DueDateOverride,
            and_(DueDateOverride.assessment_id == Assessment.id, DueDateOverride.student_id == owner.id),
        )
        .where(
            Section.institution_id == p.institution_id,
            Section.id.in_(sections),
            Assessment.state == "published",
            Assessment.canceled_at.is_(None),
        )
        .options(selectinload(Section.course), selectinload(Assessment.milestones))
        .order_by(Assessment.due_at, Assessment.id)
    )
    if share_status:
        stmt = stmt.outerjoin(
            Submission, and_(Submission.assessment_id == Assessment.id, Submission.student_id == owner.id)
        )
    prefix = f"g-{owner.id.hex[:8]}-" if student else ""
    title_prefix = f"{owner.full_name.split(' ')[0]}: " if student else ""
    start = now - timedelta(days=30)
    end = now + timedelta(days=120)
    deadlines = []
    milestones = []
    for task, section, override, submission in db.execute(stmt):
        course = section.course
        common = {
            "courseId": str(course.id if student else section.id),
            "courseCode": course.code,
            "courseColor": course.color,
            "allDay": False,
        }
        due = max(task.due_at, override) if override else task.due_at
        if not student or start <= due < end + timedelta(days=spread_days):
            kind = UI_KIND.get(task.kind, task.kind)
            lines = [line.strip(" -\u2022*\t") for line in task.description.splitlines() if line.strip()]
            deadlines.append(
                {
                    **common,
                    "id": f"{prefix or 'a-'}{task.id}",
                    "title": title_prefix + task.title,
                    "type": "assignment" if not student and kind == "study_session" else kind,
                    "start": due.isoformat(),
                    "status": event_status(due, submission is not None, now)
                    if share_status
                    else _neutral(due, now),
                    "description": f"Deadline for {owner.full_name}" if student else (lines[0] if lines else ""),
                }
            )
        if task.kind != "project":
            continue
        for milestone in task.milestones:
            if student and not start <= milestone.due_at < end:
                continue
            milestones.append(
                {
                    **common,
                    "id": f"{prefix}m-{milestone.id}",
                    "title": title_prefix + milestone.title,
                    "type": "project_milestone",
                    "start": milestone.due_at.isoformat(),
                    "status": _neutral(milestone.due_at, now)
                    if student
                    else event_status(milestone.due_at, False, now),
                    "description": f"Deadline for {owner.full_name}"
                    if student
                    else (milestone.deliverable or f"Milestone for {task.title}"),
                }
            )
    return milestones + deadlines if student else deadlines + milestones


def _neutral(due: datetime, now: datetime) -> str:
    # Legacy guardian date label, independent of the actual submission record.
    return "upcoming" if due > now else "submitted"


def _guardian_events(db: Session, p: Principal, now: datetime) -> list[dict[str, Any]]:
    if not p.has("guardian.read_linked"):
        return []
    institution = db.get(Institution, p.institution_id)
    if institution is None:
        return []
    settings = institution.settings or {}
    ceiling = settings.get("guardian.allowed_fields", ["deadlines", "workload_level", "submission_status"])
    if not isinstance(ceiling, list) or "deadlines" not in ceiling:
        return []
    spread = settings.get("workload.spread_days", 7)
    links = (
        select(GuardianLink, User)
        .join(User, User.id == GuardianLink.student_id)
        .where(
            GuardianLink.guardian_id == p.id,
            GuardianLink.status == "active",
            GuardianLink.verified_at.is_not(None),
            GuardianLink.revoked_at.is_(None),
            GuardianLink.student_consented_at.is_not(None),
            User.institution_id == p.institution_id,
        )
    )
    out = []
    for link, student in db.execute(links):
        fields = link.permitted_fields
        if not isinstance(fields, list) or "deadlines" not in fields:
            continue
        out.extend(
            _deadlines(
                db,
                p,
                now,
                student=student,
                share_status="submission_status" in fields and "submission_status" in ceiling,
                spread_days=spread if isinstance(spread, int) and 0 <= spread <= 365 else 7,
            )
        )
    return out


def calendar_events(db: Session, p: Principal) -> list[dict[str, Any]]:
    now = utcnow()
    events = _deadlines(db, p, now)
    events.extend(_exam_events(db, p, now))
    events.extend(_study_block_events(db, p, now))
    events.extend(_guardian_events(db, p, now))
    return sorted(events, key=lambda item: datetime.fromisoformat(item["start"]))


def _exam_events(db: Session, p: Principal, now: datetime) -> list[dict[str, Any]]:
    stmt = (
        select(ExamSession, Assessment, Section)
        .join(Assessment, Assessment.id == ExamSession.assessment_id)
        .join(Section, Section.id == Assessment.section_id)
        .join(Course, Course.id == Section.course_id)
        .where(
            Section.institution_id == p.institution_id,
            Assessment.state == "published",
            Assessment.canceled_at.is_(None),
            ExamSession.term_id == Course.term_id,
        )
        .options(selectinload(Section.course))
    )
    if not p.has("exam.read"):
        stmt = stmt.where(Assessment.section_id.in_(readable_section_ids_stmt(p, "assessment.read")))
    return [
        {
            "id": f"x-{es.id}",
            "title": f"{sec.course.code} {a.title}",
            "type": "exam",
            "courseId": str(sec.id),
            "courseCode": sec.course.code,
            "courseColor": sec.course.color,
            "start": es.starts_at.isoformat(),
            "end": (es.starts_at + timedelta(minutes=es.duration_minutes)).isoformat(),
            "allDay": False,
            "status": "upcoming" if es.starts_at > now else "submitted",
            "location": es.room,
        }
        for es, a, sec in db.execute(stmt)
    ]


def _study_block_events(db: Session, p: Principal, now: datetime) -> list[dict[str, Any]]:
    if not p.has_self("studyplan.manage"):
        return []
    rows = db.execute(
        select(StudyBlock, Assessment, Section)
        .outerjoin(Assessment, Assessment.id == StudyBlock.assessment_id)
        .outerjoin(Section, Section.id == Assessment.section_id)
        .where(
            StudyBlock.student_id == p.id,
            StudyBlock.end_at >= now - timedelta(days=14),
            or_(
                StudyBlock.assessment_id.is_(None),
                and_(
                    Section.institution_id == p.institution_id,
                    Section.id.in_(enrolled_section_ids_stmt(p.id)),
                    Assessment.state == "published",
                    Assessment.canceled_at.is_(None),
                ),
            ),
        )
        .options(selectinload(Section.course))
    )
    return [
        {
            "id": f"s-{b.id}",
            "title": f"Study: {a.title}" if a else "Study block",
            "type": "study_session",
            "courseId": str(sec.id) if sec else "",
            "courseCode": sec.course.code if sec else "",
            "courseColor": sec.course.color if sec else "#64748b",
            "start": b.start_at.isoformat(),
            "end": b.end_at.isoformat(),
            "allDay": False,
            "status": "upcoming",
        }
        for b, a, sec in rows
    ]


def calendar_ics(db: Session, p: Principal) -> str:
    """The caller's upcoming deadlines and exam sittings as an iCalendar file."""
    now = utcnow()
    events = []
    for e in calendar_events(db, p):
        start = datetime.fromisoformat(e["start"])
        if start < now - timedelta(days=7) or e["type"] == "study_session":
            continue
        end = datetime.fromisoformat(e["end"]) if e.get("end") else start + timedelta(minutes=30)
        events.append(
            {
                "uid": f"{e['id']}@workloadhub",
                "title": f"{e['courseCode']} {e['title']}".strip(),
                "description": e.get("description") or "",
                "start": start,
                "end": end,
            }
        )
    return build_ics(events)


# ==================================================================================================
# Talks to Google Calendar. Without Google keys in .env the connection is simulated and nothing
# leaves the app.
# ==================================================================================================


GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_REVOKE_URL = "https://oauth2.googleapis.com/revoke"
# Test hook: an httpx transport that stands in for the providers (no network in tests).
oauth_transport: httpx.BaseTransport | None = None


def oauth_client() -> httpx.Client:
    return httpx.Client(transport=oauth_transport, timeout=10.0)


def google_configured() -> bool:
    s = get_settings()
    return bool(s.google_client_id and s.google_client_secret.get_secret_value())


# Narrowest scope that works: the app may only create its own calendars and manage events on them.
GOOGLE_CALENDAR_SCOPE = "https://www.googleapis.com/auth/calendar.app.created"
GOOGLE_CALENDAR_API = "https://www.googleapis.com/calendar/v3"
CALENDAR_NAME = "DeadlineX deadlines"
RECONNECT_MESSAGE = "Google access has expired or was removed. Reconnect Google Calendar."


class CalendarProviderError(Exception):
    """A live calendar call failed. `reconnect` means the user must grant access again."""

    def __init__(self, message: str, *, reconnect: bool = False) -> None:
        super().__init__(message)
        self.reconnect = reconnect


class CalendarProvider(Protocol):
    simulated: bool

    def ensure_calendar(self, conn: CalendarConnection, timezone: str) -> str: ...
    def create_event(self, conn: CalendarConnection, ev: dict[str, Any]) -> str: ...
    def update_event(self, conn: CalendarConnection, external_id: str, ev: dict[str, Any]) -> str: ...
    def cancel_event(self, conn: CalendarConnection, external_id: str) -> None: ...
    def revoke(self, conn: CalendarConnection) -> None: ...
    def close(self) -> None: ...


class SimulatedCalendarProvider:
    """Never leaves the app; records calls for tests."""

    simulated = True
    calls: list[tuple[str, str]] = []

    def ensure_calendar(self, conn: CalendarConnection, timezone: str) -> str:
        return conn.external_calendar_id or f"sim-cal-{uuid.uuid4().hex[:12]}"

    def create_event(self, conn: CalendarConnection, ev: dict[str, Any]) -> str:
        external_id = f"sim-evt-{uuid.uuid4().hex[:12]}"
        self.calls.append(("create", external_id))
        return external_id

    def update_event(self, conn: CalendarConnection, external_id: str, ev: dict[str, Any]) -> str:
        self.calls.append(("update", external_id))
        return external_id

    def cancel_event(self, conn: CalendarConnection, external_id: str) -> None:
        self.calls.append(("cancel", external_id))

    def revoke(self, conn: CalendarConnection) -> None:
        self.calls.append(("revoke", str(conn.id)))

    def close(self) -> None:
        return None


class GoogleCalendarProvider:
    """Google Calendar v3. One instance serves one sync run (one token exchange, one HTTP client)."""

    simulated = False

    def __init__(self) -> None:
        self._access: str | None = None
        self._http: httpx.Client | None = None

    def close(self) -> None:
        if self._http is not None:
            self._http.close()
            self._http = None

    def _client(self) -> httpx.Client:
        if self._http is None:
            self._http = oauth_client()
        return self._http

    def _token(self, conn: CalendarConnection) -> str:
        if self._access:
            return self._access
        s = get_settings()
        refresh = decrypt(conn.refresh_token_encrypted) if conn.refresh_token_encrypted else None
        if not refresh or not google_configured():
            raise CalendarProviderError(RECONNECT_MESSAGE, reconnect=True)
        data = {
            "grant_type": "refresh_token",
            "refresh_token": refresh,
            "client_id": s.google_client_id,
            "client_secret": s.google_client_secret.get_secret_value(),
        }
        try:
            r = self._client().post(GOOGLE_TOKEN_URL, data=data)
        except httpx.HTTPError as exc:
            raise CalendarProviderError("Couldn't reach Google. Try again in a moment.") from exc
        if r.status_code in (400, 401):  # invalid_grant: access removed or token expired
            raise CalendarProviderError(RECONNECT_MESSAGE, reconnect=True)
        if r.status_code != 200:
            raise CalendarProviderError("Google sign-in service is unavailable. Try again in a moment.")
        self._access = str(r.json().get("access_token") or "")
        if not self._access:
            raise CalendarProviderError(RECONNECT_MESSAGE, reconnect=True)
        return self._access

    def _call(
        self, conn: CalendarConnection, method: str, path: str, body: dict[str, Any] | None = None
    ) -> httpx.Response:
        try:
            r = self._client().request(
                method,
                f"{GOOGLE_CALENDAR_API}{path}",
                json=body,
                headers={"Authorization": f"Bearer {self._token(conn)}"},
            )
        except httpx.HTTPError as exc:
            raise CalendarProviderError("Couldn't reach Google Calendar. Try again in a moment.") from exc
        if r.status_code == 401 or (r.status_code == 403 and "insufficient" in r.text.lower()):
            raise CalendarProviderError(RECONNECT_MESSAGE, reconnect=True)
        if r.status_code in (403, 429) or r.status_code >= 500:
            raise CalendarProviderError("Google Calendar is busy or unavailable. Try again in a moment.")
        return r

    @staticmethod
    def _event_body(ev: dict[str, Any]) -> dict[str, Any]:
        return {
            "summary": str(ev["title"])[:300],
            "description": str(ev["description"])[:2000],
            "start": {"dateTime": ev["start"].isoformat()},
            "end": {"dateTime": ev["end"].isoformat()},
            "source": {"title": "DeadlineX", "url": get_settings().public_app_url},
        }

    @staticmethod
    def _events_path(conn: CalendarConnection, event_id: str = "") -> str:
        if not conn.external_calendar_id:
            raise CalendarProviderError(RECONNECT_MESSAGE, reconnect=True)
        base = f"/calendars/{quote(conn.external_calendar_id, safe='')}/events"
        return f"{base}/{quote(event_id, safe='')}" if event_id else base

    def ensure_calendar(self, conn: CalendarConnection, timezone: str) -> str:
        """Reuse the DeadlineX calendar made earlier if it still exists, else create it."""
        if conn.external_calendar_id:
            r = self._call(conn, "GET", f"/calendars/{quote(conn.external_calendar_id, safe='')}")
            if r.status_code == 200:
                return conn.external_calendar_id
        r = self._call(conn, "POST", "/calendars", {"summary": CALENDAR_NAME, "timeZone": timezone or "UTC"})
        if r.status_code not in (200, 201) or not r.json().get("id"):
            raise CalendarProviderError("Google didn't let us create the DeadlineX calendar. Try reconnecting.")
        return str(r.json()["id"])

    def create_event(self, conn: CalendarConnection, ev: dict[str, Any]) -> str:
        r = self._call(conn, "POST", self._events_path(conn), self._event_body(ev))
        if r.status_code == 404:
            message = "The DeadlineX calendar was deleted in Google. Reconnect to create it again."
            raise CalendarProviderError(message, reconnect=True)
        if r.status_code not in (200, 201) or not r.json().get("id"):
            raise CalendarProviderError("Google Calendar refused an event. Try again in a moment.")
        return str(r.json()["id"])

    def update_event(self, conn: CalendarConnection, external_id: str, ev: dict[str, Any]) -> str:
        r = self._call(conn, "PUT", self._events_path(conn, external_id), self._event_body(ev))
        if r.status_code in (404, 410):  # deleted in Google: put it back
            return self.create_event(conn, ev)
        if r.status_code != 200:
            raise CalendarProviderError("Google Calendar refused an update. Try again in a moment.")
        return external_id

    def cancel_event(self, conn: CalendarConnection, external_id: str) -> None:
        r = self._call(conn, "DELETE", self._events_path(conn, external_id))
        if r.status_code not in (200, 204, 404, 410):
            raise CalendarProviderError("Google Calendar refused a removal. Try again in a moment.")

    def revoke(self, conn: CalendarConnection) -> None:
        """Best effort: ask Google to forget the grant. Local tokens are deleted either way."""
        refresh = decrypt(conn.refresh_token_encrypted) if conn.refresh_token_encrypted else None
        if refresh:
            try:
                self._client().post(GOOGLE_REVOKE_URL, data={"token": refresh})
            except httpx.HTTPError:
                log.warning("calendar_revoke_unreachable", extra={"provider": "google"})


def calendar_provider_for(conn: CalendarConnection) -> CalendarProvider:
    if conn.provider == "google" and not conn.simulated:
        return GoogleCalendarProvider()
    return SimulatedCalendarProvider()


def calendar_providers() -> list[dict[str, str]]:
    """`live` talks to the real provider; `simulated` never leaves the app."""
    return [
        {"id": "google", "name": "Google Calendar", "mode": "live" if google_configured() else "simulated"},
        {"id": "microsoft", "name": "Microsoft Outlook", "mode": "simulated"},
    ]


def google_calendar_redirect_uri() -> str:
    return f"{get_settings().public_app_url}/settings/calendar-callback"


def google_calendar_authorization_url(state: str) -> str:
    query = {
        "client_id": get_settings().google_client_id,
        "redirect_uri": google_calendar_redirect_uri(),
        "response_type": "code",
        "scope": GOOGLE_CALENDAR_SCOPE,
        "state": state,
        "access_type": "offline",  # a refresh token, so sync works while the user is away
        "prompt": "consent",  # Google only returns a refresh token when consent is shown
    }
    return f"{GOOGLE_AUTH_URL}?{urlencode(query)}"


def google_calendar_exchange(code: str) -> str:
    """Authorization code -> refresh token (raises CalendarProviderError)."""
    s = get_settings()
    if not google_configured():
        raise CalendarProviderError("Google Calendar isn't set up on this server.")
    data = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": google_calendar_redirect_uri(),
        "client_id": s.google_client_id,
        "client_secret": s.google_client_secret.get_secret_value(),
    }
    try:
        with oauth_client() as http:
            r = http.post(GOOGLE_TOKEN_URL, data=data, headers={"Accept": "application/json"})
        body = r.json() if r.content else {}
    except (httpx.HTTPError, ValueError) as exc:
        raise CalendarProviderError("Couldn't reach Google. Try again in a moment.") from exc
    if r.status_code != 200 or not isinstance(body, dict):
        raise CalendarProviderError("Google didn't accept the connection. Start again from Settings.")
    if GOOGLE_CALENDAR_SCOPE not in str(body.get("scope") or "").split():
        raise CalendarProviderError("Calendar access wasn't granted. Connect again and allow calendar access.")
    refresh = body.get("refresh_token")
    if not refresh:
        raise CalendarProviderError(
            "Google didn't grant ongoing access. Remove DeadlineX under your Google Account's "
            "third-party access, then connect again."
        )
    return str(refresh)


log = logging.getLogger("app.calendar")


# ==================================================================================================
# Sends a student's deadlines and study blocks to their own calendar (feature 24).
# ==================================================================================================


def _connection_row(c: CalendarConnection) -> dict[str, Any]:
    return {
        "id": c.id,
        "provider": c.provider,
        "status": c.status,
        "simulated": c.simulated,
        "last_sync_at": c.last_sync_at,
        "last_error": c.last_error,
    }


def calendar_connections(db: Session, p: Principal) -> list[dict[str, Any]]:
    return [
        _connection_row(c) for c in db.scalars(select(CalendarConnection).where(CalendarConnection.user_id == p.id))
    ]


def _calendar_owner(p: Principal) -> None:
    if not p.has_self("self.read"):
        raise PermissionDenied("Calendar sync is available for students' own deadlines.")


def calendar_connect_start(p: Principal, provider: str) -> tuple[str, str]:
    """Google's consent URL (live sync) and the browser binder for the state cookie."""
    _calendar_owner(p)
    if provider != "google" or not google_configured():
        raise AppError(
            "This calendar provider isn't set up for live sync.", code="CALENDAR_NOT_CONFIGURED", status_code=501
        )
    state, binder = _new_state(provider, p.id)
    return google_calendar_authorization_url(state), binder


def calendar_connect(
    db: Session, p: Principal, provider: str, code: str, state: str | None, binder: str | None
) -> dict[str, Any]:
    """Live Google once configured (code and browser state checked); otherwise a simulated connection."""
    _calendar_owner(p)
    connection = db.scalar(
        select(CalendarConnection).where(CalendarConnection.user_id == p.id, CalendarConnection.provider == provider)
    )
    if connection is None:
        connection = CalendarConnection(user_id=p.id, provider=provider)
        db.add(connection)
        db.flush()
    if provider == "google" and google_configured():
        _check_calendar_state(state, binder, provider, p.id)
        try:
            refresh = google_calendar_exchange(code)
            if connection.simulated:  # simulated event ids mean nothing to Google
                db.execute(delete(CalendarSyncRecord).where(CalendarSyncRecord.connection_id == connection.id))
                connection.external_calendar_id = None
            connection.simulated, connection.access_token_encrypted = False, None
            connection.refresh_token_encrypted = encrypt(refresh)
            google = GoogleCalendarProvider()
            try:
                connection.external_calendar_id = google.ensure_calendar(connection, p.user.timezone)
            finally:
                google.close()
        except CalendarProviderError as exc:
            raise AppError(str(exc), code="CALENDAR_CONNECT_FAILED", status_code=400) from exc
    else:
        connection.simulated, connection.refresh_token_encrypted = True, None
        connection.access_token_encrypted = encrypt(code)
    connection.status, connection.last_error = "active", None
    audit(
        db,
        p,
        "integration.calendar_connected",
        "access",
        f"{provider} calendar connected",
        target_type="calendar_connection",
        target_id=connection.id,
    )
    db.flush()
    return _connection_row(connection)


def _own_connection(db: Session, p: Principal, connection_id: uuid.UUID) -> CalendarConnection:
    connection = db.get(CalendarConnection, connection_id)
    if connection is None or connection.user_id != p.id:
        raise NotFound()
    return connection


def _sync_events(db: Session, user: User) -> list[dict[str, Any]]:
    now = utcnow()
    events = [
        {
            "source_type": "assessment",
            "source_id": it.id,
            "title": f"{it.course_code}: {it.title} due",
            "start": it.due_at - timedelta(minutes=30),
            "end": it.due_at,
            "description": f"{it.kind.title()} for {it.course_code}. Weight {it.weight:g}%.",
        }
        for it in student_work_items(db, [user], now - timedelta(days=30), now + timedelta(days=120))[user.id]
        if it.source == "assessment"
    ]
    events += [
        {
            "source_type": "study_block",
            "source_id": b.id,
            "title": "Study block",
            "start": b.start_at,
            "end": b.end_at,
            "description": "Planned study time.",
        }
        for b in db.scalars(
            select(StudyBlock).where(
                StudyBlock.student_id == user.id, StudyBlock.status == "accepted", StudyBlock.end_at > now
            )
        )
    ]
    return events


def sync_calendar(db: Session, p: Principal, connection_id: uuid.UUID) -> dict[str, Any]:
    """Push deadlines and accepted study blocks; each event has its own record, so work done before a provider
    failure is kept and the failure is reported (not raised)."""
    connection = _own_connection(db, p, connection_id)
    stats: dict[str, Any] = {"simulated": connection.simulated, "created": 0, "updated": 0, "canceled": 0}
    if connection.status != "active":
        return stats
    provider = calendar_provider_for(connection)
    existing = {
        (r.source_type, r.source_id): r
        for r in db.scalars(select(CalendarSyncRecord).where(CalendarSyncRecord.connection_id == connection.id))
    }
    seen = set()
    try:
        for event in _sync_events(db, p.user):
            key = (event["source_type"], event["source_id"])
            seen.add(key)
            digest = hashlib.sha256(
                f"{event['title']}|{event['start'].isoformat()}|{event['end'].isoformat()}|{event['description']}".encode()
            ).hexdigest()
            record_ = existing.get(key)
            if record_ is None:
                external = provider.create_event(connection, event)
                db.add(
                    CalendarSyncRecord(
                        connection_id=connection.id,
                        source_type=key[0],
                        source_id=key[1],
                        external_event_id=external,
                        content_hash=digest,
                    )
                )
                stats["created"] += 1
            elif record_.status == "canceled" or record_.content_hash != digest:
                record_.external_event_id = provider.update_event(connection, record_.external_event_id, event)
                record_.content_hash, record_.status = digest, "synced"
                stats["updated"] += 1
        for key, record_ in existing.items():
            if key not in seen and record_.status != "canceled":
                provider.cancel_event(connection, record_.external_event_id)
                record_.status = "canceled"
                stats["canceled"] += 1
        connection.last_error, connection.last_sync_at = None, utcnow()
    except CalendarProviderError as exc:
        connection.last_error = str(exc)[:300]
        if exc.reconnect:
            connection.status = "error"
        stats["error"] = connection.last_error
    finally:
        provider.close()
    db.flush()
    return stats


def revoke_calendar(db: Session, p: Principal, connection_id: uuid.UUID) -> dict[str, Any]:
    connection = _own_connection(db, p, connection_id)
    provider = calendar_provider_for(connection)
    try:
        provider.revoke(connection)
    finally:
        provider.close()
    connection.status, connection.access_token_encrypted, connection.refresh_token_encrypted = "revoked", None, None
    audit(
        db,
        p,
        "integration.calendar_revoked",
        "access",
        f"{connection.provider} calendar disconnected",
        target_type="calendar_connection",
        target_id=connection.id,
    )
    return _connection_row(connection)


OAUTH_STATE_MINUTES = 10
STATE_PURPOSE = "calendar_state"  # never accepted for signing in


def _new_state(provider: str, user_id: uuid.UUID) -> tuple[str, str]:
    """(signed state, browser binder). Only the binder's digest is in the state, so the state is useless in a
    browser other than the one that started."""
    binder = new_token(24)
    claims = {"prv": provider, "bh": token_digest("oauth:" + binder)}
    return create_jwt_token(user_id, STATE_PURPOSE, timedelta(minutes=OAUTH_STATE_MINUTES), claims), binder


def _check_calendar_state(state: str | None, binder: str | None, provider: str, user_id: uuid.UUID) -> None:
    claims = decode_jwt_token(state or "", STATE_PURPOSE)
    if (
        claims is None
        or not binder
        or claims.get("prv") != provider
        or claims.get("sub") != str(user_id)
        or not constant_time_equals(str(claims.get("bh")), token_digest("oauth:" + binder))
    ):
        message = "That attempt expired or didn't start in this browser. Start again."
        raise AppError(message, code="OAUTH_STATE_INVALID", status_code=400)
