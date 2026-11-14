"""API surface: every router, in registration order (route matching follows this order).

Each router lives in app/views/routes/<name>.py; main.py mounts them under /api/v1.
"""

from __future__ import annotations

from fastapi import APIRouter

from app.views.routes import (
    admin,
    advising,
    analytics,
    assessments,
    audit,
    collaboration,
    courses,
    dashboards,
    exams,
    extensions,
    identity,
    integrations,
    ml,
    notifications,
    planner,
    search,
    support,
    users,
    web_ui,
    workload,
)

ROUTERS: list[APIRouter] = [
    identity.router,
    users.router,
    audit.router,
    admin.router,
    courses.router,
    assessments.router,
    extensions.router,
    exams.router,
    workload.router,
    planner.router,
    notifications.router,
    collaboration.router,
    analytics.router,
    integrations.router,
    advising.router,
    support.router,
    ml.router,
    dashboards.router,
    search.router,
    web_ui.router,
]
