"use client";

// Feature F13 / FR-13 — Deadline Clash and Overload Detection (Owner: Member 3)

import { useQuery } from "@tanstack/react-query";
import { Bell, CalendarDays } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { SeverityBadge, SeverityCard } from "@/components/common/badges";
import { ChartCard } from "@/components/charts/chart-card";
import { TableSkeleton } from "@/components/common/states";
import { api } from "@/lib/api";
import { fmtDate, dueLabel } from "@/components/features/instructor/instructor-shared";

export function ConflictAlerts() {
  const clashesQ = useQuery({ queryKey: ["clash-alerts"], queryFn: () => api.getClashAlerts() });

  const clashes = clashesQ.data ?? [];
  const affected = Array.from(new Set(clashes.flatMap((c) => c.affectedCourses)));


  return (
    <ChartCard
      title="Deadline conflict alerts"
      description="Detected clashes across coordinated courses — read-only analysis"
      actions={affected.length ? <span className="text-[11px] text-muted-foreground">{affected.length} courses affected</span> : undefined}
      contentClassName="space-y-3"
    >
      {clashesQ.isLoading ? (
        <TableSkeleton rows={3} className="border-0 shadow-none" />
      ) : clashes.length === 0 ? (
        <p className="py-8 text-center text-xs text-muted-foreground">No conflicts detected this week.</p>
      ) : (
        clashes.map((alert) => (
          <SeverityCard key={alert.id} severity={alert.severity}>
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <p className="text-[13px] font-semibold text-foreground">{alert.title}</p>
                <div className="mt-1 flex flex-wrap items-center gap-1">
                  {alert.affectedCourses.map((code) => (
                    <span key={code} className="rounded bg-muted px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground">
                      {code}
                    </span>
                  ))}
                  <span className="text-[10px] text-muted-foreground">· ~{alert.combinedWorkloadHours}h combined</span>
                </div>
              </div>
              <SeverityBadge severity={alert.severity} />
            </div>
            {alert.conflictingDeadlines.length > 0 && (
              <ul className="mt-2 space-y-1">
                {alert.conflictingDeadlines.map((d, index) => (
                  <li key={`${d.title}-${d.dueAt}-${index}`} className="flex items-center justify-between gap-2 text-[11px] text-muted-foreground">
                    <span className="flex min-w-0 items-center gap-1.5">
                      <CalendarDays className="h-3 w-3 shrink-0" />
                      <span className="truncate">{d.title}</span>
                    </span>
                    <span className="shrink-0 whitespace-nowrap font-medium">{fmtDate(d.dueAt)} · {dueLabel(d.dueAt)}</span>
                  </li>
                ))}
              </ul>
            )}
            <p className="mt-2 rounded-md bg-muted/60 px-2.5 py-1.5 text-[11px] leading-relaxed text-muted-foreground">
              <span className="font-semibold text-foreground">Recommendation · </span>
              {alert.recommendation}
            </p>
          </SeverityCard>
        ))
      )}
    </ChartCard>
  );
}
