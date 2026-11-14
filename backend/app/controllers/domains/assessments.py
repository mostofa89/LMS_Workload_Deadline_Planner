"""Assessment and deadline creation (F5), project milestones (F9) and task effort estimation (F10)."""

# Assessment use cases: create, edit/reschedule (confirmed), publish with
# pre-publish clash/workload warnings, scheduled publication, submissions,
# grading, penalty waivers, effort reporting, milestones.

from __future__ import annotations

import statistics
import uuid
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.controllers.constants import (
    UI_KIND,
    UI_LATE_POLICIES,
)
from app.controllers.controllers import get_setting, notify, record
from app.controllers.domains.clashes import overload_preview, suggest_dates, workload_find_clashes
from app.controllers.domains.grading import _apply_policy
from app.controllers.formatting import (
    _difficulty,
    _iso,
    _late_text,
    _priority,
    format_when,
)
from app.controllers.permissions import (
    Principal,
    can_on_section,
    can_view,
    ensure_writable,
    is_enrolled,
    readable_section_ids_stmt,
    require_staff,
    section_ctx,
    section_ids_stmt,
)
from app.controllers.queries import (
    _assessments_course,
    _estimate_rows,
    _students,
    effective_due,
    get,
    join_section_course,
    logged_hours,
    reported_effort,
    section_students,
)
from app.controllers.workload_math import week_start
from app.models.models import (
    Assessment,
    Course,
    EffortLog,
    Enrollment,
    ExtensionRequest,
    Milestone,
    MilestoneDependency,
    Section,
    StudentEstimate,
    Submission,
    WorkloadEstimate,
)
from app.utils import (
    AppError,
    Conflict,
    NotFound,
    PermissionDenied,
    ValidationFailed,
    utcnow,
    zone,
)
from app.views.schemas import (
    AssessmentIn,
    AssessmentPatch,
    MilestoneIn,
)


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
def assessments_create(db: Session, p: Principal, body: AssessmentIn) -> Assessment:
    ctx = section_ctx(db, body.section_id)
    if ctx.institution_id != p.institution_id or not can_on_section(p, "assessment.create", ctx):
        raise PermissionDenied()
    section = db.get(Section, body.section_id)
    assert section is not None
    ensure_writable(db, section)
    data = body.model_dump(exclude={"late_policy"})
    a = Assessment(institution_id=p.institution_id, created_by=p.id, state="draft", **data)
    db.add(a)
    _apply_policy(db, a, body.late_policy)
    db.flush()
    db.add(WorkloadEstimate(assessment_id=a.id, source="instructor", hours=a.estimated_effort_hours, created_by=p.id))
    record(
        db,
        "academic.assessment_created",
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="assessment",
        target_id=a.id,
        ip=p.ip,
        summary=f"Assessment '{a.title}' created",
    )
    return a


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
def assessments_update(db: Session, p: Principal, a: Assessment, body: AssessmentPatch) -> dict[str, Any]:
    require_staff(db, p, a, "assessment.update")
    section = db.get(Section, a.section_id)
    assert section is not None
    ensure_writable(db, section)
    if body.expected_version != a.version:
        raise Conflict(
            "Someone else changed this assessment. Reload it and apply your edits again.", code="VERSION_CONFLICT"
        )
    changes = body.model_dump(
        exclude_unset=True, exclude={"expected_version", "confirm_reschedule", "confirm_warnings", "late_policy"}
    )
    new_due = changes.get("due_at")
    rescheduling = new_due is not None and new_due != a.due_at and a.state in ("published", "scheduled")
    release = changes.get("release_at", a.release_at)
    if release and release >= changes.get("due_at", a.due_at):
        raise ValidationFailed("The release date must be before the due date.")
    if rescheduling:
        assert new_due is not None
        if not body.confirm_reschedule:
            raise AppError(
                "Students will be notified of the new due date. Confirm to reschedule.",
                code="RESCHEDULE_CONFIRMATION_REQUIRED",
                status_code=409,
                details={"old_due_at": a.due_at.isoformat(), "new_due_at": new_due.isoformat()},
            )
        warnings = prepublish_warnings(db, a, new_due)
        if warnings and not body.confirm_warnings:
            raise AppError(
                "The new date clashes or overloads students. Review the warnings.",
                code="PUBLISH_WARNINGS",
                status_code=409,
                details={"warnings": warnings, "suggestions": suggest_dates(db, a)},
            )
    old_due = a.due_at
    if "estimated_effort_hours" in changes and changes["estimated_effort_hours"] != a.estimated_effort_hours:
        db.add(
            WorkloadEstimate(
                assessment_id=a.id, source="instructor", hours=changes["estimated_effort_hours"], created_by=p.id
            )
        )
    for k, v in changes.items():
        setattr(a, k, v)
    _apply_policy(db, a, body.late_policy)
    a.version += 1
    if rescheduling:
        course = _assessments_course(db, a)
        for st in _students(db, a.section_id):
            notify(
                db,
                st,
                "assessment_rescheduled",
                {
                    "title": a.title,
                    "course": course.code,
                    "old_when": format_when(old_due, st.timezone),
                    "when": format_when(a.due_at, st.timezone),
                },
                data={"assessment_id": str(a.id)},
                idempotency_key=f"resched:{a.id}:{a.version}:{st.id}",
            )
        record(
            db,
            "academic.assessment_rescheduled",
            category="academic",
            actor_id=p.id,
            institution_id=p.institution_id,
            target_type="assessment",
            target_id=a.id,
            ip=p.ip,
            summary=f"Due date changed for '{a.title}'",
            meta={"old_due_at": old_due.isoformat(), "new_due_at": a.due_at.isoformat()},
        )
    else:
        record(
            db,
            "academic.assessment_updated",
            category="academic",
            actor_id=p.id,
            institution_id=p.institution_id,
            target_type="assessment",
            target_id=a.id,
            ip=p.ip,
            summary=f"Assessment '{a.title}' edited",
            meta={"fields": sorted(changes)},
        )
    db.flush()
    return {"rescheduled": rescheduling}


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
def assessments_publish(
    db: Session, p: Principal, a: Assessment, publish_at: datetime | None, confirm: bool
) -> list[dict[str, Any]]:
    require_staff(db, p, a, "assessment.publish")
    section = db.get(Section, a.section_id)
    assert section is not None
    ensure_writable(db, section)
    if a.state in ("published", "canceled"):
        raise Conflict(f"This assessment is already {a.state}.", code="INVALID_STATE")
    warnings = prepublish_warnings(db, a)
    if warnings and not confirm:
        raise AppError(
            "Publishing this date clashes or overloads students. Review the warnings, "
            "pick another date, or publish anyway.",
            code="PUBLISH_WARNINGS",
            status_code=409,
            details={"warnings": warnings, "suggestions": suggest_dates(db, a)},
        )
    now = utcnow()
    if publish_at and publish_at > now:
        a.state, a.publish_at = "scheduled", publish_at
    else:
        _do_publish(db, a, now)
    record(
        db,
        "academic.assessment_published" if a.state == "published" else "academic.assessment_scheduled",
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="assessment",
        target_id=a.id,
        ip=p.ip,
        summary=f"'{a.title}' {a.state}",
        meta={"warnings_acknowledged": [w["code"] for w in warnings]},
    )
    db.flush()
    return warnings


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
def _do_publish(db: Session, a: Assessment, now: datetime) -> None:
    a.state, a.published_at = "published", now
    course = _assessments_course(db, a)
    for st in _students(db, a.section_id):
        notify(
            db,
            st,
            "assessment_published",
            {"title": a.title, "kind": a.kind, "course": course.code, "when": format_when(a.due_at, st.timezone)},
            data={"assessment_id": str(a.id)},
            idempotency_key=f"published:{a.id}:{st.id}",
        )


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
def publish_scheduled(db: Session, now: datetime | None = None) -> int:
    """Job: publish assessments whose publish_at has passed. Idempotent."""
    now = now or utcnow()
    rows = db.scalars(
        select(Assessment)
        .where(Assessment.state == "scheduled", Assessment.publish_at <= now)
        .with_for_update(skip_locked=True, of=Assessment)
    ).all()
    for a in rows:
        _do_publish(db, a, now)
    return len(rows)


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
def cancel(db: Session, p: Principal, a: Assessment, reason: str) -> None:
    require_staff(db, p, a, "assessment.update")
    if a.state == "canceled":
        return
    a.state, a.canceled_at = "canceled", utcnow()
    a.version += 1
    record(
        db,
        "academic.assessment_canceled",
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="assessment",
        target_id=a.id,
        ip=p.ip,
        summary=f"'{a.title}' canceled",
        meta={"reason": reason},
    )


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
# Feature F13 / FR-13 — Deadline Clash and Overload Detection (Owner: Member 3)
def prepublish_warnings(db: Session, a: Assessment, due_at: datetime | None = None) -> list[dict[str, Any]]:
    students = section_students(db, a.section_id)
    warnings: list[dict[str, Any]] = []
    for h in workload_find_clashes(db, a, due_at, students):
        warnings.append(
            {
                "code": "CLASH",
                "message": f"{h.affected_students} students also have {h.course_code} {h.title} due within a day.",
                "why": "A clash is two or more major assessments for the same students on one day or within 24 hours.",
                "assessment_id": str(h.assessment_id),
                "due_at": h.due_at.isoformat(),
                "affected_students": h.affected_students,
            }
        )
    over = overload_preview(db, a, due_at, students)
    if over["overloaded"]:
        warnings.append(
            {
                "code": "OVERLOAD",
                "message": f"{over['overloaded']} students would be overloaded that week.",
                "why": "Overloaded means estimated work is more than the hours a student has available.",
                "affected_students": over["overloaded"],
            }
        )
    return warnings


def _assessment_rows(db: Session, p: Principal) -> list[tuple[Assessment, Section]]:
    ids = list(db.scalars(readable_section_ids_stmt(p, "assessment.read")))
    if not ids:
        return []
    staff = set(db.scalars(section_ids_stmt(p, "assessment.read")))
    rows = db.execute(
        select(Assessment, Section)
        .join(Section, Section.id == Assessment.section_id)
        .where(Assessment.section_id.in_(ids), Assessment.canceled_at.is_(None))
        .order_by(Assessment.due_at)
    ).all()
    # Students only ever see published work; staff see drafts and scheduled items too.
    return [(a, s) for a, s in rows if a.state == "published" or s.id in staff]


def _assignment_out(db: Session, p: Principal, a: Assessment, sec: Section, now: datetime) -> dict[str, Any]:
    c = sec.course
    sub = db.scalar(select(Submission).where(Submission.assessment_id == a.id, Submission.student_id == p.id))
    due = effective_due(db, a, p.id)
    ext = db.scalar(
        select(ExtensionRequest.approved_due_at).where(
            ExtensionRequest.assessment_id == a.id,
            ExtensionRequest.student_id == p.id,
            ExtensionRequest.status == "approved",
        )
    )
    lines = [ln.strip(" -•*\t") for ln in (a.description or "").splitlines() if ln.strip()]
    if sub is not None and sub.grade is not None:
        status = "graded"
    elif sub is not None:
        status = "submitted"
    elif due < now:
        status = "overdue"
    else:
        status = "pending"
    out: dict[str, Any] = {
        "id": str(a.id),
        "courseId": str(sec.id),
        "courseCode": c.code,
        "courseName": c.title,
        "courseColor": c.color,
        "title": a.title,
        "type": UI_KIND.get(a.kind, a.kind),
        "kind": a.kind,
        "state": a.state,
        "description": lines[0] if lines else "",
        "instructions": lines[1:],
        "attachments": [],
        "maxMarks": float(a.max_marks),
        "weightage": float(a.weight),
        "estimatedHours": float(a.estimated_effort_hours),
        "publishedAt": _iso(a.published_at or a.release_at or a.created_at),
        "dueAt": _iso(due),
        "status": status,
        "priority": _priority(float(a.weight), due, sub is not None, now),
        "difficulty": _difficulty(a.difficulty, float(a.estimated_effort_hours)),
        "latePolicy": _late_text(a.late_policy),
        "submissionType": a.submission_type,
    }
    if ext is not None:
        out["extendedDeadline"] = _iso(ext)
    if sub is not None:
        out.update(
            submissionId=str(sub.id),
            submittedAt=_iso(sub.submitted_at),
            lateByHours=max(0, round((sub.submitted_at - sub.effective_due_at).total_seconds() / 3600, 1))
            if sub.is_late
            else 0,
            penaltyApplied=0 if sub.waived else float(sub.penalty_percent),
        )
        if sub.grade is not None:
            out.update(
                grade=float(sub.grade.raw_score),
                adjustedMarks=float(sub.grade.adjusted_score),
                feedback=sub.grade.feedback,
            )
    return out


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
def ui_assignments(db: Session, p: Principal) -> list[dict[str, Any]]:
    now = utcnow()
    return [_assignment_out(db, p, a, s, now) for a, s in _assessment_rows(db, p)]


def ui_assignment(db: Session, p: Principal, assessment_id: uuid.UUID) -> dict[str, Any]:
    a = get(db, assessment_id)
    if not can_view(db, p, a):
        raise NotFound()
    return _assignment_out(db, p, a, db.get(Section, a.section_id), utcnow())  # type: ignore[arg-type]


def _assessment_ui_out(db: Session, a: Assessment, sec: Section, now: datetime) -> dict[str, Any]:
    if a.state == "published":
        status = "closed" if a.due_at < now else "published"
    else:
        status = "scheduled" if a.state == "scheduled" else "draft"
    return {
        "id": str(a.id),
        "courseId": str(sec.id),
        "courseCode": sec.course.code,
        "title": a.title,
        "type": UI_KIND.get(a.kind, a.kind),
        "dueAt": _iso(a.due_at),
        "estimatedHours": float(a.estimated_effort_hours),
        "maxMarks": float(a.max_marks),
        "weightage": float(a.weight),
        "submissionsCount": db.scalar(select(func.count()).where(Submission.assessment_id == a.id)) or 0,
        "totalStudents": db.scalar(
            select(func.count()).where(Enrollment.section_id == sec.id, Enrollment.status == "active")
        )
        or 0,
        "status": status,
        "latePolicy": _late_text(a.late_policy),
    }


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
def ui_assessments(db: Session, p: Principal) -> list[dict[str, Any]]:
    secs = list(db.scalars(section_ids_stmt(p, "assessment.read")))
    if not secs:
        return []
    now = utcnow()
    rows = db.execute(
        select(Assessment, Section)
        .join(Section, Section.id == Assessment.section_id)
        .where(Assessment.section_id.in_(secs), Assessment.canceled_at.is_(None))
        .order_by(Assessment.due_at)
    ).all()
    return [_assessment_ui_out(db, a, s, now) for a, s in rows]


# Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)
def ui_create_assessment(db: Session, p: Principal, body: dict[str, Any]) -> dict[str, Any]:
    kind = {"project_milestone": "project"}.get(body.get("type", "assignment"), body.get("type", "assignment"))
    a = assessments_create(
        db,
        p,
        AssessmentIn(
            section_id=body["courseId"],
            kind=kind,
            title=body["title"],
            description=body.get("description") or "",
            due_at=body["dueAt"],
            weight=body.get("weightage") or 0,
            max_marks=body.get("maxMarks") or 100,
            estimated_effort_hours=body.get("estimatedHours") or 0,
            late_policy=UI_LATE_POLICIES.get(body.get("latePolicy") or "default"),
        ),
    )
    warnings: list[dict[str, Any]] = []
    if body.get("publish", True):
        warnings = assessments_publish(db, p, a, None, confirm=True)
    db.commit()
    out = _assessment_ui_out(db, a, db.get(Section, a.section_id), utcnow())  # type: ignore[arg-type]
    out["warnings"] = warnings
    return out


# Feature F9 / FR-09 — Project Milestones (Owner: Member 2)
def _would_cycle(db: Session, milestone_id: uuid.UUID, deps: list[uuid.UUID]) -> bool:
    graph: dict[uuid.UUID, set[uuid.UUID]] = {}
    for m, d in db.execute(select(MilestoneDependency.milestone_id, MilestoneDependency.depends_on_id)):
        graph.setdefault(m, set()).add(d)
    graph[milestone_id] = set(deps)
    seen: set[uuid.UUID] = set()
    stack = list(deps)
    while stack:
        n = stack.pop()
        if n == milestone_id:
            return True
        if n in seen:
            continue
        seen.add(n)
        stack.extend(graph.get(n, ()))
    return False


# Feature F9 / FR-09 — Project Milestones (Owner: Member 2)
def upsert_milestone(
    db: Session, p: Principal, a: Assessment, body: MilestoneIn, milestone: Milestone | None = None
) -> Milestone:
    require_staff(db, p, a, "assessment.update")
    if a.kind != "project":
        raise ValidationFailed("Milestones are available for projects.")
    if body.due_at > a.due_at:
        raise ValidationFailed("A milestone must be due on or before the project's due date.")
    valid_ids = {m.id for m in a.milestones}
    if not set(body.depends_on) <= valid_ids:
        raise ValidationFailed("Dependencies must be milestones of the same project.")
    if milestone is None:
        milestone = Milestone(assessment_id=a.id, position=len(a.milestones))
        db.add(milestone)
    for k, v in body.model_dump(exclude={"depends_on"}).items():
        setattr(milestone, k, v)
    db.flush()
    if _would_cycle(db, milestone.id, body.depends_on):
        raise ValidationFailed("These dependencies would create a loop.", code="DEPENDENCY_CYCLE")
    db.query(MilestoneDependency).filter(MilestoneDependency.milestone_id == milestone.id).delete()
    for d in body.depends_on:
        db.add(MilestoneDependency(milestone_id=milestone.id, depends_on_id=d))
    db.flush()
    return milestone


# Feature F9 / FR-09 — Project Milestones (Owner: Member 2)
def milestone_timeline(db: Session, a: Assessment) -> list[dict[str, Any]]:
    deps: dict[uuid.UUID, list[uuid.UUID]] = {}
    ids = [m.id for m in a.milestones]
    if ids:
        for m, d in db.execute(
            select(MilestoneDependency.milestone_id, MilestoneDependency.depends_on_id).where(
                MilestoneDependency.milestone_id.in_(ids)
            )
        ):
            deps.setdefault(m, []).append(d)
    by_id = {m.id: m for m in a.milestones}
    out = []
    for m in sorted(a.milestones, key=lambda m: (m.due_at, m.position)):
        warnings = [
            f"Due before its dependency '{by_id[d].title}'."
            for d in deps.get(m.id, [])
            if d in by_id and by_id[d].due_at > m.due_at
        ]
        out.append(
            {
                "id": m.id,
                "title": m.title,
                "deliverable": m.deliverable,
                "due_at": m.due_at,
                "weight": m.weight,
                "progress": m.progress,
                "position": m.position,
                "depends_on": deps.get(m.id, []),
                "warnings": warnings,
            }
        )
    return out


# Feature F10 / FR-10 — Task Effort Estimation (Owner: Member 3)
def report_effort(db: Session, p: Principal, sub: Submission, hours: float) -> Submission:
    if sub.student_id != p.id:
        raise PermissionDenied()
    log = db.scalar(select(EffortLog).where(EffortLog.student_id == p.id, EffortLog.assessment_id == sub.assessment_id))
    if log is None:
        db.add(EffortLog(student_id=p.id, assessment_id=sub.assessment_id, hours=hours, source="self_report"))
    else:
        log.hours = hours
    db.flush()
    return sub


# Feature F10 / FR-10 — Task Effort Estimation (Owner: Member 3)
def my_estimate(db: Session, p: Principal, a: Assessment) -> dict[str, Any]:
    """The caller's own estimate for an assessment they're enrolled in, with history and the other sources."""
    if not (p.has_self("self.read") and is_enrolled(db, p.id, a.section_id)):
        raise PermissionDenied("Only students enrolled in this course have their own estimate.")
    rows = _estimate_rows(db, p.id, a.id)
    hist = [{"hours": r.hours, "note": r.note, "at": r.created_at} for r in rows]
    return {
        "assessment_id": a.id,
        "current": hist[0] if hist else None,
        "history": hist,
        "instructor_hours": float(a.estimated_effort_hours or 0),
        "reported_actual_hours": reported_effort(db, p.id, a.id),
        "timer_hours": round(logged_hours(db, p.id, a.id), 2),
    }


# Feature F10 / FR-10 — Task Effort Estimation (Owner: Member 3)
def set_my_estimate(db: Session, p: Principal, a: Assessment, hours: float, note: str) -> dict[str, Any]:
    """Records a new estimate or revision (history is kept). Advisory: the instructor's estimate and the
    workload engine are unchanged."""
    if not (p.has_self("self.read") and is_enrolled(db, p.id, a.section_id)):
        raise PermissionDenied("Only students enrolled in this course can estimate it.")
    if a.state != "published" or a.canceled_at is not None:
        raise Conflict("You can estimate published assessments only.", code="NOT_PUBLISHED")
    rows = _estimate_rows(db, p.id, a.id)
    if rows and rows[0].hours == hours and rows[0].note == note.strip():
        return my_estimate(db, p, a)  # unchanged: no new history row
    # Wall-clock time (not the transaction start), so revisions always sort newest first.
    db.add(
        StudentEstimate(assessment_id=a.id, student_id=p.id, hours=hours, note=note.strip()[:300], created_at=utcnow())
    )
    db.flush()
    return my_estimate(db, p, a)


# Feature F10 / FR-10 — Task Effort Estimation (Owner: Member 3)
def estimate_summary(db: Session, p: Principal, a: Assessment) -> dict[str, Any]:
    """Staff view: aggregate of students' current estimates, suppressed for small groups; no names."""
    require_staff(db, p, a, "assessment.read")
    latest = (
        select(
            StudentEstimate.student_id,
            StudentEstimate.hours,
            func.row_number()
            .over(partition_by=StudentEstimate.student_id, order_by=StudentEstimate.created_at.desc())
            .label("rn"),
        )
        .where(StudentEstimate.assessment_id == a.id)
        .subquery()
    )
    hours = [float(h) for h in db.scalars(select(latest.c.hours).where(latest.c.rn == 1))]
    min_n = int(get_setting(db, a.institution_id, "analytics.min_cohort_size"))
    out: dict[str, Any] = {
        "assessment_id": a.id,
        "instructor_hours": float(a.estimated_effort_hours or 0),
        "students": len(hours),
        "suppressed": len(hours) < min_n,
        "min_cohort": min_n,
    }
    if hours and not out["suppressed"]:
        out["median_hours"] = round(statistics.median(hours), 1)
        out["mean_hours"] = round(statistics.fmean(hours), 1)
    return out


# Feature F10 / FR-10 — Task Effort Estimation (Owner: Member 3)
# Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
def _weekly_estimated_hours(
    db: Session, section_ids: list[uuid.UUID], tz_name: str, weeks: int = 6
) -> list[dict[str, Any]]:
    """Instructor-estimated hours of published work due per week, per course
    (by due date; the student engine spreads effort, this is the planning view)."""
    tz = zone(tz_name)
    ws0 = week_start(utcnow().astimezone(tz).date())
    start = datetime.combine(ws0, datetime.min.time(), tzinfo=tz)
    end = start + timedelta(weeks=weeks)
    rows = db.execute(
        join_section_course(
            select(
                Course.code, Assessment.due_at, Assessment.estimated_effort_hours, Assessment.kind, Assessment.weight
            )
        ).where(
            Assessment.section_id.in_(section_ids),
            Assessment.state == "published",
            Assessment.canceled_at.is_(None),
            Assessment.due_at >= start,
            Assessment.due_at < end,
        )
    ).all()
    out = []
    for i in range(weeks):
        w = ws0 + timedelta(weeks=i)
        by_course: dict[str, float] = defaultdict(float)
        majors = 0
        for code, due, hrs, kind, weight in rows:
            if week_start(due.astimezone(tz).date()) == w:
                by_course[code] += hrs
                majors += 1 if (float(weight) >= 15 or kind in ("exam", "project")) else 0
        out.append(
            {
                "week_start": w,
                "total_hours": round(sum(by_course.values()), 1),
                "by_course": {k: round(v, 1) for k, v in sorted(by_course.items())},
                "major_count": majors,
            }
        )
    return out
