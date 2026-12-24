"use client";

// Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)

import { useQuery } from "@tanstack/react-query";
import { ChartCard } from "@/components/charts/chart-card";
import { GroupedBarChart } from "@/components/charts/charts";
import { SimpleLegend } from "@/components/charts/charts";
import { ChartSkeleton } from "@/components/common/states";
import { api } from "@/lib/api";

const SERIES = [
  { key: "assignments", color: "#1A56DB", label: "Assignments" },
  { key: "quizzes", color: "#8B5CF6", label: "Quizzes" },
  { key: "exams", color: "#EF4444", label: "Exams" },
  { key: "projects", color: "#F59E0B", label: "Projects" },
];

export function DeadlineDistribution() {
  const weeklyQ = useQuery({ queryKey: ["weekly-deadlines"], queryFn: async () => api.getWeeklyDeadlineDistribution() });

  const total = (weeklyQ.data ?? []).reduce(
    (s, w) => s + w.assignments + w.quizzes + w.exams + w.projects, 0,
  );

  return (
    <ChartCard
      title="Weekly deadline distribution"
      description="Assignments, quizzes, exams and project milestones per week — W7 to W12"
      actions={
        <span className="rounded-full bg-muted px-2 py-0.5 text-[11px] font-medium text-muted-foreground">
          {total} deadlines planned
        </span>
      }
    >
      {weeklyQ.isLoading ? (
        <ChartSkeleton className="border-0 shadow-none" />
      ) : (
        <>
          <GroupedBarChart
            data={(weeklyQ.data ?? []) as unknown as Record<string, unknown>[]}
            xKey="week"
            series={SERIES}
            stacked
            height={250}
          />
          <div className="mt-3 border-t border-border/60 pt-3">
            <SimpleLegend items={SERIES.map((s) => ({ label: s.label, color: s.color }))} />
          </div>
        </>
      )}
    </ChartCard>
  );
}
