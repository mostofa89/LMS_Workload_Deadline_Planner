"""F04 course and section management."""

from __future__ import annotations

import csv
import io
import uuid
from datetime import date
from typing import Any

from email_validator import EmailNotValidError, validate_email
from sqlalchemy import select, update
from sqlalchemy.orm import Session, selectinload

from app.controllers import course_queries as h
from app.controllers.course_access import (
    TA_CAPS,
    Principal,
    can_on_department,
    can_on_section,
    can_read_section,
    enrolled_section_ids_stmt,
    ensure_writable,
    require_section,
    section_ctx,
    section_ids_stmt,
)
from app.controllers.course_queries import (
    current_term,
    role_keys_by_user,
    user_by_email,
)
from app.controllers.exceptions import Conflict, NotFound, PermissionDenied
from app.controllers.exceptions import ValidationFailed as InputError
from app.controllers.roles import get_role
from app.database import utcnow
from app.models import (
    Cohort,
    Course,
    CourseLesson,
    CourseModule,
    Department,
    Enrollment,
    Holiday,
    LessonProgress,
    Role,
    Section,
    Term,
    User,
    UserRole,
)

MAX_IMPORT_ROWS = 5000


class ValidationFailed(InputError):
    """F04 validates domain inputs with 422 while retaining the destination error envelope."""

    def __init__(self, message: str, code: str = "VALIDATION_FAILED"):
        super().__init__(message, code=code, status_code=422)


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
    h.audit(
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
    h.audit(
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
    h.audit(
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
    h.audit(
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
    h.audit(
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
            out.append(_course_record(course, [h.section_record(s, p) for s in sections]))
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
    h.audit(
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
    h.audit(
        db,
        p,
        "academic.section_created",
        "academic",
        f"Section {course.code}-{code} created",
        target_type="section",
        target_id=section.id,
    )
    return h.section_record(section, p)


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
    if not h.is_student(db, user.id):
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
    h.audit(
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
    h.audit(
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
        h.audit(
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
    h.audit(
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
    h.audit(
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
    return h.course_cards(db, p, h.readable_sections(db, p), utcnow())


def course_detail(db: Session, p: Principal, section_id: uuid.UUID) -> dict[str, Any]:
    return h.course_cards(db, p, [h.section_or_404(db, p, section_id)], utcnow())[0]


def course_catalog(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Every open section of the current terms, for students choosing courses."""
    if not h.is_student(db, p.id):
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
        {**card, "enrolled": uuid.UUID(card["id"]) in mine} for card in h.course_cards(db, p, sections, utcnow())
    ]


def self_enroll(db: Session, p: Principal, section_id: uuid.UUID) -> dict[str, Any]:
    if not h.is_student(db, p.id):
        raise PermissionDenied("Only students can enroll in courses.")
    section = db.get(Section, section_id)
    if section is None or section.course.institution_id != p.institution_id:
        raise NotFound("We couldn't find that course.")
    ensure_writable(db, section)
    enrollment = _enroll(db, p, section, p.user, "self")
    return {"id": str(enrollment.id), "sectionId": str(section.id), "status": enrollment.status}


def course_modules(db: Session, p: Principal, section_id: uuid.UUID) -> list[dict[str, Any]]:
    section = h.section_or_404(db, p, section_id)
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
