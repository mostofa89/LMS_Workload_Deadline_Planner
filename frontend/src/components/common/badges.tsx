"use client";

// Shared — used by several features (not tied to one of F1–F25)

import { cn } from "@/lib/utils";
import type { Priority, Role, WorkloadStatus } from "@/types";

export type BadgeTone = "success" | "warning" | "danger" | "info" | "brand" | "purple" | "neutral";

/** Soft badge tone per role, used wherever a role is shown as a badge. */
export const ROLE_TONES: Record<Role, BadgeTone> = {
  student: "neutral",
  instructor: "brand",
  teaching_assistant: "info",
  coordinator: "purple",
  department_head: "warning",
  advisor: "success",
  parent: "neutral",
  exam_controller: "info",
  registrar: "info",
  admin: "danger",
  superadmin: "danger",
  support: "brand",
};

// ============================================================
// Status / severity / priority badge system — soft background
// chips with a leading dot, consistent across every module.
// ============================================================

export function StatusBadge({
  tone, children, className, dot = true,
}: {
  tone: BadgeTone;
  children: React.ReactNode;
  className?: string;
  dot?: boolean;
}) {
  const tones: Record<string, string> = {
    success: "bg-success-soft text-success",
    warning: "bg-warning-soft text-warning",
    danger: "bg-danger-soft text-danger",
    info: "bg-info-soft text-info",
    brand: "bg-brand-soft text-brand",
    purple: "bg-purple-soft text-purple",
    neutral: "bg-muted text-muted-foreground",
  };
  const dots: Record<string, string> = {
    success: "bg-success", warning: "bg-warning", danger: "bg-danger",
    info: "bg-info", brand: "bg-brand", purple: "bg-purple", neutral: "bg-muted-foreground/40",
  };
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[11px] font-medium whitespace-nowrap",
        tones[tone], className,
      )}
    >
      {dot && <span className={cn("h-1.5 w-1.5 rounded-full", dots[tone])} />}
      {children}
    </span>
  );
}

const PRIORITY_TONES: Record<Priority, { tone: Parameters<typeof StatusBadge>[0]["tone"]; label: string }> = {
  critical: { tone: "danger", label: "Critical" },
  high: { tone: "warning", label: "High" },
  medium: { tone: "info", label: "Medium" },
  low: { tone: "neutral", label: "Low" },
};

export function PriorityBadge({ priority, className }: { priority: Priority; className?: string }) {
  const p = PRIORITY_TONES[priority];
  return <StatusBadge tone={p.tone} className={className}>{p.label}</StatusBadge>;
}

const WORKLOAD_TONES: Record<WorkloadStatus, { tone: Parameters<typeof StatusBadge>[0]["tone"]; label: string }> = {
  light: { tone: "success", label: "Light" },
  moderate: { tone: "info", label: "Moderate" },
  heavy: { tone: "warning", label: "Heavy" },
  overloaded: { tone: "danger", label: "Overloaded" },
};

export function WorkloadBadge({ status, className }: { status: WorkloadStatus; className?: string }) {
  const w = WORKLOAD_TONES[status];
  return <StatusBadge tone={w.tone} className={className}>{w.label}</StatusBadge>;
}

export function SeverityBadge({ severity, className }: { severity: "critical" | "high" | "medium" | "low"; className?: string }) {
  return <PriorityBadge priority={severity} className={className} />;
}

/** Left-accent severity strip used in alert panels (risk-report style) */
export function SeverityCard({
  severity, children, className,
}: {
  severity: "critical" | "high" | "medium" | "low";
  children: React.ReactNode;
  className?: string;
}) {
  const accents = { critical: "border-l-danger", high: "border-l-warning", medium: "border-l-info", low: "border-l-success" };
  return (
    <div className={cn("rounded-lg border border-border/70 border-l-4 bg-card p-4 shadow-card", accents[severity], className)}>
      {children}
    </div>
  );
}
