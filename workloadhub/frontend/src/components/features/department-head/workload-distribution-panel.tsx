"use client";

// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { GraduationCap, TrendingUp, Users } from "lucide-react";
import { DonutChart, SimpleLegend } from "@/components/charts/charts";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import type { Course, InstructorWorkload } from "@/types";

/**
 * Panel 1 — Department workload distribution (dark navy analytical panel).
 * Weekly hours per course, derived from instructor weekly load split evenly
 * across the courses each instructor teaches in the department.
 */
export function WorkloadDistributionPanel() {
  const workloadQ = useQuery({ queryKey: ["instructor-workload"], queryFn: () => api.getInstructorWorkload() });
  const coursesQ = useQuery({ queryKey: ["courses"], queryFn: () => api.getCourses() });
  const perfQ = useQuery({ queryKey: ["dept-course-performance"], queryFn: async () => api.getDepartmentCoursePerformance() });

  const donut = useMemo(() => {
    const workloads = (workloadQ.data ?? []) as InstructorWorkload[];
    const courses = (coursesQ.data ?? []) as Course[];
    const rows: { name: string; value: number; color: string }[] = [];
    for (const course of courses) {
      const wl = workloads.find((w) => w.instructor === course.instructor);
      if (!wl || !wl.courses) continue;
      rows.push({ name: `${course.code} · ${course.name}`, value: Math.round((wl.weeklyHours / wl.courses) * 10) / 10, color: course.color });
    }
    return rows.sort((a, b) => b.value - a.value);
  }, [workloadQ.data, coursesQ.data]);

  const totalHours = Math.round(donut.reduce((s, d) => s + d.value, 0) * 10) / 10;
  const heaviest = donut[0];
  const perf = (perfQ.data ?? []) as { atRisk: number }[];
  const atRisk = perf.reduce((s, p) => s + p.atRisk, 0);
  const above80 = ((workloadQ.data ?? []) as InstructorWorkload[]).filter((w) => w.loadPercent > 80).length;

  return (
    <div className="flex flex-col rounded-xl border border-border/70 bg-card p-5 shadow-card">
      <div>
        <h3 className="text-sm font-semibold text-foreground">Department workload distribution</h3>
        <p className="mt-0.5 text-xs text-muted-foreground">Weekly teaching hours by course, derived from instructor load</p>
      </div>

      {(workloadQ.isLoading || coursesQ.isLoading) ? (
        <div className="mt-4 space-y-3">
          <Skeleton className="mx-auto h-[180px] w-[220px] rounded-full bg-muted" />
          <Skeleton className="h-16 rounded-lg bg-muted" />
        </div>
      ) : (
        <>
          <div className="relative mt-2">
            <DonutChart data={donut} height={190} innerRadius={58} outerRadius={84} unit="h" />
            <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center">
              <span className="text-xl font-semibold text-foreground">{totalHours}h</span>
              <span className="text-[10px] text-muted-foreground">tracked / week</span>
            </div>
          </div>

          <div className="mt-2 border-t border-border/70 pt-3">
            <SimpleLegend items={donut.map((d) => ({ label: d.name, color: d.color, value: `${d.value}h` }))} />
          </div>

          {/* Top-3 stats — inner white/5 cards */}
          <div className="mt-4 grid grid-cols-3 gap-2">
            <div className="rounded-lg border border-border/70 bg-muted/60 p-2.5">
              <TrendingUp className="h-3.5 w-3.5 text-emerald-300" />
              <p className="mt-1.5 text-sm font-semibold text-foreground">{heaviest ? `${heaviest.value}h` : "—"}</p>
              <p className="text-[10px] leading-tight text-muted-foreground">Heaviest · {heaviest ? heaviest.name.split(" · ")[0] : "—"}</p>
            </div>
            <div className="rounded-lg border border-border/70 bg-muted/60 p-2.5">
              <GraduationCap className="h-3.5 w-3.5 text-amber-300" />
              <p className="mt-1.5 text-sm font-semibold text-foreground">{above80}</p>
              <p className="text-[10px] leading-tight text-muted-foreground">Instructors above 80% load</p>
            </div>
            <div className="rounded-lg border border-border/70 bg-muted/60 p-2.5">
              <Users className="h-3.5 w-3.5 text-rose-300" />
              <p className="mt-1.5 text-sm font-semibold text-foreground">{atRisk}</p>
              <p className="text-[10px] leading-tight text-muted-foreground">Students flagged at risk</p>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
