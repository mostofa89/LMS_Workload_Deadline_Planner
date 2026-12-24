"use client";

// Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)

import { useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { format, parseISO } from "date-fns";
import { Pin } from "lucide-react";
import { api } from "@/lib/api";
import type { Announcement } from "@/types";
import { Skeleton } from "@/components/ui/skeleton";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";

// ============================================================
// Announcements — scrollable priority-sorted feed with a
// "View details" dialog per announcement.
// ============================================================

export function AnnouncementsPanel() {
  const announcementsQ = useQuery({ queryKey: ["announcements"], queryFn: api.getAnnouncements });
  const [selected, setSelected] = useState<Announcement | null>(null);

  const items = [...(announcementsQ.data ?? [])].sort((a, b) => {
    if (!!a.pinned !== !!b.pinned) return a.pinned ? -1 : 1;
    if (a.priority !== b.priority) return a.priority === "important" ? -1 : 1;
    return +parseISO(b.at) - +parseISO(a.at);
  });

  return (
    <div className="flex flex-col rounded-xl border border-border/70 bg-card p-5 shadow-card">
      <div className="flex items-start justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-foreground">Announcements</h3>
          <p className="mt-0.5 text-xs text-muted-foreground">Latest updates from your courses</p>
        </div>
        <Button asChild variant="ghost" size="sm" className="h-7 gap-1 px-2 text-[11px] text-brand hover:text-brand">
          <Link href="/announcements">
            View all
          </Link>
        </Button>
      </div>

      <div className="mt-3 max-h-[420px] flex-1 divide-y divide-border/60 overflow-y-auto scroll-slim">
        {announcementsQ.isLoading
          ? Array.from({ length: 4 }).map((_, i) => (
              <div key={i} className="space-y-2 py-3">
                <Skeleton className="h-3.5 w-3/4" />
                <Skeleton className="h-2.5 w-full" />
                <Skeleton className="h-2.5 w-2/3" />
              </div>
            ))
          : items.map((a) => (
              <button
                key={a.id}
                type="button"
                onClick={() => setSelected(a)}
                className="w-full px-1 py-3 text-left transition-colors first:pt-1 hover:bg-muted/40 rounded-lg"
              >
                <div className="flex items-start gap-2">
                  {a.priority === "important" && (
                    <span className="mt-1.5 h-2 w-2 shrink-0 rounded-full bg-danger" aria-label="Important" />
                  )}
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-1.5">
                      <p className="truncate text-xs font-semibold text-foreground">{a.title}</p>
                      {a.pinned && <Pin className="h-3 w-3 shrink-0 text-muted-foreground" aria-label="Pinned" />}
                    </div>
                    <p className="mt-1 line-clamp-2 text-[11px] leading-relaxed text-muted-foreground">{a.body}</p>
                    <p className="mt-1.5 truncate text-[11px] text-muted-foreground">
                      {a.author}
                      {a.courseCode ? ` · ${a.courseCode}` : ""} · {format(parseISO(a.at), "MMM d, HH:mm")}
                    </p>
                  </div>
                </div>
              </button>
            ))}
      </div>

      <Dialog open={!!selected} onOpenChange={(open) => !open && setSelected(null)}>
        <DialogContent className="sm:max-w-lg">
          {selected && (
            <>
              <DialogHeader>
                <div className="flex items-center gap-2">
                  {selected.priority === "important" && (
                    <span className="h-2 w-2 shrink-0 rounded-full bg-danger" aria-hidden="true" />
                  )}
                  {selected.pinned && <Pin className="h-3.5 w-3.5 text-muted-foreground" aria-hidden="true" />}
                  <DialogTitle className="text-left text-sm font-semibold">{selected.title}</DialogTitle>
                </div>
                <DialogDescription className="text-left text-[11px]">
                  {selected.author}
                  {selected.courseCode ? ` · ${selected.courseCode}` : ` · ${selected.scope}`} ·{" "}
                  {format(parseISO(selected.at), "EEEE, MMM d · HH:mm")}
                </DialogDescription>
              </DialogHeader>
              <p className="text-[13px] leading-relaxed text-foreground">{selected.body}</p>
              <DialogFooter>
                <Button variant="outline" size="sm" onClick={() => setSelected(null)}>
                  Close
                </Button>
              </DialogFooter>
            </>
          )}
        </DialogContent>
      </Dialog>
    </div>
  );
}
