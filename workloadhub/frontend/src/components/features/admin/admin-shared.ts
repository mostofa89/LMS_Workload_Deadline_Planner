// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import { daysAgo } from "@/lib/time";
import type { Role } from "@/types";

// ============================================================
// W2-B — deterministic demo data for the System Administrator
// (users directory, growth series, health, terms, templates)
// ============================================================


export interface AdminUser {
  id: string;
  name: string;
  email: string;
  role: Role;
  department: string;
  status: "active" | "suspended";
  lastLogin: string;
}





/** Deterministic operations count per hour today (00:00–23:00). */





