from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute

from app.controllers.exceptions import ValidationFailed


class AcademicRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request: Request):
            try:
                return await handler(request)
            except RequestValidationError as exc:
                fields = [
                    {"field": ".".join(str(part) for part in e["loc"] if part != "body"), "message": e["msg"]}
                    for e in exc.errors()
                ]
                raise ValidationFailed(
                    "Some fields need attention. Fix the highlighted fields and try again.",
                    status_code=422,
                    details={"fields": fields},
                ) from exc

        return handle
