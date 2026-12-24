"use client";

// Feature F29 / FR-29 — Advising and Interventions [extra feature, no owner in the team table]

import { useQuery } from "@tanstack/react-query";
import { SectionTitle } from "@/components/common/page-header";
import { StatusBadge } from "@/components/common/badges";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { initialsOf, timeAgo } from "@/components/features/instructor/instructor-shared";
import { INTERVENTION_LABEL, INTERVENTION_TONE, RISK_BAR_COLOR } from "./advisor-utils";

const DOT_TONE: Record<string, string> = {
  success: "bg-success",
  info: "bg-info",
  purple: "bg-purple",
  neutral: "bg-muted-foreground/40",
};

/** Right rail — recent intervention activity across the monitored cohort. */
export function InterventionsTimeline() {
  const studentsQ = useQuery({ queryKey: ["students-at-risk"], queryFn: () => api.getStudentsAtRisk() });

  const entries = (studentsQ.data ?? [])
    .filter((s) => s.lastIntervention)
    .sort((a, b) => new Date(b.lastIntervention!).getTime() - new Date(a.lastIntervention!).getTime());

  return (
    <div>
      <SectionTitle title="Recent interventions" description="Latest advisor actions on the monitored cohort" />
      {studentsQ.isLoading ? (
        <div className="space-y-3">
          <Skeleton className="h-12 rounded-lg" />
          <Skeleton className="h-12 rounded-lg" />
          <Skeleton className="h-12 rounded-lg" />
        </div>
      ) : entries.length === 0 ? (
        <p className="rounded-xl border border-dashed border-border bg-card/50 px-4 py-6 text-center text-xs text-muted-foreground">
          No interventions logged yet.
        </p>
      ) : (
        <ol className="relative space-y-4 border-l border-border/70 pl-4">
          {entries.map((s) => {
            const status = s.interventionStatus ?? "none";
            const tone = INTERVENTION_TONE[status];
            return (
              <li key={s.id} className="relative">
                <span
                  className={`absolute -left-[21px] top-1 h-2.5 w-2.5 rounded-full ring-2 ring-white ${DOT_TONE[tone]}`}
                  style={status === "meeting_scheduled" ? { background: RISK_BAR_COLOR[s.riskLevel] } : undefined}
                />
                <div className="flex flex-wrap items-center justify-between gap-1.5">
                  <div className="flex min-w-0 items-center gap-2">
                    <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-muted text-[9px] font-semibold text-muted-foreground">
                      {initialsOf(s.name)}
                    </span>
                    <div className="min-w-0">
                      <p className="truncate text-[12px] font-medium text-foreground">{s.name}</p>
                      <p className="text-[10px] text-muted-foreground">{timeAgo(s.lastIntervention!)} · {s.program ?? s.department}</p>
                    </div>
                  </div>
                  <StatusBadge tone={tone}>{INTERVENTION_LABEL[status]}</StatusBadge>
                </div>
              </li>
            );
          })}
        </ol>
      )}
    </div>
  );
}
