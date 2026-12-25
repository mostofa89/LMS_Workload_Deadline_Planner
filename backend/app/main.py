from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.controllers.exceptions import AppError
from app.views import academic_router, identity_router

logging.basicConfig(level = logging.INFO, format = "%(levelname)s [%(name)s] %(message)s")

app = FastAPI(title="LMS Workload Deadline Planner")
app.include_router(identity_router, prefix="/api/v1")
app.include_router(academic_router, prefix="/api/v1")

from app.views.extension_routes import extension_router
app.include_router(extension_router)

from app.views.dashboard_routes import dashboard_router
app.include_router(dashboard_router)

from app.views.discussions_routes import discussions_router
app.include_router(discussions_router)

from app.views.reports_routes import reports_router
app.include_router(reports_router)

@app.exception_handler(AppError)
async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content=exc.to_dict(), headers=exc.headers)


@app.get("/")
def root() -> dict[str, str]:
    return {"message": "LMS Workload Deadline Planner API", "health": "/api/health"}


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
