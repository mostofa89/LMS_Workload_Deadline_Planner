"""Alerts to the people who support a student after missed work (feature 18)."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import cast, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from app.controllers.assessments import section_instructors
from app.controllers.course_access import Principal
from app.controllers.course_queries import audit
from app.controllers.exceptions import NotFound
from app.controllers.queries import (
    join_section_course,
    load_users,
    overrides_for,
    submissions_for,
    teaching,
    user_names,
)
from app.controllers.reminders import notify
from app.controllers.risk import RISK_LEVEL_ORDER, student_risk
from app.controllers.settings import get_setting
from app.database import utcnow
from app.models import (
    AdvisorAssignment,
    Assessment,
    Course,
    Enrollment,
    EscalationAlert,
    GuardianLink,
    Institution,
    Section,
    User,
)


def guardian_recipients(db: Session, student: User, field: str) -> list[User]:
    """Linked guardians who opted into notifications and may see `field` for this student."""
    if field not in set(get_setting(db, student.institution_id, "guardian.allowed_fields")):
        return []
    links = db.scalars(
        select(GuardianLink).where(
            GuardianLink.student_id == student.id,
            GuardianLink.status == "active",
            GuardianLink.verified_at.is_not(None),
            GuardianLink.revoked_at.is_(None),
            GuardianLink.notify.is_(True),
        )
    )
    ids = [link.guardian_id for link in links if field in (link.permitted_fields or [])]
    return list(load_users(db, ids).values())


def _alert_row(alert: EscalationAlert, name: str) -> dict[str, Any]:
    return {
        "id": alert.id,
        "student_id": alert.student_id,
        "student_name": name,
        "rule_key": alert.rule_key,
        "level": alert.level,
        "reasons": alert.reasons,
        "status": alert.status,
        "created_at": alert.created_at,
        "why": "Rule-based alert for human review. It doesn't make any decision about the student.",
    }


def alerts(db: Session, p: Principal) -> list[dict[str, Any]]:
    """Escalation alerts addressed to the caller (and only those), newest first."""
    rows = list(
        db.scalars(
            select(EscalationAlert)
            .where(cast(EscalationAlert.recipient_ids, JSONB).contains([str(p.id)]))
            .order_by(EscalationAlert.created_at.desc())
            .limit(200)
        )
    )
    names = user_names(db, {a.student_id for a in rows})
    return [_alert_row(a, names.get(a.student_id, "")) for a in rows]


def acknowledge_alert(db: Session, p: Principal, alert_id: uuid.UUID) -> dict[str, Any]:
    """Mark an alert as reviewed (audited once). It changes nothing about the student."""
    alert = db.get(EscalationAlert, alert_id)
    if alert is None or str(p.id) not in alert.recipient_ids:
        raise NotFound()
    if alert.status != "acknowledged":
        alert.status = "acknowledged"
        audit(
            db,
            p,
            "academic.alert_acknowledged",
            "academic",
            f"Escalation alert ({alert.rule_key}) acknowledged",
            target_type="escalation_alert",
            target_id=alert.id,
        )
    return _alert_row(alert, user_names(db, {alert.student_id}).get(alert.student_id, ""))


def _raise_alert(
    db: Session,
    student: User,
    rule: str,
    level: str,
    reasons: list[dict[str, Any]],
    recipients: list[User],
    run_key: str,
    summary: str,
    why: str,
) -> bool:
    if not recipients or db.scalar(select(EscalationAlert.id).where(EscalationAlert.run_key == run_key)):
        return False
    db.add(
        EscalationAlert(
            student_id=student.id,
            rule_key=rule,
            level=level,
            reasons=reasons,
            recipient_ids=[str(r.id) for r in recipients],
            run_key=run_key,
        )
    )
    for r in recipients:
        notify(
            db,
            r,
            "escalation",
            {"student_name": "You" if r.id == student.id else student.full_name, "summary": summary, "why": why},
            data={"student_id": str(student.id), "rule": rule},
            idempotency_key=f"{run_key}:{r.id}",
        )
    db.flush()
    return True


def run_escalations(db: Session, now: datetime | None = None) -> int:
    """Worker job. Missed: tell the student. Repeated missed (threshold in the window): tell advisor, instructors,
    TAs and guardians who may see submission status. At-risk advisees: tell the advisor (weekly per level)."""
    now = now or utcnow()
    tas = teaching("teaching_assistant")
    created = 0
    for institution in db.scalars(select(Institution)):
        rules = get_setting(db, institution.id, "escalation.rules")
        window = timedelta(days=int(rules["repeated_missed_window_days"]))
        rows = db.execute(
            join_section_course(select(Assessment, Course.code, Enrollment.student_id))
            .join(Enrollment, (Enrollment.section_id == Section.id) & (Enrollment.status == "active"))
            .where(
                Assessment.institution_id == institution.id,
                Assessment.state == "published",
                Assessment.canceled_at.is_(None),
                Assessment.due_at < now,
                Assessment.due_at >= now - window,
            )
        ).all()
        student_ids = list({sid for _, _, sid in rows})
        assessment_ids = list({a.id for a, _, _ in rows})
        overrides = overrides_for(db, student_ids, assessment_ids)
        submitted = set(submissions_for(db, student_ids, assessment_ids))
        misses: dict[uuid.UUID, list[tuple[Assessment, str]]] = defaultdict(list)
        for a, code, sid in rows:
            if max(a.due_at, overrides.get((sid, a.id), a.due_at)) < now and (sid, a.id) not in submitted:
                misses[sid].append((a, code))
        users = load_users(db, list(misses))
        for sid, items in misses.items():
            student = users.get(sid)
            if student is None:
                continue
            if rules["missed_enabled"]:
                for a, code in items:
                    created += _raise_alert(
                        db,
                        student,
                        "missed",
                        "watch",
                        [{"code": "MISSED", "text": f"No submission for {code} {a.title}."}],
                        [student],
                        f"esc:missed:{a.id}:{sid}",
                        f"You missed {code} {a.title}.",
                        "Nothing was submitted by the due date. You can contact your instructor.",
                    )
            if len(items) >= int(rules["repeated_missed_threshold"]):
                sections = {a.section_id for a, _ in items}
                recipients: list[User] = []
                if rules["notify_advisor"]:
                    recipients += list(
                        db.scalars(
                            select(User)
                            .join(AdvisorAssignment, AdvisorAssignment.advisor_id == User.id)
                            .where(AdvisorAssignment.student_id == sid, AdvisorAssignment.active.is_(True))
                        )
                    )
                for section_id in sections:
                    if rules["notify_instructor"]:
                        recipients += section_instructors(db, section_id)
                    if rules.get("notify_ta", True):
                        assistants = select(User).join(tas, tas.c.user_id == User.id)
                        recipients += db.scalars(assistants.where(tas.c.section_id == section_id))
                if rules.get("notify_guardian", True):
                    recipients += guardian_recipients(db, student, "submission_status")
                text = f"{len(items)} missed assessments in the last {window.days} days."
                created += _raise_alert(
                    db,
                    student,
                    "repeated_missed",
                    "elevated",
                    [{"code": "REPEATED_MISSED", "text": text}],
                    list({r.id: r for r in recipients}.values()),
                    f"esc:repeat:{sid}:{now.date().isoformat()}",
                    text,
                    "You support this student, and the repeated-missed rule fired. Review before acting.",
                )
        minimum = RISK_LEVEL_ORDER.index(rules["at_risk_min_level"])
        advised = db.execute(
            select(AdvisorAssignment.student_id, AdvisorAssignment.advisor_id)
            .join(User, User.id == AdvisorAssignment.student_id)
            .where(AdvisorAssignment.active.is_(True), User.institution_id == institution.id)
        ).all()
        people = load_users(db, {i for row in advised for i in row})
        for student_id, advisor_id in advised:
            student, advisor = people.get(student_id), people.get(advisor_id)
            if student is None or advisor is None:
                continue
            risk = student_risk(db, student, now)
            if RISK_LEVEL_ORDER.index(risk["level"]) >= minimum:
                created += _raise_alert(
                    db,
                    student,
                    "at_risk",
                    risk["level"],
                    risk["reasons"],
                    [advisor],
                    f"esc:risk:{student.id}:{now:%G-W%V}:{risk['level']}:{advisor_id}",
                    f"Early-warning level: {risk['level']}.",
                    "You're this student's advisor and the early-warning rule fired.",
                )
    return created
