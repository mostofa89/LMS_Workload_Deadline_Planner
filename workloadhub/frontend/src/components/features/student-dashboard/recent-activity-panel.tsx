"use client";

// Feature F11 / FR-11 — Personal Workload Dashboard (Owner: Member 3)

import { useQuery } from "@tanstack/react-query";
import { formatDistanceToNow, parseISO } from "date-fns";
import {
  BookOpen,
  GraduationCap,
  Megaphone,
  MessageSquare,
  Upload,
  type LucideIcon,
} from "lucide-react";
import { api } from "@/lib/api";
import { TableSkeleton } from "@/components/common/states";
import { cn } from "@/lib/utils";
import { useMounted } from "./use-mounted";

// ============================================================
// Recent Course Activity — vertical timeline of submissions,
// announcements, grades, enrollments and feedback.
// ============================================================

const TYPE_META: Record<string, { icon: LucideIcon; tile: string }> = {
  submission: { icon: Upload, tile: "bg-brand-soft text-brand" },
  announcement: { icon: Megaphone, tile: "bg-warning-soft text-warning" },
  grade: { icon: GraduationCap, tile: "bg-success-soft text-success" },
  enrollment: { icon: BookOpen, tile: "bg-info-soft text-info" },
  feedback: { icon: MessageSquare, tile: "bg-purple-soft text-purple" },
};

export function RecentActivityPanel() {
  const mounted = useMounted();
  const activityQ = useQuery({ queryKey: ["recent-activity"], queryFn: api.getRecentActivity });
  const activity = activityQ.data;

  return (
    <div className="flex flex-col rounded-xl border border-border/70 bg-card p-5 shadow-card">
      <div>
        <h3 className="text-sm font-semibold text-foreground">Recent Course Activity</h3>
        <p className="mt-0.5 text-xs text-muted-foreground">Your latest submissions, grades and updates</p>
      </div>

      {!activity ? (
        <TableSkeleton rows={5} className="mt-4" />
      ) : (
      <div className="mt-4 max-h-[360px] flex-1 overflow-y-auto pr-1 scroll-slim">
        <ol className="relative space-y-0">
          {activity.map((item, i) => {
            const meta = TYPE_META[item.type] ?? TYPE_META.submission;
            const Icon = meta.icon;
            return (
              <li key={item.id} className="relative flex gap-3 pb-4 last:pb-0">
                {i < activity.length - 1 && (
                  <span
                    className="absolute left-[15px] top-9 h-[calc(100%-2.25rem)] w-px bg-border"
                    aria-hidden="true"
                  />
                )}
                <span
                  className={cn(
                    "z-10 flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-border/70 bg-card shadow-card",
                  )}
                >
                  <Icon className={cn("h-3.5 w-3.5", meta.tile.split(" ")[1])} />
                </span>
                <div className="min-w-0 flex-1 pt-1">
                  <p className="text-xs font-medium leading-snug text-foreground">{item.title}</p>
                  <p className="mt-0.5 flex items-center gap-1.5 text-[11px] text-muted-foreground">
                    <span className="rounded bg-muted px-1.5 py-0.5 font-medium text-muted-foreground">
                      {item.course}
                    </span>
                    {mounted ? formatDistanceToNow(parseISO(item.at), { addSuffix: true }) : ""}
                  </p>
                </div>
              </li>
            );
          })}
        </ol>
      </div>
      )}
    </div>
  );
}
