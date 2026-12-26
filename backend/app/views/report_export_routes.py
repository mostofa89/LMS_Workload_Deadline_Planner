"""Reports as files (feature 23)"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, Response
from sqlalchemy.orm import Session

from app.controllers import report_exports as c
from app.controllers.analytics_data import AnalyticsScope
from app.controllers.course_access import Principal
from app.database import get_db
from app.views import report_export_schemas as schemas
from app.views.academic_routes import AcademicRoute
from app.views.course_routes import course_caller
from app.views.helpers import attachment

router = APIRouter(route_class=AcademicRoute)
Json = dict[str, Any]
P = Depends(course_caller)
DB = Depends(get_db)


@router.get("/reports", response_model=list[schemas.ReportOut], tags=["F23 reports"])
def reports(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.my_reports(db, p)


@router.post("/reports", response_model=schemas.ReportOut, status_code=202, tags=["F23 reports"])
def request_report(body: schemas.ReportIn, background: BackgroundTasks, p: Principal = P, db: Session = DB) -> Json:
    scope = AnalyticsScope(body.date_from, body.date_to, body.section_id, body.student_id)
    out = c.request_report(db, p, body.kind, body.file_format, scope)
    db.commit()
    background.add_task(c.build_report_in_background, out["id"])
    return out


@router.get("/reports/students", tags=["F23 reports"])
def report_students(p: Principal = P, db: Session = DB) -> list[Json]:
    return c.report_students(db, p)


@router.get("/reports/{report_id}/download", tags=["F23 reports"])
def download_report(report_id: uuid.UUID, p: Principal = P, db: Session = DB) -> Response:
    filename, media_type, data = c.download_report(db, p, report_id)
    db.commit()  # the download is audited
    return attachment(data, filename, media_type)
