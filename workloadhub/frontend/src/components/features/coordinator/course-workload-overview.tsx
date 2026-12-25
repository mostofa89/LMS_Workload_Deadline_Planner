"use client";

// Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)

import { useQuery } from "@tanstack/react-query";
import { ChartCard } from "@/components/charts/chart-card";
import { GroupedBarChart } from "@/components/charts/charts";
import { ChartSkeleton } from "@/components/common/states";
import { StatusBadge } from "@/components/common/badges";
import { api } from "@/lib/api";
import type { DepartmentPerformanceRow } from "@/lib/api-remote";


export function CourseWorkloadOverview() {
  const perfQ = useQuery({ queryKey: ["dept-course-performance"], queryFn: () => api.getDepartmentCoursePerformance() });

  const perf = perfQ.data ?? [];

  return (
    <ChartCard
      title="Cross-course workload overview"
      description="Average score vs completion rate per course, with at-risk counts"
    >
      {perfQ.isLoading ? (
        <ChartSkeleton className="border-0 shadow-none" />
      ) : (
        <>
          <GroupedBarChart
            data={perf as unknown as Record<string, unknown>[]}
            xKey="code"
            series={[
              { key: "avgScore", color: "#1A56DB", label: "Avg score" },
              { key: "completion", color: "#F59E0B", label: "Completion %" },
            ]}
            layout="vertical"
            height={230}
          />
          <div className="mt-3 space-y-1.5 border-t border-border/60 pt-3">
            <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Students at risk</p>
            {perf.map((p) => (
              <div key={p.code} className="flex items-center justify-between gap-2 text-xs">
                <span className="flex min-w-0 items-center gap-2">
                  <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: p.color }} />
                  <span className="truncate text-muted-foreground">{p.code} · {p.name}</span>
                </span>
                {p.atRisk >= 10 ? (
                  <StatusBadge tone="danger">{p.atRisk} at risk</StatusBadge>
                ) : p.atRisk >= 7 ? (
                  <StatusBadge tone="warning">{p.atRisk} at risk</StatusBadge>
                ) : (
                  <StatusBadge tone="info">{p.atRisk} at risk</StatusBadge>
                )}
              </div>
            ))}
          </div>
        </>
      )}
    </ChartCard>
  );
}
