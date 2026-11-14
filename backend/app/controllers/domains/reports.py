"""Report export (F23): building, rendering and scheduling exports."""

# PDF and Excel report generation. Rows come from the same analytics service
# functions the dashboards use, so exported numbers match on-screen numbers.

from __future__ import annotations

import logging
import uuid
from collections import defaultdict
from datetime import datetime, time
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.controllers.constants import (
    REQUIRED_CAP,
)
from app.controllers.controllers import record
from app.controllers.data_types import Filters
from app.controllers.domains.analytics import due_items, risk_list
from app.controllers.domains.balancing import department_workload
from app.controllers.formatting import (
    to_pdf,
    to_xlsx,
)
from app.controllers.permissions import (
    Principal,
    advisor_level,
    can_export_student,
    guardian_fields,
    load_principal,
)
from app.controllers.queries import (
    join_section_course,
    scoped_sections,
    student_items,
)
from app.models.models import (
    AdvisorAssignment,
    Assessment,
    Course,
    ExtensionRequest,
    GuardianLink,
    ReportExport,
    ReportSchedule,
    Section,
    TimeEntry,
    User,
)
from app.utils import (
    NotFound,
    PermissionDenied,
    ValidationFailed,
    utcnow,
)

log = logging.getLogger(__name__)


# Feature F23 / FR-23 — Report Export (Owner: Member 4)
def build_rows(db: Session, p: Principal, kind: str, f: Filters) -> tuple[list[str], list[list[Any]], dict[str, Any]]:
    if kind == "student_progress":  # F23: authorization is per student (advisee / linked / staff in scope)
        f.validate()
        return progress_rows(db, p, f)
    cap = REQUIRED_CAP[kind]
    if not (p.has(cap) or (kind == "risk_list" and p.has("student.read_assigned"))):
        raise PermissionDenied("You don't have access to this report.")
    f.validate()
    if kind in ("workload", "department_workload"):
        data = department_workload(db, p, f)
        return (
            ["Course", "Title", "Assessments", "Major", "Estimated hours"],
            [[d["course_code"], d["course_title"], d["assessments"], d["major"], d["estimated_hours"]] for d in data],
            {"rows": len(data)},
        )
    if kind == "deadlines":
        sections = scoped_sections(db, p, f)
        rows = (
            db.execute(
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
            if sections
            else []
        )
        return (
            ["Course", "Assessment", "Type", "Due (UTC)", "Weight %", "Estimated hours", "State"],
            [[c, t, k, d.strftime("%Y-%m-%d %H:%M"), float(w), e, s] for c, t, k, d, w, e, s in rows],
            {"rows": len(rows)},
        )
    if kind == "extension_history":
        sections = scoped_sections(db, p, f, cap="extension.read")
        ext_rows = (
            db.execute(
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
                        ExtensionRequest.decided_at,
                    ).join(Assessment, Assessment.id == ExtensionRequest.assessment_id)
                )
                .join(User, User.id == ExtensionRequest.student_id)
                .where(Section.id.in_(sections))
                .order_by(ExtensionRequest.created_at)
            ).all()
            if sections
            else []
        )

        def fmt(d: datetime | None) -> str:
            return d.strftime("%Y-%m-%d %H:%M") if d else ""

        # Reasons are deliberately excluded (data minimization).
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
            [[c, t, n, s, fmt(o), fmt(r), fmt(a), fmt(cr), fmt(de)] for c, t, n, s, o, r, a, cr, de in ext_rows],
            {"rows": len(ext_rows)},
        )
    if kind == "late_submissions":
        f.status = "late"
        allowed = set(scoped_sections(db, p, f, cap="submission.read"))
        items = [r for r in due_items(db, p, f) if r["section_id"] in allowed]
        names = (
            {u.id: u.full_name for u in db.scalars(select(User).where(User.id.in_({r["student_id"] for r in items})))}
            if items
            else {}
        )
        return (
            ["Course", "Section", "Assessment", "Student", "Effective due", "Submitted"],
            [
                [
                    r["course_code"],
                    r["section_code"],
                    r["assessment"],
                    names.get(r["student_id"], ""),
                    r["effective_due_at"].strftime("%Y-%m-%d %H:%M"),
                    r["submitted_at"].strftime("%Y-%m-%d %H:%M"),
                ]
                for r in items
            ],
            {"rows": len(items)},
        )
    if kind == "risk_list":
        risk = risk_list(db, p, f)
        return (
            ["Student", "Level", "Reasons", "Suggested support"],
            [
                [
                    s["student_name"],
                    s["level"],
                    "; ".join(x["text"] for x in s["reasons"]),
                    " ".join(s["support_actions"]),
                ]
                for s in risk["students"]
            ],
            {"rows": len(risk["students"]), "disclaimer": risk["disclaimer"]},
        )
    raise PermissionDenied("Unknown report.")


# Feature F23 / FR-23 — Report Export (Owner: Member 4)
def generate(db: Session, export_id: uuid.UUID) -> ReportExport:
    """Job body. Idempotent: a ready export is not regenerated."""
    ex = db.get(ReportExport, export_id)
    assert ex is not None
    if ex.status == "ready":
        return ex
    user = db.get(User, ex.requested_by)
    assert user is not None
    p = load_principal(db, user, None)  # authorization re-checked inside the job
    try:
        fl = {k: v for k, v in ex.filters.items() if v is not None}
        f = Filters(
            **{
                **fl,
                "date_from": datetime.fromisoformat(fl["date_from"]).date(),
                "date_to": datetime.fromisoformat(fl["date_to"]).date(),
                **{k: uuid.UUID(v) for k, v in fl.items() if k.endswith("_id")},
            }
        )
        cols, rows, meta = build_rows(db, p, ex.kind, f)
        meta = {"Generated (UTC)": utcnow().strftime("%Y-%m-%d %H:%M"), "Filters": ex.filters, **meta}
        title = ex.kind.replace("_", " ").capitalize() + " report"
        data = to_xlsx(title, cols, rows, meta) if ex.file_format == "xlsx" else to_pdf(title, cols, rows, meta)
        root = Path(get_settings().report_dir)
        root.mkdir(parents=True, exist_ok=True)
        key = f"{ex.id.hex}.{ex.file_format}"
        (root / key).write_bytes(data)
        ex.status, ex.storage_key, ex.row_count, ex.finished_at = "ready", key, len(rows), utcnow()
    except PermissionDenied:
        ex.status, ex.error, ex.finished_at = "failed", "Access no longer permitted", utcnow()
    except Exception as exc:
        log.exception("report_generation_failed", extra={"export_id": str(export_id), "kind": ex.kind})
        ex.status = "failed"
        ex.error = f"{type(exc).__name__}: {exc}"[:500]
        ex.finished_at = utcnow()
    db.flush()
    return ex


# Feature F23 / FR-23 — Report Export (Owner: Member 4)
def request_report(db: Session, p: Principal, body: Any) -> ReportExport:
    """Validates scope and filters, records the export request (audited). The caller commits and queues it."""
    if body.kind == "student_progress":  # F23
        if body.student_id is None:
            raise ValidationFailed("Choose a student for this report.", code="STUDENT_REQUIRED")
        if not can_export_student(db, p, body.student_id):
            raise PermissionDenied("You don't have access to this student's report.")
    elif not (p.has(REQUIRED_CAP[body.kind]) or (body.kind == "risk_list" and p.has("student.read_assigned"))):
        raise PermissionDenied("You don't have access to this report.")
    f = Filters(
        body.date_from,
        body.date_to,
        body.term_id,
        body.department_id,
        body.course_id,
        body.section_id,
        body.cohort_id,
        body.assessment_type,
        student_id=getattr(body, "student_id", None),
    )
    f.validate()
    ex = ReportExport(requested_by=p.id, kind=body.kind, file_format=body.file_format, filters=f.as_dict())
    db.add(ex)
    db.flush()
    record(
        db,
        "export.report_requested",
        category="export",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="report",
        target_id=ex.id,
        ip=p.ip,
        summary=f"{body.kind} report requested",
        meta={"format": body.file_format, "filters": f.as_dict()},
    )
    return ex


# Feature F23 / FR-23 — Report Export (Owner: Member 4)
def create_report_schedule(db: Session, p: Principal, body: Any) -> Any:
    """A recurring report for the caller (audited). Delivery by email is simulated unless SMTP is set."""

    if body.kind == "student_progress":
        raise ValidationFailed("Student progress reports are exported on demand, not scheduled.")
    if not p.has(REQUIRED_CAP[body.kind]):
        raise PermissionDenied("You don't have access to this report.")
    sched = ReportSchedule(
        owner_id=p.id,
        kind=body.kind,
        file_format=body.file_format,
        frequency=body.frequency,
        filters={
            "days": body.days,
            "department_id": str(body.department_id) if body.department_id else None,
            "course_id": str(body.course_id) if body.course_id else None,
            "section_id": str(body.section_id) if body.section_id else None,
        },
    )
    db.add(sched)
    record(
        db,
        "export.schedule_created",
        category="export",
        actor_id=p.id,
        institution_id=p.institution_id,
        ip=p.ip,
        summary=f"Scheduled {body.frequency} {body.kind} report",
    )
    return sched


# Feature F23 / FR-23 — Report Export (Owner: Member 4)
def report_for_download(db: Session, p: Principal, report_id: uuid.UUID) -> tuple[ReportExport, Path]:
    """The caller's own finished report file (audited download)."""
    ex = db.get(ReportExport, report_id)
    if ex is None or ex.requested_by != p.id or ex.status != "ready" or not ex.storage_key:
        raise NotFound()
    path = Path(get_settings().report_dir) / ex.storage_key
    if not path.exists():
        raise NotFound("The report file has expired. Generate it again.")
    record(
        db,
        "export.report_downloaded",
        category="export",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="report",
        target_id=ex.id,
        ip=p.ip,
        summary=f"{ex.kind} report downloaded",
    )
    return ex, path


# Feature F23 / FR-23 — Report Export (Owner: Member 4)
def progress_rows(db: Session, p: Principal, f: Filters) -> tuple[list[str], list[list[Any]], dict[str, Any]]:
    """F23 — rows of a student progress report. Guardians get only the fields their link permits and
    never study logs; advisors and staff also see estimated vs logged hours."""
    if f.student_id is None:
        raise ValidationFailed("Choose a student for this report.", code="STUDENT_REQUIRED")
    if not can_export_student(db, p, f.student_id):
        raise PermissionDenied("You don't have access to this student's report.")
    student = db.get(User, f.student_id)
    assert student is not None
    gfields = guardian_fields(db, p, f.student_id)
    is_guardian = bool(gfields) and advisor_level(db, p, f.student_id) is None and not p.has("report.export")
    tz = ZoneInfo(student.timezone or "UTC")
    start = datetime.combine(f.date_from, time.min, tz)
    end = datetime.combine(f.date_to, time.min, tz)
    now = utcnow()
    items = [it for it in student_items(db, student, start, end) if it.source == "assessment" and it.due_at < end]
    logged: dict[uuid.UUID | None, float] = defaultdict(float)
    if not is_guardian:
        for e in db.scalars(select(TimeEntry).where(TimeEntry.student_id == student.id, TimeEntry.state == "stopped")):
            logged[e.assessment_id] += (e.accumulated_seconds or 0) / 3600
    cols = ["Course", "Assessment", "Type", "Due"]
    show_status = not is_guardian or "submission_status" in (gfields or set())
    if show_status:
        cols.append("Status")
    if not is_guardian:
        cols += ["Estimated hours", "Logged hours"]
    rows: list[list[Any]] = []
    for it in sorted(items, key=lambda x: x.due_at):
        row: list[Any] = [it.course_code, it.title, it.kind, it.due_at.astimezone(tz).strftime("%Y-%m-%d %H:%M")]
        if show_status:
            row.append("Submitted" if it.submitted else ("Missing" if it.due_at < now else "Upcoming"))
        if not is_guardian:
            row += [round(float(it.effort_hours or 0), 1), round(logged.get(it.id, 0.0), 1)]
        rows.append(row)
    if is_guardian and "deadlines" not in (gfields or set()):
        raise PermissionDenied("The student hasn't shared deadlines with you.")
    record(
        db,
        "read.student_progress_report",
        category="read",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="user",
        target_id=student.id,
        ip=p.ip,
        summary="Student progress report built",
    )
    return cols, rows, {"rows": len(rows), "Student": student.full_name}


# Feature F23 / FR-23 — Report Export (Owner: Member 4)
def exportable_students(db: Session, p: Principal) -> list[dict[str, Any]]:
    """F23 — students the caller may export a progress report for (advisees with detail / linked)."""
    ids: set[uuid.UUID] = set()
    if p.has("report.export_student"):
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
    out = []
    for sid in ids:
        if can_export_student(db, p, sid):
            u = db.get(User, sid)
            if u is not None:
                out.append({"id": str(u.id), "name": u.full_name, "studentId": u.external_id or ""})
    return sorted(out, key=lambda x: x["name"])
