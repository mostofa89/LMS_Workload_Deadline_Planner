"use client";

// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, ArrowLeftRight, CalendarClock, Layers, Users } from "lucide-react";
import { StatCard } from "@/components/common/stat-card";
import { StatCardSkeletons } from "@/components/common/states";
import { WorkloadBadge } from "@/components/common/badges";
import { api } from "@/lib/api";
import type { Course } from "@/types";
import { FadeIn } from "@/components/common/fade-in";

/** Sections are derived deterministically: 4-credit courses run 2 sections, 3-credit run 1. */
export function sectionCount(courses: Course[]): number {
  return courses.reduce((sum, c) => sum + (c.credits >= 4 ? 2 : 1), 0);
}

/** Composite cross-course workload score: enrollment-weighted performance minus W8 deadline density. */
/** Age in whole days of the oldest request in the list (0 when empty). */
export function oldestPendingAgeDays(requests: { at: string }[]): number {
  return requests.length ? Math.max(...requests.map((s) => Math.floor((Date.now() - new Date(s.at).getTime()) / 86400000))) : 0;
}

export function workloadScore(courses: Course[], weeklyDeadlines: number): number {
  const students = courses.reduce((s, c) => s + c.enrolledStudents, 0) || 1;
  const weightedPerf = courses.reduce((s, c) => s + c.performanceScore * c.enrolledStudents, 0) / students;
  const densityPenalty = Math.round(weeklyDeadlines / 6);
  return Math.max(0, Math.min(100, Math.round(weightedPerf - densityPenalty)));
}

export function CoordinatorKpis() {
  const coursesQ = useQuery({ queryKey: ["courses"], queryFn: () => api.getCourses() });
  const weeklyQ = useQuery({ queryKey: ["weekly-deadlines"], queryFn: async () => api.getWeeklyDeadlineDistribution() });
  const clashesQ = useQuery({ queryKey: ["clash-alerts"], queryFn: () => api.getClashAlerts() });
  const swapsQ = useQuery({ queryKey: ["deadline-swaps"], queryFn: () => api.getDeadlineSwaps() });

  if (coursesQ.isLoading || weeklyQ.isLoading || clashesQ.isLoading || swapsQ.isLoading) {
    return (
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-6">
        <StatCardSkeletons count={6} />
      </div>
    );
  }

  const courses = coursesQ.data ?? [];
  const weekly = weeklyQ.data ?? [];
  const clashes = clashesQ.data ?? [];
  const swaps = swapsQ.data ?? [];

  const sections = sectionCount(courses);
  const enrollment = courses.reduce((s, c) => s + c.enrolledStudents, 0);
  const w8 = weekly.find((w) => w.week === "W8");
  const w8Total = w8 ? w8.assignments + w8.quizzes + w8.exams + w8.projects : 0;
  const w7 = weekly.find((w) => w.week === "W7");
  const w7Total = w7 ? w7.assignments + w7.quizzes + w7.exams + w7.projects : 0;
  const score = workloadScore(courses, w8Total);
  const pendingSwaps = swaps.filter((s) => s.status === "pending");
  const oldestPendingDays = oldestPendingAgeDays(pendingSwaps);

  return (
    <FadeIn className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-6">
      <StatCard
        label="Total courses & sections"
        value={`${courses.length} · ${sections}`}
        icon={Layers}
        iconClassName="bg-brand-soft text-brand"
        footer={<span className="text-[11px] text-muted-foreground">Courses · sections running this term</span>}
      />
      <StatCard
        label="Student enrollment"
        value={enrollment}
        icon={Users}
        iconClassName="bg-info-soft text-info"
      />
      {/* Workload score tile with severity badge */}
      <div className="group relative rounded-xl border border-border/70 bg-card p-4 shadow-card transition-all duration-200">
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0">
            <p className="truncate text-xs font-medium text-muted-foreground">Cross-course workload score</p>
            <p className="mt-1 text-2xl font-semibold tracking-tight text-foreground">{score}/100</p>
          </div>
          <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-warning-soft text-warning">
            <AlertTriangle size={18} className="h-4.5 w-4.5" />
          </div>
        </div>
        <div className="mt-2 flex h-5 items-center">
          <WorkloadBadge status="heavy" />
          <span className="ml-2 text-[11px] text-muted-foreground">Perf &amp; W8 density composite</span>
        </div>
      </div>
      <StatCard
        label="Weekly deadlines"
        value={w8Total}
        icon={CalendarClock}
        iconClassName="bg-purple-soft text-purple"
        footer={<span className="text-[11px] text-muted-foreground">Week 8 · {w8Total >= w7Total ? `+${w8Total - w7Total}` : w8Total - w7Total} vs W7</span>}
      />
      <StatCard
        label="Active conflicts"
        value={clashes.length}
        icon={AlertTriangle}
        iconClassName="bg-danger-soft text-danger"
        footer={<span className="text-[11px] text-muted-foreground">{clashes.filter((c) => c.severity === "critical").length} critical · {clashes.filter((c) => c.severity === "high").length} high · {clashes.filter((c) => c.severity === "medium").length} medium</span>}
      />
      <StatCard
        label="Pending swap requests"
        value={pendingSwaps.length}
        icon={ArrowLeftRight}
        iconClassName="bg-success-soft text-success"
        footer={<span className="text-[11px] text-muted-foreground">{pendingSwaps.length ? `Oldest waiting ${oldestPendingDays}d` : "Queue clear"}</span>}
      />
    </FadeIn>
  );
}
