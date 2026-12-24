"use client";

// Feature F22 / FR-22 — At-Risk Student Early Warning (Owner: Member 4)

import { useQuery } from "@tanstack/react-query";
import { ChartCard } from "@/components/charts/chart-card";
import { DonutChart, SimpleLegend } from "@/components/charts/charts";
import { ChartSkeleton } from "@/components/common/states";
import { api } from "@/lib/api";
import type { RiskDistributionRow } from "@/lib/api-remote";


/** Right rail — risk distribution across the advisor's whole cohort. */
export function RiskDistributionPanel() {
  const riskQ = useQuery({ queryKey: ["risk-distribution"], queryFn: () => api.getRiskDistribution() });

  const rows = riskQ.data ?? [];
  const total = rows.reduce((s, r) => s + r.count, 0);
  const needsAttention = rows
    .filter((r) => r.level !== "Low")
    .reduce((s, r) => s + r.count, 0);

  return (
    <ChartCard
      title="Risk distribution"
      description="All 126 assigned students profiled by the risk model"
      actions={
        <span className="rounded-full bg-danger-soft px-2 py-0.5 text-[10px] font-medium text-danger">
          {needsAttention} need attention
        </span>
      }
    >
      {riskQ.isLoading ? (
        <ChartSkeleton className="border-0 shadow-none" />
      ) : (
        <>
          <DonutChart
            data={rows.map((r) => ({ name: r.level, value: r.count, color: r.color }))}
            height={170}
            innerRadius={52}
            outerRadius={76}
          />
          <div className="mt-3 border-t border-border/60 pt-3">
            <SimpleLegend items={rows.map((r) => ({ label: r.level, color: r.color, value: String(r.count) }))} />
          </div>
          <p className="mt-2 text-[10px] text-muted-foreground">{total} students · updated after each assessment cycle</p>
        </>
      )}
    </ChartCard>
  );
}
