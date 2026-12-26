"use client";

// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import { useQuery } from "@tanstack/react-query";
import { toast } from "sonner";
import { EyeOff, MessagesSquare, ShieldCheck } from "lucide-react";
import { Skeleton } from "@/components/ui/skeleton";
import { Button } from "@/components/ui/button";
import { api } from "@/lib/api";
import { initialsOf, timeAgo, assignedCourseCodes, useAssignedCourses } from "@/components/features/instructor/instructor-shared";

// ============================================================
// TA — discussion moderation quick panel (navy flagship):
// latest replies in the assigned sections with hide actions.
// ============================================================

interface FlatReply {
  id: string;
  discussionId: string;
  discussionTitle: string;
  courseCode: string;
  author: string;
  role: "student" | "instructor" | "teaching_assistant";
  text: string;
  at: string;
  likes: number;
}

export function TaModerationPanel() {
  const { assignedIds, coursesQ } = useAssignedCourses();

  const discussionsQ = useQuery({ queryKey: ["discussions"], queryFn: () => api.getDiscussions() });

  if (discussionsQ.isLoading || coursesQ.isLoading) {
    return (
      <div className="space-y-3">
        {Array.from({ length: 3 }).map((_, i) => (
          <div key={i} className="h-20 animate-pulse rounded-lg bg-muted/60" />
        ))}
      </div>
    );
  }

  const assignedCodes = assignedCourseCodes(coursesQ.data, assignedIds);
  const replies: FlatReply[] = (discussionsQ.data ?? [])
    .filter((d) => assignedCodes.has(d.courseCode))
    .flatMap((d) =>
      d.replies.map((r) => ({
        id: r.id,
        discussionId: d.id,
        discussionTitle: d.title,
        courseCode: d.courseCode,
        author: r.author,
        role: r.role,
        text: r.text,
        at: r.at,
        likes: r.likes,
      })),
    )
    .sort((a, b) => new Date(b.at).getTime() - new Date(a.at).getTime())
    .slice(0, 4);

  const hide = (r: FlatReply) =>
    toast.warning("Reply hidden", {
      description: `“${r.discussionTitle}” · ${r.author} — moderation event logged for review.`,
    });

  return (
    <div className="flex h-full flex-col rounded-xl border border-border/70 bg-card p-5 shadow-card">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-muted">
            <MessagesSquare className="h-3.5 w-3.5 text-brand" />
          </span>
          <div>
            <h3 className="text-sm font-semibold text-foreground">Moderation queue</h3>
            <p className="text-[11px] text-muted-foreground">Latest replies · assigned sections</p>
          </div>
        </div>
        <span className="rounded-full bg-muted px-2 py-0.5 text-[10px] font-medium text-muted-foreground">{replies.length} recent</span>
      </div>

      <div className="mt-4 flex-1 space-y-2.5">
        {replies.length === 0 && (
          <p className="py-8 text-center text-xs text-muted-foreground">No replies to moderate right now.</p>
        )}
        {replies.map((r) => (
          <div key={r.id} className="rounded-lg border border-border/70 bg-muted/60 p-3">
            <div className="flex items-start justify-between gap-2">
              <div className="flex min-w-0 items-start gap-2.5">
                <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-muted text-[10px] font-semibold text-foreground/90">
                  {initialsOf(r.author)}
                </span>
                <div className="min-w-0">
                  <p className="truncate text-xs font-medium text-foreground">
                    {r.author}
                    <span className="ml-1.5 rounded bg-muted px-1 py-px text-[9px] font-normal uppercase tracking-wide text-muted-foreground">
                      {r.role.replace("_", " ")}
                    </span>
                  </p>
                  <p className="truncate text-[10px] text-muted-foreground">{r.discussionTitle} · {r.courseCode}</p>
                </div>
              </div>
              <Button
                size="sm"
                variant="ghost"
                className="h-6 gap-1 px-2 text-[11px] text-muted-foreground hover:bg-muted hover:text-foreground"
                onClick={() => hide(r)}
              >
                <EyeOff className="h-3 w-3" />
                Hide
              </Button>
            </div>
            <p className="mt-1.5 line-clamp-2 pl-9 text-[11px] leading-relaxed text-muted-foreground">{r.text}</p>
            <p className="mt-1 pl-9 text-[10px] text-muted-foreground">{timeAgo(r.at)} · {r.likes} likes</p>
          </div>
        ))}
      </div>

      <p className="mt-3 flex items-center gap-1.5 border-t border-border/70 pt-3 text-[10px] text-muted-foreground">
        <ShieldCheck className="h-3 w-3" />
        Hidden replies stay visible to staff only while under review.
      </p>
    </div>
  );
}
