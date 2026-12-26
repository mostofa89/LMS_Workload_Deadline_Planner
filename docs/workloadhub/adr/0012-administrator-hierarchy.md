# ADR-0012: Administrator hierarchy (superadmin) and role-permission overrides

**Status:** accepted · **Date:** 2026-11-06

## Context
The WorkloadHub UI lets administrators switch permissions per role and issue registration keys for any
role. With a single `admin` role, any administrator could create more administrators or quietly widen
their own role.

## Decision
- Add the built-in role `superadmin` = all admin capabilities + `admin.manage`.
- Only `admin.manage` holders can grant `admin`/`superadmin`, issue keys for them, or change or reset
  their permissions. Everyone else gets `403 ESCALATION_DENIED`.
- Role-permission switches are stored as capability overrides per institution and role
  (`permission_overrides`), applied in `load_principal` on every request, audited with before/after,
  and checked by `ensure_no_escalation` (you can't grant a governance capability you don't hold).
- `self.read` (core access) cannot be switched off.
- The bootstrap command creates the first account as `superadmin`.

## Consequences
Every institution needs at least one super administrator to manage administrators. Overrides change
access on the very next request, without new tokens, because tokens carry no roles.
