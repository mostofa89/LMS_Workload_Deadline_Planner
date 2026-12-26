"use client";

// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
// Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]

import { Progress } from "@/components/ui/progress";
import { ROOM_COLORS } from "./registrar-shared";
import type { Exam } from "@/types";

// ============================================================
// Registrar — room utilization bars (capacity vs enrolled)
// ============================================================

export function RoomUtilization({ exams }: { exams: Exam[] }) {
  const rooms = Array.from(new Set(exams.map((e) => e.room))).sort();

  return (
    <ul className="space-y-3.5">
      {rooms.map((room) => {
        const roomExams = exams.filter((e) => e.room === room);
        const seats = roomExams.reduce((s, e) => s + e.seats, 0);
        const enrolled = roomExams.reduce((s, e) => s + e.enrolled, 0);
        const pct = seats ? Math.round((enrolled / seats) * 100) : 0;
        const color = ROOM_COLORS[room] ?? "#1A56DB";

        return (
          <li key={room}>
            <div className="flex items-center justify-between text-[11px]">
              <span className="flex items-center gap-1.5 font-medium text-foreground">
                <span className="h-2 w-2 rounded-full" style={{ background: color }} />
                {room}
                <span className="text-muted-foreground">· {roomExams.length} exam{roomExams.length === 1 ? "" : "s"}</span>
              </span>
              <span className="text-muted-foreground">
                {enrolled}/{seats} seats · <span className="font-medium text-foreground">{pct}%</span>
              </span>
            </div>
            <Progress value={pct} className="mt-1.5 h-2" aria-label={`${room} utilization ${pct}%`} />
          </li>
        );
      })}
    </ul>
  );
}
