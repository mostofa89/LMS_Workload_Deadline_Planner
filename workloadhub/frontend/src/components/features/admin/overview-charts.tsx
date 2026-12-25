"use client";

// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import { useQuery } from "@tanstack/react-query";
import { AreaTrendChart, DonutChart, SimpleLegend } from "@/components/charts/charts";
import { ChartSkeleton } from "@/components/common/states";
import { api, errorMessage } from "@/lib/api";

// ============================================================
// Admin — accounts over time and accounts per role (GET /app/admin/overview)
// ============================================================

function useOverview() {
  return useQuery({ queryKey: ["admin-overview"], queryFn: api.getAdminOverview, staleTime: 60_000 });
}

export function UserGrowthChart() {
  const q = useOverview();
  if (q.isLoading) return <ChartSkeleton className="border-0 shadow-none" />;
  if (q.isError || !q.data) return <p className="text-xs text-danger">{errorMessage(q.error, "Couldn't load.")}</p>;
  return (
    <AreaTrendChart
      data={q.data.userGrowth}
      xKey="month"
      series={[{ key: "users", color: "#1A56DB", label: "Accounts (cumulative)" }]}
      height={220}
      valueFormatter={(v) => v.toLocaleString()}
    />
  );
}

export function RoleDistribution() {
  const q = useOverview();
  if (q.isLoading) return <ChartSkeleton className="border-0 shadow-none" />;
  if (q.isError || !q.data) return <p className="text-xs text-danger">{errorMessage(q.error, "Couldn't load.")}</p>;
  const data = q.data.roleDistribution;
  if (!data.length) return <p className="text-xs text-muted-foreground">No accounts yet.</p>;
  return (
    <div className="grid items-center gap-4 sm:grid-cols-[1fr_180px]">
      <DonutChart data={data} height={210} innerRadius={58} outerRadius={88} />
      <SimpleLegend items={data.map((r) => ({ label: r.name, color: r.color, value: r.value.toLocaleString() }))} />
    </div>
  );
}
