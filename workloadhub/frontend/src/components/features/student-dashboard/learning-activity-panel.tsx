"use client";

// Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)

import { useQuery } from "@tanstack/react-query";
import { ChartCard } from "@/components/charts/chart-card";
import { GroupedBarChart } from "@/components/charts/charts";
import { ChartSkeleton } from "@/components/common/states";
import { api } from "@/lib/api";
import { StatTile } from "@/components/common/stat-tile";

// ============================================================
// Learning Activity — grouped bars (study hours + completed
// tasks per month) with three derived mini stats below.
// ============================================================

export function LearningActivityPanel() {
  const monthlyQ = useQuery({ queryKey: ["monthly-activity"], queryFn: api.getMonthlyActivity });
  const studyHoursQ = useQuery({ queryKey: ["study-hours"], queryFn: api.getStudyHours });
  const monthly = monthlyQ.data;
  const weekly = studyHoursQ.data;

  if (!monthly || !weekly) {
    return <ChartSkeleton />;
  }

  const totalTasks = monthly.reduce((s, m) => s + m.tasks, 0);
  const totalHours = monthly.reduce((s, m) => s + m.hours, 0);
  const consistency = Math.round(
    (weekly.filter((d) => d.hours >= 2).length / weekly.length) * 100,
  );
  const avgDaily = Math.round((weekly.reduce((s, d) => s + d.hours, 0) / 7) * 10) / 10;

  const stats = [
    { label: "Tasks completed · 6 mo", value: String(totalTasks) },
    { label: "Study consistency", value: `${consistency}%` },
    { label: "Avg daily study", value: `${avgDaily}h` },
  ];

  return (
    <ChartCard
      title="Learning Activity"
      description={`Study hours and completed tasks by month · ${totalHours}h total`}
    >
      <GroupedBarChart
        data={monthly as unknown as Record<string, unknown>[]}
        xKey="month"
        series={[
          { key: "hours", color: "#1A56DB", label: "Study hours" },
          { key: "tasks", color: "#8B5CF6", label: "Tasks completed" },
        ]}
        height={216}
      />
      <div className="mt-4 grid grid-cols-3 gap-3">
        {stats.map((s) => (
          <StatTile key={s.label} value={s.value} label={s.label} />
        ))}
      </div>
    </ChartCard>
  );
}
