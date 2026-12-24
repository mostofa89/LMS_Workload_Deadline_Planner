"use client";

// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
// Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]

import { StatusBadge } from "@/components/common/badges";
import type { Exam } from "@/types";
import { fmtDate } from "@/components/features/instructor/instructor-shared";

// ============================================================
// W2-B — shared helpers for the Exam Controller / Registrar
// ============================================================

const EXAM_STATUS_META: Record<Exam["status"], { tone: Parameters<typeof StatusBadge>[0]["tone"]; label: string }> = {
  scheduled: { tone: "info", label: "Scheduled" },
  published: { tone: "success", label: "Published" },
  draft: { tone: "warning", label: "Draft" },
  clash: { tone: "danger", label: "Clash" },
};

export function ExamStatusBadge({ status }: { status: Exam["status"] }) {
  const meta = EXAM_STATUS_META[status];
  return <StatusBadge tone={meta.tone}>{meta.label}</StatusBadge>;
}

/** "2h 30m" style duration label. */
export function durationLabel(minutes: number): string {
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return h ? (m ? `${h}h ${m}m` : `${h}h`) : `${m}m`;
}

/** Exam chip label used across grid & tables. */
export function examDateLabel(exam: Exam): string {
  return `${fmtDate(exam.date)} · ${exam.startTime}`;
}

/** Canonical room list for selects and the schedule grid. */
export const EXAM_ROOMS = ["Hall A", "Hall B", "Hall C", "Auditorium 2", "Lab 4", "Security Lab 2"] as const;

/** Deterministic room accent for grid chips. */
export const ROOM_COLORS: Record<string, string> = {
  "Hall A": "#1A56DB",
  "Hall B": "#2563EB",
  "Hall C": "#0EA5E9",
  "Auditorium 2": "#8B5CF6",
  "Lab 4": "#F59E0B",
  "Security Lab 2": "#10B981",
};
