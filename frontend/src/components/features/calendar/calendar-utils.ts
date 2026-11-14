// Feature F6 / FR-06 — Unified Deadline Calendar (Owner: Member 2)

import type { CalendarEvent, EventType } from "@/types";

// ============================================================
// Calendar module — consistent event-type colour system.
// assignment uses the course colour; every other type maps to
// a fixed palette token so the legend and the grid always match.
// ============================================================

export const TYPE_COLORS: Record<EventType, string> = {
  assignment: "#1A56DB", // brand (overridden by course colour on real events)
  quiz: "#8B5CF6", // purple
  exam: "#EF4444", // danger
  project_milestone: "#2563EB", // info
  presentation: "#F59E0B", // warning
  study_session: "#10B981", // success
};

export const TYPE_LABELS: Record<EventType, string> = {
  assignment: "Assignment",
  quiz: "Quiz",
  exam: "Examination",
  project_milestone: "Project milestone",
  presentation: "Presentation",
  study_session: "Study session",
};

/** Resolve the display colour for a calendar event. */
export function eventColor(ev: Pick<CalendarEvent, "type" | "courseColor">): string {
  return ev.type === "assignment" ? ev.courseColor : TYPE_COLORS[ev.type];
}

export const STATUS_LABELS: Record<NonNullable<CalendarEvent["status"]>, string> = {
  due_soon: "Due soon",
  upcoming: "Upcoming",
  overdue: "Overdue",
  submitted: "Submitted",
};

export const STATUS_TONES: Record<
  NonNullable<CalendarEvent["status"]>,
  "warning" | "info" | "danger" | "success"
> = {
  due_soon: "warning",
  upcoming: "info",
  overdue: "danger",
  submitted: "success",
};

/** Assignments render a link back to the assignment detail page. */
export function eventLink(ev: Pick<CalendarEvent, "id">): string | null {
  return ev.id.startsWith("ev-a") ? `/assignments/${ev.id.slice(5)}` : null;
}
