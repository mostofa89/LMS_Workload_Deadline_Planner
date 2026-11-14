"use client";

// Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import { CalendarClock, CheckCircle2, Percent, GraduationCap } from "lucide-react";
import { StatCard } from "@/components/common/stat-card";
import { Progress } from "@/components/ui/progress";
import type { ParentSummary } from "./parent-shared";
import { gpaDeltaPercent } from "./parent-shared";

// ============================================================
// Family Portal — calm KPI row (read-only summary)
// ============================================================

export function ParentKpis({ summary }: { summary: ParentSummary }) {
  const done = summary.assignmentsCompleted;
  const total = summary.assignmentsTotal;
  const pct = done !== null && total ? Math.round((done / total) * 100) : 0;
  const upcoming = summary.upcomingDeadlines.filter((d) => !d.submitted).length;
  const delta = gpaDeltaPercent(summary.gpaTrend);

  return (
    <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
      <StatCard
        label="Overall GPA"
        value={summary.gpa !== null ? summary.gpa.toFixed(2) : "Not shared"}
        icon={GraduationCap}
        iconClassName="bg-brand-soft text-brand"
        delta={summary.gpa !== null ? delta : undefined}
        deltaLabel="vs six months ago"
      />
      <StatCard
        label="Workload this week"
        value={summary.workloadLevel ? summary.workloadLevel[0].toUpperCase() + summary.workloadLevel.slice(1) : "Not shared"}
        icon={Percent}
        iconClassName="bg-success-soft text-success"
        footer={<p className="text-[11px] text-muted-foreground">Estimated from deadlines and effort</p>}
      />
      <StatCard
        label="Assignments completed"
        value={done !== null && total !== null ? `${done}/${total}` : "Not shared"}
        icon={CheckCircle2}
        iconClassName="bg-info-soft text-info"
        footer={<Progress value={pct} className="mt-2 h-1.5" aria-label={`${pct}% of assignments completed`} />}
      />
      <StatCard
        label="Upcoming deadlines"
        value={upcoming}
        icon={CalendarClock}
        iconClassName="bg-warning-soft text-warning"
        footer={
          <p className="text-[11px] text-muted-foreground">
            {upcoming > 0 ? `${upcoming} not submitted yet` : "Nothing due in the next 7 days"}
          </p>
        }
      />
    </div>
  );
}
