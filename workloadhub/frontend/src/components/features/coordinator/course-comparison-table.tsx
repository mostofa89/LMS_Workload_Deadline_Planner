"use client";

// Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)

import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { SectionTitle } from "@/components/common/page-header";
import { DataTable } from "@/components/tables/data-table";
import { TableSkeleton } from "@/components/common/states";
import { StatusBadge } from "@/components/common/badges";
import { api } from "@/lib/api";
import type { Course, InstructorWorkload } from "@/types";
import { courseColumn } from "@/components/tables/course-column";

interface ComparisonRow {
  code: string;
  name: string;
  color: string;
  instructor: string;
  avgScore: number;
  completion: number;
  atRisk: number;
  workloadHours: number;
}

export function CourseComparisonTable() {
  const perfQ = useQuery({ queryKey: ["dept-course-performance"], queryFn: async () => api.getDepartmentCoursePerformance() });
  const coursesQ = useQuery({ queryKey: ["courses"], queryFn: () => api.getCourses() });
  const workloadQ = useQuery({ queryKey: ["instructor-workload"], queryFn: () => api.getInstructorWorkload() });

  const rows = useMemo<ComparisonRow[]>(() => {
    const perf = (perfQ.data ?? []) as { code: string; name: string; avgScore: number; completion: number; atRisk: number; color: string }[];
    const courses = (coursesQ.data ?? []) as Course[];
    const workloads = (workloadQ.data ?? []) as InstructorWorkload[];
    return perf.map((p) => {
      const course = courses.find((c) => c.code === p.code);
      const wl = workloads.find((w) => w.instructor === course?.instructor);
      return {
        code: p.code,
        name: p.name,
        color: p.color,
        instructor: course?.instructor ?? "—",
        avgScore: p.avgScore,
        completion: p.completion,
        atRisk: p.atRisk,
        workloadHours: wl?.weeklyHours ?? 0,
      };
    });
  }, [perfQ.data, coursesQ.data, workloadQ.data]);

  const columns = useMemo<ColumnDef<ComparisonRow, unknown>[]>(
    () => [
      courseColumn(),
      { accessorKey: "instructor", header: "Instructor", cell: ({ row }) => <span className="text-muted-foreground">{row.original.instructor}</span> },
      {
        accessorKey: "avgScore",
        header: "Avg score",
        cell: ({ row }) => <span className="font-semibold text-foreground">{row.original.avgScore}%</span>,
      },
      {
        accessorKey: "completion",
        header: "Completion",
        cell: ({ row }) => (
          <div className="flex w-28 items-center gap-2">
            <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted">
              <div className="h-full rounded-full bg-brand" style={{ width: `${row.original.completion}%` }} />
            </div>
            <span className="text-[11px] text-muted-foreground">{row.original.completion}%</span>
          </div>
        ),
      },
      {
        accessorKey: "atRisk",
        header: "At-risk students",
        cell: ({ row }) =>
          row.original.atRisk >= 10 ? (
            <StatusBadge tone="danger">{row.original.atRisk}</StatusBadge>
          ) : row.original.atRisk >= 7 ? (
            <StatusBadge tone="warning">{row.original.atRisk}</StatusBadge>
          ) : (
            <StatusBadge tone="success">{row.original.atRisk}</StatusBadge>
          ),
      },
      {
        accessorKey: "workloadHours",
        header: "Workload h/wk",
        cell: ({ row }) => <span className="text-muted-foreground">{row.original.workloadHours}h</span>,
      },
    ],
    [],
  );

  return (
    <section>
      <SectionTitle
        title="Course comparison analytics"
        description="Sort by any column — performance, completion, at-risk load and instructor workload side by side"
      />
      {perfQ.isLoading || coursesQ.isLoading || workloadQ.isLoading ? (
        <TableSkeleton rows={6} />
      ) : (
        <DataTable noun="courses" data={rows} columns={columns} />
      )}
    </section>
  );
}
