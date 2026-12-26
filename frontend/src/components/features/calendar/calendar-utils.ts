// Feature F6 / FR-06 — Unified Deadline Calendar (Owner: Member 2)

import type { CalendarEvent, EventType, Role } from "@/types";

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
export function eventLink(
  ev: Pick<CalendarEvent, "id">,
  role: Role | undefined
): string | null {
  if (!role || role === "parent") {
    return null;
  }

  let assignmentId: string;

  if (ev.id.startsWith("a-")) {
    assignmentId = ev.id.slice(2);
  } else if (ev.id.startsWith("ev-a-")) {
    assignmentId = ev.id.slice(5);
  } else {
    return null;
  }

  if (!/^[a-zA-Z0-9_-]+$/.test(assignmentId)) {
    return null;
  }

  return `/calendar/assessment/${encodeURIComponent(assignmentId)}`;
}



export interface CalendarFilters {
  courseId: string;
  type: string;
  status: "all" | NonNullable<CalendarEvent["status"]>;
}

export function filterCalendarEvents(
  events: CalendarEvent[],
  filters: CalendarFilters
): CalendarEvent[] {
  return events.filter((event) => {
    const matchesCourse =
      filters.courseId === "all" ||
      event.courseId === filters.courseId;

    const matchesType =
      filters.type === "all" ||
      event.type === filters.type;

    const matchesStatus =
      filters.status === "all" ||
      (event.status ?? "upcoming") === filters.status;

    return (
      matchesCourse &&
      matchesType &&
      matchesStatus
    );
  });
}




export function eventHint(
  event: Pick<CalendarEvent, "type">
): string {
  switch (event.type) {
    case "project_milestone":
      return "This is a project deadline. It cannot be rescheduled here.";

    case "exam":
      return "This examination follows the published schedule.";

    case "study_session":
      return "This event represents personal study time.";

    default:
      return "This deadline cannot be rescheduled here.";
  }
}











export function canEditPersonalCalendar(
  role: Role | undefined,
  hasPlannerAccess: boolean
): boolean {
  return role === "student" && hasPlannerAccess;
}

export function calendarQueryKey(
  resource: "calendar-events" | "courses" | "assessments",
  userId: string,
  role: Role
) {
  return [resource, userId, role] as const;
}