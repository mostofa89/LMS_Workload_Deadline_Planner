"use client";

// Feature F21 / FR-21 — Submission and Progress Analytics (Owner: Member 4)

import { useQuery } from "@tanstack/react-query";
import { Activity, Clock, Send, UserX } from "lucide-react";
import { ProgressRing } from "@/components/common/progress-ring";
import { ChartSkeleton } from "@/components/common/states";
import { MultiLineChart } from "@/components/charts/charts";
import { api } from "@/lib/api";

// ============================================================
// Student submission analytics — navy summary panel + trend
// MultiLineChart (on-time / late / missing) over 8 weeks.
// ============================================================

const SERIES = [
  { key: "onTime", color: "#10B981", label: "On-time %" },
  { key: "late", color: "#F59E0B", label: "Late %" },
  { key: "missing", color: "#EF4444", label: "Missing %" },
];

export function SubmissionAnalytics() {
  const analyticsQ = useQuery({ queryKey: ["submission-analytics"], queryFn: () => api.getSubmissionAnalytics() });

  if (analyticsQ.isLoading || !analyticsQ.data) return <ChartSkeleton className="xl:col-span-2" />;

  const a = analyticsQ.data;

  return (
    <div className="grid gap-4 md:grid-cols-3 xl:col-span-2">
      {/* Navy flagship summary panel */}
      <div className="rounded-xl border border-border/70 bg-card p-5 shadow-card">
        <div className="flex items-center gap-2">
          <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-muted">
            <Activity className="h-3.5 w-3.5 text-brand" />
          </div>
          <div>
            <h3 className="text-sm font-semibold text-foreground">Submission health</h3>
            <p className="text-[11px] text-muted-foreground">Semester to date · weeks 1–8</p>
          </div>
        </div>
        <div className="mt-4 flex items-center justify-center">
          <ProgressRing value={a.onTimeRate} size={116} strokeWidth={9} color="var(--brand)" trackColor="var(--border)">
            <span className="text-2xl font-semibold text-foreground">{a.onTimeRate}%</span>
            <span className="text-[10px] uppercase tracking-wide text-muted-foreground">on-time rate</span>
          </ProgressRing>
        </div>
        <div className="mt-4 grid grid-cols-3 gap-2">
          <div className="rounded-lg border border-border/70 bg-muted/60 px-2 py-2 text-center">
            <Send className="mx-auto h-3.5 w-3.5 text-amber-300" />
            <p className="mt-1 text-sm font-semibold text-foreground">{a.lateRate}%</p>
            <p className="text-[10px] text-muted-foreground">late</p>
          </div>
          <div className="rounded-lg border border-border/70 bg-muted/60 px-2 py-2 text-center">
            <UserX className="mx-auto h-3.5 w-3.5 text-red-300" />
            <p className="mt-1 text-sm font-semibold text-foreground">{a.missingRate}%</p>
            <p className="text-[10px] text-muted-foreground">missing</p>
          </div>
          <div className="rounded-lg border border-border/70 bg-muted/60 px-2 py-2 text-center">
            <Clock className="mx-auto h-3.5 w-3.5 text-brand" />
            <p className="mt-1 text-sm font-semibold text-foreground">{a.avgCompletionHours}h</p>
            <p className="text-[10px] text-muted-foreground">avg completion</p>
          </div>
        </div>
      </div>

      {/* Trend chart */}
      <div className="rounded-xl border border-border/70 bg-card p-5 shadow-card md:col-span-2">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <h3 className="text-sm font-semibold text-foreground">Submission behaviour trend</h3>
            <p className="mt-0.5 text-xs text-muted-foreground">Weekly on-time, late and missing submission rates across the cohort</p>
          </div>
          <div className="flex items-center gap-3 text-[11px] text-muted-foreground">
            {SERIES.map((s) => (
              <span key={s.key} className="inline-flex items-center gap-1">
                <span className="h-2 w-2 rounded-full" style={{ backgroundColor: s.color }} />
                {s.label}
              </span>
            ))}
          </div>
        </div>
        <div className="mt-4">
          <MultiLineChart data={a.submissionTrend} xKey="week" series={SERIES} height={252} valueFormatter={(v) => `${v}%`} />
        </div>
      </div>
    </div>
  );
}
