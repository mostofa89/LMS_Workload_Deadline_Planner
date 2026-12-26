"""Questions about a prediction card, answered only from the data on that card (feature 32)."""

from __future__ import annotations

import dataclasses
import json
import re
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import httpx
from sqlalchemy.orm import Session

from app.config import get_settings
from app.controllers.course_access import Principal
from app.controllers.exceptions import TooManyRequests
from app.controllers.predictions import role_predictions

CHAT_MAX_ANSWER = 2400
CHAT_MAX_LIST = 15
CHAT_HISTORY = 10
_CHAT_DROP = {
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
_EXPLAIN = re.compile(
    r"\b(why|how|explain|work|works|model|method|accura\w*|trust|calculat\w*|estimat\w*|drive\w*|based)\b", re.I
)
_TOP = re.compile(
    r"\b(first|priorit\w*|top|most|highest|lowest|worst|longest|busiest|urgent|focus|start|riskiest|contact)\b", re.I
)
_AMOUNT = re.compile(r"\bhow (long|many|much|busy|bad|stressful)\b|\b(total|expect\w*)\b", re.I)
_LIST = re.compile(r"\b(list|all|show|which|compare|every|any)\b", re.I)


def _pct(x: Any) -> str:
    return f"{round(float(x or 0) * 100)}%"


def _day(value: Any) -> str:
    try:
        return datetime.fromisoformat(str(value)).strftime("%a %d %b")
    except ValueError:
        return str(value)


@dataclass(frozen=True)
class ChatSpec:
    """How to read one role's prediction payload for rule-based answers and suggested questions."""

    items: str | None
    sort: Callable[[dict[str, Any]], Any]
    line: Callable[[dict[str, Any]], str]
    noun: str
    questions: list[str]
    note: Callable[[dict[str, Any]], str] | None = None
    key: Callable[[dict[str, Any]], str] | None = None  # the row's name, so a question can ask about one item
    personal: Callable[[dict[str, Any]], str] | None = None  # a suggested question about the top item


CHAT_SPECS: dict[str, ChatSpec] = {
    "student": ChatSpec(
        "assignmentsAtRisk",
        lambda r: -float(r.get("missRisk") or 0),
        lambda r: f"{r['title']} ({r['courseCode']}): {_pct(r.get('missRisk'))} miss risk, due {_day(r.get('dueAt'))}",
        "assignments",
        ["Which assignment should I start first?", "Why is my miss risk high?", "How many hours a day should I study?"],
        lambda p: f"Suggested study time: about {p.get('recommendedDailyHours')} h a day.",
    ),
    "instructor": ChatSpec(
        "gradingQueue",
        lambda r: (0 if r.get("late") else 1, str(r.get("submittedAt") or "")),
        lambda r: (
            f"{r['assignmentTitle']} by {r.get('studentName', 'a student')} ({r['courseCode']}): about "
            f"{r.get('predictedMinutes')} min{', submitted late' if r.get('late') else ''}"
        ),
        "submissions",
        [
            "How long will my grading queue take?",
            "Which submissions should I mark first?",
            "How is grading time estimated?",
        ],
        lambda p: f"Total estimated marking time: about {p.get('totalGradingHours')} h.",
    ),
    "coordinator": ChatSpec(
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
    "department_head": ChatSpec(
        "courseForecasts",
        lambda r: float(r.get("predictedAverage") or 0),
        lambda r: (
            f"{r['courseCode']} {r.get('courseName', '')}: forecast average {r.get('predictedAverage')}% (now "
            f"{r.get('currentAverage')}%), completion {r.get('predictedCompletion')}%"
        ),
        "courses",
        ["Which course is forecast to do worst?", "Compare the course forecasts", "What drives the forecast?"],
    ),
    "advisor": ChatSpec(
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
    "parent": ChatSpec(
        None,
        lambda r: 0.0,
        lambda r: "",
        "drivers",
        ["Is this a stressful week?", "What is driving the stress index?", "How can I help this week?"],
        lambda p: (
            f"Stress index {p.get('stressIndex')}/100 ({p.get('band')}). Drivers: "
            f"{(p.get('drivers') or {}).get('weeklyLoad')} h of planned work, "
            f"{(p.get('drivers') or {}).get('deadlines')} deadline(s), "
            f"{(p.get('drivers') or {}).get('upcomingExams')} upcoming exam(s)."
        ),
    ),
    "registrar": ChatSpec(
        "slotRisks",
        lambda r: -float(r.get("conflictRisk") or 0),
        lambda r: (
            f"{r['courseCode']} exam on {_day(r.get('date'))} at {r.get('startTime')}: "
            f"{_pct(r.get('conflictRisk'))} conflict risk"
        ),
        "exam slots",
        ["Which exam slot is most at risk?", "Are any exams likely to clash?", "How is conflict risk calculated?"],
    ),
    "admin": ChatSpec(
        "ticketForecast",
        lambda r: -float(r.get("predictedTickets") or 0),
        lambda r: f"{_day(r.get('date'))}: about {r.get('predictedTickets')} ticket(s)",
        "days",
        ["How many support tickets should we expect?", "Which day will be busiest?", "Is the ticket volume unusual?"],
        lambda p: (
            f"About {p.get('weeklyTotal')} tickets expected this week"
            + (" — unusually high." if p.get("anomaly") else ", within the normal range.")
        ),
    ),
    "support": ChatSpec(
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
_CHAT_ITEMS: dict[str, tuple[Callable[[dict[str, Any]], str], Callable[[dict[str, Any]], str]]] = {
    # role: (the row's name, a question about the top row)
    "student": (lambda r: str(r.get("title") or ""), lambda r: f"How risky is {r['title']}?"),
    "instructor": (
        lambda r: str(r.get("studentName") or ""),
        lambda r: f"How long will {r['studentName']}'s {r['assignmentTitle']} take to mark?",
    ),
    "coordinator": (lambda r: _day(r.get("date")), lambda r: f"What's happening on {_day(r.get('date'))}?"),
    "department_head": (lambda r: str(r.get("courseCode") or ""), lambda r: f"How is {r['courseCode']} doing?"),
    "advisor": (lambda r: str(r.get("name") or ""), lambda r: f"How is {r['name']} doing?"),
    "registrar": (lambda r: str(r.get("courseCode") or ""), lambda r: f"Is the {r['courseCode']} exam slot safe?"),
    "admin": (lambda r: _day(r.get("date")), lambda r: f"What should we expect on {_day(r.get('date'))}?"),
    "support": (lambda r: str(r.get("subject") or ""), lambda r: f'What should I know about "{r["subject"]}"?'),
}
for _role, (_key, _personal) in _CHAT_ITEMS.items():
    CHAT_SPECS[_role] = dataclasses.replace(CHAT_SPECS[_role], key=_key, personal=_personal)
CHAT_SPECS["teaching_assistant"] = CHAT_SPECS["instructor"]
CHAT_SPECS["superadmin"] = CHAT_SPECS["admin"]

# Suggested questions per role (each phrased so the built-in answers handle it). The teaching assistant and the
# super administrator read the instructor's and the administrator's forecasts, but ask their own questions.
CHAT_QUESTIONS: dict[str, list[str]] = {
    "student": [
        "Which assignment should I start first?",
        "How much should I study each day?",
        "List everything at risk",
        "How does the miss-risk model work?",
    ],
    "instructor": [
        "Which submissions should I mark first?",
        "How long will my grading queue take?",
        "Show the late submissions",
        "How is grading time estimated?",
    ],
    "teaching_assistant": [
        "What should I grade first today?",
        "How many hours of marking are waiting?",
        "Show my whole grading queue",
        "How are marking times predicted?",
    ],
    "coordinator": [
        "Which day is the riskiest for clashes?",
        "Show every day in the forecast",
        "How many clash days should we expect?",
        "How does the clash forecast work?",
    ],
    "department_head": [
        "Which course is forecast to do worst?",
        "Compare all course forecasts",
        "What drives the forecast?",
    ],
    "advisor": [
        "Who should I contact first?",
        "List my advisees by priority",
        "How is the success probability worked out?",
    ],
    "parent": ["How stressful is this week?", "Is this a heavy week?", "What is driving the stress index?"],
    "registrar": [
        "Which exam slot is most at risk?",
        "Are any exams likely to clash?",
        "How is conflict risk calculated?",
    ],
    "admin": [
        "How many support tickets should we expect?",
        "Which day will be busiest?",
        "Is the ticket volume unusual?",
    ],
    "superadmin": [
        "Will the support queue need more help this week?",
        "What's the busiest day ahead?",
        "Show the ticket forecast for every day",
        "How trustworthy is this forecast?",
    ],
    "support": [
        "Which ticket will take longest?",
        "Which tickets might escalate?",
        "How are resolution times estimated?",
    ],
}


def chat_suggestions(role: str, card: dict[str, Any]) -> list[str]:
    """The role's own questions, led by one about the caller's top item when there is one (max four)."""
    spec = CHAT_SPECS[card["role"]]
    rows = _chat_rows(card["role"], card["predictions"])
    personal = [spec.personal(rows[0])] if spec.personal and rows else []
    return [*personal, *CHAT_QUESTIONS.get(role, spec.questions)][:4]


def _chat_rows(role: str, predictions: dict[str, Any]) -> list[dict[str, Any]]:
    spec = CHAT_SPECS[role]
    rows = predictions.get(spec.items) if spec.items else None
    return sorted((r for r in rows or [] if isinstance(r, dict)), key=spec.sort)


def rule_answer(role: str, card: dict[str, Any], question: str) -> str:
    """A plain-language answer built only from the card's own data (no AI)."""
    spec, predictions, model = CHAT_SPECS[role], card["predictions"], card["model"]
    rows = _chat_rows(role, predictions)
    summary = str(predictions.get("summary") or "").strip()
    note = spec.note(predictions) if spec.note else ""
    name = re.sub(r" \(rule fallback\)$", "", str(model.get("name") or "prediction"))
    asked = question.lower()
    item = next((r for r in rows if spec.key and len(spec.key(r)) > 2 and spec.key(r).lower() in asked), None)
    if item is not None:  # a question about one item: answer with that item, then where it ranks
        rank = rows.index(item) + 1
        position = "the top of the list" if rank == 1 else f"number {rank} of {len(rows)}"
        return " ".join([f"{spec.line(item)}.", f"It's {position} in this forecast.", *([note] if note else [])])
    if _AMOUNT.search(question):
        lines = [x for x in (summary, note) if x] + ([f"Biggest item: {spec.line(rows[0])}."] if rows else [])
        return " ".join(lines) or f"The {name} model has no forecast for you right now."
    if _EXPLAIN.search(question) and not _TOP.search(question):
        method = (
            f"a trained {model.get('algorithm')} model (version {model.get('version')})"
            if model.get("method") == "ml"
            else "transparent rules, because no validated trained model is active yet"
        )
        features = ", ".join(str(f).replace("_", " ") for f in (model.get("features") or [])[:8])
        parts = [f"These numbers come from the {name} model, which currently uses {method}."]
        parts += [f"It looks at: {features}."] if features else []
        parts += [f"Right now: {summary}"] if summary else []
        parts += [note] if note else []
        return " ".join([*parts, "It's advisory only and never decides grades, deadlines or eligibility."])
    if not rows:
        return (
            " ".join(x for x in (summary, note) if x) or "There's nothing in this model's forecast for you right now."
        )
    if _TOP.search(question):
        lines = [f"Top of the list: {spec.line(rows[0])}."]
        if len(rows) > 1:
            lines.append("Next: " + "; ".join(spec.line(r) for r in rows[1:3]) + ".")
        return " ".join([*lines, *([note] if note else [])])
    shown = rows[:5] if _LIST.search(question) else rows[:3]
    lead = "Here they are:" if len(shown) == len(rows) else f"The top {len(shown)}:"
    out = ([summary] if summary else []) + [f"{len(rows)} {spec.noun} in this forecast. {lead}"]
    out += [f"• {spec.line(r)}" for r in shown] + ([note] if note else [])
    return "\n".join([*out, "Ask which to do first, or how the model works, for more."])


def _chat_clean(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _chat_clean(v) for k, v in value.items() if k not in _CHAT_DROP and v not in (None, "", [], {})}
    if isinstance(value, list):
        return [_chat_clean(v) for v in value[:CHAT_MAX_LIST]]
    return value


def chat_system_prompt(role: str, card: dict[str, Any]) -> str:
    """Grounding prompt: the card's data first, then short numbered rules (small local models follow these best)."""
    model = card["model"]
    name = re.sub(r" \(rule fallback\)$", "", str(model.get("name") or "prediction"))
    predictions = dict(card["predictions"])
    spec = CHAT_SPECS[role]
    if spec.items and isinstance(predictions.get(spec.items), list):
        predictions[spec.items] = [{"rank": i + 1, **r} for i, r in enumerate(_chat_rows(role, predictions))]
    payload = {
        "model": {k: model.get(k) for k in ("name", "algorithm", "method", "version", "features", "metrics")},
        "predictions": _chat_clean(predictions),
        "total_rows": {k: len(v) for k, v in predictions.items() if isinstance(v, list)},
    }
    return (
        f"You are the assistant for the '{name}' prediction model in {get_settings().app_name}, "
        "a university workload planner. "
        f"The user's role is {role.replace('_', ' ')}. Here is their data:\n\n"
        f"DATA:\n{json.dumps(payload, default=str)}\n\n"
        "RULES (follow all of them):\n"
        "1. Answer only from DATA. If the answer isn't in DATA, say you don't have that information. Never invent "
        "numbers, names, dates or causes.\n"
        f'2. Only talk about this {name} forecast. For anything else reply exactly: "I can only answer questions about '
        f'your {name} forecast."\n'
        '3. Speak to the user as "you", never "I should".\n'
        "4. Values named probability, risk or share are 0-1 fractions: write them as percents (0.05 is 5%).\n"
        "5. 'rank' 1 is the top priority, then 2, then 3. For \"what next\", give the next rank.\n"
        "6. You can't change anything (deadlines, grades, tickets, plans). If asked, suggest making a request in "
        "WorkloadHub (for example an extension request).\n"
        "7. The forecast is advisory and never decides grades, deadlines, discipline or eligibility. If method is "
        "'rule_fallback', the numbers come from simple rules, not a trained model.\n"
        "8. Keep it short: at most 5 sentences or a short list, plain and friendly."
    )


_questions: dict[uuid.UUID, list[float]] = {}  # when each person asked in the last minute
_THINK = re.compile(r"<think>.*?</think>", re.S)


class EngineUnavailable(Exception):
    """The chat model can't answer; callers fall back to rule-based answers."""


def chat(system: str, history: list[dict[str, str]]) -> str:
    s = get_settings()
    if s.chat_provider != "ollama":
        raise EngineUnavailable("disabled")
    try:  # pragma: no cover - needs a running Ollama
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
        text = _THINK.sub("", str(r.json()["message"]["content"])).strip()
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        raise EngineUnavailable(type(exc).__name__) from exc
    if not text:
        raise EngineUnavailable("empty_answer")
    return text


def chat_engine_status() -> dict[str, Any]:
    """Whether the local model can answer right now (cheap check, short timeout)."""
    s = get_settings()
    if s.chat_provider != "ollama":
        return {"engine": "rules", "model": None, "available": False, "reason": "disabled"}
    try:  # pragma: no cover - depends on a local Ollama
        r = httpx.get(f"{s.chat_ollama_url.rstrip('/')}/api/tags", timeout=1.5)
        r.raise_for_status()
        models = r.json().get("models", [])
        names = {m.get("name") for m in models} | {m.get("model") for m in models}
        ok = s.chat_model in names or f"{s.chat_model}:latest" in names
        return {
            "engine": "ollama",
            "model": s.chat_model,
            "available": ok,
            "reason": None if ok else "model_not_pulled",
        }
    except (httpx.HTTPError, ValueError):
        return {"engine": "ollama", "model": s.chat_model, "available": False, "reason": "ollama_not_running"}


def model_chat_info(db: Session, p: Principal, role: str) -> dict[str, Any]:
    card = role_predictions(db, p, role)
    return {
        "role": card["role"],
        "model": card["model"]["name"],
        "suggestions": chat_suggestions(role, card),
        "engine": chat_engine_status(),
        "disclaimer": card["predictions"].get("disclaimer"),
    }


def _count_question(user_id: uuid.UUID) -> None:
    """At most `chat_per_minute` questions a minute for each person, counted in this server process."""
    now, limit = time.monotonic(), get_settings().chat_per_minute
    recent = [asked for asked in _questions.get(user_id, []) if now - asked < 60]
    if len(recent) >= limit:
        raise TooManyRequests("Too many requests. Wait a little, then try again.")
    _questions[user_id] = [*recent, now]


def ask_model(db: Session, p: Principal, role: str, messages: list[dict[str, str]]) -> dict[str, Any]:
    """Answer the last question from the caller's own prediction card: the local model first, rules as fallback."""
    _count_question(p.id)
    card = role_predictions(db, p, role)
    source, reason, engine_model = "rules", None, None
    try:
        text = chat(chat_system_prompt(card["role"], card), messages[-CHAT_HISTORY:])
        source = "open_source_model"
        engine_model = get_settings().chat_model
    except EngineUnavailable as exc:
        reason = str(exc) or "unavailable"
        text = rule_answer(card["role"], card, messages[-1]["content"])
    return {
        "answer": text[:CHAT_MAX_ANSWER],
        "source": source,
        "engineModel": engine_model,
        "fallbackReason": reason,
        "model": card["model"]["name"],
        "disclaimer": card["predictions"].get("disclaimer"),
    }
