# Roles, capabilities and data scope

Generated from `backend/app/controllers/permissions.py` (`cd backend && python -m app.controllers.permissions`).
Every capability is evaluated **together with a data scope** from the user's grant. Authorization is
enforced server-side in `app/controllers/permissions.py`; list and aggregate queries apply scope inside SQL.

## Data scopes

| Role | Grant scope | What the scope means in practice |
|---|---|---|
| Student | `self` | Own courses (active enrollments), own assessments, submissions, plans, time logs, preferences. |
| Instructor | `section` | Assigned sections only. Can narrow TA grants in own sections; cannot assign instructors. |
| Teaching Assistant | `section` + `granted_capabilities` | Effective capabilities = TA role ∩ grant allowlist. |
| Course Coordinator | `program` | Sections whose cohort belongs to the program; final approval of long extensions. |
| Department Head | `department` | Department aggregates (cohort heatmaps, course load, analytics, early-warning level counts suppressed below `analytics.min_cohort_size`). No rosters, no individual student workload or risk, no student-level exports. |
| Academic Advisor | `institution` + assignment | Only actively assigned students; day-level detail only if the student allows (`advisor_visibility=detail`). |
| Parent/Guardian | `institution` + link | Only verified, consented, active links; read-only; only fields on the link that are also within the `guardian.allowed_fields` policy ceiling. |
| Registrar | `institution` | Terms, holidays and the exam timetable (schedule, clash check, publish); published exams across the institution; term archival. |
| Helpdesk | `institution` | Support tickets (internal notes, status), user search (audited), minimal audit view, redacted dispute view. Cannot edit academic records. |
| System Administrator | `institution` | Configuration, users, roles, MFA resets (audited), ML model training/activation/retirement. No grading or extension decisions. |

Cross-cutting rules: nobody can change their own grants or reset their own 2FA; custom roles can't hold
capabilities their creator lacks; granting a role or issuing a registration key requires holding every
administrator-only capability that role carries (`ESCALATION_DENIED`), so delegated user management can't
mint administrators; self-scoped custom roles can only hold student capabilities.
Resources outside the caller's scope return **404** (existence is not revealed) or **403** for coarse
capability failures.

## Capability matrix

| Capability | Student | Instructor | Teaching Assistant | Course Coordinator | Department Head | Academic Advisor | Parent / Guardian | Registrar | System Administrator | Super Administrator | Support / Help Desk |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `self.read` (Read own courses, assessments, submissions, plans, time logs) | Yes |  |  |  |  |  |  |  |  |  |  |
| `submission.create` (Submit own work) | Yes |  |  |  |  |  |  |  |  |  |  |
| `extension.request` (Request an extension for own assessment) | Yes |  |  |  |  |  |  |  |  |  |  |
| `studyplan.manage` (Manage own study plan) | Yes |  |  |  |  |  |  |  |  |  |  |
| `timelog.manage` (Manage own time logs) | Yes |  |  |  |  |  |  |  |  |  |  |
| `deadline_swap.request` (Request a deadline change) | Yes |  |  |  |  |  |  |  |  |  |  |
| `course.read` (Read courses, sections and rosters in scope) |  | Yes | Yes | Yes | Yes |  |  | Yes | Yes | Yes |  |
| `course.manage` (Create and edit courses and sections) |  |  |  |  |  |  |  |  | Yes | Yes |  |
| `enrollment.manage` (Enroll and drop students, import rosters) |  | Yes |  |  |  |  |  |  | Yes | Yes |  |
| `term.archive` (Archive a term) |  |  |  |  |  |  |  | Yes | Yes | Yes |  |
| `assessment.read` (Read assessments in scope) |  | Yes | Yes | Yes | Yes |  |  |  |  |  |  |
| `assessment.create` (Create assessments) |  | Yes | Yes |  |  |  |  |  |  |  |  |
| `assessment.update` (Edit and reschedule assessments) |  | Yes | Yes |  |  |  |  |  |  |  |  |
| `assessment.publish` (Publish assessments) |  | Yes |  |  |  |  |  |  |  |  |  |
| `submission.read` (Read submissions in scope) |  | Yes | Yes | Yes |  |  |  |  | Yes | Yes |  |
| `submission.grade` (Grade submissions) |  | Yes | Yes |  |  |  |  |  |  |  |  |
| `penalty.waive` (Waive late penalties (reason required)) |  | Yes |  | Yes |  |  |  |  |  |  |  |
| `latepolicy.manage` (Configure late-submission policies on assessments in scope) |  |  |  | Yes |  |  |  |  |  |  |  |
| `extension.read` (Read extension requests in scope) |  | Yes | Yes | Yes |  |  |  |  | Yes | Yes |  |
| `extension.approve` (Approve, reject or counter extension requests) |  | Yes |  | Yes |  |  |  |  |  |  |  |
| `extension.coordinate` (Final approval for long extensions) |  |  |  | Yes |  |  |  |  |  |  |  |
| `extension.review` (Add a recorded review or recommendation to an extension request) |  |  |  |  |  | Yes |  |  |  |  | Yes |
| `deadline_swap.decide` (Decide deadline change requests) |  | Yes |  | Yes |  |  |  |  |  |  |  |
| `workload.read` (Read aggregated workload in scope) |  | Yes | Yes | Yes | Yes |  |  |  |  |  |  |
| `analytics.read` (Read analytics in scope) |  | Yes | Yes | Yes | Yes |  |  |  | Yes | Yes |  |
| `risk.read` (Read early-warning indicators in scope) |  | Yes |  | Yes |  | Yes |  |  | Yes | Yes |  |
| `report.export` (Export reports) |  | Yes |  | Yes | Yes |  |  |  | Yes | Yes |  |
| `report.export_student` (Export a progress report for an assigned or linked student) |  |  |  |  |  | Yes | Yes |  |  |  |  |
| `student.read_assigned` (Read assigned students (advisor)) |  |  |  |  |  | Yes |  |  |  |  |  |
| `timelog.read_assigned` (Read time logs of assigned students (advisor, with consent)) |  |  |  |  |  | Yes |  |  |  |  |  |
| `guardian.read_linked` (Read verified linked students (guardian)) |  |  |  |  |  |  | Yes |  |  |  |  |
| `exam.read` (Read exam calendars) |  |  |  |  |  |  |  | Yes |  |  |  |
| `exam.manage` (Manage exam scheduling and publish the exam timetable) |  |  |  |  |  |  |  | Yes |  |  |  |
| `term.manage` (Create and edit academic terms and holidays) |  |  |  |  |  |  |  | Yes | Yes | Yes |  |
| `announcement.manage` (Create announcements) |  | Yes | Yes | Yes | Yes |  |  |  | Yes | Yes |  |
| `discussion.moderate` (Moderate discussions) |  | Yes | Yes |  |  |  |  |  | Yes | Yes |  |
| `board.manage` (Create group boards) |  | Yes | Yes |  |  |  |  |  |  |  |  |
| `support.read` (Search users and read support-relevant data) |  |  |  |  |  |  |  |  | Yes | Yes | Yes |
| `audit.read_minimal` (Read minimal audit and dispute detail) |  |  |  |  |  |  |  |  | Yes | Yes | Yes |
| `support.manage` (Work support tickets (assign, comment, change status)) |  |  |  |  |  |  |  |  | Yes | Yes | Yes |
| `intervention.manage` (Record and update interventions for assigned students) |  |  |  |  |  | Yes |  |  |  |  |  |
| `ml.read` (Read ML model versions, metrics and drift) |  |  |  |  |  |  |  |  | Yes | Yes |  |
| `ml.manage` (Train, activate and retire ML model versions) |  |  |  |  |  |  |  |  | Yes | Yes |  |
| `admin.manage` (Grant or revoke administrator roles and change administrator permissions) |  |  |  |  |  |  |  |  |  | Yes |  |
| `audit.read` (Read the full audit log) |  |  |  |  |  |  |  |  | Yes | Yes |  |
| `config.manage` (Change system configuration) |  |  |  |  |  |  |  |  | Yes | Yes |  |
| `role.manage` (Manage roles and grants) |  |  |  |  |  |  |  |  | Yes | Yes |  |
| `user.manage` (Create and manage users, guardian links, advisor assignments) |  |  |  |  |  |  |  |  | Yes | Yes |  |
| `mfa.reset` (Reset another user's second factor) |  |  |  |  |  |  |  |  | Yes | Yes |  |
| `integration.manage` (Configure integrations) |  |  |  |  |  |  |  |  | Yes | Yes |  |

### Default data scope per role

- **Student**: default grant scope `self`
- **Instructor**: default grant scope `section`
- **Teaching Assistant**: default grant scope `section`
- **Course Coordinator**: default grant scope `program`
- **Department Head**: default grant scope `department`
- **Academic Advisor**: default grant scope `institution`
- **Parent/Guardian**: default grant scope `institution`
- **Exam Controller/Registrar**: default grant scope `institution`
- **System Administrator**: default grant scope `institution`
- **Support/Helpdesk**: default grant scope `institution`
