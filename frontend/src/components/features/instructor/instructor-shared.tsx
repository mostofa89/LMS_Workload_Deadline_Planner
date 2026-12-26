"use client";

// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import { StatusBadge } from "@/components/common/badges";
import type { Assessment, GradingQueueItem } from "@/types";
import { Skeleton } from "@/components/ui/skeleton";
import type { LucideIcon } from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { useAuth } from "@/contexts/auth-context";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";

// ============================================================
// W1-E — shared helpers for Instructor / TA dashboards
// Deterministic formatting + badge mappings reused across the
// instructor dashboard, grading workspace and TA workspace.
// ============================================================

export const TA_ASSIGNED_FALLBACK = ["c1"];

/** Course ids the staff member may act on (TA: assigned courses only). */
export function assignedCourseIds(user: { courseIds?: string[] } | null, fallback: string[] = TA_ASSIGNED_FALLBACK): string[] {
  return user?.courseIds?.length ? user.courseIds : fallback;
}

/** Codes of the courses whose ids are in `assignedIds`. */
export function assignedCourseCodes(courses: { id: string; code: string }[] | undefined, assignedIds: string[]): Set<string> {
  return new Set((courses ?? []).filter((c) => assignedIds.includes(c.id)).map((c) => c.code));
}

export function greetingForHour(hour: number): string {
  if (hour < 12) return "Good morning";
  if (hour < 18) return "Good afternoon";
  return "Good evening";
}

export function fmtDate(value: string): string {
  return new Date(value).toLocaleDateString("en-US", { month: "short", day: "numeric" });
}

export function fmtDateTime(value: string): string {
  return new Date(value).toLocaleString("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}

export function timeAgo(value: string, now = new Date()): string {
  const diffMs = now.getTime() - new Date(value).getTime();
  const past = diffMs >= 0;
  const mins = Math.floor(Math.abs(diffMs) / 60000);
  if (mins < 1) return past ? "just now" : "moments";
  if (!past) {
    if (mins < 60) return `in ${mins}m`;
    const h = Math.floor(mins / 60);
    if (h < 24) return `in ${h}h`;
    return `in ${Math.floor(h / 24)}d`;
  }
  if (mins < 60) return `${mins}m ago`;
  const hours = Math.floor(mins / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  if (days < 7) return `${days}d ago`;
  return `${Math.floor(days / 7)}w ago`;
}

/** Whole days from start of today until the deadline (negative = overdue). */
export function daysUntil(value: string, now = new Date()): number {
  const start = new Date(now);
  start.setHours(0, 0, 0, 0);
  const target = new Date(value);
  target.setHours(0, 0, 0, 0);
  return Math.round((target.getTime() - start.getTime()) / 86400000);
}

export function dueLabel(value: string, now = new Date()): string {
  const d = daysUntil(value, now);
  if (d === 0) return "Due today";
  if (d === 1) return "Due tomorrow";
  if (d < 0) return `${Math.abs(d)}d overdue`;
  return `in ${d}d`;
}

/** Up to two initials for an avatar ("Dr. Jane Doe" -> "JD"). */
export function initialsOf(name: string): string {
  return name
    .replace(/^Dr\.\s*|^Prof\.\s*/, "")
    .trim()
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase() ?? "")
    .join("");
}

// ---------------- Badge mappings ----------------

const TYPE_META: Record<Assessment["type"], { tone: Parameters<typeof StatusBadge>[0]["tone"]; label: string }> = {
  assignment: { tone: "info", label: "Assignment" },
  quiz: { tone: "purple", label: "Quiz" },
  exam: { tone: "danger", label: "Exam" },
  project_milestone: { tone: "brand", label: "Milestone" },
  presentation: { tone: "warning", label: "Presentation" },
};

export function TypeBadge({ type }: { type: Assessment["type"] }) {
  const meta = TYPE_META[type];
  return <StatusBadge tone={meta.tone}>{meta.label}</StatusBadge>;
}

const ASSESSMENT_STATUS_META: Record<Assessment["status"], { tone: Parameters<typeof StatusBadge>[0]["tone"]; label: string }> = {
  published: { tone: "success", label: "Published" },
  scheduled: { tone: "info", label: "Scheduled" },
  draft: { tone: "warning", label: "Draft" },
  closed: { tone: "neutral", label: "Closed" },
};

export function AssessmentStatusBadge({ status }: { status: Assessment["status"] }) {
  const meta = ASSESSMENT_STATUS_META[status];
  return <StatusBadge tone={meta.tone}>{meta.label}</StatusBadge>;
}

/**
 * Queue status semantics:
 * - "ungraded"        → awaiting grading
 * - "draft" | "graded" → saved draft (marks entered, not yet approved/published)
 * - "approved"        → published grade
 */
export type QueueViewStatus = "ungraded" | "draft" | "approved";

export function queueViewStatus(item: Pick<GradingQueueItem, "status">): QueueViewStatus {
  if (item.status === "approved") return "approved";
  if (item.status === "ungraded") return "ungraded";
  return "draft";
}

export function QueueStatusBadge({ item }: { item: Pick<GradingQueueItem, "status"> }) {
  const view = queueViewStatus(item);
  if (view === "approved") return <StatusBadge tone="success">Approved</StatusBadge>;
  if (view === "draft") return <StatusBadge tone="info">Draft</StatusBadge>;
  return <StatusBadge tone="warning">Ungraded</StatusBadge>;
}

/** Adjusted maximum marks after late penalty. */
export function adjustedMax(item: Pick<GradingQueueItem, "maxMarks" | "penalty" | "late">): number {
  if (item.late && item.penalty) return Math.round(item.maxMarks * (1 - item.penalty / 100));
  return item.maxMarks;
}

// ---- recent-activity timeline (instructor and TA dashboards)

export interface TimelineEntry<K extends string> {
  id: string;
  icon: K;
  title: string;
  course?: string;
  at: string;
}

export function ActivitySkeleton() {
  return (
    <div className="space-y-3">
      {Array.from({ length: 5 }).map((_, i) => (
        <div key={i} className="flex items-center gap-3">
          <Skeleton className="h-7 w-7 rounded-lg" />
          <div className="flex-1 space-y-1.5">
            <Skeleton className="h-3 w-3/4" />
            <Skeleton className="h-2.5 w-20" />
          </div>
        </div>
      ))}
    </div>
  );
}

export function ActivityTimeline<K extends string>({
  entries, icons, styles, className,
}: {
  entries: TimelineEntry<K>[];
  icons: Record<K, LucideIcon>;
  styles: Record<string, string>;
  className: string;
}) {
  return (
    <ol className={className}>
      {entries.map((e) => {
        const Icon: LucideIcon = icons[e.icon];
        return (
          <li key={e.id} className="relative">
            <span className={`absolute -left-[26px] flex h-5.5 w-5.5 items-center justify-center rounded-full border border-border/60 ${styles[e.icon]}`}>
              <Icon className="h-3 w-3" />
            </span>
            <p className="text-xs leading-relaxed text-foreground">{e.title}</p>
            <p className="mt-0.5 flex items-center gap-1.5 text-[10px] text-muted-foreground">
              {e.course && (
                <>
                  <span className="rounded bg-muted px-1 py-px font-medium">{e.course}</span>
                  <span>·</span>
                </>
              )}
              <span>{timeAgo(e.at)}</span>
            </p>
          </li>
        );
      })}
    </ol>
  );
}

const FALLBACK_INSTRUCTOR = "Dr. Elias Whitfield";

/** The signed-in instructor's name (the demo instructor for other roles). */
export function instructorNameOf(user: { role: string; name?: string } | null): string {
  return user?.role === "instructor" && user.name ? user.name : FALLBACK_INSTRUCTOR;
}

// ---- course cards (instructor course overview and TA course card)

/** Small icon + value + label tile. */
export function MiniStat({ icon: Icon, value, label, valueClassName = "text-foreground" }: { icon: LucideIcon; value: React.ReactNode; label: string; valueClassName?: string }) {
  return (
    <div className="rounded-lg bg-muted/60 px-2 py-2">
      <Icon className="mx-auto h-3.5 w-3.5 text-muted-foreground" />
      <p className={`mt-1 text-sm font-semibold ${valueClassName}`}>{value}</p>
      <p className="text-[10px] uppercase tracking-wide text-muted-foreground">{label}</p>
    </div>
  );
}

/** "<label> … NN%" with a progress bar in the course colour. */
export function ProgressRow({ label, value, color, className }: { label: string; value: number; color: string; className: string }) {
  return (
    <div className={className}>
      <div className="flex items-center justify-between text-xs">
        <span className="text-muted-foreground">{label}</span>
        <span className="font-medium text-foreground">{value}%</span>
      </div>
      <div className="mt-1.5 h-2 overflow-hidden rounded-full bg-muted">
        <div className="h-full rounded-full transition-all duration-700" style={{ width: `${value}%`, backgroundColor: color }} />
      </div>
    </div>
  );
}

/** The signed-in TA (or instructor), the ids of their assigned courses and the course list query. */
export function useAssignedCourses() {
  const { user } = useAuth();
  const assignedIds = assignedCourseIds(user);
  const coursesQ = useQuery({ queryKey: ["courses"], queryFn: () => api.getCourses() });
  return { user, assignedIds, coursesQ };
}

/** Red "LATE" chip; the tooltip gives hours late and the penalty. */
export function LateBadge({ lateByHours, penalty, showHours = false }: { lateByHours?: number; penalty?: number; showHours?: boolean }) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span className="inline-flex items-center rounded-full bg-danger-soft px-1.5 py-0.5 text-[10px] font-medium text-danger">
          {showHours ? `LATE ${lateByHours}h` : "LATE"}
        </span>
      </TooltipTrigger>
      <TooltipContent>
        {lateByHours}h late · -{penalty}% penalty
      </TooltipContent>
    </Tooltip>
  );
}
