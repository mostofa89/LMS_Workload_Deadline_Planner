"use client";

// Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)
// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import { EmptyState } from "@/components/common/states";
import { Megaphone, Pin } from "lucide-react";
import { timeAgo } from "@/components/features/instructor/instructor-shared";
import type { Announcement as ParentAnnouncement } from "@/types";

// ============================================================
// Family Portal — important announcements (max 4, clamped)
// Served by /parent/summary (announcements) — pinned/important
// institutional & course notices only. No announcements API is
// called here, the parent role has no announcements capability.
// ============================================================

export function ParentAnnouncements({ announcements }: { announcements: ParentAnnouncement[] }) {
  const important = (announcements ?? [])
    .filter((a) => a.priority === "important" || a.pinned)
    .slice(0, 4);

  if (!important.length) {
    return <EmptyState icon={Megaphone} title="No important announcements" description="Nothing urgent from the university right now." />;
  }

  return (
    <ul className="space-y-3">
      {important.map((a) => (
        <li key={a.id} className="rounded-lg border border-border/70 bg-card p-3 transition-colors hover:bg-brand-soft/20">
          <div className="flex items-start justify-between gap-2">
            <p className="flex min-w-0 items-center gap-1.5 text-xs font-semibold text-foreground">
              {a.pinned && <Pin className="h-3 w-3 shrink-0 text-brand" />}
              <span className="truncate">{a.title}</span>
            </p>
            <span className="shrink-0 text-[10px] text-muted-foreground">{timeAgo(a.at)}</span>
          </div>
          <p className="mt-1 line-clamp-2 text-[11px] leading-relaxed text-muted-foreground">{a.body}</p>
          <p className="mt-1.5 text-[10px] text-muted-foreground">
            {a.author}{a.courseCode ? ` · ${a.courseCode}` : ""}
          </p>
        </li>
      ))}
    </ul>
  );
}
