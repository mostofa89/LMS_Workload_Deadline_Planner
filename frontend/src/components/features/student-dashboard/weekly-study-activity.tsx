"use client";

// Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)

import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ChartCard } from "@/components/charts/chart-card";
import { AreaTrendChart } from "@/components/charts/charts";
import { ChartSkeleton } from "@/components/common/states";
import { api } from "@/lib/api";
import type { StudyHourRow } from "@/lib/api-remote";
import { cn } from "@/lib/utils";

// ============================================================
// Weekly Study Activity — area trend with Week / Month /
// Semester range toggle and a total-hours summary badge.
// ============================================================

type Range = "week" | "month" | "semester";

// (type alias — not interface — so object literals satisfy
// the Record<string, unknown> data prop of the shared charts)
type Datum = {
  label: string;
  hours: number;
  prev: number;
};

const RANGES: { value: Range; label: string }[] = [
  { value: "week", label: "Week" },
  { value: "month", label: "Month" },
  { value: "semester", label: "Semester" },
];

const round1 = (v: number) => Math.round(v * 10) / 10;

function buildData(range: Range, weekly: StudyHourRow[]): Datum[] {
  if (range === "week") {
    return weekly.map((d) => ({ label: d.day, hours: d.hours, prev: d.prev }));
  }
  if (range === "month") {
    const total = weekly.reduce((s, d) => s + d.hours, 0);
    return [0.89, 0.98, 1.06, 1.12].map((f, i) => ({
      label: `W${i + 1}`,
      hours: round1(total * f),
      prev: round1(total * f * 0.88),
    }));
  }
  return Array.from({ length: 15 }, (_, i) => {
    const hours = round1(16 + ((i * 7) % 11) + (i % 3) * 2 + ((i * 13) % 5) * 0.4);
    return { label: `W${i + 1}`, hours, prev: round1(hours * 0.86) };
  });
}

const DESCRIPTIONS: Record<Range, string> = {
  week: "Daily study hours vs the previous week",
  month: "Weekly totals for the last 4 weeks",
  semester: "15-week trend across the semester",
};

const TOTAL_LABELS: Record<Range, string> = {
  week: "This week",
  month: "This month",
  semester: "Semester to date",
};

export function WeeklyStudyActivity() {
  const [range, setRange] = useState<Range>("week");
  const studyHoursQ = useQuery({ queryKey: ["study-hours"], queryFn: api.getStudyHours });
  const weekly = studyHoursQ.data;
  const data = useMemo(() => buildData(range, weekly ?? []), [range, weekly]);
  const total = useMemo(
    () => Math.round(data.reduce((s, d) => s + d.hours, 0) * 10) / 10,
    [data],
  );

  if (!weekly) {
    return <ChartSkeleton />;
  }

  return (
    <ChartCard
      title="Weekly Study Activity"
      description={DESCRIPTIONS[range]}
      actions={
        <div className="flex items-center gap-2">
          <span className="inline-flex items-center rounded-full bg-brand-soft px-2.5 py-1 text-[11px] font-semibold text-brand">
            {TOTAL_LABELS[range]}: {total}h
          </span>
          <div
            className="flex items-center rounded-lg border border-border/70 bg-muted/40 p-0.5"
            role="tablist"
            aria-label="Chart range"
          >
            {RANGES.map((r) => (
              <button
                key={r.value}
                type="button"
                role="tab"
                aria-selected={range === r.value}
                onClick={() => setRange(r.value)}
                className={cn(
                  "rounded-md px-2.5 py-1 text-[11px] font-medium transition-colors",
                  range === r.value
                    ? "bg-card text-foreground shadow-sm"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                {r.label}
              </button>
            ))}
          </div>
        </div>
      }
    >
      <AreaTrendChart
        data={data}
        xKey="label"
        series={[
          { key: "hours", color: "#1A56DB", label: "This period" },
          { key: "prev", color: "#94A3B8", label: "Previous" },
        ]}
        height={252}
        valueFormatter={(v) => `${v}h`}
      />
      <div className="mt-2 flex items-center gap-4">
        <span className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
          <span className="h-2 w-2 rounded-full bg-brand" /> This period
        </span>
        <span className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
          <span className="h-2 w-2 rounded-full bg-[#94A3B8]" /> Previous period
        </span>
      </div>
    </ChartCard>
  );
}
