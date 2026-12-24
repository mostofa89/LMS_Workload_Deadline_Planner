"use client";

// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import { useMemo } from "react";
import type { ColumnDef } from "@tanstack/react-table";
import { useQuery } from "@tanstack/react-query";
import { Hourglass } from "lucide-react";
import { EmptyState } from "@/components/common/states";
import { DataTable } from "@/components/tables/data-table";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import type { GradingQueueItem } from "@/types";

// ============================================================
// TA — late submissions table (student, assignment, hours
// late, penalty applied).
// ============================================================

export function TaLateTable() {
  const queueQ = useQuery({ queryKey: ["grading-queue"], queryFn: () => api.getGradingQueue() });

  const lateItems = useMemo(
    () => (queueQ.data ?? []).filter((g) => g.late).sort((a, b) => (b.lateByHours ?? 0) - (a.lateByHours ?? 0)),
    [queueQ.data],
  );

  const columns = useMemo<ColumnDef<GradingQueueItem, unknown>[]>(
    () => [
      {
        accessorKey: "studentName",
        header: "Student",
        cell: ({ row }) => (
          <div>
            <p className="font-medium text-foreground">{row.original.studentName}</p>
            <p className="text-[11px] text-muted-foreground">{row.original.studentId}</p>
          </div>
        ),
      },
      {
        accessorKey: "assignmentTitle",
        header: "Assignment",
        cell: ({ row }) => (
          <div className="min-w-[160px]">
            <p className="truncate text-foreground">{row.original.assignmentTitle}</p>
            <p className="text-[11px] text-muted-foreground">{row.original.courseCode}</p>
          </div>
        ),
      },
      {
        id: "hoursLate",
        accessorFn: (g) => g.lateByHours ?? 0,
        header: "Hours late",
        cell: ({ row }) => (
          <span className="inline-flex items-center gap-1 text-xs font-medium text-danger">
            <Hourglass className="h-3 w-3" />
            {row.original.lateByHours}h
          </span>
        ),
      },
      {
        id: "penalty",
        accessorFn: (g) => g.penalty ?? 0,
        header: "Penalty",
        cell: ({ row }) => (
          <span className="rounded-md bg-danger-soft px-1.5 py-0.5 text-[11px] font-medium text-danger">
            -{row.original.penalty}%
          </span>
        ),
      },
      {
        id: "adjustedMax",
        accessorFn: (g) => g.maxMarks,
        header: "Adjusted max",
        cell: ({ row }) => {
          const g = row.original;
          const adjusted = g.late && g.penalty ? Math.round(g.maxMarks * (1 - g.penalty / 100)) : g.maxMarks;
          return (
            <span className="text-xs text-muted-foreground">
              {adjusted} <span className="text-[10px]">(of {g.maxMarks})</span>
            </span>
          );
        },
      },
    ],
    [],
  );

  if (queueQ.isLoading) {
    return (
      <div className="space-y-3">
        {Array.from({ length: 3 }).map((_, i) => (
          <Skeleton key={i} className="h-12 rounded-lg" />
        ))}
      </div>
    );
  }

  if (lateItems.length === 0) {
    return (
      <EmptyState
        icon={Hourglass}
        title="No late submissions"
        description="Nothing was submitted past its deadline — the cohort is on schedule."
        className="py-8"
      />
    );
  }

  return <DataTable noun="submissions" data={lateItems} columns={columns} emptyMessage="No late submissions." />;
}
