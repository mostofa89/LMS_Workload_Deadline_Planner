"use client";

// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
// Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]

import { useMemo } from "react";
import type { ColumnDef } from "@tanstack/react-table";
import type { Exam } from "@/types";
import { DataTable } from "@/components/tables/data-table";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import { toast } from "sonner";
import { downloadCsv } from "@/lib/csv";
import { Download, Send } from "lucide-react";
import { ExamStatusBadge, durationLabel } from "./registrar-shared";
import { fmtDate } from "@/components/features/instructor/instructor-shared";

// ============================================================
// Registrar — exam timetable DataTable + publication controls
// ============================================================

function SeatsCell({ exam }: { exam: Exam }) {
  const pct = Math.round((exam.enrolled / exam.seats) * 100);
  return (
    <div className="w-28">
      <div className="flex items-center justify-between text-[11px]">
        <span className="text-foreground">{exam.enrolled}</span>
        <span className="text-muted-foreground">/{exam.seats}</span>
      </div>
      <Progress value={pct} className="mt-1 h-1.5" aria-label={`${pct}% of seats filled`} />
    </div>
  );
}

export function ExamTimetable({
  exams,
  publishing,
  onPublishClick,
}: {
  exams: Exam[];
  /** True while the page-level publish mutation is in flight. */
  publishing?: boolean;
  onPublishClick: () => void;
}) {
  const pendingCount = exams.filter((e) => e.status !== "published").length;

  const columns = useMemo<ColumnDef<Exam, unknown>[]>(() => [
    {
      accessorKey: "courseCode",
      header: "Course",
      cell: ({ row }) => (
        <div className="whitespace-nowrap">
          <span className="font-mono text-xs font-semibold text-foreground">{row.original.courseCode}</span>
          <p className="text-[11px] text-muted-foreground">{row.original.courseName}</p>
        </div>
      ),
    },
    { accessorKey: "date", header: "Date", cell: ({ row }) => <span className="whitespace-nowrap">{fmtDate(row.original.date)}</span> },
    { accessorKey: "startTime", header: "Start" },
    { accessorKey: "durationMinutes", header: "Duration", cell: ({ row }) => durationLabel(row.original.durationMinutes) },
    { accessorKey: "room", header: "Room" },
    {
      id: "seats",
      header: "Seats",
      enableSorting: false,
      cell: ({ row }) => <SeatsCell exam={row.original} />,
    },
    {
      accessorKey: "invigilators",
      header: "Invigilators",
      enableSorting: false,
      cell: ({ row }) => (
        <div className="max-w-[160px] text-[11px] leading-relaxed text-muted-foreground">
          {row.original.invigilators.join(", ")}
        </div>
      ),
    },
    {
      accessorKey: "status",
      header: "Status",
      cell: ({ row }) => <ExamStatusBadge status={row.original.status} />,
    },
  ], []);

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-[11px] text-muted-foreground">
          {exams.length} exams · {pendingCount} awaiting publication
        </p>
        <div className="flex items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            className="h-8 gap-1.5 bg-card text-xs"
            onClick={() => {
              downloadCsv("exam-timetable.csv", exams.map((e) => ({
                course: e.courseCode, name: e.courseName, date: e.date, start: e.startTime, minutes: e.durationMinutes,
                room: e.room, seats: e.seats, enrolled: e.enrolled, invigilators: e.invigilators, status: e.status,
              })));
              toast.success("Timetable exported", { description: `${exams.length} exams` });
            }}
          >
            <Download className="h-3.5 w-3.5" />
            Export timetable
          </Button>
          <Button
            size="sm"
            className="h-8 gap-1.5 bg-brand text-xs text-white hover:bg-brand/90"
            disabled={publishing}
            onClick={onPublishClick}
          >
            <Send className="h-3.5 w-3.5" />
            {publishing ? "Publishing…" : "Publish schedule"}
          </Button>
        </div>
      </div>

      <DataTable noun="exams" columns={columns} data={exams} emptyMessage="No exams match the current filters." />
    </div>
  );
}
