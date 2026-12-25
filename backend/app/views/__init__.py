"""HTTP routes and presentation layer."""

from app.views.routes import identity_router
from app.views.academic_routes import academic_router

__all__ = ["identity_router", "academic_router"]
