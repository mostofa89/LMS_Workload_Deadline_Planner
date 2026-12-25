"use client";

// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import { useQuery } from "@tanstack/react-query";
import { ListChecks } from "lucide-react";
import { EmptyState } from "@/components/common/states";
import { Skeleton } from "@/components/ui/skeleton";
import { Progress } from "@/components/ui/progress";
import { api } from "@/lib/api";
import { AssessmentStatusBadge, TypeBadge, dueLabel } from "@/components/features/instructor/instructor-shared";

// ============================================================
// TA — project milestones with live submission progress.
// ============================================================

export function TaMilestones() {
  const assessmentsQ = useQuery({ queryKey: ["assessments"], queryFn: () => api.getAssessments() });

  if (assessmentsQ.isLoading) {
    return (
      <div className="space-y-3">
        {Array.from({ length: 2 }).map((_, i) => (
          <Skeleton key={i} className="h-20 rounded-lg" />
        ))}
      </div>
    );
  }

  const milestones = (assessmentsQ.data ?? [])
    .filter((a) => a.type === "project_milestone")
    .sort((a, b) => new Date(a.dueAt).getTime() - new Date(b.dueAt).getTime());

  if (milestones.length === 0) {
    return <EmptyState icon={ListChecks} title="No project milestones" description="No milestone-type assessments are scheduled." className="py-8" />;
  }

  return (
    <div className="space-y-3">
      {milestones.map((m) => {
        const pct = m.totalStudents ? Math.round((m.submissionsCount / m.totalStudents) * 100) : 0;
        return (
          <div key={m.id} className="rounded-lg border border-border/60 bg-card p-3 transition-shadow hover:shadow-card-hover">
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <p className="truncate text-[13px] font-medium text-foreground">{m.title}</p>
                <p className="text-[11px] text-muted-foreground">
                  {m.courseCode} · due {dueLabel(m.dueAt)} · weight {m.weightage}%
                </p>
              </div>
              <div className="flex shrink-0 flex-col items-end gap-1">
                <TypeBadge type={m.type} />
                <AssessmentStatusBadge status={m.status} />
              </div>
            </div>
            <div className="mt-2 flex items-center gap-3">
              <Progress value={pct} className="h-1.5 flex-1" />
              <span className="shrink-0 text-[11px] text-muted-foreground">
                <span className="font-medium text-foreground">{m.submissionsCount}</span>/{m.totalStudents} teams ({pct}%)
              </span>
            </div>
          </div>
        );
      })}
    </div>
  );
}
