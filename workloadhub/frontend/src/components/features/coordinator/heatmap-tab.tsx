"use client";

// Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)

import { useMemo, useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { AlertTriangle, Grid3x3 } from "lucide-react";
import { ChartCard } from "@/components/charts/chart-card";
import { GroupedBarChart } from "@/components/charts/charts";
import { SectionTitle } from "@/components/common/page-header";
import { ChartSkeleton } from "@/components/common/states";
import { StatusBadge } from "@/components/common/badges";
import { api } from "@/lib/api";
import type { HeatmapRow } from "@/lib/api-remote";
import { HeatGrid, mondayOf, monthColumns, weekColumns } from "@/components/charts/heat-grid";
import { weekRangeLabel, WeekNav } from "@/components/charts/period-nav";
import { CalendarHeatmap, deadlineDays, deadlineCount } from "@/components/charts/calendar-heatmap";
import { HeatViewToggle, type HeatView } from "@/components/charts/heat-view-toggle";
import { useCoordinatorCalendar } from "@/components/features/coordinator/use-coordinator-calendar";

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];


/** hex + alpha → rgba string */
function withAlpha(hex: string, alpha: number): string {
  const r = parseInt(hex.slice(1, 3), 16);
  const g = parseInt(hex.slice(3, 5), 16);
  const b = parseInt(hex.slice(5, 7), 16);
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}


export function HeatmapTab() {
  const thisWeek = mondayOf(new Date());
  const [week, setWeek] = useState(thisWeek);
  const heatmapQ = useQuery({
    queryKey: ["coordinator-heatmap", week],
    queryFn: () => api.getCoordinatorHeatmap(week),
    placeholderData: keepPreviousData,
  });
  const [view, setView] = useState<HeatView>("week");
  const weekName = week === thisWeek ? "This week" : weekRangeLabel(week);
  const { month, setMonth, calQ } = useCoordinatorCalendar();

  const rows = heatmapQ.data ?? [];
  const dayTotals = useMemo(
    () => DAYS.map((_, i) => rows.reduce((s, r) => s + (r.days[i] ?? 0), 0)),
    [rows],
  );
  const year = rows[0]?.year ?? new Date().getFullYear();
  const yearTotal = rows.reduce((s, r) => s + (r.months ?? []).reduce((a, b) => a + b, 0), 0);

  // Days where two or more courses place deadlines on the same day → conflict pairs
  const conflictPairs = useMemo(() => {
    const pairs: { day: string; items: { course: string; color: string; count: number }[] }[] = [];
    DAYS.forEach((day, i) => {
      const active = rows.filter((r) => (r.days[i] ?? 0) > 0).map((r) => ({ course: r.course, color: r.color, count: r.days[i] }));
      if (active.length >= 2) pairs.push({ day, items: active });
    });
    return pairs;
  }, [rows]);

  return (
    <div className="space-y-6">
      <section>
        <SectionTitle
          title="Deadline heatmap"
          description="Week, month or year — darker means more deadlines. Hover a square for what is due."
          actions={
            <StatusBadge tone="neutral" dot={false}>
              <Grid3x3 className="h-3 w-3" /> {yearTotal} deadlines in {year}
            </StatusBadge>
          }
        />
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
          <div className="lg:col-span-2">
            <ChartCard
              title={view === "week" ? "Course × weekday" : view === "month" ? "Deadline calendar" : "Course × month"}
              description={
                view === "week" ? "Deadlines per course on each day of the week"
                  : view === "month" ? "Deadlines on each day of the month, all coordinated courses"
                    : `Deadlines per course in each month of ${year}`
              }
              actions={<HeatViewToggle value={view} onChange={setView} />}
            >
              {view === "week" ? (
                heatmapQ.isLoading ? (
                  <ChartSkeleton className="border-0 shadow-none" />
                ) : (
                  <div className={heatmapQ.isPlaceholderData ? "opacity-50 transition-opacity" : undefined}>
                    <WeekNav week={week} thisWeek={thisWeek} onChange={setWeek} />
                    <HeatGrid
                      rows={rows.map((r) => ({ label: r.course, values: r.days }))}
                      columns={weekColumns(rows[0]?.weekStart ?? week)}
                      highlight={week === thisWeek ? (new Date().getDay() + 6) % 7 : -1}
                      xLabel="Day of the week"
              stretch
                      yLabel="Course"
                      format={deadlineCount}
                      emptyMessage="No coordinated courses yet."
                    />
                  </div>
                )
              ) : view === "month" ? (
                calQ.isLoading ? (
                  <ChartSkeleton className="border-0 shadow-none" />
                ) : (
                  <CalendarHeatmap
                    month={month}
                    onMonthChange={setMonth}
                    loading={calQ.isPlaceholderData}
                    days={deadlineDays(calQ.data?.days)}
                    format={deadlineCount}
                  />
                )
              ) : heatmapQ.isLoading ? (
                <ChartSkeleton className="border-0 shadow-none" />
              ) : (
                <HeatGrid
                  rows={rows.map((r) => ({ label: r.course, values: r.months ?? [] }))}
                  columns={monthColumns(year)}
                  highlight={new Date().getFullYear() === year ? new Date().getMonth() : -1}
                  xLabel={`Month · ${year}`}
                  yLabel="Course"
                  format={deadlineCount}
                  emptyMessage="No coordinated courses yet."
                />
              )}
            </ChartCard>
          </div>

          <div>
            <ChartCard title="Conflict pairs" description={`${weekName}: courses with deadlines on the same day`} contentClassName="max-h-[300px] space-y-2 overflow-y-auto pr-1 scroll-slim">
              {heatmapQ.isLoading ? (
                <ChartSkeleton className="border-0 shadow-none" />
              ) : conflictPairs.length === 0 ? (
                <p className="py-8 text-center text-xs text-muted-foreground">No same-day collisions — well spread.</p>
              ) : (
                conflictPairs.map((pair) => (
                  <div key={pair.day} className="rounded-lg border border-border/60 border-l-4 border-l-danger bg-card px-3 py-2.5">
                    <div className="flex items-center justify-between gap-2">
                      <p className="text-[13px] font-semibold text-foreground">{pair.day}</p>
                      <StatusBadge tone="danger">
                        <AlertTriangle className="h-3 w-3" /> {pair.items.reduce((s, i) => s + i.count, 0)} deadlines
                      </StatusBadge>
                    </div>
                    <div className="mt-1.5 flex flex-wrap gap-1">
                      {pair.items.map((item) => (
                        <span key={item.course} className="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-medium" style={{ background: withAlpha(item.color, 0.12), color: item.color }}>
                          <span className="h-1.5 w-1.5 rounded-full" style={{ background: item.color }} />
                          {item.course} ×{item.count}
                        </span>
                      ))}
                    </div>
                  </div>
                ))
              )}
            </ChartCard>
          </div>
        </div>
      </section>

      <section>
        <SectionTitle title="Deadline density by day" description={`${weekName}: total deadlines landing on each weekday across all courses`} />
        <ChartCard title="Weekly density profile" description="Peak days indicate where student capacity will be stretched">
          {heatmapQ.isLoading ? (
            <ChartSkeleton className="border-0 shadow-none" />
          ) : (
            <GroupedBarChart
              data={DAYS.map((day, i) => ({ day, deadlines: dayTotals[i] }))}
              xKey="day"
              series={[{ key: "deadlines", color: "#1A56DB", label: "Deadlines" }]}
              height={220}
            />
          )}
        </ChartCard>
      </section>
    </div>
  );
}
