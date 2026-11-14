"use client";

// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import { api } from "@/lib/api";

// ============================================================
// W2-B — shared types/helpers for the Parent (Family Portal)
// ============================================================

export type ParentSummary = Awaited<ReturnType<typeof api.getParentSummary>>;
export type ParentDeadline = ParentSummary["upcomingDeadlines"][number];
export type ParentCourseProgress = ParentSummary["courseProgress"][number];

/** Term labels for the last 6 GPA data points, ending at the current term. */
export const GPA_TERMS = ["Spr 2024", "Fall 2024", "Spr 2025", "Fall 2025", "Spr 2026", "Fall 2026"];

export function gpaTrendData(trend: number[]): { term: string; gpa: number }[] {
  return GPA_TERMS.map((term, i) => ({ term, gpa: trend[i] ?? trend[trend.length - 1] ?? 0 }));
}

/** Percent change of the latest GPA vs the previous term (for the KPI delta chip). */
export function gpaDeltaPercent(trend: number[]): number {
  if (trend.length < 2) return 0;
  const prev = trend[trend.length - 2];
  const last = trend[trend.length - 1];
  if (!prev) return 0;
  return Math.round(((last - prev) / prev) * 1000) / 10;
}
