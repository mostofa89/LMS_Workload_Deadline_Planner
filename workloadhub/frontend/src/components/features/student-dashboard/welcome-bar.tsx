"use client";

// Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)

import { useQuery } from "@tanstack/react-query";
import { format } from "date-fns";
import { CalendarDays, Sparkles } from "lucide-react";
import { api } from "@/lib/api";
import { useAuth } from "@/contexts/auth-context";
import { useMounted } from "./use-mounted";

// ============================================================
// Welcome bar — time-aware greeting, motivational subtitle,
// functional semester select + academic year caption.
// ============================================================

export function WelcomeBar() {
  const { user } = useAuth();
  const mounted = useMounted();

  const assignmentsQ = useQuery({ queryKey: ["assignments"], queryFn: api.getAssignments });
  const studyHoursQ = useQuery({ queryKey: ["study-hours"], queryFn: api.getStudyHours });
  const semesterQ = useQuery({ queryKey: ["semester"], queryFn: api.getSemester });
  const pendingCount = (assignmentsQ.data ?? []).filter((a) => a.status === "pending").length;
  const weeklyHours =
    Math.round((studyHoursQ.data ?? []).reduce((s, d) => s + d.hours, 0) * 10) / 10;

  const hour = mounted ? new Date().getHours() : -1;
  const greeting =
    hour < 0 ? "Welcome back" : hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";
  const firstName = (user?.name ?? "there").split(" ")[0];

  return (
    <header className="flex flex-wrap items-start justify-between gap-3">
      <div className="min-w-0">
        <div className="flex items-center gap-2">
          <h1 className="text-xl font-bold tracking-tight text-foreground">
            {greeting}, {firstName}
          </h1>
          <Sparkles className="h-4 w-4 text-brand" aria-hidden="true" />
        </div>
        <p className="mt-0.5 text-[13px] text-muted-foreground">
          {assignmentsQ.isLoading
            ? "Loading your workspace…"
            : `You have ${pendingCount} pending deadlines and ${weeklyHours}h logged this week.`}
        </p>
        {mounted && (
          <p className="mt-1 flex items-center gap-1.5 text-[11px] text-muted-foreground">
            <CalendarDays className="h-3 w-3" aria-hidden="true" />
            {format(new Date(), "EEEE, MMMM d, yyyy")}
          </p>
        )}
      </div>
      <div className="flex flex-col items-end gap-1">
        <p className="rounded-md border border-border/70 px-2.5 py-1 text-xs font-medium">{semesterQ.data?.current ?? "…"}</p>
        <p className="text-[11px] text-muted-foreground">
          Academic Year {semesterQ.data?.academicYear ?? "…"}
        </p>
      </div>
    </header>
  );
}
