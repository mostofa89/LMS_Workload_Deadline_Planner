"""Routes for the exam timetable."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.controllers import (
    queries,
)
from app.controllers.domains import (
    exams,
)
from app.controllers.permissions import (
    Principal,
)
from app.database import get_db
from app.security import get_principal
from app.views import schemas

# Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]
# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
# Exam routes (registrar): overview with clash detection, scheduling,
# timetable publication; students read their published sessions.
router = APIRouter(tags=["exams"])


# Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]
@router.get("/terms/{term_id}/exams", response_model=schemas.ExamOverview)
def exam_overview(
    term_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.ExamOverview:
    return schemas.ExamOverview(**exams.exams_overview(db, p, queries.get_term(db, p, term_id)))


# Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]
@router.put("/assessments/{assessment_id}/exam-session", response_model=schemas.ExamOverview)
def schedule_exam(
    assessment_id: uuid.UUID,
    body: schemas.ExamSessionIn,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.ExamOverview:
    sess = exams.schedule(db, p, assessment_id, body.starts_at, body.duration_minutes, body.room)
    db.commit()
    return schemas.ExamOverview(**exams.exams_overview(db, p, queries.get_term(db, p, sess.term_id)))


# Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]
@router.delete("/assessments/{assessment_id}/exam-session", status_code=204)
def unschedule_exam(
    assessment_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> Response:
    exams.unschedule(db, p, assessment_id)
    db.commit()
    return Response(status_code=204)


# Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]
@router.post("/terms/{term_id}/exam-timetable/publish", response_model=schemas.PublishOut)
def publish_timetable(
    term_id: uuid.UUID,
    body: schemas.ExamsPublishIn,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.PublishOut:
    at, n = exams.exams_publish(db, p, queries.get_term(db, p, term_id), body.confirm_clashes)
    db.commit()
    return schemas.PublishOut(published_at=at, notified_students=n)


# Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]
@router.get("/me/exams", response_model=list[schemas.MyExam])
def my_exams(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[schemas.MyExam]:
    return [schemas.MyExam(**r) for r in exams.student_exam_sessions(db, p.id)]
