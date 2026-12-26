"""Reports as files (feature 23): what comes in and what goes out."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel

ReportKind = Literal[
    "workload",
    "deadlines",
    "extension_history",
    "late_submissions",
    "risk_list",
    "department_workload",
    "student_progress",
]


class ReportIn(BaseModel):
    kind: ReportKind
    file_format: Literal["xlsx", "pdf"]
    date_from: date
    date_to: date
    section_id: uuid.UUID | None = None
    student_id: uuid.UUID | None = None


class ReportOut(BaseModel):
    id: uuid.UUID
    kind: str
    file_format: str
    status: str
    row_count: int | None
    error: str | None
    created_at: datetime
    finished_at: datetime | None
