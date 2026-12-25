"use client";

// Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)

import { PageHeader } from "@/components/common/page-header";
import { KpiOverview } from "@/components/features/planner/kpi-overview";
import { WorkloadHeatmap } from "@/components/features/planner/workload-heatmap";
import { ClashDetection } from "@/components/features/planner/clash-alerts";
import { WorkloadDistribution } from "@/components/features/planner/workload-distribution";
import { PageTransition } from "@/components/common/page-transition";

// Workload overview — the analytical view of load, clashes and
// distribution. The interactive planner (AI plan, timer) lives at /planner.
export default function WorkloadPage() {
  return (
    <PageTransition className="space-y-5">
      <PageHeader
        title="Workload"
        subtitle="Load across the semester, clash hotspots and per-course distribution"
      />
      <KpiOverview />
      <WorkloadHeatmap />
      <div className="grid gap-4 xl:grid-cols-2">
        <ClashDetection />
        <WorkloadDistribution />
      </div>
    </PageTransition>
  );
}
