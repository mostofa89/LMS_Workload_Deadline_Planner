"use client";

// Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)

import { useRouter } from "next/navigation";
import { format, parseISO } from "date-fns";
import { ChevronRight } from "lucide-react";
import type { Assignment } from "@/types";
import { PriorityBadge, StatusBadge } from "@/components/common/badges";
import { EmptyState } from "@/components/common/states";
import { ClipboardList } from "lucide-react";
import { Skeleton } from "@/components/ui/skeleton";

// ============================================================
// Course details · Assignments tab — all assignments for the
// course with due dates, marks, weightage and status badges.
// ============================================================

function statusTone(a: Assignment): "success" | "danger" | "warning" | "info" | "neutral" {
  if (a.status === "graded") return "success";
  if (a.status === "submitted") return "success";
  if (a.status === "overdue") return "danger";
  return "info";
}

function statusLabel(a: Assignment): string {
  if (a.status === "graded") return `Graded · ${a.grade ?? 0}/${a.maxMarks}`;
  if (a.status === "submitted") return "Submitted";
  if (a.status === "overdue") return "Overdue";
  return "Pending";
}

export function CourseAssignmentsTab({
  assignments,
  loading,
}: {
  assignments: Assignment[];
  loading: boolean;
}) {
  const router = useRouter();

  if (loading) {
    return (
      <div className="space-y-2.5">
        {Array.from({ length: 3 }).map((_, i) => (
          <div key={i} className="h-16 animate-pulse rounded-xl border border-border/70 bg-card" />
        ))}
      </div>
    );
  }

  if (assignments.length === 0) {
    return (
      <EmptyState
        icon={ClipboardList}
        title="No assignments yet"
        description="Assessments for this course have not been published. Check back after the next lecture."
      />
    );
  }

  const sorted = [...assignments].sort((a, b) => +parseISO(b.dueAt) - +parseISO(a.dueAt));

  return (
    <div className="space-y-2.5">
      {sorted.map((a) => (
        <button
          key={a.id}
          type="button"
          onClick={() => router.push(`/assignments/${a.id}`)}
          className="flex w-full flex-wrap items-center gap-3 rounded-xl border border-border/70 bg-card p-4 text-left shadow-card transition-all hover:shadow-card-hover"
        >
          <span
            className="h-8 w-1.5 shrink-0 rounded-full"
            style={{ background: a.courseColor }}
            aria-hidden="true"
          />
          <div className="min-w-0 flex-1">
            <p className="truncate text-[13px] font-medium text-foreground">{a.title}</p>
            <p className="mt-0.5 text-[11px] text-muted-foreground">
              {format(parseISO(a.dueAt), "EEE, MMM d · HH:mm")} · {a.estimatedHours}h estimated ·{" "}
              {a.weightage}% of final grade
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <span className="hidden rounded-md bg-muted px-2 py-0.5 text-[11px] font-medium text-muted-foreground sm:inline">
              {a.maxMarks} marks
            </span>
            <PriorityBadge priority={a.priority} />
            <StatusBadge tone={statusTone(a)}>{statusLabel(a)}</StatusBadge>
            <ChevronRight className="h-3.5 w-3.5 text-muted-foreground" aria-hidden="true" />
          </div>
        </button>
      ))}
    </div>
  );
}
