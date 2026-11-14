"""Business use cases, one module per feature area (the code is tagged `Feature F<n> / FR-<n>`).

Layering: a domain imports only lower layers (``controllers.controllers``, ``queries``, ``actions``,
``permissions``, ``formatting``, services and providers) and the domains listed before it in
``tests/test_architecture.py``; it never imports a view.

Functions named ``ui_*`` return the JSON shape one WorkloadHub screen renders (see
frontend/src/types/index.ts). They apply the same section/capability scoping as the typed REST use
cases and delegate every write to the use case that owns the rule, so the web UI can't do anything
the core API wouldn't allow. In these shapes a "course id" is a SECTION id: sections are what
students enrol in and staff are assigned to.

Actor coverage (every actor listed for a feature can complete its part of the workflow):

- F6  Parent/Guardian sees the linked student's deadlines on the calendar (only the "deadlines" field).
- F7  Academic Advisor (advisees) and Help Desk (disputed requests) add a *recorded review* to an
      extension request. Deciding stays with instructors/coordinators (``extension.approve``).
- F8  Course Coordinator configures an assessment's late policy (``latepolicy.manage``) and may waive.
- F16 Academic Advisor compares an advisee's logged time with their estimates (consent: "detail").
- F17 Registrar gets reminders for upcoming exam sittings; Help Desk for tickets nearing their target.
- F18 Escalations also reach the section's TAs and linked guardians ("submission_status" field).
- F23 Advisor and Parent/Guardian export one student's progress report (``report.export_student``).
"""
