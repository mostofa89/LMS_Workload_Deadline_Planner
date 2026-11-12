"""Pure text helpers: normalising emails and codes, generating human-readable codes."""

from __future__ import annotations

import secrets

# No 0/O, 1/I/L: easy to read aloud and type.
KEY_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def normalize_email(email: str) -> str:
    return email.strip().lower()


def normalize_code(code: str) -> str:
    """Case, spaces and dashes are ignored when a code or key is checked."""
    return "".join(ch for ch in code.upper() if ch.isalnum())


def human_code(groups: int, size: int = 4) -> str:
    """Random code like `K7QM-2XRT-PW9H` (each character carries ~5 bits)."""
    return "-".join("".join(secrets.choice(KEY_ALPHABET) for _ in range(size)) for _ in range(groups))
