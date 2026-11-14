"""iCalendar (RFC 5545) text building: escaping, line folding and the .ics document.

Split out of app/controllers/services.py so services keeps only the main services.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from app.utils import utcnow


def _esc(text: str) -> str:
    return (
        text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r\n", "\\n").replace("\n", "\\n")
    )


def _fold(line: str) -> str:
    raw = line.encode("utf-8")
    if len(raw) <= 75:
        return line
    parts: list[str] = []
    cur = b""
    for ch in line:
        b = ch.encode("utf-8")
        if len(cur) + len(b) > (75 if not parts else 74):
            parts.append(cur.decode("utf-8"))
            cur = b""
        cur += b
    parts.append(cur.decode("utf-8"))
    return "\r\n ".join(parts)


def _dt(d: datetime) -> str:
    return d.astimezone(utcnow().tzinfo).strftime("%Y%m%dT%H%M%SZ")


# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
def build_ics(events: list[dict[str, Any]]) -> str:
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//LMS Planner//Deadlines//EN", "CALSCALE:GREGORIAN"]
    stamp = _dt(utcnow())
    for e in events:
        lines += [
            "BEGIN:VEVENT",
            f"UID:{e['source_type']}-{e['source_id']}@lms-planner",
            f"DTSTAMP:{stamp}",
            f"DTSTART:{_dt(e['start'])}",
            f"DTEND:{_dt(e['end'])}",
            f"SUMMARY:{_esc(e['title'])}",
            f"DESCRIPTION:{_esc(e['description'])}",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(x) for x in lines) + "\r\n"
