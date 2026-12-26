# ADR-0001: Tenancy — single institution, multi-tenant ready

Status: Accepted (2026-11-04)

**Context.** The brief targets one academic platform that may grow. Multi-institution support affects every query, job, cache key and export.

**Decision.** Run as a single institution. Top-level entities carry `institution_id` (institutions, departments, programs, cohorts, terms, courses, assessments, users, roles, settings, audit, announcements). Every authorization check compares the resource's institution with the caller's, and list queries filter by it. Settings are stored per institution.

**Consequences.** Moving to multi-tenancy later needs: tenant id on remaining child tables or enforced joins, tenant-scoped cache keys (`settings_cache` is already keyed by institution), tenant-aware jobs (reminders, escalations and clash passes already iterate institutions), Postgres row-level security as defence in depth, and a tenant-isolation test suite. **Tenant isolation is not claimed.** `test_other_institution_admin_cannot_reach_our_data` checks the institution guard only.
