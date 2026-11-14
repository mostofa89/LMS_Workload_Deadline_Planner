"""Localized notification and email message templates (title, body, why) and the rules for which
kinds institutions may not override.

Split out of app/controllers/controllers.py so the controllers keep only the main business logic.
"""

from __future__ import annotations

TEMPLATES: dict[str, dict[str, dict[str, str]]] = {
    "en": {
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
        "grade_posted": {
            "title": "Grade posted for {title}",
            "body": "Your grade for {title} in {course} is available.",
            "why": "You submitted {title}.",
        },
        "announcement": {
            "title": "{title}",
            "body": "{body}",
            "why": "You're a member of {scope_name}.",
        },
        "escalation": {
            "title": "{student_name} may need support",
            "body": "{summary}",
            "why": "{why}",
        },
        # F17: reminders for staff actors (Registrar exam sittings, Help Desk ticket targets).
        "staff_reminder": {
            "title": "{title} {relative}",
            "body": "{context}: {title} — {when}.",
            "why": "{why}",
        },
        # F7: an advisor or the help desk reviewed an extension request.
        "extension_reviewed": {
            "title": "{role} reviewed {student}'s extension for {title}",
            "body": "{reviewer} ({role}) {recommendation} for {title} in {course}.",
            "why": "You review extension requests for {course}.",
        },
        "mention": {
            "title": "{author} mentioned you",
            "body": "{author} mentioned you in a discussion on {title}.",
            "why": "Someone mentioned you in a discussion you can see.",
        },
        "digest": {
            "title": "Your {period} summary",
            "body": "{summary}",
            "why": "You chose to receive a {period} digest.",
        },
        "report_ready": {
            "title": "Your report is ready",
            "body": "The {kind} report you scheduled is ready to download.",
            "why": "You scheduled this report.",
        },
        "otp_email": {
            "title": "Your sign-in code",
            "body": "Your sign-in code is {code}. It expires in 10 minutes. "
            "If you didn't try to sign in, change your password.",
            "why": "Someone is signing in to your account.",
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
        "email_verification": {
            "title": "Confirm your email address",
            "body": "Your confirmation code for {app} is {code}. Enter it on the confirmation page, or open "
            "this link: {link} (valid for {hours} hours). If you didn't expect this, ignore it.",
            "why": "An account was created or its email was changed.",
        },
        "signup_existing_account": {
            "title": "Someone tried to create an account with your email",
            "body": "Someone tried to sign up for {app} with this email address, which already has an account. "
            "If it was you, sign in or reset your password: {link}. If not, you can ignore this email.",
            "why": "Sign-up was attempted with your email address.",
        },
        "guardian_linked": {
            "title": "{guardian} can now see your selected information",
            "body": "{guardian} used your code and is now linked to your account. "
            "You can end the link at any time in Settings.",
            "why": "You created a guardian invite code.",
        },
        "password_reset": {
            "title": "Reset your password",
            "body": "Use this link to reset your password. It expires in {minutes} minutes "
            "and works once: {link}\nIf you didn't ask for this, ignore this email.",
            "why": "A password reset was requested for your account.",
        },
    }
}


# Security and account-recovery messages carry codes and links; their wording ships with the release
# and can't be overridden per institution (an edited template could drop the code or add a link).
LOCKED_TEMPLATE_KINDS = frozenset({"otp_email", "password_reset", "email_verification", "signup_existing_account"})


TEMPLATE_FIELDS = ("title", "body", "why")


TEMPLATE_MAX_LEN = {"title": 200, "body": 2000, "why": 300}
