"""OAuth/OpenID handshake for sign-in and calendar connections: signed state, nonce and browser binding."""

from __future__ import annotations

import uuid
from datetime import timedelta

from app.controllers.constants import (
    OAUTH_STATE_MINUTES,
)
from app.security import (
    constant_time_equals,
    create_jwt,
    decode_jwt,
    new_token,
    token_digest,
)
from app.utils import (
    AppError,
)

_NO_USER = uuid.UUID(int=0)  # JWT subject for tokens issued before anyone is signed in


def oauth_state(use: str, provider: str, user_id: uuid.UUID | None = None) -> tuple[str, str, str]:
    """Start of an OAuth redirect. Returns (state, nonce, binder).

    `state` is a signed, short-lived token that travels through the provider and back. `binder` is a
    random value the caller stores in an HttpOnly cookie; only its digest is inside `state`, so a state
    value is useless in any browser other than the one that started the flow (login-CSRF protection)."""

    nonce, binder = new_token(16), new_token(24)
    state = create_jwt(
        user_id or _NO_USER,
        "oauth_state",
        timedelta(minutes=OAUTH_STATE_MINUTES),
        {"use": use, "prv": provider, "nonce": nonce, "bh": token_digest("oauth:" + binder)},
    )
    return state, nonce, binder


def check_oauth_state(
    state: str | None, binder: str | None, use: str, provider: str, user_id: uuid.UUID | None = None
) -> str:
    """Validates a returned `state` against the browser's binder cookie. Returns the nonce."""

    claims = decode_jwt(state or "", "oauth_state")
    if (
        claims is None
        or not binder
        or claims.get("use") != use
        or claims.get("prv") != provider
        or claims.get("sub") != str(user_id or _NO_USER)
        or not constant_time_equals(str(claims.get("bh")), token_digest("oauth:" + binder))
    ):
        raise AppError(
            "That sign-in attempt expired or didn't start in this browser. Start again.",
            code="OAUTH_STATE_INVALID",
            status_code=400,
        )
    return str(claims["nonce"])
