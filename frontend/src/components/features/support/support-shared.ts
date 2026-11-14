// Feature F28 / FR-28 — Support Tickets [extra feature, no owner in the team table]

import type { Role, SupportTicket } from "@/types";

// ============================================================
// W2-B — shared helpers for the Support / Helpdesk dashboard
// ============================================================

export type TicketCategory = SupportTicket["category"];
export type TicketStatus = SupportTicket["status"];

export const CATEGORY_LABELS: Record<TicketCategory, string> = {
  extension_dispute: "Extension dispute",
  login_problem: "Login problem",
  access_problem: "Access problem",
  grade_issue: "Grade issue",
  general: "General",
};

export const STATUS_LABELS: Record<TicketStatus, string> = {
  open: "Open",
  pending: "Pending",
  resolved: "Resolved",
  escalated: "Escalated",
};

export const TICKET_STATUSES = Object.keys(STATUS_LABELS) as TicketStatus[];

export const STATUS_TONES: Record<TicketStatus, "danger" | "warning" | "success" | "purple"> = {
  open: "danger",
  pending: "warning",
  resolved: "success",
  escalated: "purple",
};

/** Tone for role chips inside tickets / directory rows. */

export interface DirectoryUser {
  id: string;
  name: string;
  email: string;
  role: Role;
  department: string;
  status: "active" | "suspended";
}

