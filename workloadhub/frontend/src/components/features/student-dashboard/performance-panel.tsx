"use client";

// Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)

import { useQuery } from "@tanstack/react-query";
import { TrendingDown, TrendingUp } from "lucide-react";
import { api } from "@/lib/api";
import { CourseIcon } from "@/components/layout/nav-icon";
import { Skeleton } from "@/components/ui/skeleton";
import { MiniSparkline } from "./sparkline";

// ============================================================
// Academic Performance — dark navy analytical panel with one
// compact card per course (score, improvement, accent bar) and
// a decorative semester sparkline in navy tones.
// ============================================================

export function PerformancePanel() {
  const coursesQ = useQuery({ queryKey: ["courses"], queryFn: api.getCourses });
  const courses = (coursesQ.data ?? []).slice(0, 4);

  // Deterministic semester performance trend (last 12 weeks)
  const trend = Array.from({ length: 12 }, (_, i) => ({
    x: i,
    y: 68 + i * 1.2 + ((i * 7) % 5),
  }));

  return (
    <div className="relative overflow-hidden rounded-xl border border-border/70 bg-card p-5 shadow-card">
      <div
        className="pointer-events-none absolute -right-12 -top-12 h-44 w-44 rounded-full bg-brand/25 blur-3xl"
        aria-hidden="true"
      />
      <div className="relative">
        <div className="flex items-start justify-between gap-2">
          <div>
            <h3 className="text-sm font-semibold text-foreground">Academic Performance</h3>
            <p className="mt-0.5 text-xs text-muted-foreground">Score per course · vs last month</p>
          </div>
        </div>

        {coursesQ.isLoading ? (
          <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2">
            {Array.from({ length: 4 }).map((_, i) => (
              <div key={i} className="rounded-lg border border-border/70 bg-muted/60 p-3.5">
                <Skeleton className="h-8 w-8 rounded-lg bg-muted" />
                <Skeleton className="mt-2.5 h-6 w-16 bg-muted" />
                <Skeleton className="mt-2 h-1.5 w-full rounded-full bg-muted" />
              </div>
            ))}
          </div>
        ) : (
          <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2">
            {courses.map((course) => {
              const up = course.improvement >= 0;
              return (
                <div key={course.id} className="rounded-lg border border-border/70 bg-muted/60 p-3.5">
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex min-w-0 items-center gap-2.5">
                      <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-muted">
                        <CourseIcon name={course.icon} className="h-4 w-4 text-foreground/80" />
                      </span>
                      <div className="min-w-0">
                        <p className="text-[10px] font-bold uppercase tracking-wide text-muted-foreground">{course.code}</p>
                        <p className="truncate text-xs font-medium text-foreground">{course.name}</p>
                      </div>
                    </div>
                    <span
                      className={`inline-flex shrink-0 items-center gap-0.5 rounded-full px-1.5 py-0.5 text-[11px] font-medium ${
                        up ? "bg-emerald-400/10 text-emerald-400" : "bg-red-400/10 text-red-400"
                      }`}
                    >
                      {up ? <TrendingUp className="h-3 w-3" /> : <TrendingDown className="h-3 w-3" />}
                      {up ? "+" : ""}
                      {course.improvement}%
                    </span>
                  </div>
                  <p className="mt-2.5 text-2xl font-semibold tracking-tight text-foreground">
                    {course.performanceScore}
                  </p>
                  <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-muted">
                    <div
                      className="h-full rounded-full"
                      style={{ width: `${course.performanceScore}%`, background: course.color }}
                    />
                  </div>
                </div>
              );
            })}
          </div>
        )}

        <div className="mt-4 border-t border-border/70 pt-3">
          <div className="flex items-center justify-between">
            <p className="text-[11px] text-muted-foreground">Semester performance trend · last 12 weeks</p>
            <p className="text-[11px] font-medium text-emerald-400">+14 pts</p>
          </div>
          <MiniSparkline data={trend} color="var(--brand)" height={44} className="mt-1" />
        </div>
      </div>
    </div>
  );
}
