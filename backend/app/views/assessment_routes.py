"""HTTP endpoints for course structure and F5 assessment management."""

from __future__ import annotations

import uuid
from fastapi import Depends
from sqlalchemy.orm import Session

from app.controllers import academics
from app.database import get_db
from app.views.academic_schemas import (
    AssessmentCreate,
    AssessmentUpdate,
    CourseCreate,
    EnrollmentCreate,
    SectionCreate,
)
from app.views.helpers import get_principal
from app.views.schemas import Principal, MessageOut


def post_course(data: CourseCreate, db: Session = Depends(get_db), p: Principal = Depends(get_principal)):
    return academics.create_course(db, data, p)


def get_courses(db: Session = Depends(get_db), p: Principal = Depends(get_principal)):
    return academics.list_courses(db, p)


def post_section(course_id: uuid.UUID, data: SectionCreate, db: Session = Depends(get_db), p: Principal = Depends(get_principal)):
    return academics.create_section(db, course_id, data, p)


def post_enrollment(section_id: uuid.UUID, data: EnrollmentCreate, db: Session = Depends(get_db), p: Principal = Depends(get_principal)):
    enrollment = academics.enroll_student(db, section_id, data.student_id, p)
    return {"id": str(enrollment.id), "section_id": str(enrollment.section_id), "student_id": str(enrollment.student_id), "status": enrollment.status}


def post_assessment(section_id: uuid.UUID, data: AssessmentCreate, db: Session = Depends(get_db), p: Principal = Depends(get_principal)):
    return academics.create_assessment(db, section_id, data, p)


def get_assessments(section_id: uuid.UUID, db: Session = Depends(get_db), p: Principal = Depends(get_principal)):
    return academics.list_assessments(db, section_id, p)


def patch_assessment(assessment_id: uuid.UUID, data: AssessmentUpdate, db: Session = Depends(get_db), p: Principal = Depends(get_principal)):
    return academics.update_assessment(db, assessment_id, data, p)


def remove_assessment(assessment_id: uuid.UUID, db: Session = Depends(get_db), p: Principal = Depends(get_principal)):
    academics.delete_assessment(db, assessment_id, p)
    return MessageOut(message="Assessment deleted.")
