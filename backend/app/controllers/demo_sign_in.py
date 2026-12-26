"""Sign in as a sample person without a password, for showing the app (feature 1). Off unless `demo_mode` is set."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.controllers.audit import record
from app.controllers.controls import ClientInfo, TokenPair, create_session
from app.controllers.exceptions import NotFound
from app.controllers.roles import SYSTEM_ROLES
from app.models import Institution, User

SAMPLE_DOMAIN = "campus1.example.com"  # the institution of the people that scripts/seed_demo.py adds


def demo_roles() -> list[str]:
    """The roles that can be tried out. Empty when demo mode is off."""
    settings = get_settings()
    return list(SYSTEM_ROLES) if settings.demo_mode and settings.env in ("development", "test") else []


def demo_sign_in(db: Session, role: str, client: ClientInfo) -> TokenPair:
    if role not in demo_roles():
        raise NotFound()
    user = db.scalar(
        select(User)
        .join(Institution, Institution.id == User.institution_id)
        .where(Institution.domain == SAMPLE_DOMAIN, User.email == f"{role}1@example.com", User.status == "active")
    )
    if user is None:
        raise NotFound("The sample data isn't loaded. Run backend/scripts/seed_demo.py first.")
    pair = create_session(db, user, method="demo", mfa_verified=True, ip=client.ip, ua=client.user_agent)
    record(
        db,
        "auth.demo_sign_in",
        category="security",
        actor_id=user.id,
        institution_id=user.institution_id,
        ip=client.ip,
        summary=f"Demo sign-in as {role}",
    )
    db.commit()
    return pair
