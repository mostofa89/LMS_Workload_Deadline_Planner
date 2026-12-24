"use client";

// Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import { MultiLineChart } from "@/components/charts/charts";
import { ProgressRing } from "@/components/common/progress-ring";
import { GraduationCap } from "lucide-react";
import type { ParentSummary } from "./parent-shared";
import { gpaTrendData } from "./parent-shared";

// ============================================================
// Family Portal — flagship navy academic progress panel
// GPA trend + per-course progress + overall progress ring
// ============================================================

export function AcademicProgressPanel({ summary }: { summary: ParentSummary }) {
  const avgProgress = Math.round(
    summary.courseProgress.reduce((s, c) => s + c.progress, 0) / (summary.courseProgress.length || 1),
  );

  return (
    <section className="rounded-xl border border-border/70 bg-card p-5 shadow-card lg:col-span-2" aria-label="Academic progress report">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="flex items-center gap-2 text-sm font-semibold text-foreground">
            <GraduationCap className="h-4 w-4 text-brand" />
            Academic progress report
          </h2>
          <p className="mt-0.5 text-xs text-muted-foreground/80">
            Term-by-term GPA and course completion for {summary.student.name}
          </p>
        </div>
        <span className="rounded-full bg-muted px-2.5 py-1 text-[11px] font-medium text-foreground/90">
          {summary.student.semester}
        </span>
      </div>

      <div className="mt-4 grid gap-4 xl:grid-cols-[1fr_240px]">
        <div className="space-y-4">
          {/* GPA trend */}
          <div className="rounded-lg border border-border/70 bg-muted/60 p-4">
            <div className="flex items-center justify-between">
              <h3 className="text-xs font-semibold text-foreground/90">GPA trend — last 6 terms</h3>
              <span className="text-[11px] text-muted-foreground/70">Scale 0.0 – 4.0</span>
            </div>
            <div className="mt-2 [&_.recharts-cartesian-axis-tick text]:fill-slate-400">
              <MultiLineChart
                data={gpaTrendData(summary.gpaTrend)}
                xKey="term"
                series={[{ key: "gpa", color: "var(--brand)", label: "GPA" }]}
                height={168}
                valueFormatter={(v) => v.toFixed(2)}
              />
            </div>
          </div>

          {/* Course progress list */}
          <div className="rounded-lg border border-border/70 bg-muted/60 p-4">
            <h3 className="text-xs font-semibold text-foreground/90">Course progress</h3>
            <ul className="mt-3 space-y-3">
              {summary.courseProgress.map((c) => (
                <li key={c.code} className="flex items-center gap-3">
                  <span className="w-16 shrink-0 font-mono text-[11px] font-medium text-muted-foreground">{c.code}</span>
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate text-xs text-foreground/90">{c.name}</span>
                      <span className="text-[11px] text-muted-foreground">{c.progress}%</span>
                    </div>
                    <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-muted">
                      <div
                        className="h-full rounded-full transition-all duration-700"
                        style={{ width: `${c.progress}%`, background: c.color }}
                      />
                    </div>
                  </div>
                  <span className="shrink-0 rounded-full bg-muted px-2 py-0.5 text-[11px] font-medium text-brand">
                    {c.grade}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        </div>

        {/* Overall progress ring */}
        <div className="flex flex-col items-center justify-center rounded-lg border border-border/70 bg-muted/60 p-4">
          <h3 className="text-xs font-semibold text-foreground/90">Overall progress</h3>
          <ProgressRing value={avgProgress} size={128} strokeWidth={11} color="var(--brand)" trackColor="var(--border)" className="mt-4">
            <span className="text-2xl font-semibold text-foreground">{avgProgress}%</span>
            <span className="text-[10px] uppercase tracking-wide text-muted-foreground">complete</span>
          </ProgressRing>
          <p className="mt-4 text-center text-[11px] leading-relaxed text-muted-foreground">
            Average completion across {summary.courseProgress.length} enrolled courses this term.
          </p>
        </div>
      </div>
    </section>
  );
}
