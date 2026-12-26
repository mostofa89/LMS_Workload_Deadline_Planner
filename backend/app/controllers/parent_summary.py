"""What a guardian sees of the linked student (feature 26)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.controllers.analytics_data import period_scores
from app.controllers.community import announcements
from app.controllers.course_access import Principal, principal_of
from app.controllers.course_queries import course_cards, current_term, readable_sections
from app.controllers.exceptions import NotFound
from app.controllers.formatting import iso, zone
from app.controllers.profile import initials_of
from app.controllers.queries import student_work_items
from app.controllers.risk import gpa_from_percent
from app.controllers.student_access import guardian_fields
from app.controllers.workload import week_summary
from app.controllers.workload_math import week_start
from app.database import utcnow
from app.models import Assessment, Grade, GuardianLink, Submission, User


def parent_summary(db: Session, p: Principal) -> dict[str, Any]:
    """The guardian dashboard for the linked student, limited to the fields the link (and institution) permit.
    Study logs and risk information are never shared with guardians."""
    p.need("guardian.read_linked")
    student_id = db.scalar(
        select(GuardianLink.student_id).where(GuardianLink.guardian_id == p.id, GuardianLink.status == "active")
    )
    student = db.get(User, student_id) if student_id else None
    if student is None:
        raise NotFound("No active link to a student yet. Ask the student for an invite code.")
    fields = guardian_fields(db, p, student.id) or set()
    term = current_term(db, student.institution_id)
    now = utcnow()
    items = [
        i
        for i in student_work_items(db, [student], now - timedelta(days=120), now + timedelta(days=7))[student.id]
        if i.source == "assessment"
    ]
    out: dict[str, Any] = {
        "student": {
            "name": student.full_name,
            "studentId": student.external_id or "",
            "program": student.department or "",
            "semester": term.name if term else "",
            "year": f"{term.start_date.year} / {term.start_date.year + 1}" if term else "",
            "avatarInitials": student.avatar_initials or initials_of(student.full_name),
        },
        "permittedFields": sorted(fields),
        "privacyNote": "You see only what the student and the institution have authorized. Study logs and risk "
        "information are never shared with guardians.",
        "gpa": None,
        "gpaTrend": [],
        "attendance": None,
        "assignmentsCompleted": None,
        "assignmentsTotal": None,
        "courseProgress": [],
        "upcomingDeadlines": [],
        "announcements": [],
        "weeklyActivity": [],
        "workloadLevel": None,
    }
    if "workload_level" in fields:
        first = week_start(now.astimezone(zone(student.timezone)).date())
        out["workloadLevel"] = week_summary(db, student, first, items)["level"]
    if "grades" in fields:
        overall = db.scalar(
            select(func.avg(Grade.adjusted_score * 100.0 / Assessment.max_marks))
            .select_from(Grade)
            .join(Submission, Submission.id == Grade.submission_id)
            .join(Assessment, Assessment.id == Submission.assessment_id)
            .where(Submission.student_id == student.id, Assessment.max_marks > 0)
        )
        out["gpa"] = gpa_from_percent(float(overall or 0))
        out["gpaTrend"] = [gpa_from_percent(x) for x in period_scores(db, [student.id], 6, 30)[student.id]]
    if "submission_status" in fields:
        due = [i for i in items if i.due_at < now]
        out["assignmentsCompleted"], out["assignmentsTotal"] = sum(1 for i in due if i.submitted), len(due)
        sections = readable_sections(db, principal_of(db, student), active_only=True)
        totals = dict(
            db.execute(
                select(Assessment.section_id, func.count())
                .where(
                    Assessment.section_id.in_([s.id for s in sections]),
                    Assessment.state == "published",
                    Assessment.canceled_at.is_(None),
                )
                .group_by(Assessment.section_id)
            )
            .tuples()
            .all()
        )
        done = dict(
            db.execute(
                select(Assessment.section_id, func.count())
                .select_from(Submission)
                .join(Assessment, Assessment.id == Submission.assessment_id)
                .where(Submission.student_id == student.id)
                .group_by(Assessment.section_id)
            )
            .tuples()
            .all()
        )
        cards = (
            {c["id"]: c for c in course_cards(db, principal_of(db, student), sections, now)}
            if "grades" in fields
            else {}
        )
        out["courseProgress"] = [
            {
                "code": s.course.code,
                "name": s.course.title,
                "color": s.course.color,
                "grade": (cards.get(str(s.id)) or {}).get("grade") or "—",
                "progress": round(100 * done.get(s.id, 0) / totals[s.id]) if totals.get(s.id) else 0,
            }
            for s in sections
        ]
    if "deadlines" in fields:
        out["upcomingDeadlines"] = [
            {"title": i.title, "course": i.course_code, "dueAt": iso(i.due_at), "submitted": i.submitted}
            for i in sorted(items, key=lambda i: i.due_at)
            if now <= i.due_at < now + timedelta(days=7)
        ]
        out["announcements"] = announcements(db, principal_of(db, student))[:5]
    return out
