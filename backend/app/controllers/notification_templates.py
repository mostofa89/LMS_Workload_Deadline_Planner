"""The wording of every notification (feature 17), and the check on wording that an institution chooses itself."""

from __future__ import annotations

from typing import Any

from app.controllers.exceptions import ValidationFailed
from app.controllers.formatting import template_placeholders

TEMPLATE_FIELDS = ("title", "body", "why")
TEMPLATE_MAX_LEN = {"title": 200, "body": 2000, "why": 300}
# Security and recovery messages carry codes and links; institutions can't reword them.
LOCKED_TEMPLATE_KINDS = frozenset(
    {"otp_email", "password_reset", "email_verification", "signup_existing_account", "passkey_added"}
)
TEMPLATES: dict[str, dict[str, str]] = {
    "reminder": {
        "title": "{title} is due {relative}",
        "body": "{course}: {title} is due {when}.",
        "why": "You're enrolled in {course} and reminders are on for deadlines.",
    },
    "group_assigned": {
        "title": "You're in {group}",
        "body": "{course}: you've been placed in {group} for {title}. Open Project boards to meet your team.",
        "why": "You're enrolled in {course}, and its staff assigned project groups.",
    },
    "assessment_published": {
        "title": "New {kind}: {title}",
        "body": "{course} published {title}, due {when}.",
        "why": "You're enrolled in {course}.",
    },
    "assessment_rescheduled": {
        "title": "{title} has a new due date",
        "body": "{course} moved {title} from {old_when} to {when}.",
        "why": "You're enrolled in {course} and this deadline changed.",
    },
    "extension_requested": {
        "title": "Extension requested for {title}",
        "body": "{student} requested an extension for {title} to {when}.",
        "why": "You review extension requests for {course}.",
    },
    "extension_decision": {
        "title": "Extension {decision_label} for {title}",
        "body": "Your extension request for {title} was {decision_label}. {comment}",
        "why": "You requested an extension for {title}.",
    },
    "extension_reviewed": {
        "title": "{role} reviewed {student}'s extension for {title}",
        "body": "{reviewer} ({role}) {recommendation} for {title} in {course}.",
        "why": "You review extension requests for {course}.",
    },
    "grade_posted": {
        "title": "Grade posted for {title}",
        "body": "Your grade for {title} in {course} is available.",
        "why": "You submitted {title}.",
    },
    "announcement": {"title": "{title}", "body": "{body}", "why": "You're a member of {scope_name}."},
    "escalation": {"title": "{student_name} may need support", "body": "{summary}", "why": "{why}"},
    "staff_reminder": {"title": "{title} {relative}", "body": "{context}: {title} — {when}.", "why": "{why}"},
    "mention": {
        "title": "{author} mentioned you",
        "body": "{author} mentioned you in a discussion on {title}.",
        "why": "Someone mentioned you in a discussion you can see.",
    },
    "digest": {"title": "Your {period} summary", "body": "{summary}", "why": "You chose to receive a {period} digest."},
    "report_ready": {
        "title": "Your report is ready",
        "body": "The {kind} report you requested is ready to download.",
        "why": "You requested this report.",
    },
    "exam_timetable_published": {
        "title": "Exam timetable published for {term}",
        "body": "The exam timetable for {term} is now available in your calendar.",
        "why": "You're enrolled in a course with an exam this term.",
    },
    "ticket_update": {
        "title": "Support ticket updated: {subject}",
        "body": "Your ticket is now {status}.",
        "why": "You opened this support ticket.",
    },
    "risk_review": {
        "title": "{count} students need a check-in",
        "body": "{count} of your assigned students are currently at high risk. Review them on your dashboard.",
        "why": "You're the academic advisor for these students.",
    },
    "guardian_linked": {
        "title": "{guardian} can now see your selected information",
        "body": "{guardian} used your code and is now linked to your account. You can end the link in Settings.",
        "why": "You created a guardian invite code.",
    },
    "otp_email": {
        "title": "Your sign-in code",
        "body": "Your sign-in code is {code}. It expires in 10 minutes. If you didn't try to sign in, change your "
        "password.",
        "why": "Someone is signing in to your account.",
    },
    "email_verification": {
        "title": "Confirm your email address",
        "body": "Your confirmation code for {app} is {code}. Enter it on the confirmation page, or open this link: "
        "{link} (valid for {hours} hours). If you didn't expect this, ignore it.",
        "why": "An account was created or its email was changed.",
    },
    "signup_existing_account": {
        "title": "Someone tried to create an account with your email",
        "body": "Someone tried to sign up for {app} with this email address, which already has an account. If it was "
        "you, sign in or reset your password: {link}. If not, you can ignore this email.",
        "why": "Sign-up was attempted with your email address.",
    },
    "passkey_added": {
        "title": "A passkey was added to your account",
        "body": 'A passkey named "{name}" was added to your {app} account. If this wasn\'t you, remove it in '
        "Settings > Security and change your password.",
        "why": "Passkeys can sign in to your account, so every new one is announced.",
    },
    "password_reset": {
        "title": "Reset your password",
        "body": "Use this link to reset your password. It expires in {minutes} minutes and works once: {link}\n"
        "If you didn't ask for this, ignore this email.",
        "why": "A password reset was requested for your account.",
    },
}


class _BlankMissing(dict[str, Any]):
    def __missing__(self, key: str) -> str:
        return ""


def render_template(
    kind: str, ctx: dict[str, Any], overrides: dict[str, dict[str, str]] | None = None
) -> dict[str, str]:
    template = dict(TEMPLATES[kind])
    if overrides and kind not in LOCKED_TEMPLATE_KINDS:
        template.update({k: v for k, v in (overrides.get(kind) or {}).items() if k in TEMPLATE_FIELDS})
    values = _BlankMissing(ctx)
    return {k: v.format_map(values) for k, v in template.items()}


def validate_template_overrides(value: dict[str, dict[str, str]]) -> dict[str, dict[str, str]]:
    """Each override names a known, unlocked kind, uses only title/body/why within length limits, and only the
    placeholders the built-in template provides."""
    out: dict[str, dict[str, str]] = {}
    for kind, fields in value.items():
        if kind not in TEMPLATES:
            raise ValidationFailed(f"There's no notification template called '{kind}'.", code="INVALID_TEMPLATE")
        if kind in LOCKED_TEMPLATE_KINDS:
            raise ValidationFailed("Security message templates can't be changed.", code="TEMPLATE_LOCKED")
        if set(fields) - set(TEMPLATE_FIELDS):
            raise ValidationFailed("Templates have only a title, body and reason (why).", code="INVALID_TEMPLATE")
        allowed = set().union(*(template_placeholders(TEMPLATES[kind][f]) for f in TEMPLATE_FIELDS))
        clean: dict[str, str] = {}
        for name, text in fields.items():
            text = text.strip()
            if not text:
                raise ValidationFailed(f"The {name} can't be empty.", code="INVALID_TEMPLATE")
            if len(text) > TEMPLATE_MAX_LEN[name]:
                raise ValidationFailed(
                    f"The {name} can be at most {TEMPLATE_MAX_LEN[name]} characters.", code="INVALID_TEMPLATE"
                )
            try:
                extra = template_placeholders(text) - allowed
            except ValueError as exc:
                raise ValidationFailed(str(exc), code="INVALID_TEMPLATE") from exc
            if extra:
                raise ValidationFailed(
                    "Unknown placeholder(s): "
                    + ", ".join("{" + x + "}" for x in sorted(extra))
                    + ". Available: "
                    + ", ".join("{" + x + "}" for x in sorted(allowed)),
                    code="INVALID_TEMPLATE",
                    details={"unknown": sorted(extra), "allowed": sorted(allowed)},
                )
            clean[name] = text
        if clean:
            out[kind] = clean
    return out
