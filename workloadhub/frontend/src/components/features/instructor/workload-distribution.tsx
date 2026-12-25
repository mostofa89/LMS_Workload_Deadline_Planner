"use client";

// Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)

import { useQuery } from "@tanstack/react-query";
import { ChartSkeleton } from "@/components/common/states";
import { GroupedBarChart, SimpleLegend } from "@/components/charts/charts";
import { api } from "@/lib/api";

// ============================================================
// Course workload distribution — estimated vs actual effort
// ============================================================

const SERIES = [
  { key: "estimated", color: "#94A3B8", label: "Estimated" },
  { key: "actual", color: "#1A56DB", label: "Actual" },
];

export function WorkloadDistribution() {
  const analyticsQ = useQuery({ queryKey: ["submission-analytics"], queryFn: () => api.getSubmissionAnalytics() });

  if (analyticsQ.isLoading || !analyticsQ.data) return <ChartSkeleton />;

  const effort = analyticsQ.data.effortComparison;
  const overBudget = effort.filter((w) => w.actual > w.estimated).length;

  return (
    <div className="flex h-full flex-col">
      <GroupedBarChart data={effort} xKey="week" series={SERIES} height={228} valueFormatter={(v) => `${v}h`} />
      <div className="mt-4 flex items-end justify-between gap-4 border-t border-border/60 pt-3">
        <SimpleLegend items={SERIES.map((s) => ({ label: s.label, color: s.color }))} />
        <p className="text-right text-[11px] leading-relaxed text-muted-foreground">
          Actual effort exceeded estimates in <span className="font-semibold text-foreground">{overBudget} of {effort.length}</span> weeks —
          plan buffer time into upcoming assessments.
        </p>
      </div>
    </div>
  );
}
