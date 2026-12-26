"""Talks to Google Calendar. Without Google keys in .env the connection is simulated and nothing leaves the app."""

from __future__ import annotations

import logging
import uuid
from typing import Any, Protocol
from urllib.parse import quote, urlencode

import httpx

from app.config import get_settings
from app.controllers.security import decrypt
from app.models import CalendarConnection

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
