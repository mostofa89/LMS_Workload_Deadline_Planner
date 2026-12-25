"use client";

// Feature F5 / FR-05 — Assessment and Deadline Creation (Owner: Member 2)

import type { LucideIcon } from "lucide-react";
import {
  AlertTriangle,
  BookOpen,
  CalendarClock,
  ClipboardList,
  GraduationCap,
  HelpCircle,
  KanbanSquare,
  Presentation,
} from "lucide-react";
import { StatusBadge } from "@/components/common/badges";
import type { Assignment, AssignmentStatus, Difficulty } from "@/types";
import { motion } from "framer-motion";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";

// ============================================================
// Assignments module — shared helpers, badges & skeletons
// ============================================================

export type AssignmentTypeMeta = {
  icon: LucideIcon;
  label: string;
  chip: string; // icon tile classes
};

export function assignmentTypeMeta(type: Assignment["type"]): AssignmentTypeMeta {
  switch (type) {
    case "quiz":
      return { icon: HelpCircle, label: "Quiz", chip: "bg-info-soft text-info" };
    case "exam":
      return { icon: GraduationCap, label: "Exam", chip: "bg-danger-soft text-danger" };
    case "project_milestone":
      return { icon: KanbanSquare, label: "Project Milestone", chip: "bg-purple-soft text-purple" };
    case "presentation":
      return { icon: Presentation, label: "Presentation", chip: "bg-warning-soft text-warning" };
    case "study_session":
      return { icon: BookOpen, label: "Study Session", chip: "bg-brand-soft text-brand" };
    default:
      return { icon: ClipboardList, label: "Assignment", chip: "bg-brand-soft text-brand" };
  }
}

// ---------- difficulty ----------

const DIFFICULTY_TONES: Record<Difficulty, { tone: Parameters<typeof StatusBadge>[0]["tone"]; label: string }> = {
  easy: { tone: "success", label: "Easy" },
  moderate: { tone: "info", label: "Moderate" },
  hard: { tone: "warning", label: "Hard" },
  expert: { tone: "purple", label: "Expert" },
};

export function DifficultyBadge({ difficulty, className }: { difficulty: Difficulty; className?: string }) {
  const d = DIFFICULTY_TONES[difficulty];
  return (
    <StatusBadge tone={d.tone} className={className}>
      {d.label}
    </StatusBadge>
  );
}

// ---------- status ----------

export function AssignmentStatusBadge({
  status, grade, maxMarks, className,
}: {
  status: AssignmentStatus;
  grade?: number;
  maxMarks?: number;
  className?: string;
}) {
  if (status === "graded" && grade !== undefined && maxMarks) {
    return (
      <StatusBadge tone="success" className={className}>
        {grade}/{maxMarks}
      </StatusBadge>
    );
  }
  const map: Record<AssignmentStatus, { tone: Parameters<typeof StatusBadge>[0]["tone"]; label: string }> = {
    pending: { tone: "warning", label: "Due Soon" },
    submitted: { tone: "info", label: "Submitted" },
    graded: { tone: "success", label: "Graded" },
    overdue: { tone: "danger", label: "Overdue" },
  };
  const s = map[status];
  return (
    <StatusBadge tone={s.tone} className={className}>
      {s.label}
    </StatusBadge>
  );
}

// ---------- dates ----------

export function formatDate(value: string): string {
  return new Date(value).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
}

export function formatDateTime(value: string): string {
  const d = new Date(value);
  return `${d.toLocaleDateString("en-US", { month: "short", day: "numeric" })}, ${d.toLocaleTimeString("en-US", { hour: "2-digit", minute: "2-digit", hour12: false })}`;
}

export function formatRelative(value: string): string {
  const diffMs = Date.now() - new Date(value).getTime();
  const abs = Math.abs(diffMs);
  const mins = Math.round(abs / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins} min${mins === 1 ? "" : "s"} ${diffMs >= 0 ? "ago" : "from now"}`;
  const hours = Math.round(abs / 3600000);
  if (hours < 24) return `${hours} hour${hours === 1 ? "" : "s"} ${diffMs >= 0 ? "ago" : "from now"}`;
  const days = Math.round(abs / 86400000);
  if (days < 30) return `${days} day${days === 1 ? "" : "s"} ${diffMs >= 0 ? "ago" : "from now"}`;
  return formatDate(value);
}

// ---------- due chip ----------

export type DueChip = {
  label: string;
  tone: "danger" | "warning" | "neutral" | "brand";
  icon: LucideIcon;
};

const CHIP_TONES: Record<DueChip["tone"], string> = {
  danger: "bg-danger-soft text-danger",
  warning: "bg-warning-soft text-warning",
  neutral: "bg-muted text-muted-foreground",
  brand: "bg-brand-soft text-brand",
};

export function DueChip({ chip, className }: { chip: DueChip; className?: string }) {
  const Icon = chip.icon;
  return (
    <span className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium whitespace-nowrap ${CHIP_TONES[chip.tone]} ${className ?? ""}`}>
      <Icon className="h-3 w-3" />
      {chip.label}
    </span>
  );
}

export function computeDueChip(assignment: Assignment): DueChip {
  const now = Date.now();
  const due = new Date(assignment.dueAt).getTime();
  const diffMs = due - now;
  const hours = Math.floor(Math.abs(diffMs) / 3600000);
  const days = Math.floor(hours / 24);

  if (assignment.status === "overdue" || diffMs < 0) {
    return {
      label: days >= 1 ? `Overdue by ${days}d ${hours % 24}h` : `Overdue by ${hours}h`,
      tone: "danger",
      icon: AlertTriangle,
    };
  }
  if (assignment.status === "pending") {
    if (hours < 48) {
      return { label: hours < 24 ? `Due in ${hours}h` : "Due within 48h", tone: "warning", icon: CalendarClock };
    }
    return { label: `Due in ${days} days`, tone: "brand", icon: CalendarClock };
  }
  // submitted / graded — muted "closed" chip
  return { label: `Closed ${formatRelative(assignment.dueAt)}`, tone: "neutral", icon: CalendarClock };
}

// ---------- skeletons ----------

export function AssignmentCardSkeleton() {
  return (
    <div className="rounded-xl border border-border/70 bg-card p-4 shadow-card">
      <div className="h-1.5 w-full rounded-full bg-muted" />
      <div className="mt-4 flex items-start justify-between gap-2">
        <div className="h-9 w-9 rounded-lg bg-muted" />
        <div className="h-5 w-20 rounded-full bg-muted" />
      </div>
      <div className="mt-3 space-y-2">
        <div className="h-4 w-3/4 rounded bg-muted" />
        <div className="h-3 w-1/2 rounded bg-muted" />
        <div className="h-3 w-2/5 rounded bg-muted" />
      </div>
      <div className="mt-4 flex gap-1.5">
        <div className="h-5 w-16 rounded-full bg-muted" />
        <div className="h-5 w-16 rounded-full bg-muted" />
        <div className="h-5 w-20 rounded-full bg-muted" />
      </div>
    </div>
  );
}

/** A card section that fades in (`delay` staggers sections). */
export function CardSection({ label, delay, children }: { label: string; delay?: number; children: React.ReactNode }) {
  return (
    <motion.section
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      transition={delay === undefined ? { duration: 0.3 } : { duration: 0.3, delay }}
      className="rounded-xl border border-border/70 bg-card p-5 shadow-card"
      aria-label={label}
    >
      {children}
    </motion.section>
  );
}

/** The assignment with this id plus the caller's submissions. */
export function useAssignment(id: string) {
  const { data: assignment, isLoading } = useQuery({ queryKey: ["assignment", id], queryFn: () => api.getAssignment(id) });
  const { data: submissions, isLoading: subsLoading } = useQuery({ queryKey: ["submissions"], queryFn: () => api.getSubmissions() });
  return { assignment, isLoading, submissions, subsLoading };
}
