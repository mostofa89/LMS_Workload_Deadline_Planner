"""HTTP routes and presentation layer."""

__all__ = [
    "academic_router",
    "dashboard_router",
    "discussions_router",
    "extension_router",
    "identity_router",
    "reports_router",
    "workload_router",
]


def __getattr__(name: str):
    """Keep existing router imports working without loading HTTP handlers for schema-only callers."""
    if name not in __all__:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    from app.views import routes

    return getattr(routes, name)
