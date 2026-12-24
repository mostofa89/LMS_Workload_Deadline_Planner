"use client";

// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
// Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]

import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { EmptyState } from "@/components/common/states";
import { Users } from "lucide-react";
import { fmtDate } from "@/components/features/instructor/instructor-shared";
import { durationLabel } from "./registrar-shared";
import type { Exam } from "@/types";

// ============================================================
// Registrar — invigilator assignments table
// ============================================================

export function InvigilatorsTable({ exams }: { exams: Exam[] }) {
  if (!exams.length) {
    return <EmptyState icon={Users} title="No invigilator assignments" description="Create exams to assign invigilators." />;
  }

  return (
    <div className="overflow-x-auto scroll-slim rounded-xl border border-border/70 bg-card shadow-card">
      <Table>
        <TableHeader>
          <TableRow className="border-border/70 bg-muted/50/80 hover:bg-muted/50/80">
            <TableHead className="h-9 px-4 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Exam</TableHead>
            <TableHead className="h-9 px-4 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Date</TableHead>
            <TableHead className="h-9 px-4 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Time</TableHead>
            <TableHead className="h-9 px-4 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Room</TableHead>
            <TableHead className="h-9 px-4 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Invigilators</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {exams.map((e) => (
            <TableRow key={e.id} className="border-border/60 transition-colors hover:bg-brand-soft/30">
              <TableCell className="px-4 py-2.5 text-[13px]">
                <span className="font-mono text-xs font-semibold text-foreground">{e.courseCode}</span>
                <span className="ml-2 text-xs text-muted-foreground">{e.courseName}</span>
              </TableCell>
              <TableCell className="px-4 py-2.5 text-xs">{fmtDate(e.date)}</TableCell>
              <TableCell className="px-4 py-2.5 text-xs">
                {e.startTime} · {durationLabel(e.durationMinutes)}
              </TableCell>
              <TableCell className="px-4 py-2.5 text-xs">{e.room}</TableCell>
              <TableCell className="px-4 py-2.5">
                <div className="flex flex-wrap gap-1">
                  {e.invigilators.map((i) => (
                    <span key={i} className="rounded-full bg-brand-soft px-2 py-0.5 text-[10px] font-medium text-brand">
                      {i}
                    </span>
                  ))}
                </div>
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}
