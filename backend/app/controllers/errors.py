"""Error factories shared by the auth and signup controllers.

Split out of app/controllers/controllers.py so the controllers keep only the main business logic.
"""

from __future__ import annotations

from app.utils import AppError


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
def invalid_credentials() -> AppError:
    return AppError(
        "Email or password is incorrect. Check them and try again.", code="INVALID_CREDENTIALS", status_code=401
    )


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
def invalid_code() -> AppError:
    return AppError(
        "That code didn't work. Check it and try again, or use a recovery code.",
        code="INVALID_MFA_CODE",
        status_code=401,
    )


def _verify_code_rejected() -> AppError:
    return AppError(
        "That code is wrong or has expired. Check the latest email or request a new code.",
        code="VERIFY_CODE_INVALID",
        status_code=400,
    )


def _signup_rejected() -> AppError:
    return AppError(
        "That code isn't valid. Check it with the person who gave it to you.",
        code="SIGNUP_CODE_INVALID",
        status_code=400,
    )
