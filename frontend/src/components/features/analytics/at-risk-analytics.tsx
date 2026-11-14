"use client";

// Feature F22 / FR-22 — At-Risk Student Early Warning (Owner: Member 4)

import { useQuery } from "@tanstack/react-query";
import { ChartCard } from "@/components/charts/chart-card";
import { DonutChart, SimpleLegend } from "@/components/charts/charts";
import { ChartSkeleton } from "@/components/common/states";
import { api, ApiError, errorMessage } from "@/lib/api";
import { RiskStudentsTable } from "./risk-students-table";

// ============================================================
// At-risk analytics: distribution of early-warning levels and the students above the threshold.
// Levels come from documented rules (missed and late work, overloaded weeks) or, where an
// administrator activated it, the risk model. Indicators for human review only.
// ============================================================

export function AtRiskAnalytics() {
  const distQ = useQuery({ queryKey: ["risk-distribution"], queryFn: api.getRiskDistribution });
  const studentsQ = useQuery({ queryKey: ["students-at-risk"], queryFn: api.getStudentsAtRisk, retry: false });
  const dist = (distQ.data ?? []).filter((d) => d.count > 0);
  // Department-scoped roles see counts only; the server refuses the named list (403 AGGREGATE_ONLY).
  const aggregateOnly = studentsQ.error instanceof ApiError && studentsQ.error.code === "AGGREGATE_ONLY";
  return (
    <section aria-label="At-risk analytics" className="space-y-4">
      <div>
        <h2 className="text-sm font-semibold text-foreground">Early warning</h2>
        <p className="text-xs text-muted-foreground">Indicators for human review only. They never decide grades or eligibility.</p>
      </div>
      <div className="grid gap-4 lg:grid-cols-3">
        <ChartCard title="Risk levels" description="Students in your scope by early-warning level">
          {distQ.isLoading ? <ChartSkeleton className="border-0 shadow-none" /> : distQ.isError ? (
            <p className="text-xs text-danger">{errorMessage(distQ.error)}</p>
          ) : dist.length === 0 ? (
            <p className="text-xs text-muted-foreground">
              {aggregateOnly ? "Not shown: fewer students in scope than the minimum group size, or none yet." : "No students in scope."}
            </p>
          ) : (
            <div className="grid items-center gap-3">
              <DonutChart data={dist.map((d) => ({ name: d.level, value: d.count, color: d.color }))} height={200} />
              <SimpleLegend items={dist.map((d) => ({ label: d.level, color: d.color, value: String(d.count) }))} />
            </div>
          )}
        </ChartCard>
        <ChartCard className="lg:col-span-2" title="Students above the threshold" description="High and critical levels, highest first">
          {studentsQ.isLoading ? <ChartSkeleton className="border-0 shadow-none" /> : aggregateOnly ? (
            <p className="text-xs text-muted-foreground">
              Individual students aren&apos;t shown at department scope. Instructors, coordinators and advisors see named
              early-warning details for their own students.
            </p>
          ) : studentsQ.isError ? (
            <p className="text-xs text-danger">{errorMessage(studentsQ.error)}</p>
          ) : (
            <RiskStudentsTable students={studentsQ.data ?? []} />
          )}
        </ChartCard>
      </div>
    </section>
  );
}
