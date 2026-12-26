"""F04 queries, audit adapter and presentation for courses."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.controllers.audit import record
from app.controllers.course_access import (
    Principal,
    can_read_section,
    readable_section_ids_stmt,
    section_ctx,
    section_ids_stmt,
)
from app.controllers.exceptions import NotFound, PermissionDenied
from app.database import utcnow
from app.models import (
    Assessment,
    AttendanceRecord,
    Course,
    CourseLesson,
    CourseModule,
    Enrollment,
    Grade,
    LessonProgress,
    Role,
    Section,
    Submission,
    Term,
    User,
    UserRole,
)


def audit(db: Session, p: Principal, action: str, category: str, summary: str, **details: Any) -> None:
    record(
        db,
        action,
        category=category,
        summary=summary,
        actor_id=p.id,
        institution_id=p.institution_id,
        ip=p.ip,
        **details,
    )


def role_keys_by_user(db: Session, user_ids: list[uuid.UUID] | set[uuid.UUID]) -> dict[uuid.UUID, set[str]]:
    out: dict[uuid.UUID, set[str]] = defaultdict(set)
    if user_ids:
        rows = db.execute(
            select(UserRole.user_id, Role.key)
            .join(Role, Role.id == UserRole.role_id)
            .join(User, User.id == UserRole.user_id)
            .where(
                UserRole.user_id.in_(list(user_ids)),
                Role.institution_id.is_(None) | (Role.institution_id == User.institution_id),
            )
        )
        for uid, key in rows:
            out[uid].add(key)
    return out


def user_by_email(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == email.strip().lower()))


def current_term(db: Session, institution_id: uuid.UUID) -> Term | None:
    """The active term containing today; else the next upcoming one; else the latest."""
    today = utcnow().date()
    terms = list(db.scalars(select(Term).where(Term.institution_id == institution_id, Term.status == "active")))
    inside = [t for t in terms if t.start_date <= today <= t.end_date]
    if inside:
        return min(inside, key=lambda t: t.end_date)
    upcoming = [t for t in terms if t.start_date > today]
    if upcoming:
        return min(upcoming, key=lambda t: t.start_date)
    return max(terms, key=lambda t: t.end_date) if terms else None


def readable_sections(
    db: Session, p: Principal, cap: str = "course.read", active_only: bool = False
) -> list[Section]:
    """Sections the caller reads as staff (`cap`) or as an enrolled student, with course, term and department
    loaded in the same round trips."""
    stmt = (
        select(Section)
        .join(Course, Course.id == Section.course_id)
        .where(Section.id.in_(readable_section_ids_stmt(p, cap)), Course.institution_id == p.institution_id)
        .options(
            selectinload(Section.course).selectinload(Course.term),
            selectinload(Section.course).selectinload(Course.department),
        )
        .order_by(Course.code, Section.code)
    )
    if active_only:
        stmt = stmt.where(Course.status == "active")
    return list(db.scalars(stmt))


def section_or_404(db: Session, p: Principal, section_id: uuid.UUID, cap: str = "course.read") -> Section:
    section = db.get(Section, section_id)
    if section is None or section.course.institution_id != p.institution_id:
        raise NotFound()
    ctx = section_ctx(db, section_id)
    if not can_read_section(db, p, ctx, cap):
        raise PermissionDenied()
    return section


def is_student(db: Session, user_id: uuid.UUID) -> bool:
    return "student" in role_keys_by_user(db, [user_id]).get(user_id, set())


def section_record(s: Section, p: Principal | None = None) -> dict[str, Any]:
    """The core API's section shape (course management screens)."""
    role = None
    if p is not None:
        role = next((g.role_key for g in p.grants if g.scope_type == "section" and g.scope_id == s.id), None)
        role = role or ("student" if p.has_self("self.read") else None)
    return {
        "id": s.id,
        "course_id": s.course_id,
        "course_code": s.course.code,
        "course_title": s.course.title,
        "code": s.code,
        "cohort_id": s.cohort_id,
        "schedule": list(s.schedule or []),
        "term_status": s.course.term.status,
        "my_role": role,
    }


def letter_grade(percent: float | None) -> str | None:
    if percent is None:
        return None
    for cut, grade in ((90, "A"), (85, "A-"), (80, "B+"), (75, "B"), (70, "B-"), (65, "C+"), (60, "C"), (50, "D")):
        if percent >= cut:
            return grade
    return "F"


def _published():
    return (Assessment.state == "published", Assessment.canceled_at.is_(None))


def _score_rows(
    db: Session, section_ids: list[uuid.UUID], student_id: uuid.UUID | None, now: datetime
) -> dict[uuid.UUID, tuple[Any, Any, Any]]:
    """Per section: (average %, average % in the last 30 days, average % 30-60 days ago)."""
    if not section_ids:
        return {}
    pct_expr = Grade.adjusted_score * 100.0 / Assessment.max_marks
    recent, older = now - timedelta(days=30), now - timedelta(days=60)
    stmt = (
        select(
            Assessment.section_id,
            func.avg(pct_expr),
            func.avg(pct_expr).filter(Grade.graded_at >= recent),
            func.avg(pct_expr).filter(Grade.graded_at >= older, Grade.graded_at < recent),
        )
        .select_from(Grade)
        .join(Submission, Submission.id == Grade.submission_id)
        .join(Assessment, Assessment.id == Submission.assessment_id)
        .join(Section, Section.id == Assessment.section_id)
        .join(User, User.id == Submission.student_id)
        .join(Enrollment, (Enrollment.section_id == Section.id) & (Enrollment.student_id == Submission.student_id))
        .where(
            *_published(),
            Assessment.max_marks > 0,
            Assessment.section_id.in_(section_ids),
            User.institution_id == Section.institution_id,
        )
        .group_by(Assessment.section_id)
    )
    if student_id is not None:
        stmt = stmt.where(Submission.student_id == student_id)
    return {sid: (a, r, o) for sid, a, r, o in db.execute(stmt)}


def _attendance_rows(
    db: Session, section_ids: list[uuid.UUID], student_id: uuid.UUID | None
) -> dict[uuid.UUID, float]:
    if not section_ids:
        return {}
    present = func.count().filter(AttendanceRecord.status.in_(("present", "late", "excused")))
    stmt = (
        select(AttendanceRecord.section_id, func.count(), present)
        .join(Section, Section.id == AttendanceRecord.section_id)
        .join(User, User.id == AttendanceRecord.student_id)
        .where(AttendanceRecord.section_id.in_(section_ids), User.institution_id == Section.institution_id)
        .group_by(AttendanceRecord.section_id)
    )
    if student_id is not None:
        stmt = stmt.where(AttendanceRecord.student_id == student_id)
    return {sid: round(100.0 * ok / total, 1) for sid, total, ok in db.execute(stmt) if total}


def course_cards(db: Session, p: Principal, sections: list[Section], now: datetime) -> list[dict[str, Any]]:
    """Batch card metrics, preferring personal results for an enrolled caller with both roles."""
    sections = [s for s in sections if s.institution_id == p.institution_id]
    if not sections:
        return []
    ids = [s.id for s in sections]
    course_ids = list({s.course_id for s in sections})
    mine = set(
        db.scalars(
            select(Enrollment.section_id).where(
                Enrollment.student_id == p.id, Enrollment.status == "active", Enrollment.section_id.in_(ids)
            )
        )
    )
    # The catalog also includes unenrolled sections. Absence of enrollment isn't a staff grant.
    if not p.has_self("self.read"):
        mine.clear()
    staff_ids = list(
        db.scalars(
            section_ids_stmt(p, "course.read").where(
                Section.id.in_(set(ids) - mine), Section.institution_id == p.institution_id
            )
        )
    )
    visible_ids = mine.union(staff_ids)
    assessments: dict[uuid.UUID, list[tuple[uuid.UUID, str, datetime]]] = defaultdict(list)
    for aid, sid, title, due in db.execute(
        select(Assessment.id, Assessment.section_id, Assessment.title, Assessment.due_at)
        .where(Assessment.section_id.in_(visible_ids), *_published())
        .order_by(Assessment.due_at, Assessment.id)
    ):
        assessments[sid].append((aid, title, due))
    submitted = (
        set(
            db.scalars(
                select(Submission.assessment_id)
                .join(Assessment, Assessment.id == Submission.assessment_id)
                .where(Submission.student_id == p.id, Assessment.section_id.in_(mine), *_published())
            )
        )
        if mine
        else set()
    )
    scores = {**_score_rows(db, staff_ids, None, now), **_score_rows(db, list(mine), p.id, now)}
    attendance = {**_attendance_rows(db, staff_ids, None), **_attendance_rows(db, list(mine), p.id)}
    instructors: dict[uuid.UUID, tuple[str, str]] = {}
    # Section-scoped role grants are the destination's teaching assignments.
    for sid, name, email in db.execute(
        select(UserRole.scope_id, User.full_name, User.email)
        .join(User, User.id == UserRole.user_id)
        .join(Role, Role.id == UserRole.role_id)
        .where(
            UserRole.scope_type == "section",
            UserRole.scope_id.in_(ids),
            Role.key == "instructor",
            User.institution_id == p.institution_id,
        )
        .order_by(UserRole.created_at, UserRole.id)
    ):
        instructors.setdefault(sid, (name, email))
    enrolled_counts = dict(
        db.execute(
            select(Enrollment.section_id, func.count())
            .join(User, User.id == Enrollment.student_id)
            .where(
                Enrollment.section_id.in_(ids),
                Enrollment.status == "active",
                User.institution_id == p.institution_id,
            )
            .group_by(Enrollment.section_id)
        )
        .tuples()
        .all()
    )
    module_counts = dict(
        db.execute(
            select(CourseModule.course_id, func.count())
            .where(CourseModule.course_id.in_(course_ids))
            .group_by(CourseModule.course_id)
        )
        .tuples()
        .all()
    )
    lesson_counts = dict(
        db.execute(
            select(CourseModule.course_id, func.count(CourseLesson.id))
            .join(CourseLesson, CourseLesson.module_id == CourseModule.id)
            .where(CourseModule.course_id.in_(course_ids))
            .group_by(CourseModule.course_id)
        )
        .tuples()
        .all()
    )
    my_done = (
        dict(
            db.execute(
                select(CourseModule.course_id, func.count())
                .select_from(LessonProgress)
                .join(CourseLesson, CourseLesson.id == LessonProgress.lesson_id)
                .join(CourseModule, CourseModule.id == CourseLesson.module_id)
                .where(LessonProgress.student_id == p.id, CourseModule.course_id.in_(course_ids))
                .group_by(CourseModule.course_id)
            )
            .tuples()
            .all()
        )
        if mine
        else {}
    )
    section_done = (
        dict(
            db.execute(
                select(Enrollment.section_id, func.count())
                .select_from(LessonProgress)
                .join(CourseLesson, CourseLesson.id == LessonProgress.lesson_id)
                .join(CourseModule, CourseModule.id == CourseLesson.module_id)
                .join(
                    Enrollment,
                    (Enrollment.student_id == LessonProgress.student_id) & (Enrollment.status == "active"),
                )
                .join(
                    Section, (Section.id == Enrollment.section_id) & (Section.course_id == CourseModule.course_id)
                )
                .join(User, User.id == Enrollment.student_id)
                .where(Enrollment.section_id.in_(staff_ids), User.institution_id == p.institution_id)
                .group_by(Enrollment.section_id)
            )
            .tuples()
            .all()
        )
        if staff_ids
        else {}
    )
    today = now.date()
    cards = []
    for s in sections:
        course, term = s.course, s.course.term
        is_mine = s.id in mine
        rows = assessments.get(s.id, [])
        upcoming = next((row for row in rows if row[2] > now), None)
        score, recent, older = scores.get(s.id, (None, None, None))
        lessons = lesson_counts.get(course.id, 0)
        if is_mine:
            completed = sum(aid in submitted for aid, _, _ in rows)
            progress = round(100.0 * my_done.get(course.id, 0) / lessons, 1) if lessons else 0.0
        else:
            completed = sum(due <= now for _, _, due in rows)
            students = enrolled_counts.get(s.id, 0)
            progress = (
                round(100.0 * section_done.get(s.id, 0) / (lessons * students), 1) if lessons and students else 0.0
            )
        status = "upcoming" if term.start_date > today else "completed" if term.end_date < today else "active"
        name, email = instructors.get(s.id, ("Not assigned", ""))
        cards.append(
            {
                "id": str(s.id),
                "code": course.code,
                "section": s.code,
                "name": course.title,
                "instructor": name,
                "instructorEmail": email,
                "department": course.department.name,
                "semester": term.name,
                "credits": float(course.credits),
                "progress": progress,
                "totalModules": module_counts.get(course.id, 0),
                "totalAssignments": len(rows),
                "completedAssignments": completed,
                "nextDeadline": upcoming[2].isoformat() if upcoming else None,
                "nextDeadlineTitle": upcoming[1] if upcoming else None,
                "status": status,
                "color": course.color,
                "icon": course.icon,
                "description": course.description,
                "objectives": list(course.objectives or []),
                "enrolledStudents": enrolled_counts.get(s.id, 0),
                "attendance": attendance.get(s.id, 0.0),
                "performanceScore": round(float(score), 1) if score is not None else 0.0,
                "improvement": round(float(recent) - float(older), 1)
                if recent is not None and older is not None
                else 0.0,
                "grade": letter_grade(float(score)) if is_mine and score is not None else None,
                "remainingLessons": round(lessons * (1 - progress / 100)) if lessons else 0,
                "schedule": list(s.schedule or []),
            }
        )
    return cards
