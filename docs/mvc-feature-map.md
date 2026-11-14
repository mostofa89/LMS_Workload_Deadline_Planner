# MVC feature map (F1–F25)

Each requirement from the team's feature table (F1–F23) and the project brief (F24–F25), mapped to the code that implements it. Links open the exact
definition. Generated from the code on 2026-11-07 and updated the same day after the missing screens were built.

**How the layers map here.** The backend uses one folder per layer (see [mvc-architecture.md](mvc-architecture.md)):

| MVC layer | Where it lives |
|---|---|
| **Model** | SQLAlchemy entities in [backend/app/models/models.py](../backend/app/models/models.py) |
| **Controller** | Business rules in [backend/app/controllers/controllers.py](../backend/app/controllers/controllers.py), pure engines in [services.py](../backend/app/controllers/services.py), scheduled jobs in [tasks.py](../backend/app/controllers/tasks.py), authorization in [permissions.py](../backend/app/controllers/permissions.py) |
| **View (API)** | FastAPI routes in [backend/app/views/views.py](../backend/app/views/views.py) with request/response schemas in [schemas.py](../backend/app/views/schemas.py) |
| **View (screen)** | Next.js pages in `frontend/src/app` and components in `frontend/src/components/features` |

Some names in the feature table differ from the code: *TaskEstimate* → `WorkloadEstimate` / `EffortLog`; *Deadline* → `Assessment` + per-student `DueDateOverride`;
*TimeLog* → `TimeEntry`; *Alert* → `EscalationAlert`; *Group/ProjectTask* → `Board` / `Card`; *Report* → `ReportExport`; *Authorization Middleware/Guards* → `permissions.require()`.

**Status** means the actor can complete the workflow from the screens, not only through the API.

## Summary

| Req. ID | Feature | Status |
|---|---|---|
| F1 / FR-01 | User Authentication | Complete for password, 2FA, email-code verification and sign-out; SSO **Simulated** (no institutional provider configured) |
| F2 / FR-02 | Role-Based Access Control | Complete |
| F3 / FR-03 | Profile and Notification Preferences | Complete |
| F4 / FR-04 | Course and Section Management | Complete |
| F5 / FR-05 | Assessment and Deadline Creation | Complete |
| F6 / FR-06 | Unified Deadline Calendar | Complete |
| F7 / FR-07 | Deadline Extension Workflow | Complete |
| F8 / FR-08 | Late Submission Policies | Complete |
| F9 / FR-09 | Project Milestones | Complete |
| F10 / FR-10 | Task Effort Estimation | Complete |
| F11 / FR-11 | Personal Workload Dashboard | Complete |
| F12 / FR-12 | Weekly Workload Heatmap | Complete |
| F13 / FR-13 | Deadline Clash and Overload Detection | Complete |
| F14 / FR-14 | Smart Study Planner | Complete |
| F15 / FR-15 | Cross-Course Workload Balancing | Complete |
| F16 / FR-16 | Time Tracking per Task | Complete |
| F17 / FR-17 | Multi-Channel Reminders | Complete (email/SMS simulated until configured) |
| F18 / FR-18 | Escalation Alerts | Complete |
| F19 / FR-19 | Group Project Task Board | Complete |
| F20 / FR-20 | Announcements and Discussion Threads | Complete |
| F21 / FR-21 | Submission and Progress Analytics | Complete |
| F22 / FR-22 | At-Risk Student Early Warning | Complete |
| F23 / FR-23 | Report Export | Complete (scheduled email delivery simulated until SMTP) |
| F24 / FR-24 | Calendar Synchronization | Complete for ICS export; Google/Microsoft sync **Simulated** (no OAuth client configured) |
| F25 / FR-25 | Audit Logs and System Configuration | Complete |

## F1 / FR-01 — User Authentication

**Status:** Complete for password, 2FA, email-code verification and sign-out; SSO **Simulated** (no institutional provider configured)

| Layer | Components |
|---|---|
| Model | [`User`](../backend/app/models/models.py#L228), [`AuthSession`](../backend/app/models/models.py#L87), [`RefreshToken`](../backend/app/models/models.py#L105), [`MfaFactor`](../backend/app/models/models.py#L116), [`SsoIdentity`](../backend/app/models/models.py#L185), [`EmailVerificationToken`](../backend/app/models/models.py#L157) |
| Controller | [`login()`](../backend/app/controllers/controllers.py#L744), [`refresh()`](../backend/app/controllers/controllers.py#L639), [`revoke_session()`](../backend/app/controllers/controllers.py#L621), [`verify_mfa()`](../backend/app/controllers/controllers.py#L847), [`confirm_email_verification_code()`](../backend/app/controllers/controllers.py#L1233), [`hash_password()`](../backend/app/security.py#L47) |
| View (API) | [`/login`](../backend/app/views/views.py#L279), [`/logout`](../backend/app/views/views.py#L381), [`/mfa/verify`](../backend/app/views/views.py#L313), [`/sso/{provider}/callback`](../backend/app/views/views.py#L608) |
| View (screen) | [SSO options on sign-in](../frontend/src/components/features/auth/sso-options.tsx) |

**Note:** Google/Microsoft/SAML are listed as "Not configured"; the simulated provider is labelled and offered only in demo mode.

## F2 / FR-02 — Role-Based Access Control

**Status:** Complete

| Layer | Components |
|---|---|
| Model | [`Role`](../backend/app/models/models.py#L262), [`RoleCapability`](../backend/app/models/models.py#L293), [`UserRole`](../backend/app/models/models.py#L300), [`PermissionOverride`](../backend/app/models/models.py#L278) |
| Controller | [`load_principal()`](../backend/app/controllers/permissions.py#L516), [`require()`](../backend/app/controllers/permissions.py#L635), [`can_on_section()`](../backend/app/controllers/permissions.py#L544), [`ensure_no_escalation()`](../backend/app/controllers/helpers/access.py#L98) |
| View (API) | All routes use `Depends(require(...))` |
| View (screen) | [Roles & permissions](../frontend/src/app/(app)/roles-permissions/page.tsx), [useCapabilities](../frontend/src/hooks/use-capabilities.ts) |

## F3 / FR-03 — Profile and Notification Preferences

**Status:** Complete

| Layer | Components |
|---|---|
| Model | [`User`](../backend/app/models/models.py#L228), [`UserPreferences`](../backend/app/models/models.py#L353) |
| Controller | [`preferences()`](../backend/app/controllers/controllers.py#L2218) |
| View (API) | [`/me`](../backend/app/views/views.py#L828), [`/me/preferences`](../backend/app/views/views.py#L858) |
| View (screen) | [profile-tab.tsx](../frontend/src/components/features/settings/profile-tab.tsx), [notifications-tab.tsx](../frontend/src/components/features/settings/notifications-tab.tsx) |

## F4 / FR-04 — Course and Section Management

**Status:** Complete

| Layer | Components |
|---|---|
| Model | [`Course`](../backend/app/models/models.py#L455), [`Section`](../backend/app/models/models.py#L477), [`Enrollment`](../backend/app/models/models.py#L492), [`InstructorAssignment`](../backend/app/models/models.py#L507), [`TAAssignment`](../backend/app/models/models.py#L521), [`Term`](../backend/app/models/models.py#L428) |
| Controller | [`enroll()`](../backend/app/controllers/controllers.py#L2248), [`drop()`](../backend/app/controllers/controllers.py#L2279), [`import_csv()`](../backend/app/controllers/controllers.py#L2304), [`set_staff()`](../backend/app/controllers/controllers.py#L2382), [`remove_staff()`](../backend/app/controllers/controllers.py#L2433), [`user_in_institution_by_email()`](../backend/app/controllers/helpers/queries.py#L266) |
| View (API) | [`GET /courses`](../backend/app/views/views.py#L1033), [`/courses`](../backend/app/views/views.py#L1033), [`/sections/{section_id}/staff`](../backend/app/views/views.py#L1114), [`/sections/{section_id}/enrollments`](../backend/app/views/views.py#L1170), [`/sections/{section_id}/roster`](../backend/app/views/views.py#L1101) |
| View (screen) | [Course management](../frontend/src/app/(app)/course-management/page.tsx), [Terms & holidays](../frontend/src/app/(app)/terms/page.tsx) |

## F5 / FR-05 — Assessment and Deadline Creation

**Status:** Complete

| Layer | Components |
|---|---|
| Model | [`Assessment`](../backend/app/models/models.py#L597), [`LatePolicy`](../backend/app/models/models.py#L568) |
| Controller | [`assessments_create()`](../backend/app/controllers/controllers.py#L2985), [`assessments_update()`](../backend/app/controllers/controllers.py#L3013), [`assessments_publish()`](../backend/app/controllers/controllers.py#L3104), [`publish_scheduled()`](../backend/app/controllers/controllers.py#L3159), [`cancel()`](../backend/app/controllers/controllers.py#L3173) |
| View (API) | [`/assessments`](../backend/app/views/views.py#L1320), [`/assessments/{assessment_id}/publish`](../backend/app/views/views.py#L1410) |
| View (screen) | [Manage assessment (edit, publish/schedule, cancel)](../frontend/src/components/features/instructor/assessment-manage-dialog.tsx), [Create assessment](../frontend/src/components/features/instructor/create-assessment-dialog.tsx) |

## F6 / FR-06 — Unified Deadline Calendar

**Status:** Complete

| Layer | Components |
|---|---|
| Model | [`Assessment`](../backend/app/models/models.py#L597), [`DueDateOverride`](../backend/app/models/models.py#L651), [`Milestone`](../backend/app/models/models.py#L638), [`ExamSession`](../backend/app/models/models.py#L1444) |
| Controller | [`student_items()`](../backend/app/controllers/controllers.py#L4892), [`effective_due()`](../backend/app/controllers/controllers.py#L3405), [`ui_calendar()`](../backend/app/controllers/controllers.py#L3452) |
| View (API) | [`/calendar`](../backend/app/views/views.py#L1468), [`/calendar/export.ics`](../backend/app/views/views.py#L3176) |
| View (screen) | [Calendar (with Export .ics)](../frontend/src/app/(app)/calendar/page.tsx) |

## F7 / FR-07 — Deadline Extension Workflow

**Status:** Complete

| Layer | Components |
|---|---|
| Model | [`ExtensionRequest`](../backend/app/models/models.py#L684), [`ExtensionEvent`](../backend/app/models/models.py#L710), [`DueDateOverride`](../backend/app/models/models.py#L651) |
| Controller | [`request()`](../backend/app/controllers/controllers.py#L3800), [`decide()`](../backend/app/controllers/controllers.py#L3905), [`respond_counter()`](../backend/app/controllers/controllers.py#L3962), [`withdraw()`](../backend/app/controllers/controllers.py#L3991), [`dispute()`](../backend/app/controllers/controllers.py#L4015) |
| View (API) | [`POST /extensions`](../backend/app/views/views.py#L1498), [`/{rid}/decision`](../backend/app/views/views.py#L1556), [`/{rid}/withdraw`](../backend/app/views/views.py#L1579) |
| View (screen) | [Extensions](../frontend/src/app/(app)/extensions/page.tsx), [new-extension-dialog.tsx](../frontend/src/components/features/extensions/new-extension-dialog.tsx), [review-dialog.tsx](../frontend/src/components/features/extensions/review-dialog.tsx) |

## F8 / FR-08 — Late Submission Policies

**Status:** Complete

| Layer | Components |
|---|---|
| Model | [`LatePolicy`](../backend/app/models/models.py#L568), [`Submission`](../backend/app/models/models.py#L729), [`Grade`](../backend/app/models/models.py#L768) |
| Controller | [`evaluate_late()`](../backend/app/controllers/controllers.py#L4336), [`policy_for()`](../backend/app/controllers/controllers.py#L4363), [`submit()`](../backend/app/controllers/controllers.py#L4402), [`waive()`](../backend/app/controllers/controllers.py#L4497) |
| View (API) | [`/submissions/{submission_id}/waive`](../backend/app/views/views.py#L1723) |
| View (screen) | [Late policy tab](../frontend/src/components/features/instructor/assessment-manage-dialog.tsx), [Waive late penalty (grading)](../frontend/src/components/features/instructor/grading/grading-panel.tsx) |

## F9 / FR-09 — Project Milestones

**Status:** Complete

| Layer | Components |
|---|---|
| Model | [`Milestone`](../backend/app/models/models.py#L638), [`MilestoneDependency`](../backend/app/models/models.py#L791) |
| Controller | [`upsert_milestone()`](../backend/app/controllers/controllers.py#L4719), [`milestone_timeline()`](../backend/app/controllers/controllers.py#L4746), [`_would_cycle()`](../backend/app/controllers/controllers.py#L4700) |
| View (API) | [`/milestones/{milestone_id}`](../backend/app/views/views.py#L1842) |
| View (screen) | [Milestones dialog (staff)](../frontend/src/components/features/instructor/milestones-dialog.tsx), [Project milestones (student view)](../frontend/src/components/features/assignments/my-estimate-card.tsx) |

## F10 / FR-10 — Task Effort Estimation

**Status:** Complete

| Layer | Components |
|---|---|
| Model | [`StudentEstimate`](../backend/app/models/models.py#L846), [`WorkloadEstimate`](../backend/app/models/models.py#L827), [`EffortLog`](../backend/app/models/models.py#L865) |
| Controller | [`my_estimate()`](../backend/app/controllers/controllers.py#L4802), [`set_my_estimate()`](../backend/app/controllers/controllers.py#L4819), [`estimate_summary()`](../backend/app/controllers/controllers.py#L4838), [`report_effort()`](../backend/app/controllers/controllers.py#L4786) |
| View (API) | [`/assessments/{assessment_id}/my-estimate`](../backend/app/views/views.py#L1878), [`/assessments/{assessment_id}/estimates/summary`](../backend/app/views/views.py#L1899), [`/submissions/{submission_id}/effort`](../backend/app/views/views.py#L1865) |
| View (screen) | [Your time estimate (assignment page)](../frontend/src/components/features/assignments/my-estimate-card.tsx), [Student estimates tab (staff, aggregate)](../frontend/src/components/features/instructor/assessment-manage-dialog.tsx) |

## F11 / FR-11 — Personal Workload Dashboard

**Status:** Complete

| Layer | Components |
|---|---|
| Model | [`Assessment`](../backend/app/models/models.py#L597), [`Submission`](../backend/app/models/models.py#L729), [`TimeEntry`](../backend/app/models/models.py#L902) |
| Controller | [`dashboard()`](../backend/app/controllers/controllers.py#L5091), [`week_summary()`](../backend/app/controllers/controllers.py#L5033) |
| View (API) | [`/workload/dashboard`](../backend/app/views/views.py#L1922), [`/workload/week`](../backend/app/views/views.py#L1929) |
| View (screen) | [Dashboard](../frontend/src/app/(app)/dashboard/page.tsx), [Workload](../frontend/src/app/(app)/workload/page.tsx) |

## F12 / FR-12 — Weekly Workload Heatmap

**Status:** Complete

| Layer | Components |
|---|---|
| Model | [`Assessment`](../backend/app/models/models.py#L597), [`WorkloadEstimate`](../backend/app/models/models.py#L827) |
| Controller | [`heatmap()`](../backend/app/controllers/controllers.py#L5427), [`cohort_heatmap()`](../backend/app/controllers/controllers.py#L5448), [`distribute()`](../backend/app/controllers/services.py#L754), [`level_for()`](../backend/app/controllers/services.py#L731) |
| View (API) | [`/workload/heatmap`](../backend/app/views/views.py#L1978), [`/workload/sections/{section_id}/heatmap`](../backend/app/views/views.py#L1225) |
| View (screen) | [workload-heatmap.tsx](../frontend/src/components/features/planner/workload-heatmap.tsx), [heatmap-tab.tsx](../frontend/src/components/features/coordinator/heatmap-tab.tsx) |

## F13 / FR-13 — Deadline Clash and Overload Detection

**Status:** Complete

| Layer | Components |
|---|---|
| Model | [`ClashRecord`](../backend/app/models/models.py#L945), [`Assessment`](../backend/app/models/models.py#L597) |
| Controller | [`clashes()`](../backend/app/controllers/helpers/formatting.py#L164), [`overload_preview()`](../backend/app/controllers/controllers.py#L5736), [`prepublish_warnings()`](../backend/app/controllers/controllers.py#L3195), [`suggest_dates()`](../backend/app/controllers/controllers.py#L5775), [`term_pass()`](../backend/app/controllers/controllers.py#L5824) |
| View (API) | Nightly job `lms.nightly_clash_pass` in [tasks.py](../backend/app/controllers/tasks.py) |
| View (screen) | [clash-alerts.tsx](../frontend/src/components/features/planner/clash-alerts.tsx), [conflict-alerts.tsx](../frontend/src/components/features/coordinator/conflict-alerts.tsx) |

## F14 / FR-14 — Smart Study Planner

**Status:** Complete

| Layer | Components |
|---|---|
| Model | [`StudyPlan`](../backend/app/models/models.py#L970), [`StudyBlock`](../backend/app/models/models.py#L987) |
| Controller | [`plan()`](../backend/app/controllers/services.py#L857), [`regenerate()`](../backend/app/controllers/controllers.py#L6026), [`accept_block()`](../backend/app/controllers/controllers.py#L6102), [`move_block()`](../backend/app/controllers/controllers.py#L6109), [`delete_block()`](../backend/app/controllers/controllers.py#L6125) |
| View (API) | [`/study-plan/regenerate`](../backend/app/views/views.py#L2080), [`/study-blocks/{block_id}/accept`](../backend/app/views/views.py#L2089) |
| View (screen) | [Planner (generate, accept, move, delete, unscheduled work)](../frontend/src/components/features/planner/smart-planner.tsx) |

## F15 / FR-15 — Cross-Course Workload Balancing

**Status:** Complete

| Layer | Components |
|---|---|
| Model | [`Course`](../backend/app/models/models.py#L455), [`Assessment`](../backend/app/models/models.py#L597), [`DeadlineChangeRequest`](../backend/app/models/models.py#L812) |
| Controller | [`department_workload()`](../backend/app/controllers/controllers.py#L6258), [`request_swap()`](../backend/app/controllers/controllers.py#L6205), [`decide_swap()`](../backend/app/controllers/controllers.py#L6230) |
| View (API) | [`/deadline-swaps`](../backend/app/views/views.py#L2176), [`/deadline-swaps/{rid}/decision`](../backend/app/views/views.py#L2182) |
| View (screen) | [Coordinator](../frontend/src/app/(app)/coordinator/page.tsx), [swap-requests-tab.tsx](../frontend/src/components/features/coordinator/swap-requests-tab.tsx) |

## F16 / FR-16 — Time Tracking per Task

**Status:** Complete

| Layer | Components |
|---|---|
| Model | [`TimeEntry`](../backend/app/models/models.py#L902) |
| Controller | [`start_timer()`](../backend/app/controllers/controllers.py#L6458), [`stop_timer()`](../backend/app/controllers/controllers.py#L6501), [`manual_entry()`](../backend/app/controllers/controllers.py#L6513), [`weekly_time_summary()`](../backend/app/controllers/controllers.py#L6539) |
| View (API) | [`/time-entries/timer`](../backend/app/views/views.py#L2235), [`/time-entries`](../backend/app/views/views.py#L2271) |
| View (screen) | [pomodoro-timer.tsx](../frontend/src/components/features/planner/pomodoro-timer.tsx), [time-tracking.tsx](../frontend/src/components/features/planner/time-tracking.tsx) |

## F17 / FR-17 — Multi-Channel Reminders

**Status:** Complete (email/SMS simulated until configured)

| Layer | Components |
|---|---|
| Model | [`Notification`](../backend/app/models/models.py#L337), [`NotificationDelivery`](../backend/app/models/models.py#L1009), [`UserPreferences`](../backend/app/models/models.py#L353) |
| Controller | [`notify()`](../backend/app/controllers/controllers.py#L6758), [`deliver()`](../backend/app/controllers/controllers.py#L6889), [`send_reminders()`](../backend/app/controllers/controllers.py#L6955), [`quiet_hours_end()`](../backend/app/controllers/controllers.py#L6732) |
| View (API) | [`/notifications`](../backend/app/views/views.py#L2329) |
| View (screen) | [Notifications](../frontend/src/app/(app)/notifications/page.tsx), [notification-center.tsx](../frontend/src/components/layout/notification-center.tsx) |

**Gap:** Real email needs SMTP settings; SMS has only the simulated provider.

## F18 / FR-18 — Escalation Alerts

**Status:** Complete

| Layer | Components |
|---|---|
| Model | [`EscalationAlert`](../backend/app/models/models.py#L1040) |
| Controller | [`run_escalations()`](../backend/app/controllers/controllers.py#L7278) |
| View (API) | [`/alerts`](../backend/app/views/views.py#L2507), [`/alerts/{aid}/acknowledge`](../backend/app/views/views.py#L2517) |
| View (screen) | [Escalation alerts (Notifications page)](../frontend/src/components/features/alerts/escalation-alerts.tsx) |

## F19 / FR-19 — Group Project Task Board

**Status:** Complete

| Layer | Components |
|---|---|
| Model | [`Board`](../backend/app/models/models.py#L1065), [`BoardColumn`](../backend/app/models/models.py#L1086), [`Card`](../backend/app/models/models.py#L1094), [`CardActivity`](../backend/app/models/models.py#L1120), [`BoardMember`](../backend/app/models/models.py#L1078) |
| Controller | [`create_card()`](../backend/app/controllers/controllers.py#L7507), [`update_card()`](../backend/app/controllers/controllers.py#L7530), [`move_card()`](../backend/app/controllers/controllers.py#L7546) |
| View (API) | [`/boards`](../backend/app/views/views.py#L2530), [`/boards/{board_id}`](../backend/app/views/views.py#L2547) |
| View (screen) | [Projects](../frontend/src/app/(app)/projects/page.tsx), [kanban-board.tsx](../frontend/src/components/features/kanban/kanban-board.tsx), [activity-feed.tsx](../frontend/src/components/features/kanban/activity-feed.tsx) |

## F20 / FR-20 — Announcements and Discussion Threads

**Status:** Complete

| Layer | Components |
|---|---|
| Model | [`Announcement`](../backend/app/models/models.py#L1135), [`DiscussionThread`](../backend/app/models/models.py#L1149), [`DiscussionPost`](../backend/app/models/models.py#L1163) |
| Controller | [`create_announcement()`](../backend/app/controllers/controllers.py#L8168), [`visible_announcements()`](../backend/app/controllers/controllers.py#L8197), [`add_post()`](../backend/app/controllers/controllers.py#L8237), [`accept_answer()`](../backend/app/controllers/controllers.py#L8276), [`hide_post()`](../backend/app/controllers/controllers.py#L8290) |
| View (API) | [`/announcements`](../backend/app/views/views.py#L2722), [`/threads/{tid}/posts`](../backend/app/views/views.py#L2828) |
| View (screen) | [Announcements](../frontend/src/app/(app)/announcements/page.tsx), [Discussions](../frontend/src/app/(app)/discussions/page.tsx) |

## F21 / FR-21 — Submission and Progress Analytics

**Status:** Complete

| Layer | Components |
|---|---|
| Model | [`Submission`](../backend/app/models/models.py#L729), [`Grade`](../backend/app/models/models.py#L768) |
| Controller | [`due_items()`](../backend/app/controllers/controllers.py#L8868), [`summarize()`](../backend/app/controllers/controllers.py#L8941), [`analytics_overview()`](../backend/app/controllers/controllers.py#L9038) |
| View (API) | [`/analytics/overview`](../backend/app/views/views.py#L2974) |
| View (screen) | [Analytics](../frontend/src/app/(app)/analytics/page.tsx), [submission-analytics.tsx](../frontend/src/components/features/analytics/submission-analytics.tsx) |

## F22 / FR-22 — At-Risk Student Early Warning

**Status:** Complete

| Layer | Components |
|---|---|
| Model | [`StudentRiskScore`](../backend/app/models/models.py#L1275), [`MLPrediction`](../backend/app/models/models.py#L1258), [`AdvisorIntervention`](../backend/app/models/models.py#L1242) |
| Controller | [`student_risk()`](../backend/app/controllers/controllers.py#L9213), [`risk_list()`](../backend/app/controllers/controllers.py#L9279), [`ui_risk_distribution()`](../backend/app/controllers/controllers.py#L9402) |
| View (API) | [`/analytics/risk`](../backend/app/views/views.py#L3007) |
| View (screen) | [At-risk table (Model/Rules tag)](../frontend/src/components/features/analytics/risk-students-table.tsx), [Advisor at-risk table](../frontend/src/components/features/advisor/at-risk-table.tsx) |

## F23 / FR-23 — Report Export

**Status:** Complete (scheduled email delivery simulated until SMTP)

| Layer | Components |
|---|---|
| Model | [`ReportExport`](../backend/app/models/models.py#L1295), [`ReportSchedule`](../backend/app/models/models.py#L1309) |
| Controller | [`build_rows()`](../backend/app/controllers/controllers.py#L9462), [`to_xlsx()`](../backend/app/controllers/helpers/formatting.py#L234), [`to_pdf()`](../backend/app/controllers/helpers/formatting.py#L261), [`generate()`](../backend/app/controllers/controllers.py#L9591) |
| View (API) | [`/reports`](../backend/app/views/views.py#L3052) |
| View (screen) | [Reports](../frontend/src/app/(app)/reports/page.tsx), [report-form.tsx](../frontend/src/components/features/reports/report-form.tsx) |

## F24 / FR-24 — Calendar Synchronization

**Status:** Complete for ICS export; Google/Microsoft sync **Simulated** (no OAuth client configured)

| Layer | Components |
|---|---|
| Model | [`CalendarConnection`](../backend/app/models/models.py#L1339), [`CalendarSyncRecord`](../backend/app/models/models.py#L1357) |
| Controller | [`connect()`](../backend/app/controllers/services.py#L1377), [`sync()`](../backend/app/controllers/services.py#L1451), [`revoke()`](../backend/app/controllers/services.py#L1510), [`student_events()`](../backend/app/controllers/services.py#L1062), [`build_ics()`](../backend/app/controllers/services.py#L1143) |
| View (API) | [`/calendar/export.ics`](../backend/app/views/views.py#L3176), [`/calendar-connections`](../backend/app/views/views.py#L3192), [`/calendar-connections/{cid}/sync`](../backend/app/views/views.py#L3237), [`/calendar-connections/{cid}/revoke`](../backend/app/views/views.py#L3248) |
| View (screen) | [Settings → Integrations (connect, sync, revoke; labelled simulated)](../frontend/src/components/features/settings/integrations-tab.tsx), [Calendar (Export .ics)](../frontend/src/app/(app)/calendar/page.tsx) |

**Note:** Repeated syncs never duplicate events (one sync record per source, compared by content hash); changed sources update the remote event and removed ones cancel it. Provider tokens are stored encrypted and revocation deletes them. Real Google/Microsoft sync needs OAuth credentials and a provider adapter, which this repository doesn't have; the UI and API say so.

## F25 / FR-25 — Audit Logs and System Configuration

**Status:** Complete

| Layer | Components |
|---|---|
| Model | [`AuditEvent`](../backend/app/models/models.py#L1394), [`InstitutionSetting`](../backend/app/models/models.py#L1380), [`Term`](../backend/app/models/models.py#L428), [`Holiday`](../backend/app/models/models.py#L445), [`PermissionOverride`](../backend/app/models/models.py#L278) |
| Controller | [`record()`](../backend/app/controllers/controllers.py#L10073), [`redact()`](../backend/app/utils.py#L80), [`set_setting()`](../backend/app/controllers/controllers.py#L10033), [`reset_setting()`](../backend/app/controllers/controllers.py#L10294), [`ui_update_threshold()`](../backend/app/controllers/controllers.py#L10261), [`validate_template_overrides()`](../backend/app/controllers/controllers.py#L10115), [`ui_update_notification_template()`](../backend/app/controllers/controllers.py#L10386), [`create_term()`](../backend/app/controllers/controllers.py#L2509), [`update_term()`](../backend/app/controllers/controllers.py#L2531), [`create_holiday()`](../backend/app/controllers/controllers.py#L2558), [`ui_audit_logs()`](../backend/app/controllers/controllers.py#L10166) |
| View (API) | [`/settings/{key}`](../backend/app/views/views.py#L3270), [`DELETE /settings/{key}`](../backend/app/views/views.py#L3281), [`/notification-templates/{kind}`](../backend/app/views/views.py#L3354), [`/terms`](../backend/app/views/views.py#L940), [`/holidays`](../backend/app/views/views.py#L994), [`GET /audit`](../backend/app/views/views.py#L3296) |
| View (screen) | [Admin → Configuration](../frontend/src/app/(app)/admin/page.tsx), [System thresholds](../frontend/src/components/features/admin/config-thresholds.tsx), [Notification templates](../frontend/src/components/features/admin/config-templates.tsx), [All settings](../frontend/src/components/features/admin/config-settings.tsx), [Terms & holidays](../frontend/src/app/(app)/terms/page.tsx), [Audit log](../frontend/src/app/(app)/audit-log/page.tsx), [Roles & permissions](../frontend/src/app/(app)/roles-permissions/page.tsx) |

**Note:** Authentication, academic, configuration and export actions are audited; secrets are redacted. Configuration changes record before/after values. Security email templates are locked to the release wording.

## Actor coverage additions (2026-11-07)

So that every actor in the team feature table can complete its part (details and tests in
[traceability.md](traceability.md#actor-coverage-against-the-team-feature-table-2026-11-07)). All controllers are in the
*ACTOR COVERAGE* section at the end of [controllers.py](../backend/app/controllers/controllers.py).

| Req | Actor(s) | Controller | View (API) | View (screen) |
|---|---|---|---|---|
| F6 | Parent/Guardian | `guardian_calendar_events()` (called by `ui_calendar()`) | `/app/calendar-events` | [Calendar](../frontend/src/app/(app)/calendar/page.tsx) |
| F7 | Academic Advisor, Help Desk | `can_review_extension()`, `review_extension()`, `ui_advise_extension()`, `ui_support_disputes()` | `POST /extensions/{rid}/advise`, `POST /app/extensions/{rid}/advise`, `GET /app/support/disputes` | [advise-dialog.tsx](../frontend/src/components/features/extensions/advise-dialog.tsx), [extension-escalations.tsx](../frontend/src/components/features/advisor/extension-escalations.tsx), [extension-disputes.tsx](../frontend/src/components/features/support/extension-disputes.tsx) |
| F8 | Course Coordinator | `can_manage_late_policy()`, `set_late_policy()`, `ui_late_submissions()`, `waive()` | `PUT /assessments/{id}/late-policy`, `GET /app/assessments/{id}/late-submissions` | [assessment-manage-dialog.tsx](../frontend/src/components/features/instructor/assessment-manage-dialog.tsx) |
| F16 | Academic Advisor | `advisee_time_tracking()` | `GET /app/advisees/{id}/time-tracking` | [advisee-time-dialog.tsx](../frontend/src/components/features/advisor/advisee-time-dialog.tsx) |
| F17 | Registrar, Help Desk | `send_staff_reminders()` | Job `lms.send_reminders` ([tasks.py](../backend/app/controllers/tasks.py)) | [Notifications](../frontend/src/app/(app)/notifications/page.tsx) |
| F18 | TA, Parent/Guardian | `run_escalations()`, `_guardian_recipients()` | `/alerts` | [escalation-alerts.tsx](../frontend/src/components/features/alerts/escalation-alerts.tsx) |
| F19–F21 | TA, System Admin | capability grants in `SYSTEM_ROLES` ([permissions.py](../backend/app/controllers/permissions.py)) | existing routes | existing screens |
| F23 | Academic Advisor, Parent/Guardian | `can_export_student()`, `progress_rows()`, `exportable_students()` | `POST /reports` (kind `student_progress`), `GET /reports/students` | [Reports](../frontend/src/app/(app)/reports/page.tsx), [report-form.tsx](../frontend/src/components/features/reports/report-form.tsx) |

**Feature tags in the code.** Every model, controller, route and screen carries a comment such as
`# Feature F7 / FR-07 — Deadline Extension Workflow (Owner: Member 2)` (backend) or the same with `//` (frontend).
F25 and F31 were added to the team table for Member 1; the other extra features (F24, F26–F30, ML01–ML09) are tagged `[extra feature, no owner in the team table]`.
Search for `Feature F7 ` to find everything that implements F7.
