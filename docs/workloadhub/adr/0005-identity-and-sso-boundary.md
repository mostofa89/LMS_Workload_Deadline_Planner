# ADR-0005: Identity providers behind an adapter (SSO)

Status: Accepted — **Simulated**

`identity/sso.py` defines `SsoProvider` with adapters for Google Workspace, Microsoft Entra ID and SAML 2.0. None has been exercised against a real IdP, so they report `not_configured` and the callback returns `SSO_NOT_CONFIGURED`. A `SimulatedSsoProvider` (refused in production) proves the account-linking flow: link by `(provider, subject)`, or by verified email to an existing active account; SSO logins still require our 2FA where the role demands it. To go live: implement OIDC code flow with PKCE and `state`/`nonce`, validate `iss`/`aud`/`exp` against the IdP's JWKS, restrict to institution domains, and add contract tests against the IdP sandbox.
