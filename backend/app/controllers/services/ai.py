"""AI workload summary: provider call with rule-based fallback, opt-in checks and usage logging."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.controllers.controllers import get_setting
from app.controllers.providers.ai import (
    FIELDS_SENT,
    LABEL,
    SYSTEM,
    AISuggestion,
    ProviderUnavailable,
    _payload,
    provider,
    rule_based,
)
from app.models.models import (
    AIUsageLog,
    User,
    UserPreferences,
)
from app.utils import utcnow


def summarize_workload(db: Session, user: User, week: dict[str, Any], items: list[dict[str, Any]]) -> dict[str, Any]:
    """Plain-language summary of a student's week. Uses the AI provider only when the institution enabled it, the
    student opted in and a provider is configured; otherwise (or on any provider failure) the rule-based summary."""
    prefs = db.get(UserPreferences, user.id)
    prov = provider()
    reason = None
    if not get_setting(db, user.institution_id, "ai.enabled"):
        reason = "disabled_by_institution"
    elif not (prefs and prefs.ai_opt_in):
        reason = "user_not_opted_in"
    elif prov is None:
        reason = "no_provider"
    result: AISuggestion | None = None
    if reason is None and prov is not None:
        try:
            raw = prov.complete(SYSTEM, _payload(week, items))
            result = AISuggestion.model_validate_json(raw)
        except ProviderUnavailable:
            reason = "provider_unavailable"
        except (ValidationError, ValueError):
            reason = "malformed_output"
        except TimeoutError:
            reason = "timeout"
    used_fallback = result is None
    if result is None:
        result = rule_based(week, items)
    db.add(
        AIUsageLog(
            user_id=user.id,
            feature="workload_summary",
            provider="rule_based" if used_fallback else (prov.name if prov else "none"),
            used_fallback=used_fallback,
            fallback_reason=reason,
            fields_sent=""
            if reason in ("disabled_by_institution", "user_not_opted_in", "no_provider")
            else ",".join(FIELDS_SENT),
            at=utcnow(),
        )
    )
    db.flush()
    return {
        "source": "rule_based" if used_fallback else "ai",
        "label": LABEL,
        "summary": result.summary,
        "tips": result.tips,
        "fallback_reason": reason,
    }
