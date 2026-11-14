"use client";

// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { ChevronRight } from "lucide-react";
import { EmptyState } from "@/components/common/states";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { initialsOf, QueueStatusBadge, timeAgo, assignedCourseCodes, useAssignedCourses } from "@/components/features/instructor/instructor-shared";

// ============================================================
// TA — compact grading queue for assigned sections with a
// shortcut into the full grading workspace.
// ============================================================

export function TaGradingCompact() {
  const { assignedIds, coursesQ } = useAssignedCourses();

  const queueQ = useQuery({ queryKey: ["grading-queue"], queryFn: () => api.getGradingQueue() });

  if (queueQ.isLoading || coursesQ.isLoading) {
    return (
      <div className="space-y-3">
        {Array.from({ length: 3 }).map((_, i) => (
          <Skeleton key={i} className="h-14 rounded-lg" />
        ))}
      </div>
    );
  }

  const assignedCodes = assignedCourseCodes(coursesQ.data, assignedIds);
  const items = (queueQ.data ?? [])
    .filter((g) => assignedCodes.has(g.courseCode))
    .sort((a, b) => new Date(a.submittedAt).getTime() - new Date(b.submittedAt).getTime());

  if (items.length === 0) {
    return <EmptyState icon={ChevronRight} title="Queue is clear" description="No submissions waiting in your assigned sections." className="py-8" />;
  }

  return (
    <div className="space-y-2">
      {items.map((g) => (
        <Link
          key={g.submissionId}
          href={`/instructor/grading?s=${g.submissionId}`}
          className="flex items-center gap-2.5 rounded-lg border border-border/60 bg-card p-2.5 transition-all hover:border-brand/40 hover:shadow-card-hover"
        >
          <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-brand-soft text-[11px] font-semibold text-brand">
            {initialsOf(g.studentName)}
          </div>
          <div className="min-w-0 flex-1">
            <p className="truncate text-[13px] font-medium text-foreground">{g.studentName}</p>
            <p className="truncate text-[11px] text-muted-foreground">{g.assignmentTitle}</p>
          </div>
          <div className="flex shrink-0 flex-col items-end gap-1">
            <QueueStatusBadge item={g} />
            <span className="text-[10px] text-muted-foreground">{timeAgo(g.submittedAt)}</span>
          </div>
        </Link>
      ))}
      <div className="pt-1 text-right">
        <Link href="/instructor/grading" className="text-xs font-medium text-brand hover:underline">
          Open gradebook →
        </Link>
      </div>
    </div>
  );
}
