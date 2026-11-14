"""Routes for analytics, risk overviews and report exports."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Response
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.controllers import (
    data_types,
    queries,
)
from app.controllers.constants import METRICS
from app.controllers.domains import (
    advising,
    analytics,
    balancing,
    reports,
)
from app.controllers.permissions import (
    Principal,
)
from app.controllers.services.tasks import enqueue
from app.database import get_db
from app.models.models import (
    ReportExport,
    ReportSchedule,
)
from app.security import get_principal, require, require_any
from app.utils import (
    NotFound,
)
from app.views.dependencies import (
    filter_params,
)
from app.views.schemas import (
    ReportIn,
    ReportOut,
    ScheduleIn,
    ScheduleOut,
)

# Feature F21 / FR-21 — Submission and Progress Analytics (Owner: Member 4)
# Feature F22 / FR-22 — At-Risk Student Early Warning (Owner: Member 4)
# Feature F23 / FR-23 — Report Export (Owner: Member 4)
# Controllers + views: metric definitions, overview, risk lists, advisor
# view, report exports (audited) and scheduled reports.
router = APIRouter(tags=["analytics"])


# Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)
@router.get("/analytics/department-workload")
def dept_workload(
    f: data_types.Filters = Depends(filter_params),
    p: Principal = Depends(require("workload.read")),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    f.validate()
    return balancing.department_workload(db, p, f)


# Feature F21 / FR-21 — Submission and Progress Analytics (Owner: Member 4)
@router.get("/analytics/metrics")
def metric_definitions(_: Principal = Depends(get_principal)) -> list[dict[str, str]]:
    return [m.as_dict() for m in METRICS.values()]


# Feature F21 / FR-21 — Submission and Progress Analytics (Owner: Member 4)
@router.get("/analytics/overview")
def overview(
    f: data_types.Filters = Depends(filter_params),
    p: Principal = Depends(require("analytics.read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return analytics.analytics_overview(db, p, f)


# Feature F22 / FR-22 — At-Risk Student Early Warning (Owner: Member 4)
@router.get("/analytics/risk")
def risk(
    f: data_types.Filters = Depends(filter_params),
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    out = analytics.risk_list_audited(db, p, f)
    db.commit()
    return out


# Feature F23 / FR-23 — Report Export (Owner: Member 4)
@router.post("/reports", response_model=ReportOut, status_code=202)
def create_report(
    body: ReportIn,
    p: Principal = Depends(require_any("report.export", "report.export_student")),
    db: Session = Depends(get_db),
) -> ReportOut:
    ex = reports.request_report(db, p, body)
    db.commit()

    enqueue("app.worker.generate_report", str(ex.id))
    db.refresh(ex)
    return ReportOut.model_validate(ex, from_attributes=True)


# Feature F23 / FR-23 — Report Export (Owner: Member 4)
@router.get("/reports", response_model=list[ReportOut])
def my_reports(
    p: Principal = Depends(require_any("report.export", "report.export_student")), db: Session = Depends(get_db)
) -> list[ReportOut]:
    return [ReportOut.model_validate(r, from_attributes=True) for r in queries.my_report_exports(db, p)]


# Feature F23 / FR-23 — Report Export (Owner: Member 4)
@router.get("/reports/students")
def report_students(
    p: Principal = Depends(require_any("report.export", "report.export_student")), db: Session = Depends(get_db)
) -> list[dict[str, Any]]:
    """F23 — students the caller may export a progress report for."""
    return reports.exportable_students(db, p)


# Feature F23 / FR-23 — Report Export (Owner: Member 4)
@router.get("/reports/{rid}", response_model=ReportOut)
def report_status(rid: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> ReportOut:
    ex = db.get(ReportExport, rid)
    if ex is None or ex.requested_by != p.id:
        raise NotFound()
    return ReportOut.model_validate(ex, from_attributes=True)


# Feature F23 / FR-23 — Report Export (Owner: Member 4)
@router.get("/reports/{rid}/download")
def analytics_download(
    rid: uuid.UUID,
    p: Principal = Depends(require_any("report.export", "report.export_student")),
    db: Session = Depends(get_db),
) -> Response:
    ex, path = reports.report_for_download(db, p, rid)
    db.commit()
    media = (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        if ex.file_format == "xlsx"
        else "application/pdf"
    )
    return FileResponse(path, media_type=media, filename=f"{ex.kind}.{ex.file_format}")


# Feature F23 / FR-23 — Report Export (Owner: Member 4)
@router.post("/report-schedules", response_model=ScheduleOut, status_code=201)
def create_schedule(
    body: ScheduleIn, p: Principal = Depends(require("report.export")), db: Session = Depends(get_db)
) -> ScheduleOut:
    sched = reports.create_report_schedule(db, p, body)
    db.commit()
    return ScheduleOut.model_validate(sched, from_attributes=True)


# Feature F23 / FR-23 — Report Export (Owner: Member 4)
@router.get("/report-schedules", response_model=list[ScheduleOut])
def schedules(p: Principal = Depends(require("report.export")), db: Session = Depends(get_db)) -> list[ScheduleOut]:
    return [ScheduleOut.model_validate(s, from_attributes=True) for s in queries.my_report_schedules(db, p)]


# Feature F23 / FR-23 — Report Export (Owner: Member 4)
@router.delete("/report-schedules/{sid}", status_code=204)
def delete_schedule(
    sid: uuid.UUID, p: Principal = Depends(require("report.export")), db: Session = Depends(get_db)
) -> Response:
    s = db.get(ReportSchedule, sid)
    if s is None or s.owner_id != p.id:
        raise NotFound()
    s.active = False
    db.commit()
    return Response(status_code=204)


# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
@router.get("/advisor/students")
def advisor_students(
    p: Principal = Depends(require("student.read_assigned")), db: Session = Depends(get_db)
) -> list[dict[str, Any]]:
    out = advising.advisor_students(db, p)
    db.commit()
    return out
