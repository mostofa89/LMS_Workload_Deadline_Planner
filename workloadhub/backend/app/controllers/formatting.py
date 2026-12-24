"""Pure presentation helpers (no database): dates, labels, sizes, grades, priorities, normalisation, and the
XLSX / PDF / ICS file builders used by report export and the calendar feed."""

from __future__ import annotations

import io
import re
import secrets
import string
from datetime import date, datetime, timedelta
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Font
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.constants import METRICS
from app.utils import zone

# ============================================================
# COMMON
# ============================================================


def iso(value: datetime | date | None) -> str | None:
    return value.isoformat() if value is not None else None


def initials_of(name: str) -> str:
    """Initials for an avatar, skipping titles such as Dr or Prof."""
    words = [w for w in re.split(r"\s+", name.replace(".", " ")) if w and w[0].isalpha()]
    words = [w for w in words if w.lower() not in {"dr", "prof", "mr", "mrs", "ms"}] or words
    return "".join(w[0] for w in words[:2]).upper() or "?"


def file_size(n: int) -> str:
    return f"{n / 1_048_576:.1f} MB" if n >= 1_048_576 else f"{max(1, n // 1024)} KB"


def rate(num: int, den: int) -> float | None:
    return round(num / den, 4) if den else None


def pct(num: float, den: float) -> float:
    return round(100.0 * num / den, 1) if den else 0.0


def format_when(dt: datetime, tz_name: str) -> str:
    """Human date with the time-zone abbreviation, e.g. 'Mon 03 Nov 2026, 17:00 +06'."""
    return dt.astimezone(zone(tz_name)).strftime("%a %d %b %Y, %H:%M %Z")


def relative_offset(minutes: int) -> str:
    named = {10080: "in 7 days", 4320: "in 3 days", 1440: "in 24 hours", 120: "in 2 hours"}
    return named.get(minutes) or f"in {minutes // 60} hours"


# ============================================================
# FEATURE 01: USER AUTHENTICATION
# ============================================================


def normalize_email(email: str) -> str:
    return email.strip().lower()


def normalize_code(code: str) -> str:
    """Paste-friendly codes: ignore spaces and hyphens, case-insensitive."""
    return "".join(ch for ch in code if ch.isalnum()).upper()


# ============================================================
# FEATURE 04: COURSE AND SECTION MANAGEMENT
# ============================================================


def letter_grade(percent: float | None) -> str | None:
    if percent is None:
        return None
    for cut, grade in ((90, "A"), (85, "A-"), (80, "B+"), (75, "B"), (70, "B-"), (65, "C+"), (60, "C"), (50, "D")):
        if percent >= cut:
            return grade
    return "F"


def gpa_from_percent(percent: float) -> float:
    return round(max(0.0, min(4.0, (percent - 50) / 10)), 2) if percent else 0.0


# ============================================================
# FEATURE 05: ASSESSMENT AND DEADLINE CREATION
# ============================================================


def priority_of(weight: float, due: datetime, done: bool, now: datetime) -> str:
    hours = (due - now).total_seconds() / 3600
    if not done and 0 <= hours <= 48:
        return "critical"
    if weight >= 20 or (not done and 0 <= hours <= 120):
        return "high"
    return "medium" if weight >= 10 else "low"


def difficulty_of(level: int | None, effort: float) -> str:
    if level is None:
        level = 1 if effort < 3 else 3 if effort < 8 else 4 if effort < 14 else 5
    return "easy" if level <= 2 else "moderate" if level == 3 else "hard" if level == 4 else "expert"


# ============================================================
# FEATURE 06: UNIFIED DEADLINE CALENDAR
# ============================================================


def event_status(due: datetime, done: bool, now: datetime) -> str:
    if done:
        return "submitted"
    if due < now:
        return "overdue"
    return "due_soon" if due - now <= timedelta(hours=72) else "upcoming"


def _ics_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _ics_fold(line: str) -> str:
    """RFC 5545: lines longer than 75 octets continue on the next line after a space."""
    raw = line.encode()
    if len(raw) <= 75:
        return line
    parts, start = [], 0
    while start < len(raw):
        size = 75 if start == 0 else 74
        chunk = raw[start : start + size]
        while chunk and (chunk[-1] & 0xC0) == 0x80:  # don't split a UTF-8 character
            chunk = chunk[:-1]
        parts.append(chunk.decode())
        start += len(chunk)
    return "\r\n ".join(parts)


def _ics_time(d: datetime) -> str:
    return d.astimezone(zone("UTC")).strftime("%Y%m%dT%H%M%SZ")


def build_ics(events: list[dict[str, Any]]) -> str:
    """iCalendar text for events with uid, title, description, start, end."""
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//WorkloadHub//Deadlines//EN", "CALSCALE:GREGORIAN"]
    stamp = _ics_time(datetime.now(zone("UTC")))
    for ev in events:
        lines += [
            "BEGIN:VEVENT",
            f"UID:{ev['uid']}",
            f"DTSTAMP:{stamp}",
            f"DTSTART:{_ics_time(ev['start'])}",
            f"DTEND:{_ics_time(ev['end'])}",
            f"SUMMARY:{_ics_escape(ev['title'])}",
            f"DESCRIPTION:{_ics_escape(ev['description'])}",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    return "\r\n".join(_ics_fold(line) for line in lines) + "\r\n"


# ============================================================
# FEATURE 08: LATE SUBMISSION POLICIES
# ============================================================


def late_policy_text(
    mode: str | None, grace: int = 0, per_day: float = 0, maximum: float = 0, cutoff: int | None = None
) -> str:
    if mode is None:
        return "Institution default late policy"
    if mode == "no_late":
        return "Late submissions are not accepted"
    if mode == "grace_only":
        return f"{grace}-minute grace period, then closed"
    closes = f", closes {cutoff} h after the deadline" if cutoff else ""
    return f"−{per_day:g}% per day late (max −{maximum:g}%){closes}"


# ============================================================
# FEATURE 13: DEADLINE CLASH AND OVERLOAD DETECTION
# ============================================================


def is_major(kind: str, weight: float, min_weight: float, major_kinds: list[str]) -> bool:
    return float(weight) >= min_weight or kind in major_kinds


def deadlines_clash(a_due: datetime, b_due: datetime, window_hours: int, tz_name: str) -> bool:
    tz = zone(tz_name)
    same_day = a_due.astimezone(tz).date() == b_due.astimezone(tz).date()
    return same_day or abs(a_due - b_due) <= timedelta(hours=window_hours)


# ============================================================
# FEATURE 19: GROUP PROJECT TASK BOARD
# ============================================================

_COLUMN_NAMES = {
    "todo": ("to do", "todo", "backlog"),
    "in_progress": ("in progress", "doing"),
    "under_review": ("under review", "review", "in review"),
    "completed": ("done", "completed"),
}
COLUMN_TITLES = {"todo": "To do", "in_progress": "In progress", "under_review": "Under review", "completed": "Done"}


def column_key(name: str) -> str:
    """Board column name -> the web UI's column key."""
    n = name.strip().lower()
    return next((key for key, names in _COLUMN_NAMES.items() if n in names), "todo")


# ============================================================
# FEATURE 23: REPORT EXPORT
# ============================================================


def to_xlsx(title: str, columns: list[str], rows: list[list[Any]], meta: dict[str, Any]) -> bytes:
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Report"
    ws.append(columns)
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for row in rows:
        ws.append(row)
    ws.freeze_panes = "A2"
    about = wb.create_sheet("About")
    about.append(["Report", title])
    for key, value in meta.items():
        about.append([key, str(value)])
    about.append([])
    about.append(["Metric", "Formula", "Denominator", "Exclusions"])
    for m in METRICS.values():
        about.append([m.label, m.formula, m.denominator, m.exclusions])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def to_pdf(title: str, columns: list[str], rows: list[list[Any]], meta: dict[str, Any]) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), title=title)
    styles = getSampleStyleSheet()
    story: list[Any] = [Paragraph(title, styles["Title"])]
    story += [Paragraph(f"<b>{k}</b>: {v}", styles["Normal"]) for k, v in meta.items()]
    story.append(Spacer(1, 12))
    table = Table([columns] + [[str(c) for c in r] for r in rows[:2000]], repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8ECEA")),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#C9CFCB")),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
            ]
        )
    )
    story.append(table)
    if len(rows) > 2000:
        story.append(
            Paragraph("Only the first 2,000 rows are shown. Use the Excel export for all rows.", styles["Italic"])
        )
    doc.build(story)
    return buf.getvalue()


# ============================================================
# FEATURE 25: AUDIT LOGS AND SYSTEM CONFIGURATION
# ============================================================


def template_placeholders(text: str) -> set[str]:
    """Names used as `{name}` placeholders. Raises ValueError for malformed braces."""
    names: set[str] = set()
    for _, name, spec, conversion in string.Formatter().parse(text):
        if name is None:
            continue
        if not name.isidentifier() or spec or conversion:
            raise ValueError(f"'{{{name}}}' isn't a valid placeholder. Use a plain name like {{title}}.")
        names.add(name)
    return names


# ============================================================
# FEATURE 31: SELF SIGN-UP
# ============================================================

KEY_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
ROLE_KEY_PREFIX = {
    "student": "STU",
    "instructor": "INST",
    "teaching_assistant": "TA",
    "coordinator": "CORD",
    "department_head": "DHOD",
    "advisor": "ADV",
    "registrar": "REG",
    "admin": "ADM",
    "superadmin": "SADM",
    "support": "SUP",
}


def human_code(groups: int, size: int = 4) -> str:
    """Random grouped code such as 'K7QM-2XRP-...' from an unambiguous alphabet."""
    return "-".join("".join(secrets.choice(KEY_ALPHABET) for _ in range(size)) for _ in range(groups))


def normalize_code_text(code: str) -> str:
    return "".join(ch for ch in code.upper() if ch.isalnum())
