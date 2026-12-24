"use client";

// Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)

import { useQuery } from "@tanstack/react-query";
import { CalendarX2, GraduationCap, Hourglass } from "lucide-react";
import { SectionTitle } from "@/components/common/page-header";
import { SeverityBadge, SeverityCard } from "@/components/common/badges";
import { TableSkeleton } from "@/components/common/states";
import { api } from "@/lib/api";
import { useCapabilities } from "@/hooks/use-capabilities";
import type { DepartmentPerformanceRow } from "@/lib/api-remote";
import { oldestPendingAgeDays } from "./coordinator-kpis";


/**
 * Department coordination alerts — derived deterministically from
 * exam schedule, pending swap queue and course risk data.
 * The exam feed needs exams.access (registrar capability) — the
 * card degrades gracefully for roles without it instead of 403ing.
 */
export function CoordinationAlerts() {
  const { can } = useCapabilities();
  const examsQ = useQuery({ queryKey: ["exams"], queryFn: () => api.getExams(), enabled: can("exams.access") });
  const swapsQ = useQuery({ queryKey: ["deadline-swaps"], queryFn: () => api.getDeadlineSwaps() });
  const perfQ = useQuery({ queryKey: ["dept-course-performance"], queryFn: () => api.getDepartmentCoursePerformance() });

  if (swapsQ.isLoading || perfQ.isLoading || (can("exams.access") && examsQ.isLoading)) {
    return (
      <div className="space-y-3">
        <TableSkeleton rows={3} />
      </div>
    );
  }

  const exams = examsQ.data ?? [];
  const swaps = swapsQ.data ?? [];
  const perf = perfQ.data ?? [];

  const clashExam = exams.find((e) => e.status === "clash");
  const hotspot = [...perf].sort((a, b) => b.atRisk - a.atRisk)[0];
  const pendingSwaps = swaps.filter((s) => s.status === "pending");
  const oldestDays = oldestPendingAgeDays(pendingSwaps);

  return (
    <div className="space-y-3">
      {clashExam && (
        <SeverityCard severity="critical">
          <div className="flex items-start justify-between gap-2">
            <div className="flex min-w-0 items-start gap-2.5">
              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-danger-soft text-danger">
                <CalendarX2 className="h-4 w-4" />
              </span>
              <div className="min-w-0">
                <p className="text-[13px] font-semibold text-foreground">Exam hall clash detected</p>
                <p className="mt-0.5 text-[11px] leading-relaxed text-muted-foreground">
                  {clashExam.courseCode} exam clashes with {clashExam.clashWith}. Coordinate with the registrar before publishing the schedule.
                </p>
              </div>
            </div>
            <SeverityBadge severity="critical" />
          </div>
        </SeverityCard>
      )}

      {hotspot && (
        <SeverityCard severity="high">
          <div className="flex items-start justify-between gap-2">
            <div className="flex min-w-0 items-start gap-2.5">
              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-warning-soft text-warning">
                <GraduationCap className="h-4 w-4" />
              </span>
              <div className="min-w-0">
                <p className="text-[13px] font-semibold text-foreground">At-risk concentration: {hotspot.code}</p>
                <p className="mt-0.5 text-[11px] leading-relaxed text-muted-foreground">
                  {hotspot.name} carries {hotspot.atRisk} at-risk students at {hotspot.avgScore}% average. Consider tutorial reinforcement before the week-8 midterm.
                </p>
              </div>
            </div>
            <SeverityBadge severity="high" />
          </div>
        </SeverityCard>
      )}

      {pendingSwaps.length > 0 && (
        <SeverityCard severity="medium">
          <div className="flex items-start justify-between gap-2">
            <div className="flex min-w-0 items-start gap-2.5">
              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-info-soft text-info">
                <Hourglass className="h-4 w-4" />
              </span>
              <div className="min-w-0">
                <p className="text-[13px] font-semibold text-foreground">{pendingSwaps.length} swap requests awaiting decision</p>
                <p className="mt-0.5 text-[11px] leading-relaxed text-muted-foreground">
                  Oldest waiting {oldestDays} day{oldestDays === 1 ? "" : "s"}. Timely decisions unlock instructor planning for weeks 9–12.
                </p>
              </div>
            </div>
            <SeverityBadge severity="medium" />
          </div>
        </SeverityCard>
      )}
    </div>
  );
}
