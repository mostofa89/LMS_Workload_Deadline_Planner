
from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.controllers.helpers.access import can_view
from app.controllers.helpers.queries import get_board
from app.controllers.permissions import Principal