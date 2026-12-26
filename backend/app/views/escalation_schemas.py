"""Alerts about students who may need support (feature 18): what comes in and what goes out."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel


class AlertOut(BaseModel):
    id: uuid.UUID
    student_id: uuid.UUID
    student_name: str
    rule_key: str
    level: str
    reasons: list[dict[str, Any]]
    status: str
    created_at: datetime
    why: str
