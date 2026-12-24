"use client";

// Feature F4 / FR-04 — Course and Section Management (Owner: Member 2)

import Link from "next/link";
import { format, parseISO } from "date-fns";
import { Eye, Heart, MessageSquare, MessagesSquare, Pin } from "lucide-react";
import type { Discussion } from "@/types";
import { EmptyState } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { CardListSkeleton } from "@/components/common/card-list-skeleton";

// ============================================================
// Course details · Discussions tab — threads for this course
// with engagement stats, or an empty state with a CTA.
// ============================================================

export function CourseDiscussionsTab({
  discussions,
  loading,
  courseCode,
}: {
  discussions: Discussion[];
  loading: boolean;
  courseCode: string;
}) {
  if (loading) return <CardListSkeleton />;

  if (discussions.length === 0) {
    return (
      <EmptyState
        icon={MessagesSquare}
        title="No discussions yet"
        description={`Be the first to start a conversation in ${courseCode} — ask a question or share an insight.`}
        action={
          <Button asChild size="sm" className="bg-brand text-white hover:bg-brand/90">
            <Link href="/discussions">Browse discussions</Link>
          </Button>
        }
      />
    );
  }

  const sorted = [...discussions].sort((a, b) => {
    if (!!a.pinned !== !!b.pinned) return a.pinned ? -1 : 1;
    return +parseISO(b.at) - +parseISO(a.at);
  });

  return (
    <div className="space-y-3">
      {sorted.map((d) => (
        <article
          key={d.id}
          className="rounded-xl border border-border/70 bg-card p-4 shadow-card transition-shadow hover:shadow-card-hover"
        >
          <div className="flex items-start gap-2">
            {d.pinned && <Pin className="mt-1 h-3.5 w-3.5 shrink-0 text-brand" aria-label="Pinned" />}
            <div className="min-w-0 flex-1">
              <h3 className="text-[13px] font-semibold text-foreground">{d.title}</h3>
              <p className="mt-1 line-clamp-2 text-xs leading-relaxed text-muted-foreground">{d.body}</p>
              <div className="mt-2.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-muted-foreground">
                <span className="font-medium text-foreground">{d.author}</span>
                <span>{format(parseISO(d.at), "MMM d")}</span>
                <span className="inline-flex items-center gap-1">
                  <MessageSquare className="h-3 w-3" aria-hidden="true" />
                  {d.replies.length} {d.replies.length === 1 ? "reply" : "replies"}
                </span>
                <span className="inline-flex items-center gap-1">
                  <Heart className="h-3 w-3" aria-hidden="true" />
                  {d.likes}
                </span>
                <span className="inline-flex items-center gap-1">
                  <Eye className="h-3 w-3" aria-hidden="true" />
                  {d.views}
                </span>
                {d.replies.some((r) => r.accepted) && (
                  <span className="rounded-full bg-success-soft px-2 py-0.5 font-medium text-success">
                    Answered
                  </span>
                )}
              </div>
              {d.tags.length > 0 && (
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {d.tags.map((t) => (
                    <span
                      key={t}
                      className="rounded-full bg-muted px-2 py-0.5 text-[10px] font-medium text-muted-foreground"
                    >
                      #{t}
                    </span>
                  ))}
                </div>
              )}
            </div>
          </div>
        </article>
      ))}
    </div>
  );
}
