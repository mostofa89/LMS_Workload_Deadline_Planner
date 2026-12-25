"use client";

// Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)

import { useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { differenceInHours, format, parseISO } from "date-fns";
import { ArrowRight } from "lucide-react";
import type { ColumnDef } from "@tanstack/react-table";
import { api } from "@/lib/api";
import type { Assignment } from "@/types";
import { DataTable } from "@/components/tables/data-table";
import { PriorityBadge, StatusBadge } from "@/components/common/badges";
import { TableSkeleton } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { CourseSelect } from "@/components/common/course-select";

// ============================================================
// Upcoming Deadlines — sortable table of assignments with
// course filter, relative due info and status mapping.
// ============================================================

function remainingLabel(a: Assignment): { text: string; className: string } {
  if (a.status === "submitted" || a.status === "graded") {
    return { text: "—", className: "text-muted-foreground" };
  }
  const now = new Date();
  const due = parseISO(a.dueAt);
  const diffH = differenceInHours(due, now);
  if (diffH < 0) {
    const days = Math.ceil(-diffH / 24);
    return {
      text: days > 1 ? `overdue ${days} days` : `overdue ${-diffH}h`,
      className: "font-medium text-danger",
    };
  }
  if (diffH < 24) {
    return { text: diffH <= 1 ? "due now" : `in ${diffH}h`, className: "font-medium text-warning" };
  }
  const days = Math.round(diffH / 24);
  return {
    text: days === 1 ? "tomorrow" : `in ${days} days`,
    className: days <= 2 ? "font-medium text-warning" : "text-muted-foreground",
  };
}

function deadlineStatus(a: Assignment): { label: string; tone: "success" | "danger" | "warning" | "info" } {
  if (a.status === "graded") return { label: "Graded", tone: "success" };
  if (a.status === "submitted") return { label: "Submitted", tone: "success" };
  if (a.status === "overdue") return { label: "Overdue", tone: "danger" };
  const diffH = differenceInHours(parseISO(a.dueAt), new Date());
  return diffH <= 48 ? { label: "Due Soon", tone: "warning" } : { label: "Upcoming", tone: "info" };
}

export function UpcomingDeadlines() {
  const router = useRouter();
  const [courseFilter, setCourseFilter] = useState("all");
  const assignmentsQ = useQuery({ queryKey: ["assignments"], queryFn: api.getAssignments });

  const assignments = assignmentsQ.data ?? [];

  const courseOptions = useMemo(() => {
    const seen = new Map<string, { id: string; code: string; name: string; color: string }>();
    for (const a of assignments) {
      if (!seen.has(a.courseId)) seen.set(a.courseId, { id: a.courseId, code: a.courseCode, name: a.courseName, color: a.courseColor });
    }
    return [...seen.values()];
  }, [assignments]);

  const rows = useMemo(() => {
    const filtered = courseFilter === "all" ? assignments : assignments.filter((a) => a.courseId === courseFilter);
    return [...filtered].sort((a, b) => +parseISO(a.dueAt) - +parseISO(b.dueAt));
  }, [assignments, courseFilter]);

  const columns: ColumnDef<Assignment, unknown>[] = [
    {
      accessorKey: "title",
      header: "Assignment",
      cell: ({ row }) => (
        <div className="min-w-0 max-w-[260px]">
          <p className="truncate text-[13px] font-medium text-foreground">{row.original.title}</p>
          <p className="text-[11px] capitalize text-muted-foreground">{row.original.type.replace("_", " ")}</p>
        </div>
      ),
    },
    {
      accessorKey: "courseCode",
      header: "Course",
      cell: ({ row }) => (
        <span className="flex items-center gap-1.5 whitespace-nowrap">
          <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: row.original.courseColor }} />
          <span className="text-[12px] font-medium text-foreground">{row.original.courseCode}</span>
        </span>
      ),
    },
    {
      accessorKey: "dueAt",
      header: "Due date",
      cell: ({ row }) => (
        <span className="whitespace-nowrap text-[12px] text-muted-foreground">
          {format(parseISO(row.original.dueAt), "EEE, MMM d · HH:mm")}
        </span>
      ),
    },
    {
      id: "remaining",
      header: "Remaining",
      accessorFn: (row) => +parseISO(row.dueAt),
      cell: ({ row }) => {
        const r = remainingLabel(row.original);
        return <span className={`whitespace-nowrap text-[12px] ${r.className}`}>{r.text}</span>;
      },
    },
    {
      accessorKey: "priority",
      header: "Priority",
      cell: ({ row }) => <PriorityBadge priority={row.original.priority} />,
    },
    {
      id: "status",
      header: "Status",
      cell: ({ row }) => {
        const s = deadlineStatus(row.original);
        return <StatusBadge tone={s.tone}>{s.label}</StatusBadge>;
      },
    },
  ];

  return (
    <section aria-label="Upcoming deadlines" className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-foreground">Upcoming Deadlines</h3>
          <p className="mt-0.5 text-xs text-muted-foreground">Sorted by due date · click a row to open</p>
        </div>
        <div className="flex items-center gap-2">
          <CourseSelect value={courseFilter} onValueChange={setCourseFilter} courses={courseOptions} allOption triggerClassName="h-8 w-[170px] text-xs" itemClassName="text-xs" ariaLabel="Filter by course" />
          <Button asChild variant="outline" size="sm" className="h-8 bg-card text-xs">
            <Link href="/assignments">
              View all
              <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
            </Link>
          </Button>
        </div>
      </div>

      {assignmentsQ.isLoading ? (
        <TableSkeleton rows={6} className="border-0 shadow-none" />
      ) : (
        <DataTable noun="deadlines"
          columns={columns}
          data={rows}
         
          className="border-0 shadow-none"
          emptyMessage="No assignments match this filter."
          onRowClick={(a) => router.push(`/assignments/${a.id}`)}
        />
      )}
    </section>
  );
}
