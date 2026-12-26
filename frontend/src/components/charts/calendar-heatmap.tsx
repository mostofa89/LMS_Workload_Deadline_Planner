"use client";

// Shared — used by several features (not tied to one of F1–F25)

import { useState } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { heatFill, heatStep, heatText } from "./heat-scale";
import { HEAT_CELL, HEAT_GAP, HEAT_LABEL, localISO, HeatLegend } from "./heat-grid";
import { cn } from "@/lib/utils";

// ============================================================
// Calendar heatmap: one calendar month laid out like a wall calendar (weeks down, Mon–Sun across).
// Every day is a square whose colour shows how much falls on it; the tooltip and the cell's
// accessible name carry the exact value and details. Arrows move month by month.
// ============================================================

const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export interface CalendarHeatDay {
  /** ISO date, e.g. 2026-11-12 */
  date: string;
  value: number;
  /** Extra tooltip lines (e.g. the deadlines due that day). */
  lines?: string[];
}

/** "2026-11" → the month before/after it. */
/** "1 deadline" / "3 deadlines" — the cell label for deadline heatmaps. */
export const deadlineCount = (v: number) => `${v} deadline${v === 1 ? "" : "s"}`;

/** Coordinator calendar days as heatmap days (one hover line per deadline). */
export function deadlineDays(days: { date: string; count: number; items: { course: string; title: string }[] }[] | undefined): CalendarHeatDay[] {
  return (days ?? []).map((d) => ({ date: d.date, value: d.count, lines: d.items.map((i) => `${i.course}: ${i.title}`) }));
}

export function shiftMonth(month: string, by: number): string {
  const [y, m] = month.split("-").map(Number);
  const d = new Date(y, m - 1 + by, 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

export function currentMonth(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

/** ISO 8601 week number (weeks start on Monday; week 1 holds the year's first Thursday). */
function isoWeek(d: Date): number {
  const t = new Date(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()));
  t.setUTCDate(t.getUTCDate() + 4 - (t.getUTCDay() || 7));
  const yearStart = new Date(Date.UTC(t.getUTCFullYear(), 0, 1));
  return Math.ceil(((t.getTime() - yearStart.getTime()) / 86400000 + 1) / 7);
}

export function CalendarHeatmap({
  month, onMonthChange, days, format = (v) => String(v), loading = false, compact = false, className,
}: {
  /** The month shown, "YYYY-MM". */
  month: string;
  onMonthChange: (month: string) => void;
  days: CalendarHeatDay[];
  format?: (value: number) => string;
  loading?: boolean;
  compact?: boolean;
  className?: string;
}) {
  const [tip, setTip] = useState<string | null>(null);
  const [y, m] = month.split("-").map(Number);
  const first = new Date(y, m - 1, 1);
  const count = new Date(y, m, 0).getDate();
  const lead = (first.getDay() + 6) % 7; // Monday-first offset
  const byDate = new Map(days.map((d) => [d.date.slice(0, 10), d]));
  const max = Math.max(0, ...days.map((d) => d.value));
  const today = localISO(new Date());
  const title = first.toLocaleString("en", { month: "long", year: "numeric" });
  const nav = "flex h-7 w-7 items-center justify-center rounded-md border border-border/70 text-muted-foreground transition-colors hover:bg-muted hover:text-foreground";

  // One day square. `compact` is the small dashboard panel; the full size shares the Week/Year
  // row height (HEAT_CELL, the Year square) but its seven columns stretch across the full width.
  const dayCell = (i: number, col: number) => {
    const iso = `${month}-${String(i + 1).padStart(2, "0")}`;
    const day = byDate.get(iso);
    const value = day?.value ?? 0;
    const step = heatStep(value, max);
    const label = new Date(y, m - 1, i + 1).toLocaleDateString("en", { weekday: "long", month: "long", day: "numeric" });
    return (
      <div
        key={iso}
        role="gridcell"
        tabIndex={0}
        aria-label={`${label}: ${format(value)}${day?.lines?.length ? `. ${day.lines.join("; ")}` : ""}`}
        onMouseEnter={() => setTip(iso)}
        onMouseLeave={() => setTip(null)}
        onFocus={() => setTip(iso)}
        onBlur={() => setTip(null)}
        className={cn(
          "relative flex flex-col justify-between outline-none transition-transform hover:z-10 hover:scale-[1.03] focus-visible:z-10 focus-visible:ring-2 focus-visible:ring-ring",
          compact ? "aspect-square rounded p-1" : "rounded-[clamp(4px,0.7cqw,10px)] p-[clamp(3px,0.7cqw,10px)]",
          iso === today && "ring-2 ring-brand ring-offset-2 ring-offset-card",
        )}
        style={{ background: heatFill(step), color: heatText(step), ...(compact ? {} : { height: HEAT_CELL }) }}
      >
        <span className={cn("font-semibold leading-none tabular-nums", compact ? "text-[9px]" : "text-[clamp(10px,1.3cqw,16px)]")}>{i + 1}</span>
        {!compact && value > 0 && (
          <span className="self-end text-[clamp(9px,1.15cqw,15px)] font-semibold leading-none tabular-nums opacity-90">{format(value)}</span>
        )}
        {tip === iso && (
          <span
            role="tooltip"
            className={cn(
              "pointer-events-none absolute bottom-full z-20 mb-1.5 w-max max-w-56 rounded-md border border-border/70 bg-popover px-2 py-1.5 text-left text-[11px] shadow-lg",
              col < 2 ? "left-0" : col > 4 ? "right-0" : "left-1/2 -translate-x-1/2",
            )}
          >
            <span className="block font-semibold text-foreground">{label}</span>
            <span className="block text-muted-foreground">{format(value)}</span>
            {day?.lines?.slice(0, 4).map((line) => (
              <span key={line} className="block truncate text-foreground/80">• {line}</span>
            ))}
            {(day?.lines?.length ?? 0) > 4 && <span className="block text-muted-foreground">+{day!.lines!.length - 4} more</span>}
          </span>
        )}
      </div>
    );
  };

  // Calendar weeks (Monday first): each row is seven day numbers (0-based) or null outside the month.
  const weeks: (number | null)[][] = [];
  for (let start = -lead; start < count; start += 7) {
    weeks.push(Array.from({ length: 7 }, (_, k) => (start + k >= 0 && start + k < count ? start + k : null)));
  }

  return (
    <figure className={cn("mx-auto w-full", compact && "max-w-[19rem]", className)}>
      <div className="mb-3 flex items-center justify-between gap-2">
        <button type="button" className={nav} onClick={() => onMonthChange(shiftMonth(month, -1))} aria-label="Previous month">
          <ChevronLeft className="h-4 w-4" />
        </button>
        <div className="flex items-center gap-2">
          <p className={cn("font-semibold text-foreground", compact ? "text-xs" : "text-base")} aria-live="polite">{title}</p>
          {month !== currentMonth() && (
            <button type="button" onClick={() => onMonthChange(currentMonth())} className="rounded-full bg-brand-soft px-2 py-0.5 text-[10px] font-semibold text-brand hover:underline">
              Today
            </button>
          )}
        </div>
        <button type="button" className={nav} onClick={() => onMonthChange(shiftMonth(month, 1))} aria-label="Next month">
          <ChevronRight className="h-4 w-4" />
        </button>
      </div>

      {compact ? (
        <div role="grid" aria-label={`${title} heatmap`} className={cn(loading && "opacity-50 transition-opacity")}>
          <div role="row" className="grid grid-cols-7 gap-1">
            {WEEKDAYS.map((d) => (
              <span key={d} role="columnheader" className="pb-1.5 text-center text-[9px] font-semibold uppercase tracking-wide text-muted-foreground">{d[0]}</span>
            ))}
          </div>
          <div className="grid grid-cols-7 gap-1">
            {Array.from({ length: lead }, (_, i) => <span key={`lead-${i}`} aria-hidden="true" />)}
            {Array.from({ length: count }, (_, i) => dayCell(i, (lead + i) % 7))}
          </div>
        </div>
      ) : (
        // Same frame as the Week/Year grid: an axis-title gutter, then a label column (week number) and seven squares.
        <div className="flex items-stretch gap-1.5">
          <div className="flex w-4 shrink-0 items-center justify-center" aria-hidden="true">
            <span className="-rotate-90 whitespace-nowrap text-[11px] font-medium text-muted-foreground">Week</span>
          </div>
          <div className="@container min-w-0 flex-1">
            <div
              role="grid"
              aria-label={`${title} heatmap`}
              className={cn("grid items-center", loading && "opacity-50 transition-opacity")}
              style={{ gridTemplateColumns: `${HEAT_LABEL} repeat(7, minmax(0, 1fr))`, gap: HEAT_GAP }}
            >
              <div role="row" className="contents">
                <span aria-hidden="true" />
                {WEEKDAYS.map((d) => (
                  <span key={d} role="columnheader" className="pb-0.5 text-center text-[clamp(10px,1.1cqw,13px)] font-semibold uppercase tracking-wide text-muted-foreground">{d}</span>
                ))}
              </div>
              {weeks.map((wk, r) => {
                const firstDay = wk.find((d) => d !== null)!;
                return (
                  <div key={r} role="row" className="contents">
                    <span role="rowheader" className="truncate pr-1.5 text-right text-[clamp(10px,1.1cqw,13px)] font-medium text-foreground/80" title={`Week ${isoWeek(new Date(y, m - 1, firstDay + 1))}`}>
                      W{isoWeek(new Date(y, m - 1, firstDay + 1))}
                    </span>
                    {wk.map((d, c) => (d === null ? <span key={`e-${r}-${c}`} aria-hidden="true" /> : dayCell(d, c)))}
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      )}

      <HeatLegend format={format} max={max} compact={compact}>
        <span className="ml-auto flex items-center gap-1"><span className="h-2.5 w-2.5 rounded-sm ring-2 ring-brand" /> today</span>
      </HeatLegend>
    </figure>
  );
}
