"""Application errors, the HTTP error envelope and the error factories shared by the controllers."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.utils import request_id_ctx
from controllers.controllers import log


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


class AppError(Exception):
    status_code = 400
    code = "BAD_REQUEST"
    message = "The request could not be processed. Check the fields and try again."

    def __init__(
        self,
        message: str | None = None,
        *,
        code: str | None = None,
        status_code: int | None = None,
        details: Any = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.message = message or self.message
        self.code = code or self.code
        self.status_code = status_code or self.status_code
        self.details = details
        self.headers = headers
        super().__init__(self.message)


class NotAuthenticated(AppError):
    status_code = 401
    code = "NOT_AUTHENTICATED"
    message = "Your session has ended. Sign in again to continue."


class PermissionDenied(AppError):
    status_code = 403
    code = "PERMISSION_DENIED"
    message = "You don't have access to this. Ask your administrator if you need it."


class NotFound(AppError):
    status_code = 404
    code = "NOT_FOUND"
    message = "We couldn't find that item. It may have been removed or you may not have access."


class Conflict(AppError):
    status_code = 409
    code = "CONFLICT"
    message = "This change conflicts with the current state. Refresh and try again."


class ValidationFailed(AppError):
    status_code = 422
    code = "VALIDATION_FAILED"
    message = "Some fields need attention. Fix the highlighted fields and try again."


class TooManyRequests(AppError):
    status_code = 429
    code = "TOO_MANY_REQUESTS"
    message = "Too many attempts. Wait a moment, then try again."


def _body(code: str, message: str, details: Any = None) -> dict[str, Any]:
    from fastapi.encoders import jsonable_encoder

    return {
        "error": {
            "code": code,
            "message": message,
            "details": jsonable_encoder(details),
            "request_id": request_id_ctx.get(),
        }
    }


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            _body(exc.code, exc.message, exc.details),
            status_code=exc.status_code,
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        fields = [
            {
                "field": ".".join(str(p) for p in e.get("loc", ()) if p != "body"),
                "message": e.get("msg", "Invalid value"),
            }
            for e in exc.errors()
        ]
        return JSONResponse(
            _body("VALIDATION_FAILED", ValidationFailed.message, {"fields": fields}),
            status_code=422,
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED", 413: "PAYLOAD_TOO_LARGE"}.get(
            exc.status_code, "HTTP_ERROR"
        )
        msg = exc.detail if isinstance(exc.detail, str) else "The request could not be processed."
        return JSONResponse(_body(code, msg), status_code=exc.status_code)

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled_error", extra={"error_type": type(exc).__name__})
        return JSONResponse(
            _body(
                "INTERNAL_ERROR",
                "Something went wrong on our side. Try again; if it continues, contact support "
                "and quote the request ID.",
            ),
            status_code=500,
        )
