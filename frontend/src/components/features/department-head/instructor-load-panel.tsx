"use client";

// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { ChartCard } from "@/components/charts/chart-card";
import { GroupedBarChart } from "@/components/charts/charts";
import { ChartSkeleton } from "@/components/common/states";
import { StatusBadge } from "@/components/common/badges";
import { api } from "@/lib/api";
import { shortName } from "./dh-utils";
import type { InstructorWorkload } from "@/types";

/** Panel 7 — Instructor workload distribution (horizontal grouped bars). */
export function InstructorLoadPanel() {
  const workloadQ = useQuery({ queryKey: ["instructor-workload"], queryFn: () => api.getInstructorWorkload() });

  const data = useMemo(
    () =>
      [...(workloadQ.data ?? [])]
        .sort((a, b) => b.loadPercent - a.loadPercent)
        .map((w) => ({ instructor: shortName(w.instructor), loadPercent: w.loadPercent, pendingGrading: w.pendingGrading })),
    [workloadQ.data],
  );

  const overLoaded = useMemo(
    () => ((workloadQ.data ?? []) as InstructorWorkload[]).filter((w) => w.loadPercent > 80).sort((a, b) => b.loadPercent - a.loadPercent),
    [workloadQ.data],
  );

  return (
    <ChartCard
      title="Instructor workload distribution"
      description="Load % against healthy capacity, with pending grading backlog per instructor"
    >
      {workloadQ.isLoading ? (
        <ChartSkeleton className="border-0 shadow-none" />
      ) : (
        <>
          <GroupedBarChart
            data={data as unknown as Record<string, unknown>[]}
            xKey="instructor"
            series={[
              { key: "loadPercent", color: "#1A56DB", label: "Load %" },
              { key: "pendingGrading", color: "#F59E0B", label: "Pending grading" },
            ]}
            layout="vertical"
            height={240}
          />
          {/* highlight overloaded instructors */}
          <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-border/60 pt-3">
            <span className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Above 80% load</span>
            {overLoaded.length === 0 ? (
              <StatusBadge tone="success">All within healthy range</StatusBadge>
            ) : (
              overLoaded.map((w) => (
                <StatusBadge key={w.instructor} tone="warning">
                  {w.instructor} · {w.loadPercent}%
                </StatusBadge>
              ))
            )}
          </div>
        </>
      )}
    </ChartCard>
  );
}
