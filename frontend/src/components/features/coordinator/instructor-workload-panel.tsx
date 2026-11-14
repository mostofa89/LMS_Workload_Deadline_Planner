"use client";

// Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)

import { useQuery } from "@tanstack/react-query";
import { ClipboardList } from "lucide-react";
import { ChartCard } from "@/components/charts/chart-card";
import { ChartSkeleton } from "@/components/common/states";
import { StatusBadge } from "@/components/common/badges";
import { api } from "@/lib/api";
import { initialsOf } from "@/components/features/instructor/instructor-shared";

function loadTone(load: number): { bar: string; chip: "danger" | "warning" | "success" } {
  if (load >= 85) return { bar: "bg-danger", chip: "danger" };
  if (load >= 70) return { bar: "bg-warning", chip: "warning" };
  return { bar: "bg-brand", chip: "success" };
}

export function InstructorWorkloadPanel() {
  const workloadQ = useQuery({ queryKey: ["instructor-workload"], queryFn: () => api.getInstructorWorkload() });

  const workloads = [...(workloadQ.data ?? [])].sort((a, b) => b.loadPercent - a.loadPercent);

  return (
    <ChartCard
      title="Instructor workload overview"
      description="Weekly load vs healthy capacity, with pending grading backlog"
      actions={
        <span className="rounded-full bg-muted px-2 py-0.5 text-[11px] font-medium text-muted-foreground">
          {workloads.filter((w) => w.loadPercent >= 85).length} above 85%
        </span>
      }
      contentClassName="max-h-[330px] space-y-3 overflow-y-auto pr-1 scroll-slim"
    >
      {workloadQ.isLoading ? (
        <ChartSkeleton className="border-0 shadow-none" />
      ) : (
        workloads.map((w) => {
          const tone = loadTone(w.loadPercent);
          return (
            <div key={w.instructor} className="rounded-lg border border-border/60 bg-card px-3 py-2.5">
              <div className="flex items-center gap-2.5">
                <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-brand-soft text-[11px] font-semibold text-brand">
                  {initialsOf(w.instructor)}
                </span>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center justify-between gap-2">
                    <p className="truncate text-[13px] font-medium text-foreground">{w.instructor}</p>
                    <span className={`text-[11px] font-semibold ${tone.chip === "danger" ? "text-danger" : tone.chip === "warning" ? "text-warning" : "text-brand"}`}>
                      {w.loadPercent}%
                    </span>
                  </div>
                  <p className="text-[10px] text-muted-foreground">
                    {w.courses} courses · {w.students} students · {w.weeklyHours}h/wk
                  </p>
                  <div className="mt-1.5 flex items-center gap-2">
                    <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted">
                      <div className={`h-full rounded-full transition-all duration-700 ${tone.bar}`} style={{ width: `${Math.min(100, w.loadPercent)}%` }} />
                    </div>
                    <StatusBadge tone={tone.chip} className="shrink-0">
                      <ClipboardList className="h-3 w-3" /> {w.pendingGrading} to grade
                    </StatusBadge>
                  </div>
                </div>
              </div>
            </div>
          );
        })
      )}
    </ChartCard>
  );
}
