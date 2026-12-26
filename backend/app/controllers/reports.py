"""Report exporters (F23)"""

from __future__ import annotations

import io
import uuid
from datetime import datetime, timezone

from openpyxl import Workbook
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from sqlalchemy.orm import Session

from app.controllers import dashboard
from app.controllers.academics import section_teachers
from app.controllers.exceptions import NotFound, PermissionDenied
from app.models import Assessment, Enrollment, Section, Submission, User
from app.views.schemas import Principal

STAFF_ROLES = {"coordinator", "admin", "super_admin", "department_head"}  # besides the teachers of the section


def _role_keys(p: Principal) -> set[str]:
    roles = getattr(p, "roles", None) or getattr(p, "role_keys", None) or []
    return {r.lower() if isinstance(r, str) else str(getattr(r, "key", r)).lower() for r in roles}


def _require_section_staff(db: Session, section: Section, p: Principal) -> None:
    if not _role_keys(p) & STAFF_ROLES and p.id not in section_teachers(db, section, {"instructor"}):
        raise PermissionDenied("Only assigned staff can export section reports.")


def build_student_workload_xlsx(
    db: Session, student_id: uuid.UUID | None, p: Principal
) -> tuple[bytes, str]:
    dash = dashboard.get_personal_dashboard(db, student_id, p)

    wb = Workbook()
    ws_summary = wb.active
    ws_summary.title = "Summary"
    ws_summary.append(["Metric", "Value"])
    ws_summary.append(["Student ID", str(dash.student_id)])
    ws_summary.append(["Generated At (UTC)", datetime.now(timezone.utc).isoformat()])
    ws_summary.append(["Available Hours / Week", dash.available_hours_per_week])
    ws_summary.append(["Estimated Hours (Next 7d)", dash.estimated_hours_next_7_days])
    ws_summary.append(["Workload Level", dash.workload_level])
    ws_summary.append(["Completion %", dash.completion_percent])
    ws_summary.append(["Upcoming (7d)", dash.upcoming_7_days_count])
    ws_summary.append(["Overdue", dash.overdue_count])

    ws_deadlines = wb.create_sheet("Deadlines")
    ws_deadlines.append([
        "Bucket",
        "Course",
        "Title",
        "Type",
        "Effective Due (UTC)",
        "Class Due (UTC)",
        "Override",
        "Est. Hours",
        "Submitted",
    ])
    for item in dash.upcoming_deadlines:
        ws_deadlines.append([
            "upcoming_7d",
            item.course_code,
            item.title,
            item.assessment_type,
            item.effective_due_at.isoformat(),
            item.class_due_at.isoformat(),
            "yes" if item.has_override else "no",
            item.estimated_effort_hours,
            "yes" if item.submitted else "no",
        ])
    for item in dash.overdue_deadlines:
        ws_deadlines.append([
            "overdue",
            item.course_code,
            item.title,
            item.assessment_type,
            item.effective_due_at.isoformat(),
            item.class_due_at.isoformat(),
            "yes" if item.has_override else "no",
            item.estimated_effort_hours,
            "yes" if item.submitted else "no",
        ])

    ws_courses = wb.create_sheet("By Course")
    ws_courses.append([
        "Course Code",
        "Course Title",
        "Total Assessments",
        "Completed",
        "Est. Hours (7d)",
    ])
    for c in dash.by_course:
        ws_courses.append([
            c.course_code,
            c.course_title,
            c.total_assessments,
            c.completed_assessments,
            c.estimated_hours_next_7_days,
        ])

    buf = io.BytesIO()
    wb.save(buf)
    filename = f"workload-report-{dash.student_id}.xlsx"
    return buf.getvalue(), filename


def build_student_workload_pdf(
    db: Session, student_id: uuid.UUID | None, p: Principal
) -> tuple[bytes, str]:
    dash = dashboard.get_personal_dashboard(db, student_id, p)

    buf = io.BytesIO()
    pdf = canvas.Canvas(buf, pagesize=letter)
    _, height = letter
    y = height - 54

    def write_line(text: str, step: int = 16) -> None:
        nonlocal y
        if y < 54:
            pdf.showPage()
            y = height - 54
        pdf.drawString(54, y, text[:110])
        y -= step

    pdf.setFont("Helvetica-Bold", 14)
    write_line("Workload & Deadlines Report (F23)", step=24)

    pdf.setFont("Helvetica", 10)
    write_line(f"Student ID: {dash.student_id}")
    write_line(f"As Of (UTC): {dash.as_of.isoformat()}")
    write_line(
        f"Workload: {dash.workload_level} "
        f"({dash.estimated_hours_next_7_days}h / {dash.available_hours_per_week}h per week)"
    )
    write_line(
        f"Completion: {dash.completion_percent}% | "
        f"Upcoming (7d): {dash.upcoming_7_days_count} | Overdue: {dash.overdue_count}",
        step=22,
    )

    pdf.setFont("Helvetica-Bold", 11)
    write_line("Upcoming Deadlines (Next 7 Days)", step=18)
    pdf.setFont("Helvetica", 9)
    for item in dash.upcoming_deadlines:
        ov = " [OVERRIDE]" if item.has_override else ""
        write_line(
            f"- [{item.course_code}] {item.title} | Due: {item.effective_due_at:%Y-%m-%d %H:%M UTC}{ov} | {item.estimated_effort_hours}h"
        )

    pdf.setFont("Helvetica-Bold", 11)
    write_line("Overdue Deadlines", step=18)
    pdf.setFont("Helvetica", 9)
    for item in dash.overdue_deadlines:
        write_line(
            f"- [{item.course_code}] {item.title} | Due: {item.effective_due_at:%Y-%m-%d %H:%M UTC} | {item.estimated_effort_hours}h"
        )

    pdf.showPage()
    pdf.save()
    filename = f"workload-report-{dash.student_id}.pdf"
    return buf.getvalue(), filename


def build_section_submissions_xlsx(
    db: Session, section_id: uuid.UUID, p: Principal
) -> tuple[bytes, str]:
    section = db.get(Section, section_id)
    if not section or section.institution_id != p.institution_id:
        raise NotFound("Section not found.")
    _require_section_staff(db, section, p)

    assessments = db.query(Assessment).filter(Assessment.section_id == section_id).all()
    assessment_map = {a.id: a for a in assessments}
    assessment_ids = list(assessment_map.keys())

    enrollments = (
        db.query(Enrollment)
        .filter(Enrollment.section_id == section_id, Enrollment.status == "active")
        .all()
    )
    student_ids = [e.student_id for e in enrollments]
    users = {u.id: u for u in db.query(User).filter(User.id.in_(student_ids)).all()} if student_ids else {}

    submissions = (
        db.query(Submission)
        .filter(Submission.assessment_id.in_(assessment_ids))
        .all()
        if assessment_ids
        else []
    )
    sub_map = {(s.assessment_id, s.student_id): s for s in submissions}

    wb = Workbook()
    ws = wb.active
    ws.title = "Submissions"
    ws.append([
        "Student Email",
        "Student Name",
        "Assessment",
        "Submitted At (UTC)",
        "Raw Score",
        "Penalty %",
        "Waived",
        "Final Score",
    ])

    for e in enrollments:
        user = users.get(e.student_id)
        for a in assessments:
            sub = sub_map.get((a.id, e.student_id))
            ws.append([
                user.email if user else str(e.student_id),
                user.full_name if user else "",
                a.title,
                sub.submitted_at.isoformat() if sub else "",
                sub.raw_score if sub else None,
                sub.penalty_percent if sub else None,
                "yes" if (sub and sub.waived) else "no",
                sub.adjusted_score if sub else None,
            ])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue(), f"section-{section_id}-submissions.xlsx"
