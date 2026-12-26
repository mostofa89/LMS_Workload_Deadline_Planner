"""HTTP routes and presentation layer."""

from app.views.assessment_routes import academic_router
from app.views.dashboard_routes import dashboard_router
from app.views.discussions_routes import discussions_router
from app.views.extension_routes import extension_router
from app.views.reports_routes import reports_router
from app.views.routes import identity_router, workload_router

__all__ = ["academic_router", "dashboard_router", "discussions_router", "extension_router", "identity_router",
           "reports_router", "workload_router"]
