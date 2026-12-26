"""The FastAPI application: start-up, CORS, routers and the handler for application errors."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.controllers.exceptions import AppError
from app.views import (
    academic_router,
    dashboard_router,
    discussions_router,
    extension_router,
    identity_router,
    reports_router,
    workload_router,
)
from app.views.administration_routes import router as administration_router
from app.views.advising_routes import router as advising_router
from app.views.analytics_routes import router as analytics_router
from app.views.assignment_routes import router as assignment_router
from app.views.balancing_routes import router as balancing_router
from app.views.calendar_routes import router as calendar_router
from app.views.calendar_sync_routes import router as calendar_sync_router
from app.views.clash_routes import router as clash_router
from app.views.community_routes import router as community_router
from app.views.course_routes import router as course_router
from app.views.escalation_routes import router as escalation_router
from app.views.estimate_routes import router as estimate_router
from app.views.exam_routes import router as exam_router
from app.views.extension_request_routes import router as extension_request_router
from app.views.kanban_routes import router as kanban_router
from app.views.message_routes import router as message_router
from app.views.milestone_routes import router as milestone_router
from app.views.parent_summary_routes import router as parent_summary_router
from app.views.planner_routes import router as planner_router
from app.views.prediction_routes import router as prediction_router
from app.views.profile_routes import router as profile_router
from app.views.project_group_routes import router as project_group_router
from app.views.reminder_routes import router as reminder_router
from app.views.report_export_routes import router as report_export_router
from app.views.risk_routes import router as risk_router
from app.views.role_permission_routes import router as role_permission_router
from app.views.settings_routes import router as settings_router
from app.views.signup_code_routes import router as signup_code_router
from app.views.student_workload_routes import router as student_workload_router
from app.views.submission_routes import router as submission_router
from app.views.ticket_routes import router as ticket_router
from app.views.time_tracking_routes import router as time_tracking_router

logging.basicConfig(level=logging.INFO, format="%(levelname)s [%(name)s] %(message)s")
log = logging.getLogger("app.startup")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Seed the built-in system roles and their capabilities once at start-up.

    Without this the roles table stays empty until each role happens to be created on demand, so
    GET /admin/roles would list almost nothing. Skipped with a warning when the database is not
    ready yet (e.g. before `alembic upgrade head`, or in unit tests that use their own tables).
    """
    from app.controllers.controls import ensure_system_roles
    from app.database import SessionLocal

    try:
        with SessionLocal() as db:
            ensure_system_roles(db)
            db.commit()
        log.info("system roles ensured")
    except Exception as exc:  # pragma: no cover - startup guard
        log.warning("Skipped system-role seeding (database not ready): %s", type(exc).__name__)
    yield


app = FastAPI(title="LMS Workload Deadline Planner", lifespan=lifespan)

# The Next.js web app calls this API from another origin (localhost:3000 -> localhost:8080) with
# cookies for /refresh and /logout, so credentialed CORS is required.
settings = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.public_app_url],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(identity_router, prefix="/api/v1")
app.include_router(workload_router, prefix="/api/v1")
app.include_router(academic_router, prefix="/api/v1")
app.include_router(extension_router, prefix="/api/v1")
app.include_router(dashboard_router, prefix="/api/v1")
app.include_router(discussions_router, prefix="/api/v1")
app.include_router(reports_router, prefix="/api/v1")
app.include_router(profile_router, prefix="/api/v1")
app.include_router(course_router, prefix="/api/v1")
app.include_router(calendar_router, prefix="/api/v1")
app.include_router(estimate_router, prefix="/api/v1")
app.include_router(milestone_router, prefix="/api/v1")
app.include_router(reminder_router, prefix="/api/v1")
app.include_router(settings_router, prefix="/api/v1")
app.include_router(assignment_router, prefix="/api/v1")
app.include_router(extension_request_router, prefix="/api/v1")
app.include_router(submission_router, prefix="/api/v1")
app.include_router(student_workload_router, prefix="/api/v1")
app.include_router(clash_router, prefix="/api/v1")
app.include_router(planner_router, prefix="/api/v1")
app.include_router(balancing_router, prefix="/api/v1")
app.include_router(time_tracking_router, prefix="/api/v1")
app.include_router(community_router, prefix="/api/v1")
app.include_router(message_router, prefix="/api/v1")
app.include_router(kanban_router, prefix="/api/v1")
app.include_router(project_group_router, prefix="/api/v1")
app.include_router(escalation_router, prefix="/api/v1")
app.include_router(analytics_router, prefix="/api/v1")
app.include_router(risk_router, prefix="/api/v1")
app.include_router(report_export_router, prefix="/api/v1")
app.include_router(calendar_sync_router, prefix="/api/v1")
app.include_router(parent_summary_router, prefix="/api/v1")
app.include_router(exam_router, prefix="/api/v1")
app.include_router(administration_router, prefix="/api/v1")
app.include_router(ticket_router, prefix="/api/v1")
app.include_router(advising_router, prefix="/api/v1")
app.include_router(role_permission_router, prefix="/api/v1")
app.include_router(signup_code_router, prefix="/api/v1")
app.include_router(prediction_router, prefix="/api/v1")


@app.exception_handler(AppError)
async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content=jsonable_encoder(exc.to_dict()), headers=exc.headers)


@app.get("/")
def root() -> dict[str, str]:
    return {"message": "LMS Workload Deadline Planner API", "health": "/api/health"}


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
