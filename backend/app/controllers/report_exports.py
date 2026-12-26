"""Reports as Excel or PDF files, built in the background (feature 23)."""

from __future__ import annotations

import io
import logging
import uuid
from datetime import date, datetime
from typing import Any
from xml.sax.saxutils import escape

from openpyxl import Workbook
from openpyxl.styles import Font
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import database
from app.controllers.analytics_data import AnalyticsScope, due_items, scoped_sections
from app.controllers.course_access import Principal, principal_of
from app.controllers.course_queries import audit
from app.controllers.deadline_checks import clash_settings
from app.controllers.exceptions import NotFound, PermissionDenied, ValidationFailed
from app.controllers.formatting import is_major, zone
from app.controllers.queries import (
    institution_timezone,
    join_section_course,
    load_users,
    student_work_items,
    user_names,
)
from app.controllers.risk import risk_for_students, risk_population
from app.controllers.student_access import advisor_level, can_export_student, guardian_fields
from app.controllers.submissions import load_bytes, store_bytes
from app.controllers.workload import local_midnight
from app.database import utcnow
from app.models import (
    AdvisorAssignment,
    Assessment,
    Course,
    ExtensionRequest,
    GuardianLink,
    ReportExport,
    Section,
    TimeEntry,
    User,
)

log = logging.getLogger("app.reports")
# What the numbers mean, for the second sheet of the Excel file: metric, formula, denominator, what is left out.
NOT_COUNTED = "Canceled, draft and scheduled assessments; dropped enrollments; items not yet due"
DUE_ITEMS = "Due items: enrolled student x published assessment, effective due date in period and passed"
METRICS = [
    ("On time", "on_time / due_items", DUE_ITEMS, NOT_COUNTED),
    ("Late", "late / due_items", DUE_ITEMS, NOT_COUNTED),
    ("Missing", "missing / due_items", DUE_ITEMS, NOT_COUNTED),
    ("Grade distribution", "count of adjusted_score / max_marks in letter bands", "Graded submissions", NOT_COUNTED),
    ("Estimated vs actual effort", "sum of logged hours vs estimates per week", "Estimated hours", NOT_COUNTED),
]

# Report kind -> capability the requester needs in scope.
REPORT_REQUIRED_CAP = {
    "workload": "analytics.read",
    "deadlines": "analytics.read",
    "extension_history": "extension.read",
    "late_submissions": "submission.read",
    "risk_list": "risk.read",
    "department_workload": "analytics.read",
    "student_progress": "report.export_student",
}


def to_xlsx(title: str, columns: list[str], rows: list[list[Any]], meta: dict[str, Any]) -> bytes:
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Report"
    ws.append(columns)
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for row in rows:
        ws.append(row)
        for cell in ws[ws.max_row]:
            if cell.data_type == "f":  # a title that starts with "=" stays text
                cell.data_type = "s"
    ws.freeze_panes = "A2"
    about = wb.create_sheet("About")
    about.append(["Report", title])
    for key, value in meta.items():
        about.append([key, str(value)])
    about.append([])
    about.append(["Metric", "Formula", "Denominator", "Exclusions"])
    for metric in METRICS:
        about.append(metric)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def to_pdf(title: str, columns: list[str], rows: list[list[Any]], meta: dict[str, Any]) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), title=title)
    styles = getSampleStyleSheet()
    story: list[Any] = [Paragraph(title, styles["Title"])]
    story += [Paragraph(f"<b>{k}</b>: {escape(str(v))}", styles["Normal"]) for k, v in meta.items()]
    story.append(Spacer(1, 12))
    table = Table([columns] + [[str(c) for c in r] for r in rows[:2000]], repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8ECEA")),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#C9CFCB")),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
            ]
        )
    )
    story.append(table)
    if len(rows) > 2000:
        story.append(
            Paragraph("Only the first 2,000 rows are shown. Use the Excel export for all rows.", styles["Italic"])
        )
    doc.build(story)
    return buf.getvalue()


REPORT_MEDIA = {"xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "pdf": "application/pdf"}


def _report_row(r: ReportExport) -> dict[str, Any]:
    return {
        "id": r.id,
        "kind": r.kind,
        "file_format": r.file_format,
        "status": r.status,
        "row_count": r.row_count,
        "error": r.error,
        "created_at": r.created_at,
        "finished_at": r.finished_at,
    }


def _require_report_access(db: Session, p: Principal, kind: str, student_id: uuid.UUID | None) -> None:
    if kind == "student_progress":
        if student_id is None:
            raise ValidationFailed("Choose a student for this report.", code="STUDENT_REQUIRED")
        if not can_export_student(db, p, student_id):
            raise PermissionDenied("You don't have access to this student's report.")
    elif not (p.holds(REPORT_REQUIRED_CAP[kind]) or (kind == "risk_list" and p.holds("student.read_assigned"))):
        raise PermissionDenied("You don't have access to this report.")


def my_reports(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.need("report.export", "report.export_student")
    rows = db.scalars(
        select(ReportExport).where(ReportExport.requested_by == p.id).order_by(ReportExport.created_at.desc()).limit(50)
    )
    return [_report_row(r) for r in rows]


def request_report(db: Session, p: Principal, kind: str, file_format: str, scope: AnalyticsScope) -> dict[str, Any]:
    """Record an export request (audited). The file is built right after the request commits (`build_report`)."""
    p.need("report.export", "report.export_student")
    _require_report_access(db, p, kind, scope.student_id)
    scope.check()
    filters = {
        "date_from": scope.date_from.isoformat(),
        "date_to": scope.date_to.isoformat(),
        "section_id": str(scope.section_id) if scope.section_id else None,
        "student_id": str(scope.student_id) if scope.student_id else None,
    }
    export = ReportExport(requested_by=p.id, kind=kind, file_format=file_format, filters=filters)
    db.add(export)
    db.flush()
    audit(
        db,
        p,
        "export.report_requested",
        "export",
        f"{kind} report requested",
        target_type="report",
        target_id=export.id,
        meta={"format": file_format, "filters": filters},
    )
    return _report_row(export)


def build_report(db: Session, export_id: uuid.UUID) -> None:
    """Build the file for a queued export. Access is re-checked as the requester; failures are recorded on the row."""
    export = db.scalar(select(ReportExport).where(ReportExport.id == export_id).with_for_update(skip_locked=True))
    if export is None or export.status != "queued":
        return
    user = db.get(User, export.requested_by)
    assert user is not None
    p = principal_of(db, user)
    try:
        f = export.filters
        scope = AnalyticsScope(
            date.fromisoformat(f["date_from"]),
            date.fromisoformat(f["date_to"]),
            uuid.UUID(f["section_id"]) if f.get("section_id") else None,
            uuid.UUID(f["student_id"]) if f.get("student_id") else None,
        )
        _require_report_access(db, p, export.kind, scope.student_id)
        columns, rows, meta = _report_rows(db, p, export.kind, scope)
        meta = {
            "Generated (UTC)": utcnow().strftime("%Y-%m-%d %H:%M"),
            "Period": f"{scope.date_from} to {scope.date_to}",
            **meta,
        }
        title = export.kind.replace("_", " ").capitalize() + " report"
        data = (
            to_xlsx(title, columns, rows, meta) if export.file_format == "xlsx" else to_pdf(title, columns, rows, meta)
        )
        export.status, export.storage_key, export.row_count = "ready", store_bytes(data), len(rows)
    except PermissionDenied:
        export.status, export.error = "failed", "Access no longer permitted"
    except Exception as exc:  # noqa: BLE001 - recorded on the export; the requester sees it in the list
        log.exception("report_generation_failed", extra={"export_id": str(export_id), "kind": export.kind})
        export.status, export.error = "failed", f"{type(exc).__name__}: {exc}"[:300]
    export.finished_at = utcnow()
    db.flush()


def _fmt(value: datetime | None) -> str:
    return value.strftime("%Y-%m-%d %H:%M") if value else ""


def _report_rows(
    db: Session, p: Principal, kind: str, scope: AnalyticsScope
) -> tuple[list[str], list[list[Any]], dict[str, Any]]:
    if kind == "student_progress":
        return _progress_rows(db, p, scope)
    if kind in ("workload", "department_workload"):
        sections = scoped_sections(db, p, "workload.read", scope.section_id) or scoped_sections(
            db, p, "analytics.read", scope.section_id
        )
        tz = zone(institution_timezone(db, p.institution_id))
        min_weight, major_kinds, _, _ = clash_settings(db, p.institution_id)
        totals: dict[str, list[Any]] = {}
        for code, title, kind_, weight, hours in db.execute(
            select(Course.code, Course.title, Assessment.kind, Assessment.weight, Assessment.estimated_effort_hours)
            .join(Section, Section.course_id == Course.id)
            .join(Assessment, Assessment.section_id == Section.id)
            .where(
                Section.id.in_(sections),
                Assessment.state == "published",
                Assessment.canceled_at.is_(None),
                Assessment.due_at >= local_midnight(scope.date_from, tz),
                Assessment.due_at < local_midnight(scope.date_to, tz),
            )
        ):
            row = totals.setdefault(code, [code, title, 0, 0, 0.0])
            row[2] += 1
            row[3] += 1 if is_major(kind_, float(weight), min_weight, major_kinds) else 0
            row[4] = round(row[4] + hours, 2)
        rows = sorted(totals.values(), key=lambda r: -r[4])
        return ["Course", "Title", "Assessments", "Major", "Estimated hours"], rows, {"Rows": len(rows)}
    if kind == "deadlines":
        sections = scoped_sections(db, p, "analytics.read", scope.section_id)
        found = db.execute(
            join_section_course(
                select(
                    Course.code,
                    Assessment.title,
                    Assessment.kind,
                    Assessment.due_at,
                    Assessment.weight,
                    Assessment.estimated_effort_hours,
                    Assessment.state,
                )
            )
            .where(Section.id.in_(sections), Assessment.canceled_at.is_(None))
            .order_by(Assessment.due_at)
        ).all()
        return (
            ["Course", "Assessment", "Type", "Due (UTC)", "Weight %", "Estimated hours", "State"],
            [[c, t, k, _fmt(d), float(w), e, s] for c, t, k, d, w, e, s in found],
            {"Rows": len(found)},
        )
    if kind == "extension_history":  # reasons are excluded on purpose (data minimisation)
        sections = scoped_sections(db, p, "extension.read", scope.section_id)
        found = db.execute(
            join_section_course(
                select(
                    Course.code,
                    Assessment.title,
                    User.full_name,
                    ExtensionRequest.status,
                    ExtensionRequest.original_due_at,
                    ExtensionRequest.requested_due_at,
                    ExtensionRequest.approved_due_at,
                    ExtensionRequest.created_at,
                    ExtensionRequest.reviewed_at,
                ).join(Assessment, Assessment.id == ExtensionRequest.assessment_id)
            )
            .join(User, User.id == ExtensionRequest.student_id)
            .where(Section.id.in_(sections))
            .order_by(ExtensionRequest.created_at)
        ).all()
        return (
            [
                "Course",
                "Assessment",
                "Student",
                "Status",
                "Original due",
                "Requested",
                "Approved",
                "Requested at",
                "Decided at",
            ],
            [[c, t, n, s, _fmt(o), _fmt(r), _fmt(a), _fmt(cr), _fmt(de)] for c, t, n, s, o, r, a, cr, de in found],
            {"Rows": len(found)},
        )
    if kind == "late_submissions":
        items = [
            r
            for r in due_items(db, p, scope, scoped_sections(db, p, "submission.read", scope.section_id))
            if r["status"] == "late"
        ]
        names = user_names(db, {r["student_id"] for r in items})
        return (
            ["Course", "Assessment", "Student", "Effective due", "Submitted"],
            [
                [
                    r["course_code"],
                    r["assessment"],
                    names.get(r["student_id"], ""),
                    _fmt(r["effective_due_at"]),
                    _fmt(r["submitted_at"]),
                ]
                for r in items
            ],
            {"Rows": len(items)},
        )
    # risk_list
    students = risk_population(db, p)
    risks = risk_for_students(db, students)
    rows = [
        [
            s.full_name,
            risks[s.id]["level"],
            "; ".join(x["text"] for x in risks[s.id]["reasons"]),
            " ".join(risks[s.id]["support_actions"]),
        ]
        for s in sorted(students, key=lambda u: u.full_name)
        if risks[s.id]["level"] != "none"
    ]
    return (
        ["Student", "Level", "Reasons", "Suggested support"],
        rows,
        {"Rows": len(rows), "Note": "Rule-based indicators for human review only."},
    )


def _progress_rows(
    db: Session, p: Principal, scope: AnalyticsScope
) -> tuple[list[str], list[list[Any]], dict[str, Any]]:
    """One student's progress. Guardians see only the fields their link permits and never study logs."""
    assert scope.student_id is not None
    student = db.get(User, scope.student_id)
    assert student is not None
    shared = guardian_fields(db, p, student.id)
    is_guardian = bool(shared) and advisor_level(db, p, student.id) is None and not p.holds("report.export")
    if is_guardian and "deadlines" not in (shared or set()):
        raise PermissionDenied("The student hasn't shared deadlines with you.")
    tz = zone(student.timezone)
    start, end, now = local_midnight(scope.date_from, tz), local_midnight(scope.date_to, tz), utcnow()
    items = [
        i
        for i in student_work_items(db, [student], start, end)[student.id]
        if i.source == "assessment" and i.due_at < end
    ]
    logged: dict[Any, float] = {}
    if not is_guardian:
        logged = {
            aid: (secs or 0) / 3600
            for aid, secs in db.execute(
                select(TimeEntry.assessment_id, func.sum(TimeEntry.accumulated_seconds))
                .where(TimeEntry.student_id == student.id, TimeEntry.state == "stopped")
                .group_by(TimeEntry.assessment_id)
            )
        }
    show_status = not is_guardian or "submission_status" in (shared or set())
    columns = (
        ["Course", "Assessment", "Type", "Due"]
        + (["Status"] if show_status else [])
        + ([] if is_guardian else ["Estimated hours", "Logged hours"])
    )
    rows = []
    for it in sorted(items, key=lambda i: i.due_at):
        row: list[Any] = [it.course_code, it.title, it.kind, it.due_at.astimezone(tz).strftime("%Y-%m-%d %H:%M")]
        if show_status:
            row.append("Submitted" if it.submitted else "Missing" if it.due_at < now else "Upcoming")
        if not is_guardian:
            row += [round(float(it.effort_hours or 0), 1), round(logged.get(it.id, 0.0), 1)]
        rows.append(row)
    audit(
        db,
        p,
        "read.student_progress_report",
        "read",
        "Student progress report built",
        target_type="user",
        target_id=student.id,
    )
    return columns, rows, {"Rows": len(rows), "Student": student.full_name}


def report_students(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Advisees and linked students the caller may export a progress report for."""
    p.need("report.export", "report.export_student")
    ids: set[uuid.UUID] = set()
    if p.holds("report.export_student"):
        ids |= set(
            db.scalars(
                select(AdvisorAssignment.student_id).where(
                    AdvisorAssignment.advisor_id == p.id, AdvisorAssignment.active.is_(True)
                )
            )
        )
        ids |= set(
            db.scalars(
                select(GuardianLink.student_id).where(GuardianLink.guardian_id == p.id, GuardianLink.status == "active")
            )
        )
    users = load_users(db, [i for i in ids if can_export_student(db, p, i)])
    return sorted(
        ({"id": str(u.id), "name": u.full_name, "studentId": u.external_id or ""} for u in users.values()),
        key=lambda x: x["name"],
    )


def download_report(db: Session, p: Principal, report_id: uuid.UUID) -> tuple[str, str, bytes]:
    """The caller's own finished report (download audited): (filename, media type, bytes)."""
    p.need("report.export", "report.export_student")
    export = db.get(ReportExport, report_id)
    if export is None or export.requested_by != p.id or export.status != "ready" or not export.storage_key:
        raise NotFound()
    try:
        data = load_bytes(export.storage_key)
    except FileNotFoundError as exc:
        raise NotFound("The report file has expired. Generate it again.") from exc
    audit(
        db,
        p,
        "export.report_downloaded",
        "export",
        f"{export.kind} report downloaded",
        target_type="report",
        target_id=export.id,
    )
    return f"{export.kind}.{export.file_format}", REPORT_MEDIA[export.file_format], data


def build_report_in_background(export_id: uuid.UUID) -> None:
    """Runs after the request that asked for the report was saved. The worker builds any that were left behind."""
    with database.SessionLocal() as db:
        build_report(db, export_id)
        db.commit()
