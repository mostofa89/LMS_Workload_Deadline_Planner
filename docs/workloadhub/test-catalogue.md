# Test case catalogue

Generated from the test sources and the JUnit/Playwright results of the recorded runs (2026-11-05); rows CFG-TEST-002…004,
TPL-TEST-*, RISK-SCOPE-TEST-001 and the SIGNUP-TEST-001…005 updates were added on 2026-11-07 (backend run: 261 passed); VERIFY-CODE-TEST-* and SCREEN-TEST-* were added later the same day (backend run: 273 passed).
An ID ending in `.n` is a further case under the requirement group named by the ID before it.
Results: **Pass** / **FAIL** / Skipped. Parametrised backend cases count once here (233 executed cases in total).

## Backend (pytest, real PostgreSQL 16 + Redis 7): 186 test functions, 233 executed cases

| Test case ID | Test | What it verifies | Result |
|---|---|---|---|
| ACAD-01 | `test_academic_rules.py::test_per_day_policy_boundaries` | late-policy boundaries (unit) | Pass |
| ACAD-01.1 | `test_academic_rules.py::test_no_late_and_grace_only` | no late and grace only | Pass |
| ACAD-01.2 | `test_academic_rules.py::test_adjusted_score_and_waiver` | adjusted score and waiver | Pass |
| ACAD-02 | `test_academic_rules.py::test_approved_extension_shifts_effective_due_and_penalty` | extension shifts the late-penalty calculation (integration) | Pass |
| ACAD-02.1 | `test_academic_rules.py::test_extension_boundary_exactly_at_new_due_is_on_time` | extension boundary exactly at new due is on time | Pass |
| ACAD-03 | `test_academic_rules.py::test_long_extension_requires_coordinator` | routing to coordinator, counter-offer, withdrawal, comments required | Pass |
| ACAD-03.1 | `test_academic_rules.py::test_counter_offer_accept_and_decline` | counter offer accept and decline | Pass |
| ACAD-03.2 | `test_academic_rules.py::test_withdraw_and_duplicate_open_request` | withdraw and duplicate open request | Pass |
| ACAD-04 | `test_academic_rules.py::test_hard_cutoff_refuses_and_waiver_requires_reason_and_authority` | late refusal, waiver | Pass |
| ACAD-04.1 | `test_academic_rules.py::test_grade_cannot_exceed_max_marks` | grade cannot exceed max marks | Pass |
| ACAD-05 | `test_academic_rules.py::test_publish_warns_on_clash_and_requires_confirmation` | publication with warnings and confirmed reschedule | Pass |
| ACAD-05.1 | `test_academic_rules.py::test_reschedule_needs_confirmation_and_notifies_students` | reschedule needs confirmation and notifies students | Pass |
| ACAD-05.2 | `test_academic_rules.py::test_scheduled_publication_job` | scheduled publication job | Pass |
| ACAD-05.3 | `test_academic_rules.py::test_naive_datetimes_are_rejected` | naive datetimes are rejected | Pass |
| ACAD-06 | `test_academic_rules.py::test_milestones_dependencies_and_cycle_detection` | milestones | Pass |
| ACAD-06.1 | `test_academic_rules.py::test_csv_import_is_all_or_nothing_with_row_errors` | csv import is all or nothing with row errors | Pass |
| ANA-01 | `test_analytics_audit_ai.py::test_overview_rates_show_numerator_denominator_cohort` | formulas, numerators and denominators | Pass |
| ANA-01.1 | `test_analytics_audit_ai.py::test_filters_and_scope_apply` | filters and scope apply | Pass |
| ANA-01.2 | `test_analytics_audit_ai.py::test_small_cohort_suppression` | small cohort suppression | Pass |
| ANA-01.3 | `test_analytics_audit_ai.py::test_metric_definitions_are_documented` | metric definitions are documented | Pass |
| ANA-02 | `test_analytics_audit_ai.py::test_excel_export_matches_dashboard_and_is_audited` | export matches on-screen values and is audited | Pass |
| ANA-02.1 | `test_analytics_audit_ai.py::test_pdf_export_and_extension_history_excludes_reasons` | pdf export and extension history excludes reasons | Pass |
| ANA-02.2 | `test_analytics_audit_ai.py::test_risk_list_explains_reasons_and_is_audited` | risk list explains reasons and is audited | Pass |
| AUD-01 | `test_analytics_audit_ai.py::test_audit_metadata_and_logs_redact_secrets` | redaction and minimal views | Pass |
| AUD-01.1 | `test_analytics_audit_ai.py::test_config_change_is_audited_with_before_after` | config change is audited with before after | Pass |
| AUD-01.2 | `test_analytics_audit_ai.py::test_login_failures_are_audited_without_passwords` | login failures are audited without passwords | Pass |
| AI-01 | `test_analytics_audit_ai.py::test_ai_disabled_by_default_uses_rule_based` | boundaries | Pass |
| AI-01.1 | `test_analytics_audit_ai.py::test_ai_valid_output_minimized_payload` | ai valid output minimized payload | Pass |
| AI-01.2 | `test_analytics_audit_ai.py::test_ai_falls_back_on_bad_output_or_outage` | ai falls back on bad output or outage | Pass |
| AI-01.3 | `test_analytics_audit_ai.py::test_ai_requires_user_opt_in` | ai requires user opt in | Pass |
| AUTH-01 | `test_auth.py::test_student_login_without_mfa_returns_tokens_and_secure_cookie_flags` | student login without mfa returns tokens and secure cookie flags | Pass |
| AUTH-02 | `test_auth.py::test_wrong_password_and_unknown_email_are_indistinguishable` | generic failures (no account enumeration) | Pass |
| AUTH-03 | `test_auth.py::test_login_throttling_progressive_delay_and_lockout` | progressive delay then lockout, also for unknown accounts | Pass |
| AUTH-04 | `test_auth.py::test_refresh_rotates_and_reuse_revokes_session` | refresh rotation + reuse detection revokes the family | Pass |
| AUTH-05 | `test_auth.py::test_cookie_refresh_requires_csrf_header` | CSRF required for cookie-based refresh | Pass |
| AUTH-06 | `test_auth.py::test_foreign_origin_is_rejected` | strict origin check on state-changing requests | Pass |
| AUTH-07 | `test_auth.py::test_sessions_listing_revocation_and_logout_everywhere` | logout, logout-all, session list and immediate revocation | Pass |
| AUTH-07.1 | `test_auth.py::test_logout_revokes_refresh_token` | logout revokes refresh token | Pass |
| AUTH-08 | `test_auth.py::test_instructor_must_enroll_totp_and_codes_cannot_be_replayed` | 2FA made mandatory by configuration: enrollment, then TOTP with replay protection | Pass |
| AUTH-08.1 | `test_auth.py::test_email_otp_flow_uses_simulated_provider` | email otp flow uses simulated provider | Pass |
| AUTH-08.2 | `test_auth.py::test_mfa_token_cannot_be_used_as_access_token_and_expires` | mfa token cannot be used as access token and expires | Pass |
| AUTH-09 | `test_auth.py::test_admin_mfa_reset_requires_reason_revokes_sessions_and_is_audited` | safe factor reset | Pass |
| AUTH-09.1 | `test_auth.py::test_mandatory_role_cannot_remove_own_factor` | mandatory role cannot remove own factor | Pass |
| AUTH-10 | `test_auth.py::test_password_reset_single_use_and_expiring` | password reset: generic response, single use, expiry, revokes sessions | Pass |
| AUTH-10.1 | `test_auth.py::test_password_reset_link_expires` | password reset link expires | Pass |
| AUTH-11 | `test_auth.py::test_tampered_or_unsigned_tokens_are_rejected` | token tampering | Pass |
| AUTH-11.1 | `test_auth.py::test_access_token_expires_after_15_minutes` | access token expires after 15 minutes | Pass |
| AUTH-11.2 | `test_auth.py::test_disabled_account_loses_access_immediately` | disabled account loses access immediately | Pass |
| AUTH-11.3 | `test_auth.py::test_change_password_signs_out_other_sessions` | change password signs out other sessions | Pass |
| AUTH-11.4 | `test_auth.py::test_sso_providers_report_honest_status` | sso providers report honest status | Pass |
| AUTH-11.5 | `test_auth.py::test_simulated_sso_links_by_verified_email` | simulated sso links by verified email | Pass |
| AUTH-TEST-001 | `test_fullstack.py::test_unverified_email_blocks_sign_in_without_leaking` | an unverified account cannot sign in; a wrong password reveals nothing more | Pass |
| AUTH-TEST-002 | `test_fullstack.py::test_verification_resend_and_single_use` | resend is non-enumerating; a new link invalidates the old; links are single use | Pass |
| AUTH-TEST-003 | `test_fullstack.py::test_verification_link_expires` | verification links expire | Pass |
| AUTH-TEST-004 | `test_fullstack.py::test_two_factor_is_optional_but_enforced_once_enrolled` | 2FA is optional by default; a user who enrolls is then always challenged | Pass |
| RBAC-TEST-001 | `test_fullstack.py::test_instructor_and_ta_assignments_follow_grants` | section staffing keeps assignment tables and grants in step | Pass |
| RBAC-TEST-002 | `test_fullstack.py::test_instructor_cannot_assign_instructors` | only administrators assign instructors | Pass |
| ASMT-TEST-001 | `test_fullstack.py::test_grades_table_and_regrade_versioning` | grades live in their own table, regrades are versioned, feedback is returned | Pass |
| ASMT-TEST-002 | `test_fullstack.py::test_ta_without_grade_right_is_denied` | a TA without grading rights cannot grade | Pass |
| WORK-TEST-001 | `test_fullstack.py::test_effort_logs_and_workload_estimate_history` | effort reports are upserted into effort logs and estimates are versioned | Pass |
| PLAN-TEST-001 | `test_fullstack.py::test_study_plans_are_recorded_and_superseded` | each planner run is recorded as a study plan; older plans are superseded | Pass |
| EXT-TEST-001 | `test_fullstack.py::test_conflicting_extension_decisions_are_refused` | a second, conflicting decision on the same request is refused | Pass |
| EXAM-TEST-001 | `test_fullstack.py::test_exam_scheduling_clashes_and_publication` | exam scheduling, clash detection, guarded publication, student visibility | Pass |
| EXAM-TEST-002 | `test_fullstack.py::test_term_and_holiday_management` | term and holiday management is registrar/admin only and audited | Pass |
| SUP-TEST-001 | `test_fullstack.py::test_support_ticket_lifecycle` | tickets: requester isolation, internal notes, status notifications, versioning | Pass |
| ADV-TEST-001 | `test_fullstack.py::test_advisor_detail_and_interventions` | advisor detail respects assignment and the student's visibility choice | Pass |
| ML-TEST-001 | `test_fullstack.py::test_risk_rule_fallback_when_no_model` | risk falls back to rules without an active model, and is labelled as such | Pass |
| ML-TEST-002 | `test_fullstack.py::test_activation_requires_ack_and_passing_gate` | activation gate: synthetic acknowledgement and metric thresholds | Pass |
| ML-TEST-003 | `test_fullstack.py::test_active_risk_model_predictions_are_explained_and_recorded` | an active risk model serves explained, recorded predictions; retiring restores the fallback | Pass |
| ML-TEST-004 | `test_fullstack.py::test_effort_prediction_is_advisory` | effort suggestion is advisory, instructor-only, and recorded beside the estimate | Pass |
| ML-TEST-005 | `test_fullstack.py::test_workload_forecast` | workload forecast: daily/weekly hours, overload probability, high-pressure weeks | Pass |
| ML-TEST-006 | `test_fullstack.py::test_estimation_analysis` | estimate analysis flags systematic underestimation, with small-group suppression | Pass |
| ML-TEST-007 | `test_fullstack.py::test_tampered_artifact_is_refused` | tampered artifacts are refused and the service falls back | Pass |
| ML-TEST-008 | `test_fullstack.py::test_monitoring_and_drift` | monitoring and drift reporting | Pass |
| ML-TEST-009 | `test_fullstack.py::test_ml_offline_evaluation_and_reproducibility` | offline evaluation on held-out synthetic data (pipeline quality + honesty) | Pass |
| DASH-TEST-001 | `test_fullstack.py::test_all_ten_role_dashboards` | every role gets its own live dashboard and none of the others | Pass |
| DASH-TEST-002 | `test_fullstack.py::test_dashboard_numbers_track_live_data` | dashboard numbers come from live data and move with it | Pass |
| DASH-TEST-003 | `test_fullstack.py::test_dashboard_privacy` | aggregate dashboards suppress small cohorts; guardians never see risk | Pass |
| RT-TEST-001 | `test_fullstack.py::test_websocket_realtime_notifications` | WebSocket: origin check, first-message auth, live notification push | Pass |
| RT-TEST-002 | `test_fullstack.py::test_notification_events_publish_after_commit` | notifications queue a real-time event that is published only on commit | Pass |
| MIG-TEST-001 | `test_fullstack.py::test_migration_0003_backfills_and_downgrades` | 0003 moves grades/effort/staff into the new tables and back | Pass |
| E2E-TEST-001 | `test_fullstack.py::test_specified_user_journey` | the specified journey across roles, through the public API only | Pass |
| SRCH-TEST-001 | `test_fullstack.py::test_global_search_scope` | global search is scoped and escapes LIKE metacharacters | Pass |
| ML-TEST-010 | `test_ml_everyone.py::test_ticket_triage_model_and_fallback` | ticket triage: trains, passes its gate, suggests category/priority; rules when inactive | Pass |
| ML-TEST-011 | `test_ml_everyone.py::test_student_personal_model` | a student's personal effort model learns their own pattern, pooled to the population | Pass |
| ML-TEST-012 | `test_ml_everyone.py::test_instructor_personal_model` | an instructor's personal estimate calibration | Pass |
| ML-TEST-013 | `test_ml_everyone.py::test_insight_card_for_every_role` | every role gets an ML insight card, and only for roles it holds | Pass |
| ML-TEST-014 | `test_ml_everyone.py::test_insight_privacy` | privacy: guardians never see risk; aggregate cards hide small groups | Pass |
| ML-TEST-015 | `test_ml_everyone.py::test_insights_switch_to_model_when_active` | a card uses its model once a validated version is active (department head, estimation) | Pass |
| ML-TEST-016 | `test_ml_everyone.py::test_personal_models_job_and_retrain` | nightly personal-model job and on-demand retrain (rate limited) | Pass |
| ML-TEST-017 | `test_ml_everyone.py::test_plain_risk_reasons` | advisors see plain-language reasons, and only factors that raise risk | Pass |
| NOTIF-01 | `test_notifications_jobs.py::test_quiet_hours_crossing_midnight` | quiet hours | Pass |
| NOTIF-01.1 | `test_notifications_jobs.py::test_quiet_hours_end_respects_dst_change` | quiet hours end respects dst change | Pass |
| NOTIF-01.2 | `test_notifications_jobs.py::test_email_deferred_during_quiet_hours_then_sent` | email deferred during quiet hours then sent | Pass |
| NOTIF-02 | `test_notifications_jobs.py::test_reminders_fire_at_offsets_once_each` | reminder schedule | Pass |
| NOTIF-02.1 | `test_notifications_jobs.py::test_late_enrollment_gets_one_reminder_not_a_burst` | late enrollment gets one reminder not a burst | Pass |
| NOTIF-02.2 | `test_notifications_jobs.py::test_extension_moves_reminders_to_new_date` | extension moves reminders to new date | Pass |
| NOTIF-02.3 | `test_notifications_jobs.py::test_submitted_students_get_no_reminder` | submitted students get no reminder | Pass |
| NOTIF-02.4 | `test_notifications_jobs.py::test_event_opt_out_is_respected` | event opt out is respected | Pass |
| NOTIF-03 | `test_notifications_jobs.py::test_delivery_retries_with_exponential_backoff_then_fails` | retries with backoff and delivery status | Pass |
| NOTIF-03.1 | `test_notifications_jobs.py::test_notifications_are_deduplicated_by_key` | notifications are deduplicated by key | Pass |
| NOTIF-03.2 | `test_notifications_jobs.py::test_notification_center_and_delivery_labels` | notification center and delivery labels | Pass |
| NOTIF-03.3 | `test_notifications_jobs.py::test_guardian_notified_only_when_permitted` | guardian notified only when permitted | Pass |
| NOTIF-04 | `test_notifications_jobs.py::test_missed_and_repeated_missed_escalations` | escalations: rule-based, visible only to recipients, explain why | Pass |
| JOB-01 | `test_notifications_jobs.py::test_run_once_is_idempotent_and_retries_failed_runs` | ledger idempotency and retry after failure | Pass |
| JOB-01.1 | `test_notifications_jobs.py::test_job_tasks_run_end_to_end` | job tasks run end to end | Pass |
| JOB-01.2 | `test_notifications_jobs.py::test_beat_schedule_covers_every_periodic_job` | beat schedule covers every periodic job | Pass |
| JOB-02 | `test_notifications_jobs.py::test_real_celery_worker_roundtrip` | a real Celery worker process consumes a task from Redis (not eager mode) | Pass |
| NOTIF-TEST-ASYNC | `test_notifications_jobs.py::test_queued_delivery_wakes_worker_after_commit_only` | a queued delivery wakes the worker right after commit (not inline, | Pass |
| NOTIF-TEST-ASYNC-2 | `test_notifications_jobs.py::test_deliver_now_task_sends_due_deliveries` | the woken task sends due deliveries (SKIP LOCKED, no ledger) | Pass |
| SEC-01 | `test_platform.py::test_security_headers_and_request_id` | headers, CORS, size limit, error shape, request IDs | Pass |
| SEC-01.1 | `test_platform.py::test_cors_only_allows_configured_origins` | cors only allows configured origins | Pass |
| SEC-01.2 | `test_platform.py::test_body_size_limit_and_validation_error_shape` | body size limit and validation error shape | Pass |
| SEC-01.3 | `test_platform.py::test_search_and_sort_inputs_are_safe` | search and sort inputs are safe | Pass |
| SEC-01.4 | `test_platform.py::test_stored_text_is_returned_verbatim_not_rendered` | stored text is returned verbatim not rendered | Pass |
| SEC-01.5 | `test_platform.py::test_internal_errors_do_not_leak_details` | internal errors do not leak details | Pass |
| INT-01 | `test_platform.py::test_file_upload_validation_and_download_authorization` | files | Pass |
| INT-02 | `test_platform.py::test_calendar_sync_create_update_cancel_without_duplicates` | calendar | Pass |
| INT-02.1 | `test_platform.py::test_ics_export_escapes_and_folds` | ics export escapes and folds | Pass |
| INT-02.2 | `test_platform.py::test_calendar_view_filters` | calendar view filters | Pass |
| COL-01 | `test_platform.py::test_kanban_board_cards_move_without_drag_and_feed_workload` | collaboration | Pass |
| COL-01.1 | `test_platform.py::test_announcements_scope_and_schedule` | announcements scope and schedule | Pass |
| COL-01.2 | `test_platform.py::test_discussion_mentions_accept_and_moderation` | discussion mentions accept and moderation | Pass |
| MIG-01 | `test_platform.py::test_migrations_upgrade_from_existing_schema_and_downgrade` | migrations: empty and existing schema | Pass |
| MIG-01.1 | `test_platform.py::test_models_match_migrations` | models match migrations | Pass |
| API-01 | `test_platform.py::test_openapi_contract` | contract | Pass |
| API-01.1 | `test_platform.py::test_health_and_readiness` | health and readiness | Pass |
| E2E-01 | `test_platform.py::test_e2e_student_extension_to_grade` | student + instructor flow through the API | Pass |
| E2E-01.1 | `test_platform.py::test_e2e_admin_invites_user_who_sets_password` | e2e admin invites user who sets password | Pass |
| E2E-01.2 | `test_platform.py::test_registrar_sees_institution_exam_calendar_only` | registrar sees institution exam calendar only | Pass |
| SEC-TEST-RL | `test_platform.py::test_rate_limits` | request-volume rate limiting: API flood, auth flood, inbox spam via | Pass |
| CFG-TEST-002 | `test_config_admin.py::test_terms_and_holidays_are_managed_and_audited` | terms and holidays: create/edit/archive/delete by registrar, validation, 403/404 for others, audit before/after | Pass |
| CFG-TEST-003 | `test_config_admin.py::test_ui_threshold_change_is_audited` | thresholds changed on the Configuration screen are validated and audited with before/after | Pass |
| CFG-TEST-004 | `test_config_admin.py::test_settings_edit_and_reset` | every setting editable and resettable to default; reset audited; admins only | Pass |
| TPL-TEST-001 | `test_config_admin.py::test_notification_template_override` | template override validated, audited, used for that institution only, resettable | Pass |
| TPL-TEST-002 | `test_config_admin.py::test_notification_template_validation` | unknown/malformed placeholders, empty text, locked security templates and non-admins refused | Pass |
| RISK-SCOPE-TEST-001 | `test_config_admin.py::test_department_head_risk_is_aggregate_only` | department heads get suppressed early-warning counts only; named list and named export refused | Pass |
| VERIFY-CODE-TEST-001 | `test_email_code.py::test_code_confirms_email` | the emailed 6-digit code confirms the account; stored as a digest; single use | Pass |
| VERIFY-CODE-TEST-002 | `test_email_code.py::test_wrong_codes_are_limited_and_do_not_enumerate` | wrong codes and unknown emails get the same answer; five misses end the code | Pass |
| VERIFY-CODE-TEST-003 | `test_email_code.py::test_resend_replaces_code` | a new code replaces the old one | Pass |
| VERIFY-CODE-TEST-004 | `test_email_code.py::test_real_provider_gets_content_and_retries_never_send_empty` | real providers receive the message text; no empty emails on retry | Pass |
| SCREEN-TEST-001 | `test_feature_screens.py::test_course_list_scope` | course list scoped by role and institution | Pass |
| SCREEN-TEST-002 | `test_feature_screens.py::test_enrol_and_staff_by_email` | enrol and assign staff by email; foreign/unknown refused; section scope enforced | Pass |
| SCREEN-TEST-003 | `test_feature_screens.py::test_student_estimates` | student estimates with history, advisory only; staff aggregate suppressed below minimum | Pass |
| SCREEN-TEST-004 | `test_feature_screens.py::test_alert_names_and_acknowledge` | alerts carry names, only recipients see/acknowledge, acknowledgement audited | Pass |
| SCREEN-TEST-005 | `test_feature_screens.py::test_grading_queue_shows_waiver` | grading queue reflects a waived late penalty | Pass |
| SCREEN-TEST-006 | `test_feature_screens.py::test_course_management_permission_and_nav` | Course management offered to admins and instructors only | Pass |
| SCREEN-TEST-007 | `test_feature_screens.py::test_board_list_with_boards_present` | project boards list for members and managers (regression: SELECT DISTINCT over a JSON column returned 500) | Pass |
| SCREEN-TEST-008 | `test_feature_screens.py::test_super_admin_console_and_admin_access` | super admin console and admin-access control: only super admins grant/remove admin roles; last super admin kept | Pass |
| CFG-TEST-001 | `test_platform.py::test_production_config_refuses_unsafe_settings` | production refuses to start with placeholder/weak secrets, insecure | Pass |
| RBAC-01 | `test_rbac.py::test_every_role_capability_is_in_catalog_and_matrix_renders` | matrix integrity | Pass |
| RBAC-02 | `test_rbac.py::test_create_assessment_scope` | assessment creation by scope | Pass |
| RBAC-03 | `test_rbac.py::test_ta_is_narrowed_to_granted_capabilities` | TA limited to granted capabilities | Pass |
| RBAC-04 | `test_rbac.py::test_student_cannot_read_other_students_data` | students: own data only, IDOR returns 404 | Pass |
| RBAC-04.1 | `test_rbac.py::test_student_does_not_see_unenrolled_or_draft_assessments` | student does not see unenrolled or draft assessments | Pass |
| RBAC-05 | `test_rbac.py::test_department_head_aggregates_only` | department head: department aggregates, no student-level data | Pass |
| RBAC-06 | `test_rbac.py::test_coordinator_program_scope` | coordinator: program scope | Pass |
| RBAC-07 | `test_rbac.py::test_advisor_detail_depends_on_student_privacy_setting` | advisor: assigned students, detail only if the student allows | Pass |
| RBAC-08 | `test_rbac.py::test_guardian_link_states` | guardian: verified + consented + active link only, read-only, field-limited | Pass |
| RBAC-08.1 | `test_rbac.py::test_guardian_link_lifecycle_requires_consent_and_verification` | guardian link lifecycle requires consent and verification | Pass |
| RBAC-08.2 | `test_rbac.py::test_guardian_cannot_write` | guardian cannot write | Pass |
| RBAC-09 | `test_rbac.py::test_helpdesk_reads_but_cannot_edit_and_sees_redacted_disputes` | helpdesk: read-only, redacted disputes | Pass |
| RBAC-10 | `test_rbac.py::test_registrar_can_archive_term_and_archived_term_is_read_only` | registrar | Pass |
| RBAC-11 | `test_rbac.py::test_custom_roles_cannot_escalate_and_changes_are_audited` | custom roles and grants: no escalation, no self-grant, audited | Pass |
| RBAC-11.1 | `test_rbac.py::test_instructor_can_narrow_ta_but_not_assign_instructors` | instructor can narrow ta but not assign instructors | Pass |
| RBAC-12 | `test_rbac.py::test_other_institution_admin_cannot_reach_our_data` | cross-institution: not visible (institution_id checks; not a tenant-isolation claim) | Pass |
| RBAC-13 | `test_rbac.py::test_all_non_auth_routes_require_authentication` | every protected route rejects anonymous callers | Pass |
| RBAC-14 | `test_rbac.py::test_delegated_user_manager_cannot_escalate` | delegated user management can't mint administrators: granting a role or issuing a | Pass |
| ML-TEST-018 | `test_role_models.py::test_each_role_has_a_dedicated_model` | every role now has its own model: each card uses its dedicated task, is rule-based until a | Pass |
| ML-TEST-019 | `test_role_models.py::test_ta_grading_queue` | TA: marking time for ungraded submissions in the TA's own sections only | Pass |
| ML-TEST-020 | `test_role_models.py::test_coordinator_extension_demand` | coordinator: expected extension requests for upcoming deadlines in the program; crowded weeks | Pass |
| ML-TEST-021 | `test_role_models.py::test_guardian_week_pressure_privacy` | guardian: built only from guardian-visible fields; nothing without the workload_level permission; | Pass |
| ML-TEST-022 | `test_role_models.py::test_registrar_exam_slot_advisor` | registrar: two exams on the same day for the same students are flagged and a better day suggested | Pass |
| ML-TEST-023 | `test_role_models.py::test_admin_login_anomaly` | admin: unusual sign-in activity is flagged with reasons; ordinary activity isn't; nothing is locked | Pass |
| ML-TEST-024 | `test_role_models.py::test_role_models_offline_evaluation` | offline evaluation of models 6-10 on held-out synthetic data: every gate passes and each model beats | Pass |
| SIGNUP-TEST-001 | `test_signup.py::test_student_signup_requires_email_confirmation` | a student needs a student key, must confirm the email, then signs in as a student only; the key's role can't be changed by the request | Pass |
| SIGNUP-TEST-002 | `test_signup.py::test_signup_does_not_reveal_existing_accounts` | an existing email gets the same response and no second account (no enumeration) | Pass |
| SIGNUP-TEST-003 | `test_signup.py::test_signup_policy` | policy: closed sign-up (even with a key), email domains, weak passwords, key bound to its institution | Pass |
| SIGNUP-TEST-004 | `test_signup.py::test_staff_signup_with_registration_key` | staff sign up only with an admin-issued key whose role matches the form; the key fixes role and scope | Pass |
| SIGNUP-TEST-005 | `test_signup.py::test_registration_key_expiry_revocation_and_roles` | keys expire and can be revoked; guardians can't get keys; admin keys need a super admin | Pass |
| SIGNUP-TEST-006 | `test_signup.py::test_guardian_signup_with_student_code` | a parent signs up with a student's code and is linked to that student only | Pass |
| SIGNUP-TEST-007 | `test_signup.py::test_guardian_redeems_more_codes` | an existing guardian adds a second child with another code; codes expire and can be revoked | Pass |
| SIGNUP-TEST-008 | `test_signup.py::test_code_guessing_is_throttled` | guessing codes and keys is throttled per IP | Pass |
| SIGNUP-TEST-009 | `test_signup.py::test_bootstrap_cli` | bootstrap CLI creates the institution and a single-use admin key | Pass |
| WL-01 | `test_workload.py::test_level_boundaries` | level boundaries | Pass |
| WL-01.1 | `test_workload.py::test_thresholds_are_configurable_and_validated` | thresholds are configurable and validated | Pass |
| WL-02 | `test_workload.py::test_effort_spreads_evenly_over_window` | effort distribution | Pass |
| WL-02.1 | `test_workload.py::test_effort_distribution_is_exact_on_dst_day` | effort distribution is exact on dst day | Pass |
| WL-02.2 | `test_workload.py::test_percentile_linear` | percentile linear | Pass |
| WL-03 | `test_workload.py::test_clash_window` | clash definition | Pass |
| WL-03.1 | `test_workload.py::test_same_local_day_uses_institution_time_zone` | same local day uses institution time zone | Pass |
| WL-03.2 | `test_workload.py::test_only_major_assessments_clash` | only major assessments clash | Pass |
| WL-03.3 | `test_workload.py::test_term_pass_is_idempotent` | term pass is idempotent | Pass |
| WL-03.4 | `test_workload.py::test_suggestions_skip_weekends_and_holidays` | suggestions skip weekends and holidays | Pass |
| WL-04 | `test_workload.py::test_student_dashboard_week_level_and_course_split` | dashboard and week summary | Pass |
| WL-04.1 | `test_workload.py::test_submitted_items_leave_remaining_workload` | submitted items leave remaining workload | Pass |
| WL-05 | `test_workload.py::test_cohort_heatmap_suppresses_small_groups` | cohort heatmap suppression | Pass |
| WL-06 | `test_workload.py::test_planner_schedules_backward_before_buffer` | planner (unit) | Pass |
| WL-06.1 | `test_workload.py::test_planner_respects_quiet_hours_study_days_window_and_classes` | planner respects quiet hours study days window and classes | Pass |
| WL-06.2 | `test_workload.py::test_planner_reports_unscheduled_hours_and_missing_buffer` | planner reports unscheduled hours and missing buffer | Pass |
| WL-06.3 | `test_workload.py::test_planner_is_dst_safe` | planner is dst safe | Pass |
| WL-07 | `test_workload.py::test_study_plan_regenerate_keeps_accepted_and_moved_blocks` | study plan regenerate, accept, move (non-drag), delete | Pass |
| WL-08 | `test_workload.py::test_timer_start_pause_resume_stop_and_single_active` | timer | Pass |
| WL-09 | `test_workload.py::test_deadline_swap_request_and_decision` | deadline-swap requests (tracked; decided only by authorized staff) | Pass |

## Frontend unit (Vitest + Testing Library, jsdom): 26 tests

| Test case ID | Suite | Test | Result |
|---|---|---|---|
| FE-UNIT-01 | `src/test/LoginPage.test.tsx` | Login (FE-COMP-004) > validates before calling the API | Pass |
| FE-UNIT-02 | `src/test/LoginPage.test.tsx` | Login (FE-COMP-004) > moves to the second factor step when the server asks for it | Pass |
| FE-UNIT-03 | `src/test/LoginPage.test.tsx` | Login (FE-COMP-004) > offers a new confirmation link for unverified accounts | Pass |
| FE-UNIT-04 | `src/test/client.test.ts` | API client (FE-UNIT-003) > sends the in-memory bearer token and the CSRF header on unsafe methods only | Pass |
| FE-UNIT-05 | `src/test/client.test.ts` | API client (FE-UNIT-003) > turns the server error envelope into ApiError with field errors and request id | Pass |
| FE-UNIT-06 | `src/test/client.test.ts` | API client (FE-UNIT-003) > ends the session when a 401 can't be refreshed (no infinite retry) | Pass |
| FE-UNIT-07 | `src/test/components.test.tsx` | DataTable (FE-COMP-001) > searches, sorts and paginates real rows | Pass |
| FE-UNIT-08 | `src/test/components.test.tsx` | DataTable (FE-COMP-001) > shows a meaningful empty state | Pass |
| FE-UNIT-09 | `src/test/components.test.tsx` | accessibility of status and forms (FE-COMP-002) > level badges carry a text label, not colour alone | Pass |
| FE-UNIT-10 | `src/test/components.test.tsx` | accessibility of status and forms (FE-COMP-002) > FormField wires label, aria-invalid and the error message | Pass |
| FE-UNIT-11 | `src/test/components.test.tsx` | accessibility of status and forms (FE-COMP-002) > KPI cards render label, value and hint | Pass |
| FE-UNIT-12 | `src/test/components.test.tsx` | Workload heatmap (FE-COMP-003) > supports arrow-key navigation between days and announces details | Pass |
| FE-UNIT-13 | `src/test/components.test.tsx` | Workload heatmap (FE-COMP-003) > offers the same data as a table | Pass |
| FE-UNIT-14 | `src/test/nav.test.ts` | role-specific navigation (FE-UNIT-004) > students get the planner and no administration | Pass |
| FE-UNIT-15 | `src/test/nav.test.ts` | role-specific navigation (FE-UNIT-004) > guardians see only the read-only essentials | Pass |
| FE-UNIT-16 | `src/test/nav.test.ts` | role-specific navigation (FE-UNIT-004) > administrators get administration and ML monitoring | Pass |
| FE-UNIT-17 | `src/test/nav.test.ts` | role-specific navigation (FE-UNIT-004) > registrars get examinations | Pass |
| FE-UNIT-18 | `src/test/signup-ml.test.tsx` | Sign-up (FE-COMP-005) > validates locally and never sends a role the user picked | Pass |
| FE-UNIT-19 | `src/test/signup-ml.test.tsx` | Sign-up (FE-COMP-005) > staff need a key, and a rejected key is shown on the key field | Pass |
| FE-UNIT-20 | `src/test/signup-ml.test.tsx` | ML insight card (FE-COMP-006) > labels rule-based answers as Rules and shows the advisory note | Pass |
| FE-UNIT-21 | `src/test/signup-ml.test.tsx` | ML insight card (FE-COMP-006) > shows the personal-model note and offers a refit | Pass |
| FE-UNIT-22 | `src/test/utils.test.ts` | workload levels (FE-UNIT-001) > uses the documented bands: <50% light, <80% moderate, <=100% heavy, >100% overloaded | Pass |
| FE-UNIT-23 | `src/test/utils.test.ts` | workload levels (FE-UNIT-001) > falls back safely for unknown level strings | Pass |
| FE-UNIT-24 | `src/test/utils.test.ts` | formatting (FE-UNIT-002) > formats hours, percentages and names | Pass |
| FE-UNIT-25 | `src/test/utils.test.ts` | formatting (FE-UNIT-002) > computes the calendar day in an explicit time zone (no browser-zone leakage) | Pass |
| FE-UNIT-26 | `src/test/utils.test.ts` | formatting (FE-UNIT-002) > describes relative times | Pass |

## End-to-end (Playwright, Chromium, real API + seeded DB): 18 tests

| Test case ID | Test | Result |
|---|---|---|
| E2E-JOURNEY-001 | full cross-role journey | Pass |
| E2E-ROLE-student1 | student1 dashboard renders, is accessible and responsive | Pass |
| E2E-ROLE-instructor1 | instructor1 dashboard renders, is accessible and responsive | Pass |
| E2E-ROLE-ta | ta dashboard renders, is accessible and responsive | Pass |
| E2E-ROLE-coordinator | coordinator dashboard renders, is accessible and responsive | Pass |
| E2E-ROLE-head | head dashboard renders, is accessible and responsive | Pass |
| E2E-ROLE-advisor | advisor dashboard renders, is accessible and responsive | Pass |
| E2E-ROLE-guardian | guardian dashboard renders, is accessible and responsive | Pass |
| E2E-ROLE-registrar | registrar dashboard renders, is accessible and responsive | Pass |
| E2E-ROLE-admin | admin dashboard renders, is accessible and responsive | Pass |
| E2E-ROLE-helpdesk | helpdesk dashboard renders, is accessible and responsive | Pass |
| E2E-SEC-001 | protected pages require sign-in | Pass |
| E2E-SEC-002 | a student can't reach administration, and the API refuses it too | Pass |
| E2E-SEC-003 | tokens are kept out of localStorage and sessionStorage | Pass |
| E2E-SEC-004 | failed sign-in is generic | Pass |
| E2E-SIGNUP-001 | a student signs up, must confirm the email, then lands on the student dashboard | Pass |
| E2E-SIGNUP-002 | an administrator issues a registration key and a new advisor signs up with it | Pass |
| E2E-SIGNUP-003 | a student invites a parent, who signs up with the code and sees only that student | Pass |

## Stack smoke tests (production mode, native processes mirroring docker-compose)

| Test case ID | What it verifies | Result |
|---|---|---|
| SMOKE-STACK | `migrate` (alembic 0001→0006 + role sync) → API boots with `LMS_ENV=production` and real secrets; `/ready` reports database and redis ok; both Celery workers answer `inspect ping`; Beat runs | Pass |
| SMOKE-ASYNC | Student clears quiet hours → instructor publishes → in-app notification → email delivery processed by the **worker** within seconds (post-commit wake-up), status `simulated` | Pass |
| SMOKE-ML | `lms.train_model` routed to the `ml` queue, consumed only by `worker-ml`, candidate recorded (not auto-activated) | Pass |
| SMOKE-SEC | Generic 401 for wrong password vs unknown email; anonymous request refused; cross-origin refresh refused; security headers; no passwords, tokens or Authorization headers in service logs | Pass |

Evidence: `evidence/compose-smoke.txt`. Scripts: `ops/smoke_stack.sh`, `ops/smoke_async.py`.

## Not executed in this build

| Test case ID | Reason |
|---|---|
| LOAD-01 (`ops/loadtest.py`) | Not re-run for this build; performance requirement stays In progress |
| CI `compose` job | Runs on GitHub Actions; Docker Hub is unreachable from the build environment |

## Frontend unit tests added 2026-11-07 (vitest)

| Test case ID | Test | What it verifies | Result |
|---|---|---|---|
| FE-UNIT-CFG-01 | `src/lib/__tests__/config-helpers.test.ts` (8 tests) | term progress and form validation, template placeholder validation mirroring the server, setting value parsing, datetime-local conversion | Pass |

## Actor coverage tests added 2026-11-07 (`backend/tests/test_actor_coverage.py`, backend run: 282 passed)

| Test case ID | Test | What it verifies | Result |
|---|---|---|---|
| ACTOR-TEST-001 | `test_guardian_calendar` | F6: guardian calendar is empty without a link or without the `deadlines` field, shows the linked student's deadlines with it | Pass |
| ACTOR-TEST-002 | `test_advisor_reviews_extension` | F7: advisor review is recorded, audited and notified; advisor still can't decide; non-advisee 404; short comment 422 | Pass |
| ACTOR-TEST-003 | `test_helpdesk_reviews_disputes` | F7: Help Desk lists and reviews disputed requests only; students refused | Pass |
| ACTOR-TEST-004 | `test_coordinator_late_policy_and_waiver` | F8: coordinator sets the late policy (audited) and waives; instructor may too; student refused | Pass |
| ACTOR-TEST-005 | `test_advisor_time_tracking` | F16: advisor sees logged vs estimated hours only with "detail" consent (audited); others refused | Pass |
| ACTOR-TEST-006 | `test_staff_reminders` | F17: registrar exam-sitting and Help Desk ticket reminders; idempotent | Pass |
| ACTOR-TEST-007 | `test_escalation_reaches_ta_and_guardian` | F18: repeated-missed alert recipients include the TA, guardian and instructor | Pass |
| ACTOR-TEST-008 | `test_ta_and_admin_permissions` | F19–F21: TA creates a board, posts an announcement and reads analytics; admin announces | Pass |
| ACTOR-TEST-009 | `test_student_progress_report` | F23: advisor and guardian export one student's progress report; guardians never see logged hours; scope and schedule refusal | Pass |
