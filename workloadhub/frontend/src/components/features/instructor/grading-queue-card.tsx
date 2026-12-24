"use client";

// Feature F8 / FR-08 — Late Submission Policies (Owner: Member 2)

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { ChevronRight, FileText, Paperclip } from "lucide-react";
import { TableSkeleton } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { api } from "@/lib/api";
import { initialsOf, QueueStatusBadge, timeAgo, LateBadge } from "./instructor-shared";

// ============================================================
// Pending grading queue — top 5 submissions needing attention
// ============================================================

export function GradingQueueCard() {
  const queueQ = useQuery({ queryKey: ["grading-queue"], queryFn: () => api.getGradingQueue() });

  if (queueQ.isLoading) return <TableSkeleton rows={4} />;

  const items = (queueQ.data ?? []).slice(0, 5);

  return (
    <div className="flex flex-col">
      <div className="divide-y divide-border/60">
        {items.map((g) => (
          <div key={g.submissionId} className="flex items-center gap-3 py-2.5 first:pt-0 last:pb-0">
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-brand-soft text-[11px] font-semibold text-brand">
              {initialsOf(g.studentName)}
            </div>
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
                <p className="truncate text-[13px] font-medium text-foreground">{g.studentName}</p>
                {g.late && <LateBadge lateByHours={g.lateByHours} penalty={g.penalty} showHours />}
              </div>
              <p className="truncate text-[11px] text-muted-foreground">
                {g.assignmentTitle} · {g.courseCode}
              </p>
              <div className="mt-0.5 flex items-center gap-2 text-[11px] text-muted-foreground">
                <span className="inline-flex min-w-0 items-center gap-1">
                  <FileText className="h-3 w-3 shrink-0" />
                  <span className="max-w-[140px] truncate">{g.fileName}</span>
                </span>
                <span>·</span>
                <span>submitted {timeAgo(g.submittedAt)}</span>
              </div>
            </div>
            <div className="flex shrink-0 flex-col items-end gap-1">
              <QueueStatusBadge item={g} />
              <Button asChild size="sm" variant="outline" className="h-7 gap-1 px-2.5 text-xs">
                <Link href={`/instructor/grading?s=${g.submissionId}`}>
                  Grade
                  <ChevronRight className="h-3 w-3" />
                </Link>
              </Button>
            </div>
          </div>
        ))}
      </div>
      {items.length === 0 && (
        <div className="flex flex-col items-center gap-2 py-10 text-center">
          <Paperclip className="h-5 w-5 text-muted-foreground" />
          <p className="text-xs text-muted-foreground">No submissions in the queue — all caught up.</p>
        </div>
      )}
      <div className="mt-3 border-t border-border/60 pt-3 text-right">
        <Link href="/instructor/grading" className="text-xs font-medium text-brand hover:underline">
          Open full grading workspace →
        </Link>
      </div>
    </div>
  );
}
