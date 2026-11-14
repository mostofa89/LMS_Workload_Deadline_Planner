"""Routes under /admin: institution settings, integrations, jobs and registration keys."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.config import get_settings
from app.controllers import (
    actions,
    constants,
    queries,
)
from app.controllers.domains import (
    audit_config,
)
from app.controllers.permissions import (
    Principal,
)
from app.controllers.providers import sso
from app.database import get_db
from app.security import require
from app.views.schemas import (
    IntegrationStatus,
    JobRunOut,
    SettingIn,
    SettingOut,
)

# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
# Controllers + views: configuration, job status, integration health.
router = APIRouter(prefix="/admin", tags=["admin"])


# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
@router.get("/integrations", response_model=list[IntegrationStatus])
def integrations(_: Principal = Depends(require("integration.manage"))) -> list[IntegrationStatus]:
    s = get_settings()
    sso_live = [x["label"] for x in sso.available() if x["status"] == "configured"]
    return [
        IntegrationStatus(
            key="email",
            label="Email",
            status="simulated" if s.email_provider == "simulated" else "unverified",
            note="Simulated: nothing is sent."
            if s.email_provider == "simulated"
            else "SMTP adapter configured; not verified by automated tests.",
        ),
        IntegrationStatus(key="sms", label="Text messages", status="simulated", note="Simulated: nothing is sent."),
        IntegrationStatus(key="push", label="Push", status="not_configured", note="Channel modeled; no provider."),
        IntegrationStatus(
            key="calendar",
            label="Calendar sync",
            status="unverified" if sso.google_configured() else "simulated",
            note="Google Calendar is live (credentials set; not verified by automated tests). Microsoft is simulated."
            if sso.google_configured()
            else "Google/Microsoft adapters simulated until Google credentials are set. ICS export is real.",
        ),
        IntegrationStatus(
            key="sso",
            label="Single sign-on",
            status="unverified" if sso_live else "not_configured",
            note=("Configured: " + ", ".join(sso_live) + " (not verified by automated tests).")
            if sso_live
            else "Google and Apple sign-in need credentials. Microsoft Entra and SAML are boundaries only.",
        ),
        IntegrationStatus(
            key="sis",
            label="Student information system",
            status="not_configured",
            note="CSV import is real; SIS sync is a documented boundary.",
        ),
        IntegrationStatus(
            key="ai",
            label="AI suggestions",
            status="disabled" if s.ai_provider == "none" else "unverified",
            note="Rule-based fallback always available.",
        ),
    ]


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
@router.get("/settings", response_model=list[SettingOut])
def list_settings(p: Principal = Depends(require("config.manage")), db: Session = Depends(get_db)) -> list[SettingOut]:
    return [SettingOut(**s) for s in audit_config.all_settings(db, p.institution_id)]


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
@router.put("/settings/{key}", response_model=SettingOut)
def put_setting(
    key: str, body: SettingIn, p: Principal = Depends(require("config.manage")), db: Session = Depends(get_db)
) -> SettingOut:
    new = actions.change_setting(db, p, key, body.value)
    db.commit()
    d = constants.REGISTRY[key]
    return SettingOut(key=key, value=new, default=d.default, description=d.description, overridden=True)


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
@router.delete("/settings/{key}", response_model=SettingOut)
def reset_setting(
    key: str, p: Principal = Depends(require("config.manage")), db: Session = Depends(get_db)
) -> SettingOut:
    """Removes the institution's value so the built-in default applies again (audited)."""
    out = SettingOut(**audit_config.reset_setting(db, p, key))
    db.commit()
    return out


# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
@router.get("/jobs", response_model=list[JobRunOut])
def job_runs(_: Principal = Depends(require("config.manage")), db: Session = Depends(get_db)) -> list[JobRunOut]:
    return [JobRunOut.model_validate(r, from_attributes=True) for r in queries.recent_job_runs(db)]
