"use client";

// Feature F20 / FR-20 — Announcements and Discussion Threads (Owner: Member 4)

import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { Pin, Plus } from "lucide-react";
import { EmptyState } from "@/components/common/states";
import { StatusBadge } from "@/components/common/badges";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import type { Announcement, Course } from "@/types";
import { timeAgo } from "./instructor-shared";

// ============================================================
// Announcements management — list announcements for the
// instructor's courses (+ department & institutional scopes).
// Posting is handled by the shared page-level dialog.
// ============================================================

export function AnnouncementsCard({
  courses, localAdded, onNew,
}: {
  courses: Course[];
  localAdded: Announcement[];
  onNew: () => void;
}) {
  const announcementsQ = useQuery({ queryKey: ["announcements"], queryFn: () => api.getAnnouncements() });

  const myCodes = useMemo(() => new Set(courses.map((c) => c.code)), [courses]);

  const visible = useMemo(() => {
    const base = (announcementsQ.data ?? []).filter(
      (a) => (a.scope === "course" && a.courseCode && myCodes.has(a.courseCode)) || a.scope !== "course",
    );
    const seen = new Set(base.map((a) => a.id));
    return [...localAdded.filter((a) => !seen.has(a.id)), ...base].sort(
      (a, b) => new Date(b.at).getTime() - new Date(a.at).getTime(),
    );
  }, [announcementsQ.data, myCodes, localAdded]);

  return (
    <>
      <div className="flex items-center justify-between gap-2">
        <p className="text-xs text-muted-foreground">
          {visible.length} announcement{visible.length === 1 ? "" : "s"} across your courses and department
        </p>
        <Button size="sm" variant="outline" className="h-7 gap-1.5 px-2.5 text-xs" onClick={onNew}>
          <Plus className="h-3.5 w-3.5" />
          New announcement
        </Button>
      </div>

      {announcementsQ.isLoading ? (
        <div className="mt-3 space-y-3">
          {Array.from({ length: 3 }).map((_, i) => (
            <div key={i} className="rounded-lg border border-border/70 p-3">
              <Skeleton className="h-3 w-48" />
              <Skeleton className="mt-2 h-3 w-3/4" />
            </div>
          ))}
        </div>
      ) : visible.length === 0 ? (
        <EmptyState
          icon={Pin}
          title="No announcements"
          description="Nothing posted to your courses yet — publish the first update."
          className="mt-3 py-8"
          action={
            <Button size="sm" className="bg-brand text-white hover:bg-brand/90" onClick={onNew}>
              <Plus className="h-4 w-4" /> New announcement
            </Button>
          }
        />
      ) : (
        <div className="mt-3 grid max-h-96 gap-3 overflow-y-auto scroll-slim md:grid-cols-2 md:items-start">
          {visible.map((a) => (
            <div key={a.id} className="rounded-lg border border-border/70 bg-card p-3 transition-shadow hover:shadow-card-hover">
              <div className="flex items-start justify-between gap-2">
                <div className="flex flex-wrap items-center gap-1.5">
                  {a.courseCode ? (
                    <span className="rounded-md bg-muted px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground">{a.courseCode}</span>
                  ) : (
                    <span className="rounded-md bg-navy-soft px-1.5 py-0.5 text-[10px] font-medium capitalize text-foreground">{a.scope}</span>
                  )}
                  <StatusBadge tone={a.priority === "important" ? "warning" : "neutral"}>{a.priority}</StatusBadge>
                  {a.pinned && <Pin className="h-3 w-3 text-brand" />}
                </div>
                <span className="shrink-0 text-[10px] text-muted-foreground">{timeAgo(a.at)}</span>
              </div>
              <h4 className="mt-1.5 text-[13px] font-semibold leading-snug text-foreground">{a.title}</h4>
              <p className="mt-1 line-clamp-2 text-[11px] leading-relaxed text-muted-foreground">{a.body}</p>
              <p className="mt-1.5 text-[10px] text-muted-foreground">— {a.author}</p>
            </div>
          ))}
        </div>
      )}
    </>
  );
}
