"use client";

// Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)

import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, Clock, Target } from "lucide-react";
import { api } from "@/lib/api";
import { StatusBadge } from "@/components/common/badges";
import { ProgressRing } from "@/components/common/progress-ring";
import { Progress } from "@/components/ui/progress";
import { ChartSkeleton } from "@/components/common/states";
import { cn } from "@/lib/utils";
import { useMounted } from "./use-mounted";

// ============================================================
// Study Goal — weekly focus-hours ring, goal progress bar and
// a small daily breakdown for the current week.
// ============================================================

const TARGET_HOURS = 30;

export function StudyGoalPanel() {
  const mounted = useMounted();
  const studyHoursQ = useQuery({ queryKey: ["study-hours"], queryFn: api.getStudyHours });
  const weekly = studyHoursQ.data;

  if (!weekly) {
    return <ChartSkeleton />;
  }

  const completed = Math.round(weekly.reduce((s, d) => s + d.hours, 0) * 10) / 10;
  const pct = Math.min(100, Math.round((completed / TARGET_HOURS) * 100));
  const remaining = Math.max(0, Math.round((TARGET_HOURS - completed) * 10) / 10);
  const todayIdx = mounted ? (new Date().getDay() + 6) % 7 : -1;
  const maxHours = Math.max(...weekly.map((d) => d.hours));

  return (
    <div className="flex flex-col rounded-xl border border-border/70 bg-card p-5 shadow-card">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-foreground">Study Goal</h3>
          <p className="mt-0.5 text-xs text-muted-foreground">Weekly focus hours</p>
        </div>
        <StatusBadge tone={pct >= 75 ? "success" : "warning"}>
          {pct >= 75 ? "On track" : "Needs focus"}
        </StatusBadge>
      </div>

      <div className="mt-4 flex flex-1 flex-col items-center justify-center py-1">
        <ProgressRing value={pct} size={132} strokeWidth={11} color="#1A56DB">
          <p className="text-xl font-semibold tracking-tight text-foreground">{completed}h</p>
          <p className="text-[11px] text-muted-foreground">of {TARGET_HOURS}h goal</p>
        </ProgressRing>
        <p className="mt-2.5 text-[11px] text-muted-foreground">
          {remaining > 0 ? `${remaining}h left to hit this week's goal` : "Weekly goal achieved — great work!"}
        </p>
      </div>

      <div className="mt-4 space-y-2.5">
        <div className="flex items-center justify-between text-xs">
          <span className="flex items-center gap-1.5 text-muted-foreground">
            <Target className="h-3.5 w-3.5 text-brand" aria-hidden="true" /> Target hours
          </span>
          <span className="font-medium text-foreground">{TARGET_HOURS}h</span>
        </div>
        <div className="flex items-center justify-between text-xs">
          <span className="flex items-center gap-1.5 text-muted-foreground">
            <CheckCircle2 className="h-3.5 w-3.5 text-success" aria-hidden="true" /> Completed
          </span>
          <span className="font-medium text-foreground">{completed}h</span>
        </div>
        <div className="flex items-center justify-between text-xs">
          <span className="flex items-center gap-1.5 text-muted-foreground">
            <Clock className="h-3.5 w-3.5 text-warning" aria-hidden="true" /> Remaining
          </span>
          <span className="font-medium text-foreground">{remaining}h</span>
        </div>

        <div>
          <div className="mb-1.5 flex items-center justify-between">
            <p className="text-[11px] text-muted-foreground">Weekly goal progress</p>
            <p className="text-[11px] font-medium text-foreground">{pct}%</p>
          </div>
          <Progress value={pct} className="h-2" />
        </div>

        <div>
          <p className="mb-1.5 text-[11px] text-muted-foreground">Daily breakdown</p>
          <div className="flex items-end justify-between gap-1.5">
            {weekly.map((d, i) => (
              <div key={d.day} className="flex flex-1 flex-col items-center gap-1">
                <div className="flex h-12 w-full items-end justify-center rounded-md bg-muted/60">
                  <div
                    className={cn(
                      "w-full max-w-6 rounded-sm transition-all",
                      i === todayIdx ? "bg-brand" : "bg-brand/50",
                    )}
                    style={{ height: `${Math.max(12, (d.hours / maxHours) * 100)}%` }}
                    title={`${d.day}: ${d.hours}h`}
                  />
                </div>
                <span
                  className={cn(
                    "text-[10px]",
                    i === todayIdx ? "font-semibold text-brand" : "text-muted-foreground",
                  )}
                >
                  {d.day[0]}
                </span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
