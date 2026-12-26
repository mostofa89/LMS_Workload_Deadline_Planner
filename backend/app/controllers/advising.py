"""An advisor's students, and the support they were given (feature 29)."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.controllers.course_access import Principal
from app.controllers.course_queries import audit
from app.controllers.formatting import iso
from app.controllers.queries import load_users
from app.controllers.risk import _risk_cards, risk_for_students, student_risk
from app.controllers.student_access import require_assigned
from app.models import AdvisorAssignment, AdvisorIntervention


def advisees(db: Session, p: Principal) -> list[dict[str, Any]]:
    """The advisor's students with early-warning detail (trends only where the student allows "detail")."""
    p.need("student.read_assigned")
    ids = list(
        db.scalars(
            select(AdvisorAssignment.student_id).where(
                AdvisorAssignment.advisor_id == p.id, AdvisorAssignment.active.is_(True)
            )
        )
    )
    students = list(load_users(db, ids).values())
    risks = risk_for_students(db, students)
    out = []
    for card, student in zip(_risk_cards(db, students, risks), students, strict=True):
        visibility = student.preferences.advisor_visibility if student.preferences else "aggregate"
        if visibility != "detail":
            card.update(gpaTrend=[], performanceTrend=[], workloadStatus="light")
        card["visibility"] = visibility
        card["successProbability"] = round(1 - card["riskScore"] / 100, 2)
        card["priorityScore"] = card["riskScore"] + (10 if card["interventionStatus"] in ("none", "monitoring") else 0)
        out.append(card)
    return sorted(out, key=lambda c: -c["priorityScore"])


def add_intervention(db: Session, p: Principal, student_id: uuid.UUID, fields: dict[str, Any]) -> dict[str, Any]:
    p.need("intervention.manage")
    student, _ = require_assigned(db, p, student_id)
    intervention = AdvisorIntervention(
        advisor_id=p.id,
        student_id=student.id,
        kind=fields["kind"],
        summary=fields["summary"].strip(),
        notes=fields["notes"].strip(),
        follow_up_on=fields["follow_up_on"],
        risk_level_at_time=student_risk(db, student)["level"],
    )
    db.add(intervention)
    db.flush()
    audit(
        db,
        p,
        "academic.intervention_recorded",
        "academic",
        f"Advisor intervention recorded ({fields['kind']})",
        target_type="user",
        target_id=student.id,
    )
    return {
        "id": str(intervention.id),
        "kind": intervention.kind,
        "summary": intervention.summary,
        "followUpOn": iso(intervention.follow_up_on),
    }
