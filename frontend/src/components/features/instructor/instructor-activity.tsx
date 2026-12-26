"use client";

// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { CalendarClock, CheckCircle2, Megaphone, MessageSquare } from "lucide-react";
import { api } from "@/lib/api";
import { useAuth } from "@/contexts/auth-context";
import { ActivitySkeleton, ActivityTimeline, instructorNameOf } from "./instructor-shared";

// ============================================================
// Recent course activities — instructor-flavored timeline,
// deterministically derived from recent activity, announcements,
// discussion replies and the grading queue. All four sources are
// endpoints the instructor role holds capabilities for
// (/activity/recent → dashboard.access) — no audit-log call,
// which would 403 for non-admin roles.
// ============================================================


interface ActivityEntry {
  id: string;
  icon: "announcement" | "reply" | "grade" | "deadline";
  title: string;
  course?: string;
  at: string;
}

const ICONS = {
  announcement: Megaphone,
  reply: MessageSquare,
  grade: CheckCircle2,
  deadline: CalendarClock,
} as const;

const ICON_STYLES: Record<ActivityEntry["icon"], string> = {
  announcement: "bg-warning-soft text-warning",
  reply: "bg-info-soft text-info",
  grade: "bg-success-soft text-success",
  deadline: "bg-purple-soft text-purple",
};

export function InstructorActivity() {
  const { user } = useAuth();
  const instructorName = instructorNameOf(user);

  const announcementsQ = useQuery({ queryKey: ["announcements"], queryFn: () => api.getAnnouncements() });
  const discussionsQ = useQuery({ queryKey: ["discussions"], queryFn: () => api.getDiscussions() });
  const queueQ = useQuery({ queryKey: ["grading-queue"], queryFn: () => api.getGradingQueue() });
  const recentQ = useQuery({ queryKey: ["recent-activity"], queryFn: () => api.getRecentActivity() });

  const loading = announcementsQ.isLoading || discussionsQ.isLoading || queueQ.isLoading || recentQ.isLoading;

  const entries = useMemo<ActivityEntry[]>(() => {
    const list: ActivityEntry[] = [];
    (announcementsQ.data ?? [])
      .filter((a) => a.author === instructorName)
      .forEach((a) => list.push({ id: `an-${a.id}`, icon: "announcement", title: `Posted announcement “${a.title}”`, course: a.courseCode, at: a.at }));
    (discussionsQ.data ?? []).forEach((d) =>
      d.replies
        .filter((r) => r.author === instructorName)
        .forEach((r) => list.push({ id: `rp-${r.id}`, icon: "reply", title: `Replied to “${d.title}”`, course: d.courseCode, at: r.at })),
    );
    (queueQ.data ?? [])
      .filter((g) => g.status === "approved" || g.status === "graded")
      .forEach((g) =>
        list.push({
          id: `gq-${g.submissionId}`,
          icon: "grade",
          title: `${g.status === "approved" ? "Approved" : "Drafted"} grade for ${g.studentName} — ${g.assignmentTitle} (${g.marks}/${g.maxMarks})`,
          course: g.courseCode,
          at: g.submittedAt,
        }),
      );
    (recentQ.data ?? [])
      .filter((r) => r.type === "feedback" || r.type === "enrollment")
      .forEach((r) => list.push({ id: `ra-${r.id}`, icon: "deadline", title: r.title, course: r.course, at: r.at }));
    return list.sort((a, b) => new Date(b.at).getTime() - new Date(a.at).getTime()).slice(0, 6);
  }, [announcementsQ.data, discussionsQ.data, queueQ.data, recentQ.data, instructorName]);

  if (loading) return <ActivitySkeleton />;

  if (entries.length === 0) {
    return <p className="py-8 text-center text-xs text-muted-foreground">No recent activity recorded.</p>;
  }

  return (
    <ActivityTimeline entries={entries} icons={ICONS} styles={ICON_STYLES} className="relative space-y-4 border-l border-border/70 pl-4" />
  );
}
