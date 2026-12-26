"use client";

// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import { useQuery } from "@tanstack/react-query";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { CalendarHeatmap, deadlineDays, deadlineCount } from "@/components/charts/calendar-heatmap";
import { useCoordinatorCalendar } from "@/components/features/coordinator/use-coordinator-calendar";




/** Panel 4 — Assessment deadline heatmap (compact course × month grid). */
export function DeadlineHeatmapPanel() {
  const heatmapQ = useQuery({ queryKey: ["coordinator-heatmap"], queryFn: () => api.getCoordinatorHeatmap() });
  const { month, setMonth, calQ } = useCoordinatorCalendar();

  const rows = heatmapQ.data ?? [];
  const year = rows[0]?.year ?? new Date().getFullYear();
  const total = rows.reduce((s, r) => s + (r.months ?? []).reduce((a, b) => a + b, 0), 0);

  return (
    <div className="flex flex-col rounded-xl border border-border/70 bg-card p-5 shadow-card">
      <div className="flex items-start justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-foreground">Assessment deadline heatmap</h3>
          <p className="mt-0.5 text-xs text-muted-foreground">Deadlines on each day of the month · all coordinated courses</p>
        </div>
        <span className="shrink-0 whitespace-nowrap rounded-full bg-muted px-2 py-0.5 text-[10px] font-medium text-muted-foreground">{total} in {year}</span>
      </div>

      {heatmapQ.isLoading || calQ.isLoading ? (
        <div className="mt-4 space-y-2">
          {Array.from({ length: 6 }).map((_, i) => (
            <Skeleton key={i} className="h-8 w-full rounded-md bg-muted" />
          ))}
        </div>
      ) : (
        <CalendarHeatmap
          className="mt-4"
          compact
          month={month}
          onMonthChange={setMonth}
          loading={calQ.isPlaceholderData}
          days={deadlineDays(calQ.data?.days)}
          format={deadlineCount}
        />
      )}
    </div>
  );
}
