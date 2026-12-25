"""HTTP endpoints for course structure and F5 assessment management."""

from __future__ import annotations

import uuid
from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.controllers import academics
from app.database import get_db
from app.views.academic_schemas import (
    AssessmentCreate, AssessmentOut, AssessmentUpdate, CourseCreate, CourseOut,
    EnrollmentCreate, SectionCreate, SectionOut,
)
from app.views.helpers import get_principal
from app.views.schemas import Principal, MessageOut

academic_router = APIRouter(prefix="/academics", tags=["academics", "F5 assessments"])


@academic_router.post("/courses", response_model=CourseOut, status_code=status.HTTP_201_CREATED)
def post_course(data: CourseCreate, db: Session = Depends(get_db), p: Principal = Depends(get_principal)):
    return academics.create_course(db, data, p)


@academic_router.get("/courses", response_model=list[CourseOut])
def get_courses(db: Session = Depends(get_db), p: Principal = Depends(get_principal)):
    return academics.list_courses(db, p)


@academic_router.post("/courses/{course_id}/sections", response_model=SectionOut, status_code=201)
def post_section(course_id: uuid.UUID, data: SectionCreate, db: Session = Depends(get_db), p: Principal = Depends(get_principal)):
    return academics.create_section(db, course_id, data, p)


@academic_router.post("/sections/{section_id}/enrollments", status_code=201)
def post_enrollment(section_id: uuid.UUID, data: EnrollmentCreate, db: Session = Depends(get_db), p: Principal = Depends(get_principal)):
    enrollment = academics.enroll_student(db, section_id, data.student_id, p)
    return {"id": str(enrollment.id), "section_id": str(enrollment.section_id), "student_id": str(enrollment.student_id), "status": enrollment.status}


@academic_router.post("/sections/{section_id}/assessments", response_model=AssessmentOut, status_code=201)
def post_assessment(section_id: uuid.UUID, data: AssessmentCreate, db: Session = Depends(get_db), p: Principal = Depends(get_principal)):
    return academics.create_assessment(db, section_id, data, p)


@academic_router.get("/sections/{section_id}/assessments", response_model=list[AssessmentOut])
def get_assessments(section_id: uuid.UUID, db: Session = Depends(get_db), p: Principal = Depends(get_principal)):
    return academics.list_assessments(db, section_id, p)


@academic_router.patch("/assessments/{assessment_id}", response_model=AssessmentOut)
def patch_assessment(assessment_id: uuid.UUID, data: AssessmentUpdate, db: Session = Depends(get_db), p: Principal = Depends(get_principal)):
    return academics.update_assessment(db, assessment_id, data, p)


@academic_router.delete("/assessments/{assessment_id}", response_model=MessageOut)
def remove_assessment(assessment_id: uuid.UUID, db: Session = Depends(get_db), p: Principal = Depends(get_principal)):
    academics.delete_assessment(db, assessment_id, p)
    return MessageOut(message="Assessment deleted.")
