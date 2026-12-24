"use client";

// Feature F12 / FR-12 — Weekly Workload Heatmap (Owner: Member 3)

import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { CalendarRange } from "lucide-react";
import { ChartSkeleton, EmptyState } from "@/components/common/states";
import { CalendarHeatmap, currentMonth } from "@/components/charts/calendar-heatmap";
import { HeatGrid, localISO, mondayOf, monthColumns, weekColumns } from "@/components/charts/heat-grid";
import { HeatViewToggle, type HeatView } from "@/components/charts/heat-view-toggle";
import { WeekNav } from "@/components/charts/period-nav";
import { api, errorMessage } from "@/lib/api";
import { fmtHour } from "./planner-utils";

// ============================================================
// Workload heatmap, three views (estimated study hours; for staff the average per student):
// - Week:  course × Mon–Sun for one week, paged week by week  (GET /app/workload/week?week=)
// - Month: a calendar of the month, one square per day       (GET /app/workload/calendar?month=)
// - Year:  course × Jan–Dec for the calendar year             (GET /app/workload/monthly)
// ============================================================

const SUBTITLE: Record<HeatView, string> = {
  week: "Estimated study hours per course on each day of the week",
  month: "Estimated study hours for each day of the month",
  year: "Estimated study hours per course in each month",
};

export function WorkloadHeatmap() {
  const [view, setView] = useState<HeatView>("week");
  const [month, setMonth] = useState(currentMonth);
  const thisWeek = mondayOf(new Date());
  const [week, setWeek] = useState(thisWeek);

  const weekQ = useQuery({ queryKey: ["workload-week", week], queryFn: () => api.getWorkloadWeek(week), enabled: view === "week", placeholderData: keepPreviousData });
  const cal = useQuery({ queryKey: ["workload-calendar", month], queryFn: () => api.getWorkloadCalendar(month), enabled: view === "month", placeholderData: keepPreviousData });
  const year = useQuery({ queryKey: ["workload-monthly"], queryFn: api.getWorkloadMonthly, enabled: view === "year" });
  const q = view === "week" ? weekQ : view === "month" ? cal : year;
  const students = q.data?.students ?? 1;
  const today = localISO(new Date());

  return (
    <div className="rounded-xl border border-border/70 bg-card p-5 shadow-card">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="flex items-start gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-brand-soft text-brand">
            <CalendarRange size={18} />
          </div>
          <div>
            <h3 className="text-sm font-semibold text-foreground">Workload Heatmap</h3>
            <p className="mt-0.5 text-xs text-muted-foreground">
              {SUBTITLE[view]}{students > 1 ? ` · average per student (${students} students)` : ""}
            </p>
          </div>
        </div>
        <HeatViewToggle value={view} onChange={setView} />
      </div>

      <div className="mt-4">
        {q.isLoading ? (
          <ChartSkeleton className="border-0 shadow-none" />
        ) : q.isError ? (
          <p role="alert" className="py-6 text-center text-xs text-danger">{errorMessage(q.error, "The heatmap couldn't be loaded.")}</p>
        ) : view === "week" ? (
          <div className={weekQ.isPlaceholderData ? "opacity-50 transition-opacity" : undefined}>
            <WeekNav week={week} thisWeek={thisWeek} onChange={setWeek} />
            <HeatGrid
              rows={(weekQ.data?.rows ?? []).map((r) => ({ label: r.course, values: r.hours, details: r.deadlines.map((d) => d.map((t) => `Due: ${t}`)) }))}
              columns={weekColumns(weekQ.data?.weekStart ?? week)}
              highlight={(weekQ.data?.days ?? []).indexOf(today)}
              xLabel="Day of the week"
              stretch
              yLabel="Course"
              format={(v) => fmtHour(v)}
              emptyMessage="No study work planned for this week."
            />
          </div>
        ) : view === "month" ? (
          <CalendarHeatmap
            month={month}
            onMonthChange={setMonth}
            loading={cal.isPlaceholderData}
            days={(cal.data?.days ?? []).map((d) => ({ date: d.date, value: d.hours, lines: d.deadlines.map((t) => `Due: ${t}`) }))}
            format={(v) => fmtHour(v)}
          />
        ) : !year.data || year.data.rows.length === 0 ? (
          <EmptyState icon={CalendarRange} title="No workload this year yet" description="Courses appear here once they have published assessments." className="py-8" />
        ) : (
          <HeatGrid
            rows={year.data.rows.map((r) => ({ label: r.course, values: r.hours, details: r.deadlines.map((d) => (d ? [`${d} deadline${d === 1 ? "" : "s"}`] : [])) }))}
            columns={monthColumns(year.data.year)}
            highlight={new Date().getFullYear() === year.data.year ? new Date().getMonth() : -1}
            xLabel={`Month · ${year.data.year}`}
            yLabel="Course"
            format={(v) => fmtHour(v)}
          />
        )}
      </div>
    </div>
  );
}
