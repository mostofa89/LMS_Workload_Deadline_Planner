"use client";

// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, FileText, Megaphone, MessageSquare, ShieldCheck } from "lucide-react";
import { api } from "@/lib/api";
import { ActivitySkeleton, ActivityTimeline, assignedCourseCodes, useAssignedCourses } from "@/components/features/instructor/instructor-shared";

// ============================================================
// TA — recent activities timeline, deterministically derived
// from the TA's own actions across grading, moderation and
// course support.
// ============================================================

const FALLBACK_TA = "Priya Nair";

export function TaActivity() {
  const { user, assignedIds, coursesQ } = useAssignedCourses();
  const taName = user?.role === "teaching_assistant" && user.name ? user.name : FALLBACK_TA;

  const queueQ = useQuery({ queryKey: ["grading-queue"], queryFn: () => api.getGradingQueue() });
  const discussionsQ = useQuery({ queryKey: ["discussions"], queryFn: () => api.getDiscussions() });
  const announcementsQ = useQuery({ queryKey: ["announcements"], queryFn: () => api.getAnnouncements() });
  const conversationsQ = useQuery({ queryKey: ["conversations"], queryFn: () => api.getConversations() });

  const loading = queueQ.isLoading || discussionsQ.isLoading || announcementsQ.isLoading || conversationsQ.isLoading || coursesQ.isLoading;

  const entries = useMemo(() => {
    const list: { id: string; icon: "grade" | "draft" | "reply" | "announcement" | "file" | "perms"; title: string; course?: string; at: string }[] = [];
    const assignedCodes = assignedCourseCodes(coursesQ.data, assignedIds);

    (queueQ.data ?? [])
      .filter((g) => assignedCodes.has(g.courseCode) && (g.status === "approved" || g.status === "graded" || g.status === "draft"))
      .forEach((g) =>
        list.push({
          id: `gq-${g.submissionId}`,
          icon: g.status === "approved" ? "grade" : "draft",
          title:
            g.status === "approved"
              ? `Approved grade for ${g.studentName} — ${g.assignmentTitle} (${g.marks}/${g.maxMarks})`
              : `Draft feedback saved for ${g.studentName} — ${g.assignmentTitle}`,
          course: g.courseCode,
          at: g.submittedAt,
        }),
      );

    (discussionsQ.data ?? []).forEach((d) =>
      d.replies
        .filter((r) => r.author === taName)
        .forEach((r) => list.push({ id: `rp-${r.id}`, icon: "reply", title: `Replied to “${d.title}”`, course: d.courseCode, at: r.at })),
    );

    (announcementsQ.data ?? [])
      .filter((a) => a.author === taName || (a.courseCode ? assignedCodes.has(a.courseCode) : false))
      .slice(0, 2)
      .forEach((a) => list.push({ id: `an-${a.id}`, icon: "announcement", title: `Announcement in stream: “${a.title}”`, course: a.courseCode, at: a.at }));

    (conversationsQ.data ?? [])
      .filter((cv) => cv.withName === taName)
      .forEach((cv) => list.push({ id: `cv-${cv.id}`, icon: "file", title: `Sent materials: “${cv.lastMessage}”`, at: cv.lastAt }));

    list.push({ id: "perms", icon: "perms", title: "TA grading permission enabled — assigned course scope", at: new Date().toISOString() });

    return list.sort((a, b) => new Date(b.at).getTime() - new Date(a.at).getTime()).slice(0, 6);
  }, [queueQ.data, discussionsQ.data, announcementsQ.data, conversationsQ.data, coursesQ.data, assignedIds, taName]);

  if (loading) return <ActivitySkeleton />;

  const ICONS = {
    grade: CheckCircle2,
    draft: FileText,
    reply: MessageSquare,
    announcement: Megaphone,
    file: FileText,
    perms: ShieldCheck,
  } as const;

  const STYLES: Record<string, string> = {
    grade: "bg-success-soft text-success",
    draft: "bg-info-soft text-info",
    reply: "bg-purple-soft text-purple",
    announcement: "bg-warning-soft text-warning",
    file: "bg-muted text-muted-foreground",
    perms: "bg-brand-soft text-brand",
  };

  return (
    <ActivityTimeline entries={entries} icons={ICONS} styles={STYLES} className="grid gap-x-8 gap-y-4 border-l border-border/70 pl-4 md:grid-cols-2" />
  );
}
