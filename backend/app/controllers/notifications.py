"""Email delivery — transactional security mail, workload alerts and deadline reminders.

Set `SMTP_HOST` in `.env` to switch from simulated delivery to a real server:

  - Port 465        -> implicit TLS (SMTP_SSL). Gmail: smtp.gmail.com:465 with an App Password.
  - Port 587        -> STARTTLS. Outlook: smtp-mail.outlook.com:587. Office365: smtp.office365.com:587.
  - No SMTP_HOST    -> development mode: messages are kept in `DEV_OUTBOX` and logged, so codes
                       and links can be followed locally. In production this logs a warning.

Delivery never raises: a broken SMTP server must not turn a sign-up into a 500. Failures are
logged (`email_delivery_failed`) and visible through GET /api/v1/admin/email/status.
"""

from __future__ import annotations

import logging
import smtplib
import ssl
from collections import deque
from datetime import timedelta
from email.message import EmailMessage
from html import escape
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.controllers.audit import record
from app.database import as_utc, utcnow
from app.models import Assessment, AssessmentSection, Course, Enrollment, User, UserPreferences

log = logging.getLogger("app.email")

TEMPLATES: dict[str, dict[str, str]] = {
    "otp_email": {
        "subject": "Your sign-in code",
        "body": "Your sign-in code is {code}. It expires in {minutes} minutes. "
        "If you didn't try to sign in, change your password.",
    },
    "email_verification": {
        "subject": "Confirm your email address",
        "body": "Your confirmation code for {app} is {code}. Enter it on the confirmation page, or open "
        "this link: {link} (valid for {hours} hours). If you didn't expect this, ignore it.",
    },
    "password_reset": {
        "subject": "Reset your password",
        "body": "Use this link to reset your password. It expires in {minutes} minutes and works once: {link}\n"
        "If you didn't ask for this, ignore this email.",
    },
    "signup_existing_account": {
        "subject": "Someone tried to create an account with your email",
        "body": "Someone tried to sign up for {app} with this email address, which already has an account. "
        "If it was you, sign in or reset your password: {link}. If not, you can ignore this email.",
    },
    "workload_alert": {
        "subject": "[{app}] {alert_title}",
        "body": "Hello {name},\n\n{message}\n\nContributing deadlines:\n{items}\n\n"
        "Suggested alternative dates: {suggestions}\n\n"
        "Open the workload planner for the full heatmap and to act on this alert.\n\n— {app}",
    },
    "deadline_reminder": {
        "subject": "[{app}] Due soon: {course_code} — {title}",
        "body": "Hello {name},\n\n{title} ({type}) for {course_code} — {course_title} is due {due}.\n"
        "Estimated effort: {hours} h.\n\n"
        "Open the planner to schedule study time, or request an extension if you need one.\n\n— {app}",
    },
    "email_test": {
        "subject": "[{app}] Test email — your SMTP setup works",
        "body": "Hello {name},\n\nThis is a test message from {app}, sent to verify the email "
        "configuration.\n\nServer: {host}:{port} ({secure})\nMode: {mode}\nSent at: {when}\n\n"
        "If you can read this in your inbox, deadline reminders and alert emails will arrive too.\n\n— {app}",
    },
}

DEV_OUTBOX: deque[dict[str, str]] = deque(maxlen=50)

_HTML_STYLE = (
    "body{font-family:Segoe UI,Arial,sans-serif;color:#1a2233;line-height:1.55}"
    ".card{max-width:560px;margin:24px auto;border:1px solid #e3e8f0;border-radius:10px;"
    "padding:24px;background:#ffffff}"
    ".brand{color:#4450ff;font-weight:700;letter-spacing:.4px;text-transform:uppercase;"
    "font-size:12px;margin-bottom:12px}"
    "pre{white-space:pre-wrap;font-family:inherit;margin:0}"
    ".footer{margin-top:20px;font-size:12px;color:#7a869e}"
)


def _html_wrapper(subject: str, text: str) -> str:
    safe_subject = escape(subject)
    body = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return (
        f"<!doctype html><html><body style=\"background:#f4f6fb;margin:0\">"
        f"<div class=\"card\"><div class=\"brand\">{get_settings().app_name}</div>"
        f"<h2 style=\"margin:0 0 12px;font-size:18px\">{safe_subject}</h2>"
        f"<pre>{body}</pre>"
        f"<div class=\"footer\">Sent by {get_settings().app_name}. "
        f"You can manage notification channels in your profile preferences.</div></div></body></html>"
    )


#==============================================================================================
# SMTP transport                                                                             ||
#==============================================================================================


def _smtp_connect(settings: Any) -> smtplib.SMTP:
    """Connect, secure and authenticate. Port 465 speaks TLS from the first byte; any other
    port uses STARTTLS when `smtp_starttls` is set (the default)."""
    if settings.smtp_port == 465:
        smtp = smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=10,
                                context=ssl.create_default_context())
    else:
        smtp = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10)
        if settings.smtp_starttls:
            smtp.ehlo()
            smtp.starttls(context=ssl.create_default_context())
    if settings.smtp_user:
        password = settings.smtp_password
        if hasattr(password, "get_secret_value"):
            password = password.get_secret_value()
        smtp.login(settings.smtp_user, password)
    return smtp


def deliver_email(to: str, subject: str, body: str, html: str | None = None) -> bool:
    """Send one message. True when handed to an SMTP server (or queued in the dev outbox),
    False when delivery failed — the caller decides whether that matters."""
    settings = get_settings()
    msg = EmailMessage()
    msg["From"] = settings.email_from
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    if html:
        msg.add_alternative(html, subtype="html")

    if settings.smtp_host:
        try:
            with _smtp_connect(settings) as smtp:
                smtp.send_message(msg)
            log.info("email_sent to=%s subject=%s", to.rsplit("@", 1)[-1], subject)
            return True
        except Exception:
            log.exception("email_delivery_failed to=%s subject=%s", to.rsplit("@", 1)[-1], subject)
            if settings.env != "production":
                DEV_OUTBOX.append({"to": to, "subject": subject, "body": body, "error": "delivery_failed"})
            return False

    if settings.env == "production":
        log.warning("email_not_sent_no_provider to_domain=%s subject=%s", to.rsplit("@", 1)[-1], subject)
        return False
    DEV_OUTBOX.append({"to": to, "subject": subject, "body": body})
    log.info("simulated email to=%s subject=%s\n%s", to, subject, body)
    return True


def _deliver(to: str, subject: str, body: str) -> None:
    """Back-compat shim used by the auth flows."""
    deliver_email(to, subject, body)


def email_configuration_status() -> dict[str, Any]:
    """What the admin panel needs to show about the mail setup (no secrets)."""
    s = get_settings()
    if s.smtp_host:
        mode = "smtp"
        secure = "ssl" if s.smtp_port == 465 else ("starttls" if s.smtp_starttls else "none")
    elif s.env == "production":
        mode, secure = "unconfigured", "none"
    else:
        mode, secure = "dev_outbox", "none"
    return {
        "mode": mode,
        "smtp_host": s.smtp_host or None,
        "smtp_port": s.smtp_port,
        "security": secure,
        "smtp_user": s.smtp_user or None,
        "email_from": s.email_from,
        "app_url": s.public_app_url,
    }


#==============================================================================================
# Rendered mail with audit trail                                                             ||
#==============================================================================================


def send_app_email(
    db: Session,
    *,
    to: str,
    template: str,
    context: dict[str, Any],
    key: str,
    actor_id=None,
    institution_id=None,
) -> bool:
    """Render one of `TEMPLATES`, deliver it and leave an audit record (no secrets in meta)."""
    tpl = TEMPLATES[template]
    ctx = {"app": get_settings().app_name, **context}
    subject = tpl["subject"].format(**ctx)
    body = tpl["body"].format(**ctx)
    ok = deliver_email(to, subject, body, html=_html_wrapper(subject, body))
    record(
        db,
        "email.sent" if ok else "email.failed",
        category="notification",
        actor_id=actor_id,
        institution_id=institution_id,
        target_type="email",
        summary=f"{template} email to {to}",
        meta={"template": template, "key": key, "delivered": ok},
    )
    return ok


def send_transactional_email(db: Session, user: User, template: str, context: dict[str, Any], key: str) -> None:
    """Security emails bypass notification preferences. `key` identifies the message for auditing."""
    send_app_email(db, to=user.email, template=template, context=context, key=key,
                   actor_id=user.id, institution_id=user.institution_id)


def send_test_email(db: Session, actor: User, to: str | None = None) -> dict[str, Any]:
    """The admin 'Send test email' button — proves the SMTP settings before students rely on them."""
    status = email_configuration_status()
    target = to or actor.email
    ok = send_app_email(
        db, to=target, template="email_test", key="email_test",
        context={
            "name": actor.full_name,
            "host": status["smtp_host"] or "(dev outbox)",
            "port": status["smtp_port"],
            "secure": status["security"],
            "mode": status["mode"],
            "when": as_utc(utcnow()).isoformat(timespec="seconds"),
        },
        actor_id=actor.id, institution_id=actor.institution_id,
    )
    return {"to": target, "delivered": ok, "configuration": status}


#==============================================================================================
# Deadline reminders (demonstrates the Feature 17 email channel end to end)                   ||
#==============================================================================================


def _email_enabled(db: Session, user_id) -> bool:
    prefs = db.get(UserPreferences, user_id)
    return prefs is None or (prefs.channels or {}).get("email", True)


def _course_students(db: Session, course_id) -> list:
    """Every student enrolled in any section of the course."""
    from app.models import Section
    section_ids = [s.id for s in db.scalars(select(Section.id).where(Section.course_id == course_id))]
    if not section_ids:
        return []
    return list(db.scalars(select(Enrollment.student_id).where(Enrollment.section_id.in_(section_ids))))


def _assessment_students(db: Session, assessment: Assessment) -> set:
    """The students in the assessment's sections, or in the whole course if it names none."""
    target_sections = list(db.scalars(
        select(AssessmentSection.section_id).where(AssessmentSection.assessment_id == assessment.id)))
    if not target_sections:
        return set(_course_students(db, assessment.course_id))
    return set(db.scalars(select(Enrollment.student_id).where(Enrollment.section_id.in_(target_sections))))


def _send_reminder(db: Session, student: User, assessment: Assessment, course: Course, actor_id) -> None:
    send_app_email(
        db, to=student.email, template="deadline_reminder",
        key=f"reminder:{assessment.id}:{student.id}",
        context={
            "name": student.full_name,
            "title": assessment.title,
            "type": assessment.type,
            "course_code": course.code,
            "course_title": course.title,
            "due": as_utc(assessment.due_at).strftime("%a %d %b %Y at %H:%M UTC"),
            "hours": assessment.estimated_hours,
        },
        actor_id=actor_id, institution_id=course.institution_id,
    )


def run_deadline_reminders(db: Session, *, within_hours: int = 48, actor_id=None, now=None) -> dict[str, Any]:
    """Email every student about deadlines closing within `within_hours` (default two days).

    One message per assessment; the student's `email` channel is respected. Intended for the
    nightly script, also exposed as POST /api/v1/workload/reminders/run."""
    now = as_utc(now or utcnow())
    horizon = now + timedelta(hours=within_hours)
    stmt = (
        select(Assessment, Course)
        .join(Course, Course.id == Assessment.course_id)
        .where(Assessment.due_at >= now, Assessment.due_at <= horizon)
        .order_by(Assessment.due_at)
    )
    sent = skipped = 0
    assessments_hit = 0
    rows = db.execute(stmt).all()  # materialize before writes below touch the session
    for assessment, course in rows:
        assessments_hit += 1
        for sid in sorted(_assessment_students(db, assessment), key=str):
            student = db.get(User, sid)
            if student is None or not _email_enabled(db, sid):
                skipped += 1
                continue
            _send_reminder(db, student, assessment, course, actor_id)
            sent += 1
    record(db, "notification.deadline_reminders", category="notification", actor_id=actor_id,
           summary=f"Deadline reminders: {sent} sent, {skipped} skipped (no email channel)",
           meta={"sent": sent, "skipped": skipped, "assessments": assessments_hit,
                 "within_hours": within_hours})
    return {"emails_sent": sent, "recipients_skipped": skipped,
            "assessments_in_window": assessments_hit, "within_hours": within_hours}
