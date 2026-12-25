"""Academic structure and assessment operations (F4 foundation and F5)."""

from __future__ import annotations

import uuid
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.controllers.audit import record as audit_record
from app.controllers.exceptions import Conflict, NotFound, PermissionDenied, ValidationFailed
from app.models import Assessment, Course, Enrollment, Section, User
from app.controllers.roles import user_role_keys
from app.views.academic_schemas import AssessmentCreate, AssessmentUpdate, CourseCreate, SectionCreate
from app.views.schemas import Principal


def _staff(principal: Principal) -> bool:
    return bool(set(principal.roles) & {"instructor", "teaching_assistant", "coordinator", "department_head", "registrar", "admin", "superadmin"})


def _course(db: Session, course_id: uuid.UUID, principal: Principal) -> Course:
    course = db.get(Course, course_id)
    if course is None or course.institution_id != principal.institution_id:
        raise NotFound("Course not found.", code="COURSE_NOT_FOUND")
    return course


def _section(db: Session, section_id: uuid.UUID, principal: Principal) -> Section:
    section = db.get(Section, section_id)
    if section is None:
        raise NotFound("Section not found.", code="SECTION_NOT_FOUND")
    _course(db, section.course_id, principal)
    return section


def create_course(db: Session, data: CourseCreate, principal: Principal) -> Course:
    if not _staff(principal):
        raise PermissionDenied("Only authorized course staff can create courses.")
    course = Course(**data.model_dump(), institution_id=principal.institution_id, created_by=principal.id)
    db.add(course)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise Conflict("A course with this code already exists for this term.", code="COURSE_CODE_EXISTS") from exc
    audit_record(db, "course.created", category="academic", actor_id=principal.id, institution_id=principal.institution_id, target_type="course", target_id=course.id, summary=f"Created course {course.course_code}")
    db.commit(); db.refresh(course)
    return course


def list_courses(db: Session, principal: Principal) -> list[Course]:
    stmt = select(Course).where(Course.is_active.is_(True))
    if principal.institution_id is None:
        stmt = stmt.where(Course.institution_id.is_(None))
    else:
        stmt = stmt.where(Course.institution_id == principal.institution_id)
    return list(db.scalars(stmt.order_by(Course.course_code)))


def create_section(db: Session, course_id: uuid.UUID, data: SectionCreate, principal: Principal) -> Section:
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
    section = Section(course_id=course.id, **data.model_dump())
    db.add(section)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback(); raise Conflict("This section code already exists for the course.", code="SECTION_CODE_EXISTS") from exc
    audit_record(db, "section.created", category="academic", actor_id=principal.id, institution_id=principal.institution_id, target_type="section", target_id=section.id, summary=f"Created section {section.section_code}")
    db.commit(); db.refresh(section)
    return section


def enroll_student(db: Session, section_id: uuid.UUID, student_id: uuid.UUID, principal: Principal) -> Enrollment:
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


def create_assessment(db: Session, section_id: uuid.UUID, data: AssessmentCreate, principal: Principal) -> Assessment:
    if not _staff(principal):
        raise PermissionDenied("Only authorized course staff can create assessments.")
    section = _section(db, section_id, principal)
    if principal.roles == ["instructor"] and section.instructor_id not in (None, principal.id):
        raise PermissionDenied("You are not assigned to this section.")
    assessment = Assessment(section_id=section.id, created_by=principal.id, **data.model_dump())
    db.add(assessment)
    audit_record(db, "assessment.created", category="academic", actor_id=principal.id, institution_id=principal.institution_id, target_type="assessment", target_id=assessment.id, summary=f"Created {assessment.assessment_type}: {assessment.title}")
    db.commit(); db.refresh(assessment)
    return assessment


def list_assessments(db: Session, section_id: uuid.UUID, principal: Principal) -> list[Assessment]:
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
        stmt = stmt.where(Assessment.status == "published")
    return list(db.scalars(stmt.order_by(Assessment.due_at)))


def update_assessment(db: Session, assessment_id: uuid.UUID, data: AssessmentUpdate, principal: Principal) -> Assessment:
    if not _staff(principal):
        raise PermissionDenied("Only authorized course staff can update assessments.")
    assessment = db.get(Assessment, assessment_id)
    if assessment is None:
        raise NotFound("Assessment not found.", code="ASSESSMENT_NOT_FOUND")
    section = _section(db, assessment.section_id, principal)
    if principal.roles == ["instructor"] and section.instructor_id not in (None, principal.id):
        raise PermissionDenied("You are not assigned to this section.")
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(assessment, key, value)
    if assessment.available_from and assessment.available_until and assessment.available_until < assessment.available_from:
        raise ValidationFailed("Availability end must be after availability start.")
    if assessment.available_until and assessment.due_at < assessment.available_until:
        raise ValidationFailed("Due date must be on or after availability end.")
    audit_record(db, "assessment.updated", category="academic", actor_id=principal.id, institution_id=principal.institution_id, target_type="assessment", target_id=assessment.id, summary=f"Updated assessment {assessment.title}")
    db.commit(); db.refresh(assessment)
    return assessment


def delete_assessment(db: Session, assessment_id: uuid.UUID, principal: Principal) -> None:
    if not _staff(principal):
        raise PermissionDenied("Only authorized course staff can delete assessments.")
    assessment = db.get(Assessment, assessment_id)
    if assessment is None:
        raise NotFound("Assessment not found.", code="ASSESSMENT_NOT_FOUND")
    _section(db, assessment.section_id, principal)
    db.delete(assessment)
    audit_record(db, "assessment.deleted", category="academic", actor_id=principal.id, institution_id=principal.institution_id, target_type="assessment", target_id=assessment.id, summary=f"Deleted assessment {assessment.title}")
    db.commit()
