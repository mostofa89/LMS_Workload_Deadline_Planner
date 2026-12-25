"use client";

// Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)
// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import { StatusBadge } from "@/components/common/badges";
import { fmtDate, timeAgo } from "@/components/features/instructor/instructor-shared";
import { CalendarClock, Clock } from "lucide-react";
import type { ParentDeadline } from "./parent-shared";

// ============================================================
// Family Portal — read-only upcoming deadlines list
// No grade editing, no extension actions (privacy & role scope)
// ============================================================

export function UpcomingDeadlinesList({ deadlines }: { deadlines: ParentDeadline[] }) {
  const sorted = [...deadlines].sort(
    (a, b) => new Date(a.dueAt).getTime() - new Date(b.dueAt).getTime(),
  );

  return (
    <div>
      <ul className="space-y-3">
        {sorted.map((d) => (
          <li
            key={d.title}
            className="flex items-start justify-between gap-3 rounded-lg border border-border/70 bg-card p-3 transition-colors hover:bg-brand-soft/20"
          >
            <div className="min-w-0">
              <p className="truncate text-xs font-semibold text-foreground">{d.title}</p>
              <p className="mt-0.5 text-[11px] text-muted-foreground">{d.course}</p>
              <p className="mt-1.5 flex items-center gap-1.5 text-[11px] text-muted-foreground">
                <CalendarClock className="h-3 w-3 text-brand" />
                Due {fmtDate(d.dueAt)} · {timeAgo(d.dueAt)}
              </p>
            </div>
            <div className="shrink-0 pt-0.5">
              {d.submitted ? (
                <StatusBadge tone="success">Submitted</StatusBadge>
              ) : (
                <StatusBadge tone="warning">Not submitted yet</StatusBadge>
              )}
            </div>
          </li>
        ))}
      </ul>
      <div className="mt-4 flex items-start gap-2 rounded-lg bg-muted/60 p-3">
        <Clock className="mt-0.5 h-3.5 w-3.5 shrink-0 text-muted-foreground" />
        <p className="text-[11px] leading-relaxed text-muted-foreground">
          This list is read-only. Deadline changes, extensions and submissions are managed by the student
          and instructors.
        </p>
      </div>
    </div>
  );
}
