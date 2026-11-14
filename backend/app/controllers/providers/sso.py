"""Sign-in provider adapters (ADR-0005): Google and Apple OpenID Connect, Entra/SAML boundaries
and the simulated test provider.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import urlencode

import httpx

from app.config import get_settings
from app.utils import utcnow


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
