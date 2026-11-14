"""Allowed values (status, kind and category tuples) used by the models' check constraints and the controllers.

Split out of app/models/models.py so it keeps only the SQLAlchemy model classes.
"""

from __future__ import annotations

# F5 / FR-05 — Assessments: allowed assessment types and states.
ASSESSMENT_TYPES = ("assignment", "quiz", "lab", "project", "presentation", "exam")


ASSESSMENTS_STATES = ("draft", "scheduled", "published", "canceled")


# F7 / FR-07 — Deadline Extension Workflow: open and all request states.
# requested -> (instructor) approved | rejected | countered | pending_coordinator
# pending_coordinator -> (coordinator) approved | rejected | countered
# countered -> (student) approved (accept counter) | rejected (decline counter)
# requested | countered | pending_coordinator -> (student) withdrawn
OPEN_STATES = ("requested", "countered", "pending_coordinator")


EXTENSIONS_STATES = (*OPEN_STATES, "approved", "rejected", "withdrawn")


# F23 / FR-23 — Report Export: report kinds.
REPORT_KINDS = (
    "workload",
    "deadlines",
    "extension_history",
    "late_submissions",
    "risk_list",
    "department_workload",
)


# F29 / FR-29 — Advising and Interventions: intervention kinds and outcomes.
KINDS = ("meeting", "email", "call", "referral", "study_plan", "other")


OUTCOMES = ("pending", "improved", "no_change", "referred", "closed")


# F28 / FR-28 — Support Tickets: categories, priorities and statuses.
CATEGORIES = ("account", "access", "extension_dispute", "deadline", "technical", "other")


PRIORITIES = ("low", "normal", "high", "urgent")


SUPPORT_STATUSES = ("open", "in_progress", "waiting", "resolved", "closed")


# ML — Machine-learning models: prediction tasks and model-version statuses.
TASKS = ("risk", "effort", "forecast", "estimation")


ML_STATUSES = ("candidate", "active", "retired")
