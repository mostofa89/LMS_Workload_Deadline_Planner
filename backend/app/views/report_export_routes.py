"""Reports as files (feature 23)"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import BackgroundTasks, Depends, Response
from sqlalchemy.orm import Session

from app.controllers import report_exports as c
from app.controllers.analytics_data import AnalyticsScope
from app.controllers.course_access import Principal
from app.database import get_db
from app.views import report_export_schemas as schemas
from app.views.course_routes import course_caller
from app.views.helpers import attachment

Json = dict[str, Any]
P = Depends(course_caller)
DB = Depends(get_db)


def reports(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.my_reports(db, p)


def request_report(body: schemas.ReportIn, background: BackgroundTasks, p: Principal = P, db: Session = DB) -> Json:
    scope = AnalyticsScope(body.date_from, body.date_to, body.section_id, body.student_id)
    out = c.request_report(db, p, body.kind, body.file_format, scope)
    db.commit()
    background.add_task(c.build_report_in_background, out["id"])
    return out


def report_students(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.report_students(db, p)


def download_report(report_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Response:
    filename, media_type, data = c.download_report(db, p, report_id)
    db.commit()  # the download is audited
    return attachment(data, filename, media_type)
