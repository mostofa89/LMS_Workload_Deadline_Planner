"""External clients: email/SMS, sign-in (Google, Apple), Google Calendar, AI, the local chat model, file storage and
the realtime bus. Nothing here contains business rules; each provider hides one integration."""

from __future__ import annotations

import json
import logging
import re
import smtplib
import ssl
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import quote, urlencode

import httpx
from pydantic import BaseModel, Field
from sqlalchemy import event
from sqlalchemy.orm import Session

from app import database
from app.config import get_settings
from app.models import CalendarConnection
from app.security import decrypt
from app.utils import utcnow

# ============================================================
# PROVIDER: EMAIL
# ============================================================
# Email and SMS provider adapters (ADR-0006): simulated providers, SMTP and the provider factories.


# Email / SMS / push provider adapters. Provider details stay behind this
# interface (ADR-0006).
#
# Status labels:
# - SimulatedEmailProvider / SimulatedSmsProvider: **Simulated**. Nothing leaves
#   the system; deliveries are recorded with simulated=True and status
#   "simulated". They are never reported as delivered.
# - SmtpEmailProvider: real SMTP code, **not exercised against a real server in
#   this repository's tests** (unverified).
# - Push: channel modeled ("push-ready"); no provider configured.
class ProviderError(Exception):
    """Transient failure; the delivery will be retried with backoff."""


@dataclass(frozen=True)
class SendResult:
    provider: str
    provider_message_id: str
    status: str  # "sent" | "simulated"
    simulated: bool


class EmailProvider(Protocol):
    name: str
    simulated: bool

    def send(self, to: str, subject: str, body: str, idempotency_key: str) -> SendResult: ...


class SmsProvider(Protocol):
    name: str
    simulated: bool

    def send(self, to: str, body: str, idempotency_key: str) -> SendResult: ...


class SimulatedEmailProvider:
    name = "simulated-email"
    simulated = True
    fail_next: int = 0  # test hook to exercise retry paths

    def send(self, to: str, subject: str, body: str, idempotency_key: str) -> SendResult:
        if SimulatedEmailProvider.fail_next > 0:
            SimulatedEmailProvider.fail_next -= 1
            raise ProviderError("simulated transient failure")
        return SendResult(self.name, f"sim-{uuid.uuid4().hex[:16]}", "simulated", True)


class SimulatedSmsProvider:
    name = "simulated-sms"
    simulated = True

    def send(self, to: str, body: str, idempotency_key: str) -> SendResult:
        return SendResult(self.name, f"sim-{uuid.uuid4().hex[:16]}", "simulated", True)


class SmtpEmailProvider:  # pragma: no cover - requires a real SMTP server
    name = "smtp"
    simulated = False

    def send(self, to: str, subject: str, body: str, idempotency_key: str) -> SendResult:
        s = get_settings()
        if not s.smtp_host:
            raise ProviderError("SMTP host not configured")
        msg = EmailMessage()
        msg["From"] = s.smtp_from
        msg["To"] = to
        msg["Subject"] = subject
        msg_id = f"<{idempotency_key.replace(':', '.')}@lms-planner>"
        msg["Message-ID"] = msg_id
        msg.set_content(body)
        ctx = ssl.create_default_context()
        try:
            # Port 465 is implicit TLS (SMTPS); any other port upgrades with STARTTLS.
            smtp_cls = smtplib.SMTP_SSL if s.smtp_port == 465 else smtplib.SMTP
            kwargs: dict[str, object] = {"context": ctx} if s.smtp_port == 465 else {}
            with smtp_cls(s.smtp_host, s.smtp_port, timeout=10, **kwargs) as smtp:  # type: ignore[arg-type]
                if s.smtp_port != 465:
                    smtp.starttls(context=ctx)
                if s.smtp_user and s.smtp_password:
                    smtp.login(s.smtp_user, s.smtp_password.get_secret_value())
                smtp.send_message(msg)
        except (OSError, smtplib.SMTPException) as exc:
            raise ProviderError(type(exc).__name__) from exc
        return SendResult(self.name, msg_id, "sent", False)


def email_provider() -> EmailProvider:
    return SmtpEmailProvider() if get_settings().email_provider == "smtp" else SimulatedEmailProvider()


def sms_provider() -> SmsProvider:
    return SimulatedSmsProvider()


# ============================================================
# PROVIDER: SSO
# ============================================================
# Sign-in provider adapters (ADR-0005): Google and Apple OpenID Connect, Entra/SAML boundaries
# and the simulated test provider.


# Sign-in providers (ADR-0005). Adapters implement `SsoProvider`.
#
# - Google and Apple: real OpenID Connect authorization-code flows. They report "configured" once
#   credentials are set (see docs/oauth-setup.md) and "not_configured" otherwise. **Not yet exercised
#   against the live providers from this codebase**: the flows are covered by tests with a stand-in
#   transport, so verify once with real credentials before relying on them.
# - Microsoft Entra ID and SAML 2.0: boundaries only (`SsoNotConfigured`).
# - `SimulatedSsoProvider` exists for tests and development and is refused in production.
class SsoNotConfigured(Exception):
    pass


class SsoFailed(Exception):
    """The provider refused the sign-in or returned something we can't trust."""


@dataclass(frozen=True)
class SsoAssertion:
    provider: str
    subject: str
    email: str
    email_verified: bool
    name: str = ""


class SsoProvider(Protocol):
    key: str
    label: str

    @property
    def status(self) -> str: ...  # "simulated" | "not_configured" | "configured"

    def redirect_uri(self) -> str: ...

    def authorization_url(self, state: str, nonce: str) -> str: ...

    def exchange(self, code: str, nonce: str | None = None) -> SsoAssertion: ...


GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"


GOOGLE_JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"


GOOGLE_ISSUERS = ("https://accounts.google.com", "accounts.google.com")


APPLE_AUTH_URL = "https://appleid.apple.com/auth/authorize"


APPLE_TOKEN_URL = "https://appleid.apple.com/auth/token"  # noqa: S105 - endpoint URL, not a secret


APPLE_JWKS_URL = "https://appleid.apple.com/auth/keys"


APPLE_ISSUER = "https://appleid.apple.com"


# Shared OAuth plumbing (also used by the Google Calendar adapter).
# Test hook: an httpx transport that stands in for the providers (no network in tests).
oauth_transport: httpx.BaseTransport | None = None


_jwks_clients: dict[str, Any] = {}


def oauth_client() -> httpx.Client:
    return httpx.Client(transport=oauth_transport, timeout=10.0)


def _signing_key(id_token: str, jwks_url: str) -> Any:  # pragma: no cover - fetches the provider's public keys
    import jwt

    client = _jwks_clients.get(jwks_url)
    if client is None:
        client = _jwks_clients[jwks_url] = jwt.PyJWKClient(jwks_url, cache_keys=True, timeout=10)
    return client.get_signing_key_from_jwt(id_token).key


def verify_id_token(
    id_token: str, *, jwks_url: str, audience: str, issuers: tuple[str, ...], nonce: str | None
) -> dict[str, Any]:
    """Checks an OpenID Connect ID token: provider signature, audience, issuer, expiry and nonce."""
    import jwt

    try:
        claims: dict[str, Any] = jwt.decode(
            id_token,
            _signing_key(id_token, jwks_url),
            algorithms=["RS256"],  # pinned: both providers sign ID tokens with RS256
            audience=audience,
            options={"require": ["exp", "iat", "sub", "iss", "aud"]},
            leeway=30,
        )
    except jwt.PyJWTError as exc:
        raise SsoFailed("invalid_id_token") from exc
    if claims.get("iss") not in issuers:
        raise SsoFailed("wrong_issuer")
    if nonce is not None and claims.get("nonce") != nonce:
        raise SsoFailed("nonce_mismatch")
    return claims


def _token_request(url: str, data: dict[str, str]) -> dict[str, Any]:
    try:
        with oauth_client() as http:
            r = http.post(url, data=data, headers={"Accept": "application/json"})
        body = r.json() if r.content else {}
    except (httpx.HTTPError, ValueError) as exc:
        raise SsoFailed("provider_unreachable") from exc
    if r.status_code != 200 or not isinstance(body, dict):
        # e.g. invalid_grant when the code was already used or the redirect URI doesn't match
        raise SsoFailed(str(body.get("error") if isinstance(body, dict) else "token_error")[:60])
    return body


class GoogleOidcProvider:
    """Sign in with Google (OpenID Connect authorization-code flow)."""

    key, label = "google", "Google"

    @property
    def status(self) -> str:
        return "configured" if google_configured() else "not_configured"

    def redirect_uri(self) -> str:
        return f"{get_settings().public_app_url}/sso/callback/google"

    def authorization_url(self, state: str, nonce: str) -> str:
        if not google_configured():
            raise SsoNotConfigured(self.key)
        q = {
            "client_id": get_settings().google_client_id,
            "redirect_uri": self.redirect_uri(),
            "response_type": "code",
            "scope": "openid email profile",
            "state": state,
            "nonce": nonce,
            "prompt": "select_account",
        }
        return f"{GOOGLE_AUTH_URL}?{urlencode(q)}"

    def exchange(self, code: str, nonce: str | None = None) -> SsoAssertion:
        s = get_settings()
        if not google_configured() or s.google_client_secret is None:
            raise SsoNotConfigured(self.key)
        body = _token_request(
            GOOGLE_TOKEN_URL,
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": self.redirect_uri(),
                "client_id": str(s.google_client_id),
                "client_secret": s.google_client_secret.get_secret_value(),
            },
        )
        claims = verify_id_token(
            str(body.get("id_token") or ""),
            jwks_url=GOOGLE_JWKS_URL,
            audience=str(s.google_client_id),
            issuers=GOOGLE_ISSUERS,
            nonce=nonce,
        )
        return _assertion(self.key, claims)


class AppleOidcProvider:
    """Sign in with Apple. Apple posts the result back to the server (`response_mode=form_post`), so its
    redirect URI is an API route that relays the code to the web app's callback page."""

    key, label = "apple", "Apple"

    def _configured(self) -> bool:
        s = get_settings()
        return bool(s.apple_team_id and s.apple_client_id and s.apple_key_id and s.apple_private_key)

    @property
    def status(self) -> str:
        return "configured" if self._configured() else "not_configured"

    def redirect_uri(self) -> str:
        return f"{get_settings().public_app_url}/api/v1/auth/sso/apple/return"

    def authorization_url(self, state: str, nonce: str) -> str:
        if not self._configured():
            raise SsoNotConfigured(self.key)
        q = {
            "client_id": get_settings().apple_client_id,
            "redirect_uri": self.redirect_uri(),
            "response_type": "code",
            "response_mode": "form_post",  # required by Apple whenever name or email is requested
            "scope": "name email",
            "state": state,
            "nonce": nonce,
        }
        return f"{APPLE_AUTH_URL}?{urlencode(q)}"

    def client_secret(self) -> str:
        """Apple's client secret is a short-lived ES256 JWT signed with the developer key (.p8)."""
        import jwt

        s = get_settings()
        if not self._configured() or s.apple_private_key is None:
            raise SsoNotConfigured(self.key)
        now = int(utcnow().timestamp())
        key = s.apple_private_key.get_secret_value().replace("\\n", "\n")
        try:
            return jwt.encode(
                {"iss": s.apple_team_id, "iat": now, "exp": now + 300, "aud": APPLE_ISSUER, "sub": s.apple_client_id},
                key,
                algorithm="ES256",
                headers={"kid": s.apple_key_id},
            )
        except (jwt.PyJWTError, ValueError, TypeError) as exc:
            raise SsoNotConfigured("apple_private_key_invalid") from exc

    def exchange(self, code: str, nonce: str | None = None) -> SsoAssertion:
        s = get_settings()
        body = _token_request(
            APPLE_TOKEN_URL,
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": self.redirect_uri(),
                "client_id": str(s.apple_client_id),
                "client_secret": self.client_secret(),
            },
        )
        claims = verify_id_token(
            str(body.get("id_token") or ""),
            jwks_url=APPLE_JWKS_URL,
            audience=str(s.apple_client_id),
            issuers=(APPLE_ISSUER,),
            nonce=nonce,
        )
        return _assertion(self.key, claims)


def _assertion(provider: str, claims: dict[str, Any]) -> SsoAssertion:
    email = str(claims.get("email") or "").strip().lower()
    if not email or not claims.get("sub"):
        raise SsoFailed("no_email")
    verified = claims.get("email_verified") in (True, "true")  # Apple sends the string "true"
    return SsoAssertion(provider, str(claims["sub"])[:255], email, verified, str(claims.get("name") or "")[:200])


class _UnconfiguredOidc:
    status = "not_configured"
    key = ""
    label = ""

    def redirect_uri(self) -> str:
        return f"{get_settings().public_app_url}/sso/callback/{self.key}"

    def authorization_url(self, state: str, nonce: str) -> str:
        raise SsoNotConfigured(self.key)

    def exchange(self, code: str, nonce: str | None = None) -> SsoAssertion:
        raise SsoNotConfigured(self.key)


class MicrosoftEntraProvider(_UnconfiguredOidc):
    key, label = "microsoft", "Microsoft Entra ID"


class SamlProvider(_UnconfiguredOidc):
    key, label = "saml", "SAML 2.0"


class SimulatedSsoProvider:
    """Test double: `code` is 'subject|email'. Never available in production."""

    key, label, status = "simulated", "Simulated SSO (development only)", "simulated"

    def redirect_uri(self) -> str:
        return f"{get_settings().public_app_url}/sso/callback/simulated"

    def authorization_url(self, state: str, nonce: str) -> str:
        return f"{self.redirect_uri()}?state={state}&code=SIMULATED"

    def exchange(self, code: str, nonce: str | None = None) -> SsoAssertion:
        if get_settings().env == "production":
            raise SsoNotConfigured(self.key)
        subject, _, email = code.partition("|")
        return SsoAssertion(self.key, subject, email.lower(), True)


PROVIDERS: dict[str, SsoProvider] = {
    p.key: p
    for p in (
        GoogleOidcProvider(),
        AppleOidcProvider(),
        MicrosoftEntraProvider(),
        SamlProvider(),
        SimulatedSsoProvider(),
    )
}


def available() -> list[dict[str, str]]:
    prod = get_settings().env == "production"
    return [
        {"key": p.key, "label": p.label, "status": p.status}
        for p in PROVIDERS.values()
        if not (prod and p.key == "simulated")
    ]


GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105 - endpoint URL, not a secret


GOOGLE_REVOKE_URL = "https://oauth2.googleapis.com/revoke"


def google_configured() -> bool:
    s = get_settings()
    return bool(s.google_client_id and s.google_client_secret)


# ============================================================
# PROVIDER: CALENDAR
# ============================================================
# Calendar provider adapters (ADR-0007): simulated and Google Calendar providers.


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


# ============================================================
# PROVIDER: AI
# ============================================================
# AI provider adapter (ADR-0008): provider protocol, Anthropic adapter, prompt, payload and
# the rule-based fallback.


class AIProvider(Protocol):
    name: str

    def complete(self, system: str, payload: dict[str, Any]) -> str: ...


class AnthropicProvider:  # pragma: no cover - needs network + key
    name = "anthropic"

    def complete(self, system: str, payload: dict[str, Any]) -> str:
        s = get_settings()
        if s.ai_api_key is None:
            raise ProviderUnavailable("no_api_key")
        try:
            r = httpx.post(
                "https://api.anthropic.com/v1/messages",
                headers={"x-api-key": s.ai_api_key.get_secret_value(), "anthropic-version": "2023-06-01"},
                json={
                    "model": s.ai_model,
                    "max_tokens": 600,
                    "system": system,
                    "messages": [{"role": "user", "content": json.dumps(payload, default=str)}],
                },
                timeout=s.ai_timeout_seconds,
            )
            r.raise_for_status()
            return str(r.json()["content"][0]["text"])
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            raise ProviderUnavailable(type(exc).__name__) from exc


_override: AIProvider | None = None  # test hook


def provider() -> AIProvider | None:
    if _override is not None:
        return _override
    return AnthropicProvider() if get_settings().ai_provider == "anthropic" else None


# AI utility boundary (ADR-0008).
#
# AI may only produce *suggestions*: workload summaries, plain-language metric
# explanations, draft study-plan tips. It cannot approve, grade, change dates,
# send messages or take any action; nothing it returns is saved automatically.
#
# Data handling: only the requesting user's own, already-authorized data, and
# only the fields listed in `FIELDS_SENT` (no names, emails or IDs). Output is
# validated against `AISuggestion`; timeouts, malformed output and provider
# outages fall back to the rule-based generator. Usage metadata (not content)
# is logged. Provider status: AnthropicProvider is **unverified** (not exercised
# in automated tests); default provider is "none" (rule-based only).
LABEL = "Suggestion. Review it before acting; it isn't a statistical finding."


FIELDS_SENT = ["week_level", "week_hours", "available_hours", "upcoming[title,course_code,due_date,effort_hours]"]


class AISuggestion(BaseModel):
    summary: str = Field(min_length=1, max_length=1200)
    tips: list[str] = Field(default_factory=list, max_length=5)


class ProviderUnavailable(Exception):
    pass


SYSTEM = (
    "You help a student plan their study week. Reply ONLY with JSON: "
    '{"summary": string (<= 3 sentences), "tips": [string, ...] (<= 5)}. '
    "Do not invent numbers. Do not claim certainty or causes."
)


def _payload(week: dict[str, Any], items: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "week_level": week["level"],
        "week_hours": week["hours"],
        "available_hours": week["available_hours"],
        "upcoming": [
            {
                "title": it["title"][:80],
                "course_code": it["course_code"],
                "due_date": it["due_at"].date().isoformat() if isinstance(it["due_at"], datetime) else it["due_at"],
                "effort_hours": it["effort_hours"],
            }
            for it in items[:10]
        ],
    }


def rule_based(week: dict[str, Any], items: list[dict[str, Any]]) -> AISuggestion:
    lvl = week["level"]
    words = {"light": "light", "moderate": "moderate", "heavy": "heavy", "overloaded": "overloaded"}[lvl]
    summary = (
        f"Your week looks {words}: about {week['hours']:.1f} hours of estimated work "
        f"against {week['available_hours']:.0f} hours you have available."
    )
    tips = []
    if items:
        biggest = max(items, key=lambda it: it["effort_hours"])
        tips.append(f"Start {biggest['title']} early; it's your largest task ({biggest['effort_hours']:g} h).")
    if lvl in ("heavy", "overloaded"):
        tips.append("Consider requesting an extension if two major deadlines fall on the same day.")
    if week.get("stacked"):
        tips.append("Two or more major assessments are due this week; spread study blocks across days.")
    return AISuggestion(summary=summary, tips=tips[:5])


# ============================================================
# PROVIDER: CHATBOT
# ============================================================
# Chat engine client: an open-source model served locally by Ollama.
#
# Nothing leaves the machine running the backend. Callers fall back to rule-based answers whenever
# `chat()` raises `EngineUnavailable`.


_THINK = re.compile(r"<think>.*?</think>", re.S)


class EngineUnavailable(Exception):
    pass


# Test hook: replaces the engine (signature: system, history -> answer).
engine_override: Callable[[str, list[dict[str, str]]], str] | None = None


def chat(system: str, history: list[dict[str, str]]) -> str:  # pragma: no cover - needs a running Ollama
    s = get_settings()
    try:
        r = httpx.post(
            f"{s.chat_ollama_url.rstrip('/')}/api/chat",
            json={
                "model": s.chat_model,
                "messages": [{"role": "system", "content": system}, *history],
                "stream": False,
                "options": {"temperature": 0.2, "num_ctx": 8192},
            },
            timeout=s.chat_timeout_seconds,
        )
        r.raise_for_status()
        text = str(r.json()["message"]["content"])
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        raise EngineUnavailable(type(exc).__name__) from exc
    text = _THINK.sub("", text).strip()
    if not text:
        raise EngineUnavailable("empty_answer")
    return text


def engine_status() -> dict[str, Any]:
    """Whether the local open-source model can answer right now (cheap check, short timeout)."""
    s = get_settings()
    if engine_override is not None:
        return {"engine": "test", "model": "test", "available": True}
    if s.chat_provider != "ollama":
        return {"engine": "rules", "model": None, "available": False, "reason": "disabled"}
    try:  # pragma: no cover - depends on a local Ollama
        r = httpx.get(f"{s.chat_ollama_url.rstrip('/')}/api/tags", timeout=1.5)
        r.raise_for_status()
        models = r.json().get("models", [])
        names = {m.get("name") for m in models} | {m.get("model") for m in models}
        ok = s.chat_model in names or f"{s.chat_model}:latest" in names
        reason = None if ok else "model_not_pulled"
        return {"engine": "ollama", "model": s.chat_model, "available": ok, "reason": reason}
    except (httpx.HTTPError, ValueError):
        return {"engine": "ollama", "model": s.chat_model, "available": False, "reason": "ollama_not_running"}


# ============================================================
# PROVIDER: STORAGE
# ============================================================
# File storage adapter support: extension allowlist, magic-byte checks and the storage root.


# File storage adapter (local disk). An S3-compatible adapter can implement
# the same three functions; provider details don't leak past this module.
#
# Security: extension allowlist, server-assigned content type (client value is
# ignored), size limit, random storage keys (no user-controlled paths), and
# files are served only through authorized endpoints as attachments.
ALLOWED: dict[str, str] = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".csv": "text/csv",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".zip": "application/zip",
}


MAGIC = {
    ".pdf": b"%PDF",
    ".png": b"\x89PNG",
    ".jpg": b"\xff\xd8\xff",
    ".jpeg": b"\xff\xd8\xff",
    ".zip": b"PK\x03\x04",
    ".docx": b"PK\x03\x04",
    ".xlsx": b"PK\x03\x04",
    ".pptx": b"PK\x03\x04",
}


def _root() -> Path:
    p = Path(get_settings().upload_dir)
    p.mkdir(parents=True, exist_ok=True)
    return p


# ============================================================
# PROVIDER: REALTIME
# ============================================================
# Real-time event bus: queue events in a transaction and publish them to Redis after commit.
#
# Importing this module registers the SQLAlchemy after_commit / after_rollback hooks.


# Real-time events over WebSockets, fanned out with Redis pub/sub.
#
# Producers call `queue_event(db, user_id, event)` inside a transaction. The
# event is published to `lms:user:<id>` only after that transaction commits
# (never for rolled-back work). Each API process subscribes per connected
# socket, so any replica can deliver to any user.
#
# Events carry identifiers and display text the recipient may already see in
# their notification list - never tokens or other users' data.
log = logging.getLogger("app.realtime")


def publish_now(user_id: uuid.UUID | str, payload: dict[str, Any]) -> bool:
    try:
        database.redis_conn().publish(channel(user_id), json.dumps(payload, default=str))
        return True
    except Exception as exc:  # noqa: BLE001 - best effort; the notification is already stored
        log.warning("realtime_publish_failed", extra={"error_type": type(exc).__name__})
        return False


@event.listens_for(Session, "after_commit")
def _after_commit(session: Session) -> None:
    pending = session.info.pop(_KEY, None)
    for uid, payload in pending or []:
        publish_now(uid, payload)


@event.listens_for(Session, "after_rollback")
def _after_rollback(session: Session) -> None:
    # A rollback of the outer transaction discards events for work that never happened.
    if not session.in_transaction():
        session.info.pop(_KEY, None)


_KEY = "realtime_events"


def channel(user_id: uuid.UUID | str) -> str:
    return f"lms:user:{user_id}"


def queue_event(db: Session, user_id: uuid.UUID, payload: dict[str, Any]) -> None:
    db.info.setdefault(_KEY, []).append((str(user_id), payload))
