"use client";

// Feature F6 / FR-06 — Unified Deadline Calendar (Owner: Member 2)

import { useQuery } from "@tanstack/react-query";
import { Link2 } from "lucide-react";
import { ChartSkeleton } from "@/components/common/states";
import { api } from "@/lib/api";
import { AssessmentStatusBadge, TypeBadge, dueLabel, fmtDate, fmtDateTime } from "./instructor-shared";

// ============================================================
// Assessment deadline mini-calendar — upcoming timeline rows
// ============================================================

export function DeadlineTimeline() {
  const assessmentsQ = useQuery({ queryKey: ["assessments"], queryFn: () => api.getAssessments() });
  const coursesQ = useQuery({ queryKey: ["courses"], queryFn: () => api.getCourses() });

  if (assessmentsQ.isLoading || coursesQ.isLoading) return <ChartSkeleton />;

  const now = Date.now();
  const colorByCode = new Map((coursesQ.data ?? []).map((c) => [c.code, c.color]));
  const upcoming = (assessmentsQ.data ?? [])
    .filter((a) => new Date(a.dueAt).getTime() >= now - 86400000)
    .sort((a, b) => new Date(a.dueAt).getTime() - new Date(b.dueAt).getTime())
    .slice(0, 6);

  return (
    <div className="space-y-1">
      {upcoming.length === 0 && <p className="py-8 text-center text-xs text-muted-foreground">No upcoming deadlines.</p>}
      {upcoming.map((a) => {
        const pct = a.totalStudents ? Math.round((a.submissionsCount / a.totalStudents) * 100) : 0;
        const color = colorByCode.get(a.courseCode) ?? "#1A56DB";
        return (
          <div key={a.id} className="flex gap-3 rounded-lg px-2 py-2.5 transition-colors hover:bg-muted/50">
            <div className="flex w-12 shrink-0 flex-col items-center justify-center rounded-lg bg-muted/70 py-1.5">
              <span className="text-[10px] font-medium uppercase text-muted-foreground">
                {new Date(a.dueAt).toLocaleDateString("en-US", { month: "short" })}
              </span>
              <span className="text-base font-bold leading-tight text-foreground">{new Date(a.dueAt).getDate()}</span>
            </div>
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-1.5">
                <p className="truncate text-[13px] font-medium text-foreground">{a.title}</p>
                <TypeBadge type={a.type} />
              </div>
              <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11px] text-muted-foreground">
                <span className="inline-flex items-center gap-1">
                  <span className="h-1.5 w-1.5 rounded-full" style={{ backgroundColor: color }} />
                  {a.courseCode}
                </span>
                <span>·</span>
                <span>{fmtDateTime(a.dueAt)} · {dueLabel(a.dueAt)}</span>
              </div>
              <div className="mt-1.5 flex items-center gap-2">
                <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-muted">
                  <div className="h-full rounded-full transition-all duration-700" style={{ width: `${pct}%`, backgroundColor: color }} />
                </div>
                <span className="w-16 shrink-0 text-right text-[11px] text-muted-foreground">{a.submissionsCount}/{a.totalStudents}</span>
              </div>
            </div>
            <div className="flex shrink-0 flex-col items-end gap-1">
              <AssessmentStatusBadge status={a.status} />
              <span className="text-[10px] text-muted-foreground">{fmtDate(a.dueAt)}</span>
            </div>
          </div>
        );
      })}
      <div className="mt-2 flex items-center gap-1 border-t border-border/60 px-2 pt-2.5 text-[11px] text-muted-foreground">
        <Link2 className="h-3 w-3" />
        <span>Submission bars show received / expected submissions</span>
      </div>
    </div>
  );
}
