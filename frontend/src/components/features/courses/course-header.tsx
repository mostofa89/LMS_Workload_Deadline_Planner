"use client";

// Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)

import { GraduationCap, Users } from "lucide-react";
import type { Course } from "@/types";
import { StatusBadge } from "@/components/common/badges";
import { ProgressRing } from "@/components/common/progress-ring";
import { Skeleton } from "@/components/ui/skeleton";
import { CourseIcon } from "@/components/layout/nav-icon";

// ============================================================
// Course details header — colored gradient banner with course
// identity, meta chips and a progress ring.
// ============================================================

export function CourseHeader({ course }: { course: Course }) {
  const tone = course.status === "completed" ? "success" : course.status === "upcoming" ? "neutral" : "brand";
  const statusLabel =
    course.status === "completed" ? "Completed" : course.status === "upcoming" ? "Upcoming" : "In progress";

  return (
    <section
      className="overflow-hidden rounded-xl border border-border/70 shadow-card"
      aria-label={`${course.code} ${course.name} overview`}
    >
      <div
        className="relative p-5 text-white"
        style={{
          background: `linear-gradient(120deg, ${course.color} 0%, ${course.color}C4 55%, #0C2B64 135%)`,
        }}
      >
        <div
          className="pointer-events-none absolute -right-10 -top-14 h-44 w-44 rounded-full bg-card/10 blur-2xl"
          aria-hidden="true"
        />
        <div className="relative flex flex-wrap items-center justify-between gap-5">
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-3">
              <span className="flex h-12 w-12 shrink-0 items-center justify-center rounded-xl bg-card/15 backdrop-blur-sm">
                <CourseIcon name={course.icon} className="h-6 w-6 text-white" />
              </span>
              <div className="min-w-0">
                <p className="text-[11px] font-bold uppercase tracking-widest text-white/70">{course.code}</p>
                <h1 className="truncate text-lg font-bold tracking-tight text-white">{course.name}</h1>
              </div>
            </div>

            <p className="mt-2.5 truncate text-xs text-white/85">
              {course.instructor} · {course.department} · Semester {course.semester}
            </p>

            <div className="mt-3 flex flex-wrap items-center gap-2">
              <StatusBadge tone={tone}>{statusLabel}</StatusBadge>
              <span className="inline-flex items-center gap-1 rounded-full bg-card/15 px-2 py-0.5 text-[11px] font-medium text-white">
                <GraduationCap className="h-3 w-3" aria-hidden="true" />
                {course.credits} credits
              </span>
              <span className="inline-flex items-center gap-1 rounded-full bg-card/15 px-2 py-0.5 text-[11px] font-medium text-white">
                <Users className="h-3 w-3" aria-hidden="true" />
                {course.enrolledStudents} enrolled
              </span>
              {course.grade && (
                <span className="inline-flex items-center rounded-full bg-card/15 px-2 py-0.5 text-[11px] font-semibold text-white">
                  Current grade: {course.grade}
                </span>
              )}
            </div>
          </div>

          <div className="shrink-0 self-center">
            <ProgressRing
              value={course.progress}
              size={96}
              strokeWidth={9}
              color="#FFFFFF"
              trackColor="rgba(255,255,255,0.25)"
            >
              <p className="text-lg font-bold text-white">{course.progress}%</p>
              <p className="text-[10px] text-white/70">complete</p>
            </ProgressRing>
          </div>
        </div>
      </div>
    </section>
  );
}

export function CourseHeaderSkeleton() {
  return (
    <div className="overflow-hidden rounded-xl border border-border/70 shadow-card">
      <div className="bg-muted p-5">
        <div className="flex items-center justify-between gap-5">
          <div className="flex items-center gap-3">
            <Skeleton className="h-12 w-12 rounded-xl" />
            <div className="space-y-2">
              <Skeleton className="h-2.5 w-16" />
              <Skeleton className="h-5 w-56" />
            </div>
          </div>
          <Skeleton className="h-24 w-24 rounded-full" />
        </div>
      </div>
    </div>
  );
}
