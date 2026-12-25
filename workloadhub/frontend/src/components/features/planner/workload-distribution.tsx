"use client";

// Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)

import { useQuery } from "@tanstack/react-query";
import { ArrowDownRight, ArrowUpRight, Minus, TrendingDown, TrendingUp } from "lucide-react";
import { DonutChart, SimpleLegend } from "@/components/charts/charts";
import { ChartCard } from "@/components/charts/chart-card";
import { ChartSkeleton } from "@/components/common/states";
import { api } from "@/lib/api";
import { dayKey, fmtHour, daysOfThisWeek, startOfWeek } from "./planner-utils";

export function WorkloadDistribution() {
  const distQ = useQuery({ queryKey: ["workload-by-course"], queryFn: () => api.getWorkloadByCourse() });
  const cellsQ = useQuery({ queryKey: ["workload-cells"], queryFn: () => api.getWorkloadCells() });

  if (distQ.isLoading || cellsQ.isLoading) {
    return <ChartSkeleton className="h-full" />;
  }

  const dist = distQ.data ?? [];
  const cells = cellsQ.data ?? [];

  const donutData = dist.map((d) => ({ name: d.courseCode, value: d.estimatedHours, color: d.courseColor }));

  // Day stats from the current week (Mon..Sun)
  const monday = startOfWeek(new Date());
  const weekDays = daysOfThisWeek();
  const weekTotals = weekDays.map((d) => {
    const key = dayKey(d);
    const cell = cells.find((c) => dayKey(c.date) === key);
    return { label: d.toLocaleDateString("en-US", { weekday: "short" }), hours: cell?.hours ?? 0 };
  });
  const busiest = weekTotals.reduce((a, b) => (b.hours > a.hours ? b : a));
  const quietest = weekTotals.reduce((a, b) => (b.hours < a.hours ? b : a));

  // Week-over-week delta: current week vs previous week totals
  const prevMonday = new Date(monday);
  prevMonday.setDate(prevMonday.getDate() - 7);
  const sumWeek = (start: Date) => {
    let total = 0;
    for (let i = 0; i < 7; i++) {
      const d = new Date(start);
      d.setDate(d.getDate() + i);
      total += cells.find((c) => dayKey(c.date) === dayKey(d))?.hours ?? 0;
    }
    return Math.round(total * 10) / 10;
  };
  const thisWeek = sumWeek(monday);
  const prevWeek = sumWeek(prevMonday);
  const deltaPct = prevWeek > 0 ? Math.round(((thisWeek - prevWeek) / prevWeek) * 100) : 0;

  return (
    <ChartCard
      title="Workload Distribution"
      description="Estimated hours by course · current week"
      actions={
        <span className="inline-flex items-center gap-1 rounded-full bg-info-soft px-2 py-0.5 text-[11px] font-medium text-info">
          {deltaPct > 0 ? <TrendingUp className="h-3 w-3" /> : deltaPct < 0 ? <TrendingDown className="h-3 w-3" /> : <Minus className="h-3 w-3" />}
          {deltaPct > 0 ? "+" : ""}{deltaPct}% WoW
        </span>
      }
      className="h-full"
    >
      <div className="grid grid-cols-1 gap-5 md:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
        <div className="relative">
          <DonutChart data={donutData} height={190} innerRadius={56} outerRadius={84} unit="h" />
          <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center">
            <span className="text-[10px] font-medium uppercase tracking-wide text-muted-foreground">Total</span>
            <span className="text-lg font-semibold text-foreground">{fmtHour(dist.reduce((s, d) => s + d.estimatedHours, 0))}</span>
          </div>
        </div>

        <div className="space-y-3">
          <SimpleLegend
            items={dist.map((d) => ({
              label: d.courseName,
              color: d.courseColor,
              value: `${d.estimatedHours}h · ${d.percentage}%`,
            }))}
          />
          <div className="space-y-1 border-t border-border/60 pt-2">
            {dist.map((d) => {
              const diff = Math.round((d.actualHours - d.estimatedHours) * 10) / 10;
              return (
                <div key={d.courseId} className="flex items-center justify-between text-[11px]">
                  <span className="truncate text-muted-foreground">{d.courseCode} actual</span>
                  <span className="flex items-center gap-1 font-medium text-foreground">
                    {d.actualHours}h
                    {diff !== 0 && (
                      <span className={`inline-flex items-center ${diff > 0 ? "text-danger" : "text-success"}`}>
                        {diff > 0 ? <ArrowUpRight className="h-3 w-3" /> : <ArrowDownRight className="h-3 w-3" />}
                        {Math.abs(diff)}h
                      </span>
                    )}
                  </span>
                </div>
              );
            })}
          </div>

          {/* Side stats */}
          <div className="grid grid-cols-2 gap-2 border-t border-border/60 pt-3">
            <div className="rounded-lg bg-muted/60 px-2.5 py-2">
              <p className="text-[10px] font-medium uppercase tracking-wide text-muted-foreground">Busiest day</p>
              <p className="mt-0.5 text-xs font-semibold text-foreground">{busiest.label} · {fmtHour(busiest.hours)}</p>
            </div>
            <div className="rounded-lg bg-muted/60 px-2.5 py-2">
              <p className="text-[10px] font-medium uppercase tracking-wide text-muted-foreground">Quietest day</p>
              <p className="mt-0.5 text-xs font-semibold text-foreground">{quietest.label} · {fmtHour(quietest.hours)}</p>
            </div>
          </div>
        </div>
      </div>
    </ChartCard>
  );
}
