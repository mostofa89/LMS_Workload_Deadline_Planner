"""Task boards for the web pages (feature 19): what comes in and what goes out."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import Field

from app.views.ui_schemas import UIAwareModel, UIModel

KanbanColumn = Literal["todo", "in_progress", "under_review", "completed"]
Priority = Literal["critical", "high", "medium", "low"]


class ChecklistItem(UIModel):
    text: str = Field(min_length=1, max_length=200)
    done: bool = False


class CardIn(UIAwareModel):
    project_id: uuid.UUID
    column: KanbanColumn = "todo"
    title: str = Field(min_length=1, max_length=200)
    description: str = Field("", max_length=10000)
    assignee_id: uuid.UUID | None = None
    due_date: datetime | None = None
    estimated_hours: float = Field(0, ge=0, le=200)
    priority: Priority = "medium"
    labels: list[str] = Field(default_factory=list, max_length=10)
    checklist: list[ChecklistItem] = Field(default_factory=list, max_length=50)


class CardPatch(UIAwareModel):
    title: str | None = Field(None, min_length=1, max_length=200)
    description: str | None = Field(None, max_length=10000)
    assignee_id: uuid.UUID | None = None
    due_date: datetime | None = None
    estimated_hours: float | None = Field(None, ge=0, le=200)
    priority: Priority | None = None
    labels: list[str] | None = Field(None, max_length=10)
    checklist: list[ChecklistItem] | None = Field(None, max_length=50)
    column: KanbanColumn | None = None
    comment: str | None = Field(None, max_length=5000)


class ColumnIn(UIModel):
    column: KanbanColumn


class ProjectRolesIn(UIModel):
    role_requirements: list[str] = Field(default_factory=list, max_length=20)
    member_roles: dict[uuid.UUID, str] = Field(default_factory=dict)
