"use client";

// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import { useQuery } from "@tanstack/react-query";
import { CalendarDays, ClipboardCheck, GraduationCap, Users } from "lucide-react";
import { EmptyState } from "@/components/common/states";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { dueLabel, initialsOf, MiniStat, ProgressRow, useAssignedCourses } from "@/components/features/instructor/instructor-shared";

// ============================================================
// TA — my assigned course cards (access limited to assigned
// course sections per role policy).
// ============================================================

export function TaCourseCard() {
  const { assignedIds, coursesQ } = useAssignedCourses();

  const queueQ = useQuery({ queryKey: ["grading-queue"], queryFn: () => api.getGradingQueue() });

  if (coursesQ.isLoading || queueQ.isLoading) {
    return (
      <div className="rounded-xl border border-border/70 bg-card p-5 shadow-card">
        <Skeleton className="h-4 w-40" />
        <Skeleton className="mt-3 h-3 w-24" />
        <Skeleton className="mt-6 h-2 w-full" />
        <Skeleton className="mt-4 h-3 w-3/4" />
      </div>
    );
  }

  const assigned = (coursesQ.data ?? []).filter((c) => assignedIds.includes(c.id));
  const queue = queueQ.data ?? [];

  if (assigned.length === 0) {
    return (
      <EmptyState
        icon={GraduationCap}
        title="No assigned courses"
        description="You have not been assigned to any course sections this semester."
        className="py-8"
      />
    );
  }

  return (
    <div className="space-y-4">
      {assigned.map((course) => {
        const pending = queue.filter((g) => g.courseCode === course.code && g.status === "ungraded").length;
        return (
          <div key={course.id} className="rounded-xl border border-border/70 bg-card p-4 shadow-card transition-shadow hover:shadow-card-hover">
            <div className="flex items-start gap-3">
              <div
                className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg text-xs font-bold"
                style={{ backgroundColor: `${course.color}14`, color: course.color }}
              >
                {initialsOf(course.name)}
              </div>
              <div className="min-w-0 flex-1">
                <h3 className="truncate text-sm font-semibold text-foreground">{course.name}</h3>
                <p className="text-xs text-muted-foreground">{course.code} · {course.enrolledStudents} students</p>
              </div>
              <span className="rounded-full bg-brand-soft px-2 py-0.5 text-[10px] font-medium text-brand">Assigned</span>
            </div>

            <div className="mt-3 grid grid-cols-3 gap-2 text-center">
              <MiniStat icon={ClipboardCheck} value={pending} label="To grade" valueClassName={pending > 0 ? "text-warning" : "text-success"} />
              <MiniStat icon={Users} value={`${course.attendance}%`} label="Attendance" />
              <MiniStat icon={GraduationCap} value={course.performanceScore} label="Perf. score" />
            </div>

            <ProgressRow label="Section progress" value={course.progress} color={course.color} className="mt-3" />

            {course.nextDeadline && (
              <div className="mt-3 flex items-center gap-1.5 border-t border-border/60 pt-2.5 text-[11px] text-muted-foreground">
                <CalendarDays className="h-3.5 w-3.5 shrink-0" />
                <span className="truncate">
                  {course.nextDeadlineTitle} — <span className="font-medium text-foreground">{dueLabel(course.nextDeadline)}</span>
                </span>
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
