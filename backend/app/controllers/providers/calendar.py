"""Calendar provider adapters (ADR-0007): simulated and Google Calendar providers."""

from __future__ import annotations

import logging
import uuid
from typing import Any, Protocol
from urllib.parse import quote, urlencode

import httpx

from app.config import get_settings
from app.controllers.providers.sso import (
    GOOGLE_AUTH_URL,
    GOOGLE_REVOKE_URL,
    GOOGLE_TOKEN_URL,
    google_configured,
    oauth_client,
)
from app.models.models import (
    CalendarConnection,
)
from app.security import decrypt

cal_log = logging.getLogger("app.calendar")


class CalendarProviderError(Exception):
    """A live calendar provider call failed. `reconnect` means the user must grant access again."""

    def __init__(self, message: str, *, reconnect: bool = False) -> None:
        super().__init__(message)
        self.reconnect = reconnect


class CalendarProvider(Protocol):
    simulated: bool

    def create_event(self, conn: CalendarConnection, ev: dict[str, Any]) -> str: ...
    def update_event(self, conn: CalendarConnection, external_id: str, ev: dict[str, Any]) -> str: ...
    def cancel_event(self, conn: CalendarConnection, external_id: str) -> None: ...
    def revoke(self, conn: CalendarConnection) -> None: ...


class SimulatedCalendarProvider:
    simulated = True
    calls: list[tuple[str, str]] = []  # test introspection

    def create_event(self, conn: CalendarConnection, ev: dict[str, Any]) -> str:
        ext = f"sim-evt-{uuid.uuid4().hex[:12]}"
        self.calls.append(("create", ext))
        return ext

    def update_event(self, conn: CalendarConnection, external_id: str, ev: dict[str, Any]) -> str:
        self.calls.append(("update", external_id))
        return external_id

    def cancel_event(self, conn: CalendarConnection, external_id: str) -> None:
        self.calls.append(("cancel", external_id))

    def revoke(self, conn: CalendarConnection) -> None:
        self.calls.append(("revoke", str(conn.id)))


# Narrowest scope that works: the app may only create its own secondary calendars and manage the
# events on them. It cannot read or change anything else in the user's Google Calendar.
GOOGLE_CALENDAR_SCOPE = "https://www.googleapis.com/auth/calendar.app.created"


GOOGLE_CALENDAR_API = "https://www.googleapis.com/calendar/v3"


CALENDAR_NAME = "WorkloadHub deadlines"


RECONNECT_MESSAGE = "Google access has expired or was removed. Reconnect Google Calendar."


def google_calendar_redirect_uri() -> str:
    return f"{get_settings().public_app_url}/settings/calendar-callback"


def google_calendar_authorization_url(state: str) -> str:
    q = {
        "client_id": get_settings().google_client_id,
        "redirect_uri": google_calendar_redirect_uri(),
        "response_type": "code",
        "scope": GOOGLE_CALENDAR_SCOPE,
        "state": state,
        "access_type": "offline",  # ask for a refresh token so sync works when the user is away
        "prompt": "consent",  # Google only returns a refresh token when consent is shown
    }
    return f"{GOOGLE_AUTH_URL}?{urlencode(q)}"


class GoogleCalendarProvider:
    """Google Calendar v3 over HTTPS. One instance serves one sync run: it trades the stored refresh
    token for an access token once and reuses the connection."""

    simulated = False

    def __init__(self) -> None:
        self._access: str | None = None
        self._http: httpx.Client | None = None

    # -- plumbing
    def _client(self) -> httpx.Client:
        if self._http is None:
            self._http = oauth_client()
        return self._http

    def close(self) -> None:
        if self._http is not None:
            self._http.close()
            self._http = None

    def _token(self, conn: CalendarConnection) -> str:
        if self._access:
            return self._access
        s = get_settings()
        refresh = decrypt(conn.refresh_token_encrypted) if conn.refresh_token_encrypted else None
        if not refresh or not google_configured() or s.google_client_secret is None:
            raise CalendarProviderError(RECONNECT_MESSAGE, reconnect=True)
        try:
            r = self._client().post(
                GOOGLE_TOKEN_URL,
                data={
                    "grant_type": "refresh_token",
                    "refresh_token": refresh,
                    "client_id": str(s.google_client_id),
                    "client_secret": s.google_client_secret.get_secret_value(),
                },
            )
        except httpx.HTTPError as exc:
            raise CalendarProviderError("Couldn't reach Google. Try again in a moment.") from exc
        if r.status_code in (400, 401):  # invalid_grant: the user removed access or the token expired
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
        if r.status_code == 401:
            raise CalendarProviderError(RECONNECT_MESSAGE, reconnect=True)
        if r.status_code == 403 and "insufficient" in r.text.lower():
            raise CalendarProviderError(RECONNECT_MESSAGE, reconnect=True)
        if r.status_code in (403, 429) or r.status_code >= 500:
            raise CalendarProviderError("Google Calendar is busy or unavailable. Try again in a moment.")
        return r

    @staticmethod
    def _event(ev: dict[str, Any]) -> dict[str, Any]:
        return {
            "summary": str(ev["title"])[:300],
            "description": str(ev["description"])[:2000],
            "start": {"dateTime": ev["start"].isoformat()},
            "end": {"dateTime": ev["end"].isoformat()},
            "source": {"title": "WorkloadHub", "url": get_settings().public_app_url},
        }

    def _events_path(self, conn: CalendarConnection, event_id: str = "") -> str:
        if not conn.external_calendar_id:
            raise CalendarProviderError(RECONNECT_MESSAGE, reconnect=True)
        base = f"/calendars/{quote(conn.external_calendar_id, safe='')}/events"
        return f"{base}/{quote(event_id, safe='')}" if event_id else base

    # -- CalendarProvider
    def ensure_calendar(self, conn: CalendarConnection, timezone: str) -> str:
        """The dedicated calendar events go into: reuse the one made earlier if it still exists."""
        if conn.external_calendar_id:
            r = self._call(conn, "GET", f"/calendars/{quote(conn.external_calendar_id, safe='')}")
            if r.status_code == 200:
                return conn.external_calendar_id
        r = self._call(conn, "POST", "/calendars", {"summary": CALENDAR_NAME, "timeZone": timezone or "UTC"})
        if r.status_code not in (200, 201) or not r.json().get("id"):
            raise CalendarProviderError("Google didn't let us create the WorkloadHub calendar. Try reconnecting.")
        return str(r.json()["id"])

    def create_event(self, conn: CalendarConnection, ev: dict[str, Any]) -> str:
        r = self._call(conn, "POST", self._events_path(conn), self._event(ev))
        if r.status_code == 404:  # the user deleted the WorkloadHub calendar in Google
            raise CalendarProviderError(
                "The WorkloadHub calendar was deleted in Google. Reconnect to create it again.", reconnect=True
            )
        if r.status_code not in (200, 201) or not r.json().get("id"):
            raise CalendarProviderError("Google Calendar refused an event. Try again in a moment.")
        return str(r.json()["id"])

    def update_event(self, conn: CalendarConnection, external_id: str, ev: dict[str, Any]) -> str:
        r = self._call(conn, "PUT", self._events_path(conn, external_id), self._event(ev))
        if r.status_code in (404, 410):  # the user deleted the event in Google: put it back
            return self.create_event(conn, ev)
        if r.status_code != 200:
            raise CalendarProviderError("Google Calendar refused an update. Try again in a moment.")
        return external_id

    def cancel_event(self, conn: CalendarConnection, external_id: str) -> None:
        r = self._call(conn, "DELETE", self._events_path(conn, external_id))
        if r.status_code not in (200, 204, 404, 410):  # already gone is fine
            raise CalendarProviderError("Google Calendar refused a removal. Try again in a moment.")

    def revoke(self, conn: CalendarConnection) -> None:
        """Best effort: tell Google to forget the grant. Local tokens are deleted either way."""
        refresh = decrypt(conn.refresh_token_encrypted) if conn.refresh_token_encrypted else None
        if refresh:
            try:
                self._client().post(GOOGLE_REVOKE_URL, data={"token": refresh})
            except httpx.HTTPError:
                cal_log.warning("calendar_revoke_unreachable", extra={"provider": "google"})


def provider_for(conn: CalendarConnection) -> CalendarProvider:
    if conn.provider == "google" and not conn.simulated:
        return GoogleCalendarProvider()
    return SimulatedCalendarProvider()


def calendar_providers() -> list[dict[str, str]]:
    """What the settings page offers. `live` talks to the real provider; `simulated` never leaves the app."""
    return [
        {"id": "google", "name": "Google Calendar", "mode": "live" if google_configured() else "simulated"},
        {"id": "microsoft", "name": "Microsoft Outlook", "mode": "simulated"},
    ]
