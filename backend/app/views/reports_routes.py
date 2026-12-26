"""HTTP endpoints for F23"""

from __future__ import annotations

import io
import uuid
from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.controllers import reports
from app.database import get_db
from app.views.helpers import get_principal
from app.views.schemas import Principal

reports_router = APIRouter(prefix="/reports", tags=["F23 report exports"])

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PDF_MIME = "application/pdf"


@reports_router.get("/workload.xlsx")
def download_workload_xlsx(
    student_id: uuid.UUID | None = Query(default=None),
    db: Session = Depends(get_db),
    p: Principal = Depends(get_principal),
):
    data, filename = reports.build_student_workload_xlsx(db, student_id, p)
    return StreamingResponse(
        io.BytesIO(data),
        media_type=XLSX_MIME,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@reports_router.get("/workload.pdf")
def download_workload_pdf(
    student_id: uuid.UUID | None = Query(default=None),
    db: Session = Depends(get_db),
    p: Principal = Depends(get_principal),
):
    data, filename = reports.build_student_workload_pdf(db, student_id, p)
    return StreamingResponse(
        io.BytesIO(data),
        media_type=PDF_MIME,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@reports_router.get("/sections/{section_id}/submissions.xlsx")
def download_section_submissions_xlsx(
    section_id: uuid.UUID,
    db: Session = Depends(get_db),
    p: Principal = Depends(get_principal),
):
    data, filename = reports.build_section_submissions_xlsx(db, section_id, p)
    return StreamingResponse(
        io.BytesIO(data),
        media_type=XLSX_MIME,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
