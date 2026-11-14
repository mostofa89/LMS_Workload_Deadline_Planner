"""Chatbot provider adapter: Ollama chat integration, rule-based fallback, and engine status."""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from typing import Any, Protocol

import httpx

from app.config import get_settings

log = logging.getLogger("app.providers.chatbot")

_THINK = re.compile(r"<think>.*?</think>", re.S)


class EngineUnavailable(Exception):
    pass


class ChatbotProvider(Protocol):
    name: str

    def chat(self, system: str, history: list[dict[str, str]]) -> str: ...


class OllamaChatbotProvider:
    name = "ollama"

    def chat(self, system: str, history: list[dict[str, str]]) -> str:
        s = get_settings()
        try:
            r = httpx.post(
                f"{s.chat_ollama_url.rstrip('/')}/api/chat",
                json={
                    "model": s.chat_model,
                    "messages": [{"role": "system", "content": system}, *history],
                    "stream": False,
                    "options": {"temperature": 0.2, "num_ctx": 8192},
                },
                timeout=s.chat_timeout_seconds,
            )
            r.raise_for_status()
            text = str(r.json()["message"]["content"])
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            raise EngineUnavailable(type(exc).__name__) from exc
        text = _THINK.sub("", text).strip()
        if not text:
            raise EngineUnavailable("empty_answer")
        return text


# Test hook: replace the chat provider call (signature: system, history -> answer).
engine_override: Callable[[str, list[dict[str, str]]], str] | None = None


def ollama_chat(system: str, history: list[dict[str, str]]) -> str:
    """Send a chat completion request to the active chatbot provider or test hook."""
    if engine_override is not None:
        return engine_override(system, history)
    return OllamaChatbotProvider().chat(system, history)


def engine_status() -> dict[str, Any]:
    """Whether the local open-source model can answer right now (cheap check, short timeout)."""
    s = get_settings()
    if engine_override is not None:
        return {"engine": "test", "model": "test", "available": True}
    if s.chat_provider != "ollama":
        return {"engine": "rules", "model": None, "available": False, "reason": "disabled"}
    try:  # pragma: no cover - depends on a local Ollama
        r = httpx.get(f"{s.chat_ollama_url.rstrip('/')}/api/tags", timeout=1.5)
        r.raise_for_status()
        models = r.json().get("models", [])
        names = {m.get("name") for m in models} | {m.get("model") for m in models}
        ok = s.chat_model in names or f"{s.chat_model}:latest" in names
        reason = None if ok else "model_not_pulled"
        return {"engine": "ollama", "model": s.chat_model, "available": ok, "reason": reason}
    except (httpx.HTTPError, ValueError):
        return {"engine": "ollama", "model": s.chat_model, "available": False, "reason": "ollama_not_running"}
