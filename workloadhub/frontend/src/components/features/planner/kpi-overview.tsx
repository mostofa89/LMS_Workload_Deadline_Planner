"use client";

// Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)

import { useQuery } from "@tanstack/react-query";
import { motion } from "framer-motion";
import { CalendarClock, CheckCircle2, Gauge, Hourglass, Layers } from "lucide-react";
import { StatCard } from "@/components/common/stat-card";
import { StatCardSkeletons } from "@/components/common/states";
import { WorkloadBadge } from "@/components/common/badges";
import { api } from "@/lib/api";
import { useCapabilities } from "@/hooks/use-capabilities";
import { dayKey, fmtHour, weeklyStatus } from "./planner-utils";
import { FadeIn } from "@/components/common/fade-in";

const WEEKLY_CAPACITY = 30;

const STATUS_BAR_COLORS: Record<string, string> = {
  light: "bg-success",
  moderate: "bg-info",
  heavy: "bg-warning",
  overloaded: "bg-danger",
};

export function KpiOverview() {
  const cellsQ = useQuery({ queryKey: ["workload-cells"], queryFn: () => api.getWorkloadCells() });
  // Timer sessions need planner.access (student-only capability).
  // /workload is shared with instructor / coordinator / department_head,
  // so gate the query instead of letting it 403 — focus hours stay 0.
  const { can } = useCapabilities();
  const sessionsQ = useQuery({
    queryKey: ["timer-sessions"],
    queryFn: () => api.getTimerSessions(),
    enabled: can("planner.access"),
  });

  if (cellsQ.isLoading || sessionsQ.isLoading) {
    return (
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-5">
        <StatCardSkeletons count={5} />
      </div>
    );
  }

  const cells = cellsQ.data ?? [];
  const sessions = sessionsQ.data ?? [];

  // Next 7 days (today .. today+6) from the workload cells
  const today = new Date();
  const weekKeys = new Set<string>();
  for (let i = 0; i < 7; i++) {
    const d = new Date(today);
    d.setDate(d.getDate() + i);
    weekKeys.add(dayKey(d));
  }
  const weekCells = cells.filter((c) => weekKeys.has(dayKey(c.date)));
  const totalHours = Math.round(weekCells.reduce((s, c) => s + c.hours, 0) * 10) / 10;
  const completedHours = Math.round((sessions.reduce((s, x) => s + x.minutes, 0) / 60) * 10) / 10;
  const remainingHours = Math.max(0, Math.round((WEEKLY_CAPACITY - completedHours) * 10) / 10);
  const status = weeklyStatus(totalHours);
  const usedPct = Math.min(100, Math.round((totalHours / WEEKLY_CAPACITY) * 100));

  return (
    <FadeIn className="space-y-3">
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-5">
        <StatCard
          label="Estimated workload · this week"
          value={fmtHour(totalHours)}
          icon={Layers}
          iconClassName="bg-brand-soft text-brand"
          footer={<span className="text-[11px] text-muted-foreground">{weekCells.reduce((s, c) => s + c.assignments, 0)} active deadlines ahead</span>}
        />
        <StatCard
          label="Available study hours"
          value={`${WEEKLY_CAPACITY}h`}
          icon={Gauge}
          iconClassName="bg-purple-soft text-purple"
          footer={<span className="text-[11px] text-muted-foreground">Weekly capacity plan</span>}
        />
        <StatCard
          label="Completed study hours"
          value={fmtHour(completedHours)}
          icon={CheckCircle2}
          iconClassName="bg-success-soft text-success"
          footer={<span className="text-[11px] text-muted-foreground">{sessions.length} logged sessions</span>}
        />
        <StatCard
          label="Remaining study hours"
          value={fmtHour(remainingHours)}
          icon={Hourglass}
          iconClassName="bg-info-soft text-info"
          footer={<span className="text-[11px] text-muted-foreground">{Math.round((remainingHours / WEEKLY_CAPACITY) * 100)}% of capacity left</span>}
        />
        {/* Status card — badge as the headline value, kept height-aligned with StatCards */}
        <div className="group relative rounded-xl border border-border/70 bg-card p-4 shadow-card transition-all duration-200">
          <div className="flex items-start justify-between gap-2">
            <div className="min-w-0">
              <p className="truncate text-xs font-medium text-muted-foreground">Workload status</p>
              <div className="mt-1.5 flex h-8 items-center">
                <WorkloadBadge status={status} />
              </div>
            </div>
            <div
              className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-lg ${
                status === "overloaded"
                  ? "bg-danger-soft text-danger"
                  : status === "heavy"
                    ? "bg-warning-soft text-warning"
                    : status === "moderate"
                      ? "bg-info-soft text-info"
                      : "bg-success-soft text-success"
              }`}
            >
              <CalendarClock size={18} className="h-4.5 w-4.5" />
            </div>
          </div>
          <div className="mt-2 text-[11px] text-muted-foreground">{fmtHour(totalHours)} vs {WEEKLY_CAPACITY}h capacity</div>
        </div>
      </div>

      {/* Weekly capacity bar */}
      <div className="flex items-center gap-3 rounded-xl border border-border/70 bg-card px-4 py-2.5 shadow-card">
        <span className="text-[11px] font-medium whitespace-nowrap text-muted-foreground">Weekly capacity</span>
        <div className="h-2 flex-1 overflow-hidden rounded-full bg-muted">
          <motion.div
            initial={{ width: 0 }}
            animate={{ width: `${usedPct}%` }}
            transition={{ duration: 0.9, ease: [0.22, 1, 0.36, 1] }}
            className={`h-full rounded-full ${STATUS_BAR_COLORS[status]}`}
          />
        </div>
        <span className="text-[11px] font-semibold whitespace-nowrap text-foreground">
          {fmtHour(totalHours)} <span className="font-normal text-muted-foreground">of {WEEKLY_CAPACITY}h · {usedPct}%</span>
        </span>
      </div>
    </FadeIn>
  );
}
