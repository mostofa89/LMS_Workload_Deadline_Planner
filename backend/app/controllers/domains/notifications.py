"""Notification centre, multi-channel reminders (F17) and escalation alerts (F18)."""

# Deadline reminders and escalations (run by scheduled jobs; idempotent).
#
# Reminders: for each student and published assessment, the reminder for the
# *smallest* configured offset whose time has come (effective_due - offset <=
# now < effective_due) is sent once. Keys include the effective due date, so an
# approved extension schedules fresh reminders for the new date. A student who
# enrolls late gets one reminder, not a burst of all missed offsets.
#
# Escalations (rule-based, explainable, human review only):
# - missed: a student missed an assessment (no submission after the effective
#   due date) -> the student is told.
# - repeated_missed: >= N misses within the window -> advisor and instructors.
# - at_risk: early-warning level >= configured minimum -> advisor.

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import cast, select, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from app.controllers.constants import (
    TICKET_TARGET_HOURS,
    UI_NOTIFICATION_CATEGORY,
)
from app.controllers.controllers import get_setting, notify, notify_guardians, record
from app.controllers.domains.analytics import student_risk
from app.controllers.domains.clashes import _overrides_and_submissions
from app.controllers.formatting import (
    _iso,
    _relative,
    format_when,
)
from app.controllers.permissions import (
    Principal,
)
from app.controllers.queries import (
    _advisors,
    _own_notification,
    _role_holders,
    _section_staff,
    enrolled_published_assessments,
    join_section_course,
)
from app.controllers.services.email import deliver
from app.models.models import (
    AdvisorAssignment,
    Assessment,
    Course,
    EscalationAlert,
    ExamSession,
    GuardianLink,
    Institution,
    Notification,
    NotificationDelivery,
    SupportTicket,
    Term,
    User,
)
from app.utils import (
    NotFound,
    utcnow,
)


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
def process_due_deliveries(db: Session, now: datetime | None = None, limit: int = 200) -> int:
    now = now or utcnow()
    rows = db.scalars(
        select(NotificationDelivery)
        .where(
            NotificationDelivery.status.in_(("queued", "deferred")),
            NotificationDelivery.next_attempt_at <= now,
        )
        .order_by(NotificationDelivery.next_attempt_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    ).all()
    for d in rows:
        if d.status == "deferred":
            d.status = "queued"
        deliver(db, d, now)
    return len(rows)


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
def send_reminders(db: Session, now: datetime | None = None) -> int:
    now = now or utcnow()
    sent = 0
    for inst in db.scalars(select(Institution)):
        offsets = sorted(int(o) for o in get_setting(db, inst.id, "reminders.offsets_minutes"))
        if not offsets:
            continue
        horizon = now + timedelta(minutes=max(offsets))
        rows = db.execute(
            enrolled_published_assessments(inst.id).where(
                Assessment.due_at > now - timedelta(days=60),
                Assessment.due_at <= horizon + timedelta(days=60),
            )
        ).all()
        if not rows:
            continue
        overrides, submitted = _overrides_and_submissions(db, {a.id for a, _, _ in rows})
        for a, code, sid in rows:
            if (a.id, sid) in submitted:
                continue
            due = max(a.due_at, overrides.get((a.id, sid), a.due_at))
            if not (now < due <= horizon):
                continue
            applicable = [o for o in offsets if due - timedelta(minutes=o) <= now]
            if not applicable:
                continue
            offset = min(applicable)
            student = db.get(User, sid)
            if student is None:
                continue
            key = f"reminder:{a.id}:{sid}:{int(due.timestamp())}:{offset}"
            ctx = {
                "title": a.title,
                "course": code,
                "when": format_when(due, student.timezone),
                "relative": _relative(offset),
            }
            if notify(db, student, "reminder", ctx, data={"assessment_id": str(a.id)}, idempotency_key=key, now=now):
                sent += 1
                notify_guardians(db, student, "reminder", ctx, "deadlines", key)
    db.flush()
    return sent


def _notification_out(n: Notification) -> dict[str, Any]:
    d = n.data or {}
    link = None
    if d.get("assessment_id"):
        link = f"/assignments/{d['assessment_id']}"
    elif d.get("request_id") or d.get("extension_id"):
        link = "/extensions"
    elif d.get("ticket_id"):
        link = "/support"
    return {
        "id": str(n.id),
        "category": UI_NOTIFICATION_CATEGORY.get(n.kind, "system"),
        "kind": n.kind,
        "title": n.title,
        "body": n.body,
        "why": n.why,
        "at": _iso(n.created_at),
        "read": n.read_at is not None,
        "link": link,
        "courseCode": d.get("course_code"),
    }


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
def ui_notifications(db: Session, p: Principal) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(Notification).where(Notification.user_id == p.id).order_by(Notification.created_at.desc()).limit(200)
    )
    return [_notification_out(n) for n in rows]


def ui_notification_read(db: Session, p: Principal, nid: uuid.UUID) -> dict[str, Any]:
    n = _own_notification(db, p, nid)
    n.read_at = n.read_at or utcnow()
    db.commit()
    return {"ok": True}


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
def ui_notifications_read_all(db: Session, p: Principal) -> dict[str, Any]:
    db.execute(
        update(Notification)
        .where(Notification.user_id == p.id, Notification.read_at.is_(None))
        .values(read_at=utcnow())
    )
    db.commit()
    return {"ok": True}


def ui_notification_delete(db: Session, p: Principal, nid: uuid.UUID) -> dict[str, Any]:
    db.delete(_own_notification(db, p, nid))
    db.commit()
    return {"deleted": True}


# Feature F17 / FR-17 — Multi-Channel Reminders (Owner: Member 4)
def send_staff_reminders(db: Session, now: datetime | None = None) -> int:
    """F17 — Multi-Channel Reminders for staff actors (in-app + the channels each user chose):
    - Registrar: an upcoming exam sitting in a published timetable, at the configured reminder offsets.
    - Help Desk: an open ticket assigned to them (or unassigned) that is nearing its target time.
    Idempotent: one reminder per item, recipient and offset."""
    now = now or utcnow()
    sent = 0
    for inst in db.scalars(select(Institution)):
        offsets = sorted(int(o) for o in get_setting(db, inst.id, "reminders.offsets_minutes"))
        if offsets:
            horizon = now + timedelta(minutes=max(offsets))
            registrars = _role_holders(db, inst.id, "registrar")
            if registrars:
                rows = db.execute(
                    join_section_course(
                        select(ExamSession, Assessment, Course.code).join(
                            Assessment, Assessment.id == ExamSession.assessment_id
                        )
                    )
                    .join(Term, Term.id == ExamSession.term_id)
                    .where(
                        Assessment.institution_id == inst.id,
                        Assessment.canceled_at.is_(None),
                        Term.timetable_published_at.is_not(None),
                        ExamSession.starts_at > now,
                        ExamSession.starts_at <= horizon,
                    )
                ).all()
                for es, a, code in rows:
                    applicable = [o for o in offsets if es.starts_at - timedelta(minutes=o) <= now]
                    if not applicable:
                        continue
                    offset = min(applicable)
                    for r in registrars:
                        ctx = {
                            "title": f"Exam sitting: {code} {a.title}",
                            "context": f"Room {es.room or 'TBA'}",
                            "when": format_when(es.starts_at, r.timezone),
                            "relative": _relative(offset),
                            "why": "You manage the exam timetable for your institution.",
                        }
                        if notify(
                            db,
                            r,
                            "staff_reminder",
                            ctx,
                            data={"exam_session_id": str(es.id)},
                            idempotency_key=f"reminder:exam:{es.id}:{r.id}:{offset}",
                            now=now,
                        ):
                            sent += 1
        agents = _role_holders(db, inst.id, "support")
        if not agents:
            continue
        tickets = db.scalars(
            select(SupportTicket).where(
                SupportTicket.institution_id == inst.id, SupportTicket.status.in_(("open", "in_progress", "waiting"))
            )
        ).all()
        for t in tickets:
            target = t.created_at + timedelta(hours=TICKET_TARGET_HOURS.get(t.priority, 72))
            left = target - now
            # Remind once when 25 % of the target window remains, and once when it is overdue.
            window = timedelta(hours=TICKET_TARGET_HOURS.get(t.priority, 72)) * 0.25
            stage = "overdue" if left <= timedelta(0) else ("due_soon" if left <= window else None)
            if stage is None:
                continue
            recipients = [a for a in agents if t.assignee_id in (None, a.id)]
            for r in recipients:
                ctx = {
                    "title": f"Ticket: {t.subject[:80]}",
                    "context": f"{t.priority.capitalize()} priority",
                    "when": format_when(target, r.timezone),
                    "relative": "overdue" if stage == "overdue" else "soon",
                    "why": "You work the help-desk queue and this ticket is nearing its target time.",
                }
                if notify(
                    db,
                    r,
                    "staff_reminder",
                    ctx,
                    data={"ticket_id": str(t.id)},
                    idempotency_key=f"reminder:ticket:{t.id}:{r.id}:{stage}",
                    now=now,
                ):
                    sent += 1
    db.flush()
    return sent


# Feature F18 / FR-18 — Escalation Alerts (Owner: Member 4)
def alerts_for(db: Session, p: Principal, limit: int = 200) -> list[tuple[EscalationAlert, str]]:
    """Escalation alerts addressed to the caller (and only those), newest first, with the student's name."""
    rows = db.scalars(
        select(EscalationAlert)
        .where(cast(EscalationAlert.recipient_ids, JSONB).contains([str(p.id)]))
        .order_by(EscalationAlert.created_at.desc())
        .limit(limit)
    ).all()
    names = dict(db.execute(select(User.id, User.full_name).where(User.id.in_({a.student_id for a in rows}))).all())
    return [(a, names.get(a.student_id, "")) for a in rows]


# Feature F18 / FR-18 — Escalation Alerts (Owner: Member 4)
def acknowledge_alert(db: Session, p: Principal, alert_id: uuid.UUID) -> tuple[EscalationAlert, str]:
    """Marks an alert as reviewed by one of its recipients (audited once). It changes nothing about the student."""
    a = db.get(EscalationAlert, alert_id)
    if a is None or str(p.id) not in a.recipient_ids:
        raise NotFound()
    if a.status != "acknowledged":
        a.status = "acknowledged"
        record(
            db,
            "academic.alert_acknowledged",
            category="academic",
            actor_id=p.id,
            institution_id=p.institution_id,
            target_type="escalation_alert",
            target_id=a.id,
            ip=p.ip,
            summary=f"Escalation alert ({a.rule_key}) acknowledged",
        )
    student = db.get(User, a.student_id)
    return a, student.full_name if student else ""


# Feature F18 / FR-18 — Escalation Alerts (Owner: Member 4)
def _alert(
    db: Session,
    student: User,
    rule: str,
    level: str,
    reasons: list[dict[str, str]],
    recipients: list[User],
    run_key: str,
    summary: str,
    why: str,
) -> bool:
    if db.scalar(select(EscalationAlert.id).where(EscalationAlert.run_key == run_key)):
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
            {"student_name": student.full_name if r.id != student.id else "You", "summary": summary, "why": why},
            data={"student_id": str(student.id), "rule": rule, "reasons": reasons},
            idempotency_key=f"{run_key}:{r.id}",
        )
    db.flush()
    return True


# Feature F18 / FR-18 — Escalation Alerts (Owner: Member 4)
def run_escalations(db: Session, now: datetime | None = None) -> int:
    now = now or utcnow()
    created = 0
    for inst in db.scalars(select(Institution)):
        rules = get_setting(db, inst.id, "escalation.rules")
        window = timedelta(days=int(rules["repeated_missed_window_days"]))
        rows = db.execute(
            enrolled_published_assessments(inst.id).where(
                Assessment.due_at < now,
                Assessment.due_at >= now - window,
            )
        ).all()
        overrides, submitted = _overrides_and_submissions(db, {a.id for a, _, _ in rows})
        misses: dict[uuid.UUID, list[tuple[Assessment, str]]] = {}
        for a, code, sid in rows:
            due = max(a.due_at, overrides.get((a.id, sid), a.due_at))
            if due < now and (a.id, sid) not in submitted:
                misses.setdefault(sid, []).append((a, code))
        for sid, items in misses.items():
            student = db.get(User, sid)
            if student is None:
                continue
            if rules["missed_enabled"]:
                for a, code in items:
                    if _alert(
                        db,
                        student,
                        "missed",
                        "watch",
                        [{"code": "MISSED", "text": f"No submission for {code} {a.title}."}],
                        [student],
                        f"esc:missed:{a.id}:{sid}",
                        f"You missed {code} {a.title}.",
                        "Nothing was submitted by the due date. You can contact your instructor.",
                    ):
                        created += 1
            if len(items) >= int(rules["repeated_missed_threshold"]):
                recipients: list[User] = []
                if rules["notify_advisor"]:
                    recipients += _advisors(db, sid)
                if rules["notify_instructor"]:
                    for sec in {a.section_id for a, _ in items}:
                        recipients += _section_staff(db, sec, "instructor")
                # F18: teaching assistants of the affected sections and linked guardians are told too.
                if rules.get("notify_ta", True):
                    for sec in {a.section_id for a, _ in items}:
                        recipients += _section_staff(db, sec, "teaching_assistant")
                if rules.get("notify_guardian", True):
                    recipients += _guardian_recipients(db, student, "submission_status")
                recipients = list({r.id: r for r in recipients}.values())
                bucket = now.date().isoformat()
                reasons = [
                    {
                        "code": "REPEATED_MISSED",
                        "text": f"{len(items)} missed assessments in the last {window.days} days.",
                    }
                ]
                if recipients and _alert(
                    db,
                    student,
                    "repeated_missed",
                    "elevated",
                    reasons,
                    recipients,
                    f"esc:repeat:{sid}:{bucket}",
                    f"{len(items)} missed assessments in {window.days} days.",
                    "You support this student, and the repeated-missed rule fired. Review before acting.",
                ):
                    created += 1
        # At-risk for advised students.
        order = ["none", "watch", "elevated", "high"]
        min_level = order.index(rules["at_risk_min_level"])
        for adv in db.scalars(select(AdvisorAssignment).where(AdvisorAssignment.active.is_(True))):
            student = db.get(User, adv.student_id)
            if student is None or student.institution_id != inst.id:
                continue
            risk = student_risk(db, student, now)
            if order.index(risk["level"]) >= min_level:
                advisor = db.get(User, adv.advisor_id)
                if advisor and _alert(
                    db,
                    student,
                    "at_risk",
                    risk["level"],
                    risk["reasons"],
                    [advisor],
                    f"esc:risk:{student.id}:{now.date().isocalendar()[1]}:{risk['level']}",
                    "Early-warning level: " + risk["level"] + ".",
                    "You're this student's advisor and the early-warning rule fired.",
                ):
                    created += 1
    return created


# Feature F18 / FR-18 — Escalation Alerts (Owner: Member 4)
def _guardian_recipients(db: Session, student: User, field: str = "submission_status") -> list[User]:
    """F18 — linked guardians who opted into notifications and may see `field` for this student."""
    allowed = set(get_setting(db, student.institution_id, "guardian.allowed_fields"))
    if field not in allowed:
        return []
    out = []
    for link in db.scalars(
        select(GuardianLink).where(
            GuardianLink.student_id == student.id,
            GuardianLink.status == "active",
            GuardianLink.verified_at.is_not(None),
            GuardianLink.revoked_at.is_(None),
            GuardianLink.notify.is_(True),
        )
    ):
        if field in (link.permitted_fields or []):
            g = db.get(User, link.guardian_id)
            if g is not None:
                out.append(g)
    return out
