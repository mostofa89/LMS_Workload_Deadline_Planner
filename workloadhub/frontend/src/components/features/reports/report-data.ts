import type {
  Assignment, Course, ExtensionRequest, GradingQueueItem, InstructorWorkload,
  ReportDefinition, Role, StudentRisk,
} from "@/types";
import { daysAgo } from "@/lib/time";

// ============================================================
// Feature F23 / FR-23 — Report Export (Owner: Member 4). Reports module data layer.
// Deterministic dataset generator per report type: every row is
// derived from API-fetched datasets (passed in as a ReportBundle)
// with fixed math (no Math.random), so previews are stable.
// ============================================================

/** The datasets a report may draw from — all fetched from the FastAPI backend. */
export type ReportTypeId =
  | "student_workload"
  | "course_deadline"
  | "extension_history"
  | "late_submission"
  | "at_risk"
  | "department_workload"
  | "student_progress"; // F23: one advisee / linked student

export const REPORT_TYPES: (ReportDefinition & { typeId: ReportTypeId; studentScoped: boolean })[] = [
  {
    id: "rpt-student-workload", typeId: "student_workload", studentScoped: true,
    name: "Student Workload Report",
    description: "Assigned vs logged study hours per student, weekly utilization.",
    icon: "UserRound", audience: ["instructor", "coordinator", "department_head", "registrar", "admin"],
  },
  {
    id: "rpt-course-deadline", typeId: "course_deadline", studentScoped: false,
    name: "Course Deadline Report",
    description: "Published deadlines, submission counts and estimated effort.",
    icon: "CalendarClock", audience: ["instructor", "coordinator", "department_head", "registrar", "admin"],
  },
  {
    id: "rpt-extension-history", typeId: "extension_history", studentScoped: true,
    name: "Extension History",
    description: "All extension requests with decisions, granted days and reviewers.",
    icon: "FileClock", audience: ["instructor", "coordinator", "department_head", "admin"],
  },
  {
    id: "rpt-late-submission", typeId: "late_submission", studentScoped: false,
    name: "Late Submission Report",
    description: "Late windows, hours overdue and penalties applied per submission.",
    icon: "AlarmClockOff", audience: ["instructor", "coordinator", "department_head", "registrar", "admin"],
  },
  {
    id: "rpt-at-risk", typeId: "at_risk", studentScoped: true,
    name: "At-Risk Student Report",
    description: "Flagged students with risk scores, missed deadlines and interventions.",
    icon: "ShieldAlert", audience: ["instructor", "coordinator", "department_head", "advisor", "admin"],
  },
  {
    id: "rpt-department-workload", typeId: "department_workload", studentScoped: false,
    name: "Department Workload Report",
    description: "Faculty teaching load, grading backlog and student reach.",
    icon: "Building2", audience: ["department_head", "coordinator", "admin"],
  },
  {
    // F23: Academic Advisors (advisees who allow detail) and Parents/Guardians (linked student,
    // permitted fields only — never study logs) export one student's progress.
    id: "rpt-student-progress", typeId: "student_progress", studentScoped: true,
    name: "Student Progress Report",
    description: "One student's deadlines, submission status and (for advisors) estimated vs logged hours.",
    icon: "GraduationCap", audience: ["advisor", "parent"],
  },
];

// ---------------- Filters ----------------

export interface ReportFilters {
  from: string; // yyyy-mm-dd
  to: string; // yyyy-mm-dd
  course: string; // course id | "all"
  department: string; // department name | "all"
  student: string; // student id | "all"
  format: "pdf" | "excel";
}

/** Semester-aligned default range: weeks 1 through the end of term. */
export function defaultDateRange(): ReportFilters["from" | "to"][] {
  const now = new Date();
  const from = new Date(now);
  from.setDate(from.getDate() - 56); // 8 teaching weeks elapsed
  const to = new Date(now);
  to.setDate(to.getDate() + 49); // 7 weeks remaining in a 15-week term
  return [from.toISOString().slice(0, 10), to.toISOString().slice(0, 10)];
}

/** Department filter options, derived from the live course catalogue. */
export function fileBaseName(typeId: ReportTypeId): string {
  return REPORT_TYPES.find((t) => t.typeId === typeId)?.name.toLowerCase().replace(/\s+/g, "-") ?? typeId;
}

/** Reports visible to a role (by audience), respecting report_export permission gating upstream. */
export function reportsForRole(role: Role) {
  return REPORT_TYPES.filter((t) => t.audience.includes(role));
}
