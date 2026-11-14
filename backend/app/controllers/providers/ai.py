"""AI provider adapter (ADR-0008): provider protocol, Anthropic adapter, prompt, payload and
the rule-based fallback.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Protocol

import httpx
from pydantic import BaseModel, Field

from app.config import get_settings


class AIProvider(Protocol):
    name: str

    def complete(self, system: str, payload: dict[str, Any]) -> str: ...


class AnthropicProvider:  # pragma: no cover - needs network + key
    name = "anthropic"

    def complete(self, system: str, payload: dict[str, Any]) -> str:
        s = get_settings()
        if s.ai_api_key is None:
            raise ProviderUnavailable("no_api_key")
        try:
            r = httpx.post(
                "https://api.anthropic.com/v1/messages",
                headers={"x-api-key": s.ai_api_key.get_secret_value(), "anthropic-version": "2023-06-01"},
                json={
                    "model": s.ai_model,
                    "max_tokens": 600,
                    "system": system,
                    "messages": [{"role": "user", "content": json.dumps(payload, default=str)}],
                },
                timeout=s.ai_timeout_seconds,
            )
            r.raise_for_status()
            return str(r.json()["content"][0]["text"])
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            raise ProviderUnavailable(type(exc).__name__) from exc


_override: AIProvider | None = None  # test hook


def provider() -> AIProvider | None:
    if _override is not None:
        return _override
    return AnthropicProvider() if get_settings().ai_provider == "anthropic" else None


# AI utility boundary (ADR-0008).
#
# AI may only produce *suggestions*: workload summaries, plain-language metric
# explanations, draft study-plan tips. It cannot approve, grade, change dates,
# send messages or take any action; nothing it returns is saved automatically.
#
# Data handling: only the requesting user's own, already-authorized data, and
# only the fields listed in `FIELDS_SENT` (no names, emails or IDs). Output is
# validated against `AISuggestion`; timeouts, malformed output and provider
# outages fall back to the rule-based generator. Usage metadata (not content)
# is logged. Provider status: AnthropicProvider is **unverified** (not exercised
# in automated tests); default provider is "none" (rule-based only).
LABEL = "Suggestion. Review it before acting; it isn't a statistical finding."


FIELDS_SENT = ["week_level", "week_hours", "available_hours", "upcoming[title,course_code,due_date,effort_hours]"]


class AISuggestion(BaseModel):
    summary: str = Field(min_length=1, max_length=1200)
    tips: list[str] = Field(default_factory=list, max_length=5)


class ProviderUnavailable(Exception):
    pass


SYSTEM = (
    "You help a student plan their study week. Reply ONLY with JSON: "
    '{"summary": string (<= 3 sentences), "tips": [string, ...] (<= 5)}. '
    "Do not invent numbers. Do not claim certainty or causes."
)


def _payload(week: dict[str, Any], items: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "week_level": week["level"],
        "week_hours": week["hours"],
        "available_hours": week["available_hours"],
        "upcoming": [
            {
                "title": it["title"][:80],
                "course_code": it["course_code"],
                "due_date": it["due_at"].date().isoformat() if isinstance(it["due_at"], datetime) else it["due_at"],
                "effort_hours": it["effort_hours"],
            }
            for it in items[:10]
        ],
    }


def rule_based(week: dict[str, Any], items: list[dict[str, Any]]) -> AISuggestion:
    lvl = week["level"]
    words = {"light": "light", "moderate": "moderate", "heavy": "heavy", "overloaded": "overloaded"}[lvl]
    summary = (
        f"Your week looks {words}: about {week['hours']:.1f} hours of estimated work "
        f"against {week['available_hours']:.0f} hours you have available."
    )
    tips = []
    if items:
        biggest = max(items, key=lambda it: it["effort_hours"])
        tips.append(f"Start {biggest['title']} early; it's your largest task ({biggest['effort_hours']:g} h).")
    if lvl in ("heavy", "overloaded"):
        tips.append("Consider requesting an extension if two major deadlines fall on the same day.")
    if week.get("stacked"):
        tips.append("Two or more major assessments are due this week; spread study blocks across days.")
    return AISuggestion(summary=summary, tips=tips[:5])
