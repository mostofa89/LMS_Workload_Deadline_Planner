"""Email and SMS provider adapters (ADR-0006): simulated providers, SMTP and the provider factories."""

from __future__ import annotations

import smtplib
import ssl
import uuid
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Protocol

from app.config import get_settings


# Email / SMS / push provider adapters. Provider details stay behind this
# interface (ADR-0006).
#
# Status labels:
# - SimulatedEmailProvider / SimulatedSmsProvider: **Simulated**. Nothing leaves
#   the system; deliveries are recorded with simulated=True and status
#   "simulated". They are never reported as delivered.
# - SmtpEmailProvider: real SMTP code, **not exercised against a real server in
#   this repository's tests** (unverified).
# - Push: channel modeled ("push-ready"); no provider configured.
class ProviderError(Exception):
    """Transient failure; the delivery will be retried with backoff."""


@dataclass(frozen=True)
class SendResult:
    provider: str
    provider_message_id: str
    status: str  # "sent" | "simulated"
    simulated: bool


class EmailProvider(Protocol):
    name: str
    simulated: bool

    def send(self, to: str, subject: str, body: str, idempotency_key: str) -> SendResult: ...


class SmsProvider(Protocol):
    name: str
    simulated: bool

    def send(self, to: str, body: str, idempotency_key: str) -> SendResult: ...


class SimulatedEmailProvider:
    name = "simulated-email"
    simulated = True
    fail_next: int = 0  # test hook to exercise retry paths

    def send(self, to: str, subject: str, body: str, idempotency_key: str) -> SendResult:
        if SimulatedEmailProvider.fail_next > 0:
            SimulatedEmailProvider.fail_next -= 1
            raise ProviderError("simulated transient failure")
        return SendResult(self.name, f"sim-{uuid.uuid4().hex[:16]}", "simulated", True)


class SimulatedSmsProvider:
    name = "simulated-sms"
    simulated = True

    def send(self, to: str, body: str, idempotency_key: str) -> SendResult:
        return SendResult(self.name, f"sim-{uuid.uuid4().hex[:16]}", "simulated", True)


class SmtpEmailProvider:  # pragma: no cover - requires a real SMTP server
    name = "smtp"
    simulated = False

    def send(self, to: str, subject: str, body: str, idempotency_key: str) -> SendResult:
        s = get_settings()
        if not s.smtp_host:
            raise ProviderError("SMTP host not configured")
        msg = EmailMessage()
        msg["From"] = s.smtp_from
        msg["To"] = to
        msg["Subject"] = subject
        msg_id = f"<{idempotency_key.replace(':', '.')}@lms-planner>"
        msg["Message-ID"] = msg_id
        msg.set_content(body)
        ctx = ssl.create_default_context()
        try:
            # Port 465 is implicit TLS (SMTPS); any other port upgrades with STARTTLS.
            smtp_cls = smtplib.SMTP_SSL if s.smtp_port == 465 else smtplib.SMTP
            kwargs: dict[str, object] = {"context": ctx} if s.smtp_port == 465 else {}
            with smtp_cls(s.smtp_host, s.smtp_port, timeout=10, **kwargs) as smtp:  # type: ignore[arg-type]
                if s.smtp_port != 465:
                    smtp.starttls(context=ctx)
                if s.smtp_user and s.smtp_password:
                    smtp.login(s.smtp_user, s.smtp_password.get_secret_value())
                smtp.send_message(msg)
        except (OSError, smtplib.SMTPException) as exc:
            raise ProviderError(type(exc).__name__) from exc
        return SendResult(self.name, msg_id, "sent", False)


def email_provider() -> EmailProvider:
    return SmtpEmailProvider() if get_settings().email_provider == "smtp" else SimulatedEmailProvider()


def sms_provider() -> SmsProvider:
    return SimulatedSmsProvider()
