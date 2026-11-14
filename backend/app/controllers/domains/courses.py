"""Course and section management (F4): terms, departments, programs, cohorts, courses, sections, enrollment
and roster import."""

# Course, section and enrollment use cases (incl. validated CSV import).

from __future__ import annotations

import csv
import io
import uuid
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from email_validator import EmailNotValidError, validate_email
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.controllers.actions import sync_assignment
from app.controllers.constants import (
    MAX_IMPORT_ROWS,
)
from app.controllers.controllers import record
from app.controllers.domains.access_control import drop_assignment
from app.controllers.domains.identity import _lesson_counts, _user_from_mfa_token
from app.controllers.domains.ml_models import predict_risk
from app.controllers.formatting import (
    _iso,
    _letter,
)
from app.controllers.permissions import (
    SYSTEM_ROLES,
    Principal,
    _manages_institution,
    can_on_department,
    ensure_writable,
    is_enrolled,
    readable_section_ids_stmt,
    section_ids_stmt,
)
from app.controllers.queries import (
    _attendance_pct,
    _instructor_of,
    _score_pct,
    _section_or_404,
    _workload_students,
    get_role,
    is_student,
    section_students,
    section_user_role,
)
from app.models.models import (
    Assessment,
    Cohort,
    Course,
    CourseModule,
    Department,
    EffortLog,
    Enrollment,
    Holiday,
    LessonProgress,
    Program,
    Section,
    Submission,
    Term,
    TimeEntry,
    User,
    UserRole,
)
from app.utils import (
    Conflict,
    NotFound,
    PermissionDenied,
    ValidationFailed,
    utcnow,
)
from app.views.schemas import (
    HolidayIn,
    ImportReport,
    ImportRowError,
    TermIn,
    TermPatch,
)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def enrollment_user(db: Session, mfa_token: str) -> User:
    return _user_from_mfa_token(db, mfa_token, "mfa_enroll")


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def enroll(db: Session, actor: Principal, section: Section, student_id: uuid.UUID, source: str = "staff") -> Enrollment:
    ensure_writable(db, section)
    student = db.get(User, student_id)
    if student is None or student.institution_id != actor.institution_id:
        raise NotFound("We couldn't find that student.")
    if not is_student(db, student_id):
        raise ValidationFailed("Only accounts with the Student role can be enrolled.", code="NOT_A_STUDENT")
    e = db.scalar(select(Enrollment).where(Enrollment.section_id == section.id, Enrollment.student_id == student_id))
    if e is None:
        e = Enrollment(section_id=section.id, student_id=student_id, source=source)
        db.add(e)
    elif e.status == "active":
        raise Conflict("This student is already enrolled.", code="ALREADY_ENROLLED")
    e.status = "active"
    db.flush()
    record(
        db,
        "academic.enrolled",
        category="academic",
        actor_id=actor.id,
        institution_id=actor.institution_id,
        target_type="section",
        target_id=section.id,
        ip=actor.ip,
        summary="Student enrolled",
        meta={"student_id": str(student_id), "source": source},
    )
    return e


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def drop(db: Session, actor: Principal, section: Section, student_id: uuid.UUID) -> None:
    ensure_writable(db, section)
    e = db.scalar(
        select(Enrollment).where(
            Enrollment.section_id == section.id, Enrollment.student_id == student_id, Enrollment.status == "active"
        )
    )
    if e is None:
        raise NotFound("This student isn't enrolled in the section.")
    e.status = "dropped"
    record(
        db,
        "academic.dropped",
        category="academic",
        actor_id=actor.id,
        institution_id=actor.institution_id,
        target_type="section",
        target_id=section.id,
        ip=actor.ip,
        summary="Student dropped",
        meta={"student_id": str(student_id)},
    )


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def import_csv(db: Session, actor: Principal, section: Section, content: bytes, dry_run: bool) -> ImportReport:
    """All-or-nothing: every row is validated first. If any row fails,
    nothing is written and the full row-level report is returned."""
    ensure_writable(db, section)
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValidationFailed("Save the file as UTF-8 CSV and upload it again.", code="CSV_ENCODING") from exc
    reader = csv.DictReader(io.StringIO(text))
    headers = [h.strip().lower() for h in (reader.fieldnames or [])]
    if "email" not in headers:
        raise ValidationFailed("The file needs an 'email' column header.", code="CSV_MISSING_COLUMN")
    errors: list[ImportRowError] = []
    to_enroll: list[uuid.UUID] = []
    already = 0
    seen: set[str] = set()
    rows = list(reader)
    if len(rows) > MAX_IMPORT_ROWS:
        raise ValidationFailed(f"Import at most {MAX_IMPORT_ROWS} rows per file.", code="CSV_TOO_LARGE")
    for i, raw in enumerate(rows, start=2):  # row 1 is the header
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items()}
        email = row.get("email", "")
        if not email:
            errors.append(ImportRowError(row=i, value="", error="Email is empty."))
            continue
        try:
            email = validate_email(email, check_deliverability=False).normalized.lower()
        except EmailNotValidError:
            errors.append(ImportRowError(row=i, value=email[:100], error="Not a valid email address."))
            continue
        if email in seen:
            errors.append(ImportRowError(row=i, value=email, error="Duplicate of an earlier row."))
            continue
        seen.add(email)
        user = db.scalar(select(User).where(User.email == email, User.institution_id == actor.institution_id))
        if user is None:
            errors.append(ImportRowError(row=i, value=email, error="No account with this email."))
            continue
        if not is_student(db, user.id):
            errors.append(ImportRowError(row=i, value=email, error="This account isn't a student."))
            continue
        existing = db.scalar(
            select(Enrollment).where(Enrollment.section_id == section.id, Enrollment.student_id == user.id)
        )
        if existing and existing.status == "active":
            already += 1
            continue
        to_enroll.append(user.id)
    applied = not errors and not dry_run
    if applied:
        for sid in to_enroll:
            e = db.scalar(select(Enrollment).where(Enrollment.section_id == section.id, Enrollment.student_id == sid))
            if e is None:
                db.add(Enrollment(section_id=section.id, student_id=sid, source="csv"))
            else:
                e.status, e.source = "active", "csv"
        record(
            db,
            "academic.roster_imported",
            category="academic",
            actor_id=actor.id,
            institution_id=actor.institution_id,
            target_type="section",
            target_id=section.id,
            ip=actor.ip,
            summary=f"CSV import: {len(to_enroll)} enrolled",
            meta={"rows": len(rows), "enrolled": len(to_enroll)},
        )
    return ImportReport(
        applied=applied,
        total_rows=len(rows),
        enrolled=len(to_enroll) if applied else 0,
        already_enrolled=already,
        errors=errors,
    )


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def set_staff(
    db: Session,
    actor: Principal,
    section: Section,
    user_id: uuid.UUID,
    role_key: str,
    granted: list[str] | None,
    actor_is_admin: bool,
) -> UserRole:
    if role_key == "instructor" and not actor_is_admin:
        raise PermissionDenied("Only administrators can assign instructors.")
    ta_caps = set(SYSTEM_ROLES["teaching_assistant"]["caps"])  # type: ignore[call-overload]
    if role_key == "teaching_assistant" and granted is not None and not set(granted) <= ta_caps:
        raise ValidationFailed("Teaching assistants can only receive TA capabilities.")
    user = db.get(User, user_id)
    if user is None or user.institution_id != actor.institution_id:
        raise NotFound()
    if user.id == actor.id:
        raise PermissionDenied("You can't change your own access.")
    role = get_role(db, actor.institution_id, role_key)
    ur = section_user_role(db, user_id, role.id, section.id)
    before = ur.granted_capabilities if ur else None
    if ur is None:
        ur = UserRole(user_id=user_id, role_id=role.id, scope_type="section", scope_id=section.id, created_by=actor.id)
        db.add(ur)
    ur.granted_capabilities = granted
    db.flush()
    sync_assignment(db, ur, role_key, actor.id)
    record(
        db,
        "access.section_staff_set",
        category="access",
        actor_id=actor.id,
        institution_id=actor.institution_id,
        target_type="user",
        target_id=user_id,
        ip=actor.ip,
        summary=f"{role_key} assigned to section",
        meta={"section_id": str(section.id), "before": before, "after": granted},
    )
    return ur


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def remove_staff(
    db: Session, actor: Principal, section: Section, user_id: uuid.UUID, role_key: str, actor_is_admin: bool
) -> None:
    if role_key == "instructor" and not actor_is_admin:
        raise PermissionDenied("Only administrators can remove instructors.")
    if user_id == actor.id:
        raise PermissionDenied("You can't change your own access.")
    role = get_role(db, actor.institution_id, role_key)
    ur = section_user_role(db, user_id, role.id, section.id)
    if ur is None:
        raise NotFound()
    db.delete(ur)
    drop_assignment(db, user_id, role_key, section.id)
    db.flush()
    record(
        db,
        "access.section_staff_removed",
        category="access",
        actor_id=actor.id,
        institution_id=actor.institution_id,
        target_type="user",
        target_id=user_id,
        ip=actor.ip,
        summary=f"{role_key} removed from section",
        meta={"section_id": str(section.id)},
    )


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def courses_in_scope(db: Session, p: Principal, include_archived: bool = False) -> list[tuple[Course, list[Section]]]:
    """Courses the caller manages (course.manage on the department: every section) or teaches/reads as staff
    (course.read on a section: those sections only), each with the sections they may see."""

    readable = set(db.scalars(section_ids_stmt(p, "course.read")))
    stmt = select(Course).where(Course.institution_id == p.institution_id)
    if not include_archived:
        stmt = stmt.where(Course.status == "active")
    out: list[tuple[Course, list[Section]]] = []
    for c in db.scalars(stmt.order_by(Course.code).limit(1000)):
        manages = can_on_department(p, "course.manage", c.department_id)
        secs = [s for s in c.sections if manages or s.id in readable]
        if manages or secs:
            out.append((c, sorted(secs, key=lambda x: x.code)))
    return out


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def archive_term(db: Session, actor: Principal, term: Term) -> int:
    if term.status == "archived":
        raise Conflict("This term is already archived.")
    term.status = "archived"
    n = db.execute(update(Course).where(Course.term_id == term.id).values(status="archived")).rowcount  # type: ignore[attr-defined]
    record(
        db,
        "academic.term_archived",
        category="academic",
        actor_id=actor.id,
        institution_id=actor.institution_id,
        target_type="term",
        target_id=term.id,
        ip=actor.ip,
        summary=f"Term {term.code} archived ({n} courses)",
    )
    return int(n or 0)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
def create_term(db: Session, actor: Principal, body: TermIn) -> Term:
    if db.scalar(select(Term.id).where(Term.institution_id == actor.institution_id, Term.code == body.code)):
        raise Conflict("A term with this code already exists.", code="TERM_EXISTS")
    t = Term(institution_id=actor.institution_id, **body.model_dump())
    db.add(t)
    db.flush()
    record(
        db,
        "academic.term_created",
        category="academic",
        actor_id=actor.id,
        institution_id=actor.institution_id,
        target_type="term",
        target_id=t.id,
        ip=actor.ip,
        summary=f"Term {t.code} created",
    )
    return t


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
def update_term(db: Session, actor: Principal, t: Term, body: TermPatch) -> Term:
    if t.status == "archived":
        raise Conflict("This term is archived and read-only.", code="TERM_ARCHIVED")
    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    start, end = changes.get("start_date", t.start_date), changes.get("end_date", t.end_date)
    if end <= start:
        raise ValidationFailed("The end date must be after the start date.")
    before = {k: str(getattr(t, k)) for k in changes}
    for k, val in changes.items():
        setattr(t, k, val)
    record(
        db,
        "academic.term_updated",
        category="academic",
        actor_id=actor.id,
        institution_id=actor.institution_id,
        target_type="term",
        target_id=t.id,
        ip=actor.ip,
        summary=f"Term {t.code} updated",
        meta={"before": before, "after": {k: str(val) for k, val in changes.items()}},
    )
    return t


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
# Feature F25 / FR-25 — Audit Logs and System Configuration (Owner: Member 1)
def create_holiday(db: Session, actor: Principal, body: HolidayIn) -> Holiday:
    if db.scalar(select(Holiday.id).where(Holiday.institution_id == actor.institution_id, Holiday.day == body.day)):
        raise Conflict("There's already a holiday on that day.", code="HOLIDAY_EXISTS")
    h = Holiday(institution_id=actor.institution_id, **body.model_dump())
    db.add(h)
    db.flush()
    record(
        db,
        "config.holiday_added",
        category="config",
        actor_id=actor.id,
        institution_id=actor.institution_id,
        target_type="holiday",
        target_id=h.id,
        ip=actor.ip,
        summary=f"Holiday {h.day.isoformat()} ({h.name}) added",
    )
    return h


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def delete_holiday(db: Session, actor: Principal, h: Holiday) -> None:
    record(
        db,
        "config.holiday_removed",
        category="config",
        actor_id=actor.id,
        institution_id=actor.institution_id,
        target_type="holiday",
        target_id=h.id,
        ip=actor.ip,
        summary=f"Holiday {h.day.isoformat()} ({h.name}) removed",
    )
    db.delete(h)


def score_institution(db: Session, institution_id: uuid.UUID, limit: int = 5000) -> dict[str, int]:
    """Nightly batch: refresh risk scores for actively enrolled students."""
    ids = list(
        db.scalars(
            select(Enrollment.student_id)
            .join(User, User.id == Enrollment.student_id)
            .where(Enrollment.status == "active", User.institution_id == institution_id, User.status == "active")
            .distinct()
            .limit(limit)
        )
    )
    counts: dict[str, int] = defaultdict(int)
    for sid in ids:
        u = db.get(User, sid)
        if u is None:
            continue
        counts[predict_risk(db, u)["level"]] += 1
    return dict(counts)


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def _sections_for(db: Session, p: Principal, cap: str = "course.read") -> list[Section]:
    ids = list(db.scalars(readable_section_ids_stmt(p, cap)))
    if not ids:
        return []
    return list(
        db.scalars(
            select(Section)
            .join(Course, Course.id == Section.course_id)
            .where(Section.id.in_(ids), Course.institution_id == p.institution_id)
            .order_by(Course.code, Section.code)
        )
    )


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def _course_out(db: Session, p: Principal, sec: Section, now: datetime) -> dict[str, Any]:
    c = sec.course
    me_student = is_enrolled(db, p.id, sec.id)
    student_ids = [p.id] if me_student else list(section_students(db, sec.id))
    who = p.id if me_student else None
    inst = _instructor_of(db, sec.id)
    assessments = db.execute(
        select(Assessment.id, Assessment.title, Assessment.due_at).where(
            Assessment.section_id == sec.id, Assessment.state == "published", Assessment.canceled_at.is_(None)
        )
    ).all()
    upcoming = sorted((a for a in assessments if a.due_at > now), key=lambda a: a.due_at)
    if me_student:
        completed = (
            db.scalar(
                select(func.count()).where(
                    Submission.student_id == p.id, Submission.assessment_id.in_([a.id for a in assessments])
                )
            )
            if assessments
            else 0
        ) or 0
    else:
        completed = sum(1 for a in assessments if a.due_at <= now)
    modules, lessons, progress = _lesson_counts(db, c.id, student_ids)
    score = _score_pct(db, sec.id, who)
    recent = _score_pct(db, sec.id, who, since=now - timedelta(days=30))
    before = _score_pct(db, sec.id, who, since=now - timedelta(days=60), until=now - timedelta(days=30))
    t = c.term
    today = now.date()
    status = "upcoming" if t.start_date > today else "completed" if t.end_date < today else "active"
    remaining = round(lessons * (1 - progress / 100)) if lessons else 0
    return {
        "id": str(sec.id),
        "code": c.code,
        "section": sec.code,
        "name": c.title,
        "instructor": inst.full_name if inst else "Not assigned",
        "instructorEmail": inst.email if inst else "",
        "department": c.department.name,
        "semester": t.name,
        "credits": float(c.credits),
        "progress": progress,
        "totalModules": modules,
        "totalAssignments": len(assessments),
        "completedAssignments": completed,
        "nextDeadline": _iso(upcoming[0].due_at) if upcoming else None,
        "nextDeadlineTitle": upcoming[0].title if upcoming else None,
        "status": status,
        "color": c.color,
        "icon": c.icon,
        "description": c.description,
        "objectives": list(c.objectives or []),
        "enrolledStudents": db.scalar(
            select(func.count()).where(Enrollment.section_id == sec.id, Enrollment.status == "active")
        )
        or 0,
        "attendance": _attendance_pct(db, sec.id, who) or 0.0,
        "performanceScore": score or 0.0,
        "improvement": round(recent - before, 1) if recent is not None and before is not None else 0.0,
        "remainingLessons": remaining,
        "grade": _letter(score) if me_student else None,
        "schedule": list(sec.schedule or []),
    }


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def ui_courses(db: Session, p: Principal) -> list[dict[str, Any]]:
    now = utcnow()
    return [_course_out(db, p, s, now) for s in _sections_for(db, p)]


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def ui_course_catalog(db: Session, p: Principal) -> list[dict[str, Any]]:
    if not is_student(db, p.id):
        raise PermissionDenied("Only students can browse the enrollment catalog.")
    rows = db.scalars(
        select(Section)
        .join(Course, Course.id == Section.course_id)
        .join(Term, Term.id == Course.term_id)
        .where(
            Course.institution_id == p.institution_id,
            Course.status == "active",
            Term.status == "active",
        )
        .order_by(Course.code, Section.code)
    ).all()
    return [
        {
            **_course_out(db, p, section, utcnow()),
            "enrolled": is_enrolled(db, p.id, section.id),
        }
        for section in rows
    ]


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def ui_enroll_in_course(db: Session, p: Principal, section_id: uuid.UUID) -> dict[str, Any]:
    if not is_student(db, p.id):
        raise PermissionDenied("Only students can enroll in courses.")
    section = db.get(Section, section_id)
    if section is None or section.course.institution_id != p.institution_id:
        raise NotFound("We couldn't find that course.")
    enrollment = enroll(db, p, section, p.id, source="self")
    db.commit()
    return {"id": str(enrollment.id), "sectionId": str(section.id), "status": enrollment.status}


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def ui_course(db: Session, p: Principal, section_id: uuid.UUID) -> dict[str, Any]:
    return _course_out(db, p, _section_or_404(db, p, section_id), utcnow())


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def ui_course_modules(db: Session, p: Principal, section_id: uuid.UUID) -> list[dict[str, Any]]:
    sec = _section_or_404(db, p, section_id)
    done = set(db.scalars(select(LessonProgress.lesson_id).where(LessonProgress.student_id == p.id)))
    out = []
    for m in db.scalars(
        select(CourseModule).where(CourseModule.course_id == sec.course_id).order_by(CourseModule.position)
    ):
        lessons = [
            {
                "id": str(lsn.id),
                "title": lsn.title,
                "duration": f"{lsn.duration_minutes // 60}:{lsn.duration_minutes % 60:02d}:00"
                if lsn.duration_minutes >= 60
                else f"{lsn.duration_minutes}:00",
                "type": lsn.kind,
                "completed": lsn.id in done,
            }
            for lsn in m.lessons
        ]
        out.append(
            {
                "id": str(m.id),
                "title": m.title,
                "lessons": lessons,
                "completed": bool(lessons) and all(x["completed"] for x in lessons),
            }
        )
    return out


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
# Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
def ui_workload_by_course(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Estimated hours of the next four weeks by course, against hours actually logged (own time
    entries for a student; the reported effort of students for staff)."""
    students = _workload_students(db, p)
    now = utcnow()
    secs = {s.id: s for s in _sections_for(db, p)} if not (len(students) == 1 and students[0].id == p.id) else {}
    if not secs:
        secs = {
            s.id: s
            for s in db.scalars(
                select(Section)
                .join(Enrollment, Enrollment.section_id == Section.id)
                .where(Enrollment.student_id == p.id, Enrollment.status == "active")
            )
        }
    ids = [s.id for s in students]
    out = []
    for sec in secs.values():
        est = (
            db.scalar(
                select(func.coalesce(func.sum(Assessment.estimated_effort_hours), 0)).where(
                    Assessment.section_id == sec.id,
                    Assessment.state == "published",
                    Assessment.canceled_at.is_(None),
                    Assessment.due_at >= now - timedelta(days=28),
                    Assessment.due_at < now + timedelta(days=28),
                )
            )
            or 0
        )
        actual_secs = (
            db.scalar(
                select(func.coalesce(func.sum(TimeEntry.accumulated_seconds), 0))
                .join(Assessment, Assessment.id == TimeEntry.assessment_id)
                .where(Assessment.section_id == sec.id, TimeEntry.student_id.in_(ids))
            )
            or 0
        )
        logged = float(
            db.scalar(
                select(func.coalesce(func.sum(EffortLog.hours), 0))
                .join(Assessment, Assessment.id == EffortLog.assessment_id)
                .where(Assessment.section_id == sec.id, EffortLog.student_id.in_(ids))
            )
            or 0
        )
        actual = actual_secs / 3600 + logged
        out.append(
            {
                "courseId": str(sec.id),
                "courseCode": sec.course.code,
                "courseName": sec.course.title,
                "courseColor": sec.course.color,
                "estimatedHours": round(float(est), 1),
                "actualHours": round(actual / max(1, len(ids)), 1),
                "percentage": 0.0,
            }
        )
    total = sum(r["estimatedHours"] for r in out) or 1.0
    for r in out:
        r["percentage"] = round(100 * r["estimatedHours"] / total, 1)
    return sorted(out, key=lambda r: -r["estimatedHours"])


def create_department(db: Session, p: Principal, fields: dict[str, Any]) -> Department:
    if not _manages_institution(p):
        raise PermissionDenied()
    d = Department(institution_id=p.institution_id, **fields)
    db.add(d)
    db.flush()
    return d


def create_program(db: Session, p: Principal, fields: dict[str, Any]) -> Program:
    dept = db.get(Department, fields["department_id"])
    if dept is None or dept.institution_id != p.institution_id or not can_on_department(p, "course.manage", dept.id):
        raise PermissionDenied()
    pr = Program(institution_id=p.institution_id, **fields)
    db.add(pr)
    db.flush()
    return pr


def create_cohort(db: Session, p: Principal, fields: dict[str, Any]) -> Cohort:
    prog = db.get(Program, fields["program_id"])
    if prog is None or prog.institution_id != p.institution_id:
        raise NotFound()
    c = Cohort(institution_id=p.institution_id, **fields)
    db.add(c)
    db.flush()
    return c


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def create_course(db: Session, p: Principal, fields: dict[str, Any]) -> Course:
    """A course in a department the caller manages, in a term that isn't archived."""

    dept = db.get(Department, fields["department_id"])
    term = db.get(Term, fields["term_id"])
    if dept is None or term is None or dept.institution_id != p.institution_id:
        raise NotFound()
    if not can_on_department(p, "course.manage", dept.id):
        raise PermissionDenied()
    if term.status == "archived":
        raise ValidationFailed("You can't add courses to an archived term.")
    c = Course(institution_id=p.institution_id, **fields)
    db.add(c)
    db.flush()
    return c


# Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)
def create_section(
    db: Session,
    p: Principal,
    course_id: uuid.UUID,
    code: str,
    cohort_id: uuid.UUID | None,
    schedule: list[dict[str, Any]],
) -> Section:
    c = db.get(Course, course_id)
    if c is None or c.institution_id != p.institution_id:
        raise NotFound()
    if not can_on_department(p, "course.manage", c.department_id):
        raise PermissionDenied()
    s = Section(course_id=c.id, code=code, cohort_id=cohort_id, schedule=schedule)
    db.add(s)
    db.flush()
    return s
