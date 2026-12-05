"""Transactional email (sign-in codes, verification and reset links).

No email provider is wired up yet, so delivery is simulated: outside production the rendered message
is logged and kept in `DEV_OUTBOX` so you can follow codes and links locally. The audit record never
contains the code or link. Plug a real provider in at `_deliver`.
"""

from __future__ import annotations

import logging
from collections import deque
from typing import Any

import smtplib
from email.message import EmailMessage

from sqlalchemy.orm import Session

from app.config import get_settings
from app.controllers.audit import record
from app.models import User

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
}

DEV_OUTBOX: deque[dict[str, str]] = deque(maxlen=50)


def _deliver(to: str, subject: str, body: str) -> None:
    settings = get_settings()

    if settings.smtp_host:
        msg = EmailMessage()
        msg["From"] = settings.email_from
        msg["To"] = to
        msg["Subject"] = subject
        msg.set_content(body)
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as smtp:
            if settings.smtp_starttls:
                smtp.starttls()
            if settings.smtp_user:
                smtp.login(settings.smtp_user, settings.smtp_password)
            smtp.send_message(msg)
        return

    if settings.env == "production":
        log.warning("email_not_sent_no_provider to_domain=%s subject=%s", to.rsplit("@", 1)[-1], subject)
        return
    DEV_OUTBOX.append({"to": to, "subject": subject, "body": body})
    log.info("simulated email to=%s subject=%s\n%s", to, subject, body)


def send_transactional_email(db: Session, user: User, template: str, context: dict[str, Any], key: str) -> None:
    """Security emails bypass notification preferences. `key` identifies the message for auditing."""
    tpl = TEMPLATES[template]
    ctx = {"app": get_settings().app_name, **context}
    _deliver(user.email, tpl["subject"].format(**ctx), tpl["body"].format(**ctx))
    record(
        db,
        "email.sent",
        category="notification",
        actor_id=user.id,
        institution_id=user.institution_id,
        target_type="user",
        target_id=user.id,
        summary=f"{template} email sent",
        meta={"template": template, "key": key},
    )
