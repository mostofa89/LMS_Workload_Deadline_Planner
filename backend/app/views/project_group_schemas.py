"""Groups for a group project (feature 19): what comes in and what goes out."""

from __future__ import annotations

import uuid

from pydantic import Field

from app.views.ui_schemas import UIModel


class GroupAssignIn(UIModel):
    group_size: int = Field(ge=2, le=10)


class GroupMoveIn(UIModel):
    student_id: uuid.UUID
    board_id: uuid.UUID
