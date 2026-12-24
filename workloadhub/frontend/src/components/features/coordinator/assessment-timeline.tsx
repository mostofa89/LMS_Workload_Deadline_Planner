"use client";

// Feature F15 / FR-15 — Cross-Course Workload Balancing (Owner: Member 3)

import { useQuery } from "@tanstack/react-query";
import { ChartCard } from "@/components/charts/chart-card";
import { ChartSkeleton } from "@/components/common/states";
import { StatusBadge } from "@/components/common/badges";
import { api } from "@/lib/api";
import type { Assessment } from "@/types";
import { fmtDate, dueLabel, TypeBadge } from "@/components/features/instructor/instructor-shared";

export function AssessmentTimeline() {
  const assessmentsQ = useQuery({ queryKey: ["assessments"], queryFn: () => api.getAssessments() });
  const coursesQ = useQuery({ queryKey: ["courses"], queryFn: () => api.getCourses() });

  if (assessmentsQ.isLoading || coursesQ.isLoading) {
    return (
      <ChartCard title="Assessment calendar timeline" description="All coordinated assessments ordered by due date">
        <ChartSkeleton className="border-0 shadow-none" />
      </ChartCard>
    );
  }

  const courseColor = new Map((coursesQ.data ?? []).map((c) => [c.id, c.color]));
  const sorted = [...(assessmentsQ.data ?? [])].sort(
    (a, b) => new Date(a.dueAt).getTime() - new Date(b.dueAt).getTime(),
  );

  return (
    <ChartCard
      title="Assessment calendar timeline"
      description="All coordinated assessments ordered by due date, with submission progress"
      actions={
        <StatusBadge tone="neutral" dot={false}>
          {sorted.length} assessments
        </StatusBadge>
      }
    >
      <div className="max-h-[360px] space-y-2.5 overflow-y-auto pr-1 scroll-slim">
        {sorted.map((a: Assessment) => {
          const pct = a.totalStudents ? Math.round((a.submissionsCount / a.totalStudents) * 100) : 0;
          const color = courseColor.get(a.courseId) ?? "#1A56DB";
          return (
            <div key={a.id} className="rounded-lg border border-border/60 bg-card px-3 py-2.5 transition-colors hover:bg-brand-soft/20">
              <div className="flex items-center gap-2.5">
                <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: color }} />
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <p className="truncate text-[13px] font-medium text-foreground">{a.title}</p>
                    <TypeBadge type={a.type} />
                    <span className="hidden text-[10px] font-medium text-muted-foreground sm:inline">{a.courseCode}</span>
                  </div>
                  {/* submission rate bar */}
                  <div className="mt-1.5 flex items-center gap-2">
                    <div className="h-1.5 w-full max-w-[220px] overflow-hidden rounded-full bg-muted">
                      <div
                        className="h-full rounded-full transition-all duration-700"
                        style={{ width: `${pct}%`, background: color }}
                      />
                    </div>
                    <span className="whitespace-nowrap text-[10px] text-muted-foreground">
                      {a.submissionsCount}/{a.totalStudents} submitted · {pct}%
                    </span>
                  </div>
                </div>
                <div className="shrink-0 text-right">
                  <p className="text-[13px] font-semibold text-foreground">{fmtDate(a.dueAt)}</p>
                  <p className="text-[10px] text-muted-foreground">{dueLabel(a.dueAt)}</p>
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </ChartCard>
  );
}
