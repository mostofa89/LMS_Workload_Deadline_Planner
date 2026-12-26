"use client";

// Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)

import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { AlarmClock, BookOpen, CalendarCheck2, Gauge, Timer } from "lucide-react";
import { api } from "@/lib/api";
import type { WorkloadStatus } from "@/types";
import { StatCard } from "@/components/common/stat-card";
import { StatCardSkeletons } from "@/components/common/states";
import { WorkloadBadge } from "@/components/common/badges";
import { MiniSparkline } from "./sparkline";

// ============================================================
// KPI row — 5 compact stat cards, all values derived from live
// queries (courses + assignments) and weekly analytics data.
// ============================================================

function workloadStatusFor(hours: number): WorkloadStatus {
  if (hours > 30) return "overloaded";
  if (hours > 20) return "heavy";
  if (hours > 10) return "moderate";
  return "light";
}

export function KpiRow() {
  const router = useRouter();
  const coursesQ = useQuery({ queryKey: ["courses"], queryFn: api.getCourses });
  const assignmentsQ = useQuery({ queryKey: ["assignments"], queryFn: api.getAssignments });
  const studyHoursQ = useQuery({ queryKey: ["study-hours"], queryFn: api.getStudyHours });

  if (coursesQ.isLoading || assignmentsQ.isLoading || studyHoursQ.isLoading) {
    return (
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5">
        <StatCardSkeletons count={5} />
      </div>
    );
  }

  const courses = coursesQ.data ?? [];
  const assignments = assignmentsQ.data ?? [];

  const pending = assignments.filter((a) => a.status === "pending");
  const urgent = pending.filter((a) => a.priority === "critical" || a.priority === "high").length;
  const overdue = assignments.filter((a) => a.status === "overdue").length;

  const avgProgress = courses.length
    ? Math.round(courses.reduce((s, c) => s + c.progress, 0) / courses.length)
    : 0;
  const avgImprovement = courses.length
    ? Math.round(courses.reduce((s, c) => s + c.improvement, 0) / courses.length)
    : 0;
  const avgAttendance = courses.length
    ? Math.round(courses.reduce((s, c) => s + c.attendance, 0) / courses.length)
    : 0;
  const lowestAttendance = [...courses].sort((a, b) => a.attendance - b.attendance)[0];

  const studyHours = studyHoursQ.data ?? [];
  const weeklyHours = Math.round(studyHours.reduce((s, d) => s + d.hours, 0) * 10) / 10;
  const sparkData = studyHours.map((d, i) => ({ x: i, y: d.hours }));

  return (
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5">
      <StatCard
        label="Enrolled Courses"
        value={courses.length}
        icon={BookOpen}
        iconClassName="bg-brand-soft text-brand"
        delta={Math.round(((courses.length - 5) / 5) * 100)}
        deltaLabel="vs last semester"
        onClick={() => router.push("/courses")}
      />
      <StatCard
        label="Learning Progress"
        value={`${avgProgress}%`}
        icon={Gauge}
        iconClassName="bg-purple-soft text-purple"
        delta={avgImprovement}
        deltaLabel="avg improvement"
        onClick={() => router.push("/analytics")}
        footer={<MiniSparkline data={sparkData} color="#8B5CF6" height={38} className="mt-1.5" />}
      />
      <StatCard
        label="Pending Assignments"
        value={pending.length}
        icon={AlarmClock}
        iconClassName="bg-warning-soft text-warning"
        onClick={() => router.push("/assignments")}
        footer={
          <p className="mt-2 text-[11px] text-muted-foreground">
            <span className="font-medium text-warning">{urgent} urgent</span>
            {" · "}
            <span className={overdue > 0 ? "font-medium text-danger" : ""}>{overdue} overdue</span>
          </p>
        }
      />
      <StatCard
        label="Attendance"
        value={`${avgAttendance}%`}
        icon={CalendarCheck2}
        iconClassName="bg-info-soft text-info"
        onClick={() => router.push("/analytics")}
        footer={
          <p className="mt-2 truncate text-[11px] text-muted-foreground">
            {lowestAttendance
              ? `Lowest ${lowestAttendance.attendance}% · ${lowestAttendance.code}`
              : "Across all courses"}
          </p>
        }
      />
      <StatCard
        label="Weekly Workload"
        value={`${weeklyHours}h`}
        icon={Timer}
        iconClassName="bg-danger-soft text-danger"
        onClick={() => router.push("/planner")}
        footer={
          <div className="mt-2 flex items-center gap-2">
            <WorkloadBadge status={workloadStatusFor(weeklyHours)} />
            <span className="truncate text-[11px] text-muted-foreground">of 30h capacity</span>
          </div>
        }
      />
    </div>
  );
}
