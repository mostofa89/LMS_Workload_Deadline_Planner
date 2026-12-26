"use client";

// Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)

import Link from "next/link";
import { differenceInCalendarDays, format, parseISO } from "date-fns";
import { ArrowRight, BookOpen, ClipboardList, CalendarClock, UserPlus } from "lucide-react";
import type { Course } from "@/types";
import { StatusBadge } from "@/components/common/badges";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { CourseIcon } from "@/components/layout/nav-icon";

// ============================================================
// Course presentation components shared by the courses listing:
// grid card, compact list row and loading skeleton.
// ============================================================

export function statusFor(course: Course): { label: string; tone: "brand" | "success" | "neutral" } {
  if (course.status === "completed") return { label: "Completed", tone: "success" };
  if (course.status === "upcoming") return { label: "Upcoming", tone: "neutral" };
  return { label: "In progress", tone: "brand" };
}

function IconTile({ course, size = "md" }: { course: Course; size?: "md" | "sm" }) {
  return (
    <span
      className={`flex shrink-0 items-center justify-center rounded-lg ${
        size === "md" ? "h-10 w-10" : "h-9 w-9"
      }`}
      style={{ background: `${course.color}1A`, color: course.color }}
    >
      <CourseIcon name={course.icon} className={size === "md" ? "h-5 w-5" : "h-4 w-4"} />
    </span>
  );
}

export function NextDeadlineChip({ course, className }: { course: Course; className?: string }) {
  if (!course.nextDeadline) {
    return (
      <span
        className={`inline-flex items-center gap-1.5 rounded-md bg-muted/60 px-2 py-1 text-[11px] text-muted-foreground ${className ?? ""}`}
      >
        <CalendarClock className="h-3 w-3" aria-hidden="true" />
        No upcoming deadline
      </span>
    );
  }
  const days = differenceInCalendarDays(parseISO(course.nextDeadline), new Date());
  const label = days < 0 ? "Overdue" : days === 0 ? "Due today" : `Due in ${days}d`;
  return (
    <span
      className={`inline-flex min-w-0 items-center gap-1.5 rounded-md bg-muted/60 px-2 py-1 text-[11px] text-muted-foreground ${className ?? ""}`}
    >
      <span className="h-1.5 w-1.5 shrink-0 rounded-full" style={{ background: course.color }} />
      <span className="shrink-0 font-medium text-foreground">{label}</span>
      <span className="truncate">· {course.nextDeadlineTitle}</span>
    </span>
  );
}

export function CourseCard({ course, onEnroll, enrolling }: {
  course: Course;
  onEnroll?: (course: Course) => void;
  enrolling?: boolean;
}) {
  const status = statusFor(course);
  return (
    <div className="group flex flex-col overflow-hidden rounded-xl border border-border/70 bg-card shadow-card transition-all duration-200 hover:-translate-y-0.5 hover:shadow-card-hover">
      <div
        className="h-1.5 w-full"
        style={{ background: `linear-gradient(90deg, ${course.color}, ${course.color}55)` }}
        aria-hidden="true"
      />
      <div className="flex flex-1 flex-col p-4">
        <div className="flex items-start justify-between gap-2">
          <div className="flex min-w-0 items-center gap-2.5">
            <IconTile course={course} />
            <div className="min-w-0">
              <p className="text-[10px] font-bold uppercase tracking-wide text-muted-foreground">{course.code}</p>
              <h3 className="truncate text-sm font-semibold text-foreground">{course.name}</h3>
            </div>
          </div>
          <StatusBadge tone={status.tone}>{status.label}</StatusBadge>
        </div>

        <p className="mt-2 truncate text-xs text-muted-foreground">{course.instructor}</p>

        <div className="mt-2.5 flex items-center gap-3 text-[11px] text-muted-foreground">
          <span className="inline-flex items-center gap-1">
            <BookOpen className="h-3 w-3" aria-hidden="true" />
            {course.totalModules} modules
          </span>
          <span className="inline-flex items-center gap-1">
            <ClipboardList className="h-3 w-3" aria-hidden="true" />
            {course.completedAssignments}/{course.totalAssignments} assignments
          </span>
        </div>

        <div className="mt-3">
          <div className="mb-1.5 flex items-center justify-between">
            <p className="text-[11px] text-muted-foreground">Progress</p>
            <p className="text-xs font-semibold text-foreground">{course.progress}%</p>
          </div>
          <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted">
            <div
              className="h-full rounded-full transition-all"
              style={{ width: `${course.progress}%`, background: course.color }}
            />
          </div>
        </div>

        <div className="mt-3">
          <NextDeadlineChip course={course} className="max-w-full" />
        </div>

        {course.enrolled === false && onEnroll ? (
          <Button size="sm" className="mt-4 w-full gap-1.5 bg-brand text-white hover:bg-brand/90" onClick={() => onEnroll(course)} disabled={enrolling}>
            <UserPlus className="h-3.5 w-3.5" aria-hidden="true" />
            {enrolling ? "Enrolling…" : "Enroll in course"}
          </Button>
        ) : (
          <Button asChild size="sm" className="mt-4 w-full gap-1.5 bg-brand text-white hover:bg-brand/90">
            <Link href={`/courses/${course.id}`}>
              Continue Learning
              <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
            </Link>
          </Button>
        )}
      </div>
    </div>
  );
}

export function CourseRow({ course, onEnroll, enrolling }: {
  course: Course;
  onEnroll?: (course: Course) => void;
  enrolling?: boolean;
}) {
  const status = statusFor(course);
  return (
    <div className="flex items-center gap-4 rounded-xl border border-border/70 bg-card p-3.5 shadow-card transition-all hover:shadow-card-hover">
      <IconTile course={course} size="sm" />
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
          <p className="text-[10px] font-bold uppercase tracking-wide text-muted-foreground">{course.code}</p>
          <h3 className="truncate text-[13px] font-semibold text-foreground">{course.name}</h3>
          <StatusBadge tone={status.tone}>{status.label}</StatusBadge>
        </div>
        <p className="mt-0.5 truncate text-[11px] text-muted-foreground">
          {course.instructor} · {course.credits} credits · {course.totalModules} modules
        </p>
      </div>
      <div className="hidden w-44 md:block">
        <div className="mb-1 flex items-center justify-between">
          <p className="text-[10px] text-muted-foreground">Progress</p>
          <p className="text-[11px] font-semibold text-foreground">{course.progress}%</p>
        </div>
        <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted">
          <div
            className="h-full rounded-full"
            style={{ width: `${course.progress}%`, background: course.color }}
          />
        </div>
      </div>
      <div className="hidden max-w-[240px] lg:block">
        <NextDeadlineChip course={course} className="max-w-full" />
      </div>
      {course.enrolled === false && onEnroll ? (
        <Button variant="outline" size="sm" className="shrink-0 bg-card" onClick={() => onEnroll(course)} disabled={enrolling}>
          {enrolling ? "Enrolling…" : "Enroll"}
        </Button>
      ) : (
        <Button asChild variant="outline" size="icon" className="h-8 w-8 shrink-0 bg-card" aria-label={`Open ${course.name}`}>
          <Link href={`/courses/${course.id}`}>
            <ArrowRight className="h-3.5 w-3.5" />
          </Link>
        </Button>
      )}
    </div>
  );
}

export function CourseCardSkeleton() {
  return (
    <div className="overflow-hidden rounded-xl border border-border/70 bg-card shadow-card">
      <Skeleton className="h-1.5 w-full rounded-none" />
      <div className="p-4">
        <div className="flex items-start justify-between">
          <div className="flex items-center gap-2.5">
            <Skeleton className="h-10 w-10 rounded-lg" />
            <div className="space-y-1.5">
              <Skeleton className="h-2.5 w-16" />
              <Skeleton className="h-3.5 w-36" />
            </div>
          </div>
          <Skeleton className="h-5 w-16 rounded-full" />
        </div>
        <Skeleton className="mt-3 h-3 w-40" />
        <Skeleton className="mt-3 h-1.5 w-full rounded-full" />
        <Skeleton className="mt-3 h-6 w-3/4 rounded-md" />
        <Skeleton className="mt-4 h-8 w-full rounded-md" />
      </div>
    </div>
  );
}

export function formatCourseDeadline(course: Course): string {
  if (!course.nextDeadline) return "No upcoming deadline";
  return format(parseISO(course.nextDeadline), "EEE, MMM d");
}
