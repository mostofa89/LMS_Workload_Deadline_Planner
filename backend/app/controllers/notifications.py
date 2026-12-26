"""Email delivery — transactional security mail.

Set `SMTP_HOST` in `.env` to switch from simulated delivery to a real server:

  - Port 465        -> implicit TLS (SMTP_SSL). Gmail: smtp.gmail.com:465 with an App Password.
  - Port 587        -> STARTTLS. Outlook: smtp-mail.outlook.com:587. Office365: smtp.office365.com:587.
  - No SMTP_HOST    -> development mode: messages are kept in `DEV_OUTBOX` and logged, so codes
                       and links can be followed locally. In production this logs a warning.

Delivery never raises: a broken SMTP server must not turn a sign-up into a 500. Failures are
logged (`email_delivery_failed`) and recorded in the audit trail (`email.failed`).
"""

from __future__ import annotations

import logging
import smtplib
import ssl
import uuid
from collections import deque
from email.message import EmailMessage
from html import escape
from typing import Any

from sqlalchemy.orm import Session

from app.config import get_settings
from app.controllers.audit import record
from app.models import User

log = logging.getLogger("app.email")

IMPLICIT_TLS_PORT = 465
SMTP_TIMEOUT_SECONDS = 10

TEMPLATES: dict[str, dict[str, str]] = {
    "passkey_added": {
        "subject": "A passkey was added to your account",
        "body": "A passkey named \"{name}\" was added to your {app} account. If this wasn't you, remove it in "
        "Settings > Security and change your password.",
    },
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

_HTML_STYLE = (
    "body{font-family:Segoe UI,Arial,sans-serif;color:#1a2233;line-height:1.55}"
    ".card{max-width:560px;margin:24px auto;border:1px solid #e3e8f0;border-radius:10px;"
    "padding:24px;background:#ffffff}"
    ".brand{color:#4450ff;font-weight:700;letter-spacing:.4px;text-transform:uppercase;"
    "font-size:12px;margin-bottom:12px}"
    "pre{white-space:pre-wrap;font-family:inherit;margin:0}"
    ".footer{margin-top:20px;font-size:12px;color:#7a869e}"
)


def html_wrapper(subject: str, text: str) -> str:
    safe_subject = escape(subject)
    body = escape(text, quote=False)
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
    if settings.smtp_port == IMPLICIT_TLS_PORT:
        smtp: smtplib.SMTP = smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=SMTP_TIMEOUT_SECONDS,
                                              context=ssl.create_default_context())
    else:
        smtp = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=SMTP_TIMEOUT_SECONDS)
        if settings.smtp_starttls:
            smtp.ehlo()
            smtp.starttls(context=ssl.create_default_context())
    if settings.smtp_user:
        smtp.login(settings.smtp_user, settings.smtp_password)
    return smtp


def _send_by_smtp(settings: Any, message: EmailMessage, domain: str) -> bool:
    """False if it failed. The logs get only the recipient's domain."""
    subject = message["Subject"]
    try:
        with _smtp_connect(settings) as smtp:
            smtp.send_message(message)
        log.info("email_sent to=%s subject=%s", domain, subject)
        return True
    except Exception:
        log.exception("email_delivery_failed to=%s subject=%s", domain, subject)
        return False


def deliver_email(to: str, subject: str, body: str, html: str) -> bool:
    """Send one message. True when handed to an SMTP server (or queued in the dev outbox),
    False when delivery failed — the caller decides whether that matters."""
    settings = get_settings()
    message = EmailMessage()
    message["From"] = settings.email_from
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)
    message.add_alternative(html, subtype="html")

    domain = to.rsplit("@", 1)[-1]
    if settings.smtp_host:
        if _send_by_smtp(settings, message, domain):
            return True
        if settings.env != "production":
            DEV_OUTBOX.append({"to": to, "subject": subject, "body": body, "error": "delivery_failed"})
        return False

    if settings.env == "production":
        log.warning("email_not_sent_no_provider to_domain=%s subject=%s", domain, subject)
        return False
    DEV_OUTBOX.append({"to": to, "subject": subject, "body": body})
    log.info("simulated email to=%s subject=%s\n%s", to, subject, body)
    return True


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
    actor_id: uuid.UUID | None = None,
    institution_id: uuid.UUID | None = None,
) -> bool:
    """Render one of `TEMPLATES`, deliver it and leave an audit record (no secrets in meta)."""
    texts = TEMPLATES[template]
    values = {"app": get_settings().app_name, **context}
    subject = texts["subject"].format(**values)
    body = texts["body"].format(**values)
    delivered = deliver_email(to, subject, body, html=html_wrapper(subject, body))
    record(
        db,
        "email.sent" if delivered else "email.failed",
        category="notification",
        actor_id=actor_id,
        institution_id=institution_id,
        target_type="email",
        summary=f"{template} email to {to}",
        meta={"template": template, "key": key, "delivered": delivered},
    )
    return delivered


def send_transactional_email(db: Session, user: User, template: str, context: dict[str, Any], key: str) -> None:
    """Security emails bypass notification preferences. `key` identifies the message for auditing."""
    send_app_email(db, to=user.email, template=template, context=context, key=key,
                   actor_id=user.id, institution_id=user.institution_id)
