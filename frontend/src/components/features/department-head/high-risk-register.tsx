"use client";

// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { TrendingDown, TrendingUp } from "lucide-react";
import type { ColumnDef } from "@tanstack/react-table";
import { DataTable } from "@/components/tables/data-table";
import { SectionTitle } from "@/components/common/page-header";
import { TableSkeleton } from "@/components/common/states";
import { SeverityBadge } from "@/components/common/badges";
import { api } from "@/lib/api";
import type { DepartmentPerformanceRow } from "@/lib/api-remote";
import type { Course } from "@/types";
import { performanceSeverity } from "./course-performance-panel";
import { courseColumn } from "@/components/tables/course-column";


interface RegisterRow extends DepartmentPerformanceRow {
  trend: number; // improvement % vs last period (from course record)
}

/** Panel 5 — High-risk course register, sorted by at-risk students descending. */
export function HighRiskRegister() {
  const perfQ = useQuery({ queryKey: ["dept-course-performance"], queryFn: () => api.getDepartmentCoursePerformance() });
  const coursesQ = useQuery({ queryKey: ["courses"], queryFn: () => api.getCourses() });

  const rows = useMemo<RegisterRow[]>(() => {
    const courses = (coursesQ.data ?? []) as Course[];
    return ((perfQ.data ?? []) as DepartmentPerformanceRow[])
      .map((p) => ({
        ...p,
        trend: courses.find((c) => c.code === p.code)?.improvement ?? 0,
      }))
      .sort((a, b) => b.atRisk - a.atRisk);
  }, [perfQ.data, coursesQ.data]);

  const columns = useMemo<ColumnDef<RegisterRow, unknown>[]>(
    () => [
      courseColumn(),
      {
        accessorKey: "atRisk",
        header: "At-risk students",
        cell: ({ row }) => (
          <span className={`text-[13px] font-semibold ${row.original.atRisk >= 10 ? "text-danger" : "text-foreground"}`}>
            {row.original.atRisk}
          </span>
        ),
      },
      { accessorKey: "avgScore", header: "Avg score", cell: ({ row }) => <span className="text-muted-foreground">{row.original.avgScore}%</span> },
      { accessorKey: "completion", header: "Completion", cell: ({ row }) => <span className="text-muted-foreground">{row.original.completion}%</span> },
      {
        id: "risk",
        accessorFn: (r) => r.atRisk,
        header: "Risk",
        cell: ({ row }) => {
          const sev = performanceSeverity(row.original.avgScore);
          const riskTone: "critical" | "high" | "medium" | "low" =
            row.original.atRisk >= 15 ? "critical" : row.original.atRisk >= 10 ? "high" : sev === "high" ? "high" : sev === "critical" ? "critical" : "medium";
          return <SeverityBadge severity={riskTone} />;
        },
      },
      {
        accessorKey: "trend",
        header: "Trend",
        cell: ({ row }) => {
          const t = row.original.trend;
          const up = t >= 0;
          return (
            <span className={`inline-flex items-center gap-1 text-[11px] font-medium ${up ? "text-success" : "text-danger"}`}>
              {up ? <TrendingUp className="h-3 w-3" /> : <TrendingDown className="h-3 w-3" />}
              {up ? "+" : ""}{t.toFixed(1)}%
            </span>
          );
        },
      },
    ],
    [],
  );

  return (
    <section>
      <SectionTitle
        title="High-risk course register"
        description="Sorted by at-risk students — flag courses for intervention before the midterm window"
      />
      {perfQ.isLoading || coursesQ.isLoading ? (
        <TableSkeleton rows={6} />
      ) : (
        <DataTable noun="courses" data={rows} columns={columns} />
      )}
    </section>
  );
}
