// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import type { Course } from "@/types";

/** Enrollment-weighted average course performance across the department. */
export function weightedPerformance(courses: Course[]): number {
  const students = courses.reduce((s, c) => s + c.enrolledStudents, 0) || 1;
  return courses.reduce((s, c) => s + c.performanceScore * c.enrolledStudents, 0) / students;
}

/** Department workload score: 80% weighted performance + 20% average attendance (0–100). */
export function departmentWorkloadScore(courses: Course[]): number {
  const avgAttendance = courses.length
    ? courses.reduce((s, c) => s + c.attendance, 0) / courses.length
    : 0;
  return Math.round(0.8 * weightedPerformance(courses) + 0.2 * avgAttendance);
}

/** "Dr. Elias Whitfield" → "E. Whitfield" for dense chart axes. */
export function shortName(full: string): string {
  const parts = full.replace(/^Dr\.\s*|^Prof\.\s*/, "").split(" ").filter(Boolean);
  if (parts.length < 2) return parts[0] ?? full;
  return `${parts[0][0]}. ${parts[parts.length - 1]}`;
}
