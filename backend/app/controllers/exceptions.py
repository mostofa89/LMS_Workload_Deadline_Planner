"""Application errors. Each carries a stable `code` the frontend can switch on and an HTTP status."""

from __future__ import annotations

from typing import Any


class AppError(Exception):
    """Subclasses only set the defaults. Every value can be given for one error."""

    default_message = "An unexpected error occurred."
    default_code = "INTERNAL_ERROR"
    default_status = 500

    def __init__(
        self,
        message: str | None = None,
        code: str | None = None,
        status_code: int | None = None,
        details: Any = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.message = self.default_message if message is None else message
        self.code = self.default_code if code is None else code
        self.status_code = self.default_status if status_code is None else status_code
        self.details = details
        self.headers = headers
        super().__init__(self.message)

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {"error": self.message, "code": self.code}
        if self.details is not None:
            data["details"] = self.details
        return data


class ValidationFailed(AppError):
    default_message = "Validation failed."
    default_code = "VALIDATION_FAILED"
    default_status = 400


class NotAuthenticated(AppError):
    default_message = "Sign in to continue."
    default_code = "NOT_AUTHENTICATED"
    default_status = 401


class PermissionDenied(AppError):
    default_message = "You do not have permission to perform this action."
    default_code = "PERMISSION_DENIED"
    default_status = 403


class NotFound(AppError):
    default_message = "Not found."
    default_code = "NOT_FOUND"
    default_status = 404


class Conflict(AppError):
    default_message = "Conflict."
    default_code = "CONFLICT"
    default_status = 409


class TooManyRequests(AppError):
    default_message = "Too many requests."
    default_code = "TOO_MANY_REQUESTS"
    default_status = 429


# ===================================================================================================
# Shared error factories (same wording everywhere, so responses never reveal which part was wrong) ||
# ===================================================================================================

def invalid_credentials() -> AppError:
    return AppError(
        "Email or password is incorrect. Check your details and try again.",
        code="INVALID_CREDENTIALS",
        status_code=401,
    )


def session_ended() -> NotAuthenticated:
    return NotAuthenticated("Your session has ended. Sign in again.", code="SESSION_EXPIRED")


def user_not_found() -> NotFound:
    return NotFound("We couldn't find that user.")


def term_not_found() -> NotFound:
    return NotFound("No active or upcoming term is available.", code="TERM_NOT_FOUND")


def invalid_code() -> AppError:
    return AppError(
        "That code isn't valid. Check you typed it correctly and that it hasn't expired or been used.",
        code="INVALID_CODE",
        status_code=400,
    )


def signup_rejected() -> AppError:
    return AppError(
        "The registration code is invalid, expired, or has reached its usage limit.",
        code="SIGNUP_REJECTED",
        status_code=400,
    )
