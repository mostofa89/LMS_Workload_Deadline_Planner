"""Per-role model chat: ask questions about your role's ML prediction model.

Each role dashboard shows one prediction model (deadline-miss risk for students, grading-time
estimates for instructors and TAs, and so on). This module lets the signed-in user chat with it.

How an answer is produced
-------------------------
1. The user's own, already-authorized prediction payload is loaded with the same access check as
   ``GET /app/ml/{role}`` (``controllers.ui_ml_predictions``), so the chat can never see more than
   the dashboard card does.
2. If an open-source model is being served locally by Ollama (``settings.chat_provider ==
   "ollama"``), the payload is given to it as context together with the conversation. Nothing
   leaves the machine running the backend.
3. If Ollama isn't running, the model isn't pulled, or it times out, a rule-based answer is built
   from the same payload instead. The response says which one answered.

The assistant only explains and suggests. It has no tools: it can't change grades, deadlines or
any data, and nothing it says is saved.
"""

from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import Callable
from datetime import datetime
from typing import Any

import httpx
from sqlalchemy.orm import Session

from app.config import get_settings
from app.controllers import controllers
from app.controllers.permissions import Principal

log = logging.getLogger("app.model_chat")

MAX_ANSWER_CHARS = 2400
MAX_LIST_ITEMS = 15  # rows of each prediction list given to the model as context
HISTORY_TURNS = 10  # earlier messages kept in the conversation sent to the model

# Fields that carry no meaning for the reader (internal ids, file handles, etc.).
_DROP_FIELDS = {
    "assignmentId",
    "submissionId",
    "studentId",
    "examId",
    "ticketId",
    "fileId",
    "id",
    "canGrade",
    "disclaimer",
    "waiverReason",
    "note",
    "feedback",
    "marks",
    "adjustedMarks",
    "gradedAt",
}


# ---------------------------------------------------------------- rule-based answers, per role


def _pct(x: Any) -> str:
    return f"{round(float(x or 0) * 100)}%"


def _day(iso: Any) -> str:
    try:
        return datetime.fromisoformat(str(iso)).strftime("%a %d %b")
    except ValueError:
        return str(iso)


def _stress(p: dict[str, Any]) -> str:
    d = p.get("drivers") or {}
    return (
        f"Stress index {p.get('stressIndex')}/100 ({p.get('band')}). "
        f"Drivers: {d.get('weeklyLoad')} h of planned work, {d.get('deadlines')} deadline(s), "
        f"{d.get('upcomingExams')} upcoming exam(s), {d.get('overdue')} overdue."
    )


class Spec:
    """How to read one role's prediction payload for rule-based answers and suggested questions."""

    def __init__(
        self,
        items: str | None,
        sort: Callable[[dict[str, Any]], Any],
        line: Callable[[dict[str, Any]], str],
        noun: str,
        questions: list[str],
        note: Callable[[dict[str, Any]], str] | None = None,
    ) -> None:
        self.items, self.sort, self.line = items, sort, line
        self.noun, self.questions, self.note = noun, questions, note


SPECS: dict[str, Spec] = {
    "student": Spec(
        "assignmentsAtRisk",
        lambda r: -float(r.get("missRisk") or 0),
        lambda r: f"{r['title']} ({r['courseCode']}): {_pct(r.get('missRisk'))} miss risk, due {_day(r.get('dueAt'))}",
        "assignments",
        ["Which assignment should I start first?", "Why is my miss risk high?", "How many hours a day should I study?"],
        lambda p: f"Suggested study time: about {p.get('recommendedDailyHours')} h a day.",
    ),
    "instructor": Spec(
        "gradingQueue",
        lambda r: (0 if r.get("late") else 1, str(r.get("submittedAt") or "")),  # late work first, then oldest
        lambda r: (
            f"{r['assignmentTitle']} by {r.get('studentName', 'a student')} ({r['courseCode']}): "
            f"about {r.get('predictedMinutes')} min{', submitted late' if r.get('late') else ''}"
        ),
        "submissions",
        [
            "How long will my grading queue take?",
            "Which submissions should I mark first?",
            "How is grading time estimated?",
        ],
        lambda p: f"Total estimated marking time: about {p.get('totalGradingHours')} h.",
    ),
    "coordinator": Spec(
        "clashForecast",
        lambda r: -float(r.get("clashProbability") or 0),
        lambda r: (
            f"{_day(r.get('date'))}: {_pct(r.get('clashProbability'))} clash chance, {r.get('deadlines')} deadline(s)"
        ),
        "days",
        [
            "Which days are most likely to have clashes?",
            "Are there any high-risk days?",
            "How does the clash forecast work?",
        ],
    ),
    "department_head": Spec(
        "courseForecasts",
        lambda r: float(r.get("predictedAverage") or 0),
        lambda r: (
            f"{r['courseCode']} {r.get('courseName', '')}: forecast average {r.get('predictedAverage')}% "
            f"(now {r.get('currentAverage')}%), completion {r.get('predictedCompletion')}%"
        ),
        "courses",
        ["Which course is forecast to do worst?", "Compare the course forecasts", "What drives the forecast?"],
    ),
    "advisor": Spec(
        "interventionList",
        lambda r: -float(r.get("priorityScore") or 0),
        lambda r: (
            f"{r.get('name', 'An advisee')}: {_pct(r.get('successProbability'))} success chance, {r.get('riskLevel')}"
            + (f" ({'; '.join(r.get('reasons') or [])})" if r.get("reasons") else "")
        ),
        "advisees",
        ["Who should I contact first?", "Why is this advisee flagged?", "How is the success probability worked out?"],
        lambda p: f"Average success probability across the list: {_pct(p.get('avgSuccessProbability'))}.",
    ),
    "parent": Spec(
        None,
        lambda r: 0.0,
        lambda r: "",
        "drivers",
        ["Is this a stressful week?", "What is driving the stress index?", "How can I help this week?"],
        lambda p: _stress(p),
    ),
    "registrar": Spec(
        "slotRisks",
        lambda r: -float(r.get("conflictRisk") or 0),
        lambda r: (
            f"{r['courseCode']} exam on {_day(r.get('date'))} at {r.get('startTime')}: "
            f"{_pct(r.get('conflictRisk'))} conflict risk"
        ),
        "exam slots",
        ["Which exam slot is most at risk?", "Are any exams likely to clash?", "How is conflict risk calculated?"],
    ),
    "admin": Spec(
        "ticketForecast",
        lambda r: -float(r.get("predictedTickets") or 0),
        lambda r: f"{_day(r.get('date'))}: about {r.get('predictedTickets')} ticket(s)",
        "days",
        ["How many support tickets should we expect?", "Which day will be busiest?", "Is the ticket volume unusual?"],
        lambda p: f"About {p.get('weeklyTotal')} tickets expected this week"
        + (" — unusually high." if p.get("anomaly") else ", within the normal range."),
    ),
    "support": Spec(
        "triage",
        lambda r: -float(r.get("predictedResolutionHours") or 0),
        lambda r: (
            f"{r.get('subject')}: about {r.get('predictedResolutionHours')} h to resolve, "
            f"{_pct(r.get('escalationProbability'))} escalation chance, suggested priority {r.get('suggestedPriority')}"
        ),
        "tickets",
        ["Which ticket will take longest?", "Which tickets might escalate?", "How are resolution times estimated?"],
    ),
}
SPECS["teaching_assistant"] = SPECS["instructor"]

_EXPLAIN = re.compile(
    r"\b(why|how|explain|work|works|model|method|accura\w*|trust|calculat\w*|estimat\w*|drive\w*|based)\b", re.I
)
_TOP = re.compile(
    r"\b(first|priorit\w*|top|most|highest|lowest|worst|longest|busiest|urgent|focus|start|riskiest|contact)\b", re.I
)
_AMOUNT = re.compile(r"\bhow (long|many|much|busy|bad|stressful)\b|\b(total|expect\w*)\b", re.I)
_LIST = re.compile(r"\b(list|all|show|which|compare|every|any)\b", re.I)


def _rows(role: str, preds: dict[str, Any]) -> list[dict[str, Any]]:
    spec = SPECS[role]
    rows = preds.get(spec.items) if spec.items else None
    return sorted((r for r in rows or [] if isinstance(r, dict)), key=spec.sort) if rows else []


def rule_answer(role: str, data: dict[str, Any], question: str) -> str:
    """A plain-language answer built only from the prediction payload (no AI)."""
    spec, preds, model = SPECS[role], data["predictions"], data["model"]
    rows = _rows(role, preds)
    summary = str(preds.get("summary") or "").strip()
    note = spec.note(preds) if spec.note else ""

    name = re.sub(r" \(rule fallback\)$", "", str(model.get("name") or "prediction"))

    if _AMOUNT.search(question):
        lines = [x for x in [summary, note] if x]
        if rows:
            lines.append(f"Biggest item: {spec.line(rows[0])}.")
        return " ".join(lines) or f"The {name} model has no forecast for you right now."

    if _EXPLAIN.search(question) and not _TOP.search(question):
        method = (
            f"a trained {model.get('algorithm')} model (version {model.get('version')})"
            if model.get("method") == "ml"
            else "transparent rules, because no validated trained model is active yet"
        )
        feats = ", ".join(str(f).replace("_", " ") for f in (model.get("features") or [])[:8])
        parts = [f"These numbers come from the {name} model, which currently uses {method}."]
        if feats:
            parts.append(f"It looks at: {feats}.")
        if summary:
            parts.append(f"Right now: {summary}")
        if note:
            parts.append(note)
        parts.append("It's advisory only and never decides grades, deadlines or eligibility.")
        return " ".join(parts)

    if not rows:
        empty = "There's nothing in this model's forecast for you right now."
        return " ".join(x for x in [summary, note] if x) or empty

    if _TOP.search(question):
        lines = [f"Top of the list: {spec.line(rows[0])}."]
        if len(rows) > 1:
            lines.append("Next: " + "; ".join(spec.line(r) for r in rows[1:3]) + ".")
        if note:
            lines.append(note)
        return " ".join(lines)

    shown = rows[:5] if _LIST.search(question) else rows[:3]
    out = [summary] if summary else []
    lead = "Here they are:" if len(shown) == len(rows) else f"The top {len(shown)}:"
    out.append(f"{len(rows)} {spec.noun} in this forecast. {lead}")
    out += [f"• {spec.line(r)}" for r in shown]
    if note:
        out.append(note)
    out.append("Ask which to do first, or how the model works, for more.")
    return "\n".join(out)


# ---------------------------------------------------------------- open-source model via Ollama


def _clean(value: Any) -> Any:
    """Payload for the model: no internal ids, no empty fields, lists trimmed."""
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items() if k not in _DROP_FIELDS and v not in (None, "", [], {})}
    if isinstance(value, list):
        return [_clean(v) for v in value[:MAX_LIST_ITEMS]]
    return value


def _system_prompt(role: str, data: dict[str, Any]) -> str:
    model = data["model"]
    name = re.sub(r" \(rule fallback\)$", "", str(model.get("name") or "prediction"))
    preds = dict(data["predictions"])
    spec = SPECS[role]
    if spec.items and isinstance(preds.get(spec.items), list):
        # Rank the main list so "what first / what next" questions have an explicit order to follow.
        preds[spec.items] = [{"rank": i + 1, **r} for i, r in enumerate(_rows(role, preds))]
    payload = {
        "model": {k: model.get(k) for k in ("name", "algorithm", "method", "version", "features", "metrics")},
        "predictions": _clean(preds),
        "total_rows": {k: len(v) for k, v in preds.items() if isinstance(v, list)},
    }
    # Small local models follow rules best when they come after the data, as a short numbered list.
    return (
        f"You are the assistant for the '{name}' prediction model in WorkloadHub, a university workload "
        f"planner. The user's role is {role.replace('_', ' ')}. Here is their data:\n\n"
        f"DATA:\n{json.dumps(payload, default=str)}\n\n"
        "RULES (follow all of them):\n"
        "1. Answer only from DATA. If the answer isn't in DATA, say you don't have that information. "
        "Never invent numbers, names, dates or causes.\n"
        f"2. Only talk about this {name} forecast. For anything else (general knowledge, other topics) reply "
        f'exactly: "I can only answer questions about your {name} forecast."\n'
        '3. Speak to the user as "you" ("You should contact..."), never "I should".\n'
        "4. Values named probability, risk or share are 0-1 fractions: write them as percents (0.05 is 5%).\n"
        "5. 'rank' 1 is the top priority, then 2, then 3. For \"what next\", give the next rank.\n"
        "6. You can't change anything (deadlines, grades, tickets, plans). If asked, say so and suggest the "
        "user makes a request in WorkloadHub (for example an extension request). Never say they can change "
        "deadlines or grades themselves.\n"
        "7. The forecast is advisory and never decides grades, deadlines, discipline or eligibility. If "
        "method is 'rule_fallback', the numbers come from simple rules, not a trained model.\n"
        "8. Keep it short: at most 5 sentences or a short list, plain and friendly."
    )


_THINK = re.compile(r"<think>.*?</think>", re.S)


class EngineUnavailable(Exception):
    pass


def _ollama_chat(system: str, history: list[dict[str, str]]) -> str:  # pragma: no cover - needs a running Ollama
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


# Test hook: replace the Ollama call (signature: system, history -> answer).
engine_override: Callable[[str, list[dict[str, str]]], str] | None = None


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


# ---------------------------------------------------------------- public entry points


def chat_info(db: Session, p: Principal, role: str) -> dict[str, Any]:
    data = controllers.ui_ml_predictions(db, p, role)  # same access check as the dashboard card
    return {
        "role": data["role"],
        "model": data["model"]["name"],
        "suggestions": SPECS[data["role"]].questions,
        "engine": engine_status(),
        "disclaimer": data["predictions"].get("disclaimer"),
    }


def ask(db: Session, p: Principal, role: str, messages: list[dict[str, str]]) -> dict[str, Any]:
    data = controllers.ui_ml_predictions(db, p, role)
    role = data["role"]
    question = messages[-1]["content"]
    history = messages[-HISTORY_TURNS:]
    started = time.monotonic()
    source, reason, engine_model = "rules", None, None

    s = get_settings()
    use_engine = engine_override is not None or s.chat_provider == "ollama"
    answer = ""
    if use_engine:
        try:
            call = engine_override or _ollama_chat
            answer = call(_system_prompt(role, data), history)
            source, engine_model = "open_source_model", ("test" if engine_override else s.chat_model)
        except EngineUnavailable as exc:
            reason = str(exc) or "unavailable"
    else:
        reason = "disabled"
    if source == "rules":
        answer = rule_answer(role, data, question)

    log.info(
        "model_chat",
        extra={
            "role": role,
            "source": source,
            "fallback_reason": reason,
            "duration_ms": round((time.monotonic() - started) * 1000, 1),
            "turns": len(messages),
        },
    )
    return {
        "answer": answer[:MAX_ANSWER_CHARS],
        "source": source,
        "engineModel": engine_model,
        "fallbackReason": reason,
        "model": data["model"]["name"],
        "disclaimer": data["predictions"].get("disclaimer"),
    }
