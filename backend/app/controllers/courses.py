"""Courses, sections, enrolment, terms and holidays (feature 4), project milestones (feature 9) and effort estimates
(feature 10).
"""

from __future__ import annotations

import csv
import io
import statistics
import uuid
from collections import defaultdict
from datetime import date, timedelta
from typing import Any

from email_validator import EmailNotValidError, validate_email
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.controllers import security
from app.controllers.security import (
    TA_CAPS,
    Conflict,
    NotFound,
    PermissionDenied,
    Principal,
    ValidationFailed,
    assessment_or_404,
    audit,
    can_on_department,
    can_on_section,
    can_read_section,
    current_term,
    enrolled_section_ids_stmt,
    ensure_writable,
    get_role,
    institution_setting,
    is_enrolled,
    record_audit,
    require_section,
    role_keys_by_user,
    section_ctx,
    section_ids_stmt,
    user_by_email,
    user_role_keys,
)
from app.database import utcnow
from app.models import (
    Assessment,
    Cohort,
    Course,
    CourseLesson,
    CourseModule,
    Department,
    EffortLog,
    Enrollment,
    Holiday,
    LessonProgress,
    Milestone,
    MilestoneDependency,
    Role,
    Section,
    StudentEstimate,
    Term,
    TimeEntry,
    User,
    UserRole,
)
from app.views.schemas import AssessmentCreate, AssessmentUpdate, CourseCreate, Principal as SignedInUser, SectionCreate


# ==================================================================================================
# F04 course and section management.
# ==================================================================================================


MAX_IMPORT_ROWS = 5000


def departments(db: Session, p: Principal) -> list[Department]:
    return list(
        db.scalars(
            select(Department).where(Department.institution_id == p.institution_id).order_by(Department.code)
        )
    )


def cohorts(db: Session, p: Principal) -> list[Cohort]:
    return list(db.scalars(select(Cohort).where(Cohort.institution_id == p.institution_id).order_by(Cohort.code)))


def terms(db: Session, p: Principal) -> list[Term]:
    return list(
        db.scalars(select(Term).where(Term.institution_id == p.institution_id).order_by(Term.start_date.desc()))
    )


def _own_term(db: Session, p: Principal, term_id: uuid.UUID) -> Term:
    term = db.get(Term, term_id)
    if term is None or term.institution_id != p.institution_id:
        raise NotFound()
    return term


def create_term(db: Session, p: Principal, fields: dict[str, Any]) -> Term:
    p.require("term.manage")
    if db.scalar(select(Term.id).where(Term.institution_id == p.institution_id, Term.code == fields["code"])):
        raise Conflict("A term with this code already exists.", code="TERM_EXISTS")
    term = Term(institution_id=p.institution_id, **fields)
    db.add(term)
    db.flush()
    security.audit(
        db,
        p,
        "academic.term_created",
        "academic",
        f"Term {term.code} created",
        target_type="term",
        target_id=term.id,
    )
    return term


def update_term(db: Session, p: Principal, term_id: uuid.UUID, changes: dict[str, Any]) -> Term:
    p.require("term.manage")
    term = _own_term(db, p, term_id)
    if term.status == "archived":
        raise Conflict("This term is archived and read-only.", code="TERM_ARCHIVED")
    if changes.get("end_date", term.end_date) <= changes.get("start_date", term.start_date):
        raise ValidationFailed("The end date must be after the start date.")
    before = {k: str(getattr(term, k)) for k in changes}
    for key, value in changes.items():
        setattr(term, key, value)
    security.audit(
        db,
        p,
        "academic.term_updated",
        "academic",
        f"Term {term.code} updated",
        target_type="term",
        target_id=term.id,
        meta={"before": before, "after": {k: str(v) for k, v in changes.items()}},
    )
    return term


def archive_term(db: Session, p: Principal, term_id: uuid.UUID) -> Term:
    """Archiving makes the term and its courses read-only."""
    p.require("term.archive")
    term = _own_term(db, p, term_id)
    if term.status == "archived":
        raise Conflict("This term is already archived.")
    term.status = "archived"
    count = db.execute(update(Course).where(Course.term_id == term.id).values(status="archived")).rowcount
    security.audit(
        db,
        p,
        "academic.term_archived",
        "academic",
        f"Term {term.code} archived ({count} courses)",
        target_type="term",
        target_id=term.id,
    )
    return term


def create_holiday(db: Session, p: Principal, day: date, name: str) -> Holiday:
    p.require("term.manage")
    if db.scalar(select(Holiday.id).where(Holiday.institution_id == p.institution_id, Holiday.day == day)):
        raise Conflict("There's already a holiday on that day.", code="HOLIDAY_EXISTS")
    holiday = Holiday(institution_id=p.institution_id, day=day, name=name)
    db.add(holiday)
    db.flush()
    security.audit(
        db,
        p,
        "config.holiday_added",
        "config",
        f"Holiday {day.isoformat()} ({name}) added",
        target_type="holiday",
        target_id=holiday.id,
    )
    return holiday


def delete_holiday(db: Session, p: Principal, holiday_id: uuid.UUID) -> None:
    p.require("term.manage")
    holiday = db.get(Holiday, holiday_id)
    if holiday is None or holiday.institution_id != p.institution_id:
        raise NotFound()
    security.audit(
        db,
        p,
        "config.holiday_removed",
        "config",
        f"Holiday {holiday.day.isoformat()} ({holiday.name}) removed",
        target_type="holiday",
        target_id=holiday.id,
    )
    db.delete(holiday)


def terms_overview(db: Session, p: Principal) -> dict[str, Any]:
    """Terms and holidays screen (registrar, administrators)."""
    if not (p.has("term.manage") or p.has("exam.read")):
        raise PermissionDenied()
    current = current_term(db, p.institution_id)
    today = utcnow().date()

    def status(t: Term) -> str:
        if t.status == "archived":
            return "archived"
        return "current" if t.start_date <= today <= t.end_date else "upcoming" if t.start_date > today else "past"

    holidays = db.scalars(select(Holiday).where(Holiday.institution_id == p.institution_id).order_by(Holiday.day))
    return {
        "currentTerm": current.name if current else "",
        "terms": [
            {
                "id": str(t.id),
                "code": t.code,
                "name": t.name,
                "start": t.start_date.isoformat(),
                "end": t.end_date.isoformat(),
                "weeks": round((t.end_date - t.start_date).days / 7),
                "status": status(t),
            }
            for t in terms(db, p)
        ],
        "holidays": [
            {"id": str(x.id), "name": x.name, "start": x.day.isoformat(), "end": x.day.isoformat(), "days": 1}
            for x in holidays
        ],
    }


def semester(db: Session, p: Principal) -> dict[str, Any]:
    term = current_term(db, p.institution_id)
    if term is None:
        return {"current": "No current term", "academicYear": "", "weeksElapsed": 0, "weeksTotal": 0}
    total = max(1, round((term.end_date - term.start_date).days / 7))
    elapsed = (utcnow().date() - term.start_date).days // 7 + 1
    return {
        "current": term.name,
        "academicYear": f"{term.start_date.year} / {term.start_date.year + 1}",
        "weeksElapsed": max(0, min(total, elapsed)),
        "weeksTotal": total,
        "startDate": term.start_date.isoformat(),
        "endDate": term.end_date.isoformat(),
    }


def managed_courses(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Courses the caller manages (every section) or reads as staff (those sections only)."""
    readable = set(db.scalars(section_ids_stmt(p, "course.read")))
    courses = db.scalars(
        select(Course)
        .where(Course.institution_id == p.institution_id, Course.status == "active")
        .options(selectinload(Course.sections), selectinload(Course.term))
        .order_by(Course.code)
        .limit(1000)
    )
    out = []
    for course in courses:
        manages = can_on_department(p, "course.manage", course.department_id)
        sections = sorted((s for s in course.sections if manages or s.id in readable), key=lambda s: s.code)
        if manages or sections:
            out.append(_course_record(course, [security.section_record(s, p) for s in sections]))
    return out


def _course_record(course: Course, sections: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "id": course.id,
        "code": course.code,
        "title": course.title,
        "credits": float(course.credits),
        "department_id": course.department_id,
        "term_id": course.term_id,
        "status": course.status,
        "sections": sections,
    }


def create_course(db: Session, p: Principal, fields: dict[str, Any]) -> dict[str, Any]:
    department = db.get(Department, fields["department_id"])
    term = db.get(Term, fields["term_id"])
    if (
        department is None
        or term is None
        or department.institution_id != p.institution_id
        or term.institution_id != p.institution_id
    ):
        raise NotFound()
    if not can_on_department(p, "course.manage", department.id):
        raise PermissionDenied()
    if term.status == "archived":
        raise ValidationFailed("You can't add courses to an archived term.")
    if db.scalar(select(Course.id).where(Course.term_id == term.id, Course.code == fields["code"])):
        raise Conflict("This term already has a course with that code.", code="COURSE_EXISTS")
    course = Course(institution_id=p.institution_id, **fields)
    db.add(course)
    db.flush()
    security.audit(
        db,
        p,
        "academic.course_created",
        "academic",
        f"Course {course.code} created",
        target_type="course",
        target_id=course.id,
    )
    return _course_record(course, [])


def create_section(
    db: Session,
    p: Principal,
    course_id: uuid.UUID,
    code: str,
    cohort_id: uuid.UUID | None,
    schedule: list[dict[str, Any]],
) -> dict[str, Any]:
    course = db.get(Course, course_id)
    if course is None or course.institution_id != p.institution_id:
        raise NotFound()
    if not can_on_department(p, "course.manage", course.department_id):
        raise PermissionDenied()
    if course.status == "archived" or course.term.status == "archived":
        raise Conflict("This term is archived and read-only.", code="TERM_ARCHIVED")

    if cohort_id is not None:
        cohort = db.get(Cohort, cohort_id)

        if cohort is None or cohort.institution_id != p.institution_id:
            raise NotFound()

    if db.scalar(select(Section.id).where(Section.course_id == course.id, Section.code == code)):
        raise Conflict("This course already has a section with that code.", code="SECTION_EXISTS")
    section = Section(
        institution_id=p.institution_id, course_id=course.id, code=code, cohort_id=cohort_id, schedule=schedule
    )
    db.add(section)
    db.flush()
    security.audit(
        db,
        p,
        "academic.section_created",
        "academic",
        f"Section {course.code}-{code} created",
        target_type="section",
        target_id=section.id,
    )
    return security.section_record(section, p)


def section_roster(db: Session, p: Principal, section_id: uuid.UUID) -> list[dict[str, Any]]:
    """Student-level roster: teaching staff (submission.read) or enrollment managers only."""
    ctx = section_ctx(db, section_id)
    if ctx.institution_id != p.institution_id or not (
        can_on_section(p, "submission.read", ctx) or can_on_section(p, "enrollment.manage", ctx)
    ):
        raise PermissionDenied()
    rows = db.execute(
        select(Enrollment, User)
        .join(User, User.id == Enrollment.student_id)
        .where(Enrollment.section_id == section_id, User.institution_id == p.institution_id)
        .order_by(User.full_name)
    )
    return [{"student_id": u.id, "full_name": u.full_name, "email": u.email, "status": e.status} for e, u in rows]


def _managed_section(db: Session, p: Principal, section_id: uuid.UUID, cap: str = "enrollment.manage") -> Section:
    require_section(db, p, cap, section_id)
    section = db.get(Section, section_id)
    assert section is not None
    ensure_writable(db, section)
    return section


def _student_by_email(db: Session, p: Principal, email: str) -> User:
    user = user_by_email(db, email)
    if user is None or user.institution_id != p.institution_id:
        raise NotFound("No account in your institution uses that email.")
    if not security.is_student(db, user.id):
        raise ValidationFailed("Only accounts with the Student role can be enrolled.", code="NOT_A_STUDENT")
    return user


def _enroll(db: Session, p: Principal, section: Section, student: User, source: str) -> Enrollment:
    enrollment = db.scalar(
        select(Enrollment).where(Enrollment.section_id == section.id, Enrollment.student_id == student.id)
    )
    if enrollment is None:
        enrollment = Enrollment(section_id=section.id, student_id=student.id, source=source)
        db.add(enrollment)
    elif enrollment.status == "active":
        raise Conflict("This student is already enrolled.", code="ALREADY_ENROLLED")
    enrollment.status = "active"
    db.flush()
    security.audit(
        db,
        p,
        "academic.enrolled",
        "academic",
        "Student enrolled",
        target_type="section",
        target_id=section.id,
        meta={"student_id": str(student.id), "source": source},
    )
    return enrollment


def enroll_by_email(db: Session, p: Principal, section_id: uuid.UUID, email: str) -> dict[str, Any]:
    section = _managed_section(db, p, section_id)
    enrollment = _enroll(db, p, section, _student_by_email(db, p, email), "staff")
    return {"id": str(enrollment.id), "status": enrollment.status}


def drop_student(db: Session, p: Principal, section_id: uuid.UUID, student_id: uuid.UUID) -> None:
    section = _managed_section(db, p, section_id)
    enrollment = db.scalar(
        select(Enrollment).where(
            Enrollment.section_id == section.id, Enrollment.student_id == student_id, Enrollment.status == "active"
        )
    )
    if enrollment is None:
        raise NotFound("This student isn't enrolled in the section.")
    enrollment.status = "dropped"
    security.audit(
        db,
        p,
        "academic.dropped",
        "academic",
        "Student dropped",
        target_type="section",
        target_id=section.id,
        meta={"student_id": str(student_id)},
    )


def _parse_roster_csv(content: bytes) -> list[dict[str, Any]]:
    try:
        reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig")))
    except UnicodeDecodeError as exc:
        raise ValidationFailed("Save the file as UTF-8 CSV and upload it again.", code="CSV_ENCODING") from exc
    if "email" not in [(f or "").strip().lower() for f in (reader.fieldnames or [])]:
        raise ValidationFailed("The file needs an 'email' column header.", code="CSV_MISSING_COLUMN")
    rows = list(reader)
    if len(rows) > MAX_IMPORT_ROWS:
        raise ValidationFailed(f"Import at most {MAX_IMPORT_ROWS} rows per file.", code="CSV_TOO_LARGE")
    return rows


def _validate_roster_emails(rows: list[dict[str, Any]]) -> tuple[list[tuple[int, str]], list[dict[str, Any]]]:
    emails: list[tuple[int, str]] = []
    errors: list[dict[str, Any]] = []
    seen: set[str] = set()
    for line, raw in enumerate(rows, start=2):  # row 1 is the header
        value = next((v or "" for k, v in raw.items() if (k or "").strip().lower() == "email"), "").strip()
        try:
            email = validate_email(value, check_deliverability=False).normalized.lower()
        except EmailNotValidError:
            errors.append(
                {
                    "row": line,
                    "value": value[:100],
                    "error": "Email is empty." if not value else "Not a valid email address.",
                }
            )
            continue
        if email in seen:
            errors.append({"row": line, "value": email, "error": "Duplicate of an earlier row."})
            continue
        seen.add(email)
        emails.append((line, email))
    return emails, errors


def _classify_roster_entries(
    db: Session, p: Principal, section: Section, emails: list[tuple[int, str]]
) -> tuple[list[uuid.UUID], int, dict[uuid.UUID, Enrollment], list[dict[str, Any]]]:
    errors: list[dict[str, Any]] = []
    addresses = [email for _, email in emails]
    users = {
        u.email: u
        for u in db.scalars(select(User).where(User.email.in_(addresses), User.institution_id == p.institution_id))
    }
    students = {
        uid for uid, keys in role_keys_by_user(db, [u.id for u in users.values()]).items() if "student" in keys
    }
    current = {e.student_id: e for e in db.scalars(select(Enrollment).where(Enrollment.section_id == section.id))}
    to_enroll, already = [], 0
    for line, email in emails:
        user = users.get(email)
        if user is None:
            errors.append({"row": line, "value": email, "error": "No account with this email."})
        elif user.id not in students:
            errors.append({"row": line, "value": email, "error": "This account isn't a student."})
        elif user.id in current and current[user.id].status == "active":
            already += 1
        else:
            to_enroll.append(user.id)
    return to_enroll, already, current, errors


def _apply_roster_enrollments(
    db: Session, section: Section, to_enroll: list[uuid.UUID], current: dict[uuid.UUID, Enrollment]
) -> None:
    for student_id in to_enroll:
        if student_id in current:
            current[student_id].status, current[student_id].source = "active", "csv"
        else:
            db.add(Enrollment(section_id=section.id, student_id=student_id, source="csv"))


def import_roster(
    db: Session, p: Principal, section_id: uuid.UUID, content: bytes, dry_run: bool
) -> dict[str, Any]:
    """All-or-nothing CSV import (an `email` column): every row is validated first; if any row fails nothing is
    written and the row-level report is returned."""
    section = _managed_section(db, p, section_id)
    rows = _parse_roster_csv(content)
    emails, errors = _validate_roster_emails(rows)
    to_enroll, already, current, account_errors = _classify_roster_entries(db, p, section, emails)
    errors.extend(account_errors)
    applied = not errors and not dry_run
    if applied:
        _apply_roster_enrollments(db, section, to_enroll, current)
        security.audit(
            db,
            p,
            "academic.roster_imported",
            "academic",
            f"CSV import: {len(to_enroll)} enrolled",
            target_type="section",
            target_id=section.id,
            meta={"rows": len(rows), "enrolled": len(to_enroll)},
        )
    return {
        "applied": applied,
        "total_rows": len(rows),
        "enrolled": len(to_enroll) if applied else 0,
        "already_enrolled": already,
        "errors": errors,
    }


def _staff_section(
    db: Session,
    p: Principal,
    section_id: uuid.UUID,
) -> tuple[Section, bool]:
    ctx = section_ctx(db, section_id)

    if ctx.institution_id != p.institution_id:
        raise NotFound()

    manages = can_on_section(p, "course.manage", ctx)

    if not (manages or can_on_section(p, "enrollment.manage", ctx)):
        raise PermissionDenied()

    section = db.get(Section, section_id)

    assert section is not None

    ensure_writable(db, section)

    return section, manages


def section_staff(db: Session, p: Principal, section_id: uuid.UUID) -> list[dict[str, Any]]:
    if not can_read_section(db, p, section_ctx(db, section_id), "course.read"):
        raise PermissionDenied()
    rows = db.execute(
        select(UserRole, User, Role)
        .join(User, User.id == UserRole.user_id)
        .join(Role, Role.id == UserRole.role_id)
        .where(
            UserRole.scope_type == "section",
            UserRole.scope_id == section_id,
            User.institution_id == p.institution_id,
        )
    )
    return [
        {
            "user_id": u.id,
            "full_name": u.full_name,
            "role_key": r.key,
            "granted_capabilities": g.granted_capabilities,
        }
        for g, u, r in rows
    ]


def set_section_staff(
    db: Session, p: Principal, section_id: uuid.UUID, email: str, role_key: str, granted: list[str] | None
) -> dict[str, Any]:
    """Assign an instructor (course managers only) or a TA (optionally narrowed capabilities)."""
    section, manages = _staff_section(db, p, section_id)
    if role_key == "instructor" and not manages:
        raise PermissionDenied("Only administrators can assign instructors.")
    if role_key == "teaching_assistant" and granted is not None and not set(granted) <= TA_CAPS:
        raise ValidationFailed("Teaching assistants can only receive TA capabilities.")
    user = user_by_email(db, email)
    if user is None or user.institution_id != p.institution_id:
        raise NotFound("No account in your institution uses that email.")
    if user.id == p.id:
        raise PermissionDenied("You can't change your own access.")
    role = get_role(db, p.institution_id, role_key)
    grant = db.scalar(
        select(UserRole).where(
            UserRole.user_id == user.id,
            UserRole.role_id == role.id,
            UserRole.scope_type == "section",
            UserRole.scope_id == section.id,
        )
    )
    # Destination auth checks auth.manage without a section scope.
    # Never let teaching assignments confer account recovery privileges.
    if any(cap.capability == "auth.manage" for cap in role.capabilities):
        raise PermissionDenied()
    before = grant.granted_capabilities if grant else None
    if grant is None:
        grant = UserRole(
            user_id=user.id, role_id=role.id, scope_type="section", scope_id=section.id, created_by=p.id
        )
        db.add(grant)
    grant.granted_capabilities = granted if role_key == "teaching_assistant" else None
    db.flush()
    security.audit(
        db,
        p,
        "access.section_staff_set",
        "access",
        f"{role_key} assigned to section",
        target_type="user",
        target_id=user.id,
        meta={"section_id": str(section.id), "before": before, "after": grant.granted_capabilities},
    )
    return {
        "user_id": user.id,
        "full_name": user.full_name,
        "role_key": role_key,
        "granted_capabilities": grant.granted_capabilities,
    }


def remove_section_staff(
    db: Session, p: Principal, section_id: uuid.UUID, user_id: uuid.UUID, role_key: str
) -> None:
    section, manages = _staff_section(db, p, section_id)
    if role_key == "instructor" and not manages:
        raise PermissionDenied("Only administrators can remove instructors.")
    if user_id == p.id:
        raise PermissionDenied("You can't change your own access.")
    target = db.get(User, user_id)
    if target is None or target.institution_id != p.institution_id:
        raise NotFound()
    role = get_role(db, p.institution_id, role_key)
    grant = db.scalar(
        select(UserRole).where(
            UserRole.user_id == user_id,
            UserRole.role_id == role.id,
            UserRole.scope_type == "section",
            UserRole.scope_id == section.id,
        )
    )
    if grant is None:
        raise NotFound()
    db.delete(grant)
    security.audit(
        db,
        p,
        "access.section_staff_removed",
        "access",
        f"{role_key} removed from section",
        target_type="user",
        target_id=user_id,
        meta={"section_id": str(section.id)},
    )


def my_courses(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Course cards for every section the caller studies in or reads as staff."""
    return security.course_cards(db, p, security.readable_sections(db, p), utcnow())


def course_detail(db: Session, p: Principal, section_id: uuid.UUID) -> dict[str, Any]:
    return security.course_cards(db, p, [security.section_or_404(db, p, section_id)], utcnow())[0]


def course_catalog(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Every open section of the current terms, for students choosing courses."""
    if not security.is_student(db, p.id):
        raise PermissionDenied("Only students can browse the enrollment catalog.")
    sections = list(
        db.scalars(
            select(Section)
            .join(Course, Course.id == Section.course_id)
            .join(Term, Term.id == Course.term_id)
            .where(Course.institution_id == p.institution_id, Course.status == "active", Term.status == "active")
            .options(
                selectinload(Section.course).selectinload(Course.term),
                selectinload(Section.course).selectinload(Course.department),
            )
            .order_by(Course.code, Section.code)
        )
    )
    mine = set(db.scalars(enrolled_section_ids_stmt(p.id)))
    return [
        {**card, "enrolled": uuid.UUID(card["id"]) in mine} for card in security.course_cards(db, p, sections, utcnow())
    ]


def self_enroll(db: Session, p: Principal, section_id: uuid.UUID) -> dict[str, Any]:
    if not security.is_student(db, p.id):
        raise PermissionDenied("Only students can enroll in courses.")
    section = db.get(Section, section_id)
    if section is None or section.course.institution_id != p.institution_id:
        raise NotFound("We couldn't find that course.")
    ensure_writable(db, section)
    enrollment = _enroll(db, p, section, p.user, "self")
    return {"id": str(enrollment.id), "sectionId": str(section.id), "status": enrollment.status}


def course_modules(db: Session, p: Principal, section_id: uuid.UUID) -> list[dict[str, Any]]:
    section = security.section_or_404(db, p, section_id)
    done = set(db.scalars(select(LessonProgress.lesson_id).where(LessonProgress.student_id == p.id)))
    modules = db.scalars(
        select(CourseModule)
        .where(CourseModule.course_id == section.course_id)
        .options(selectinload(CourseModule.lessons))
        .order_by(CourseModule.position)
    )
    out = []
    for module in modules:
        lessons = [
            {
                "id": str(x.id),
                "title": x.title,
                "duration": _lesson_duration(x.duration_minutes),
                "type": x.kind,
                "completed": x.id in done,
            }
            for x in module.lessons
        ]
        out.append(
            {
                "id": str(module.id),
                "title": module.title,
                "lessons": lessons,
                "completed": bool(lessons) and all(x["completed"] for x in lessons),
            }
        )
    return out


def _lesson_duration(minutes: int) -> str:
    return f"{minutes // 60}:{minutes % 60:02d}:00" if minutes >= 60 else f"{minutes}:00"


def complete_lesson(db: Session, p: Principal, lesson_id: uuid.UUID, done: bool) -> dict[str, Any]:
    lesson = db.get(CourseLesson, lesson_id)
    course = db.get(Course, lesson.module.course_id) if lesson else None
    if not course or course.institution_id != p.institution_id:
        raise NotFound()
    enrolled = db.scalar(
        select(Enrollment.id)
        .join(Section, Section.id == Enrollment.section_id)
        .where(
            Section.course_id == course.id,
            Enrollment.student_id == p.id,
            Enrollment.status == "active",
        )
    )
    if not (p.has_self("self.read") and enrolled):
        raise PermissionDenied()
    if course.status == "archived" or course.term.status == "archived":
        raise Conflict("This term is archived and read-only.", code="TERM_ARCHIVED")
    row = db.get(LessonProgress, (lesson_id, p.id))
    if done and row is None:
        db.add(LessonProgress(lesson_id=lesson_id, student_id=p.id))
    elif not done and row is not None:
        db.delete(row)
    return {"id": str(lesson_id), "completed": done}


# ==================================================================================================
# Academic structure and assessment operations (F4 foundation and F5).
# ==================================================================================================


# The names this API uses for the columns of `assessments`.
ASSESSMENT_COLUMNS = {"assessment_type": "kind", "available_from": "release_at", "max_score": "max_marks",
                      "status": "state"}
TEACHING_ROLES = {"instructor", "teaching_assistant"}


def _assessment_values(data: AssessmentCreate | AssessmentUpdate, **options: bool) -> dict[str, Any]:
    return {ASSESSMENT_COLUMNS.get(name, name): value for name, value in data.model_dump(**options).items()}


# Students don't see these. An archived assessment stays visible.
HIDDEN_STATES = ("draft", "scheduled", "canceled")


def _staff(principal: SignedInUser) -> bool:
    return bool(set(principal.roles) & {"instructor", "teaching_assistant", "coordinator", "department_head", "registrar", "admin", "superadmin"})


def section_teachers(db: Session, section: Section, roles: set[str]) -> set[uuid.UUID]:
    """The section's instructor and everyone who has one of these roles for this section."""
    by_role = select(UserRole.user_id).join(Role).where(
        UserRole.scope_type == "section", UserRole.scope_id == section.id, Role.key.in_(roles))
    return {section.instructor_id, *db.scalars(by_role)} - {None}


def _check_teacher(db: Session, section: Section, principal: SignedInUser) -> None:
    """Instructors and teaching assistants manage the work of their own sections, and of those nobody teaches yet."""
    if set(principal.roles) <= TEACHING_ROLES:
        teachers = section_teachers(db, section, TEACHING_ROLES)
        if teachers and principal.id not in teachers:
            raise PermissionDenied("You are not assigned to this section.")


def get_academic_assessment(
    db: Session, assessment_id: uuid.UUID, principal: SignedInUser, missing: str = "Assessment not found."
) -> Assessment:
    """The assessment. One of another institution is `missing`, like one that does not exist."""
    assessment = db.get(Assessment, assessment_id)
    if assessment is None or assessment.section.institution_id != principal.institution_id:
        raise NotFound(missing)
    return assessment


def _course(db: Session, course_id: uuid.UUID, principal: SignedInUser) -> Course:
    course = db.get(Course, course_id)
    if course is None or course.institution_id != principal.institution_id:
        raise NotFound("Course not found.", code="COURSE_NOT_FOUND")
    return course


def _section(db: Session, section_id: uuid.UUID, principal: SignedInUser) -> Section:
    section = db.get(Section, section_id)
    if section is None:
        raise NotFound("Section not found.", code="SECTION_NOT_FOUND")
    _course(db, section.course_id, principal)
    return section


def _named(db: Session, model: type[Term] | type[Department], text: str, principal: SignedInUser) -> uuid.UUID:
    """The institution's term or department with this code or name."""
    wanted = text.strip().lower()
    found = db.scalar(select(model.id).where(
        model.institution_id == principal.institution_id,
        or_(func.lower(model.code) == wanted, func.lower(model.name) == wanted),
    ).order_by(model.code))
    if found is None:
        kind = model.__name__
        raise NotFound(f"{kind} not found.", code=f"{kind.upper()}_NOT_FOUND")
    return found


def create_academic_course(db: Session, data: CourseCreate, principal: SignedInUser) -> Course:
    if not _staff(principal):
        raise PermissionDenied("Only authorized course staff can create courses.")
    course = Course(
        institution_id=principal.institution_id,
        term_id=_named(db, Term, data.term, principal),
        department_id=_named(db, Department, data.department, principal),
        code=data.course_code, title=data.title, description=data.description, created_by=principal.id,
    )
    db.add(course)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise Conflict("A course with this code already exists for this term.", code="COURSE_CODE_EXISTS") from exc
    record_audit(db, "course.created", category="academic", actor_id=principal.id, institution_id=principal.institution_id, target_type="course", target_id=course.id, summary=f"Created course {course.code}")
    db.commit(); db.refresh(course)
    return course


def list_academic_courses(db: Session, principal: SignedInUser) -> list[Course]:
    stmt = select(Course).where(Course.status == "active").options(
        selectinload(Course.term), selectinload(Course.department))
    if principal.institution_id is None:
        stmt = stmt.where(Course.institution_id.is_(None))
    else:
        stmt = stmt.where(Course.institution_id == principal.institution_id)
    return list(db.scalars(stmt.order_by(Course.code)))


def create_academic_section(db: Session, course_id: uuid.UUID, data: SectionCreate, principal: SignedInUser) -> Section:
    if not _staff(principal):
        raise PermissionDenied("Only authorized course staff can create sections.")
    course = _course(db, course_id, principal)
    if data.instructor_id:
        instructor = db.get(User, data.instructor_id)
        if (
            instructor is None
            or instructor.institution_id != course.institution_id
            or not (user_role_keys(instructor) & {"instructor", "teaching_assistant"})
        ):
            raise ValidationFailed("Assigned user must be an instructor or teaching assistant in this institution.")
    section = Section(course_id=course.id, code=data.section_code, instructor_id=data.instructor_id,
                      schedule_info=data.schedule_info)
    db.add(section)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback(); raise Conflict("This section code already exists for the course.", code="SECTION_CODE_EXISTS") from exc
    record_audit(db, "section.created", category="academic", actor_id=principal.id, institution_id=principal.institution_id, target_type="section", target_id=section.id, summary=f"Created section {section.code}")
    db.commit(); db.refresh(section)
    return section


def enroll_academic_student(db: Session, section_id: uuid.UUID, student_id: uuid.UUID, principal: SignedInUser) -> Enrollment:
    if not _staff(principal):
        raise PermissionDenied("Only authorized course staff can enroll students.")
    section = _section(db, section_id, principal)
    student = db.get(User, student_id)
    if (
        student is None
        or student.institution_id != principal.institution_id
        or "student" not in user_role_keys(student)
    ):
        raise NotFound("Student not found in this institution.", code="STUDENT_NOT_FOUND")
    enrollment = Enrollment(section_id=section.id, student_id=student_id, enrolled_by=principal.id)
    db.add(enrollment)
    try:
        db.commit(); db.refresh(enrollment)
    except IntegrityError as exc:
        db.rollback(); raise Conflict("This student is already enrolled in the section.", code="ALREADY_ENROLLED") from exc
    return enrollment


def create_academic_assessment(db: Session, section_id: uuid.UUID, data: AssessmentCreate, principal: SignedInUser) -> Assessment:
    if not _staff(principal):
        raise PermissionDenied("Only authorized course staff can create assessments.")
    section = _section(db, section_id, principal)
    _check_teacher(db, section, principal)
    assessment = Assessment(section_id=section.id, created_by=principal.id, **_assessment_values(data))
    db.add(assessment)
    record_audit(db, "assessment.created", category="academic", actor_id=principal.id, institution_id=principal.institution_id, target_type="assessment", target_id=assessment.id, summary=f"Created {assessment.kind}: {assessment.title}")
    db.commit(); db.refresh(assessment)
    return assessment


def list_academic_assessments(db: Session, section_id: uuid.UUID, principal: SignedInUser) -> list[Assessment]:
    section = _section(db, section_id, principal)
    stmt = select(Assessment).where(Assessment.section_id == section.id)
    if not _staff(principal):
        enrollment = db.scalar(
            select(Enrollment).where(
                Enrollment.section_id == section.id,
                Enrollment.student_id == principal.id,
                Enrollment.status == "active",
            )
        )
        if enrollment is None:
            raise PermissionDenied("You are not enrolled in this section.")
        stmt = stmt.where(Assessment.state == "published")
    return list(db.scalars(stmt.order_by(Assessment.due_at)))


def update_academic_assessment(db: Session, assessment_id: uuid.UUID, data: AssessmentUpdate, principal: SignedInUser) -> Assessment:
    if not _staff(principal):
        raise PermissionDenied("Only authorized course staff can update assessments.")
    assessment = db.get(Assessment, assessment_id)
    if assessment is None:
        raise NotFound("Assessment not found.", code="ASSESSMENT_NOT_FOUND")
    section = _section(db, assessment.section_id, principal)
    _check_teacher(db, section, principal)
    for key, value in _assessment_values(data, exclude_unset=True).items():
        setattr(assessment, key, value)
    if assessment.release_at and assessment.available_until and assessment.available_until < assessment.release_at:
        raise ValidationFailed("Availability end must be after availability start.")
    if assessment.available_until and assessment.due_at < assessment.available_until:
        raise ValidationFailed("Due date must be on or after availability end.")
    assessment.version += 1
    record_audit(db, "assessment.updated", category="academic", actor_id=principal.id, institution_id=principal.institution_id, target_type="assessment", target_id=assessment.id, summary=f"Updated assessment {assessment.title}")
    db.commit(); db.refresh(assessment)
    return assessment


def delete_academic_assessment(db: Session, assessment_id: uuid.UUID, principal: SignedInUser) -> None:
    if not _staff(principal):
        raise PermissionDenied("Only authorized course staff can delete assessments.")
    assessment = db.get(Assessment, assessment_id)
    if assessment is None:
        raise NotFound("Assessment not found.", code="ASSESSMENT_NOT_FOUND")
    _check_teacher(db, _section(db, assessment.section_id, principal), principal)
    db.delete(assessment)
    record_audit(db, "assessment.deleted", category="academic", actor_id=principal.id, institution_id=principal.institution_id, target_type="assessment", target_id=assessment.id, summary=f"Deleted assessment {assessment.title}")
    db.commit()


# ==================================================================================================
# app.controllers.estimates
# ==================================================================================================


def _enrolled_assessment(db: Session, p: Principal, assessment_id: uuid.UUID) -> Assessment:
    a = assessment_or_404(db, p, assessment_id)
    if not (p.has_self("self.read") and is_enrolled(db, p.id, a.section_id)):
        raise PermissionDenied("Only students enrolled in this course have their own estimate.")
    return a


def my_estimate(db: Session, p: Principal, assessment_id: uuid.UUID) -> dict[str, Any]:
    """The student's own estimate (with history) beside the instructor's, their reported and timed hours."""
    a = _enrolled_assessment(db, p, assessment_id)
    rows = db.scalars(
        select(StudentEstimate)
        .where(StudentEstimate.student_id == p.id, StudentEstimate.assessment_id == a.id)
        .order_by(StudentEstimate.created_at.desc(), StudentEstimate.id.desc())
    )
    history = [{"hours": r.hours, "note": r.note, "at": r.created_at} for r in rows]
    reported = db.scalar(
        select(EffortLog.hours).where(EffortLog.student_id == p.id, EffortLog.assessment_id == a.id)
    )
    timed = (
        db.scalar(
            select(func.coalesce(func.sum(TimeEntry.accumulated_seconds), 0)).where(
                TimeEntry.student_id == p.id, TimeEntry.assessment_id == a.id
            )
        )
        or 0
    )
    return {
        "assessment_id": a.id,
        "current": history[0] if history else None,
        "history": history,
        "instructor_hours": float(a.estimated_effort_hours or 0),
        "reported_actual_hours": reported,
        "timer_hours": round(timed / 3600, 2),
    }


def set_my_estimate(
    db: Session, p: Principal, assessment_id: uuid.UUID, hours: float, note: str
) -> dict[str, Any]:
    """Every revision is kept; the instructor's estimate and the workload engine are unchanged."""
    a = _enrolled_assessment(db, p, assessment_id)
    if a.state != "published" or a.canceled_at is not None:
        raise Conflict("You can estimate published assessments only.", code="NOT_PUBLISHED")

    section = db.get(Section, a.section_id)

    if section is None:
        raise NotFound()

    ensure_writable(db, section)

    # Serialize revisions for this enrollment before checking for a duplicate.
    if (
        db.scalar(
            select(Enrollment)
            .where(
                Enrollment.student_id == p.id, Enrollment.section_id == a.section_id, Enrollment.status == "active"
            )
            .with_for_update()
        )
        is None
    ):
        raise NotFound()
    latest = db.scalar(
        select(StudentEstimate)
        .where(StudentEstimate.student_id == p.id, StudentEstimate.assessment_id == a.id)
        .order_by(StudentEstimate.created_at.desc(), StudentEstimate.id.desc())
        .limit(1)
    )
    if latest is None or latest.hours != hours or latest.note != note.strip():
        db.add(
            StudentEstimate(
                assessment_id=a.id,
                student_id=p.id,
                hours=hours,
                note=note.strip()[:300],
                created_at=max(utcnow(), latest.created_at + timedelta(microseconds=1)) if latest else utcnow(),
            )
        )
        db.flush()
    return my_estimate(db, p, assessment_id)


def _latest_active_estimate_hours(db: Session, assessment: Assessment) -> list[float]:
    active_student_ids = (
        select(Enrollment.student_id)
        .join(User, User.id == Enrollment.student_id)
        .where(
            User.status == "active",
            User.institution_id == assessment.section.institution_id,
            Enrollment.section_id == assessment.section_id,
            Enrollment.status == "active",
        )
    )

    latest = (
        select(
            StudentEstimate.hours,
            func.row_number()
            .over(
                partition_by=StudentEstimate.student_id,
                order_by=(StudentEstimate.created_at.desc(), StudentEstimate.id.desc()),
            )
            .label("rn"),
        )
        .where(
            StudentEstimate.assessment_id == assessment.id,
            StudentEstimate.student_id.in_(active_student_ids),
        )
        .subquery()
    )
    return [float(x) for x in db.scalars(select(latest.c.hours).where(latest.c.rn == 1))]


def _build_estimate_summary(assessment: Assessment, hours: list[float], min_n: int) -> dict[str, Any]:
    out: dict[str, Any] = {
        "assessment_id": assessment.id,
        "instructor_hours": float(assessment.estimated_effort_hours or 0),
        "students": len(hours),
        "suppressed": len(hours) < min_n,
        "min_cohort": min_n,
    }
    if hours and not out["suppressed"]:
        out["median_hours"] = round(statistics.median(hours), 1)
        out["mean_hours"] = round(statistics.fmean(hours), 1)
    return out


def estimate_summary(db: Session, p: Principal, assessment_id: uuid.UUID) -> dict[str, Any]:
    """Staff view of students' current estimates: aggregates only, suppressed for small groups."""
    a = assessment_or_404(db, p, assessment_id)
    require_section(db, p, "assessment.read", a.section_id)
    hours = _latest_active_estimate_hours(db, a)
    configured = institution_setting(db, p.institution_id, "analytics.min_cohort_size")
    # Invalid or single-person thresholds must not expose an individual estimate.
    try:
        min_n = int(str(configured))
    except ValueError:
        min_n = 10
    return _build_estimate_summary(a, hours, min_n if min_n >= 2 else 10)


# ==================================================================================================
# F09 project milestones, dependency validation and audit records.
# ==================================================================================================


def milestones(db: Session, p: Principal, assessment_id: uuid.UUID) -> list[dict[str, Any]]:
    """Milestones ordered by date, each with its dependencies and ordering warnings."""
    a = assessment_or_404(db, p, assessment_id)
    ids = [m.id for m in a.milestones]
    deps: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    if ids:
        for m, d in db.execute(
            select(MilestoneDependency.milestone_id, MilestoneDependency.depends_on_id).where(
                MilestoneDependency.milestone_id.in_(ids), MilestoneDependency.depends_on_id.in_(ids)
            )
        ):
            deps[m].append(d)
    by_id = {m.id: m for m in a.milestones}
    for prerequisites in deps.values():
        prerequisites.sort(key=lambda mid: (by_id[mid].position, mid))
    return [
        {
            "id": m.id,
            "title": m.title,
            "deliverable": m.deliverable,
            "due_at": m.due_at,
            "weight": m.weight,
            "progress": m.progress,
            "position": m.position,
            "depends_on": deps[m.id],
            "warnings": [
                f"Due before its dependency '{by_id[d].title}'."
                for d in deps[m.id]
                if d in by_id and by_id[d].due_at > m.due_at
            ],
        }
        for m in sorted(a.milestones, key=lambda m: (m.due_at, m.position, m.id))
    ]


def _depends_cycle(
    db: Session, milestone_id: uuid.UUID, depends_on: list[uuid.UUID], siblings: list[uuid.UUID]
) -> bool:
    graph: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    for m, d in db.execute(
        select(MilestoneDependency.milestone_id, MilestoneDependency.depends_on_id).where(
            MilestoneDependency.milestone_id.in_(siblings), MilestoneDependency.depends_on_id.in_(siblings)
        )
    ):
        graph[m].add(d)
    graph[milestone_id] = set(depends_on)
    seen: set[uuid.UUID] = set()
    stack = list(depends_on)
    while stack:
        node = stack.pop()
        if node == milestone_id:
            return True
        if node not in seen:
            seen.add(node)
            stack.extend(graph[node])
    return False


def _validate_milestone_dependencies(
    project: Assessment, milestone: Milestone | None, depends_on: list[uuid.UUID]
) -> list[uuid.UUID]:
    if len(depends_on) != len(set(depends_on)):
        raise ValidationFailed("Duplicate milestone dependencies are not allowed.")
    siblings = [m.id for m in project.milestones]
    if not set(depends_on) <= set(siblings) or (milestone and milestone.id in depends_on):
        raise ValidationFailed("Dependencies must be other milestones of the same project.")
    return siblings


def _replace_milestone_dependencies(db: Session, milestone_id: uuid.UUID, depends_on: list[uuid.UUID]) -> None:
    db.execute(delete(MilestoneDependency).where(MilestoneDependency.milestone_id == milestone_id))
    db.add_all(MilestoneDependency(milestone_id=milestone_id, depends_on_id=d) for d in depends_on)


def save_milestone(
    db: Session,
    p: Principal,
    fields: dict[str, Any],
    *,
    assessment_id: uuid.UUID | None = None,
    milestone_id: uuid.UUID | None = None,
) -> list[dict[str, Any]]:
    """Create (assessment_id) or edit (milestone_id) a project milestone; dependencies may not form a loop."""
    milestone = db.get(Milestone, milestone_id) if milestone_id else None
    if milestone_id and milestone is None:
        raise NotFound()
    project_id = milestone.assessment_id if milestone else assessment_id
    if project_id is None:
        raise NotFound()
    a = assessment_or_404(db, p, project_id)

    require_section(db, p, "assessment.update", a.section_id)
    # Serialize sibling position assignment and graph validation on this project.
    # Reload after waiting so the graph includes the preceding writer's changes.
    db.refresh(a, with_for_update=True)
    if milestone is not None:
        db.refresh(milestone)
    section = db.get(Section, a.section_id)
    if section is None:
        raise NotFound()
    ensure_writable(db, section)

    if a.kind != "project":
        raise ValidationFailed("Milestones are available for projects.")
    if fields["due_at"] > a.due_at:
        raise ValidationFailed("A milestone must be due on or before the project's due date.")

    changes = fields.copy()
    depends_on = changes.pop("depends_on")
    siblings = _validate_milestone_dependencies(a, milestone, depends_on)
    if milestone is None:
        milestone = Milestone(assessment_id=a.id, position=len(a.milestones))
        db.add(milestone)
    for key, value in changes.items():
        setattr(milestone, key, value)
    db.flush()
    if _depends_cycle(db, milestone.id, depends_on, siblings):
        raise ValidationFailed("These dependencies would create a loop.", code="DEPENDENCY_CYCLE")
    _replace_milestone_dependencies(db, milestone.id, depends_on)
    audit(
        db,
        p,
        "academic.milestone_saved",
        "academic",
        f"Milestone '{milestone.title}' saved",
        target_type="assessment",
        target_id=a.id,
    )
    db.flush()
    db.refresh(a)
    return milestones(db, p, a.id)
