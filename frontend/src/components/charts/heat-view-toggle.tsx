"use client";

// Shared — used by several features (not tied to one of F1–F25)

import { cn } from "@/lib/utils";

/** Week (rows × Mon–Sun), Month (calendar of days) or Year (rows × Jan–Dec) for a heatmap card. */
export type HeatView = "week" | "month" | "year";

export function HeatViewToggle({ value, onChange }: { value: HeatView; onChange: (v: HeatView) => void }) {
  return (
    <div role="group" aria-label="Heatmap range" className="inline-flex rounded-lg border border-border/70 bg-muted p-0.5">
      {(["week", "month", "year"] as const).map((v) => (
        <button
          key={v}
          type="button"
          aria-pressed={value === v}
          onClick={() => onChange(v)}
          className={cn(
            "rounded-md px-2.5 py-1 text-[11px] font-medium capitalize transition-colors",
            value === v ? "bg-card font-semibold text-brand shadow-sm" : "text-muted-foreground hover:text-foreground",
          )}
        >
          {v}
        </button>
      ))}
    </div>
  );
}
