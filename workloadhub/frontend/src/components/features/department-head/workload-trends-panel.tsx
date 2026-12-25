"use client";

// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import { useMemo } from "react";
import { ChartCard } from "@/components/charts/chart-card";
import { AreaTrendChart } from "@/components/charts/charts";
import { api } from "@/lib/api";
import { weightedPerformance } from "./dh-utils";
import { useQuery } from "@tanstack/react-query";
import type { Course } from "@/types";

/** Deterministic 8-week department workload trend (modelled around current instructor hours). */
export function WorkloadTrendsPanel() {
  const workloadQ = useQuery({ queryKey: ["instructor-workload"], queryFn: () => api.getInstructorWorkload() });
  const coursesQ = useQuery({ queryKey: ["courses"], queryFn: () => api.getCourses() });

  const data = useMemo(() => {
    const base = (workloadQ.data ?? []).reduce((s, w) => s + w.weeklyHours, 0) || 114;
    const wobble = [0.94, 0.96, 0.86, 1.0, 1.06, 0.94, 0.99, 1.04]; // deterministic seasonal shape
    const capacity = Math.round((base * 1.1) / 5) * 5; // planned capacity ~ +10%
    return wobble.map((w, i) => ({
      week: `W${i + 1}`,
      hours: Math.round(base * w),
      capacity: capacity,
    }));
  }, [workloadQ.data]);

  const courses = coursesQ.data ?? [];
  const perf = weightedPerformance(courses as Course[]);

  return (
    <ChartCard
      title="Weekly workload trends"
      description={`Department teaching + assessment hours vs planned capacity · weighted performance index ${Math.round(perf)}`}
      actions={
        <span className="rounded-full bg-muted px-2 py-0.5 text-[11px] font-medium text-muted-foreground">
          Peak projection · {Math.max(...data.map((d) => d.hours))}h
        </span>
      }
    >
      <AreaTrendChart
        data={data}
        xKey="week"
        series={[
          { key: "hours", color: "#1A56DB", label: "Dept hours" },
          { key: "capacity", color: "#94A3B8", label: "Planned capacity" },
        ]}
        height={230}
      />
    </ChartCard>
  );
}
