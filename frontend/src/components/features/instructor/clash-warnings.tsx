"use client";

// Feature F13 / FR-13 — Deadline Clash and Overload Detection (Owner: Member 3)

import { useRouter } from "next/navigation";

import { useQuery } from "@tanstack/react-query";
import { toast } from "sonner";
import { BellRing, CalendarClock, Layers } from "lucide-react";
import { SeverityBadge, SeverityCard } from "@/components/common/badges";
import { Button } from "@/components/ui/button";
import { api } from "@/lib/api";
import { useAuth } from "@/contexts/auth-context";
import { fmtDateTime, instructorNameOf } from "./instructor-shared";

// ============================================================
// Deadline clash warnings — severity cards for the instructor's
// courses (or generic workload clashes), with escalation action.
// ============================================================


export function ClashWarnings() {
  const router = useRouter();
  const { user } = useAuth();
  const alertsQ = useQuery({ queryKey: ["clash-alerts"], queryFn: () => api.getClashAlerts() });
  const coursesQ = useQuery({ queryKey: ["courses"], queryFn: () => api.getCourses() });

  if (alertsQ.isLoading || coursesQ.isLoading) {
    return (
      <div className="space-y-3">
        {Array.from({ length: 2 }).map((_, i) => (
          <div key={i} className="h-32 animate-pulse rounded-lg border border-border/70 bg-card" />
        ))}
      </div>
    );
  }

  const instructorName = instructorNameOf(user);
  const myCodes = new Set((coursesQ.data ?? []).filter((c) => c.instructor === instructorName).map((c) => c.code));
  const alerts = (alertsQ.data ?? []).filter(
    (a) => a.affectedCourses.some((code) => myCodes.has(code)) || a.type === "excessive_workload",
  );

  if (alerts.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center rounded-lg border border-dashed border-border bg-card/50 px-4 py-10 text-center">
        <p className="text-xs text-muted-foreground">No deadline clashes detected in your courses.</p>
      </div>
    );
  }

  return (
    <div className="space-y-3">
      {alerts.map((alert) => (
        <SeverityCard key={alert.id} severity={alert.severity}>
          <div className="flex items-start justify-between gap-2">
            <h4 className="text-[13px] font-semibold leading-snug text-foreground">{alert.title}</h4>
            <SeverityBadge severity={alert.severity} />
          </div>
          <div className="mt-2 flex flex-wrap items-center gap-1.5">
            {alert.affectedCourses.map((code) => (
              <span key={code} className="rounded-md bg-muted px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground">
                {code}
              </span>
            ))}
            <span className="inline-flex items-center gap-1 rounded-md bg-warning-soft px-1.5 py-0.5 text-[10px] font-medium text-warning">
              <Layers className="h-3 w-3" />
              {alert.combinedWorkloadHours}h combined
            </span>
          </div>
          {alert.conflictingDeadlines.length > 0 && (
            <ul className="mt-2 space-y-1">
              {alert.conflictingDeadlines.map((d, index) => (
                <li key={`${d.title}-${d.dueAt}-${index}`} className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
                  <CalendarClock className="h-3 w-3 shrink-0 text-warning" />
                  <span className="truncate">{d.title} — {fmtDateTime(d.dueAt)}</span>
                </li>
              ))}
            </ul>
          )}
          <p className="mt-2 line-clamp-2 text-[11px] leading-relaxed text-muted-foreground">{alert.recommendation}</p>
          <Button
            size="sm"
            variant="outline"
            className="mt-3 h-7 gap-1.5 px-2.5 text-xs"
            onClick={() => router.push("/assessments")}
          >
            <BellRing className="h-3 w-3" />
            Propose a new date
          </Button>
        </SeverityCard>
      ))}
    </div>
  );
}
