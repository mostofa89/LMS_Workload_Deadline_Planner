// Feature F14 / FR-14 — Smart Study Planner (Owner: Member 3)

// ============================================================
// Workload Planner — shared helpers (dates, workload scaling)
// Deterministic only: no Math.random in render paths.
// ============================================================

import type { Course, PlannerPreferences, WorkloadStatus } from "@/types";
import { COURSE_COLORS } from "@/lib/constants";

/** Accent color for a course code chip — resolved from the live
 *  course catalogue (FastAPI data); falls back to a stable palette
 *  entry so a unknown code still renders deterministically. */
export function courseColor(code: string, courses: Course[] = []): string {
  const hit = courses.find((c) => c.code === code)?.color;
  if (hit) return hit;
  let hash = 0;
  for (let i = 0; i < code.length; i++) hash = (hash * 31 + code.charCodeAt(i)) >>> 0;
  return COURSE_COLORS[hash % COURSE_COLORS.length];
}

/** Default planner preferences (client-side UI defaults). */
export const DEFAULT_PLANNER_PREFERENCES: PlannerPreferences = {
  availableHoursPerDay: 5,
  preferredStudyTime: "morning",
  dailyMaxHours: 7,
  priorityCourseIds: ["c1", "c4"],
  difficultyPreference: "deadline_order",
};

export const DAY_LABELS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"] as const;
export const DAY_SHORT = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"] as const;

export function dayKey(d: Date | string): string {
  const date = typeof d === "string" ? new Date(d) : d;
  const y = date.getFullYear();
  const m = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

/** Monday (00:00) of the week containing `d` */
export function startOfWeek(d: Date | string): Date {
  const date = typeof d === "string" ? new Date(d) : new Date(d.getTime());
  date.setHours(0, 0, 0, 0);
  const shift = (date.getDay() + 6) % 7; // Mon=0..Sun=6
  date.setDate(date.getDate() - shift);
  return date;
}

export function fmtDate(d: Date | string): string {
  const date = typeof d === "string" ? new Date(d) : d;
  return date.toLocaleDateString("en-US", { month: "short", day: "numeric" });
}

export function fmtDateFull(d: Date | string): string {
  const date = typeof d === "string" ? new Date(d) : d;
  return date.toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" });
}

export function fmtDateTime(d: Date | string): string {
  const date = typeof d === "string" ? new Date(d) : d;
  return date.toLocaleString("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}

export function timeAgo(iso: string): string {
  const diff = Date.now() - new Date(iso).getTime();
  const mins = Math.max(1, Math.round(diff / 60000));
  if (mins < 60) return `${mins}m ago`;
  const hours = Math.round(mins / 60);
  if (hours < 24) return `${hours}h ago`;
  return `${Math.round(hours / 24)}d ago`;
}

/** Duration in hours between "HH:MM" strings (min 0.25) */
export function blockHours(start: string, end: string): number {
  const [sh, sm] = start.split(":").map(Number);
  const [eh, em] = end.split(":").map(Number);
  const mins = eh * 60 + em - (sh * 60 + sm);
  return Math.max(0.25, Math.round((mins / 60) * 10) / 10);
}

export function fmtHour(h: number): string {
  return `${Number.isInteger(h) ? h : h.toFixed(1)}h`;
}

/** Weekly total → workload status (thresholds from spec 8.1) */
export function weeklyStatus(totalHours: number): WorkloadStatus {
  if (totalHours < 15) return "light";
  if (totalHours < 25) return "moderate";
  if (totalHours < 32) return "heavy";
  return "overloaded";
}

/** Heatmap level colors — pastel fill + strong accent per level */
export const LEVEL_COLORS: Record<WorkloadStatus, { fill: string; accent: string; label: string }> = {
  light: { fill: "#DCFCE7", accent: "#10B981", label: "Light" },
  moderate: { fill: "#FEF3C7", accent: "#F59E0B", label: "Moderate" },
  heavy: { fill: "#FFEDD5", accent: "#F97316", label: "Heavy" },
  overloaded: { fill: "#FEE2E2", accent: "#EF4444", label: "Overloaded" },
};

/** rgba(accent, alpha) where alpha scales with hours/maxHours */
export function cellColor(level: WorkloadStatus, hours: number, maxHours: number): string {
  const { accent } = LEVEL_COLORS[level];
  const t = maxHours > 0 ? Math.min(1, hours / maxHours) : 0;
  const alpha = 0.14 + 0.58 * t;
  const hex = accent.replace("#", "");
  const r = parseInt(hex.slice(0, 2), 16);
  const g = parseInt(hex.slice(2, 4), 16);
  const b = parseInt(hex.slice(4, 6), 16);
  return `rgba(${r}, ${g}, ${b}, ${alpha.toFixed(2)})`;
}

/** "09:00" → 9; "14:30" → 14.5 */
export function hmToHours(hm: string): number {
  const [h, m] = hm.split(":").map(Number);
  return h + m / 60;
}

export function hoursToHM(h: number): string {
  const hh = Math.floor(h);
  const mm = Math.round((h - hh) * 60);
  return `${String(hh).padStart(2, "0")}:${String(mm).padStart(2, "0")}`;
}

/** Monday..Sunday of the current week, as local dates. */
export function daysOfThisWeek(): Date[] {
  const monday = startOfWeek(new Date());
  return Array.from({ length: 7 }, (_, i) => {
    const d = new Date(monday);
    d.setDate(d.getDate() + i);
    return d;
  });
}
