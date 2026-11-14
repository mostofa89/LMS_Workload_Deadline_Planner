"""Advising and interventions (F29)."""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.controllers.controllers import record
from app.controllers.domains.analytics import _risk_out, student_risk
from app.controllers.domains.ml_models import latest_risk_public
from app.controllers.domains.workload import week_summary
from app.controllers.formatting import (
    _iso,
)
from app.controllers.permissions import (
    Principal,
    advisor_level,
    require_assigned,
)
from app.controllers.queries import (
    interventions_for,
    join_section_course,
    student_assessments,
)
from app.controllers.workload_math import week_start
from app.models.models import (
    AdvisorAssignment,
    AdvisorIntervention,
    Assessment,
    Course,
    DueDateOverride,
    Enrollment,
    Section,
    Submission,
    User,
)
from app.utils import (
    NotFound,
    PermissionDenied,
    utcnow,
    zone,
)
from app.views.schemas import (
    InterventionIn,
    InterventionPatch,
)


# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
# Feature F22 / FR-22 — At-Risk Student Early Warning (Owner: Member 4)
# Advising business logic.
#
# Visibility follows the student's own `advisor_visibility` setting:
# - aggregate: risk level and reasons, missed-deadline *count*, weekly
#   workload *levels*, enrolled course codes.
# - detail: additionally the missed assessments by name and weekly hours.
# Interventions are the advisor's own records and are always visible to the
# student's assigned advisors; never to guardians or instructors.
def missed_assessments(db: Session, student: User, days: int = 60) -> list[dict[str, Any]]:
    now = utcnow()
    since = now - timedelta(days=days)
    rows = db.execute(
        student_assessments(
            join_section_course(
                select(Assessment.id, Assessment.title, Course.code, Assessment.due_at, DueDateOverride.due_at)
            ),
            student.id,
        ).where(
            Assessment.submission_type != "none",
            Submission.id.is_(None),
            Assessment.due_at >= since - timedelta(days=30),
            Assessment.due_at < now,
        )
    ).all()
    out = []
    for aid, title, code, due, ov in rows:
        eff = max(due, ov) if ov else due
        if since <= eff < now:
            out.append({"assessment_id": aid, "title": title, "course_code": code, "effective_due_at": eff})
    return sorted(out, key=lambda r: r["effective_due_at"], reverse=True)


def workload_trend(db: Session, student: User, past: int = 4, ahead: int = 4) -> list[dict[str, Any]]:
    ws = week_start(utcnow().astimezone(zone(student.timezone)).date())
    out = []
    for i in range(-past, ahead):
        s = week_summary(db, student, ws + timedelta(weeks=i))
        out.append({"week_start": s["week_start"], "hours": s["hours"], "level": s["level"]})
    return out


# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
def intervention_out(db: Session, iv: AdvisorIntervention) -> dict[str, Any]:
    adv = db.get(User, iv.advisor_id) if iv.advisor_id else None
    stu = db.get(User, iv.student_id)
    return {
        "id": iv.id,
        "student_id": iv.student_id,
        "student_name": stu.full_name if stu else None,
        "advisor_id": iv.advisor_id,
        "advisor_name": adv.full_name if adv else None,
        "kind": iv.kind,
        "summary": iv.summary,
        "notes": iv.notes,
        "outcome": iv.outcome,
        "follow_up_on": iv.follow_up_on,
        "risk_level_at_time": iv.risk_level_at_time,
        "created_at": iv.created_at,
    }


def student_detail(db: Session, p: Principal, student_id: uuid.UUID) -> dict[str, Any]:
    u, level = require_assigned(db, p, student_id)
    missed = missed_assessments(db, u)
    trend = workload_trend(db, u)
    rule = student_risk(db, u)
    if level != "detail":
        rule = {k: rule[k] for k in ("level", "reasons", "support_actions", "disclaimer")}
        trend = [{**w, "hours": None} for w in trend]
    courses = [
        {"course_code": c, "course_title": t, "section_code": s}
        for c, t, s in db.execute(
            select(Course.code, Course.title, Section.code)
            .join(Section, Section.course_id == Course.id)
            .join(Enrollment, (Enrollment.section_id == Section.id) & (Enrollment.status == "active"))
            .where(Enrollment.student_id == u.id)
            .order_by(Course.code)
        )
    ]
    record(
        db,
        "read.advisor_student_detail",
        category="read",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="user",
        target_id=u.id,
        ip=p.ip,
        summary="Advisor viewed student detail",
        meta={"visibility": level},
    )
    return {
        "student_id": u.id,
        "full_name": u.full_name,
        "email": u.email,
        "visibility": level,
        "rule_risk": rule,
        "ml_risk": latest_risk_public(db, u.id),
        "missed_count": len(missed),
        "missed": missed if level == "detail" else [],
        "workload_trend": trend,
        "courses": courses,
        "interventions": [intervention_out(db, iv) for iv in interventions_for(db, u.id)],
        "note": "Indicators support a conversation; they don't decide grades, discipline or eligibility.",
    }


# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
def create_intervention(db: Session, p: Principal, student_id: uuid.UUID, body: InterventionIn) -> AdvisorIntervention:
    p.require("intervention.manage")
    u, _ = require_assigned(db, p, student_id)
    iv = AdvisorIntervention(
        advisor_id=p.id,
        student_id=u.id,
        kind=body.kind,
        summary=body.summary.strip(),
        notes=body.notes.strip(),
        follow_up_on=body.follow_up_on,
        risk_level_at_time=student_risk(db, u)["level"],
    )
    db.add(iv)
    db.flush()
    record(
        db,
        "academic.intervention_recorded",
        category="academic",
        actor_id=p.id,
        institution_id=p.institution_id,
        target_type="user",
        target_id=u.id,
        ip=p.ip,
        summary=f"Advisor intervention recorded ({body.kind})",
    )
    return iv


# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
def update_intervention(
    db: Session, p: Principal, intervention_id: uuid.UUID, body: InterventionPatch
) -> AdvisorIntervention:
    p.require("intervention.manage")
    iv = db.get(AdvisorIntervention, intervention_id)
    if iv is None:
        raise NotFound()
    require_assigned(db, p, iv.student_id)
    if iv.advisor_id != p.id:
        raise PermissionDenied("Only the advisor who recorded this intervention can change it.")
    for k, val in body.model_dump(exclude_unset=True).items():
        setattr(iv, k, val)
    db.flush()
    return iv


def assign_advisor(db: Session, actor: Principal, advisor_id: uuid.UUID, student_id: uuid.UUID) -> AdvisorAssignment:
    for uid in (advisor_id, student_id):
        u = db.get(User, uid)
        if u is None or u.institution_id != actor.institution_id:
            raise NotFound()
    a = db.scalar(
        select(AdvisorAssignment).where(
            AdvisorAssignment.advisor_id == advisor_id, AdvisorAssignment.student_id == student_id
        )
    )
    if a is None:
        a = AdvisorAssignment(advisor_id=advisor_id, student_id=student_id)
        db.add(a)
    a.active = True
    db.flush()
    record(
        db,
        "access.advisor_assigned",
        category="access",
        actor_id=actor.id,
        institution_id=actor.institution_id,
        target_type="user",
        target_id=student_id,
        ip=actor.ip,
        summary="Advisor assigned",
        meta={"advisor_id": str(advisor_id)},
    )
    return a


# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
def ui_add_intervention(db: Session, p: Principal, student_id: uuid.UUID, body: Any) -> dict[str, Any]:
    iv = create_intervention(db, p, student_id, InterventionIn(**body))
    db.commit()
    return {"id": str(iv.id), "kind": iv.kind, "summary": iv.summary, "followUpOn": _iso(iv.follow_up_on)}


# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
def ui_advisees(db: Session, p: Principal) -> list[dict[str, Any]]:
    p.require("student.read_assigned")
    ids = db.scalars(
        select(AdvisorAssignment.student_id).where(
            AdvisorAssignment.advisor_id == p.id, AdvisorAssignment.active.is_(True)
        )
    ).all()
    out = []
    for sid in ids:
        level = advisor_level(db, p, sid)
        u = db.get(User, sid)
        if level is None or u is None:
            continue
        row = _risk_out(db, u, student_risk(db, u), detail=level == "detail")
        row["visibility"] = level
        row["successProbability"] = round(1 - row["riskScore"] / 100, 2)
        row["priorityScore"] = row["riskScore"] + (10 if row["interventionStatus"] in ("none", "monitoring") else 0)
        out.append(row)
    return sorted(out, key=lambda x: -x["priorityScore"])


# Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]
def advisor_students(db: Session, p: Principal) -> list[dict[str, Any]]:
    """An advisor's active advisees with risk level and reasons; inputs only where the student allows
    detail. Audited."""
    out = []
    for a in db.scalars(
        select(AdvisorAssignment).where(AdvisorAssignment.advisor_id == p.id, AdvisorAssignment.active.is_(True))
    ):
        u = db.get(User, a.student_id)
        if u is None:
            continue
        level = advisor_level(db, p, u.id)
        r = student_risk(db, u)
        row: dict[str, Any] = {
            "student_id": str(u.id),
            "student_name": u.full_name,
            "visibility": level,
            "level": r["level"],
            "reasons": r["reasons"],
            "support_actions": r["support_actions"],
        }
        if level == "detail":
            row["inputs"] = r["inputs"]
        out.append(row)
    record(
        db,
        "read.advisor_students",
        category="read",
        actor_id=p.id,
        institution_id=p.institution_id,
        ip=p.ip,
        summary="Advisor viewed assigned students",
        meta={"count": len(out)},
    )
    return out
