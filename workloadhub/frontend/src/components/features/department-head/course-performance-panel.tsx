"use client";

// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import { useQuery } from "@tanstack/react-query";
import { ChartCard } from "@/components/charts/chart-card";
import { GroupedBarChart } from "@/components/charts/charts";
import { ChartSkeleton } from "@/components/common/states";
import { StatusBadge } from "@/components/common/badges";
import { api } from "@/lib/api";
import type { DepartmentPerformanceRow } from "@/lib/api-remote";


/** Severity thresholds per spec: <65 danger "High-risk", <70 warning "Monitor", else healthy. */
export function performanceSeverity(avgScore: number): "critical" | "high" | "low" {
  if (avgScore < 65) return "critical";
  if (avgScore < 70) return "high";
  return "low";
}

export function CoursePerformancePanel() {
  const perfQ = useQuery({ queryKey: ["dept-course-performance"], queryFn: () => api.getDepartmentCoursePerformance() });

  const perf = perfQ.data ?? [];

  return (
    <ChartCard
      title="Course performance comparison"
      description="Average score vs completion rate — courses below 70% require monitoring"
    >
      {perfQ.isLoading ? (
        <ChartSkeleton className="border-0 shadow-none" />
      ) : (
        <>
          <GroupedBarChart
            data={perf as unknown as Record<string, unknown>[]}
            xKey="code"
            series={[
              { key: "avgScore", color: "#1A56DB", label: "Avg score %" },
              { key: "completion", color: "#F59E0B", label: "Completion %" },
            ]}
            height={210}
          />
          {/* compact severity table */}
          <div className="mt-4 overflow-x-auto scroll-slim">
            <table className="w-full min-w-[540px] text-left text-xs">
              <thead>
                <tr className="border-b border-border/70 text-[10px] uppercase tracking-wide text-muted-foreground">
                  <th className="py-2 pr-3 font-semibold">Course</th>
                  <th className="py-2 pr-3 font-semibold">Avg score</th>
                  <th className="py-2 pr-3 font-semibold">Completion</th>
                  <th className="py-2 pr-3 font-semibold">At risk</th>
                  <th className="py-2 font-semibold">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border/50">
                {perf.map((p) => {
                  const severity = performanceSeverity(p.avgScore);
                  return (
                    <tr key={p.code} className="transition-colors hover:bg-brand-soft/20">
                      <td className="py-2 pr-3">
                        <span className="flex items-center gap-2">
                          <span className="h-2 w-2 rounded-full" style={{ background: p.color }} />
                          <span className="font-medium text-foreground">{p.code}</span>
                          <span className="hidden text-muted-foreground md:inline">{p.name}</span>
                        </span>
                      </td>
                      <td className="py-2 pr-3 font-semibold text-foreground">{p.avgScore}%</td>
                      <td className="py-2 pr-3 text-muted-foreground">{p.completion}%</td>
                      <td className="py-2 pr-3 text-muted-foreground">{p.atRisk}</td>
                      <td className="py-2">
                        {severity === "critical" ? (
                          <StatusBadge tone="danger">High-risk</StatusBadge>
                        ) : severity === "high" ? (
                          <StatusBadge tone="warning">Monitor</StatusBadge>
                        ) : (
                          <StatusBadge tone="success">Healthy</StatusBadge>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </>
      )}
    </ChartCard>
  );
}
