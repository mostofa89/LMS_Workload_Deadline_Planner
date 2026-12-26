"""Pure text helpers: normalising emails and codes, generating human-readable codes."""

from __future__ import annotations

import secrets
import string
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# No 0/O, 1/I/L: easy to read aloud and type.
KEY_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def normalize_email(email: str) -> str:
    return email.strip().lower()


def normalize_code(code: str) -> str:
    """Case, spaces and dashes are ignored when a code or key is checked."""
    return "".join(ch for ch in code.upper() if ch.isalnum())


def human_code(groups: int) -> str:
    """Random code like `K7QM-2XRT-PW9H` (each character carries ~5 bits)."""
    return "-".join("".join(secrets.choice(KEY_ALPHABET) for _ in range(4)) for _ in range(groups))


def iso(value: datetime | date | None) -> str | None:
    return value.isoformat() if value is not None else None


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


def zone(name: str | None) -> ZoneInfo:
    """The named zone, or UTC when the name is empty or unknown."""
    try:
        return ZoneInfo(name or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def parse_hhmm(value: str | None) -> time | None:
    if not value:
        return None
    hours, minutes = value.split(":")
    return time(int(hours), int(minutes))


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


def is_major(kind: str, weight: float, min_weight: float, major_kinds: list[str]) -> bool:
    return float(weight) >= min_weight or kind in major_kinds


def deadlines_clash(a_due: datetime, b_due: datetime, window_hours: int, tz_name: str) -> bool:
    tz = zone(tz_name)
    same_day = a_due.astimezone(tz).date() == b_due.astimezone(tz).date()
    return same_day or abs(a_due - b_due) <= timedelta(hours=window_hours)
