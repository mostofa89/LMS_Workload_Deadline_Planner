"use client";

// Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)

import { useRouter } from "next/navigation";
import { differenceInHours, format, parseISO } from "date-fns";
import { CheckCircle2, ChevronRight, Mail } from "lucide-react";
import type { Assignment, Course } from "@/types";
import { PriorityBadge, StatusBadge } from "@/components/common/badges";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Button } from "@/components/ui/button";
import { StatTile } from "@/components/common/stat-tile";

// ============================================================
// Course details · Overview tab — description, objectives,
// instructor card, progress stats and upcoming assessments.
// ============================================================

function firstLastInitials(name: string): string {
  const words = name
    .split(" ")
    .filter((w) => w.length > 1 && !w.endsWith("."))
    .map((w) => w[0]);
  return (words.slice(0, 1).join("") + words.slice(-1).join("")).toUpperCase() || "IN";
}

export function CourseOverviewTab({
  course,
  assignments,
  loadingAssignments,
}: {
  course: Course;
  assignments: Assignment[];
  loadingAssignments: boolean;
}) {
  const router = useRouter();

  const upcoming = assignments
    .filter((a) => a.courseId === course.id && a.status === "pending")
    .sort((a, b) => +parseISO(a.dueAt) - +parseISO(b.dueAt));

  const stats = [
    { label: "Attendance", value: `${course.attendance}%` },
    { label: "Performance score", value: String(course.performanceScore) },
    { label: "Lessons remaining", value: String(course.remainingLessons) },
    { label: "Assignments done", value: `${course.completedAssignments}/${course.totalAssignments}` },
  ];

  return (
    <div className="space-y-4">
      <div className="grid gap-4 lg:grid-cols-3">
        <div className="space-y-4 lg:col-span-2">
          <section className="rounded-xl border border-border/70 bg-card p-5 shadow-card">
            <h2 className="text-sm font-semibold text-foreground">About this course</h2>
            <p className="mt-2 text-[13px] leading-relaxed text-muted-foreground">{course.description}</p>
            <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
              {stats.map((s) => (
                <StatTile key={s.label} value={s.value} label={s.label} />
              ))}
            </div>
          </section>

          <section className="rounded-xl border border-border/70 bg-card p-5 shadow-card">
            <h2 className="text-sm font-semibold text-foreground">Learning objectives</h2>
            <ul className="mt-3 space-y-2.5">
              {course.objectives.map((obj) => (
                <li key={obj} className="flex items-start gap-2.5 text-[13px] text-foreground">
                  <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-success" aria-hidden="true" />
                  <span>{obj}</span>
                </li>
              ))}
            </ul>
          </section>
        </div>

        <div className="space-y-4">
          <section className="rounded-xl border border-border/70 bg-card p-5 shadow-card">
            <h2 className="text-sm font-semibold text-foreground">Instructor</h2>
            <div className="mt-3 flex items-center gap-3">
              <Avatar className="h-11 w-11 border border-border/60">
                <AvatarFallback
                  className="text-xs font-semibold text-white"
                  style={{ background: course.color }}
                >
                  {firstLastInitials(course.instructor)}
                </AvatarFallback>
              </Avatar>
              <div className="min-w-0">
                <p className="truncate text-[13px] font-semibold text-foreground">{course.instructor}</p>
                <p className="truncate text-[11px] text-muted-foreground">{course.department}</p>
              </div>
            </div>
            <Button asChild variant="outline" size="sm" className="mt-3.5 w-full gap-1.5 bg-card text-xs">
              <a href={`mailto:${course.instructorEmail}`}>
                <Mail className="h-3.5 w-3.5" aria-hidden="true" />
                Contact instructor
              </a>
            </Button>
          </section>

          <section className="rounded-xl border border-border/70 bg-card p-5 shadow-card">
            <h2 className="text-sm font-semibold text-foreground">At a glance</h2>
            <dl className="mt-3 space-y-2.5 text-xs">
              <div className="flex items-center justify-between">
                <dt className="text-muted-foreground">Course code</dt>
                <dd className="font-medium text-foreground">{course.code}</dd>
              </div>
              <div className="flex items-center justify-between">
                <dt className="text-muted-foreground">Credits</dt>
                <dd className="font-medium text-foreground">{course.credits}</dd>
              </div>
              <div className="flex items-center justify-between">
                <dt className="text-muted-foreground">Modules</dt>
                <dd className="font-medium text-foreground">{course.totalModules}</dd>
              </div>
              <div className="flex items-center justify-between">
                <dt className="text-muted-foreground">Enrolled students</dt>
                <dd className="font-medium text-foreground">{course.enrolledStudents}</dd>
              </div>
              <div className="flex items-center justify-between">
                <dt className="text-muted-foreground">Your grade</dt>
                <dd className="font-semibold text-brand">{course.grade ?? "—"}</dd>
              </div>
            </dl>
          </section>
        </div>
      </div>

      <section className="rounded-xl border border-border/70 bg-card p-5 shadow-card">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-foreground">Upcoming assessments</h2>
          <p className="text-[11px] text-muted-foreground">{upcoming.length} pending</p>
        </div>
        <div className="mt-3 divide-y divide-border/60">
          {loadingAssignments ? (
            Array.from({ length: 2 }).map((_, i) => (
              <div key={i} className="h-12 animate-pulse bg-muted/40" />
            ))
          ) : upcoming.length === 0 ? (
            <p className="py-6 text-center text-xs text-muted-foreground">
              Nothing pending — all caught up in this course.
            </p>
          ) : (
            upcoming.map((a) => {
              const diffH = differenceInHours(parseISO(a.dueAt), new Date());
              const urgency =
                a.status === "overdue" || diffH < 0
                  ? "text-danger"
                  : diffH <= 48
                    ? "text-warning"
                    : "text-muted-foreground";
              return (
                <button
                  key={a.id}
                  type="button"
                  onClick={() => router.push(`/assignments/${a.id}`)}
                  className="flex w-full items-center gap-3 py-2.5 text-left transition-colors first:pt-1 hover:bg-muted/30"
                >
                  <span
                    className="h-2 w-2 shrink-0 rounded-full"
                    style={{ background: a.courseColor }}
                    aria-hidden="true"
                  />
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-xs font-medium text-foreground">{a.title}</p>
                    <p className="text-[11px] capitalize text-muted-foreground">{a.type.replace("_", " ")}</p>
                  </div>
                  <span className={`hidden whitespace-nowrap text-[11px] font-medium sm:block ${urgency}`}>
                    Due {format(parseISO(a.dueAt), "EEE, MMM d · HH:mm")}
                  </span>
                  <PriorityBadge priority={a.priority} className="hidden sm:inline-flex" />
                  <StatusBadge tone={a.status === "overdue" ? "danger" : "info"}>
                    {a.status === "overdue" ? "Overdue" : "Pending"}
                  </StatusBadge>
                  <ChevronRight className="h-3.5 w-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />
                </button>
              );
            })
          )}
        </div>
      </section>
    </div>
  );
}
