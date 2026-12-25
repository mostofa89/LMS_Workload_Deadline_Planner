"use client";

// Shared — used by several features (not tied to one of F1–F25)

import { ChevronLeft, ChevronRight } from "lucide-react";
import { shiftWeek } from "./heat-grid";

/** "‹  Nov 9 – 15, 2026  ›" with a "Today" shortcut, for paging a heatmap by week or month. */
export function PeriodNav({ label, onPrev, onNext, onToday, isCurrent }: {
  label: string; onPrev: () => void; onNext: () => void; onToday: () => void; isCurrent: boolean;
}) {
  const nav = "flex h-7 w-7 items-center justify-center rounded-md border border-border/70 text-muted-foreground transition-colors hover:bg-muted hover:text-foreground";
  return (
    <div className="mb-3 flex items-center justify-between gap-2">
      <button type="button" className={nav} onClick={onPrev} aria-label="Previous"><ChevronLeft className="h-4 w-4" /></button>
      <div className="flex items-center gap-2">
        <p className="text-base font-semibold text-foreground" aria-live="polite">{label}</p>
        {!isCurrent && (
          <button type="button" onClick={onToday} className="rounded-full bg-brand-soft px-2 py-0.5 text-[10px] font-semibold text-brand hover:underline">Today</button>
        )}
      </div>
      <button type="button" className={nav} onClick={onNext} aria-label="Next"><ChevronRight className="h-4 w-4" /></button>
    </div>
  );
}

export function weekRangeLabel(weekStart: string): string {
  const [y, m, d] = weekStart.split("-").map(Number);
  const a = new Date(y, m - 1, d), b = new Date(y, m - 1, d + 6);
  const sameMonth = a.getMonth() === b.getMonth();
  const left = a.toLocaleString("en", { month: "short", day: "numeric" });
  const right = sameMonth ? String(b.getDate()) : b.toLocaleString("en", { month: "short", day: "numeric" });
  return `${left} – ${right}, ${b.getFullYear()}`;
}

/** Week navigation: previous / next / this week, labelled with the week's date range. */
export function WeekNav({ week, thisWeek, onChange }: { week: string; thisWeek: string; onChange: (week: string) => void }) {
  return (
    <PeriodNav
      label={weekRangeLabel(week)}
      onPrev={() => onChange(shiftWeek(week, -1))}
      onNext={() => onChange(shiftWeek(week, 1))}
      onToday={() => onChange(thisWeek)}
      isCurrent={week === thisWeek}
    />
  );
}
