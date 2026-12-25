"""External integrations, one section per provider. No business rules live here.

- EMAIL: simulated (default; nothing leaves the system) or SMTP.
- SSO: Google and Apple OpenID Connect, plus a simulated provider for development and tests.
- CALENDAR: simulated, or Google Calendar v3 (narrow app-created-calendars scope).
- CHAT: an open-source model served locally by Ollama.
- STORAGE: local disk with an extension allowlist, magic-byte checks and random storage keys.

Google/Apple sign-in and live Google Calendar are covered by tests with a stand-in HTTP transport
(`oauth_transport`) and have not been exercised against the live providers (see docs/oauth-setup.md).
"""

from __future__ import annotations

import logging
import re
import smtplib
import ssl
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from email.message import EmailMessage
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import quote, urlencode

import httpx
import jwt

from app.config import get_settings
from app.models.models import CalendarConnection
from app.security import decrypt
from app.utils import utcnow

log = logging.getLogger("app.providers")

# ============================================================
# EMAIL
# ============================================================


class ProviderError(Exception):
    """Transient delivery failure; the delivery is retried with backoff."""


@dataclass(frozen=True)
class SendResult:
    provider: str
    provider_message_id: str
    status: str  # "sent" | "simulated"
    simulated: bool


class SimulatedEmailProvider:
    """Records the delivery as "simulated"; never reports it as delivered."""

    name = "simulated-email"
    simulated = True
    fail_next: int = 0  # test hook: the next N sends raise ProviderError

    def send(self, to: str, subject: str, body: str, idempotency_key: str) -> SendResult:
        if SimulatedEmailProvider.fail_next > 0:
            SimulatedEmailProvider.fail_next -= 1
            raise ProviderError("simulated transient failure")
        return SendResult(self.name, f"sim-{uuid.uuid4().hex[:16]}", "simulated", True)


class SmtpEmailProvider:  # pragma: no cover - needs a real SMTP server
    name = "smtp"
    simulated = False

    def send(self, to: str, subject: str, body: str, idempotency_key: str) -> SendResult:
        s = get_settings()
        if not s.smtp_host:
            raise ProviderError("SMTP host not configured")
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = s.smtp_from, to, subject
        msg["Message-ID"] = f"<{idempotency_key.replace(':', '.')}@workloadhub>"
        msg.set_content(body)
        ctx = ssl.create_default_context()
        try:
            if s.smtp_port == 465:  # implicit TLS
                smtp: smtplib.SMTP = smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, timeout=10, context=ctx)
            else:
                smtp = smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=10)
                smtp.starttls(context=ctx)
            with smtp:
                if s.smtp_user and s.smtp_password:
                    smtp.login(s.smtp_user, s.smtp_password.get_secret_value())
                smtp.send_message(msg)
        except (OSError, smtplib.SMTPException) as exc:
            raise ProviderError(type(exc).__name__) from exc
        return SendResult(self.name, msg["Message-ID"], "sent", False)


def email_provider() -> SimulatedEmailProvider | SmtpEmailProvider:
    return SmtpEmailProvider() if get_settings().email_provider == "smtp" else SimulatedEmailProvider()


# ============================================================
# SHARED OAUTH PLUMBING (SSO and Google Calendar)
# ============================================================

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105  # nosec B105 - endpoint URL, not a secret
GOOGLE_REVOKE_URL = "https://oauth2.googleapis.com/revoke"
GOOGLE_JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
GOOGLE_ISSUERS = ("https://accounts.google.com", "accounts.google.com")
APPLE_AUTH_URL = "https://appleid.apple.com/auth/authorize"
APPLE_TOKEN_URL = "https://appleid.apple.com/auth/token"  # noqa: S105  # nosec B105 - endpoint URL, not a secret
APPLE_JWKS_URL = "https://appleid.apple.com/auth/keys"
APPLE_ISSUER = "https://appleid.apple.com"

# Test hook: an httpx transport that stands in for the providers (no network in tests).
oauth_transport: httpx.BaseTransport | None = None
# Test hook: replaces JWKS lookups (id_token -> verification key).
signing_key_override: Callable[[str], Any] | None = None
_jwks_clients: dict[str, jwt.PyJWKClient] = {}


def oauth_client() -> httpx.Client:
    return httpx.Client(transport=oauth_transport, timeout=10.0)


def google_configured() -> bool:
    s = get_settings()
    return bool(s.google_client_id and s.google_client_secret)


def apple_configured() -> bool:
    s = get_settings()
    return bool(s.apple_team_id and s.apple_client_id and s.apple_key_id and s.apple_private_key)


# ============================================================
# SSO
# ============================================================


class SsoNotConfigured(Exception):
    """The provider has no credentials yet."""


class SsoFailed(Exception):
    """The provider refused the sign-in or returned something that can't be trusted."""


@dataclass(frozen=True)
class SsoAssertion:
    provider: str
    subject: str
    email: str
    email_verified: bool
    name: str = ""


SSO_LABELS = {"google": "Google", "apple": "Apple", "simulated": "Simulated SSO (development only)"}


def sso_status(provider: str) -> str:
    """ "configured" | "not_configured" | "simulated"."""
    if provider == "simulated":
        return "simulated"
    configured = google_configured() if provider == "google" else apple_configured()
    return "configured" if configured else "not_configured"


def sso_providers() -> list[dict[str, str]]:
    keys = ["google", "apple"] + ([] if get_settings().env == "production" else ["simulated"])
    return [{"key": k, "label": SSO_LABELS[k], "status": sso_status(k)} for k in keys]


def sso_redirect_uri(provider: str) -> str:
    base = get_settings().public_app_url
    # Apple posts its answer to the API (form_post), which relays it to the web app's callback page.
    return f"{base}/api/v1/auth/sso/apple/return" if provider == "apple" else f"{base}/sso/callback/{provider}"


def sso_authorization_url(provider: str, state: str, nonce: str) -> str:
    if provider == "simulated":
        return f"{sso_redirect_uri(provider)}?state={state}&code=SIMULATED"
    if sso_status(provider) != "configured":
        raise SsoNotConfigured(provider)
    s = get_settings()
    if provider == "google":
        query = {"client_id": s.google_client_id, "scope": "openid email profile", "prompt": "select_account"}
        base_url = GOOGLE_AUTH_URL
    else:
        query = {"client_id": s.apple_client_id, "scope": "name email", "response_mode": "form_post"}
        base_url = APPLE_AUTH_URL
    query.update({"redirect_uri": sso_redirect_uri(provider), "response_type": "code", "state": state, "nonce": nonce})
    return f"{base_url}?{urlencode(query)}"


def sso_exchange(provider: str, code: str, nonce: str | None) -> SsoAssertion:
    """Trade the authorization code for a verified identity."""
    s = get_settings()
    if provider == "simulated":
        if s.env == "production":
            raise SsoNotConfigured(provider)
        subject, _, email = code.partition("|")  # test double: code is "subject|email"
        return SsoAssertion(provider, subject, email.lower(), True)
    if sso_status(provider) != "configured":
        raise SsoNotConfigured(provider)
    issuers: tuple[str, ...]
    if provider == "google":
        assert s.google_client_secret is not None
        client_id, client_secret = str(s.google_client_id), s.google_client_secret.get_secret_value()
        token_url, jwks_url, issuers = GOOGLE_TOKEN_URL, GOOGLE_JWKS_URL, GOOGLE_ISSUERS
    else:
        client_id, client_secret = str(s.apple_client_id), _apple_client_secret()
        token_url, jwks_url, issuers = APPLE_TOKEN_URL, APPLE_JWKS_URL, (APPLE_ISSUER,)
    body = _token_request(
        token_url,
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": sso_redirect_uri(provider),
            "client_id": client_id,
            "client_secret": client_secret,
        },
    )
    claims = _verify_id_token(str(body.get("id_token") or ""), jwks_url, client_id, issuers, nonce)
    email = str(claims.get("email") or "").strip().lower()
    if not email or not claims.get("sub"):
        raise SsoFailed("no_email")
    verified = claims.get("email_verified") in (True, "true")  # Apple sends the string "true"
    return SsoAssertion(provider, str(claims["sub"])[:255], email, verified, str(claims.get("name") or "")[:200])


def _apple_client_secret() -> str:
    """Apple's client secret is a short-lived ES256 JWT signed with the developer key (.p8)."""
    s = get_settings()
    assert s.apple_private_key is not None
    now = int(utcnow().timestamp())
    claims = {"iss": s.apple_team_id, "iat": now, "exp": now + 300, "aud": APPLE_ISSUER, "sub": s.apple_client_id}
    key = s.apple_private_key.get_secret_value().replace("\\n", "\n")
    try:
        return jwt.encode(claims, key, algorithm="ES256", headers={"kid": s.apple_key_id})
    except (jwt.PyJWTError, ValueError, TypeError) as exc:
        raise SsoNotConfigured("apple_private_key_invalid") from exc


def _token_request(url: str, data: dict[str, str]) -> dict[str, Any]:
    try:
        with oauth_client() as http:
            r = http.post(url, data=data, headers={"Accept": "application/json"})
        body = r.json() if r.content else {}
    except (httpx.HTTPError, ValueError) as exc:
        raise SsoFailed("provider_unreachable") from exc
    if r.status_code != 200 or not isinstance(body, dict):
        raise SsoFailed(str(body.get("error") if isinstance(body, dict) else "token_error")[:60])
    return body


def _verify_id_token(
    id_token: str, jwks_url: str, audience: str, issuers: tuple[str, ...], nonce: str | None
) -> dict[str, Any]:
    """Provider signature (RS256 pinned), audience, issuer, expiry and nonce."""
    try:
        if signing_key_override is not None:
            key = signing_key_override(id_token)
        else:  # pragma: no cover - fetches the provider's public keys
            client = _jwks_clients.setdefault(jwks_url, jwt.PyJWKClient(jwks_url, cache_keys=True, timeout=10))
            key = client.get_signing_key_from_jwt(id_token).key
        claims: dict[str, Any] = jwt.decode(
            id_token,
            key,
            algorithms=["RS256"],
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


# ============================================================
# CALENDAR
# ============================================================

# Narrowest scope that works: the app may only create its own calendars and manage events on them.
GOOGLE_CALENDAR_SCOPE = "https://www.googleapis.com/auth/calendar.app.created"
GOOGLE_CALENDAR_API = "https://www.googleapis.com/calendar/v3"
CALENDAR_NAME = "WorkloadHub deadlines"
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
        if not refresh or not google_configured() or s.google_client_secret is None:
            raise CalendarProviderError(RECONNECT_MESSAGE, reconnect=True)
        data = {
            "grant_type": "refresh_token",
            "refresh_token": refresh,
            "client_id": str(s.google_client_id),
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
            "source": {"title": "WorkloadHub", "url": get_settings().public_app_url},
        }

    @staticmethod
    def _events_path(conn: CalendarConnection, event_id: str = "") -> str:
        if not conn.external_calendar_id:
            raise CalendarProviderError(RECONNECT_MESSAGE, reconnect=True)
        base = f"/calendars/{quote(conn.external_calendar_id, safe='')}/events"
        return f"{base}/{quote(event_id, safe='')}" if event_id else base

    def ensure_calendar(self, conn: CalendarConnection, timezone: str) -> str:
        """Reuse the WorkloadHub calendar made earlier if it still exists, else create it."""
        if conn.external_calendar_id:
            r = self._call(conn, "GET", f"/calendars/{quote(conn.external_calendar_id, safe='')}")
            if r.status_code == 200:
                return conn.external_calendar_id
        r = self._call(conn, "POST", "/calendars", {"summary": CALENDAR_NAME, "timeZone": timezone or "UTC"})
        if r.status_code not in (200, 201) or not r.json().get("id"):
            raise CalendarProviderError("Google didn't let us create the WorkloadHub calendar. Try reconnecting.")
        return str(r.json()["id"])

    def create_event(self, conn: CalendarConnection, ev: dict[str, Any]) -> str:
        r = self._call(conn, "POST", self._events_path(conn), self._event_body(ev))
        if r.status_code == 404:
            message = "The WorkloadHub calendar was deleted in Google. Reconnect to create it again."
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
    if not google_configured() or s.google_client_secret is None:
        raise CalendarProviderError("Google Calendar isn't set up on this server.")
    data = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": google_calendar_redirect_uri(),
        "client_id": str(s.google_client_id),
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
            "Google didn't grant ongoing access. Remove WorkloadHub under your Google Account's "
            "third-party access, then connect again."
        )
    return str(refresh)


# ============================================================
# CHAT (local open-source model via Ollama)
# ============================================================

_THINK = re.compile(r"<think>.*?</think>", re.S)


class EngineUnavailable(Exception):
    """The chat model can't answer; callers fall back to rule-based answers."""


# Test hook: replaces the engine (system prompt, history) -> answer.
chat_engine_override: Callable[[str, list[dict[str, str]]], str] | None = None


def chat(system: str, history: list[dict[str, str]]) -> str:
    if chat_engine_override is not None:
        return chat_engine_override(system, history)
    s = get_settings()
    if s.chat_provider != "ollama":
        raise EngineUnavailable("disabled")
    try:  # pragma: no cover - needs a running Ollama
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
        text = _THINK.sub("", str(r.json()["message"]["content"])).strip()
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        raise EngineUnavailable(type(exc).__name__) from exc
    if not text:
        raise EngineUnavailable("empty_answer")
    return text


def chat_engine_status() -> dict[str, Any]:
    """Whether the local model can answer right now (cheap check, short timeout)."""
    s = get_settings()
    if chat_engine_override is not None:
        return {"engine": "test", "model": "test", "available": True, "reason": None}
    if s.chat_provider != "ollama":
        return {"engine": "rules", "model": None, "available": False, "reason": "disabled"}
    try:  # pragma: no cover - depends on a local Ollama
        r = httpx.get(f"{s.chat_ollama_url.rstrip('/')}/api/tags", timeout=1.5)
        r.raise_for_status()
        models = r.json().get("models", [])
        names = {m.get("name") for m in models} | {m.get("model") for m in models}
        ok = s.chat_model in names or f"{s.chat_model}:latest" in names
        return {
            "engine": "ollama",
            "model": s.chat_model,
            "available": ok,
            "reason": None if ok else "model_not_pulled",
        }
    except (httpx.HTTPError, ValueError):
        return {"engine": "ollama", "model": s.chat_model, "available": False, "reason": "ollama_not_running"}


# ============================================================
# STORAGE (local disk)
# ============================================================
# Extension allowlist, server-assigned content type (the client's value is ignored), magic-byte checks
# and random storage keys (no user-controlled paths). Files are served only through authorized routes.

ALLOWED_TYPES: dict[str, str] = {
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
MAGIC_BYTES = {
    ".pdf": b"%PDF",
    ".png": b"\x89PNG",
    ".jpg": b"\xff\xd8\xff",
    ".jpeg": b"\xff\xd8\xff",
    ".zip": b"PK\x03\x04",
    ".docx": b"PK\x03\x04",
    ".xlsx": b"PK\x03\x04",
    ".pptx": b"PK\x03\x04",
}


def _storage_root(folder: str) -> Path:
    path = Path(folder)
    path.mkdir(parents=True, exist_ok=True)
    return path


def store_bytes(data: bytes, folder: str | None = None) -> str:
    """Write `data` under a random key and return the key."""
    key = uuid.uuid4().hex
    (_storage_root(folder or get_settings().upload_dir) / key).write_bytes(data)
    return key


def load_bytes(key: str, folder: str | None = None) -> bytes:
    if not re.fullmatch(r"[0-9a-f]{32}", key):
        raise FileNotFoundError(key)
    return (_storage_root(folder or get_settings().upload_dir) / key).read_bytes()


REPORT_FILE = re.compile(r"^[0-9a-f]{32}\.(xlsx|pdf)$")


def save_report_file(name: str, data: bytes) -> None:
    if not REPORT_FILE.match(name):
        raise ValueError("invalid report file name")
    (_storage_root(get_settings().report_dir) / name).write_bytes(data)


def load_report_file(name: str) -> bytes:
    if not REPORT_FILE.match(name):
        raise FileNotFoundError(name)
    return (_storage_root(get_settings().report_dir) / name).read_bytes()
