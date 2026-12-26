"""Sign in with Google / Apple — OpenID Connect provider adapters (a helper for controls.py).

Each adapter builds the provider's consent URL and turns the authorization code it sends back into
a verified identity: the ID token's signature is checked against the provider's published keys, and
its audience, issuer, expiry and nonce are checked too. Decisions (link, sign in, sign up) live in
controls.py.

The `simulated` provider stands in for a real one in development and tests (never in production):
its "code" is `email|full name|subject`.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from functools import lru_cache
from typing import Any
from urllib.parse import urlencode

import httpx
import jwt

from app.config import get_settings
from app.controllers.security import constant_time_equals


@dataclass(frozen=True)
class Identity:
    provider: str
    subject: str
    email: str
    email_verified: bool
    name: str = ""


class SsoNotConfigured(Exception):
    pass


class SsoFailed(Exception):
    pass


#==========================================================================================================
# HTTP and key lookups (patched in tests)                                                                ||
#==========================================================================================================


def _post_token(url: str, data: dict[str, str]) -> dict[str, Any]:
    try:
        response = httpx.post(url, data=data, headers={"Accept": "application/json"}, timeout=10)
    except httpx.HTTPError as exc:
        raise SsoFailed("provider unreachable") from exc
    if response.status_code != 200:
        raise SsoFailed(f"token endpoint answered {response.status_code}")
    return response.json()


@lru_cache(maxsize=4)
def _jwks_client(url: str) -> jwt.PyJWKClient:
    return jwt.PyJWKClient(url, cache_keys=True, lifespan=3600)


def _signing_key(jwks_url: str, token: str) -> Any:
    try:
        return _jwks_client(jwks_url).get_signing_key_from_jwt(token).key
    except jwt.PyJWTError as exc:
        raise SsoFailed("signing key not found") from exc


def _verify_id_token(token: str, *, jwks_url: str, audience: str, issuers: tuple[str, ...], nonce: str) -> dict:
    key = _signing_key(jwks_url, token)
    try:
        claims: dict[str, Any] = jwt.decode(
            token,
            key,
            algorithms=["RS256"],
            audience=audience,
            issuer=list(issuers),
            options={"require": ["exp", "iat", "sub", "iss", "aud"]},
            leeway=30,
        )
    except jwt.PyJWTError as exc:
        raise SsoFailed(f"invalid id_token: {type(exc).__name__}") from exc
    if not constant_time_equals(str(claims.get("nonce", "")), nonce):
        raise SsoFailed("nonce mismatch")
    return claims


def _truthy(value: Any) -> bool:
    return value is True or str(value).lower() == "true"  # Apple sends "true" as a string


#==========================================================================================================
# Providers                                                                                              ||
#==========================================================================================================

class OidcProvider:
    """What Google and Apple have in common: trading the code for an ID token and checking it."""

    key: str
    TOKEN_URL: str
    JWKS_URL: str
    ISSUERS: tuple[str, ...]

    def configured(self) -> bool:
        raise NotImplementedError

    def redirect_uri(self) -> str:
        raise NotImplementedError

    def _credentials(self) -> tuple[str, str]:
        """The client ID and the client secret."""
        raise NotImplementedError

    def _name(self, claims: dict[str, Any]) -> str:
        """Apple sends the person's name only to the browser, on first consent (see the /return route)."""
        return ""

    def exchange(self, code: str, nonce: str) -> Identity:
        if not self.configured():
            raise SsoNotConfigured(self.key)
        client_id, client_secret = self._credentials()
        tokens = _post_token(self.TOKEN_URL, {
            "code": code,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": self.redirect_uri(),
            "grant_type": "authorization_code",
        })
        claims = _verify_id_token(str(tokens.get("id_token", "")), jwks_url=self.JWKS_URL,
                                  audience=client_id, issuers=self.ISSUERS, nonce=nonce)
        return Identity(self.key, str(claims["sub"]), str(claims.get("email", "")),
                        _truthy(claims.get("email_verified")), self._name(claims))


class Google(OidcProvider):
    key, label = "google", "Google"
    AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
    TOKEN_URL = "https://oauth2.googleapis.com/token"
    JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
    ISSUERS = ("https://accounts.google.com", "accounts.google.com")

    def configured(self) -> bool:
        settings = get_settings()
        return bool(settings.google_client_id and settings.google_client_secret.get_secret_value())

    def redirect_uri(self) -> str:
        return get_settings().public_app_url.rstrip("/") + "/sso/callback/google"

    def authorization_url(self, state: str, nonce: str) -> str:
        if not self.configured():
            raise SsoNotConfigured(self.key)
        params = {
            "client_id": get_settings().google_client_id,
            "redirect_uri": self.redirect_uri(),
            "response_type": "code",
            "scope": "openid email profile",
            "state": state,
            "nonce": nonce,
            "prompt": "select_account",
        }
        return f"{self.AUTH_URL}?{urlencode(params)}"

    def _credentials(self) -> tuple[str, str]:
        settings = get_settings()
        return settings.google_client_id, settings.google_client_secret.get_secret_value()

    def _name(self, claims: dict[str, Any]) -> str:
        return str(claims.get("name", ""))


class Apple(OidcProvider):
    key, label = "apple", "Apple"
    AUTH_URL = "https://appleid.apple.com/auth/authorize"
    TOKEN_URL = "https://appleid.apple.com/auth/token"
    JWKS_URL = "https://appleid.apple.com/auth/keys"
    ISSUERS = ("https://appleid.apple.com",)

    def configured(self) -> bool:
        settings = get_settings()
        return bool(settings.apple_client_id and settings.apple_team_id and settings.apple_key_id
                    and settings.apple_private_key.get_secret_value())

    def redirect_uri(self) -> str:
        # Apple posts the result (form_post), so it comes back to the API, which redirects to the web app.
        return get_settings().api_public_url.rstrip("/") + "/api/v1/auth/sso/apple/return"

    def authorization_url(self, state: str, nonce: str) -> str:
        if not self.configured():
            raise SsoNotConfigured(self.key)
        params = {
            "client_id": get_settings().apple_client_id,
            "redirect_uri": self.redirect_uri(),
            "response_type": "code",
            "response_mode": "form_post",
            "scope": "name email",
            "state": state,
            "nonce": nonce,
        }
        return f"{self.AUTH_URL}?{urlencode(params)}"

    def _client_secret(self) -> str:
        """Apple's client secret is a short-lived JWT signed with the team's private key."""
        settings = get_settings()
        now = int(time.time())
        return jwt.encode(
            {"iss": settings.apple_team_id, "iat": now, "exp": now + 300, "aud": "https://appleid.apple.com",
             "sub": settings.apple_client_id},
            settings.apple_private_key.get_secret_value(),
            algorithm="ES256",
            headers={"kid": settings.apple_key_id},
        )

    def _credentials(self) -> tuple[str, str]:
        return get_settings().apple_client_id, self._client_secret()


class Simulated:
    key, label = "simulated", "Simulated (development)"

    def configured(self) -> bool:
        return get_settings().env != "production"

    def authorization_url(self, state: str, nonce: str) -> str:
        if not self.configured():
            raise SsoNotConfigured(self.key)
        return get_settings().public_app_url.rstrip("/") + "/sso/callback/simulated?" + urlencode({"state": state})

    def exchange(self, code: str, nonce: str) -> Identity:
        if not self.configured():
            raise SsoNotConfigured(self.key)
        parts = code.split("|")
        if len(parts) != 3 or "@" not in parts[0]:
            raise SsoFailed("simulated code must be 'email|full name|subject'")
        return Identity(self.key, parts[2], parts[0], True, parts[1])


PROVIDERS: dict[str, Any] = {p.key: p for p in (Google(), Apple(), Simulated())}


def get_provider(key: str) -> Any | None:
    return PROVIDERS.get(key)


def available() -> list[dict[str, Any]]:
    """Providers the web app may show. The simulated one is listed only outside production."""
    providers = []
    for provider in PROVIDERS.values():
        if provider.key == "simulated" and not provider.configured():
            continue
        status = "configured" if provider.configured() else "not_configured"
        providers.append({"key": provider.key, "label": provider.label, "status": status})
    return providers
