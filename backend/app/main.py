from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.controllers.exceptions import AppError
from app.views import identity_router
from app.views.calendar_routes import router as calendar_router
from app.views.course_routes import router as course_router
from app.views.estimate_routes import router as estimate_router
from app.views.milestone_routes import router as milestone_router
from app.views.profile_routes import router as profile_router

logging.basicConfig(level = logging.INFO, format = "%(levelname)s [%(name)s] %(message)s")

app = FastAPI(title="LMS Workload Deadline Planner")
app.include_router(identity_router, prefix="/api/v1")
app.include_router(profile_router, prefix="/api/v1")
app.include_router(course_router, prefix="/api/v1")
app.include_router(calendar_router, prefix="/api/v1")
app.include_router(estimate_router, prefix="/api/v1")
app.include_router(milestone_router, prefix="/api/v1")


@app.exception_handler(AppError)
async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content=exc.to_dict(), headers=exc.headers)


@app.get("/")
def root() -> dict[str, str]:
    return {"message": "LMS Workload Deadline Planner API", "health": "/api/health"}


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
