"""Pure formatting and small calculation helpers (no database access).

Split out of app/controllers/controllers.py so the controllers keep only the main business logic.
"""

from __future__ import annotations

import io
import re
import secrets
from datetime import date, datetime, time, timedelta
from typing import Any

import numpy as np
from openpyxl import Workbook
from openpyxl.styles import Font
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.controllers.constants import METRICS
from app.controllers.data_types import Filters
from app.models.models import (
    LatePolicy,
)
from app.utils import (
    utcnow,
    zone,
)

# ==================================================================================================
# SHARED — used by several features (routers, helpers, settings and base classes)
# ==================================================================================================


def _iso(v: datetime | date | None) -> str | None:
    return v.isoformat() if v is not None else None


def initials_of(name: str) -> str:
    parts = [w for w in re.split(r"\s+", name.replace(".", " ")) if w and w[0].isalpha()]
    parts = [w for w in parts if w.lower() not in {"dr", "prof", "mr", "mrs", "ms"}] or parts
    return "".join(w[0] for w in parts[:2]).upper() or "?"


# ==================================================================================================
# F1 / FR-01 — User Authentication
# ==================================================================================================


# Feature F1 / FR-01 — User Authentication (Owner: Member 1)
def normalize_email(email: str) -> str:
    return email.strip().lower()


def normalize_code(code: str) -> str:
    """Paste-friendly: ignore spaces and hyphens, case-insensitive."""
    return "".join(ch for ch in code if ch.isalnum()).upper()


# ==================================================================================================
# F2 / FR-02 — Role-Based Access Control
# ==================================================================================================


# ==================================================================================================
# F4 / FR-04 — Course and Section Management
# ==================================================================================================


def _letter(pct: float | None) -> str | None:
    if pct is None:
        return None
    for cut, g in ((90, "A"), (85, "A-"), (80, "B+"), (75, "B"), (70, "B-"), (65, "C+"), (60, "C"), (50, "D")):
        if pct >= cut:
            return g
    return "F"


# ==================================================================================================
# F5 / FR-05 — Assessment and Deadline Creation
# ==================================================================================================


def _priority(weight: float, due: datetime, done: bool, now: datetime) -> str:
    hours = (due - now).total_seconds() / 3600
    if not done and 0 <= hours <= 48:
        return "critical"
    if weight >= 20 or (not done and 0 <= hours <= 120):
        return "high"
    return "medium" if weight >= 10 else "low"


def _difficulty(level: int | None, effort: float) -> str:
    if level is None:
        level = 1 if effort < 3 else 3 if effort < 8 else 4 if effort < 14 else 5
    return "easy" if level <= 2 else "moderate" if level == 3 else "hard" if level == 4 else "expert"


# ==================================================================================================
# F6 / FR-06 — Unified Deadline Calendar
# ==================================================================================================


# Feature F6 / FR-06 — Unified Deadline Calendar (Owner: Member 2)
def _event_status(due: datetime, done: bool, now: datetime) -> str:
    if done:
        return "submitted"
    if due < now:
        return "overdue"
    return "due_soon" if due - now <= timedelta(hours=72) else "upcoming"


# ==================================================================================================
# F7 / FR-07 — Deadline Extension Workflow
# ==================================================================================================


def _rate(num: int, den: int) -> float | None:
    return round(num / den, 4) if den else None


def _file_size(n: int) -> str:
    return f"{n / 1_048_576:.1f} MB" if n >= 1_048_576 else f"{max(1, n // 1024)} KB"


# ==================================================================================================
# F8 / FR-08 — Late Submission Policies
# ==================================================================================================


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
def _late_text(lp: LatePolicy | None) -> str:
    if lp is None:
        return "Institution default late policy"
    if lp.mode == "no_late":
        return "Late submissions are not accepted"
    if lp.mode == "grace_only":
        return f"{lp.grace_minutes}-minute grace period, then closed"
    cut = f", closes {lp.hard_cutoff_hours} h after the deadline" if lp.hard_cutoff_hours else ""
    return f"−{lp.percent_per_day:g}% per day late (max −{lp.max_deduction_percent:g}%){cut}"


# ==================================================================================================
# F11 / FR-11 — Personal Workload Dashboard
# ==================================================================================================


def _gpa(pct: float) -> float:
    return round(max(0.0, min(4.0, (pct - 50) / 10)), 2) if pct else 0.0


# ==================================================================================================
# F13 / FR-13 — Deadline Clash and Overload Detection
# ==================================================================================================


# Feature F13 / FR-13 — Deadline Clash and Overload Detection (Owner: Member 3)
def is_major(kind: str, weight: float, cfg_weight: float, cfg_types: list[str]) -> bool:
    return float(weight) >= cfg_weight or kind in cfg_types


# Feature F13 / FR-13 — Deadline Clash and Overload Detection (Owner: Member 3)
def clashes(a_due: datetime, b_due: datetime, window_hours: int, tz_name: str) -> bool:
    tz = zone(tz_name)
    same_day = a_due.astimezone(tz).date() == b_due.astimezone(tz).date()
    return same_day or abs(a_due - b_due) <= timedelta(hours=window_hours)


# ==================================================================================================
# F14 / FR-14 — Smart Study Planner
# ==================================================================================================


def _t(v: str | None) -> time | None:
    if not v:
        return None
    h, m = v.split(":")
    return time(int(h), int(m))


# ==================================================================================================
# F17 / FR-17 — Multi-Channel Reminders
# ==================================================================================================


RELATIVE = {
    "en": {10080: "in 7 days", 4320: "in 3 days", 1440: "in 24 hours", 120: "in 2 hours"},
}


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
def format_when(dt: datetime, tz_name: str, locale: str = "en") -> str:
    """Locale-aware enough for 'en'; other locales plug in here (e.g. Babel).
    Always includes the time zone abbreviation."""
    local = dt.astimezone(zone(tz_name))
    return local.strftime("%a %d %b %Y, %H:%M %Z")


def _parse_hhmm(v: str) -> time:
    h, m = v.split(":")
    return time(int(h), int(m))


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
def _relative(offset: int) -> str:
    return RELATIVE["en"].get(offset) or f"in {offset // 60} hours"


# ==================================================================================================
# F19 / FR-19 — Group Project Task Board
# ==================================================================================================


UI_COLUMN_KEYS = {
    "todo": ("to do", "todo", "backlog"),
    "in_progress": ("in progress", "doing"),
    "under_review": ("under review", "review", "in review"),
    "completed": ("done", "completed"),
}


def _column_key(name: str) -> str:
    n = name.strip().lower()
    return next((k for k, names in UI_COLUMN_KEYS.items() if n in names), "todo")


# ==================================================================================================
# F23 / FR-23 — Report Export
# ==================================================================================================


# Feature F23 / FR-23 — Report Export (Owner: Member 4)
def to_xlsx(title: str, columns: list[str], rows: list[list[Any]], meta: dict[str, Any]) -> bytes:
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Report"
    ws.append(columns)
    for c in ws[1]:
        c.font = Font(bold=True)
    for r in rows:
        ws.append(r)
    ws.freeze_panes = "A2"
    about = wb.create_sheet("About")
    about.append(["Report", title])
    for k, v in meta.items():
        about.append([k, str(v)])
    about.append([])
    about.append(["Metric", "Formula", "Denominator", "Exclusions"])
    for m in METRICS.values():
        about.append([m.label, m.formula, m.denominator, m.exclusions])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# Feature F23 / FR-23 — Report Export (Owner: Member 4)
def to_pdf(title: str, columns: list[str], rows: list[list[Any]], meta: dict[str, Any]) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), title=title)
    styles = getSampleStyleSheet()
    story: list[Any] = [Paragraph(title, styles["Title"])]
    for k, v in meta.items():
        story.append(Paragraph(f"<b>{k}</b>: {v}", styles["Normal"]))
    story.append(Spacer(1, 12))
    data = [columns] + [[str(c) for c in r] for r in rows[:2000]]
    t = Table(data, repeatRows=1)
    t.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8ECEA")),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#C9CFCB")),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
            ]
        )
    )
    story.append(t)
    if len(rows) > 2000:
        story.append(
            Paragraph("Only the first 2,000 rows are shown. Use the Excel export for all rows.", styles["Italic"])
        )
    doc.build(story)
    return buf.getvalue()


# ==================================================================================================
# F25 / FR-25 — Audit Logs and System Configuration
# ==================================================================================================


def template_placeholders(text: str) -> set[str]:
    """Names used in `{name}` placeholders. Raises ValueError for malformed braces."""
    import string

    names: set[str] = set()
    for _, field, spec, conv in string.Formatter().parse(text):
        if field is None:
            continue
        if not field.isidentifier() or spec or conv:
            raise ValueError(f"'{{{field}}}' isn't a valid placeholder. Use a plain name like {{title}}.")
        names.add(field)
    return names


# ==================================================================================================
# EXTRA FEATURES — implemented in the code but outside the agreed F1–F25 list
# ==================================================================================================


# ==================================================================================================
# F26 / FR-26 — Role Dashboards   [extra feature, outside F1–F25]
# ==================================================================================================


def _pairs(rows: Any) -> dict[Any, Any]:
    return {r[0]: r[1] for r in rows}


def _suppress(counts: dict[str, int], n: int, min_n: int) -> dict[str, Any]:
    if n < min_n:
        return {"suppressed": True, "cohort": n, "min_cohort": min_n}
    return {"suppressed": False, "cohort": n, **counts}


# ==================================================================================================
# F31 / FR-31 — Self Sign-up   [extra feature, outside F1–F25]
# ==================================================================================================


KEY_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # 32 unique chars → 150-bit entropy ✅


ROLE_KEY_PREFIX: dict[str, str] = {
    "student": "STU",
    "instructor": "INST",
    "teaching_assistant": "TA",
    "coordinator": "CORD",
    "department_head": "DHOD",
    "advisor": "ADV",
    "registrar": "REG",  # matches the tuple ✅
    "admin": "ADM",
    "superadmin": "SADM",
    "support": "SUP",
}


def _human_code(groups: int, size: int = 4) -> str:
    return "-".join("".join(secrets.choice(KEY_ALPHABET) for _ in range(size)) for _ in range(groups))


def _role_prefix(role_key: str) -> str:
    """Return the unique key prefix for *role_key* (falls back to 'KEY')."""
    return ROLE_KEY_PREFIX.get(role_key, "KEY")


def normalize_code_text(code: str) -> str:
    return "".join(ch for ch in code.upper() if ch.isalnum())


# ==================================================================================================
# ML — Machine-Learning Models ML01–ML09   [extra feature, outside F1–F25]
# ==================================================================================================


def _level(ratio: float) -> str:
    return "light" if ratio < 0.5 else "moderate" if ratio < 0.8 else "heavy" if ratio <= 1.0 else "overloaded"


def _log_ratio(actual: float, est: float) -> float:
    return float(np.clip(np.log(max(actual, 0.05) / max(est, 0.05)), -2.3, 2.3))


def _pct(x: float | None) -> str:
    return "—" if x is None else f"{round(x * 100)}%"


def _band(p: float, high: float, medium: float) -> str:
    return "high" if p >= high else "medium" if p >= medium else "low"


def _anomaly_reasons(f: dict[str, Any]) -> str:
    parts = []
    if f["failed_logins"] >= 3:
        parts.append(f"{f['failed_logins']:.0f} failed sign-ins")
    if f["new_ips"]:
        parts.append(f"{f['new_ips']:.0f} new IP address{'es' if f['new_ips'] != 1 else ''}")
    if f["distinct_ips"] >= 3:
        parts.append(f"{f['distinct_ips']:.0f} IP addresses")
    if f["night_share"] >= 0.4:
        parts.append(f"{round(f['night_share'] * 100)}% at night")
    if f["mfa_failures"] >= 2:
        parts.append(f"{f['mfa_failures']:.0f} failed two-step codes")
    if f["reset_requests"] >= 2:
        parts.append(f"{f['reset_requests']:.0f} reset requests")
    if f["successful_logins"] >= 10:
        parts.append(f"{f['successful_logins']:.0f} sign-ins")
    return " · ".join(parts) or "unusual combination of activity"


def _band3(p: float) -> str:
    return "high" if p >= 0.5 else "medium" if p >= 0.25 else "low"


def _analytics_filters(days_back: int = 56) -> Filters:
    today = utcnow().date()
    return Filters(date_from=today - timedelta(days=days_back), date_to=today + timedelta(days=1))
