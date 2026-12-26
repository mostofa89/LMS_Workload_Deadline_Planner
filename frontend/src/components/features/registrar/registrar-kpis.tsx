"use client";

// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]
// Feature F27 / FR-27 — Exam Timetable [extra feature, no owner in the team table]

import { AlertTriangle, CalendarDays, DoorOpen, Users, Send } from "lucide-react";
import { StatCard } from "@/components/common/stat-card";
import type { Exam } from "@/types";

// ============================================================
// Registrar — examination control KPI row
// ============================================================

export function RegistrarKpis({ exams }: { exams: Exam[] }) {
  const studentsEnrolled = exams.reduce((s, e) => s + e.enrolled, 0);
  const clashes = exams.filter((e) => e.status === "clash").length;
  const rooms = new Set(exams.map((e) => e.room)).size;
  const published = exams.filter((e) => e.status === "published").length;

  return (
    <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
      <StatCard label="Total exams" value={exams.length} icon={CalendarDays} iconClassName="bg-brand-soft text-brand" />
      <StatCard
        label="Students enrolled"
        value={studentsEnrolled.toLocaleString()}
        icon={Users}
        iconClassName="bg-info-soft text-info"
      />
      <StatCard
        label="Exam clashes"
        value={clashes}
        icon={AlertTriangle}
        iconClassName={clashes > 0 ? "bg-danger-soft text-danger" : "bg-success-soft text-success"}
        footer={<p className="text-[11px] text-muted-foreground">{clashes ? "Requires resolution before publish" : "All clear"}</p>}
      />
      <StatCard label="Rooms booked" value={rooms} icon={DoorOpen} iconClassName="bg-purple-soft text-purple" />
      <StatCard label="Published" value={published} icon={Send} iconClassName="bg-success-soft text-success" />
    </div>
  );
}
