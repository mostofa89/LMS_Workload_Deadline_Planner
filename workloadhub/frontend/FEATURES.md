# Frontend feature index (F1–F25)

Every screen, component and helper in `src/` starts with a header comment naming the feature it belongs to,
for example `// Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)`. A file used by several
features carries all of their headers and is listed under each one. This index is generated from those headers.

Other files are labelled `// Shared — used by several features`. The shadcn/ui primitives in `src/components/ui/` and the tests are not labelled.

The public landing page (`/`) is marketing content, not one of the features. It lives in `src/components/landing/` with one file per section; see [the landing section](#landing-page-not-a-feature).

## F1 — User Authentication

- [app/login/page.tsx](src/app/login/page.tsx)
- [app/register/page.tsx](src/app/register/page.tsx)
- [app/sso/callback/[provider]/page.tsx](src/app/sso/callback/[provider]/page.tsx)
- [app/two-factor/page.tsx](src/app/two-factor/page.tsx)
- [app/verify-email/page.tsx](src/app/verify-email/page.tsx)
- [components/features/auth/brand-panel.tsx](src/components/features/auth/brand-panel.tsx)
- [components/features/auth/sso-options.tsx](src/components/features/auth/sso-options.tsx)
- [components/features/settings/security-tab.tsx](src/components/features/settings/security-tab.tsx)
- [contexts/auth-context.tsx](src/contexts/auth-context.tsx)

## F2 — Role-Based Access Control

- [app/(app)/registration-keys/page.tsx](src/app/(app)/registration-keys/page.tsx)
- [app/(app)/roles-permissions/page.tsx](src/app/(app)/roles-permissions/page.tsx)
- [app/(app)/users/page.tsx](src/app/(app)/users/page.tsx)
- [components/features/admin/rbac-matrix.tsx](src/components/features/admin/rbac-matrix.tsx)
- [components/features/admin/users-table.tsx](src/components/features/admin/users-table.tsx)
- [hooks/use-capabilities.ts](src/hooks/use-capabilities.ts)
- [hooks/use-nav-items.ts](src/hooks/use-nav-items.ts)
- [lib/access.ts](src/lib/access.ts)

## F3 — Profile and Notification Preferences

- [app/(app)/settings/page.tsx](src/app/(app)/settings/page.tsx)
- [components/features/parent/notification-preferences.tsx](src/components/features/parent/notification-preferences.tsx)
- [components/features/settings/appearance-tab.tsx](src/components/features/settings/appearance-tab.tsx)
- [components/features/settings/notifications-tab.tsx](src/components/features/settings/notifications-tab.tsx)
- [components/features/settings/profile-tab.tsx](src/components/features/settings/profile-tab.tsx)
- [components/features/settings/settings-ui.tsx](src/components/features/settings/settings-ui.tsx)

## F4 — Course and Section Management

- [app/(app)/course-management/page.tsx](src/app/(app)/course-management/page.tsx)
- [app/(app)/courses/[id]/page.tsx](src/app/(app)/courses/[id]/page.tsx)
- [app/(app)/courses/page.tsx](src/app/(app)/courses/page.tsx)
- [app/(app)/terms/page.tsx](src/app/(app)/terms/page.tsx)
- [components/features/courses/course-announcements-tab.tsx](src/components/features/courses/course-announcements-tab.tsx)
- [components/features/courses/course-assignments-tab.tsx](src/components/features/courses/course-assignments-tab.tsx)
- [components/features/courses/course-card.tsx](src/components/features/courses/course-card.tsx)
- [components/features/courses/course-discussions-tab.tsx](src/components/features/courses/course-discussions-tab.tsx)
- [components/features/courses/course-grades-tab.tsx](src/components/features/courses/course-grades-tab.tsx)
- [components/features/courses/course-header.tsx](src/components/features/courses/course-header.tsx)
- [components/features/courses/course-modules-tab.tsx](src/components/features/courses/course-modules-tab.tsx)
- [components/features/courses/course-overview-tab.tsx](src/components/features/courses/course-overview-tab.tsx)
- [components/features/courses/course-resources-tab.tsx](src/components/features/courses/course-resources-tab.tsx)
- [components/features/instructor/course-overview.tsx](src/components/features/instructor/course-overview.tsx)

## F5 — Assessment and Deadline Creation

- [app/(app)/assessments/page.tsx](src/app/(app)/assessments/page.tsx)
- [app/(app)/assignments/[id]/page.tsx](src/app/(app)/assignments/[id]/page.tsx)
- [app/(app)/assignments/[id]/submit/page.tsx](src/app/(app)/assignments/[id]/submit/page.tsx)
- [app/(app)/assignments/page.tsx](src/app/(app)/assignments/page.tsx)
- [components/features/assignments/assignment-card.tsx](src/components/features/assignments/assignment-card.tsx)
- [components/features/assignments/shared.tsx](src/components/features/assignments/shared.tsx)
- [components/features/instructor/assessment-manage-dialog.tsx](src/components/features/instructor/assessment-manage-dialog.tsx)
- [components/features/instructor/assessments-table.tsx](src/components/features/instructor/assessments-table.tsx)
- [components/features/instructor/create-assessment-dialog.tsx](src/components/features/instructor/create-assessment-dialog.tsx)

## F6 — Unified Deadline Calendar

- [app/(app)/calendar/page.tsx](src/app/(app)/calendar/page.tsx)
- [components/features/calendar/add-event-dialog.tsx](src/components/features/calendar/add-event-dialog.tsx)
- [components/features/calendar/calendar-utils.ts](src/components/features/calendar/calendar-utils.ts)
- [components/features/calendar/calendar-view.tsx](src/components/features/calendar/calendar-view.tsx)
- [components/features/calendar/event-details-dialog.tsx](src/components/features/calendar/event-details-dialog.tsx)
- [components/features/calendar/summary-panel.tsx](src/components/features/calendar/summary-panel.tsx)
- [components/features/instructor/deadline-timeline.tsx](src/components/features/instructor/deadline-timeline.tsx)

## F7 — Deadline Extension Workflow

- [app/(app)/extensions/page.tsx](src/app/(app)/extensions/page.tsx)
- [components/features/advisor/extension-escalations.tsx](src/components/features/advisor/extension-escalations.tsx)
- [components/features/extensions/advise-dialog.tsx](src/components/features/extensions/advise-dialog.tsx)
- [components/features/extensions/extension-card.tsx](src/components/features/extensions/extension-card.tsx)
- [components/features/extensions/instructor-extension-card.tsx](src/components/features/extensions/instructor-extension-card.tsx)
- [components/features/extensions/new-extension-dialog.tsx](src/components/features/extensions/new-extension-dialog.tsx)
- [components/features/extensions/review-dialog.tsx](src/components/features/extensions/review-dialog.tsx)
- [components/features/extensions/shared.tsx](src/components/features/extensions/shared.tsx)
- [components/features/instructor/extension-requests-card.tsx](src/components/features/instructor/extension-requests-card.tsx)
- [components/features/support/extension-disputes.tsx](src/components/features/support/extension-disputes.tsx)

## F8 — Late Submission Policies

- [app/(app)/instructor/grading/page.tsx](src/app/(app)/instructor/grading/page.tsx)
- [components/features/assignments/submission-history.tsx](src/components/features/assignments/submission-history.tsx)
- [components/features/instructor/assessment-manage-dialog.tsx](src/components/features/instructor/assessment-manage-dialog.tsx)
- [components/features/instructor/grading-queue-card.tsx](src/components/features/instructor/grading-queue-card.tsx)
- [components/features/instructor/grading/grading-panel.tsx](src/components/features/instructor/grading/grading-panel.tsx)
- [components/features/instructor/grading/grading-queue-list.tsx](src/components/features/instructor/grading/grading-queue-list.tsx)

## F9 — Project Milestones

- [components/features/assignments/my-estimate-card.tsx](src/components/features/assignments/my-estimate-card.tsx)
- [components/features/instructor/milestones-dialog.tsx](src/components/features/instructor/milestones-dialog.tsx)

## F10 — Task Effort Estimation

- [app/(app)/assignments/[id]/page.tsx](src/app/(app)/assignments/[id]/page.tsx)
- [app/(app)/assignments/[id]/submit/page.tsx](src/app/(app)/assignments/[id]/submit/page.tsx)
- [app/(app)/assignments/page.tsx](src/app/(app)/assignments/page.tsx)
- [components/features/assignments/my-estimate-card.tsx](src/components/features/assignments/my-estimate-card.tsx)
- [components/features/instructor/assessment-manage-dialog.tsx](src/components/features/instructor/assessment-manage-dialog.tsx)

## F11 — Personal Workload Dashboard

- [app/(app)/dashboard/page.tsx](src/app/(app)/dashboard/page.tsx)
- [app/(app)/workload/page.tsx](src/app/(app)/workload/page.tsx)
- [components/features/parent/academic-progress.tsx](src/components/features/parent/academic-progress.tsx)
- [components/features/parent/parent-kpis.tsx](src/components/features/parent/parent-kpis.tsx)
- [components/features/parent/student-identity-card.tsx](src/components/features/parent/student-identity-card.tsx)
- [components/features/parent/upcoming-deadlines.tsx](src/components/features/parent/upcoming-deadlines.tsx)
- [components/features/planner/kpi-overview.tsx](src/components/features/planner/kpi-overview.tsx)
- [components/features/student-dashboard/announcements-panel.tsx](src/components/features/student-dashboard/announcements-panel.tsx)
- [components/features/student-dashboard/course-progress-overview.tsx](src/components/features/student-dashboard/course-progress-overview.tsx)
- [components/features/student-dashboard/kpi-row.tsx](src/components/features/student-dashboard/kpi-row.tsx)
- [components/features/student-dashboard/learning-activity-panel.tsx](src/components/features/student-dashboard/learning-activity-panel.tsx)
- [components/features/student-dashboard/performance-panel.tsx](src/components/features/student-dashboard/performance-panel.tsx)
- [components/features/student-dashboard/recent-activity-panel.tsx](src/components/features/student-dashboard/recent-activity-panel.tsx)
- [components/features/student-dashboard/sparkline.tsx](src/components/features/student-dashboard/sparkline.tsx)
- [components/features/student-dashboard/study-goal-panel.tsx](src/components/features/student-dashboard/study-goal-panel.tsx)
- [components/features/student-dashboard/upcoming-deadlines.tsx](src/components/features/student-dashboard/upcoming-deadlines.tsx)
- [components/features/student-dashboard/use-mounted.ts](src/components/features/student-dashboard/use-mounted.ts)
- [components/features/student-dashboard/weekly-study-activity.tsx](src/components/features/student-dashboard/weekly-study-activity.tsx)
- [components/features/student-dashboard/welcome-bar.tsx](src/components/features/student-dashboard/welcome-bar.tsx)

## F12 — Weekly Workload Heatmap

- [components/features/coordinator/heatmap-tab.tsx](src/components/features/coordinator/heatmap-tab.tsx)
- [components/features/planner/workload-distribution.tsx](src/components/features/planner/workload-distribution.tsx)
- [components/features/planner/workload-heatmap.tsx](src/components/features/planner/workload-heatmap.tsx)

## F13 — Deadline Clash and Overload Detection

- [components/features/advisor/overload-alerts.tsx](src/components/features/advisor/overload-alerts.tsx)
- [components/features/coordinator/conflict-alerts.tsx](src/components/features/coordinator/conflict-alerts.tsx)
- [components/features/instructor/clash-warnings.tsx](src/components/features/instructor/clash-warnings.tsx)
- [components/features/planner/clash-alerts.tsx](src/components/features/planner/clash-alerts.tsx)

## F14 — Smart Study Planner

- [app/(app)/planner/page.tsx](src/app/(app)/planner/page.tsx)
- [components/features/planner/planner-utils.ts](src/components/features/planner/planner-utils.ts)
- [components/features/planner/section-title.tsx](src/components/features/planner/section-title.tsx)
- [components/features/planner/smart-planner.tsx](src/components/features/planner/smart-planner.tsx)
- [components/features/planner/study-block-card.tsx](src/components/features/planner/study-block-card.tsx)

## F15 — Cross-Course Workload Balancing

- [app/(app)/coordinator/page.tsx](src/app/(app)/coordinator/page.tsx)
- [components/features/coordinator/assessment-timeline.tsx](src/components/features/coordinator/assessment-timeline.tsx)
- [components/features/coordinator/coordination-alerts.tsx](src/components/features/coordinator/coordination-alerts.tsx)
- [components/features/coordinator/course-comparison-table.tsx](src/components/features/coordinator/course-comparison-table.tsx)
- [components/features/coordinator/course-workload-overview.tsx](src/components/features/coordinator/course-workload-overview.tsx)
- [components/features/coordinator/deadline-distribution.tsx](src/components/features/coordinator/deadline-distribution.tsx)
- [components/features/coordinator/instructor-workload-panel.tsx](src/components/features/coordinator/instructor-workload-panel.tsx)
- [components/features/coordinator/overview-tab.tsx](src/components/features/coordinator/overview-tab.tsx)
- [components/features/coordinator/swap-requests-tab.tsx](src/components/features/coordinator/swap-requests-tab.tsx)
- [components/features/instructor/workload-distribution.tsx](src/components/features/instructor/workload-distribution.tsx)

## F16 — Time Tracking per Task

- [components/features/advisor/advisee-time-dialog.tsx](src/components/features/advisor/advisee-time-dialog.tsx)
- [components/features/planner/pomodoro-timer.tsx](src/components/features/planner/pomodoro-timer.tsx)
- [components/features/planner/time-tracking.tsx](src/components/features/planner/time-tracking.tsx)

## F17 — Multi-Channel Reminders

- [app/(app)/notifications/page.tsx](src/app/(app)/notifications/page.tsx)
- [components/layout/notification-center.tsx](src/components/layout/notification-center.tsx)

## F18 — Escalation Alerts

- [components/features/advisor/repeated-missed-deadlines.tsx](src/components/features/advisor/repeated-missed-deadlines.tsx)
- [components/features/alerts/escalation-alerts.tsx](src/components/features/alerts/escalation-alerts.tsx)

## F19 — Group Project Task Board

- [app/(app)/projects/page.tsx](src/app/(app)/projects/page.tsx)
- [components/features/kanban/activity-feed.tsx](src/components/features/kanban/activity-feed.tsx)
- [components/features/kanban/add-task-dialog.tsx](src/components/features/kanban/add-task-dialog.tsx)
- [components/features/kanban/kanban-board.tsx](src/components/features/kanban/kanban-board.tsx)
- [components/features/kanban/kanban-meta.ts](src/components/features/kanban/kanban-meta.ts)
- [components/features/kanban/project-groups-panel.tsx](src/components/features/kanban/project-groups-panel.tsx)
- [components/features/kanban/task-card.tsx](src/components/features/kanban/task-card.tsx)
- [components/features/kanban/task-details-dialog.tsx](src/components/features/kanban/task-details-dialog.tsx)

## F20 — Announcements and Discussion Threads

- [app/(app)/announcements/page.tsx](src/app/(app)/announcements/page.tsx)
- [app/(app)/discussions/page.tsx](src/app/(app)/discussions/page.tsx)
- [app/(app)/messages/page.tsx](src/app/(app)/messages/page.tsx)
- [components/features/discussions/discussion-thread-dialog.tsx](src/components/features/discussions/discussion-thread-dialog.tsx)
- [components/features/discussions/new-discussion-dialog.tsx](src/components/features/discussions/new-discussion-dialog.tsx)
- [components/features/discussions/role-meta.ts](src/components/features/discussions/role-meta.ts)
- [components/features/instructor/announcement-dialog.tsx](src/components/features/instructor/announcement-dialog.tsx)
- [components/features/instructor/announcements-card.tsx](src/components/features/instructor/announcements-card.tsx)
- [components/features/messages/compose-dialog.tsx](src/components/features/messages/compose-dialog.tsx)
- [components/features/messages/conversation-list.tsx](src/components/features/messages/conversation-list.tsx)
- [components/features/messages/message-thread.tsx](src/components/features/messages/message-thread.tsx)
- [components/features/messages/message-types.ts](src/components/features/messages/message-types.ts)
- [components/features/parent/parent-announcements.tsx](src/components/features/parent/parent-announcements.tsx)

## F21 — Submission and Progress Analytics

- [app/(app)/analytics/page.tsx](src/app/(app)/analytics/page.tsx)
- [components/features/analytics/submission-analytics.tsx](src/components/features/analytics/submission-analytics.tsx)
- [components/features/instructor/submission-analytics.tsx](src/components/features/instructor/submission-analytics.tsx)

## F22 — At-Risk Student Early Warning

- [components/features/advisor/at-risk-table.tsx](src/components/features/advisor/at-risk-table.tsx)
- [components/features/advisor/risk-distribution-panel.tsx](src/components/features/advisor/risk-distribution-panel.tsx)
- [components/features/analytics/at-risk-analytics.tsx](src/components/features/analytics/at-risk-analytics.tsx)
- [components/features/analytics/risk-students-table.tsx](src/components/features/analytics/risk-students-table.tsx)
- [components/features/instructor/at-risk-card.tsx](src/components/features/instructor/at-risk-card.tsx)

## F23 — Report Export

- [app/(app)/reports/page.tsx](src/app/(app)/reports/page.tsx)
- [components/features/department-head/reports-panel.tsx](src/components/features/department-head/reports-panel.tsx)
- [components/features/reports/report-data.ts](src/components/features/reports/report-data.ts)
- [components/features/reports/report-form.tsx](src/components/features/reports/report-form.tsx)
- [components/features/reports/report-type-rail.tsx](src/components/features/reports/report-type-rail.tsx)
- [components/features/reports/server-exports.tsx](src/components/features/reports/server-exports.tsx)

## F24 — Calendar Synchronization

- [app/(app)/settings/calendar-callback/page.tsx](src/app/(app)/settings/calendar-callback/page.tsx)
- [components/features/settings/integrations-tab.tsx](src/components/features/settings/integrations-tab.tsx)

## F25 — Audit Logs and System Configuration

- [app/(app)/admin/page.tsx](src/app/(app)/admin/page.tsx)
- [app/(app)/audit-log/page.tsx](src/app/(app)/audit-log/page.tsx)
- [app/(app)/terms/page.tsx](src/app/(app)/terms/page.tsx)
- [components/features/admin/audit-feed.tsx](src/components/features/admin/audit-feed.tsx)
- [components/features/admin/audit-logs-table.tsx](src/components/features/admin/audit-logs-table.tsx)
- [components/features/admin/config-academic.tsx](src/components/features/admin/config-academic.tsx)
- [components/features/admin/config-settings.tsx](src/components/features/admin/config-settings.tsx)
- [components/features/admin/config-templates.tsx](src/components/features/admin/config-templates.tsx)
- [components/features/admin/config-thresholds.tsx](src/components/features/admin/config-thresholds.tsx)
- [components/features/admin/system-health.tsx](src/components/features/admin/system-health.tsx)
- [components/features/support/audit-viewer.tsx](src/components/features/support/audit-viewer.tsx)
- [hooks/use-semester.ts](src/hooks/use-semester.ts)
- [lib/config-helpers.ts](src/lib/config-helpers.ts)

## Extra features (outside F1–F25)

### F26 — Role Dashboards

- [app/(app)/admin/page.tsx](src/app/(app)/admin/page.tsx)
- [app/(app)/advisor/page.tsx](src/app/(app)/advisor/page.tsx)
- [app/(app)/department-head/page.tsx](src/app/(app)/department-head/page.tsx)
- [app/(app)/instructor/grading/page.tsx](src/app/(app)/instructor/grading/page.tsx)
- [app/(app)/instructor/page.tsx](src/app/(app)/instructor/page.tsx)
- [app/(app)/parent/page.tsx](src/app/(app)/parent/page.tsx)
- [app/(app)/registrar/page.tsx](src/app/(app)/registrar/page.tsx)
- [app/(app)/super-admin/page.tsx](src/app/(app)/super-admin/page.tsx)
- [app/(app)/teaching-assistant/page.tsx](src/app/(app)/teaching-assistant/page.tsx)
- [components/features/admin/admin-kpis.tsx](src/components/features/admin/admin-kpis.tsx)
- [components/features/admin/admin-shared.ts](src/components/features/admin/admin-shared.ts)
- [components/features/admin/overview-charts.tsx](src/components/features/admin/overview-charts.tsx)
- [components/features/advisor/advisor-kpis.tsx](src/components/features/advisor/advisor-kpis.tsx)
- [components/features/coordinator/coordinator-kpis.tsx](src/components/features/coordinator/coordinator-kpis.tsx)
- [components/features/department-head/course-performance-panel.tsx](src/components/features/department-head/course-performance-panel.tsx)
- [components/features/department-head/deadline-heatmap-panel.tsx](src/components/features/department-head/deadline-heatmap-panel.tsx)
- [components/features/department-head/dh-kpis.tsx](src/components/features/department-head/dh-kpis.tsx)
- [components/features/department-head/dh-utils.ts](src/components/features/department-head/dh-utils.ts)
- [components/features/department-head/grade-distribution-panel.tsx](src/components/features/department-head/grade-distribution-panel.tsx)
- [components/features/department-head/high-risk-register.tsx](src/components/features/department-head/high-risk-register.tsx)
- [components/features/department-head/instructor-load-panel.tsx](src/components/features/department-head/instructor-load-panel.tsx)
- [components/features/department-head/reports-panel.tsx](src/components/features/department-head/reports-panel.tsx)
- [components/features/department-head/workload-distribution-panel.tsx](src/components/features/department-head/workload-distribution-panel.tsx)
- [components/features/department-head/workload-trends-panel.tsx](src/components/features/department-head/workload-trends-panel.tsx)
- [components/features/instructor/instructor-activity.tsx](src/components/features/instructor/instructor-activity.tsx)
- [components/features/instructor/instructor-kpis.tsx](src/components/features/instructor/instructor-kpis.tsx)
- [components/features/instructor/instructor-shared.tsx](src/components/features/instructor/instructor-shared.tsx)
- [components/features/parent/academic-progress.tsx](src/components/features/parent/academic-progress.tsx)
- [components/features/parent/notification-preferences.tsx](src/components/features/parent/notification-preferences.tsx)
- [components/features/parent/parent-announcements.tsx](src/components/features/parent/parent-announcements.tsx)
- [components/features/parent/parent-kpis.tsx](src/components/features/parent/parent-kpis.tsx)
- [components/features/parent/parent-shared.tsx](src/components/features/parent/parent-shared.tsx)
- [components/features/parent/student-identity-card.tsx](src/components/features/parent/student-identity-card.tsx)
- [components/features/parent/upcoming-deadlines.tsx](src/components/features/parent/upcoming-deadlines.tsx)
- [components/features/registrar/clash-interface.tsx](src/components/features/registrar/clash-interface.tsx)
- [components/features/registrar/create-exam-form.tsx](src/components/features/registrar/create-exam-form.tsx)
- [components/features/registrar/exam-timetable.tsx](src/components/features/registrar/exam-timetable.tsx)
- [components/features/registrar/invigilators-table.tsx](src/components/features/registrar/invigilators-table.tsx)
- [components/features/registrar/registrar-kpis.tsx](src/components/features/registrar/registrar-kpis.tsx)
- [components/features/registrar/registrar-shared.tsx](src/components/features/registrar/registrar-shared.tsx)
- [components/features/registrar/room-utilization.tsx](src/components/features/registrar/room-utilization.tsx)
- [components/features/registrar/schedule-grid.tsx](src/components/features/registrar/schedule-grid.tsx)
- [components/features/support/support-kpis.tsx](src/components/features/support/support-kpis.tsx)
- [components/features/ta/ta-activity.tsx](src/components/features/ta/ta-activity.tsx)
- [components/features/ta/ta-course-card.tsx](src/components/features/ta/ta-course-card.tsx)
- [components/features/ta/ta-grading-compact.tsx](src/components/features/ta/ta-grading-compact.tsx)
- [components/features/ta/ta-kpis.tsx](src/components/features/ta/ta-kpis.tsx)
- [components/features/ta/ta-late-table.tsx](src/components/features/ta/ta-late-table.tsx)
- [components/features/ta/ta-milestones.tsx](src/components/features/ta/ta-milestones.tsx)
- [components/features/ta/ta-moderation-panel.tsx](src/components/features/ta/ta-moderation-panel.tsx)
- [components/features/ta/ta-student-questions.tsx](src/components/features/ta/ta-student-questions.tsx)

### F27 — Exam Timetable

- [app/(app)/examinations/page.tsx](src/app/(app)/examinations/page.tsx)
- [components/features/registrar/clash-interface.tsx](src/components/features/registrar/clash-interface.tsx)
- [components/features/registrar/create-exam-form.tsx](src/components/features/registrar/create-exam-form.tsx)
- [components/features/registrar/exam-timetable.tsx](src/components/features/registrar/exam-timetable.tsx)
- [components/features/registrar/invigilators-table.tsx](src/components/features/registrar/invigilators-table.tsx)
- [components/features/registrar/registrar-kpis.tsx](src/components/features/registrar/registrar-kpis.tsx)
- [components/features/registrar/registrar-shared.tsx](src/components/features/registrar/registrar-shared.tsx)
- [components/features/registrar/room-utilization.tsx](src/components/features/registrar/room-utilization.tsx)
- [components/features/registrar/schedule-grid.tsx](src/components/features/registrar/schedule-grid.tsx)

### F28 — Support Tickets

- [app/(app)/support/page.tsx](src/app/(app)/support/page.tsx)
- [components/features/support/extension-disputes.tsx](src/components/features/support/extension-disputes.tsx)
- [components/features/support/support-shared.ts](src/components/features/support/support-shared.ts)
- [components/features/support/ticket-detail.tsx](src/components/features/support/ticket-detail.tsx)
- [components/features/support/tickets-workspace.tsx](src/components/features/support/tickets-workspace.tsx)
- [components/features/support/user-lookup.tsx](src/components/features/support/user-lookup.tsx)

### F29 — Advising and Interventions

- [app/(app)/advisees/page.tsx](src/app/(app)/advisees/page.tsx)
- [components/features/advisor/advisor-utils.ts](src/components/features/advisor/advisor-utils.ts)
- [components/features/advisor/interventions-timeline.tsx](src/components/features/advisor/interventions-timeline.tsx)
- [components/features/advisor/student-detail-dialog.tsx](src/components/features/advisor/student-detail-dialog.tsx)

### F30 — Global Search

- [components/layout/global-search.tsx](src/components/layout/global-search.tsx)

### F31 — Self Sign-up

- [app/(app)/registration-keys/page.tsx](src/app/(app)/registration-keys/page.tsx)
- [app/(app)/users/page.tsx](src/app/(app)/users/page.tsx)
- [app/register/page.tsx](src/app/register/page.tsx)
- [components/features/settings/family-access-tab.tsx](src/components/features/settings/family-access-tab.tsx)
- [lib/sso-signup.ts](src/lib/sso-signup.ts)

### ML — Machine-Learning Models ML01–ML09

- [app/(app)/ml-models/page.tsx](src/app/(app)/ml-models/page.tsx)
- [components/features/ml/model-chat.tsx](src/components/features/ml/model-chat.tsx)
- [components/features/ml/role-predictions.tsx](src/components/features/ml/role-predictions.tsx)

## Landing page (not a feature)

Section order: navbar → hero → ticker → metrics → features → workload → how-it-works → testimonials → pricing → FAQ → CTA → footer → back-to-top.

- [app/page.tsx](src/app/page.tsx)
- [components/landing/back-to-top.tsx](src/components/landing/back-to-top.tsx)
- [components/landing/brand.tsx](src/components/landing/brand.tsx)
- [components/landing/cta.tsx](src/components/landing/cta.tsx)
- [components/landing/faq.tsx](src/components/landing/faq.tsx)
- [components/landing/features.tsx](src/components/landing/features.tsx)
- [components/landing/footer.tsx](src/components/landing/footer.tsx)
- [components/landing/hero.tsx](src/components/landing/hero.tsx)
- [components/landing/how-it-works.tsx](src/components/landing/how-it-works.tsx)
- [components/landing/landing-effects.tsx](src/components/landing/landing-effects.tsx)
- [components/landing/landing-page.tsx](src/components/landing/landing-page.tsx)
- [components/landing/meter-fill.tsx](src/components/landing/meter-fill.tsx)
- [components/landing/metrics.tsx](src/components/landing/metrics.tsx)
- [components/landing/nav-links.ts](src/components/landing/nav-links.ts)
- [components/landing/navbar.tsx](src/components/landing/navbar.tsx)
- [components/landing/pricing.tsx](src/components/landing/pricing.tsx)
- [components/landing/section-head.tsx](src/components/landing/section-head.tsx)
- [components/landing/testimonials.tsx](src/components/landing/testimonials.tsx)
- [components/landing/theme-toggle.tsx](src/components/landing/theme-toggle.tsx)
- [components/landing/ticker.tsx](src/components/landing/ticker.tsx)
- [components/landing/workload.tsx](src/components/landing/workload.tsx)

## Shared (used by several features)

- [app/(app)/layout.tsx](src/app/(app)/layout.tsx)
- [app/layout.tsx](src/app/layout.tsx)
- [app/not-found.tsx](src/app/not-found.tsx)
- [components/charts/calendar-heatmap.tsx](src/components/charts/calendar-heatmap.tsx)
- [components/charts/chart-card.tsx](src/components/charts/chart-card.tsx)
- [components/charts/charts.tsx](src/components/charts/charts.tsx)
- [components/charts/heat-grid.tsx](src/components/charts/heat-grid.tsx)
- [components/charts/heat-scale.ts](src/components/charts/heat-scale.ts)
- [components/charts/heat-view-toggle.tsx](src/components/charts/heat-view-toggle.tsx)
- [components/charts/period-nav.tsx](src/components/charts/period-nav.tsx)
- [components/common/badges.tsx](src/components/common/badges.tsx)
- [components/common/page-header.tsx](src/components/common/page-header.tsx)
- [components/common/pagination-bar.tsx](src/components/common/pagination-bar.tsx)
- [components/common/progress-ring.tsx](src/components/common/progress-ring.tsx)
- [components/common/search-input.tsx](src/components/common/search-input.tsx)
- [components/common/stat-card.tsx](src/components/common/stat-card.tsx)
- [components/common/states.tsx](src/components/common/states.tsx)
- [components/common/status-page.tsx](src/components/common/status-page.tsx)
- [components/layout/app-shell.tsx](src/components/layout/app-shell.tsx)
- [components/layout/breadcrumbs.tsx](src/components/layout/breadcrumbs.tsx)
- [components/layout/nav-icon.tsx](src/components/layout/nav-icon.tsx)
- [components/layout/page-transition.tsx](src/components/layout/page-transition.tsx)
- [components/layout/sidebar.tsx](src/components/layout/sidebar.tsx)
- [components/layout/top-nav.tsx](src/components/layout/top-nav.tsx)
- [components/providers.tsx](src/components/providers.tsx)
- [components/tables/data-table.tsx](src/components/tables/data-table.tsx)
- [hooks/use-mobile.ts](src/hooks/use-mobile.ts)
- [hooks/use-toast.ts](src/hooks/use-toast.ts)
- [lib/api-remote.ts](src/lib/api-remote.ts)
- [lib/api.ts](src/lib/api.ts)
- [lib/constants.ts](src/lib/constants.ts)
- [lib/csv.ts](src/lib/csv.ts)
- [lib/pagination.ts](src/lib/pagination.ts)
- [lib/search.ts](src/lib/search.ts)
- [lib/theme.ts](src/lib/theme.ts)
- [lib/time.ts](src/lib/time.ts)
- [lib/utils.ts](src/lib/utils.ts)
- [types/index.ts](src/types/index.ts)
