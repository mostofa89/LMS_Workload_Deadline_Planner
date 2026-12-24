"use client";

// Feature F21 / FR-21 — Submission and Progress Analytics (Owner: Member 4)

import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, Clock3, Gauge, Lightbulb, TrendingUp } from "lucide-react";
import { AreaTrendChart, GroupedBarChart } from "@/components/charts/charts";
import { ChartCard } from "@/components/charts/chart-card";
import { StatCard } from "@/components/common/stat-card";
import { ProgressRing } from "@/components/common/progress-ring";
import { ChartSkeleton, StatCardSkeletons } from "@/components/common/states";
import { api, errorMessage } from "@/lib/api";
import { cn } from "@/lib/utils";

// ============================================================
// W2-C — Submission analytics: 4 KPIs, submission trend,
// grade distribution, effort vs estimate (+ insight callout),
// avg completion time gauge.
// ============================================================

const LEAD_FULL = 48; // hours of lead time that fill the ring

export function SubmissionAnalytics() {
  const { data, isLoading, isError, error } = useQuery({
    queryKey: ["submission-analytics"],
    queryFn: () => api.getSubmissionAnalytics(),
  });

  if (isError) {
    return <p role="alert" className="rounded-xl border border-border/70 bg-card p-5 text-sm text-muted-foreground">{errorMessage(error, "Couldn't load submission analytics.")}</p>;
  }
  if (data?.suppressed) {
    return (
      <p className="rounded-xl border border-border/70 bg-card p-5 text-sm text-muted-foreground">
        Not enough students in your scope to show submission analytics ({data.cohortSize} so far). Small groups are withheld to protect privacy.
      </p>
    );
  }
  if (isLoading || !data) {
    return (
      <div className="space-y-4">
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
          <StatCardSkeletons count={4} />
        </div>
        <div className="grid gap-4 lg:grid-cols-3">
          <ChartSkeleton className="lg:col-span-2" />
          <ChartSkeleton />
        </div>
      </div>
    );
  }

  const trend = data.submissionTrend;
  const grades = data.gradeDistribution;
  const effort = data.effortComparison;
  const overWeeks = effort.filter((p) => p.actual > p.estimated).length;
  const onTime = data.onTimeRate;
  const late = data.lateRate;
  const missing = data.missingRate;
  const avgHours = data.avgCompletionHours;
  const gaugePct = Math.min(100, Math.round((avgHours / LEAD_FULL) * 100));

  return (
    <div className="space-y-4">
      {/* KPI row */}
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
        <StatCard
          label="On-time rate"
          value={`${onTime}%`}
          icon={CheckCircle2}
          iconClassName="bg-success-soft text-success"
        />
        <StatCard
          label="Late rate"
          value={`${late}%`}
          icon={Clock3}
          iconClassName="bg-warning-soft text-warning"
        />
        <StatCard
          label="Missing rate"
          value={`${missing}%`}
          icon={AlertTriangle}
          iconClassName="bg-danger-soft text-danger"
        />
        <StatCard
          label="Submitted before deadline"
          value={`${avgHours}h`}
          icon={Gauge}
          iconClassName="bg-info-soft text-info"
          footer={<p className="text-[11px] text-muted-foreground">Median lead time</p>}
        />
      </div>

      {/* Charts */}
      <div className="grid gap-4 lg:grid-cols-3">
        <ChartCard
          title="Submission trend"
          description="On-time vs late vs missing share, weeks 1–8"
          className="lg:col-span-2"
          actions={
            <span className="inline-flex items-center gap-1.5 rounded-full bg-muted px-2.5 py-1 text-[11px] font-medium text-muted-foreground">
              <TrendingUp className="h-3 w-3 text-brand" /> % of submissions
            </span>
          }
        >
          <AreaTrendChart
            data={trend}
            xKey="week"
            height={240}
            valueFormatter={(v) => `${v}%`}
            series={[
              { key: "onTime", color: "#10B981", label: "On time" },
              { key: "late", color: "#F59E0B", label: "Late" },
              { key: "missing", color: "#EF4444", label: "Missing" },
            ]}
          />
        </ChartCard>

        <ChartCard
          title="Submission lead time"
          description="Median hours between submitting and the deadline (48 h = full ring)"
          contentClassName="flex items-center justify-center py-2"
        >
          <ProgressRing value={gaugePct} size={150} strokeWidth={12} color="#1A56DB">
            <span className="text-2xl font-semibold text-foreground">{avgHours}h</span>
            <span className="text-[11px] text-muted-foreground">before the deadline</span>
          </ProgressRing>
          <p className="mt-2 text-center text-xs text-muted-foreground">
            {avgHours >= 24 ? "Most work arrives well ahead of time" : avgHours >= 6 ? "Most work arrives the day it's due" : "Most work arrives in the last hours"}
          </p>
        </ChartCard>

        <ChartCard
          title="Grade distribution"
          description="Final grades across graded submissions"
        >
          <GroupedBarChart
            data={grades}
            xKey="grade"
            height={220}
            series={[{ key: "count", color: "#1A56DB", label: "Students" }]}
          />
        </ChartCard>

        <ChartCard
          title="Estimated vs actual effort"
          description="Weekly hours: planned estimate vs logged reality"
          className="lg:col-span-2"
        >
          <GroupedBarChart
            data={effort}
            xKey="week"
            height={220}
            series={[
              { key: "estimated", color: "#94A3B8", label: "Estimated" },
              { key: "actual", color: "#1A56DB", label: "Actual" },
            ]}
          />
          <div
            className={cn(
              "mt-3 flex items-start gap-2.5 rounded-lg border p-3",
              overWeeks > 4 ? "border-warning/30 bg-warning-soft" : "border-brand/25 bg-brand-soft",
            )}
            role="note"
          >
            <Lightbulb className={cn("mt-0.5 h-4 w-4 shrink-0", overWeeks > 4 ? "text-warning" : "text-brand")} />
            <p className="text-xs leading-relaxed text-foreground">
              Actual effort exceeds estimates in <span className="font-semibold">{overWeeks} of {effort.length} weeks</span>
              {" "}— {overWeeks > 4 ? "estimate calibration review recommended before publishing the next assessment wave." : "estimates are broadly calibrated; keep monitoring peak weeks."}
            </p>
          </div>
        </ChartCard>
      </div>
    </div>
  );
}
