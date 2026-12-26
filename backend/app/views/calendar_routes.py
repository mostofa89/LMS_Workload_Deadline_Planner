"""F06 unified calendar and iCalendar download."""

from typing import Any

from fastapi import Depends, Response
from sqlalchemy.orm import Session

from app.controllers import calendar
from app.controllers.course_access import Principal
from app.database import get_db
from app.views.course_routes import course_caller


def calendar_events(p: Principal = Depends(course_caller), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    return calendar.calendar_events(db, p)


def calendar_ics(p: Principal = Depends(course_caller), db: Session = Depends(get_db)) -> Response:
    return Response(
        calendar.calendar_ics(db, p).encode(),
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="deadlines.ics"'},
    )
