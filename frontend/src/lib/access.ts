// Feature F2 / FR-02 — Role-Based Access Control (Owner: Member 1)

import type { PermissionKey, User } from "@/types";
import { PAGE_PERMISSIONS, ROLES, roleLabel } from "@/lib/constants";

// ============================================================
// Access rules for app addresses. One place decides whether the
// current user may open a path and which HTTP-style status the
// page shows when they can't:
//   200 allowed · 401 not signed in · 403 signed in but not allowed
// (Unknown addresses fall through to Next's 404 page.)
// The backend enforces the same rules on every API call; this only
// decides what the browser shows.
// ============================================================

export type AccessStatus = 200 | 401 | 403;

export interface AccessResult {
  status: AccessStatus;
  /** Why the page was refused, in plain words. */
  reason?: string;
}

type Permissions = Partial<Record<PermissionKey, boolean>>;
type Rule = { prefix: string; allows: (user: User, perms: Permissions) => boolean; reason: string };


/** Role workspaces (each role's home), plus the few pages shared across roles. Most specific first. */
const ROLE_RULES: Rule[] = [
  {
    prefix: "/alerts",
    allows: (u, p) => !!p["courses.access"] && u.role !== "parent",
    reason: "Workload alerts are for students and staff who work with courses.",
  },
  {
    prefix: "/early-warning",
    allows: (u) => u.role !== "student" && u.role !== "parent",
    reason: "Early warning scores are for staff who support students.",
  },
  {
    prefix: "/instructor/grading",
    allows: (_u, p) => !!p["grading.grade"],
    reason: "The gradebook needs the grading permission.",
  },
  {
    prefix: "/support",
    allows: (_u, p) => !!p["support.access"],
    reason: "The helpdesk needs the support permission.",
  },
  {
    prefix: "/admin",
    allows: (u) => u.role === "admin" || u.role === "superadmin",
    reason: "The administration workspace is for administrators.",
  },
  ...ROLES.filter((r) => !["/admin", "/support"].includes(r.homeRoute) && !PAGE_PERMISSIONS.some(([prefix]) => prefix === r.homeRoute)).map(
    (r): Rule => ({
      prefix: r.homeRoute,
      allows: (u) => u.role === r.role,
      reason: `This is the ${roleLabel(r.role)} workspace.`,
    }),
  ),
];

const matches = (path: string, prefix: string) => path === prefix || path.startsWith(prefix + "/");

/** Decide what the user sees at `path`. */
export function checkAccess(path: string, user: User | null, perms: Permissions): AccessResult {
  if (!user) return { status: 401, reason: "Sign in to open this page." };

  const page = PAGE_PERMISSIONS.find(([prefix]) => matches(path, prefix));
  if (page && !perms[page[1]]) {
    return { status: 403, reason: `Your role (${user.roleName}) doesn't include the “${page[1]}” permission.` };
  }

  const rule = ROLE_RULES.find((r) => matches(path, r.prefix));
  if (rule && !rule.allows(user, perms)) return { status: 403, reason: rule.reason };

  return { status: 200 };
}

/** Only same-site paths are accepted as a post-sign-in destination (no open redirects). */
export function safeNextPath(raw: string | null): string | null {
  if (!raw || !raw.startsWith("/") || raw.startsWith("//") || raw.startsWith("/\\")) return null;
  return raw;
}
