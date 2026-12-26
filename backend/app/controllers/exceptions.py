"""Application errors. Each carries a stable `code` the frontend can switch on and an HTTP status."""

from __future__ import annotations

from typing import Any


class AppError(Exception):
    def __init__(
        self,
        message: str = "An unexpected error occurred.",
        code: str = "INTERNAL_ERROR",
        status_code: int = 500,
        details: Any = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.details = details
        self.headers = headers

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {"error": self.message, "code": self.code}
        if self.details is not None:
            data["details"] = self.details
        return data


class ValidationFailed(AppError):
    def __init__(self, message: str = "Validation failed.", code: str = "VALIDATION_FAILED", **kw: Any) -> None:
        super().__init__(message, code, kw.pop("status_code", 400), **kw)


class NotAuthenticated(AppError):
    def __init__(self, message: str = "Sign in to continue.", code: str = "NOT_AUTHENTICATED", **kw: Any) -> None:
        super().__init__(message, code, kw.pop("status_code", 401), **kw)


class PermissionDenied(AppError):
    def __init__(
        self,
        message: str = "You do not have permission to perform this action.",
        code: str = "PERMISSION_DENIED",
        **kw: Any,
    ) -> None:
        super().__init__(message, code, kw.pop("status_code", 403), **kw)


class NotFound(AppError):
    def __init__(self, message: str = "Not found.", code: str = "NOT_FOUND", **kw: Any) -> None:
        super().__init__(message, code, kw.pop("status_code", 404), **kw)


class Conflict(AppError):
    def __init__(self, message: str = "Conflict.", code: str = "CONFLICT", **kw: Any) -> None:
        super().__init__(message, code, kw.pop("status_code", 409), **kw)


class TooManyRequests(AppError):
    def __init__(self, message: str = "Too many requests.", code: str = "TOO_MANY_REQUESTS", **kw: Any) -> None:
        super().__init__(message, code, kw.pop("status_code", 429), **kw)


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
