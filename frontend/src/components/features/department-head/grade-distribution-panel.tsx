"use client";

// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import { useQuery } from "@tanstack/react-query";
import { Bar, BarChart, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { ChartCard } from "@/components/charts/chart-card";
import { ChartTooltipContainer } from "@/components/charts/chart-card";
import { ChartSkeleton } from "@/components/common/states";
import { api } from "@/lib/api";

const GRADE_COLORS: Record<string, string> = {
  A: "#10B981",
  B: "#1A56DB",
  C: "#F59E0B",
  D: "#F97316",
  F: "#EF4444",
};

/** Panel 6 — Student performance distribution (grade A–F counts). */
export function GradeDistributionPanel() {
  const analyticsQ = useQuery({ queryKey: ["submission-analytics"], queryFn: () => api.getSubmissionAnalytics() });

  const data = analyticsQ.data?.gradeDistribution ?? [];
  const totalGrades = data.reduce((s, d) => s + d.count, 0);
  const passing = data.filter((d) => d.grade !== "F").reduce((s, d) => s + d.count, 0);

  return (
    <ChartCard
      title="Student performance distribution"
      description="Grade spread across graded submissions this term"
      actions={
        <span className="rounded-full bg-muted px-2 py-0.5 text-[11px] font-medium text-muted-foreground">
          {passing}/{totalGrades} passing
        </span>
      }
    >
      {analyticsQ.isLoading ? (
        <ChartSkeleton className="border-0 shadow-none" />
      ) : (
        <ResponsiveContainer width="100%" height={240}>
          <BarChart data={data} margin={{ top: 8, right: 8, left: -20, bottom: 0 }}>
            <XAxis dataKey="grade" axisLine={false} tickLine={false} tick={{ fill: "var(--muted-foreground)", fontSize: 11 }} />
            <YAxis axisLine={false} tickLine={false} tick={{ fill: "var(--muted-foreground)", fontSize: 11 }} width={44} />
            <Tooltip
              cursor={{ fill: "rgba(148,163,184,0.08)" }}
              content={({ active, payload, label }) =>
                active && payload?.length ? (
                  <ChartTooltipContainer>
                    <p className="text-xs font-semibold text-foreground">Grade {label}</p>
                    <p className="mt-0.5 text-[11px] text-muted-foreground">
                      {payload[0].value} students · {totalGrades ? Math.round(((payload[0].value as number) / totalGrades) * 100) : 0}%
                    </p>
                  </ChartTooltipContainer>
                ) : null
              }
            />
            <Bar dataKey="count" radius={[4, 4, 0, 0]} maxBarSize={40} animationDuration={800}>
              {data.map((d) => (
                <Cell key={d.grade} fill={GRADE_COLORS[d.grade] ?? "#1A56DB"} />
              ))}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      )}
    </ChartCard>
  );
}
