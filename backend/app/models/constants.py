"""Domain constants shared by the models and the controllers."""

from __future__ import annotations

# F7 / FR-07 — Deadline Extension Workflow: request states that still await a decision.
# requested -> (instructor) approved | rejected | countered | pending_coordinator
# pending_coordinator -> (coordinator) approved | rejected | countered
# countered -> (student) approved (accept counter) | rejected (decline counter)
# requested | countered | pending_coordinator -> (student) withdrawn
OPEN_STATES = ("requested", "countered", "pending_coordinator")
