"use client";

import { AlarmClockOff, Building2, CalendarClock, FileClock, GraduationCap, ShieldAlert, UserRound, type LucideIcon } from "lucide-react";
import { cn } from "@/lib/utils";
import { REPORT_TYPES, type ReportTypeId } from "./report-data";

// ============================================================
// Feature F23 / FR-23 — Report Export (Owner: Member 4). Left rail: selectable report type cards.
// ============================================================

const ICONS: Record<string, LucideIcon> = {
  UserRound,
  CalendarClock,
  FileClock,
  AlarmClockOff,
  ShieldAlert,
  Building2,
  GraduationCap,
};

export function ReportTypeRail({
  selected,
  onSelect,
  disabledTypes,
}: {
  selected: ReportTypeId;
  onSelect: (id: ReportTypeId) => void;
  disabledTypes: Set<string>;
}) {
  return (
    <nav aria-label="Report types" className="flex flex-col gap-2">
      {REPORT_TYPES.map((t) => {
        const Icon = ICONS[t.icon] ?? FileClock;
        const disabled = disabledTypes.has(t.typeId);
        const active = selected === t.typeId;
        return (
          <button
            key={t.id}
            type="button"
            disabled={disabled}
            onClick={() => onSelect(t.typeId)}
            aria-pressed={active}
            className={cn(
              "group flex w-full items-start gap-3 rounded-xl border p-3.5 text-left shadow-card transition-all",
              active
                ? "border-brand bg-brand-soft/50 ring-1 ring-brand/40"
                : "border-border/70 bg-card hover:border-brand/40 hover:shadow-card-hover",
              disabled && "cursor-not-allowed opacity-45 hover:shadow-card",
            )}
          >
            <span
              className={cn(
                "flex h-9 w-9 shrink-0 items-center justify-center rounded-lg transition-colors",
                active ? "bg-brand text-white" : "bg-brand-soft text-brand group-hover:bg-brand group-hover:text-white",
              )}
            >
              <Icon className="h-4 w-4" />
            </span>
            <span className="min-w-0">
              <span className="block truncate text-[13px] font-semibold text-foreground">{t.name}</span>
              <span className="mt-0.5 block text-[11px] leading-snug text-muted-foreground">{t.description}</span>
              {disabled && <span className="mt-1 block text-[10px] font-medium text-warning">Requires higher role</span>}
            </span>
          </button>
        );
      })}
    </nav>
  );
}
