"""Routes for assessments, deadlines, the unified calendar, milestones, submissions and grading."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.controllers import (
    permissions,
    queries,
)
from app.controllers.domains import (
    assessments,
    clashes,
    deadline_calendar,
    grading,
)
from app.controllers.ics import build_ics
from app.controllers.permissions import (
    Principal,
)
from app.controllers.services.calendar import student_events
from app.database import get_db
from app.models.models import (
    Assessment,
    Milestone,
    StoredFile,
)
from app.security import get_principal
from app.utils import (
    NotFound,
    Page,
    PageParams,
    ValidationFailed,
    apply_sort,
    paginate,
)
from app.views import schemas
from app.views.dependencies import (
    DB,
    P,
    _sub,
    _visible,
)
from app.views.serializers import (
    _assessments_out,
    _prefetch,
    _sub_out,
)

# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
# Feature F9 / FR-09 — Project Milestones (Owner: Member 2)
# Feature F10 / FR-10 — Task Effort Estimation (Owner: Member 3)
# Controllers: assessments, publication, calendar, submissions, grading,
# waivers, milestones.
router = APIRouter(tags=["assessments"])


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
@router.get("/assessments", response_model=Page[schemas.AssessmentOut])
def list_assessments(
    params: PageParams = Depends(),
    section_id: uuid.UUID | None = None,
    course_id: uuid.UUID | None = None,
    kind: schemas.AssessmentsKind | None = None,
    state: Literal["draft", "scheduled", "published", "canceled"] | None = None,
    due_from: datetime | None = None,
    due_to: datetime | None = None,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> Page[schemas.AssessmentOut]:
    stmt = queries.assessments_list_stmt(
        p,
        section_id=section_id,
        course_id=course_id,
        kind=kind,
        state=state,
        due_from=due_from,
        due_to=due_to,
        q=params.q,
    )
    stmt = apply_sort(
        stmt,
        params.sort,
        {"due_at": Assessment.due_at, "title": Assessment.title, "weight": Assessment.weight},
        Assessment.due_at,
    )
    rows, total = paginate(db, stmt, params)
    pre = _prefetch(db, p, rows)
    return Page(
        items=[_assessments_out(db, p, a, pre) for a in rows],
        total=total,
        limit=params.limit,
        offset=params.offset,
    )


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
@router.post("/assessments", response_model=schemas.AssessmentOut, status_code=201)
def assessments_create(
    body: schemas.AssessmentIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.AssessmentOut:
    a = assessments.assessments_create(db, p, body)
    db.commit()
    return _assessments_out(db, p, a)


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
@router.get("/assessments/{assessment_id}", response_model=schemas.AssessmentOut)
def assessments_get_one(
    assessment_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.AssessmentOut:
    return _assessments_out(db, p, _visible(db, p, assessment_id))


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
@router.patch("/assessments/{assessment_id}", response_model=schemas.AssessmentOut)
def patch(
    assessment_id: uuid.UUID,
    body: schemas.AssessmentPatch,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.AssessmentOut:
    a = _visible(db, p, assessment_id)
    assessments.assessments_update(db, p, a, body)
    db.commit()
    return _assessments_out(db, p, a)


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
# Feature F13 / FR-13 — Deadline Clash and Overload Detection (Owner: Member 3)
@router.get("/assessments/{assessment_id}/check", response_model=schemas.WarningsOut)
def check(
    assessment_id: uuid.UUID,
    due_at: datetime | None = None,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.WarningsOut:
    """Preview clash/overload warnings and alternative dates before publishing."""
    a = _visible(db, p, assessment_id)
    permissions.require_staff(db, p, a, "assessment.update")
    if due_at is not None and due_at.tzinfo is None:
        raise ValidationFailed("Include a time zone offset in due_at.")
    return schemas.WarningsOut(
        warnings=assessments.prepublish_warnings(db, a, due_at), suggestions=clashes.suggest_dates(db, a)
    )


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
@router.post("/assessments/{assessment_id}/publish", response_model=schemas.AssessmentOut)
def publish(
    assessment_id: uuid.UUID,
    body: schemas.AssessmentsPublishIn,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.AssessmentOut:
    a = _visible(db, p, assessment_id)
    assessments.assessments_publish(db, p, a, body.publish_at, body.confirm_warnings)
    db.commit()
    return _assessments_out(db, p, a)


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
@router.post("/assessments/{assessment_id}/cancel", response_model=schemas.AssessmentOut)
def cancel(
    assessment_id: uuid.UUID,
    body: schemas.WaiveIn,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.AssessmentOut:
    a = _visible(db, p, assessment_id)
    assessments.cancel(db, p, a, body.reason)
    db.commit()
    return _assessments_out(db, p, a)


# Feature F6 / FR-06 — Unified Deadline Calendar (Owner: Member 2)
@router.get("/calendar", response_model=list[schemas.CalendarEvent])
def calendar(
    start: datetime = Query(...),
    end: datetime = Query(...),
    course_id: uuid.UUID | None = None,
    kind: str | None = Query(None, max_length=20),
    status: Literal["pending", "submitted", "late", "overdue", "missing"] | None = None,
    priority: Literal["high", "normal"] | None = None,
    include_classes: bool = False,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[schemas.CalendarEvent]:
    events = deadline_calendar.calendar_events(
        db, p, start, end, course_id=course_id, kind=kind, status=status, priority=priority
    )
    return [schemas.CalendarEvent(**e) for e in events]


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
@router.post("/assessments/{assessment_id}/submission", response_model=schemas.SubmissionOut, status_code=201)
def submit(
    assessment_id: uuid.UUID,
    body: schemas.SubmissionIn,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.SubmissionOut:
    a = _visible(db, p, assessment_id)
    if body.file_id:
        f = db.get(StoredFile, body.file_id)
        if f is None or f.owner_id != p.id:
            raise ValidationFailed("Attach a file you uploaded yourself.")
    s = grading.submit(db, p, a, body.body, body.file_id)
    db.commit()
    return _sub_out(db, s)


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
@router.get("/assessments/{assessment_id}/submission", response_model=schemas.SubmissionOut | None)
def my_submission(
    assessment_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.SubmissionOut | None:
    _visible(db, p, assessment_id)
    s = queries.own_submission(db, p, assessment_id)
    return _sub_out(db, s) if s else None


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
@router.get("/assessments/{assessment_id}/submissions", response_model=list[schemas.SubmissionOut])
def submissions(
    assessment_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> list[schemas.SubmissionOut]:
    a = _visible(db, p, assessment_id)
    return [_sub_out(db, s, with_name=True) for s in queries.assessment_submissions(db, p, a)]


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
@router.post("/submissions/{submission_id}/grade", response_model=schemas.SubmissionOut)
def grade(
    submission_id: uuid.UUID,
    body: schemas.GradeIn,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.SubmissionOut:
    s = grading.grade(db, p, _sub(db, submission_id), body.raw_score, body.feedback)
    db.commit()
    return _sub_out(db, s, True)


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
@router.post("/submissions/{submission_id}/waive", response_model=schemas.SubmissionOut)
def waive(
    submission_id: uuid.UUID,
    body: schemas.WaiveIn,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.SubmissionOut:
    s = grading.waive(db, p, _sub(db, submission_id), body.reason)
    db.commit()
    return _sub_out(db, s, True)


# Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)
@router.put("/assessments/{assessment_id}/late-policy", response_model=schemas.AssessmentOut)
def put_late_policy(
    assessment_id: uuid.UUID, body: schemas.LatePolicyIn, p: Principal = P, db: Session = DB
) -> schemas.AssessmentOut:
    """F8 — configure an assessment's late policy (instructor/TA editors, Course Coordinator)."""
    a = _visible(db, p, assessment_id)
    grading.set_late_policy(db, p, a, body)
    db.commit()
    return _assessments_out(db, p, a)


# Feature F9 / FR-09 — Project Milestones (Owner: Member 2)
@router.get("/assessments/{assessment_id}/milestones", response_model=list[schemas.MilestoneOut])
def milestones(
    assessment_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> list[schemas.MilestoneOut]:
    a = _visible(db, p, assessment_id)
    return [schemas.MilestoneOut(**m) for m in assessments.milestone_timeline(db, a)]


# Feature F9 / FR-09 — Project Milestones (Owner: Member 2)
@router.post("/assessments/{assessment_id}/milestones", response_model=list[schemas.MilestoneOut], status_code=201)
def add_milestone(
    assessment_id: uuid.UUID,
    body: schemas.MilestoneIn,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[schemas.MilestoneOut]:
    a = _visible(db, p, assessment_id)
    assessments.upsert_milestone(db, p, a, body)
    db.commit()
    db.refresh(a)
    return [schemas.MilestoneOut(**m) for m in assessments.milestone_timeline(db, a)]


# Feature F9 / FR-09 — Project Milestones (Owner: Member 2)
@router.put("/milestones/{milestone_id}", response_model=list[schemas.MilestoneOut])
def edit_milestone(
    milestone_id: uuid.UUID,
    body: schemas.MilestoneIn,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[schemas.MilestoneOut]:
    m = db.get(Milestone, milestone_id)
    if m is None:
        raise NotFound()
    a = _visible(db, p, m.assessment_id)
    assessments.upsert_milestone(db, p, a, body, m)
    db.commit()
    db.refresh(a)
    return [schemas.MilestoneOut(**x) for x in assessments.milestone_timeline(db, a)]


# Feature F10 / FR-10 — Task Effort Estimation (Owner: Member 3)
@router.post("/submissions/{submission_id}/effort", response_model=schemas.SubmissionOut)
def effort(
    submission_id: uuid.UUID,
    body: schemas.EffortIn,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.SubmissionOut:
    s = assessments.report_effort(db, p, _sub(db, submission_id), body.actual_effort_hours)
    db.commit()
    return _sub_out(db, s)


# Feature F10 / FR-10 — Task Effort Estimation (Owner: Member 3)
@router.get("/assessments/{assessment_id}/my-estimate", response_model=schemas.MyEstimateOut)
def get_my_estimate(
    assessment_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.MyEstimateOut:
    return schemas.MyEstimateOut(**assessments.my_estimate(db, p, _visible(db, p, assessment_id)))


# Feature F10 / FR-10 — Task Effort Estimation (Owner: Member 3)
@router.put("/assessments/{assessment_id}/my-estimate", response_model=schemas.MyEstimateOut)
def put_my_estimate(
    assessment_id: uuid.UUID,
    body: schemas.StudentEstimateIn,
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> schemas.MyEstimateOut:
    out = assessments.set_my_estimate(db, p, _visible(db, p, assessment_id), body.hours, body.note)
    db.commit()
    return schemas.MyEstimateOut(**out)


# Feature F10 / FR-10 — Task Effort Estimation (Owner: Member 3)
@router.get("/assessments/{assessment_id}/estimates/summary", response_model=schemas.EstimateSummaryOut)
def estimates_summary(
    assessment_id: uuid.UUID, p: Principal = Depends(get_principal), db: Session = Depends(get_db)
) -> schemas.EstimateSummaryOut:
    return schemas.EstimateSummaryOut(**assessments.estimate_summary(db, p, _visible(db, p, assessment_id)))


# Feature F24 / FR-24 — Calendar Synchronization [extra feature, no owner in the team table]
@router.get("/calendar/export.ics")
def export_ics(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> Response:
    ics = build_ics(student_events(db, p))
    return Response(
        ics,
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="deadlines.ics"'},
    )
