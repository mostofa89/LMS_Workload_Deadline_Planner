"use client";

// Feature F26 / FR-26 — Role Dashboards [extra feature, no owner in the team table]

import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { BookOpen, ClipboardCheck, Hourglass, MessageSquare, Users } from "lucide-react";
import { StatCard } from "@/components/common/stat-card";
import { StatCardSkeletons } from "@/components/common/states";
import { api } from "@/lib/api";
import { useAssignedCourses } from "@/components/features/instructor/instructor-shared";

// ============================================================
// TA KPI row — assigned scope only
// ============================================================

export function TaKpis() {
  const router = useRouter();
  const { assignedIds, coursesQ } = useAssignedCourses();

  const queueQ = useQuery({ queryKey: ["grading-queue"], queryFn: () => api.getGradingQueue() });
  const discussionsQ = useQuery({ queryKey: ["discussions"], queryFn: () => api.getDiscussions() });

  const loading = coursesQ.isLoading || queueQ.isLoading || discussionsQ.isLoading;

  if (loading) {
    return (
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
        <StatCardSkeletons count={5} />
      </div>
    );
  }

  const assignedCourses = (coursesQ.data ?? []).filter((c) => assignedIds.includes(c.id));
  const assignedCodes = new Set(assignedCourses.map((c) => c.code));
  const myQueue = (queueQ.data ?? []).filter((g) => assignedCodes.has(g.courseCode));
  const ungraded = myQueue.filter((g) => g.status === "ungraded").length;
  const late = myQueue.filter((g) => g.late).length;

  const myDiscussions = (discussionsQ.data ?? []).filter((d) => assignedCodes.has(d.courseCode));
  const unanswered = myDiscussions.filter(
    (d) => !d.replies.some((r) => r.role === "instructor" || r.role === "teaching_assistant"),
  ).length;

  return (
    <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
      <StatCard
        label="Assigned Courses"
        value={assignedCourses.length}
        icon={BookOpen}
        iconClassName="bg-brand-soft text-brand"
        footer={<span className="text-[11px] text-muted-foreground">{assignedCourses.map((c) => c.code).join(", ") || "—"}</span>}
      />
      <StatCard
        label="Pending Submissions"
        value={myQueue.length}
        icon={Users}
        iconClassName="bg-info-soft text-info"
        deltaLabel="in your sections"
        onClick={() => router.push("/instructor/grading")}
      />
      <StatCard
        label="Pending Grading"
        value={ungraded}
        icon={ClipboardCheck}
        iconClassName="bg-warning-soft text-warning"
        deltaLabel={ungraded > 0 ? "action needed" : "up to date"}
        onClick={() => router.push("/instructor/grading")}
      />
      <StatCard
        label="Late Submissions"
        value={late}
        icon={Hourglass}
        iconClassName="bg-danger-soft text-danger"
        deltaLabel={late > 0 ? "penalties apply" : "on-time cohort"}
      />
      <StatCard
        label="Student Questions"
        value={unanswered}
        icon={MessageSquare}
        iconClassName="bg-purple-soft text-purple"
        footer={<span className="text-[11px] text-muted-foreground">{myDiscussions.length} active thread{myDiscussions.length === 1 ? "" : "s"} · all answered</span>}
      />
    </div>
  );
}
