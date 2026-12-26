# ADR-0002: Tokens and browser sessions

Status: Accepted

**Decision.**
- Access token: HS256 JWT, 15 minutes (`LMS_ACCESS_TOKEN_MINUTES`), claims `sub`, `sid`, `typ=access`, `iss`, `aud`, `jti`. Algorithm pinned on decode. Kept **in memory** by the SPA.
- Every request also checks the server-side session row, so revocation (logout, logout everywhere, password change, 2FA reset, account disable, refresh reuse) takes effect immediately rather than at token expiry.
- Refresh token: 256-bit opaque value, stored only as HMAC-SHA256 with a server pepper, single use, rotated on every refresh, 7-day family (`LMS_REFRESH_TOKEN_DAYS`). Presenting a used token revokes the whole session family and writes `auth.refresh_reuse_detected`.
- Cookie: `lms_refresh`, HttpOnly, Secure, SameSite=Strict, Path=/api/v1/auth. CSRF: double-submit `lms_csrf` cookie + `X-CSRF-Token` header on cookie-authenticated calls; strict Origin/Referer check on all state-changing requests; CORS allowlist with credentials.
- Short-lived purpose tokens (`typ=mfa`, `typ=mfa_enroll`) can only call 2FA endpoints.

**Alternatives.** Server-side opaque sessions only (simpler revocation, but every API instance needs a session store lookup — we do one DB lookup anyway); JWT in localStorage (rejected: XSS exfiltration).

**Consequences.** One indexed primary-key lookup per request. Horizontal scaling stays stateless.
