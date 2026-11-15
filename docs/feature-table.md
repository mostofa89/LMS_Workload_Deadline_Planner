# Feature table (agreed list, updated 2026-11-07)

Per the Project Outline (Section 3.2.1), all CRUD operations on the same entity by the same actor using the same
logic count as **one** feature. The list has **25 features** (minimum 20), and every member owns at least five.

F1–F23 are the agreed features. F25 and F31 keep the IDs they have in the SRS and the code, and were added so that
Member 1 owns five features. Sprint values are the planned allocation. **Status** is what was verified in the code
on 2026-11-07: each listed actor can complete their part from the screens. Every model, controller, route and screen
carries a comment such as `# Feature F7 / FR-07 — …`, and the evidence is in [traceability.md](traceability.md) and
[feature-registry.md](feature-registry.md).

| Req. ID | Requirement / Feature | Feature Description | Actor | MVC Components Touched | Planned Sprint | Status |
|---|---|---|---|---|---|---|
| F1 / FR-01 | User Authentication | Secure sign-in/sign-out for registered users; support integration with institutional single sign-on and two-factor authentication where configured. Owner: Member 1 | All users | User model; Authentication Controller; Login/Logout Views | Sprint 1 | Complete (SSO simulated: no institutional provider configured) |
| F2 / FR-02 | Role-Based Access Control | Assign role-based permissions so each user can access only the functions and records permitted for their role. Owner: Member 1 | System Admin; All users | User/Role models; Authorization Middleware/Guards; Access-controlled Views | Sprint 1–2 | Complete |
| F3 / FR-03 | Profile and Notification Preferences | Allow users to view/update profile details and choose notification preferences. Owner: Member 1 | All users | User/Preference models; Profile Controller; Profile and Settings Views | Sprint 1–2 | Complete |
| F25 / FR-25 | Audit Logs and System Configuration | Record security, academic, configuration and export events (redacted) and let administrators change system settings, thresholds, notification templates, terms and holidays, with before/after values audited. Owner: Member 1 | System Admin; Super Admin; Help Desk (read-only audit) | AuditEvent/InstitutionSetting models; Audit and Configuration Controllers; Audit Log and Admin Configuration Views | Sprint 3 | Complete |
| F31 / FR-31 | Self Sign-up | Let students (with a signup key), parents/guardians (with a student-issued code) and staff (with an administrator-issued registration key) create accounts with email confirmation, without revealing existing accounts or allowing privilege escalation. Owner: Member 1 | Student; Parent/Guardian; Staff; System Admin | User/RegistrationKey/GuardianInvite models; Signup Controller; Register and Registration Keys Views | Sprint 1–2 | Complete |
| F4 / FR-04 | Course and Section Management | Create and maintain courses, sections, instructors, teaching assistants, and student enrolments. Owner: Member 2 | Instructor; Course Coordinator; System Admin | Course/Section/Enrollment models; Course Controller; Course Views | Sprint 1 | Complete |
| F5 / FR-05 | Assessment and Deadline Creation | Create assignments, quizzes, and exams with descriptions, availability, due dates, and submission instructions. Owner: Member 2 | Instructor; TA; Exam Controller | Assessment/Deadline models; Assessment Controller; Assessment Forms and Lists | Sprint 1 | Complete |
| F6 / FR-06 | Unified Deadline Calendar | Display course assignments, quizzes, exams, milestones, and approved deadline changes in a consolidated calendar. Owner: Member 2 | Student; Instructor; Coordinator; Parent/Guardian; Registrar | Deadline/Assessment models; Calendar Controller; Calendar View | Sprint 2 | Complete |
| F7 / FR-07 | Deadline Extension Workflow | Allow students to request deadline extensions and authorized staff to review, approve, or reject requests with a recorded decision. Owner: Member 2 | Student; Instructor; Coordinator; Academic Advisor; Helpdesk | ExtensionRequest model; Extension Controller; Request/Review Views | Sprint 2 | Complete (advisors and Help Desk add recorded reviews; instructors and coordinators decide) |
| F8 / FR-08 | Late Submission Policies | Configure late-submission rules and calculate applicable penalties according to the policy attached to an assessment. Owner: Member 2 | Instructor; TA; Coordinator | LatePolicy/Submission models; Policy and Submission Controllers; Policy Views | Sprint 2 | Complete |
| F9 / FR-09 | Project Milestones | Create and track project phases and milestone deadlines for individual or group projects. Owner: Member 2 | Instructor; TA; Student | Milestone/Project models; Milestone Controller; Milestone Views | Sprint 2 | Complete |
| F10 / FR-10 | Task Effort Estimation | Let students estimate the time required for each academic task and revise the estimate when needed. Owner: Member 3 | Student; Instructor | TaskEstimate model; Workload Controller; Task Estimate View | Sprint 2 | Complete |
| F11 / FR-11 | Personal Workload Dashboard | Summarize a student's upcoming tasks, estimated effort, deadlines, and progress in one dashboard. Owner: Member 3 | Student; Academic Advisor; Parent/Guardian | Task/Deadline/TimeLog models; Dashboard Controller; Dashboard View | Sprint 2 | Complete |
| F12 / FR-12 | Weekly Workload Heatmap | Visualize estimated academic workload by day or week to help users identify busy periods. Owner: Member 3 | Student; Instructor; Coordinator; Department Head | TaskEstimate/Deadline models; Workload Controller; Heatmap View | Sprint 2 | Complete |
| F13 / FR-13 | Deadline Clash and Overload Detection | Identify overlapping deadlines and workload that exceeds configured thresholds, and present warnings to relevant users. Owner: Member 3 | Student; Instructor; Coordinator; Registrar | Deadline/Workload models; Clash Detection Service and Controller; Warning View | Sprint 3 | Complete |
| F14 / FR-14 | Smart Study Planner | Generate a suggested study schedule using task deadlines, estimated effort, and available study time. Owner: Member 3 | Student | StudyPlan/TaskEstimate models; Study Planner Service and Controller; Study Plan View | Sprint 3 | Complete |
| F15 / FR-15 | Cross-Course Workload Balancing | Provide a course-level view of workload distribution to help teaching staff coordinate assessment timing. Owner: Member 3 | Instructor; Coordinator; Department Head | Course/Assessment/Workload models; Workload Analysis Controller; Balancing View | Sprint 3 | Complete |
| F16 / FR-16 | Time Tracking per Task | Allow students to record time spent on academic tasks and compare actual time with estimated effort. Owner: Member 3 | Student; Academic Advisor | TimeLog/Task models; Time Tracking Controller; Time Log View | Sprint 2 | Complete (advisor view requires the student's consent) |
| F17 / FR-17 | Multi-Channel Reminders | Send reminders about upcoming deadlines through configured in-app and supported external notification channels. Owner: Member 4 | Student; Parent/Guardian; Registrar; Helpdesk | Notification/Preference models; Notification Controller and Queue/Service; Notification View | Sprint 2 | Complete (email simulated until SMTP is configured; SMS simulated) |
| F18 / FR-18 | Escalation Alerts | Escalate missed or at-risk deadlines to the appropriate staff based on configured rules. Owner: Member 4 | Instructor; TA; Academic Advisor; Parent/Guardian | Alert/Deadline models; Alert Controller and Scheduler; Alert View | Sprint 3 | Complete |
| F19 / FR-19 | Group Project Task Board | Provide a Kanban-style board for group members to assign, update, and monitor project tasks. Owner: Member 4 | Student; TA | Group/ProjectTask models; Task Board Controller; Kanban Board View | Sprint 2 | Complete |
| F20 / FR-20 | Announcements and Discussion Threads | Allow authorized course staff to publish announcements and users to participate in course discussion threads. Owner: Member 4 | Instructor; TA; Student; Coordinator; System Admin | Announcement/Discussion models; Communication Controller; Announcement and Discussion Views | Sprint 1–2 | Complete |
| F21 / FR-21 | Submission and Progress Analytics | Aggregate submission and progress information into course-level and cohort-level summaries. Owner: Member 4 | Instructor; TA; Coordinator; Department Head; System Admin | Submission/Progress models; Analytics Controller/Service; Analytics Views | Sprint 3 | Complete |
| F22 / FR-22 | At-Risk Student Early Warning | Identify students who may be at risk based on missed deadlines, low progress, or configured workload indicators. Owner: Member 4 | Instructor; Coordinator; Department Head; Academic Advisor | Submission/Progress/Alert models; Early Warning Service and Controller; At-Risk View | Sprint 3 | Complete (Department Head sees aggregate counts only, for privacy) |
| F23 / FR-23 | Report Export | Generate downloadable progress and workload reports in PDF and spreadsheet formats for authorized users. Owner: Member 4 | Instructor; Coordinator; Department Head; Academic Advisor; Parent/Guardian; System Admin | Report model; Report Controller/Export Service; Report Views | Sprint 3–4 | Complete (scheduled email delivery simulated until SMTP is configured) |

## Features per member

| Member | Features | Count |
|---|---|---|
| Member 1 | F1, F2, F3, F25, F31 | 5 |
| Member 2 | F4, F5, F6, F7, F8, F9 | 6 |
| Member 3 | F10, F11, F12, F13, F14, F15, F16 | 7 |
| Member 4 | F17, F18, F19, F20, F21, F22, F23 | 7 |
| **Total** | | **25** |

The code also implements features that are not in this table and have no owner: F24 Calendar Synchronization,
F26 Role Dashboards, F27 Exam Timetable, F28 Support Tickets, F29 Advising and Interventions, F30 Global Search
and the machine-learning models ML01–ML09.
