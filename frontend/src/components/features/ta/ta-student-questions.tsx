"use client";

// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { Eye, Heart, MessageSquare, MessagesSquare } from "lucide-react";
import { EmptyState } from "@/components/common/states";
import { Skeleton } from "@/components/ui/skeleton";
import { Button } from "@/components/ui/button";
import { api } from "@/lib/api";
import { timeAgo, assignedCourseCodes, useAssignedCourses } from "@/components/features/instructor/instructor-shared";

// ============================================================
// TA — student questions in the assigned courses with reply
// counts and a shortcut into the discussions module.
// ============================================================

export function TaStudentQuestions() {
  const { assignedIds, coursesQ } = useAssignedCourses();

  const discussionsQ = useQuery({ queryKey: ["discussions"], queryFn: () => api.getDiscussions() });

  if (discussionsQ.isLoading || coursesQ.isLoading) {
    return (
      <div className="space-y-3">
        {Array.from({ length: 2 }).map((_, i) => (
          <Skeleton key={i} className="h-16 rounded-lg" />
        ))}
      </div>
    );
  }

  const assignedCodes = assignedCourseCodes(coursesQ.data, assignedIds);
  const threads = (discussionsQ.data ?? [])
    .filter((d) => assignedCodes.has(d.courseCode))
    .sort((a, b) => new Date(b.at).getTime() - new Date(a.at).getTime());

  if (threads.length === 0) {
    return <EmptyState icon={MessageSquare} title="No student questions" description="No discussion threads in your assigned sections yet." className="py-8" />;
  }

  return (
    <div className="space-y-2">
      {threads.map((d) => {
        const staffReplied = d.replies.some((r) => r.role === "instructor" || r.role === "teaching_assistant");
        return (
          <div key={d.id} className="rounded-lg border border-border/60 bg-card p-3 transition-shadow hover:shadow-card-hover">
            <div className="flex items-start justify-between gap-2">
              <p className="min-w-0 flex-1 truncate text-[13px] font-medium text-foreground">{d.title}</p>
              <span
                className={`inline-flex shrink-0 items-center gap-1 rounded-full px-1.5 py-0.5 text-[10px] font-medium ${
                  staffReplied ? "bg-success-soft text-success" : "bg-warning-soft text-warning"
                }`}
              >
                {staffReplied ? "Answered" : "Needs reply"}
              </span>
            </div>
            <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[11px] text-muted-foreground">
              <span>{d.author}</span>
              <span className="inline-flex items-center gap-1">
                <MessageSquare className="h-3 w-3" />
                {d.replies.length} replies
              </span>
              <span className="inline-flex items-center gap-1">
                <Eye className="h-3 w-3" />
                {d.views}
              </span>
              <span className="inline-flex items-center gap-1">
                <Heart className="h-3 w-3" />
                {d.likes}
              </span>
              <span>· {timeAgo(d.at)}</span>
            </div>
            <div className="mt-2 flex justify-end">
              <Button asChild size="sm" variant="outline" className="h-7 gap-1 px-2.5 text-xs">
                <Link href="/discussions">
                  <MessagesSquare className="h-3 w-3" />
                  Open discussion
                </Link>
              </Button>
            </div>
          </div>
        );
      })}
    </div>
  );
}
