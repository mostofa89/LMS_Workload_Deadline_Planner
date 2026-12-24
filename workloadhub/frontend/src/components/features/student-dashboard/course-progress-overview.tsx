"use client";

// Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { ArrowRight } from "lucide-react";
import { api } from "@/lib/api";
import { StatusBadge } from "@/components/common/badges";
import { Skeleton } from "@/components/ui/skeleton";
import { CourseIcon } from "@/components/layout/nav-icon";
import { statusFor } from "@/components/features/courses/course-card";

// ============================================================
// Course Progress Overview — per-course progress bars, lessons
// left and status, in a 2x2 grid with a "View all" footer.
// ============================================================

export function CourseProgressOverview() {
  const coursesQ = useQuery({ queryKey: ["courses"], queryFn: api.getCourses });
  const courses = (coursesQ.data ?? []).slice(0, 4);

  return (
    <div className="flex flex-col rounded-xl border border-border/70 bg-card p-5 shadow-card">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-foreground">Course Progress Overview</h3>
          <p className="mt-0.5 text-xs text-muted-foreground">
            Completion across your active enrollments this semester
          </p>
        </div>
      </div>

      {coursesQ.isLoading ? (
        <div className="mt-4 grid flex-1 gap-3 lg:grid-cols-2">
          {Array.from({ length: 4 }).map((_, i) => (
            <div key={i} className="rounded-lg border border-border/60 p-3.5">
              <div className="flex items-center gap-2.5">
                <Skeleton className="h-8 w-8 rounded-lg" />
                <div className="flex-1 space-y-1.5">
                  <Skeleton className="h-3 w-40" />
                  <Skeleton className="h-2.5 w-24" />
                </div>
                <Skeleton className="h-5 w-16 rounded-full" />
              </div>
              <Skeleton className="mt-3 h-1.5 w-full rounded-full" />
            </div>
          ))}
        </div>
      ) : (
        <div className="mt-4 grid flex-1 gap-3 lg:grid-cols-2">
          {courses.map((course) => {
            const status = statusFor(course);
            return (
              <div
                key={course.id}
                className="rounded-lg border border-border/60 p-3.5 transition-shadow hover:shadow-card-hover"
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="flex min-w-0 items-center gap-2.5">
                    <span
                      className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg"
                      style={{ background: `${course.color}1A`, color: course.color }}
                    >
                      <CourseIcon name={course.icon} className="h-4 w-4" />
                    </span>
                    <div className="min-w-0">
                      <p className="truncate text-xs font-semibold text-foreground">
                        <span className="text-[10px] font-bold uppercase tracking-wide text-muted-foreground">
                          {course.code}
                        </span>
                        {" · "}
                        {course.name}
                      </p>
                      <p className="truncate text-[11px] text-muted-foreground">{course.instructor}</p>
                    </div>
                  </div>
                  <StatusBadge tone={status.tone}>{status.label}</StatusBadge>
                </div>

                <div className="mt-3 h-1.5 w-full overflow-hidden rounded-full bg-muted">
                  <div
                    className="h-full rounded-full transition-all"
                    style={{ width: `${course.progress}%`, background: course.color }}
                  />
                </div>

                <div className="mt-2 flex items-center justify-between gap-2">
                  <p className="text-xs font-semibold text-foreground">{course.progress}% complete</p>
                  <p className="text-[11px] text-muted-foreground">
                    {course.remainingLessons} lessons left
                  </p>
                </div>
              </div>
            );
          })}
        </div>
      )}

      <div className="mt-4 border-t border-border/60 pt-3">
        <Link
          href="/courses"
          className="inline-flex items-center gap-1 text-xs font-medium text-brand transition-colors hover:text-brand/80"
        >
          View all courses
          <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
        </Link>
      </div>
    </div>
  );
}
