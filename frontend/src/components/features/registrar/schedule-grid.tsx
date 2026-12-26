"use client";

// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
// Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]

import { useMemo } from "react";
import { cn } from "@/lib/utils";
import { fmtDate } from "@/components/features/instructor/instructor-shared";
import { ROOM_COLORS } from "./registrar-shared";
import type { Exam } from "@/types";

// ============================================================
// Registrar — exam schedule grid (date rows × room columns)
// ============================================================

const STATUS_CHIP: Record<Exam["status"], string> = {
  clash: "border-danger/40 bg-danger-soft text-danger",
  published: "border-success/40 bg-success-soft text-success",
  scheduled: "border-info/40 bg-info-soft text-info",
  draft: "border-border bg-muted text-muted-foreground",
};

export function ScheduleGrid({ exams }: { exams: Exam[] }) {
  const rooms = useMemo(
    () => Array.from(new Set(exams.map((e) => e.room))).sort(),
    [exams],
  );

  const dateKeys = useMemo(
    () => Array.from(new Set(exams.map((e) => e.date.slice(0, 10)))).sort(),
    [exams],
  );

  return (
    <div className="overflow-x-auto scroll-slim">
      <div className="min-w-[720px]">
        <div
          className="grid gap-1.5 border-b border-border/70 pb-2"
          style={{ gridTemplateColumns: `120px repeat(${rooms.length}, minmax(0, 1fr))` }}
        >
          <span className="text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">Date</span>
          {rooms.map((r) => (
            <span key={r} className="flex items-center gap-1.5 text-[11px] font-semibold text-foreground">
              <span className="h-2 w-2 rounded-full" style={{ background: ROOM_COLORS[r] ?? "#1A56DB" }} />
              {r}
            </span>
          ))}
        </div>

        {dateKeys.map((day) => {
          const dayExams = exams.filter((e) => e.date.slice(0, 10) === day);
          return (
            <div
              key={day}
              className="grid gap-1.5 border-b border-border/50 py-2 last:border-b-0"
              style={{ gridTemplateColumns: `120px repeat(${rooms.length}, minmax(0, 1fr))` }}
            >
              <span className="pt-1.5 text-[11px] font-medium text-muted-foreground">{fmtDate(day)}</span>
              {rooms.map((room) => {
                const cell = dayExams.find((e) => e.room === room);
                return (
                  <div key={room} className="min-h-[52px] rounded-lg border border-dashed border-border/50 p-1">
                    {cell && (
                      <div
                        className={cn(
                          "flex h-full flex-col justify-center rounded-md border px-2 py-1 transition-shadow hover:shadow-card",
                          STATUS_CHIP[cell.status],
                        )}
                      >
                        <span className="truncate font-mono text-[11px] font-semibold">{cell.courseCode}</span>
                        <span className="truncate text-[10px] opacity-80">
                          {cell.startTime} · {cell.durationMinutes}m
                        </span>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          );
        })}
      </div>

      <div className="mt-3 flex flex-wrap items-center gap-3 text-[10px] text-muted-foreground">
        <span className="flex items-center gap-1"><span className="h-2 w-2 rounded-full bg-danger" /> Clash</span>
        <span className="flex items-center gap-1"><span className="h-2 w-2 rounded-full bg-success" /> Published</span>
        <span className="flex items-center gap-1"><span className="h-2 w-2 rounded-full bg-info" /> Scheduled</span>
        <span className="flex items-center gap-1"><span className="h-2 w-2 rounded-full bg-muted-foreground/40" /> Draft</span>
      </div>
    </div>
  );
}
