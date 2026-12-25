"use client";

// Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)

import { useQuery } from "@tanstack/react-query";
import { CalendarDays, ClipboardCheck, GraduationCap, TrendingUp, TrendingDown, Users } from "lucide-react";
import { EmptyState } from "@/components/common/states";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { useAuth } from "@/contexts/auth-context";
import { dueLabel, initialsOf, instructorNameOf, MiniStat, ProgressRow } from "./instructor-shared";

// ============================================================
// Course overview — taught courses with enrollment, cohort
// progress, pending grading and attendance per course.
// ============================================================


export function CourseOverview() {
  const { user } = useAuth();
  const instructorName = instructorNameOf(user);

  const coursesQ = useQuery({ queryKey: ["courses"], queryFn: () => api.getCourses() });
  const queueQ = useQuery({ queryKey: ["grading-queue"], queryFn: () => api.getGradingQueue() });

  if (coursesQ.isLoading || queueQ.isLoading) {
    return (
      <div className="grid gap-4 md:grid-cols-2">
        {Array.from({ length: 2 }).map((_, i) => (
          <div key={i} className="rounded-xl border border-border/70 bg-card p-5 shadow-card">
            <Skeleton className="h-4 w-40" />
            <Skeleton className="mt-3 h-3 w-24" />
            <Skeleton className="mt-6 h-2 w-full" />
            <Skeleton className="mt-4 h-3 w-3/4" />
          </div>
        ))}
      </div>
    );
  }

  const taught = (coursesQ.data ?? []).filter((c) => c.instructor === instructorName);
  const queue = queueQ.data ?? [];

  if (taught.length === 0) {
    return (
      <EmptyState
        icon={GraduationCap}
        title="No courses assigned"
        description={`No active courses found for ${instructorName} this semester.`}
      />
    );
  }

  return (
    <div className="grid gap-4 md:grid-cols-2">
      {taught.map((course) => {
        const pending = queue.filter((g) => g.courseCode === course.code && g.status === "ungraded").length;
        return (
          <div
            key={course.id}
            className="flex flex-col rounded-xl border border-border/70 bg-card p-5 shadow-card transition-shadow hover:shadow-card-hover"
          >
            <div className="flex items-start justify-between gap-3">
              <div className="flex min-w-0 items-start gap-3">
                <div
                  className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg text-xs font-bold"
                  style={{ backgroundColor: `${course.color}14`, color: course.color }}
                >
                  {initialsOf(course.name)}
                </div>
                <div className="min-w-0">
                  <h3 className="truncate text-sm font-semibold text-foreground">{course.name}</h3>
                  <p className="text-xs text-muted-foreground">
                    {course.code} · {course.credits} credits
                  </p>
                </div>
              </div>
              <span
                className="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium"
                style={{ backgroundColor: course.improvement >= 0 ? "#e3f7ef" : "#fdeaea", color: course.improvement >= 0 ? "#10b981" : "#ef4444" }}
              >
                {course.improvement >= 0 ? <TrendingUp className="h-3 w-3" /> : <TrendingDown className="h-3 w-3" />}
                {course.improvement >= 0 ? "+" : ""}{course.improvement}%
              </span>
            </div>

            <div className="mt-4 grid grid-cols-3 gap-2 text-center">
              <MiniStat icon={Users} value={course.enrolledStudents} label="Enrolled" />
              <MiniStat icon={ClipboardCheck} value={pending} label="To grade" valueClassName={pending > 0 ? "text-warning" : "text-success"} />
              <MiniStat icon={GraduationCap} value={`${course.attendance}%`} label="Attendance" />
            </div>

            <ProgressRow label="Cohort progress" value={course.progress} color={course.color} className="mt-4" />

            <div className="mt-4 flex items-center gap-1.5 border-t border-border/60 pt-3 text-xs text-muted-foreground">
              <CalendarDays className="h-3.5 w-3.5 shrink-0" />
              <span className="truncate">
                Next deadline · {course.nextDeadlineTitle} — <span className="font-medium text-foreground">{course.nextDeadline ? dueLabel(course.nextDeadline) : "—"}</span>
              </span>
            </div>
          </div>
        );
      })}
    </div>
  );
}
