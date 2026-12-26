"use client";

// Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)

import type { PermissionKey } from "@/types";
import { useAuth } from "@/contexts/auth-context";

// ============================================================
// useCapabilities — the signed-in user's effective permissions as the server computed them
// (GET /api/v1/app/me, including administrator overrides). Components use `can(...)` to avoid
// calling endpoints the user can't use; the server still refuses anything not allowed.
// ============================================================

export function useCapabilities() {
  const { user, permissions } = useAuth();
  const can = (key: PermissionKey): boolean => !!permissions[key];
  return { can, role: user?.role, ready: !!user };
}
